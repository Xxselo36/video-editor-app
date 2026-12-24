"""WP4 leader: one process at a time dispatches and settles tasks.

Election: on Postgres a dedicated connection (backend/pg_tasks.py
LeaderLock, DATABASE_DIRECT_URL or DATABASE_URL) holding
pg_try_advisory_lock(hashtext('cleo:leader')) and LISTENing on
cleo_tasks — retried every 5 s while another process leads; losing the
connection is losing leadership (every loop stops, then contends again).
On SQLite the one process leads (a process-local lock, so two Leader
objects in one process still elect one).

Loops, each only while leading, each wrapped so one failure doesn't stop
the others:

  dispatcher  NOTIFY / in-process wake, else every 1 s: per kind the free
              slots (CLEO_MAX_RUNNING_*), the gates (Groq breaker and
              audio budget, Modal breaker — analyses and exports —,
              Anthropic hold, local disk), the claim
              (SKIP LOCKED), the spawn outside the transaction — the
              `local` executor: a thread of this process running
              backend/worker.py — and the queue positions.
  reaper      every 15 s: what the process before this one had in hand
              when it ended (a deploy, a crash) → requeue once a heartbeat
              is missing. Once the leader has led CLEO_REAPER_GRACE_S:
              leases that ran out (a worker that died, a dispatch nobody
              claimed) → requeue with backoff, or dead; tasks held by an
              outage for longer than their hold (CLEO_PROVIDER_HOLD_S, an
              export CLEO_RENDER_HOLD_S) → dead.
  finalizer   every 2 s / woken: terminal tasks → the job's state,
              refunds and true-ups, media GC and the job event
              (LeaderOps, backend/main.py), then finalized_at — the event
              in the same transaction, so exactly once.
  periodic    the maintenance jobs of LeaderOps (retention, media GC,
              orphan sweep, backfill, Postgres backup, Stripe
              reconcile) on their schedules.

stdlib only (psycopg lives in backend/pg_tasks.py).
"""
from __future__ import annotations

import math
import os
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Protocol

from backend import db, errors, jobs, taskq

DISPATCH_PERIOD_S = 1.0
REAPER_PERIOD_S = 15.0
FINALIZER_PERIOD_S = 2.0
ELECTION_RETRY_S = 5.0
KINDS = ("ingest", "render")


class ConfigError(RuntimeError):
    """The queue's settings can't work (e.g. an executor this release
    doesn't have): don't start."""


def check_config() -> None:
    """Refuse CLEO_EXECUTOR_*=modal where this release has no Modal
    executor (phase P1 has one for ingest only — renders already run on
    Modal from the local executor, pipeline.render_to_keys) or its
    prerequisites are missing (backend/executor_modal.py check_config:
    media in R2, Modal credentials). The local executor is no silent
    fallback."""
    for kind in KINDS:
        if taskq.executor(kind) != "modal":
            continue
        kinds = _modal_kinds()
        if kind not in kinds:
            raise ConfigError(
                f"CLEO_EXECUTOR_{kind.upper()}=modal, but this release runs "
                f"only {', '.join(kinds) or 'nothing'} as Modal tasks "
                "(WP4 phase P1) — use local")
        from backend import executor_modal
        try:
            executor_modal.check_config()
        except ValueError as e:
            raise ConfigError(str(e)) from e


def _stop_modal(t: taskq.Task, why: str, settled: bool) -> None:
    """The task's stored Modal call, cancelled and fenced (best effort:
    never holds up the reaper or the finalizer)."""
    if not t.modal_call_id or not str(t.modal_call_id).startswith("fc-"):
        return
    try:
        from backend import executor_modal
        executor_modal.stop_task(t, why, settled)
    except Exception as e:
        _log(f"[leader] stopping the Modal call of task {t.id} failed: {e}")


def _stop_orphans() -> int:
    """Boot pass of a new leader (backend/executor_modal.py)."""
    ts = jobs.task_store()
    if not hasattr(ts, "modal_orphans"):
        return 0
    from backend import executor_modal
    return executor_modal.stop_orphans(ts)


def _modal_kinds() -> tuple[str, ...]:
    """The task kinds the Modal executor runs (none without it)."""
    try:
        from backend import executor_modal
    except ImportError:
        return ()
    return tuple(executor_modal.KINDS)


class LeaderOps(Protocol):
    """What the leader needs from the API side (backend/main.py)."""

    def on_leadership(self) -> None: ...
    def finalize_success(self, task: taskq.Task) -> tuple | None: ...
    def finalize_terminal(self, task: taskq.Task) -> tuple | None: ...
    def run_local(self, task: taskq.Task,
                  stop: threading.Event) -> None: ...
    def local_room(self, tasks: list[taskq.Task]) -> int: ...
    def periodic(self) -> list["Periodic"]: ...


