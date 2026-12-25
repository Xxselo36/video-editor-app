"""WP4 worker: one attempt of one task. The same code for the `local`
executor (a thread of the leader, backend/leader.py) and — from phase
P1 — a Modal function.

  1. Claim, fenced by the task's attempts: no row → fenced out, done.
  2. Deploy skew: a payload protocol other than WORKER_PROTOCOL − 1 / ,
     or a database schema older than taskq.REQUIRED_SCHEMA → a retryable
     failure (and an ERROR line).
  3. Heartbeat thread: renews the lease every CLEO_TASK_HEARTBEAT_S. A
     heartbeat that finds the task taken away (requeued after a lost
     lease, re-claimed, its job deleted) cancels the work; a database
     that doesn't answer is ridden out — never aborted on connectivity
     alone.
  4. Workspace <CLEO_TMP_ROOT>/jobs/{job}/a{attempt} (render:
     render-a{attempt}), wiped at the start, removed at the end.
  5. The work — ingest: fetch the upload, the length gate (charged here
     when POST /jobs couldn't know the length), analyze_only, store
     mezz / proxy / preview (CLEO_EXECUTOR_INGEST=modal: everything after
     the length gate in one Modal call, backend/executor_modal.py — this
     attempt waits for it with its heartbeat, fence and commit
     unchanged); render: pipeline.render_to_keys (today's
     render, on Modal when configured) with the post caption written
     next to it. The fence is checked again before every upload.
  6. Progress: at most one write a second, merged into the job row, only
     while it is 'processing' (never after a terminal status).
  7. Commit: the task succeeded AND the job's new state (awaiting_review
     / done) in one transaction, only while this attempt holds the task.
     Fenced out → nothing written, nothing deleted: every attempt writes
     the same keys, and the winner's rows point at them.
  8. Failure: the error class (backend/taskq.py) and what the finalizer
     needs (the job's message and code, refund or not, the processed
     length) — the worker never writes a job's error state; the
     finalizer decides between another attempt and the end.

The heavy steps are looked up through bind() — the local executor binds
the API process's own functions (backend/main.py), so the queue runs the
very code the WP1 path runs.
"""
from __future__ import annotations

import inspect
import json
import math
import os
import random
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from backend import costs, db, errors, exports, jobs, llm, media, taskq
from backend import length_cap
from backend import doc as edit_doc
from backend import uploads as upl

WORKER_PROTOCOL = taskq.WORKER_PROTOCOL


# ── what the worker calls ────────────────────────────────────────────


def _default_analyze_only() -> Callable[..., dict]:
    from backend import pipeline
    return pipeline.analyze_only


def default_tmp_root() -> Path:
    """CLEO_TMP_ROOT, default <work root>/tmp (backend/main.py _TMP_ROOT)."""
    return Path(os.environ.get("CLEO_TMP_ROOT", "").strip()
                or str(media.work_root() / "tmp"))


def probe_duration(path: str) -> float | None:
    """Length of a local file in seconds (backend/main.py
    _probe_duration: the header, else the last packet's timestamp)."""
    from src.ffmpeg_utils import (get_ffprobe_path, last_packet_s,
                                  upload_input)

    def _cmd(*args: str) -> list[str]:
        return [get_ffprobe_path(), "-v", "error", *args, *upload_input(path)]

    try:
        r = subprocess.run(_cmd("-show_entries", "format=duration", "-of",
                                "default=noprint_wrappers=1:nokey=1"),
                           capture_output=True, text=True, timeout=30)
        dur = _to_float(r.stdout.strip()) if r.returncode == 0 else 0.0
    except (OSError, subprocess.TimeoutExpired):
        dur = 0.0
    if dur > 0:
        return dur
    try:
        return last_packet_s(_cmd("-show_entries", "packet=pts_time",
                                  "-of", "csv=p=0"), 180) or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def probe_picture(path: str) -> "length_cap.Picture | None":
    """The picture of a local file (backend/length_cap.py picture_of of
    its ffprobe streams): the class of an upload POST /jobs left open."""
    return length_cap.picture_of(length_cap.probe_streams(path))


_resolvers: dict[str, Callable[[], Any]] = {
    "analyze_only": _default_analyze_only,
    "probe_duration": lambda: probe_duration,
    "probe_picture": lambda: probe_picture,
    "tmp_root": default_tmp_root,
}


def bind(**resolvers: Callable[[], Any]) -> None:
    """Replace what the worker calls: each value is a zero-argument
    function returning the implementation (looked up per call)."""
    _resolvers.update(resolvers)


def _get(name: str) -> Any:
    return _resolvers[name]()


def _pipeline() -> Any:
    from backend import pipeline
    return pipeline


# ── small helpers (the WP1 path has its own in backend/main.py) ──────


def _to_float(value: Any) -> float:
    """backend/main.py _to_float: 0.0 for junk (also an integer too large
    for a float)."""
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return v if v == v else 0.0


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return float(default)


def _plain(n: float) -> float | int:
    return int(n) if float(n).is_integer() else n


def _max_minutes(light: bool = False) -> float:
    """backend/main.py _max_minutes: the cap of the class
    (backend/length_cap.py)."""
    return length_cap.minutes(light)


def _too_long(seconds: float | None, light: bool = False) -> bool:
    """backend/main.py _too_long: a cap <= 0 means no cap."""
    return length_cap.too_long(seconds, light)


def limit_to_length(settings: dict, seconds: float) -> dict:
    """settings["_max_seconds"] no higher than `seconds` (the length the
    job was admitted / charged and its disk reserved for) + the true-up
    tolerance, billed or not. That length is the container header or the
    browser's reading — the uploader's claim — so without the cut a file
    claiming 10 s but holding an hour would be normalized (and its disk
    filled) in full. The analysis stops there (pipeline: -t on the
    precheck, the mezz and the proxy; everything after works from the
    mezz)."""
    from backend import accounts
    cap = math.ceil(max(float(seconds), 0.0)) + accounts.TRUE_UP_TOLERANCE_S
    try:
        cur = float(settings.get("_max_seconds") or 0) or None
    except (TypeError, ValueError):
        cur = None
    settings["_max_seconds"] = cap if cur is None else min(cur, cap)
    return settings


def _cap_settings(settings: dict) -> dict:
    """backend/main.py _cap_settings: _max_seconds no higher than the cap
    of the job's class."""
    return length_cap.cap_settings(settings)


def _accepts(fn: Callable, name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is p.VAR_KEYWORD
                                 for p in params.values())


def _log(line: str) -> None:
    print(line, flush=True)


def _log_error(line: str) -> None:
    print(line, flush=True)
    import logging
    logging.getLogger("backend.worker").error(line)


def _capture(exc: BaseException, **tags: Any) -> None:
    try:
        from backend import observability
        observability.capture(exc, **tags)
    except Exception:
        pass


_DB_RETRY_S = 180.0
_DB_RETRY_DELAY_S = 1.0


def _db_retry(job_id: str, what: str, fn: Callable[..., Any], /,
              *args: Any, **kwargs: Any) -> Any:
    """fn(), tried again while the database is unavailable
    (db.is_transient) for up to _DB_RETRY_S."""
    deadline = time.monotonic() + _DB_RETRY_S
    delay = _DB_RETRY_DELAY_S
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            left = deadline - time.monotonic()
            if not db.is_transient(e) or left <= 0:
                raise
            _log(f"[job {job_id}] {what}: database unavailable "
                 f"({errors.failure_summary(e)}) — trying again for up to "
                 f"{left:.0f} s")
            time.sleep(min(delay, left))
            delay = min(delay * 2, 15.0)


class MediaTransferError(RuntimeError):
    """Fetching the upload / storing results failed: ours (refunded)."""


class AnalysisRefused(Exception):
    """The length gate refuses the upload before transcribing it."""

    def __init__(self, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.code = code
        self.params = extra   # the job's error_params
        self.text = (json.dumps({"detail": code, **extra},
                                separators=(",", ":"))
                     if extra else code)


class _SpendLimitHold(Exception):
    """Anthropic's spend limit during the analysis: the task waits
    (CLEO_LLM_OUTAGE_POLICY=hold) instead of committing a result without
    the LLM steps."""


class _SourceGone(FileNotFoundError):
    """The render source (mezz) is gone: rendering can't help."""


# ── disk guard ───────────────────────────────────────────────────────


class DiskGuardTripped(OSError):
    """Free space on the analysis disk fell under the floor mid-analysis
    (DiskGuard). Worded like a real ENOSPC, so it fails exactly like one
    (server_storage_full, ours: refunded)."""


# How often a guard asks `halt` when its disk check is off
# (CLEO_DISK_GUARD_S=0): a stop never depends on that setting.
_HALT_BEAT_S = 2.0


class DiskGuard:
    """Defence in depth under the disk reservation (backend/main.py
    _disk_need): while an analysis runs, a thread checks the free space
    of `root` every CLEO_DISK_GUARD_S (2 s). Under `floor` bytes it
    trips: this job's ffmpeg processes (children of this process whose
    command line names its workspace `ws`) are killed at once, and
    check() / cancel_check() / the wrapped progress callback make the
    analysis stop at its next step — the job fails with
    server_storage_full instead of filling the volume for every other
    job. `with DiskGuard(...) as guard:`; error(exc) is the exception to
    report for a failure (DiskGuardTripped once tripped).

    `halt` (optional): another reason to stop, asked on the same beat —
    the job was deleted, its task taken away. Once it says so, this
    job's ffmpeg processes are killed the same way (a long normalize
    encode checks nothing) and cancel_check() / the progress callback
    stop it (InterruptedError: not a disk failure). SmartCam's own
    passes run in this process: they ask cancel_check() on every
    frame. Watched with the disk check off too (every _HALT_BEAT_S).

    Tripped or halted is for good: from then on every beat kills this
    job's ffmpeg processes again — what it starts after the first kill
    (a fallback encode, the proxy) until stop()."""

    def __init__(self, job_id: str, ws: Path | str, root: Path | str,
                 floor: float, interval: float | None = None,
                 halt: Callable[[], bool] | None = None) -> None:
        self.job_id = job_id
        self.ws = str(ws)
        self.root = str(root)
        self.floor = float(floor)
        self.interval = (_env_float("CLEO_DISK_GUARD_S", 2.0)
                         if interval is None else interval)
        self.free_at_trip: float | None = None
        self._tripped = threading.Event()
        self._halt = halt
        self._halted = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _beat(self) -> float:
        """The watcher's beat: the disk check's, else the halt's own
        (0: no watcher)."""
        if self.interval > 0:
            return self.interval
        return _HALT_BEAT_S if self._halt is not None else 0.0

    def start(self) -> "DiskGuard":
        if self._beat() > 0 and self._thread is None:
            self._thread = threading.Thread(
                target=self._loop, name=f"disk-guard-{self.job_id}",
                daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        """Idempotent."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def __enter__(self) -> "DiskGuard":
        return self.start()

    def __exit__(self, *_exc: Any) -> None:
        self.stop()

    def _loop(self) -> None:
        beat = self._beat()
        stopped = False
        while True:
            if stopped:
                self._kill_children("disk guard" if self._tripped.is_set()
                                    else "stopped")
            else:
                # (the first kill is halt_due's / poll's own)
                stopped = (self.halt_due()
                           or (self.interval > 0 and self.poll()))
            if self._stop.wait(beat):
                return

    def halt_due(self) -> bool:
        """`halt` asked once more; True (for good) once it said so — this
        job's ffmpeg processes are killed then."""
        if self._halted.is_set():
            return True
        if self._halt is None:
            return False
        try:
            due = bool(self._halt())
        except Exception:
            return False
        if due:
            self._halted.set()
            _log(f"[job {self.job_id}] stopping this analysis: its job "
                 "was deleted or its task taken over")
            self._kill_children("stopped")
        return due

    @property
    def tripped(self) -> bool:
        return self._tripped.is_set()

    def poll(self) -> bool:
        """One check of the free space; True when (now) tripped."""
        if self._tripped.is_set():
            return True
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            return False
        if free >= self.floor:
            return False
        self.free_at_trip = float(free)
        self._tripped.set()
        _log_error(f"[job {self.job_id}] disk guard: {free / 1e9:.2f} GB "
                   f"free on {self.root}, under the {self.floor / 1e9:.2f} "
                   "GB floor — stopping this analysis")
        self._kill_children("disk guard")
        return True

    def _kill_children(self, why: str) -> None:
        try:
            import psutil
        except ImportError:
            return
        try:
            children = psutil.Process().children(recursive=True)
        except Exception:
            return
        for p in children:
            try:
                if self.ws in " ".join(p.cmdline()):
                    p.kill()
                    _log(f"[job {self.job_id}] {why}: killed "
                         f"{p.name()} ({p.pid})")
            except Exception:
                pass

    def error(self, exc: BaseException | None = None) -> BaseException:
        """What to report for a failure: DiskGuardTripped once tripped
        (whatever the killed step raised), else `exc`."""
        if not self._tripped.is_set():
            assert exc is not None
            return exc
        free = (self.free_at_trip or 0.0) / 1e9
        return DiskGuardTripped(
            28, f"No space left on device: disk guard — {free:.2f} GB "
                f"free, under the {self.floor / 1e9:.2f} GB floor")

    def check(self) -> None:
        """Raise DiskGuardTripped when tripped."""
        if self._tripped.is_set():
            raise self.error()

    def cancel_check(self, other: Callable[[], bool] | None = None
                     ) -> Callable[[], bool]:
        """A cancel_check for analyze_only: tripped, halted, or `other`."""
        return lambda: (self._tripped.is_set() or self._halted.is_set()
                        or bool(other and other()))

    def progress(self, cb: Callable[[Any, float], None]
                 ) -> Callable[[Any, float], None]:
        """`cb`, raising DiskGuardTripped first once tripped
        (InterruptedError once halted)."""
        def wrapped(msg: Any, pct: float) -> None:
            self.check()
            if self._halted.is_set():
                raise InterruptedError("Cancelled")
            cb(msg, pct)
        return wrapped


# ── progress ─────────────────────────────────────────────────────────


class ProgressWriter:
    """progress_cb of a task: at most one write per
    CLEO_PROGRESS_INTERVAL_S (1 s), the newest tick written when the
    interval ends, merged into the job (store.patch_status) only while
    it is 'processing' — so a late tick of a zombie attempt can never
    overwrite a result. close() before the commit.

    The progress it writes never goes down within the attempt (one
    writer each): the analysis' steps report up to 90 before its cleanup
    reports 85, a local transcription counts 90 × its own share — the
    page shows the job's percent, and one opened fresh (a reload, another
    device) must not show less than before. A retry starts over (its
    start writes 1)."""

    def __init__(self, job_id: str, interval: float | None = None) -> None:
        self.job_id = job_id
        self.interval = (_env_float("CLEO_PROGRESS_INTERVAL_S", 1.0)
                         if interval is None else interval)
        self._lock = threading.Lock()
        self._last = float("-inf")
        self._pending: tuple[str, float] | None = None
        self._timer: threading.Timer | None = None
        self._closed = False
        # The highest progress reported so far (-1: none yet).
        self._top = -1.0

    def __call__(self, msg: str, pct: float) -> None:
        with self._lock:
            if self._closed:
                return
            if pct is not None and pct >= 0:
                self._top = pct = max(self._top, pct)
            self._pending = (msg, pct)
            wait = self._last + self.interval - time.monotonic()
            if wait > 0:
                if self._timer is None:
                    self._timer = threading.Timer(wait, self._flush)
                    self._timer.daemon = True
                    self._timer.start()
                return
        self._flush()

    def _flush(self) -> None:
        with self._lock:
            self._timer = None
            if self._closed or self._pending is None:
                return
            msg, pct = self._pending
            self._pending = None
            self._last = time.monotonic()
            # message, plus stage / stage_params for a StageMessage.
            fields: dict[str, Any] = errors.stage_fields(msg)
            if pct is not None and pct >= 0:
                fields["progress"] = pct
            try:
                jobs.store.patch_status(self.job_id, ("processing",),
                                        **fields)
            except Exception as e:
                # (never the message: Postgres quotes the row it failed
                # on — here the progress text, words of the transcript)
                _log(f"[job {self.job_id}] progress write failed: "
                     f"{errors.failure_summary(e)}")

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._pending = None
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()


# ── one attempt ──────────────────────────────────────────────────────


def local_call_id() -> str:
    return taskq.holder("local", threading.get_ident())


class Attempt:
    """The claimed task of this run: fence, heartbeat, commit, failure."""

    def __init__(self, ts: Any, task: taskq.Task, call_id: str,
                 stop: threading.Event | None = None) -> None:
        self.ts = ts
        self.task = task
        self.call_id = call_id
        self.stop = stop or threading.Event()
        self.fenced = threading.Event()
        self._hb_stop = threading.Event()
        self._hb: threading.Thread | None = None
        self._db_down_logged = 0.0
        self._served: set[str] = set()

    def cancelled(self) -> bool:
        """cancel_check of the pipeline: fenced out, or shutting down."""
        return self.fenced.is_set() or self.stop.is_set()

    # heartbeat / fence

    def beat(self) -> bool:
        """Renew the lease. False: fenced out (and the work is
        cancelled). A database error is not a fence: keep working."""
        t = self.task
        try:
            ok = self.ts.heartbeat(t.id, t.attempts, taskq.lease_s())
        except Exception as e:
            now = time.monotonic()
            if now - self._db_down_logged > 60:
                self._db_down_logged = now
                _log(f"[worker] task {t.id}: heartbeat failed "
                     f"({errors.failure_summary(e)}) — working on")
            return True
        if not ok and not self.fenced.is_set():
            self.fenced.set()
            _log(f"[worker] task {t.id} ({t.kind} of job {t.job_id}, "
                 f"attempt {t.attempts}) was taken away (lease lost, "
                 "re-dispatched or its job deleted) — stopping, "
                 "committing nothing")
        return ok

    def fence_ok(self) -> bool:
        """Before an upload: still ours?"""
        return self.beat() and not self.stop.is_set()

    def start_heartbeat(self) -> None:
        def loop() -> None:
            while not self._hb_stop.wait(taskq.heartbeat_s()):
                if not self.beat():
                    return
        self._hb = threading.Thread(target=loop, daemon=True,
                                    name=f"heartbeat-{self.task.id}")
        self._hb.start()

    def stop_heartbeat(self) -> None:
        self._hb_stop.set()
        if self._hb is not None:
            self._hb.join(5.0)

    def served(self, provider: str) -> None:
        """`provider` did its part of this attempt. If somebody waits to
        hear that it is back (leader._room), they hear it now, not when an
        hour's video is done. Only the first time: what this attempt does
        later says nothing new about it. Never fails the work."""
        if provider in self._served:
            return
        self._served.add(provider)
        from backend.leader import note_provider_success
        try:
            if self.ts.breaker(provider).opens:
                note_provider_success(self.ts, provider)
        except Exception as e:
            _log(f"[worker] task {self.task.id}: noting that {provider} is "
                 f"back failed: {errors.failure_summary(e)}")

    # outcomes

    def fail(self, code: str, message: str, retryable: bool,
             result: dict[str, Any] | None = None) -> dict[str, Any]:
        t = self.task
        if self.fenced.is_set():
            return {"skipped": "fenced"}
        try:
            ok = _db_retry(t.job_id, "reporting the failure",
                           self.ts.report_failure, t.id, t.attempts, code,
                           message, retryable, result or {})
        except Exception as e:
            # The lease runs out; the reaper takes the task back.
            _log_error(f"[worker] task {t.id}: failure ({code}) could not "
                       f"be reported: {errors.failure_summary(e)} — the "
                       "reaper retries it")
            return {"failed": code, "reported": False}
        if not ok:
            return {"skipped": "fenced"}
        return {"failed": code}

    def commit(self, result: dict[str, Any] | Callable[[], dict[str, Any]],
               job_expect: tuple[str, ...],
               job_change: dict[str, Any] | Callable[[Any], Any]) -> str:
        t = self.task
        first = [True]

        def attempt() -> str:
            out = self.ts.commit_success(t.id, t.attempts, result, t.job_id,
                                         job_expect, job_change)
            if out == "fenced" and not first[0]:
                # A retry after a commit whose answer got lost finds it.
                cur = self.ts.get(t.id)
                if (cur is not None and cur.state == "succeeded"
                        and cur.attempts == t.attempts):
                    return "ok"
            first[0] = False
            return out
        try:
            return _db_retry(t.job_id, "committing", attempt)
        except Exception as e:
            _log_error(f"[worker] task {t.id}: commit failed: "
                       f"{errors.failure_summary(e)}")
            raise


def run(kind: str, task_id: int, job_id: str, attempt: int,
        v: int | None = None, *, call_id: str | None = None,
        stop: threading.Event | None = None) -> dict[str, Any]:
    """One attempt of task `task_id` (see the module doc). Returns what
    happened: {"committed": True}, {"failed": code} or {"skipped":
    "fenced"}."""
    ts = jobs.task_store()
    cid = call_id or local_call_id()
    task = _db_retry(job_id, "claiming", ts.worker_claim, task_id, attempt,
                     cid, taskq.lease_s())
    if task is None:
        _log(f"[worker] task {task_id} attempt {attempt}: fenced out before "
             "it started — nothing to do")
        return {"skipped": "fenced"}
    ctx = Attempt(ts, task, cid, stop)
    ctx.start_heartbeat()
    try:
        version = WORKER_PROTOCOL if v is None else int(v)
        if version not in (WORKER_PROTOCOL - 1, WORKER_PROTOCOL):
            line = (f"[worker] PROTOCOL MISMATCH: task {task_id} speaks "
                    f"v{version}, this worker v{WORKER_PROTOCOL - 1}–"
                    f"v{WORKER_PROTOCOL} (deploy skew)")
            _log_error(line)
            return ctx.fail(taskq.PROTOCOL_MISMATCH, line, True)
        schema = ts.schema_version()
        if schema < taskq.REQUIRED_SCHEMA:
            line = (f"[worker] SCHEMA BEHIND: the database is at v{schema}, "
                    f"this worker needs v{taskq.REQUIRED_SCHEMA}")
            _log_error(line)
            return ctx.fail(taskq.SCHEMA_BEHIND, line, True)
        if kind == "ingest":
            return _ingest(ctx)
        if kind == "render":
            return _render(ctx)
        return ctx.fail(taskq.INFRA, f"unknown task kind {kind!r}", False)
    except Exception as e:
        # (never the message: a database error can quote a row's data)
        _log_error(f"[worker] task {task_id} ({kind} of job {job_id}): "
                   f"worker error {errors.failure_summary(e)}\n"
                   f"{errors.failure_frames(e)}")
        return ctx.fail(taskq.INFRA, f"worker error: {type(e).__name__}: {e}",
                        True)
    finally:
        ctx.stop_heartbeat()


# ── workspace ────────────────────────────────────────────────────────


def workspace(job_id: str, sub: str) -> Path:
    return Path(_get("tmp_root")) / "jobs" / job_id / sub


def _fresh(path: Path) -> Path:
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _drop(path: Path) -> None:
    """rmtree the attempt's folder, and the job's when that empties it."""
    shutil.rmtree(path, ignore_errors=True)
    try:
        path.parent.rmdir()
    except OSError:
        pass


# ── ingest ───────────────────────────────────────────────────────────


def llm_degraded(ctx: Attempt, render: bool = False) -> bool:
    """Leave the LLM steps out? While the `anthropic` breaker is open: a
    render always (hooks and captions are optional); an analysis with
    CLEO_LLM_OUTAGE_POLICY=degrade, or once it waited past
    CLEO_LLM_HOLD_S. Half-open: the attempt probes normally."""
    if (ctx.task.payload or {}).get("degraded_llm"):
        return True
    try:
        b = ctx.ts.breaker("anthropic")
    except Exception:
        return False
    now = time.time()
    if b.state(now) != "open":
        return False
    if render or taskq.llm_outage_policy() == "degrade":
        return True
    return now - ctx.task.created_at > taskq.llm_hold_s()


def _fault_groq() -> None:
    """CLEO_FAULT_GROQ_429 (staging chaos, tests): 1 = every analysis,
    0.2 = one in five fails like a Groq 429 (retry-after
    CLEO_FAULT_GROQ_RETRY_AFTER, default 30 s)."""
    raw = os.environ.get("CLEO_FAULT_GROQ_429", "").strip()
    if not raw:
        return
    p = _to_float(raw)
    if p <= 0 or (p < 1 and random.random() >= p):
        return
    from backend.whisper_groq import GroqTranscriptionError
    err = GroqTranscriptionError("transcription_unavailable: Groq asked to "
                                 "retry (fault injected: CLEO_FAULT_GROQ_429)")
    err.retry_after_s = _env_float("CLEO_FAULT_GROQ_RETRY_AFTER", 30.0)
    raise err


def _length_gate(ctx: Attempt, job: Any, input_path: str,
                 progress: Callable[[str, float], None],
                 measured: tuple[Any, ...] | None = None) -> dict:
    """backend/main.py _length_gate, retry-safe: an upload POST /jobs
    couldn't measure is measured here (too long → refused), metered ones
    charged — once: an earlier attempt's charge (the usage row) counts;
    a class POST /jobs left open is read from the copy. `measured`: the
    length — and ffprobe's streams, for the class — as measured
    elsewhere (the Modal container, on its copy) instead of probing
    `input_path`."""
    settings = dict(job.settings or {})
    measure = bool(settings.pop("_measure_length", False))
    charge = settings.pop("_charge", None)
    undecided = bool(settings.pop(length_cap.UNDECIDED_KEY, False))
    if measure or undecided:
        picture = (length_cap.picture_of(measured[1] if len(measured) > 1
                                         else None)
                   if measured is not None
                   else _get("probe_picture")(input_path))
        if picture is not None and picture.too_large:
            raise AnalysisRefused("picture_too_large",
                                  **picture.too_large_params)
        if undecided and length_cap.is_light(picture):
            settings[length_cap.LIGHT_KEY] = True
    # The class POST /jobs's probe found (heavy when it found none), or
    # the one just read.
    light = length_cap.job_is_light(settings)
    changed: dict[str, Any] = {}
    seconds: float | None = None
    if measure or undecided:
        progress(errors.stage_message("analyze.normalize",
                                      "Checking the video…"), 1)
        seconds = (measured[0] if measured is not None
                   else _get("probe_duration")(input_path))
        judged = (seconds if seconds or measure
                  else _to_float(getattr(job, "duration", None)) or None)
        if _too_long(judged, light):
            raise AnalysisRefused("video_too_long",
                                  max_minutes=_plain(_max_minutes(light)))
    if measure:
        if charge in ("enforce", "record") and job.owner_id:
            # The API process only (the length gate runs there): the
            # Modal image never loads accounts / access.
            from backend import access, accounts
            enforce = charge == "enforce"
            if seconds is None and enforce:
                raise AnalysisRefused("unreadable_video")
            if accounts.get_usage(job.id) is None:
                email = None
                try:
                    email = (accounts.get_user(job.owner_id) or {}).get("email")
                except Exception:
                    pass
                # Still ours (the probe can take minutes): a job deleted
                # meanwhile is not charged.
                if not ctx.fence_ok():
                    raise InterruptedError("fenced out before charging")
                try:
                    ent = accounts.charge(job.id, job.owner_id, seconds or 0.0,
                                          email=email, enforce=enforce)
                except accounts.SubscriptionRequired:
                    # no_access (subscription_required with billing on)
                    raise AnalysisRefused(
                        access.no_access_code(job.owner_id))
                except accounts.QuotaExceeded as e:
                    raise AnalysisRefused(
                        "quota_exceeded",
                        remaining_seconds=round(e.remaining_seconds),
                        needed_seconds=round(e.needed_seconds),
                        **errors.resets_at_param(
                            getattr(e, "resets_at", None)))
                if ent is not None:
                    changed["plan"] = access.job_plan(ent)
            if enforce:
                limit_to_length(settings, seconds or 0.0)
        if seconds:
            # Billed or not: the analysis stops at the measured length.
            limit_to_length(settings, seconds)
    _cap_settings(settings)
    if measure or charge or settings != (job.settings or {}):
        changed["settings"] = settings
    if changed:
        _db_retry(job.id, "saving the settings", jobs.store.update, job.id,
                  **changed)
    return settings


def _store_analysis(ctx: Attempt, job_id: str, res: dict,
                    progress: Callable[[str, float], None],
                    where: str) -> dict:
    """mezz / proxy / first preview and the extras into the job's store
    (pipeline.store_analysis_outputs, the Modal analysis stores through
    it too) — the fence re-checked before every upload."""

    def put(path: Any, key: str, ctype: str) -> int:
        if not ctx.fence_ok():
            raise InterruptedError("fenced out before storing results")
        try:
            return media.put_file(path, key, content_type=ctype, store=where)
        except Exception as e:
            raise MediaTransferError(
                f"storing {key} failed: {type(e).__name__}: {e}") from e
    stored = _pipeline().store_analysis_outputs(res, job_id, put, progress)
    return {"media_bytes": stored.pop("media_bytes"), "media_store": where,
            **stored}


# Failure classification: the one catalogue in backend/errors.py (the
# WP1 path in backend/main.py uses the same functions).
_analysis_error_code = errors.analysis_error_code
_is_infra_failure = errors.is_infra_failure


# What ffmpeg says of an input it can't read as media (its own words: a
# killed or out-of-memory ffmpeg, a full disk say something else).
_INVALID_INPUT = ("Invalid data found when processing input",
                  "moov atom not found")


# The normalize found no picture it can use (pipeline.UnusableMediaError,
# also rebuilt from a Modal analysis: executor_modal.rebuild_error keeps
# the code): none ffmpeg can decode, or only sound. The WP1 path's event
# uses the same codes (errors.UNUSABLE_MEDIA).
_UNUSABLE_MEDIA = errors.UNUSABLE_MEDIA


def _never_readable(t: Any, job_code: str | None, msg: str,
                    exc: BaseException | None = None) -> bool:
    """A file that is no video we can use, not an infrastructure failure
    to retry: the normalize found no picture ffmpeg can decode (or only
    sound: _UNUSABLE_MEDIA), or an ffmpeg failure (unreadable_video) on
    an upload that POST /jobs's probe couldn't read either (payload
    "unprobed") and that ffmpeg calls invalid data."""
    if getattr(exc, "code", None) in _UNUSABLE_MEDIA:
        return True
    return (job_code == "unreadable_video"
            and bool((t.payload or {}).get("unprobed"))
            and any(s in msg for s in _INVALID_INPUT))


def _refund_content_failure(exc: BaseException, code: str | None) -> bool:
    """errors.refund_content_failure with CLEO_NO_SPEECH_REFUND_S."""
    return errors.refund_content_failure(
        exc, code, _env_float("CLEO_NO_SPEECH_REFUND_S", 10.0))


def _processed_s(ws: Path) -> float | None:
    """The normalized file's length (a content failure's true-up)."""
    for name in ("normalized.mp4", "normalized_smartcam.mp4"):
        path = ws / name
        if path.exists():
            try:
                return _get("probe_duration")(str(path))
            except Exception as e:
                _log(f"[worker] duration probe failed: "
                     f"{errors.failure_summary(e)}")
                return None
    return None


def _taken_away(ctx: Attempt, exc: BaseException) -> bool:
    """Before a failure is reported: is the task still ours? Not when
    its Modal call was stopped on purpose (taskq.Stopped); else asked
    once more (a heartbeat) — the job deleted or the task taken over a
    moment ago, the stopped work's own error (ffmpeg killed, a workspace
    the delete removed) is nobody's failure."""
    return (isinstance(exc, taskq.Stopped) or ctx.fenced.is_set()
            or not ctx.beat())


def _ingest_failure(ctx: Attempt, exc: BaseException,
                    ws: Path) -> dict[str, Any]:
    t = ctx.task
    job_id = t.job_id
    if _taken_away(ctx, exc):
        return {"skipped": "fenced"}
    if isinstance(exc, InterruptedError) and ctx.cancelled():
        if ctx.fenced.is_set():
            return {"skipped": "fenced"}
        _log(f"[job {job_id}] analysis interrupted (shutting down) — "
             "retried by the next leader")
        return ctx.fail(taskq.INTERRUPTED, "interrupted: shutting down", True,
                        {"free_retry": True})
    if isinstance(exc, AnalysisRefused):
        _log(f"[job {job_id}] refused before analysis: {exc.text}")
        return ctx.fail(f"{taskq.REFUSED}:{exc.code}", exc.text, False,
                        {"refused": exc.code, "text": exc.text,
                         "params": exc.params})
    msg = str(exc)
    if "No space left on device" in msg:
        msg = "server_storage_full"
    job_code = _analysis_error_code(exc, msg)
    infra = _is_infra_failure(exc, msg) or isinstance(exc,
                                                      MediaTransferError)
    # The class, the codes and ffmpeg's own words — never the message
    # (it can hold what the upload carries; job.error keeps it).
    tb = errors.failure_frames(exc)
    remote_tb = getattr(exc, "_cleo_remote_tb", None)
    if remote_tb:
        tb += f"on Modal:\n{remote_tb}"
    _log(f"[job {job_id}] ANALYZE FAILED (task {t.id}, attempt "
         f"{t.attempts}/{t.max_attempts}): "
         f"{errors.failure_summary(exc, code=job_code or '-', infra=bool(infra))}"
         f"\n{tb}")
    if getattr(exc, "code", None) == errors.UPLOAD_MISSING:
        # The upload isn't there (expired, deleted under a live job):
        # every attempt would fetch nothing again — failed at once and
        # refunded, as _ingest's own check for a job without one.
        _capture(exc, job_id=job_id, phase="analyze")
        return ctx.fail(taskq.INFRA, "the upload is gone", False,
                        {"refund": True, "infra": True,
                         "job_code": "processing_interrupted",
                         "message": errors.public_text(
                             "processing_interrupted"),
                         "error": errors.UPLOAD_MISSING})
    result: dict[str, Any] = {"message": msg[:300], "error": msg[:2000],
                              "job_code": job_code, "infra": bool(infra)}
    if type(exc).__name__ == "ModalIngestError":
        # Why Modal didn't deliver (analyze_timeout / _stalled /
        # _unavailable / modal_failed): the analysis_failed event's code
        # when the job has none of its own (was "unknown").
        result["modal_code"] = getattr(exc, "modal_code", None)
    groq_error = None
    try:
        from backend.whisper_groq import GroqTranscriptionError
        groq_error = GroqTranscriptionError
    except Exception:
        pass
    if isinstance(exc, _SpendLimitHold):
        result.update(refund=True, infra=True, job_code=None)
        return ctx.fail(taskq.PROVIDER_ANTHROPIC,
                        f"anthropic spend limit: {exc}", True, result)
    if groq_error is not None and isinstance(exc, groq_error):
        result.update(refund=True,
                      retry_after_s=getattr(exc, "retry_after_s", None))
        return ctx.fail(taskq.PROVIDER_GROQ, msg, True, result)
    if type(exc).__name__ == "FunctionTimeoutError":
        result.update(refund=True)
        return ctx.fail(taskq.TIMEOUT, msg, False, result)
    if type(exc).__name__ == "ModalIngestError" and getattr(
            exc, "refused", False):
        # Modal didn't take the call: the next video would meet the same
        # wall. This one waits, no attempt spent, and the breaker keeps
        # the others back (leader._provider_wait).
        result.update(refund=True, infra=True)
        return ctx.fail(taskq.PROVIDER_MODAL, msg, True, result)
    if type(exc).__name__ == "ModalIngestError" and getattr(
            exc, "missing", False):
        # analyze_r2 isn't deployed: not the job's failure — back to the
        # queue for free; the dispatcher runs it here meanwhile
        # (executor_modal.available, the local limit and disk check).
        _log_error(f"[job {job_id}] analyze_r2 not deployed — the analysis "
                   "goes back to the queue and runs on this box")
        return ctx.fail(taskq.INFRA, msg, True,
                        {**result, "free_retry": True, "refund": True,
                         "infra": True})
    if type(exc).__name__ == "ModalIngestError" and getattr(
            exc, "timeout", False):
        # Modal's function timeout / no result within the deadline: as
        # the local timeout — the same input would hit it again: failed,
        # refunded, no retry.
        _capture(exc, job_id=job_id, phase="analyze")
        result.update(refund=True, infra=True)
        return ctx.fail(taskq.TIMEOUT, msg, False, result)
    if type(exc).__name__ == "ModalIngestError":
        # Modal took the call and didn't deliver (a crashed, preempted or
        # silent container): ours — another attempt, then failed and
        # refunded by the finalizer.
        _capture(exc, job_id=job_id, phase="analyze")
        result.update(refund=True, infra=True)
        return ctx.fail(taskq.INFRA, msg, True, result)
    _capture(exc, job_id=job_id, phase="analyze")
    if job_code == "no_speech":
        code, retryable = taskq.CONTENT_NO_SPEECH, False
    elif job_code == "no_audio":
        code, retryable = taskq.CONTENT_NO_AUDIO, False
    elif getattr(exc, "code", None) == "no_decoder":
        # A codec ffmpeg knows but this build can't decode
        # (pipeline.NoDecoderError): the same on every attempt, so no
        # retry — but ours (a build that lost a decoder fails every such
        # upload): refunded, and the event says infra (/status).
        code, retryable = taskq.INFRA, False
    elif _never_readable(t, job_code, msg, exc):
        # The file's fault, not ours: no retry (each one cost a container
        # start and minutes of "processing" for the same answer). Nothing
        # was transcribed: its minutes still go back (`infra` stays for
        # the refund below; the analysis_failed event says content).
        code, retryable = taskq.CONTENT, False
        result["infra"] = False
    elif infra:
        code, retryable = taskq.INFRA, True
    else:
        code, retryable = taskq.CONTENT, False
    result["refund"] = bool(infra or _refund_content_failure(exc, job_code))
    if not retryable and not db.is_transient(exc):
        # Charged by what was really processed (before the files go;
        # measured on Modal for a Modal analysis).
        result["processed_s"] = (exc._cleo_processed_s
                                 if hasattr(exc, "_cleo_processed_s")
                                 else _processed_s(ws))
    return ctx.fail(code, msg, retryable, result)


def _executor_modal() -> Any:
    from backend import executor_modal
    return executor_modal


def _modal_analyze() -> Any:
    from backend import modal_analyze
    return modal_analyze


def _merge_observer(obs: llm.Observer, state: Any) -> None:
    """The LLM observer state a Modal analysis reported, into `obs`."""
    if not isinstance(state, dict):
        return
    obs.skipped += [str(s) for s in state.get("skipped") or []]
    obs.failed += [tuple(f) for f in state.get("failed") or []
                   if isinstance(f, (list, tuple)) and len(f) == 2]
    obs.spend_limit = obs.spend_limit or bool(state.get("spend_limit"))
    obs.detail = obs.detail or str(state.get("detail") or "")


def _analyze_remote(ctx: Attempt, job: Any, source_key: str, where: str,
                    progress: Callable[[str, float], None],
                    obs: llm.Observer, degraded: bool
                    ) -> tuple[dict, dict, dict]:
    """CLEO_EXECUTOR_INGEST=modal: the length gate and the charge here,
    the analysis and the storing on Modal (backend/executor_modal.py).
    Returns (the analysis result, the stored fields, Modal's timings) —
    what the local path has after analyze_only + _store_analysis; raises
    what it would raise."""
    em = _executor_modal()
    if ctx.cancelled():
        raise InterruptedError("Cancelled")
    t = ctx.task
    payload = t.payload or {}
    gate = None
    js = job.settings or {}
    if js.get("_measure_length") or length_cap.job_is_undecided(js):
        # An upload POST /jobs couldn't measure, or whose class it
        # couldn't read: the container measures its own copy (and reads
        # its picture) before the heavy work and waits for this gate
        # (refusal, the charge, the class) — the upload never comes here.
        # (The admitted length cap rides along — the looser one while the
        # class is open; the gate's verdict can only lower it —
        # modal_analyze keeps the smaller.)
        settings = _cap_settings({k: v for k, v in js.items()
                                  if k not in ("_measure_length", "_charge")})
        settings.pop(length_cap.UNDECIDED_KEY, None)

        def gate(seconds: float | None, streams: Any = None) -> dict:
            return _length_gate(ctx, job, "", progress,
                                measured=(_to_float(seconds) or None,
                                          streams))
    else:
        settings = _length_gate(ctx, job, "", progress)
    seconds = (_to_float(payload.get("charged_s"))
               or _to_float(settings.get("_max_seconds")) or None)

    def spawned(call_id: str) -> None:
        ctx.ts.mark_spawned(t.id, t.attempts, call_id)

    def started() -> None:
        # Who waits for Modal need not wait for the end of this one.
        from backend.leader import note_provider_success
        note_provider_success(ctx.ts, "modal")

    out = em.analyze(
        job_id=job.id, source_key=source_key, settings=settings,
        token=_modal_analyze().attempt_token(t.id, t.attempts),
        degraded=degraded, seconds=seconds,
        size=_to_float(payload.get("size")) or None,
        progress=progress, cancel_check=ctx.cancelled, gate=gate,
        on_spawned=spawned, on_started=started)
    ctx.served("modal")     # it came back, with whatever: Modal took it
    costs.merge(out.get("usage") or {})
    # Billed like its time, whatever becomes of the result.
    costs.record_modal_egress((out.get("stored") or {}).get("media_bytes"))
    _merge_observer(obs, out.get("obs"))
    if isinstance(out.get("error"), dict):
        raise em.rebuild_error(out["error"])
    if ctx.cancelled():
        raise InterruptedError("Cancelled")
    if obs.spend_limit and not degraded:
        raise _SpendLimitHold(obs.detail or "spend limit")
    stored = dict(out.get("stored") or {})
    fields = {"media_bytes": dict(stored.pop("media_bytes", None) or {}),
              "media_store": where, **stored}
    # Stored by the container, not uploaded from here (GET /admin/costs'
    # egress estimate).
    costs.merge({"modal_stored_bytes": float(sum(
        v for v in fields["media_bytes"].values()
        if isinstance(v, (int, float))))})
    return dict(out["res"]), fields, dict(out.get("timings") or {})


# The steps of an analysis that begin with its transcript
# (pipeline.analyze_only).
_TRANSCRIBED = ("analyze.cleanup", "analyze.cuts")


def _ingest(ctx: Attempt) -> dict[str, Any]:
    t = ctx.task
    job_id = t.job_id
    store = jobs.store
    job = _db_retry(job_id, "reading the job", store.get, job_id)
    if job is None or job.status not in ("pending", "processing"):
        # Settled meanwhile (e.g. by the WP1 boot after a rollback):
        # nothing to do for this task.
        return ctx.fail(taskq.JOB_CHANGED, "the job isn't waiting for its "
                        f"analysis ({job.status if job else 'gone'})", False)
    source_key = job.source_ref()
    input_path = (job.input_path if job.input_path
                  and Path(job.input_path).exists() else None)
    if not input_path and not source_key:
        return ctx.fail(taskq.INFRA, "the upload is gone", False,
                        {"refund": True, "infra": True,
                         "job_code": "processing_interrupted",
                         "message": "Processing was interrupted. "
                                    "Please upload the video again.",
                         "error": "upload_missing"})
    where = media.store_of(job)
    # (This attempt's start: the time left of the analysis counts from it.)
    _db_retry(job_id, "starting", store.update_if, job_id,
              ("pending", "processing"), status="processing",
              **errors.stage_fields(errors.stage_message(
                  "analyze.normalize", "Starting…")), progress=1.0,
              analysis_started_at=time.time())
    ws = _fresh(workspace(job_id, f"a{t.attempts}"))
    writer = ProgressWriter(job_id)

    def progress(msg: Any, pct: float) -> None:
        if getattr(msg, "code", None) in _TRANSCRIBED:
            ctx.served("groq")
        writer(msg, pct)

    degraded = llm_degraded(ctx)
    obs = llm.Observer(skip=degraded)
    work_started = time.time()
    local_copy: list[Path] = []

    def _drop_local_copy(*_a: Any, **_k: Any) -> None:
        """Right after normalizing: the workspace copy of the upload
        isn't needed any more. (The upload itself — the object, a
        legacy file on the volume — stays until the finalizer: another
        attempt may need it.)"""
        for path in local_copy:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    remote = (t.executor == "modal"
              and _executor_modal().eligible(where, source_key, input_path))
    if remote and not _executor_modal().available():
        remote = False
        _log(f"[job {job_id}] analysed here: analyze_r2 not deployed")
    if t.executor == "modal" and not remote:
        _log(f"[job {job_id}] analysed here, not on Modal: its upload is "
             f"not an R2 object (media store {where})")
    remote_timings: dict[str, Any] | None = None
    # The disk guard watches this box's disk: only for a local analysis
    # (interval 0 = no watcher thread, never trips).
    guard = DiskGuard(job_id, ws, _get("tmp_root"),
                      _env_float("CLEO_MIN_FREE_GB", 1.0) * 1e9,
                      interval=0 if remote else None,
                      halt=None if remote else ctx.fenced.is_set)
    try:
        with costs.tracking(job_id, "analyze"), guard:
            try:
                _fault_groq()
                if remote:
                    res, stored, remote_timings = _analyze_remote(
                        ctx, job, source_key, where, progress, obs, degraded)
                else:
                    if not input_path:
                        progress(errors.stage_message("analyze.normalize",
                                                      "Fetching upload…"), 1)
                        copy = ws / ("source" + upl.upload_ext(source_key))
                        local_copy.append(copy)
                        try:
                            media.get_file(source_key, copy, store=where)
                        except Exception as e:
                            err = MediaTransferError(
                                f"fetching the upload failed: "
                                f"{type(e).__name__}: {e}")
                            if media.is_missing(e):
                                err.code = errors.UPLOAD_MISSING
                            raise err from e
                        input_path = str(copy)
                    if ctx.cancelled():
                        raise InterruptedError("Cancelled")
                    guard.check()
                    settings = _length_gate(ctx, job, input_path, progress)
                    analyze = _get("analyze_only")
                    extra: dict[str, Any] = {}
                    if _accepts(analyze, "on_normalized"):
                        extra["on_normalized"] = _drop_local_copy
                    if _accepts(analyze, "cancel_check"):
                        extra["cancel_check"] = guard.cancel_check(
                            ctx.cancelled)
                    with llm.observing(obs):
                        res = analyze(input_path=input_path,
                                      output_dir=str(ws), settings=settings,
                                      progress_cb=guard.progress(progress),
                                      **extra)
                    if ctx.cancelled():
                        raise InterruptedError("Cancelled")
                    guard.check()
                    if obs.spend_limit and not degraded:
                        raise _SpendLimitHold(obs.detail or "spend limit")
                    stored = _store_analysis(ctx, job_id, res, progress,
                                             where)
                    # uploaded from here (costs.LATEST)
                    costs.merge({"modal_stored_bytes": 0.0})
            except Exception as e:
                writer.close()
                if guard.tripped and not ctx.cancelled():
                    # Whatever the killed step raised: the disk was full.
                    e = guard.error(e)
                return _ingest_failure(ctx, e, ws)
            writer.close()
            fields = dict(
                status="awaiting_review",
                **errors.stage("analyze.done"),
                progress=100.0,
                segments=res["segments"],
                # preview/v1, unless the editor plays the proxy (then
                # none until a player falls back: GET /preview-video)
                **_pipeline().first_preview_fields(res["segments"], stored),
                subtitles=res["subtitles"],
                duration=res.get("duration", 0.0),
                cut_ranges=res.get("cut_ranges", []),
                language=res["language"],
                audio_warnings=res.get("audio_warnings", []),
                audio_levels=res.get("audio_levels", {}),
                scene_events=res.get("scene_events", []),
                # UX11: bonus clips only while the timeline is this one.
                analysis_segments_hash=exports.segments_hash(res["segments"]),
                **_pipeline().analysis_fields(res),
                **stored,
            )
            warnings = obs.warnings()
            if warnings:
                fields["processing_warnings"] = warnings
                _log(f"[job {job_id}] analysis without {', '.join(warnings)}")
            result = {"duration": float(res.get("duration") or 0.0),
                      "work_s": round(time.time() - work_started, 3),
                      "test": bool((job.settings or {}).get("_cost_test")),
                      "worker": ctx.call_id, "warnings": warnings,
                      "llm_ok": not obs.failed and not degraded}
            if remote:
                result["executor"] = "modal"
                result["modal_timings"] = remote_timings or {}
            # The doc's style is settled against the job as stored at the
            # commit (backend.doc.commit_change), in the same transaction.
            outcome = ctx.commit(result, ("processing",), edit_doc.commit_change(
                fields, res, prefs=edit_doc.load_prefs(job.owner_id)))
        if outcome == "ok":
            return {"committed": True}
        if outcome == "job_changed":
            return ctx.fail(taskq.JOB_CHANGED,
                            "the job left 'processing' before the commit",
                            False)
        return {"skipped": "fenced"}
    finally:
        writer.close()
        _drop(ws)


# ── render ───────────────────────────────────────────────────────────

# The post texts of 40 exports at once (taskq.running_limit), a few seconds
# each: nobody stands in line here for the _SOCIAL_WAIT_S an export waits.
_SOCIAL_POOL = ThreadPoolExecutor(
    max_workers=max(1, int(_env_float("CLEO_SOCIAL_WORKERS", 16))),
    thread_name_prefix="task-social")
_SOCIAL_WAIT_S = 75.0
SUPERSEDED_KEEP_S = 24 * 3600.0
_NO_SOCIAL: dict = {"caption": "", "hashtags": []}


def _social_caption(subtitles: list, language: str | None, skip: bool
                    ) -> tuple[dict, dict[str, float], llm.Observer]:
    usage: dict[str, float] = {}
    social: dict = dict(_NO_SOCIAL)
    obs = llm.Observer(skip=skip)
    with costs.collecting(usage), llm.observing(obs):
        try:
            full = " ".join(
                (s.get("text") or "").strip()
                for s in subtitles
                if isinstance(s, dict) and (s.get("text") or "").strip())
            social = llm.generate_social_caption(full, language=language)
        except Exception as e:
            _log(f"[social] caption skipped: {errors.failure_summary(e)}")
    return social, usage, obs


def _social_result(job: Any, future: Any) -> tuple[dict, llm.Observer]:
    try:
        social, usage, obs = future.result(timeout=_SOCIAL_WAIT_S)
    except Exception as e:
        _log(f"[job {job.id}] social-caption skipped: "
             f"{errors.failure_summary(e)}")
        costs.book_helper(job, "render", future)
        return dict(_NO_SOCIAL), llm.Observer()
    costs.merge(usage)
    return (social if isinstance(social, dict) else dict(_NO_SOCIAL)), obs


def output_seconds(job: Any) -> float:
    """backend/main.py _output_seconds."""
    return jobs.timeline_seconds(job.edit_segments())


def render_commit(cur: Any, result: dict, out_prefix: str,
                  social: dict | None,
                  subtitles: list | None = None) -> tuple[dict, list[str]]:
    """backend/main.py _render_commit."""
    output_keys = {fmt: ref["key"] for fmt, ref in result["outputs"].items()}
    sizes = {ref["key"]: int(ref["size"])
             for ref in result["outputs"].values()}
    hook_clips = []
    for h in result.get("hooks") or []:
        name = f"hook_{h['k']}"
        output_keys[name] = h["key"]
        sizes[h["key"]] = int(h["size"])
        hook_clips.append({"key": name, "title": h.get("title"),
                           "reason": h.get("reason", ""),
                           "start": h.get("start"), "end": h.get("end")})
    thumb = result.get("thumb") or None
    if thumb:
        sizes[thumb["key"]] = int(thumb["size"])
    old = set((cur.output_keys or {}).values())
    if cur.thumb_key:
        old.add(cur.thumb_key)
    superseded = sorted({media.key_prefix_of(k) for k in old
                         if not k.startswith(out_prefix)})
    media_bytes = {k: v for k, v in (cur.media_bytes or {}).items()
                   if media.key_prefix_of(k) not in superseded}
    media_bytes.update(sizes)
    done = dict(
        status="done",
        **errors.stage_fields(errors.stage_message("render.finish", "Done")),
        progress=100.0,
        output_keys=output_keys,
        thumb_key=thumb["key"] if thumb else None,
        hook_clips=hook_clips,
        media_bytes=media_bytes,
        # UX11: one more export that ended with a video (exports_done)
        # and what its SRT / VTT files are made of.
        renders_ok=int(getattr(cur, "renders_ok", 0) or 0) + 1,
        export_captions=exports.export_captions(
            subtitles, cur, exports.doc_offset_ms(cur)),
    )
    if social is not None:
        # None: a v2 export kept the post text (exports.keep_social).
        done.update(social_caption=social.get("caption", ""),
                    social_hashtags=social.get("hashtags", []),
                    social_source=exports.social_digest(subtitles,
                                                        cur.segments))
    return done, superseded


def _backfill_mezz(ctx: Attempt, job: Any,
                   progress: Callable[[str, float], None],
                   where: str) -> str:
    """backend/main.py _backfill_mezz (a legacy job's first render)."""
    key = media.job_prefix(job.id) + "mezz.mp4"
    progress(errors.stage_message("render.prepare"), 2)
    if not ctx.fence_ok():
        raise InterruptedError("fenced out before storing the mezz")
    size = media.put_file(job.normalized_path, key, content_type="video/mp4",
                          store=where)

    def _set(cur: Any) -> dict | None:
        if cur.media_store and cur.media_store != where:
            return None
        return {"mezz_key": key,
                "media_store": cur.media_store or where,
                "media_bytes": {**(cur.media_bytes or {}), key: size},
                "updated_at": cur.updated_at}
    if jobs.store.modify(job.id, _set) is None:
        raise RuntimeError(f"job {job.id} is gone or its media moved "
                           "meanwhile")
    return key


_render_error_code = errors.render_error_code


def _render_failure(ctx: Attempt, exc: BaseException, gen: int,
                    out_prefix: str, where: str) -> dict[str, Any]:
    t = ctx.task
    if _taken_away(ctx, exc):
        return {"skipped": "fenced"}
    if isinstance(exc, InterruptedError) and ctx.cancelled():
        if ctx.fenced.is_set():
            return {"skipped": "fenced"}
        _log(f"[job {t.job_id}] render interrupted (shutting down) — "
             "retried by the next leader")
        return ctx.fail(taskq.INTERRUPTED, "interrupted: shutting down", True,
                        {"free_retry": True, "gen": gen,
                         "out_prefix": out_prefix, "where": where})
    job_code = _render_error_code(exc)
    # (never the message: job.error keeps it)
    _log(f"[job {t.job_id}] RENDER FAILED (task {t.id}, attempt "
         f"{t.attempts}/{t.max_attempts}): "
         f"{errors.failure_summary(exc, code=job_code)}\n"
         f"{errors.failure_frames(exc)}")
    result = {"job_code": job_code, "error": str(exc)[:500], "gen": gen,
              "job_params": errors.render_error_params(exc),
              "out_prefix": out_prefix, "where": where}
    if (type(exc).__name__ == "RenderUnavailableError"
            and getattr(exc, "refused", False)):
        # Modal didn't take the call: the export waits for it, up to
        # CLEO_RENDER_HOLD_S (leader._provider_wait), then it ends as
        # below: back in review, render_unavailable.
        return ctx.fail(taskq.PROVIDER_MODAL, str(exc), True, result)
    if type(exc).__name__ == "RenderUnavailableError":
        _capture(exc, job_id=t.job_id, phase="render")
        code = (taskq.RENDER_TIMEOUT if job_code == "render_timeout"
                else taskq.RENDER_UNAVAILABLE)
        return ctx.fail(code, str(exc), False, result)
    if isinstance(exc, FileNotFoundError):
        return ctx.fail(taskq.RENDER_FAILED, str(exc), False, result)
    if (isinstance(exc, (OSError, MediaTransferError))
            or db.is_transient(exc)):
        return ctx.fail(taskq.INFRA, str(exc), True, result)
    _capture(exc, job_id=t.job_id, phase="render")
    return ctx.fail(taskq.RENDER_FAILED, str(exc), False, result)


def _render(ctx: Attempt) -> dict[str, Any]:
    from backend import pipeline
    t = ctx.task
    job_id = t.job_id
    store = jobs.store
    job = _db_retry(job_id, "reading the job", store.get, job_id)
    if job is None or job.status != "processing":
        return ctx.fail(taskq.JOB_CHANGED, "the job isn't waiting for its "
                        f"render ({job.status if job else 'gone'})", False)
    payload = t.payload or {}
    subtitles = payload.get("subtitles") or []
    disabled_cuts = payload.get("disabled_cuts") or []
    gen = int(payload.get("gen") or max(1, int(job.render_gen or 0)))
    out_prefix = f"{media.job_prefix(job_id)}r{gen}/"
    where = media.store_of(job)
    progress = ProgressWriter(job_id)
    _db_retry(job_id, "starting the render", store.patch_status, job_id,
              ("processing",), **errors.stage_fields(errors.stage_message(
                  "render.prepare", "Rendering…")), progress=1.0,
              render_started_at=time.time())
    ws = _fresh(workspace(job_id, f"render-a{t.attempts}"))
    degraded = llm_degraded(ctx, render=True)
    obs = llm.Observer(skip=degraded)
    work_started = time.time()
    social_future = None
    try:
        with costs.tracking(job_id, "render"):
            try:
                if not job.has_mezz():
                    raise _SourceGone("the render source is gone")
                mezz_key = job.mezz_key or _backfill_mezz(ctx, job, progress,
                                                          where)
                render_fn = pipeline.render_to_keys
                extra: dict[str, Any] = {}
                if _accepts(render_fn, "cancel_check"):
                    extra["cancel_check"] = ctx.cancelled
                # UT4: pins the job's caption engine at its first render;
                # a v2 spec only when captions_v2.decide() says so.
                from backend import auth, captions_v2
                captions = captions_v2.prepare_render(store, job_id, job,
                                                      subtitles)
                if captions and _accepts(render_fn, "captions"):
                    extra["captions"] = captions
                # A quality below the mezz's: the export scaled down.
                short = exports.out_short_side(job, job.render_quality)
                if short and _accepts(render_fn, "out_short"):
                    extra["out_short"] = short
                if (_db_retry(job_id, "asking after Modal", ctx.ts.breaker,
                              "modal").opens
                        and _accepts(render_fn, "on_started")):
                    # It was away, and this one finds out if it is back.
                    extra["on_started"] = lambda: ctx.served("modal")
                if _accepts(render_fn, "on_spawned"):
                    # So that a process after this one can stop the call.
                    extra["on_spawned"] = lambda call_id: ctx.ts.mark_spawned(
                        t.id, t.attempts, call_id)
                # A timeline the render can't read fails here: before the
                # LLM calls (the post text, the hook moments) are paid.
                pipeline._prepare_render(job.segments, job.settings,
                                         job.cut_ranges, disabled_cuts,
                                         job.duration)
                # The post text, as before; a v2 export (accounts on:
                # every one) keeps one made from the same transcript and
                # cut (exports.keep_social).
                accounts_on = auth.auth_enabled()
                if not exports.keep_social(job, subtitles, accounts_on):
                    social_future = _SOCIAL_POOL.submit(
                        _social_caption, subtitles, job.language, degraded)
                with llm.observing(obs):
                    result = render_fn(
                        job_id=job_id, gen=gen, mezz_key=mezz_key,
                        out_prefix=out_prefix, store=where,
                        mezz_bytes=(job.media_bytes or {}).get(mezz_key),
                        segments=job.segments,
                        subtitles=subtitles,
                        settings=exports.settings_for_render(
                            job, output_seconds(job), accounts_on),
                        language=job.language,
                        cut_ranges=job.cut_ranges,
                        disabled_cuts=disabled_cuts,
                        duration=job.duration,
                        workspace=str(ws),
                        progress_cb=progress,
                        **extra,
                    )
                if ctx.cancelled():
                    raise InterruptedError("Cancelled")
            except Exception as e:
                progress.close()
                # Paid for, though nobody uses it now: booked by itself.
                costs.book_helper(job, "render", social_future)
                return _render_failure(ctx, e, gen, out_prefix, where)
            social: dict | None = None
            if social_future is not None:
                social, social_obs = _social_result(job, social_future)
                obs.merge(social_obs)
            progress.close()
            if obs.spend_limit:
                # The render goes on without hooks / caption; later
                # tasks learn about it from the breaker.
                from backend.leader import note_provider_failure
                try:
                    note_provider_failure(ctx.ts, "anthropic",
                                          spend_limit=True,
                                          reason=obs.detail)
                except Exception as e:
                    _log(f"[worker] anthropic breaker update failed: "
                         f"{errors.failure_summary(e)}")
            warnings = obs.warnings()
            if warnings:
                _log(f"[job {job_id}] render without {', '.join(warnings)}")
            info: dict[str, Any] = {}

            def change(cur: Any) -> dict:
                done, superseded = render_commit(cur, result, out_prefix,
                                                 social, subtitles)
                if warnings:
                    done["processing_warnings"] = list(dict.fromkeys(
                        [*(cur.processing_warnings or []), *warnings]))
                info["superseded"] = superseded
                info["output_s"] = round(output_seconds(cur), 3)
                info["test"] = bool((cur.settings or {}).get("_cost_test"))
                return done

            def result_fn() -> dict:
                superseded = info.get("superseded", [])
                return {"gen": gen, "out_prefix": out_prefix, "where": where,
                        "superseded": superseded,
                        # The previous render stays a day (someone may
                        # still stream it): queued in the commit itself.
                        "gc": [superseded, time.time() + SUPERSEDED_KEEP_S,
                               where],
                        "output_s": info.get("output_s"),
                        "test": info.get("test", False),
                        "work_s": round(time.time() - work_started, 3),
                        "worker": ctx.call_id, "warnings": warnings}
            try:
                outcome = ctx.commit(result_fn, ("processing",), change)
            except Exception as e:
                if db.is_database_error(e):
                    raise           # the next attempt may save its video
                # It can't be saved, however often it is rendered.
                _capture(e, job_id=job_id, phase="render")
                return ctx.fail(
                    taskq.INFRA, "saving the result failed: "
                    f"{type(e).__name__}: {e}", False,
                    {"gen": gen, "out_prefix": out_prefix, "where": where})
        if outcome == "ok":
            return {"committed": True}
        if outcome == "job_changed":
            return ctx.fail(taskq.JOB_CHANGED,
                            "the job left 'processing' before the commit",
                            False, {"gen": gen, "out_prefix": out_prefix,
                                    "where": where})
        return {"skipped": "fenced"}
    finally:
        progress.close()
        _drop(ws)