@dataclass
class Periodic:
    """A maintenance job: fn() every period_s, the first run first_s
    after leadership began. They run one after the other in one thread;
    `apart`: in a second one, not behind the hourly sweep and the nightly
    backup (minutes, with many projects)."""
    name: str
    period_s: float
    fn: Callable[[], Any]
    first_s: float = 0.0
    apart: bool = False


def _log(line: str) -> None:
    print(line, flush=True)


def _log_error(line: str) -> None:
    print(line, flush=True)
    import logging
    logging.getLogger("backend.leader").error(line)


# ── election ─────────────────────────────────────────────────────────


class _ProcessLock:
    """SQLite: one process, so it leads; two Leader objects in it still
    elect exactly one."""
    _held = threading.Lock()

    def __init__(self) -> None:
        self._mine = False
        self._ev = threading.Event()

    def try_acquire(self) -> bool:
        if not self._mine:
            self._mine = _ProcessLock._held.acquire(blocking=False)
        return self._mine

    def wait(self, timeout: float) -> list[str]:
        self._ev.wait(timeout)
        return []

    def alive(self) -> bool:
        return self._mine

    def release(self) -> None:
        if self._mine:
            self._mine = False
            try:
                _ProcessLock._held.release()
            except RuntimeError:
                pass
        self._ev.set()


def default_lock() -> Any:
    if db.is_postgres():
        from backend import pg_tasks
        return pg_tasks.open_leader_lock()
    return _ProcessLock()


# ── local executor ───────────────────────────────────────────────────


class LocalExecutor:
    """Runs task attempts in threads of this process (one per task; the
    dispatcher keeps the count under CLEO_MAX_RUNNING_*)."""

    def __init__(self, kind: str,
                 run: Callable[[taskq.Task, threading.Event], None]) -> None:
        self.kind = kind
        self._run_fn = run
        self._lock = threading.Lock()
        self._running: dict[int, tuple[threading.Thread, threading.Event]] = {}
        self._closed = False

    def spawn(self, task: taskq.Task) -> None:
        stop = threading.Event()
        th = threading.Thread(target=self._run, args=(task, stop),
                              name=f"task-{self.kind}-{task.id}", daemon=True)
        with self._lock:
            if self._closed:
                raise RuntimeError("executor is shutting down")
            self._running[task.id] = (th, stop)
        try:
            th.start()
        except BaseException:
            with self._lock:
                self._running.pop(task.id, None)
            raise

    def _run(self, task: taskq.Task, stop: threading.Event) -> None:
        try:
            self._run_fn(task, stop)
        except Exception as e:
            _log(f"[worker] task {task.id} ({task.kind} of job "
                 f"{task.job_id}) crashed: {errors.failure_summary(e)}\n"
                 f"{errors.failure_frames(e)}")
        finally:
            with self._lock:
                self._running.pop(task.id, None)

    def running(self) -> int:
        with self._lock:
            return len(self._running)

    def shutdown(self, grace_s: float) -> int:
        """No new tasks; wait up to grace_s for the running ones, then
        ask them to stop (they report `interrupted` and are retried by
        the next leader). Returns how many were still running."""
        with self._lock:
            self._closed = True
        deadline = time.monotonic() + max(0.0, grace_s)
        while self.running() and time.monotonic() < deadline:
            time.sleep(0.05)
        with self._lock:
            left = list(self._running.values())
        for _th, stop in left:
            stop.set()
        end = time.monotonic() + 10.0
        for th, _stop in left:
            th.join(max(0.0, end - time.monotonic()))
        return len(left)


# ── the leader ───────────────────────────────────────────────────────


class Leader:
    def __init__(self, ops: LeaderOps, *, name: str | None = None,
                 lock: Any = None,
                 kinds: Callable[[], tuple[str, ...]] | None = None) -> None:
        self.ops = ops
        # The kinds this leader dispatches (and shows positions for);
        # default all. The tests use it to leave analyses queued, like
        # the WP1 path's stubbed analysis thread.
        self.kinds = kinds or (lambda: KINDS)
        self.id = name or taskq.holder("leader", uuid.uuid4().hex[:6])
        self._lock = lock
        self._stop = threading.Event()
        self._leading = threading.Event()
        self._dispatch_wake = threading.Event()
        self._finalize_wake = threading.Event()
        self._threads: list[threading.Thread] = []
        self.leader_since: float | None = None   # monotonic
        self._pos_sig: tuple | None = None
        self._holding: dict[str, str] = {}
        # Since when the local disk has had no room for an analysis.
        self._disk_since: float | None = None
        self._disk_held = False
        # Who finds out whether a provider is back (task id, attempt, since
        # when), and since when whoever asked it has had no answer.
        self._probes: dict[str, tuple[int, int, float]] = {}
        self._unanswered: dict[str, float] = {}
        self._executors: dict[str, LocalExecutor] = {
            kind: LocalExecutor(kind, ops.run_local) for kind in KINDS}
        self._errors: dict[str, float] = {}
        self._periodic_due: dict[str, float] = {}
        # CLEO_EXECUTOR_INGEST=modal: can this task's job go to Modal?
        self._modal_ok: dict[int, bool] = {}

    # ── lifecycle ────────────────────────────────────────────────────

    def start(self) -> "Leader":
        if self._lock is None:
            self._lock = default_lock()
        taskq.add_wakers(self._on_wake, self._on_finalize_wake)
        for name, fn in (("election", self._elect_loop),
                         ("dispatcher", self._dispatch_loop),
                         ("reaper", self._reap_loop),
                         ("finalizer", self._finalize_loop),
                         ("periodic", self._periodic_loop),
                         ("contracts", self._apart_loop)):
            th = threading.Thread(target=fn, name=f"leader-{name}",
                                  daemon=True)
            th.start()
            self._threads.append(th)
        return self

    def stop(self, grace_s: float = 0.0) -> int:
        """Stop leading: no dispatch any more, running local tasks get
        grace_s to finish (then they are interrupted and retried by the
        next leader), the lock is released. Returns how many local tasks
        were still running at the deadline."""
        self._stop.set()
        self._dispatch_wake.set()
        self._finalize_wake.set()
        left = 0
        for ex in self._executors.values():
            left += ex.shutdown(grace_s)
        # One last pass: what the interrupted workers reported is
        # settled (requeued) now rather than by the next leader.
        if self._leading.is_set():
            try:
                self.finalize_once()
            except Exception:
                pass
        self._leading.clear()
        taskq.remove_wakers(self._on_wake, self._on_finalize_wake)
        # Releasing the lock also wakes the election thread's wait.
        if self._lock is not None:
            self._lock.release()
        for th in self._threads:
            th.join(5.0)
        return left

    @property
    def leading(self) -> bool:
        return self._leading.is_set()

    def wait_leading(self, timeout: float) -> bool:
        return self._leading.wait(timeout)

    def _on_wake(self, kind: str) -> None:
        self._dispatch_wake.set()

    def _on_finalize_wake(self) -> None:
        self._finalize_wake.set()

    def _once_per(self, key: str, period_s: float) -> bool:
        now = time.monotonic()
        if now - self._errors.get(key, float("-inf")) < period_s:
            return False
        self._errors[key] = now
        return True

    def _guard(self, what: str, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as e:
            if self._once_per(what, 60.0):
                _log(f"[leader] {what} failed: {errors.failure_summary(e)}"
                     f"\n{errors.failure_frames(e)}")
            return None

    # ── election ─────────────────────────────────────────────────────

    def _elect_loop(self) -> None:
        while not self._stop.is_set():
            if not self._leading.is_set():
                try:
                    got = self._lock.try_acquire()
                except Exception as e:
                    got = False
                    if self._once_per("election", 60.0):
                        _log(f"[leader] can't reach the database to "
                             f"contend for leadership: {e}")
                if not got:
                    self._stop.wait(ELECTION_RETRY_S)
                    continue
                if self._stop.is_set():   # stop() raced with this
                    self._lock.release()
                    break
                self.leader_since = time.monotonic()
                self._periodic_due.clear()
                self._pos_sig = None
                self._leading.set()
                _log(f"[leader] {self.id} leads (dispatcher, reaper, "
                     f"finalizer, maintenance); executors ingest="
                     f"{taskq.executor('ingest')} render="
                     f"{taskq.executor('render')}")
                self._guard("taking over (stuck jobs)",
                            self.ops.on_leadership)
                threading.Thread(target=self._guard, args=(
                    "stopping orphaned Modal analyses", _stop_orphans),
                    name="leader-modal-orphans", daemon=True).start()
                self._dispatch_wake.set()
                self._finalize_wake.set()
            try:
                if self._lock.wait(DISPATCH_PERIOD_S):
                    self._dispatch_wake.set()
            except Exception as e:
                if self._stop.is_set():
                    break
                _log_error(f"[leader] LEADERSHIP LOST ({self.id}): "
                           f"{type(e).__name__}: {e} — loops stopped, "
                           "contending again")
                self._leading.clear()
                self.leader_since = None
                try:
                    self._lock.release()
                except Exception:
                    pass
                self._stop.wait(ELECTION_RETRY_S)

    # ── dispatcher ───────────────────────────────────────────────────

    def _dispatch_loop(self) -> None:
        while not self._stop.is_set():
            self._dispatch_wake.wait(DISPATCH_PERIOD_S)
            self._dispatch_wake.clear()
            if self._stop.is_set() or not self._leading.is_set():
                continue
            self._guard("dispatch", self.dispatch_once)

    def dispatch_once(self) -> dict[str, int]:
        """One tick: dispatch what the limits and gates allow, per kind,
        then refresh the queue positions. Returns {kind: dispatched}."""
        ts = jobs.task_store()
        now = time.time()
        out: dict[str, int] = {}
        holds: dict[str, str] = {}
        self._disk_held = False
        for kind in self.kinds():
            n, hint = self._dispatch_kind(ts, kind, now)
            out[kind] = n
            if hint:
                holds[kind] = hint
        self._holding = holds
        self._disk_since = ((self._disk_since or now) if self._disk_held
                            else None)
        self.update_positions(ts, holds)
        return out

    def _room(self, ts: Any, provider: str, now: float) -> float:
        """How many more tasks may go to `provider` now: as many as there
        are slots, none while its breaker is open, and once the open time
        is over one (to Modal: of analyses and exports together) after the
        other until one is served. The next one asks when the last has
        ended without a word on it, or has kept silent for taskq.PROBE_S:
        one call that got lost must not cost everybody an hour. Those from
        before the outage don't count: they may run for a quarter of an
        hour, and say nothing about new ones."""
        state = ts.breaker(provider).state(now)
        if state != "half_open":
            self._unanswered.pop(provider, None)    # the answer was yes or no
            if state == "open":
                return 0
            self._probes.pop(provider, None)
            return math.inf
        if provider in self._probes:
            task_id, attempt, since = self._probes[provider]
            if (now - since < taskq.PROBE_S
                    and ts.under_way(task_id, attempt)):
                return 0
        return 1

    def _keeps_waiting(self, b: taskq.Breaker, now: float) -> bool:
        """Does the time count for those who wait for this provider (their
        holds)? While its breaker is open; and half-open once nobody who
        asked has had an answer for taskq.ANSWER_S: a provider that refuses
        nobody and serves nobody, so nothing else would ever end the wait.
        Not while nobody can ask it (Groq comes after Modal: when that one
        is away, its own time counts)."""
        state = b.state(now)
        return state == "open" or (
            state == "half_open"
            and now - self._unanswered.get(b.provider, now) >= taskq.ANSWER_S)

    def _dispatch_kind(self, ts: Any, kind: str,
                       now: float) -> tuple[int, str | None]:
        executor = taskq.executor(kind)
        queued, active = ts.counts(kind)
        if queued == 0:
            return 0, None
        # CLEO_EXECUTOR_INGEST=modal: the tasks that can go to Modal run
        # under its limit; the others (a legacy upload file, analyze_r2
        # not deployed) under the local one, with the local disk check.
        split = kind == "ingest" and executor == "modal"
        room = math.inf
        if split or (kind == "render" and taskq.exports_wait_for_modal()):
            room = self._room(ts, "modal", now)
        free_modal = free_local = 0
        if split:
            per = ts.active_by_executor(kind)
            on_modal = per.get("modal", 0)
            free_modal = int(min(room, max(0, taskq.running_limit(kind)
                                           - on_modal)))
            free_local = max(0, taskq.local_running_limit(kind)
                             - (active - on_modal))
            free = free_modal + free_local
        else:
            free = int(min(room, taskq.running_limit(kind) - active))
        # The providers that were away: one task finds out if they are back.
        asks = ["modal"] if room < math.inf else []
        hint: str | None = "capacity" if asks else None
        if free <= 0:
            return 0, hint
        created_before: float | None = None
        if kind == "ingest":
            for provider in ("groq", "anthropic"):
                room = self._room(ts, provider, now)
                if room == math.inf:
                    continue
                if provider == "anthropic" and room == 0:
                    # An analysis can do without.
                    b = ts.breaker(provider)
                    if (b.state(now) == "open"
                            and taskq.llm_outage_policy() == "degrade"):
                        continue
                    if self._keeps_waiting(b, now):
                        # Only analyses that waited past the hold go on
                        # (backend/worker.py: without the LLM steps while it
                        # is open, else they try them); the others wait.
                        created_before = now - taskq.llm_hold_s()
                        hint = "capacity"
                        continue
                asks.append(provider)
                hint = "capacity"
                free = min(free, int(room))
            if free <= 0:
                return 0, hint
            if split:
                head, targets = self._split_head(ts, kind, free, free_modal,
                                                 free_local, bool(asks),
                                                 created_before)
            else:
                head = ts.queued(kind, limit=free, due=True,
                                 probe=bool(asks),
                                 created_before=created_before)
            budget = taskq.groq_budget_s()
            if budget > 0 and head:
                used = ts.groq_window_s(now - 3600.0)
                allowed = 0
                for t in head:
                    est = float(t.payload.get("est_audio_s") or 0.0)
                    # (one task always fits an empty window, however big)
                    if used + est > budget and (allowed or used > 0):
                        break
                    used += est
                    allowed += 1
                if allowed < len(head):
                    hint = "capacity"
                    if self._once_per("groq-budget", 300.0):
                        _log(f"[groq] audio budget: {used:.0f} of "
                             f"{budget:.0f} audio-s used in the last hour — "
                             "analyses wait (CLEO_GROQ_ASH_BUDGET)")
                free = min(free, allowed)
                head = head[:allowed]
            if executor == "local" and head:
                room = self.ops.local_room(head)
                if room < len(head):
                    hint = "capacity"
                    self._disk_held = True
                free = min(free, room)
            if split:
                local = [t for t in head if targets[t.id] == "local"]
                if local:
                    room = self.ops.local_room(local)
                    if room < len(local):
                        hint = "capacity"
                        self._disk_held = True
                    drop = {t.id for t in local[room:]}
                    head = [t for t in head if t.id not in drop]
                n = 0
                for target in ("modal", "local"):
                    ids = [t.id for t in head if targets[t.id] == target]
                    if not ids:
                        continue
                    claimed = ts.claim_for_dispatch(
                        kind, len(ids), self.id, taskq.start_timeout_s(),
                        target, created_before=created_before, ids=ids)
                    self._probing(claimed, [p for p in asks if p != "modal"
                                            or target == "modal"], now)
                    for task in claimed:
                        self._spawn(ts, task)
                    n += len(claimed)
                return n, hint
        if free <= 0:
            return 0, hint
        claimed = ts.claim_for_dispatch(kind, free, self.id,
                                        taskq.start_timeout_s(), executor,
                                        created_before=created_before,
                                        probe=bool(asks))
        self._probing(claimed, asks, now)
        for task in claimed:
            self._spawn(ts, task)
        return len(claimed), hint

    def _probing(self, claimed: list[taskq.Task],
                 providers: list[str], now: float) -> None:
        """The one task each of these was given to ask it (_room)."""
        for t in claimed[:1]:
            for provider in providers:
                self._probes[provider] = (t.id, t.attempts, now)
                self._unanswered.setdefault(provider, now)

    def _split_head(self, ts: Any, kind: str, free: int, free_modal: int,
                    free_local: int, probe: bool = False,
                    created_before: float | None = None
                    ) -> tuple[list[taskq.Task], dict[int, str]]:
        """The next tasks to dispatch with the Modal executor on, in
        queue order, each with where it runs ("modal" / "local"), at most
        free_modal + free_local of them (`free` overall). A task that has
        to run here waits for a local slot without holding up the ones
        behind it that can go to Modal."""
        from backend import executor_modal
        modal_up = executor_modal.available()
        if not modal_up and self._once_per("modal-missing", 300.0):
            _log_error("[leader] analyze_r2 not deployed — analyses run "
                       "on this box under the local limit "
                       f"({taskq.local_running_limit(kind)})")
        head: list[taskq.Task] = []
        targets: dict[int, str] = {}
        seen: set[int] = set()
        n_modal = n_local = 0
        # (Only those that may go now: one that waits for its next attempt
        # must not stand in the place of the ones behind it.)
        for t in ts.queued(kind, limit=free + 50, due=True, probe=probe,
                           created_before=created_before):
            seen.add(t.id)
            if len(head) >= free:
                break
            if self._fits_modal(t) and modal_up:
                if n_modal < free_modal:
                    n_modal += 1
                    head.append(t)
                    targets[t.id] = "modal"
            elif n_local < free_local:
                n_local += 1
                head.append(t)
                targets[t.id] = "local"
        if len(self._modal_ok) > 4 * (len(seen) + 50):
            # (Not over the dict itself: the reaper asks _fits_modal too.)
            self._modal_ok = {k: self._modal_ok[k] for k in seen
                              if k in self._modal_ok}
        return head, targets

    def _fits_modal(self, t: taskq.Task) -> bool:
        """Can this analysis go to Modal (executor_modal.job_eligible)?"""
        from backend import executor_modal
        ok = self._modal_ok.get(t.id)
        if ok is None:
            try:
                ok = executor_modal.job_eligible(jobs.store.get(t.job_id))
            except Exception:
                ok = False
            self._modal_ok[t.id] = ok
        return ok

    def _spawn(self, ts: Any, task: taskq.Task) -> None:
        """Outside the claim's transaction. A spawn that fails never ran:
        back to the queue without spending the attempt (attempts itself
        is never lowered — it is the fencing token)."""
        try:
            self._executors[task.kind].spawn(task)
        except Exception as e:
            _log(f"[leader] starting task {task.id} ({task.kind} of job "
                 f"{task.job_id}) failed: {type(e).__name__}: {e} — "
                 "back to the queue")
            ts.requeue(task.id, expect_states=("dispatching",),
                       attempts=task.attempts, delay_s=10.0, free=True,
                       unstarted=True, error_code=taskq.INFRA,
                       last_error=f"spawn failed: {e}")

    def update_positions(self, ts: Any,
                         holds: dict[str, str] | None = None) -> bool:
        """queue_positions = the queued tasks' places per kind (1-based,
        dispatch order), with hint 'capacity' where a gate holds them.
        Written only when something changed. True if written."""
        holds = holds or {}
        rows: list[tuple[str, str, int, str | None]] = []
        seen: dict[str, int] = {}
        kinds = self.kinds()
        for job_id, kind in ts.waiting():
            if kind not in kinds:
                continue
            seen[kind] = seen.get(kind, 0) + 1
            rows.append((job_id, kind, seen[kind], holds.get(kind)))
        sig = tuple(rows)
        if sig == self._pos_sig:
            return False
        ts.write_positions(rows)
        self._pos_sig = sig
        return True

    # ── reaper ───────────────────────────────────────────────────────

    def _reap_loop(self) -> None:
        while not self._stop.wait(REAPER_PERIOD_S):
            if self._leading.is_set():
                self._guard("reaper", self.reap_once)

    def reap_once(self, force: bool = False) -> int:
        """Requeue (or bury) tasks whose lease ran out, and give up tasks
        held longer than their hold. Not within CLEO_REAPER_GRACE_S of
        taking over (unless force): running workers get a full lease to
        heartbeat again; what the process before this one left behind is
        taken over at once. Returns how many tasks it moved."""
        ts = jobs.task_store()
        lost = self._take_over(ts)
        held = 0
        since = self.leader_since
        if force or (since is not None and time.monotonic() - since
                     >= taskq.reaper_grace_s()):
            now = time.time()
            for t in ts.expired(now):
                why = "lease expired (" + (
                    "never claimed by a worker)" if t.state == "dispatching"
                    else "no heartbeat)")
                if self._take_back(ts, t, now, why):
                    lost.append((t, why))
            held = self._expire_held(ts, now)
        for t, why in lost:
            # Its Modal call (if any) has nobody waiting for it any more.
            # Last: a Modal that doesn't answer takes minutes per call, and
            # the next attempts are on their way by now (a stop of this one
            # never stops them: modal_analyze.stop_token).
            _stop_modal(t, why, settled=False)
        return len(lost) + held

    def _take_over(self, ts: Any) -> list[tuple[taskq.Task, str]]:
        """Start again what the process before this one had in hand. Every
        deploy ends one in the middle of its work; nobody goes on with that,
        and its lease and our grace would keep the video standing for four
        minutes. Once a heartbeat is missing, to be sure (were it alive
        after all, the fence would stop it).

        A deploy costs no attempt; a crash does, for the task itself may be
        the reason. After its first one it waits for lease and grace as
        ever: a server that dies every few minutes for another reason would
        use up the attempts of every video in its hands. The same after a
        few deploys (or whatever Railway gave a new id)."""
        lease = {"dispatching": taskq.start_timeout_s(),
                 "running": taskq.lease_s()}
        # (locked_until is the last word of whoever has it, plus the lease.)
        heard = time.time() - 1.5 * taskq.heartbeat_s()
        lost = []
        for t in ts.expired(heard + max(lease.values())):
            whose = taskq.left_behind(t.locked_by)
            if whose is None:
                continue
            free = (whose == "deploy"
                    and t.max_attempts < 2 * taskq.max_attempts())
            if not free and t.counted > 1:
                continue
            why = ("a deploy ended the process that had it"
                   if whose == "deploy" else "the process that had it is gone")
            if self._take_back(ts, t, heard + lease[t.state], why, free):
                lost.append((t, why))
        return lost

    def _take_back(self, ts: Any, t: taskq.Task, before: float, why: str,
                   free: bool = False) -> bool:
        """`t` goes back to the queue (or is dead, after its last attempt),
        unless its lease is good beyond `before` by now. `free`: at once,
        and it costs no attempt."""
        if t.locked_until is None or t.locked_until >= before:
            return False
        new = ts.requeue(
            t.id, expect_states=("dispatching", "running"),
            attempts=t.attempts,
            delay_s=0.0 if free else taskq.retry_backoff_s(t.counted),
            free=free,
            error_code=taskq.INTERRUPTED if free else "lease_expired",
            last_error=f"{why}; {t.locked_by}", expired_before=before)
        if new is None:
            return False
        line = (f"[reaper] task {t.id} ({t.kind} of job {t.job_id}, "
                f"attempt {t.attempts}/{t.max_attempts}): {why} → {new}")
        (_log_error if new == "dead" else _log)(line)
        return True

    def _outages(self, ts: Any, now: float
                 ) -> Iterator[tuple[str, str, float, Callable | None]]:
        """(who, kind, since, which): the outages that hold up tasks of
        `kind` now, all of them or those `which` says yes to."""
        out = {p: b.out_since for p in ("groq", "modal")
               if self._keeps_waiting(b := ts.breaker(p), now)}
        if "groq" in out:
            yield "groq", "ingest", out["groq"], None
        remote = taskq.executor("ingest") == "modal"
        if remote:
            from backend import executor_modal
            remote = executor_modal.available()
        if "modal" in out and remote:
            yield "modal", "ingest", out["modal"], self._fits_modal
        if "modal" in out and taskq.exports_wait_for_modal():
            yield "modal", "render", out["modal"], None
        if self._disk_since is not None:
            yield ("disk space (server_storage_full)", "ingest",
                   self._disk_since,
                   (lambda t: not self._fits_modal(t)) if remote else None)

    def _expire_held(self, ts: Any, now: float) -> int:
        """Give up what an outage has kept waiting for longer than its
        hold. That counts from when the outage began (Breaker.out_since,
        in the database: the next leader goes on counting) or, if later,
        from when the task began to wait (its upload, or first_wait_at:
        _provider_wait). So the time in our own line costs nobody a
        video."""
        n = 0
        for who, kind, since, which in self._outages(ts, now):
            hold = taskq.hold_s(kind)
            if now - since <= hold:
                continue
            for t in ts.held(kind, now - hold):
                if which is not None and not which(t):
                    continue
                if ts.requeue(t.id, expect_states=("queued",),
                              attempts=t.attempts, dead=True,
                              error_code=taskq.PROVIDER_HOLD,
                              last_error=f"waited for {who} longer than "
                                         f"{hold:.0f} s") is not None:
                    n += 1
                    _log_error(f"[{who.split()[0]}] task {t.id} ({kind} of "
                               f"job {t.job_id}) given up after waiting "
                               f"{hold:.0f} s for {who}")
        return n

    # ── finalizer ────────────────────────────────────────────────────

    def _finalize_loop(self) -> None:
        while not self._stop.is_set():
            self._finalize_wake.wait(FINALIZER_PERIOD_S)
            self._finalize_wake.clear()
            if self._stop.is_set() or not self._leading.is_set():
                continue
            self._guard("finalizer", self.finalize_once)

    def finalize_once(self, limit: int = 50) -> int:
        """Settle the terminal tasks (oldest first). A task whose
        side effects fail stays unfinalized and is tried again next
        tick (they are idempotent). Returns how many were settled."""
        ts = jobs.task_store()
        n = 0
        for t in ts.unfinalized(limit):
            try:
                if self._finalize(ts, t):
                    n += 1
            except Exception as e:
                if self._once_per(f"finalize:{t.id}", 60.0):
                    _log(f"[finalizer] task {t.id} ({t.kind} of job "
                         f"{t.job_id}) not settled yet: "
                         f"{errors.failure_summary(e)}\n"
                         f"{errors.failure_frames(e)}")
        return n

    def _finalize(self, ts: Any, t: taskq.Task) -> bool:
        if t.state == "succeeded":
            event = self.ops.finalize_success(t)
            return ts.mark_finalized(t.id, event=event)
        if t.state == "failed" and t.retryable:
            if taskq.is_provider(t.error_code):
                return self._provider_wait(ts, t)
            new = ts.requeue(t.id, expect_states=("failed",),
                             attempts=t.attempts,
                             delay_s=taskq.retry_backoff_s(t.counted),
                             free=(t.result or {}).get("free_retry") is True)
            if new is not None:
                _log(f"[finalizer] task {t.id} ({t.kind} of job {t.job_id}) "
                     f"failed ({t.error_code}, last error "
                     f"{len(t.last_error or '')} chars) → {new}"
                     + (f", attempt {t.attempts + 1} in "
                        f"{taskq.retry_backoff_s(t.counted):.0f} s"
                        if new == "queued" else ""))
            return new is not None
        _stop_modal(t, f"task {t.state}", settled=True)
        event = self.ops.finalize_terminal(t)
        return ts.mark_finalized(t.id, event=event)

    def _provider_wait(self, ts: Any, t: taskq.Task) -> bool:
        """A provider failure: the breaker learns about it, the task
        waits (taskq.provider_wait_s) without spending an attempt, in
        line as the page shows it — or, waiting past its hold, is given
        up (dead: the finalizer then refunds, an export goes back to
        review). The hold counts as in _expire_held: a task refused for
        the first time may have waited for an hour already, for others
        to find out. Twice the hold after it began to wait it ends
        whatever happened in between: a video the provider refuses while
        it serves the others."""
        now = time.time()
        provider = (t.error_code or "provider:").split(":", 1)[1] or "?"
        provider = "anthropic" if provider.startswith("anthropic") else provider
        retry_after = float((t.result or {}).get("retry_after_s") or 0.0)
        b = note_provider_failure(ts, provider, retry_after_s=retry_after,
                                  reason=t.last_error or t.error_code or "",
                                  spend_limit=provider == "anthropic")
        for other, probe in list(self._probes.items()):
            if other != provider and probe[:2] == (t.id, t.attempts):
                # It got no further than `provider`: `other` wasn't asked.
                self._unanswered.pop(other, None)
        first = t.first_wait_at or max(t.created_at, b.window_start or now)
        hold = taskq.hold_s(t.kind)
        if (now - max(first, b.out_since or 0.0) > hold
                or now - first > 2 * hold):
            new = ts.requeue(t.id, expect_states=("failed",),
                             attempts=t.attempts, dead=True,
                             error_code=taskq.PROVIDER_HOLD,
                             last_error=(f"gave up waiting for {provider} "
                                         f"after {now - first:.0f} s: "
                                         f"{t.last_error or ''}"))
            if new is not None:
                _log_error(f"[{provider}] task {t.id} ({t.kind} of job "
                           f"{t.job_id}) given up after waiting "
                           f"{now - first:.0f} s")
            return new is not None
        # Before it is in line again: nobody else writes the job now.
        jobs.store.patch_status(t.job_id, ("processing",), progress=0.0,
                                **errors.stage("queued"))
        wait = taskq.provider_wait_s(t.provider_waits, retry_after)
        new = ts.requeue(t.id, expect_states=("failed",),
                         attempts=t.attempts, delay_s=wait, free=True,
                         provider_wait=True, wait_since=first,
                         unstarted=t.error_code == taskq.PROVIDER_MODAL)
        if new is not None:
            _log(f"[{provider}] task {t.id} (job {t.job_id}) waits "
                 f"{wait:.0f} s for {provider} ({t.error_code}, retry "
                 f"after {retry_after:.0f} s)")
        return new is not None

    # ── maintenance ──────────────────────────────────────────────────

    def _periodic_loop(self, apart: bool = False) -> None:
        while not self._stop.wait(1.0):
            since = self.leader_since
            now = time.monotonic()
            for job in self.ops.periodic():
                # (Asked before each one: the one before it may have taken
                # minutes, and another process may lead by now.)
                if (since is None or not self._leading.is_set()
                        or self._stop.is_set()):
                    break
                if job.apart != apart:
                    continue
                due = self._periodic_due.setdefault(job.name,
                                                    since + job.first_s)
                if now < due:
                    continue
                self._periodic_due[job.name] = now + job.period_s
                self._guard(job.name, job.fn)

    def _apart_loop(self) -> None:
        self._periodic_loop(apart=True)


# ── provider breakers ────────────────────────────────────────────────


def note_provider_failure(ts: Any, provider: str, *,
                          retry_after_s: float | None = None,
                          reason: str = "", spend_limit: bool = False
                          ) -> taskq.Breaker:
    """Count a failure of `provider` (provider_state) and open its
    breaker by taskq.breaker_failure's rules; an Anthropic spend limit
    opens it for an hour. Logs the opening at ERROR."""
    opened = [False]
    now = time.time()

    def fn(b: taskq.Breaker) -> taskq.Breaker:
        new, did = taskq.breaker_failure(
            b, now, retry_after_s=retry_after_s,
            open_for_s=3600.0 if spend_limit else None, reason=reason)
        opened[0] = did
        return new
    b = ts.update_breaker(provider, fn)
    if opened[0]:
        until = time.strftime("%H:%M:%SZ", time.gmtime(b.open_until or now))
        if provider == "anthropic":
            _log_error(f"[llm] SPEND LIMIT REACHED — breaker open until "
                       f"{until}: analyses wait (CLEO_LLM_OUTAGE_POLICY="
                       f"{taskq.llm_outage_policy()}), renders skip hooks "
                       f"and captions ({reason[:200]})")
        elif provider == "modal":
            _log_error(f"[modal] UNAVAILABLE — breaker open until {until} "
                       f"({reason[:200]})")
        else:
            _log_error(f"[{provider}] BREAKER OPEN until {until} (open "
                       f"#{b.opens}; {reason[:200]})")
    return b


def note_provider_success(ts: Any, provider: str) -> None:
    """A task the provider served: its breaker closes, backoff reset."""
    now = time.time()

    def fn(b: taskq.Breaker) -> taskq.Breaker | None:
        if b.opens == 0 and b.failures == 0 and b.open_until is None:
            return None
        if b.state(now) == "open":
            return None   # an older task: doesn't prove it is back
        _log(f"[{provider}] breaker closed (the provider served a task)")
        return taskq.breaker_success(b, now)
    ts.update_breaker(provider, fn)
