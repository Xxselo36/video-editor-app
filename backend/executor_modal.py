"""WP4 phase P1: the `modal` executor for ingest (CLEO_EXECUTOR_INGEST=
modal, with CLEO_TASK_QUEUE=1).

What runs where:

  Railway (this module, called by backend/worker.py in a thread of the
  leader — the same Attempt as the local executor: claim, heartbeat,
  fence, commit, failure report, the finalizer's refunds) — the length
  gate and the charge (database), then one Modal call per attempt, its
  progress copied into the job, and the commit. No local disk: the
  upload never comes here.
  Modal (`analyze_r2`, backend/modal_render.py → backend/modal_analyze.py)
  — download from R2, pipeline.analyze_only (incl. Groq and Claude, keys
  from the Modal secret `cleocuts-ai`), every artifact stored under the
  job's keys in R2; the result comes back as the call's return value.

A failure of the analysis itself (no speech, Groq down, an unreadable
file, …) comes back described and is rebuilt here into the exception
the local path would have raised, so backend/worker.py classifies it
the same way (content / provider / infra). What Modal does wrong is
ModalIngestError. `refused`: it didn't take the call (spend limit, quota,
credentials, throttled, unreachable, never started: pipeline.modal_refused)
— a provider failure, the task waits for free and the breaker `modal`
learns about it. Else the call ran (a crashed, preempted or silent
container): ours, retried per CLEO_TASK_MAX_ATTEMPTS, then failed and
refunded by the finalizer. Modal's function timeout or no result within
the deadline (code analyze_timeout) fail at once, refunded, like the
local executor's timeout: the same input would hit it again. analyze_r2
not deployed (NotFoundError) is no failure of the job: the attempt goes
back to the queue for free and this process analyses locally (local
limits, local disk check) until a later lookup finds the function
(MISSING_RECHECK_S) — with a loud log line.

Orphans: the call id is stored on the task (tasks.modal_call_id). An
attempt settled without its waiting thread — the reaper (lease ran
out: a restart, a hang), the finalizer (task dead / failed), the job
deleted, the boot pass of a new leader — cancels that call and writes a
stop fence (stop_task / stop_job / stop_orphans), so the container
exits before its next upload. An export's call (render_r2, stored the
same way) is stopped by the same four; it has no fence.

Settings (Railway → Variables; defaults fit):
  CLEO_MODAL_ANALYZE_DEADLINE_S_BASE / _PER_S / _PER_GB / _MAX
      (900 / 3 / 120 / 7500): the wait for one call — 900 s + 3 × the
      charged length + 120 s per GB of upload, at most Modal's 2 h
      function timeout + 5 min; past it the call is cancelled and the
      attempt fails (retried).
  CLEO_MODAL_POLL_S (10), CLEO_MODAL_START_TIMEOUT_S (120): shared with
      the render path (DEPLOY.md 9.3).
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable

from backend import costs, errors, media, modal_analyze, storage, taskq

KINDS = ("ingest",)
# Whose tasks know their Modal call (tasks.modal_call_id): also an export's,
# whose task runs in the local executor and its rendering on Modal.
CALLS = ("ingest", "render")
APP = "cleocuts-render"
FUNCTION = "analyze_r2"
# backend/modal_render.py analyze_r2 timeout= (Modal's hard cap).
FUNCTION_TIMEOUT_S = 7200.0
# After a NotFoundError: analyse locally for this long, then look again.
MISSING_RECHECK_S = 600.0
_missing_until = 0.0


def mark_missing() -> None:
    """analyze_r2 isn't deployed: local analyses for MISSING_RECHECK_S."""
    global _missing_until
    _missing_until = time.monotonic() + MISSING_RECHECK_S


def available() -> bool:
    """False while a recent call found analyze_r2 not deployed."""
    return time.monotonic() >= _missing_until


def is_modal_call(call_id: str | None) -> bool:
    """A Modal FunctionCall id (the column also holds a local worker's
    id while it claims)."""
    return bool(call_id) and str(call_id).startswith("fc-")


class ModalIngestError(RuntimeError):
    """Modal couldn't run or finish the analysis — ours (infra): retried
    per CLEO_TASK_MAX_ATTEMPTS, then the job fails and is refunded.
    `refused`: it didn't even take the call (the task waits for it)."""

    def __init__(self, reason: str, code: str = "modal_failed",
                 refused: bool = False) -> None:
        super().__init__(f"{code}: {reason}")
        self.reason = reason
        self.modal_code = code
        self.refused = refused

    @property
    def timeout(self) -> bool:
        return self.modal_code == "analyze_timeout"

    @property
    def missing(self) -> bool:
        return self.modal_code == "analyze_missing"


class RemoteAnalysisError(RuntimeError):
    """An analysis failure on Modal with no closer local class (the
    message and `code` as raised there)."""


def _log(line: str) -> None:
    print(line, flush=True)


def _log_error(line: str) -> None:
    print(line, flush=True)
    import logging
    logging.getLogger("backend.executor_modal").error(line)


def _env_s(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, "").strip() or default))
    except ValueError:
        return default


# ── configuration ────────────────────────────────────────────────────


def check_config() -> None:
    """CLEO_EXECUTOR_INGEST=modal needs the media of new jobs in R2 (the
    container reads the upload from there and writes every artifact
    back) and Modal credentials. Raises ValueError otherwise."""
    try:
        backend = media.backend()
    except media.ConfigError as e:
        raise ValueError(str(e)) from e
    if backend != "r2":
        raise ValueError("CLEO_EXECUTOR_INGEST=modal needs "
                         "CLEO_MEDIA_BACKEND=r2 (the Modal analysis reads "
                         "and writes R2)")
    if not os.environ.get("MODAL_TOKEN_ID", "").strip():
        raise ValueError("CLEO_EXECUTOR_INGEST=modal needs MODAL_TOKEN_ID "
                         "/ MODAL_TOKEN_SECRET")


def eligible(where: str, source_key: str | None,
             input_path: str | None) -> bool:
    """Can this job's analysis run on Modal? Its media in R2 and its
    upload an R2 object (not a file on this box: a job from before the
    switch to R2 is analysed locally, as before)."""
    return where == "r2" and bool(source_key) and not input_path


def job_eligible(job: Any) -> bool:
    """eligible() for a job as the worker sees it (its upload a file on
    this box only while that file exists)."""
    if job is None:
        return False
    from pathlib import Path
    input_path = (job.input_path if job.input_path
                  and Path(job.input_path).exists() else None)
    return eligible(media.store_of(job), job.source_ref(), input_path)


def stop_call(job_id: str, call_id: str | None, fence: str | None,
              why: str) -> bool:
    """Cancel a Modal call nobody waits for any more. An analysis gets the
    stop fence `fence` (modal_analyze.stop_token) before: its container
    stores nothing after it. None: an export's. Best effort; True if
    `call_id` is a Modal call."""
    if not is_modal_call(call_id):
        return False
    try:
        import modal
    except ImportError:
        return False
    try:
        if fence is not None:
            d = modal.Dict.from_name(modal_analyze.CHANNEL,
                                     create_if_missing=True)
            key = modal_analyze.fence_key(job_id)
            cur = d.get(key)
            if not modal_analyze.newer(cur, fence):
                d.put(key, fence)
    except Exception as e:
        _log(f"[modal] stop fence for job {job_id} failed: "
             f"{type(e).__name__}: {e}")
    try:
        modal.FunctionCall.from_id(str(call_id)).cancel()
    except Exception as e:
        _log(f"[modal] cancelling {call_id} (job {job_id}) failed: "
             f"{type(e).__name__}: {e}")
    _log(f"[modal] {'export' if fence is None else 'analysis'} {call_id} "
         f"of job {job_id} stopped ({why})")
    return True


def stop_task(t: Any, why: str, settled: bool) -> bool:
    """stop_call for a task's stored call: `settled` (dead / failed /
    cancelled: every attempt of it) or only its current attempt (a lease
    that ran out — the next attempt's own fence still wins)."""
    kind = getattr(t, "kind", None)
    if kind not in CALLS:
        return False
    fence = (None if kind == "render"
             else modal_analyze.stop_token(t.id) if settled
             else modal_analyze.stop_token(t.id, t.attempts))
    return stop_call(t.job_id, t.modal_call_id, fence, why)


def stop_job(ts: Any, job_id: str) -> bool:
    """The job is being deleted: stop every Modal call of its tasks
    (before the rows go — the ids go with them). True if one was."""
    stopped = False
    try:
        tasks = ts.for_job(job_id)
    except Exception:
        return False
    for t in tasks:
        if t.kind in CALLS and is_modal_call(t.modal_call_id) and t.state in (
                "dispatching", "running", "failed", "dead"):
            fence = None if t.kind == "render" else modal_analyze.stop_token()
            stopped = stop_call(job_id, t.modal_call_id, fence, "job deleted"
                                ) or stopped
    return stopped


def stop_orphans(ts: Any) -> int:
    """A new leader's boot pass: stop the stored calls of tasks no longer
    leased (lease ran out, or settled within Modal's function timeout).
    Returns how many."""
    now = time.time()
    n = 0
    for t in ts.modal_orphans(now, now - FUNCTION_TIMEOUT_S - 300.0):
        settled = t.state not in ("dispatching", "running")
        if stop_task(t, "boot: " + ("task settled" if settled
                                    else "lease ran out"), settled):
            n += 1
    if n:
        _log(f"[modal] boot: stopped {n} orphaned call(s)")
    return n


def life_limits() -> tuple[float, float]:
    """(start, silence) in seconds; 0 turns a rule off.
    CLEO_MODAL_LIFE_START_S (420): no progress and no heartbeat at all
    this long after the spawn, so the call never started or its
    container is gone. CLEO_MODAL_LIFE_SILENCE_S (180): the heartbeat
    (every modal_analyze.ALIVE_EVERY_S, 20 s) stopped this long ago, so
    the container died. Either ends the attempt as ours
    (analyze_unavailable / analyze_stalled): retried on a fresh
    container long before the deadline. A container from before the
    heartbeat (a deploy in between) writes progress but no heartbeat,
    and only the start rule applies to it. Both count only while the
    channel answers: a Dict that can't be read (or wasn't there when the
    call was spawned) says nothing about the container, and then the
    deadline alone applies, as before. 2026-11-30: a call that never
    delivered held its job for the whole deadline (~18 min for a 1-min
    video) and then failed it without another attempt."""
    start = _env_s("CLEO_MODAL_LIFE_START_S", 420.0)
    silence = _env_s("CLEO_MODAL_LIFE_SILENCE_S", 180.0)
    return max(0.0, start), max(0.0, silence)


def stuck_limit(limit_s: float) -> float:
    """How long the container's analysis may go without a word (no
    progress report, no cancel check: the heartbeat's "idle") while the
    heartbeat goes on, before the attempt counts as stuck
    (analyze_stalled, retried) — a call that hangs in the container
    (an RPC or an encode without a bound) instead of waiting out the
    deadline and failing for good. CLEO_MODAL_STUCK_S, else half the
    deadline and at least 15 min: far longer than any step that neither
    reports nor checks for a cancel. 0 turns it off."""
    raw = os.environ.get("CLEO_MODAL_STUCK_S", "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return max(900.0, 0.5 * limit_s)


def deadline_s(seconds: float | None, size_bytes: float | None) -> float:
    """The longest wait for one call (see the module doc)."""
    cap_default = FUNCTION_TIMEOUT_S + 300.0
    cap = _env_s("CLEO_MODAL_ANALYZE_DEADLINE_S_MAX", cap_default) or cap_default
    base = _env_s("CLEO_MODAL_ANALYZE_DEADLINE_S_BASE", 900.0) or 900.0
    per_s = _env_s("CLEO_MODAL_ANALYZE_DEADLINE_S_PER_S", 3.0)
    per_gb = _env_s("CLEO_MODAL_ANALYZE_DEADLINE_S_PER_GB", 120.0)
    s = max(0.0, float(seconds or 0.0))
    gb = max(0.0, float(size_bytes or 0.0)) / 1e9
    return min(base + per_s * s + per_gb * gb, cap)


# ── failures ─────────────────────────────────────────────────────────


def rebuild_error(err: dict[str, Any]) -> BaseException:
    """The exception the local path would have raised for a failure the
    Modal analysis described (modal_analyze.describe_error) — so
    backend/worker.py classifies it the same way. The content failure's
    processed length rides along as `_cleo_processed_s`."""
    kind = str(err.get("type") or "")
    msg = str(err.get("message") or kind or "analysis failed")
    exc: BaseException
    if kind == "GroqTranscriptionError":
        from backend.whisper_groq import GroqTranscriptionError
        exc = GroqTranscriptionError(msg)
        if err.get("retry_after_s") is not None:
            exc.retry_after_s = float(err["retry_after_s"])
    elif kind == "NoSpeechError" or err.get("code") == "no_speech":
        from backend.pipeline import NoSpeechError
        exc = NoSpeechError(msg, speech_seconds=float(
            err.get("speech_seconds") or 0.0))
    elif err.get("refused"):
        exc = InterruptedError(msg)
        exc._cleo_refused = True
    elif err.get("interrupted"):
        exc = InterruptedError(msg)
    elif err.get("oserror"):
        exc = OSError(msg)
    else:
        exc = RemoteAnalysisError(msg)
    if isinstance(err.get("code"), str):
        # what the worker settles by: no_speech, the normalize's
        # unreadable_video / no_video / no_decoder, a transfer's
        # upload_missing (errors.UPLOAD_MISSING) — on every class
        exc.code = err["code"]
    if err.get("processed_s") is not None:
        exc._cleo_processed_s = float(err["processed_s"])
    exc._cleo_remote_tb = str(err.get("traceback") or "")
    return exc


def _give_up_reason(exc: BaseException) -> tuple[str, str]:
    """(code, reason) of a Modal failure."""
    from backend import pipeline
    name = type(exc).__name__
    if isinstance(exc, pipeline._ModalGiveUp):
        return exc.code.replace("render_", "analyze_"), str(exc)
    if name == "FunctionTimeoutError":
        return "analyze_timeout", f"{name}: {exc}"
    if name == "NotFoundError":
        return "analyze_missing", f"{name}: {exc}"
    if name in pipeline._MODAL_UNAVAILABLE:
        return "analyze_unavailable", f"{name}: {exc}"
    return "modal_failed", f"{name}: {exc}"


# ── one call ─────────────────────────────────────────────────────────


# _Channel.alive(): the channel didn't answer (not "no heartbeat").
UNREADABLE = object()


class _Channel:
    """The API side of modal_analyze's Dict: the fence and progress."""

    def __init__(self, job_id: str, token: str) -> None:
        self.job_id = job_id
        self.token = token
        self.d = None
        self._last_t: float | None = None
        try:
            import modal
            self.d = modal.Dict.from_name(modal_analyze.CHANNEL,
                                          create_if_missing=True)
        except Exception as e:
            _log(f"[modal] analyze channel unavailable ({type(e).__name__}: "
                 f"{e}) — no progress, no remote fence for job {job_id}")

    def set_fence(self) -> bool:
        """Write this attempt's fence; whether the channel took it."""
        if self.d is None:
            return False
        try:
            self.d.put(modal_analyze.fence_key(self.job_id), self.token)
        except Exception as e:
            _log(f"[modal] fence write for job {self.job_id} failed: {e}")
            return False
        return True

    def superseded(self) -> bool:
        """Is a later fence there: this call stopped on purpose
        (stop_call: the job deleted, its task settled, its lease lost) or
        a newer attempt owning the job?"""
        if self.d is None:
            return False
        try:
            cur = self.d.get(modal_analyze.fence_key(self.job_id))
        except Exception:
            return False
        return modal_analyze.newer(cur, self.token)

    def relay(self, progress: Callable[[Any, float], None] | None) -> bool:
        """Pass the container's newest progress to `progress`. True when
        there was a new value (a sign of life)."""
        if self.d is None:
            return False
        try:
            v = self.d.get(modal_analyze.progress_key(self.job_id,
                                                      self.token))
        except Exception:
            return False
        if not isinstance(v, dict) or v.get("t") == self._last_t:
            return False
        self._last_t = v.get("t")
        if progress is None:
            return True
        text = str(v.get("text") or "")
        code = v.get("code")
        msg: Any = text
        if code in errors.STAGES:
            msg = errors.StageMessage(text, code, v.get("params") or {})
        pct = v.get("pct")
        progress(msg, float(pct) if isinstance(pct, (int, float)) else -1)
        return True

    def alive(self) -> Any:
        """The container's last heartbeat (modal_analyze.alive_key:
        {"n": its counter, "idle": seconds, "usage": its costs so far}),
        None before the first one or without a channel, UNREADABLE when
        the channel didn't answer."""
        if self.d is None:
            return None
        try:
            v = self.d.get(modal_analyze.alive_key(self.job_id, self.token))
        except Exception:
            return UNREADABLE
        return v if isinstance(v, dict) else None

    def read_gate(self) -> dict | None:
        """The container's measured length (and the streams of its copy),
        once it is there."""
        if self.d is None:
            return None
        try:
            v = self.d.get(modal_analyze.gate_key(self.job_id, self.token))
        except Exception:
            return None
        return v if isinstance(v, dict) else None

    def verdict(self, value: dict) -> None:
        if self.d is None:
            raise ModalIngestError("analyze channel unavailable for the "
                                   "length gate's verdict")
        self.d.put(modal_analyze.verdict_key(self.job_id, self.token), value)

    def close(self) -> None:
        if self.d is None:
            return
        # (gate / verdict: the container drops them once it has read the
        # verdict. The heartbeat too, when it ends; not when it is gone.)
        for key in (modal_analyze.progress_key(self.job_id, self.token),
                    modal_analyze.alive_key(self.job_id, self.token)):
            try:
                self.d.pop(key, None)
            except Exception:
                pass


def _usage_of(beat: dict) -> dict[str, float] | None:
    """The usage of a heartbeat (numbers only), None without one."""
    usage = beat.get("usage")
    if not isinstance(usage, dict):
        return None
    return {str(k): float(v) for k, v in usage.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)}


def analyze(*, job_id: str, source_key: str, settings: dict[str, Any],
            token: str, degraded: bool, seconds: float | None,
            size: float | None,
            progress: Callable[[Any, float], None] | None = None,
            cancel_check: Callable[[], bool] | None = None,
            gate: Callable[..., dict[str, Any]] | None = None,
            on_spawned: Callable[[str], None] | None = None,
            on_started: Callable[[], None] | None = None
            ) -> dict[str, Any]:
    """One analysis on Modal: spawn analyze_r2, wait (bounded), copy its
    progress into the job. Returns the call's result (modal_analyze.run:
    `res` + `stored`, or `error`, with `usage` / `obs` / `timings`).
    Raises InterruptedError when cancel_check says so (the call is
    cancelled), ModalIngestError when Modal couldn't deliver.

    `gate` (an upload of unknown length or class): the container
    measures its copy and waits; gate(seconds, streams) — streams:
    ffprobe's of the copy, None from a container that sent none — runs
    the API's length gate and returns the settings to analyse with —
    what it raises (a refusal) is raised here, the call cancelled.
    `on_spawned(call_id)` stores the call's id on the task (orphan
    cleanup); `on_started()` hears of the container's first sign of
    life, once: Modal took the call."""
    from backend import pipeline
    pipeline._bound_modal_throttling()
    try:
        import modal
    except ImportError as e:
        raise ModalIngestError("modal package not installed",
                               "analyze_unavailable") from e
    poll_s = max(0.01, _env_s("CLEO_MODAL_POLL_S", 10.0))
    start_s = _env_s("CLEO_MODAL_START_TIMEOUT_S", 120.0)
    life_start_s, life_silence_s = life_limits()
    limit_s = deadline_s(seconds, size)
    stuck_s = stuck_limit(limit_s)
    ch = _Channel(job_id, token)
    if gate is not None and ch.d is None:
        raise ModalIngestError("analyze channel unavailable: the length of "
                               "this upload can't be checked")
    # The life rules only with a channel that works (life_limits).
    watch = ch.set_fence()
    call = None
    ok = no_bill = started = False
    stuck = probes = 0
    # Signs of life: a new progress value or heartbeat (life_limits).
    life_at: float | None = None
    beat: Any = None
    beat_at: float | None = None
    # The last poll the channel didn't answer: silence counts from after
    # it (the container may have spoken meanwhile).
    blind_at: float | None = None
    gate_exc: BaseException | None = None
    gated = gate is None
    # What the container has spent so far (its heartbeat): booked here
    # when its call doesn't come back with its usage.
    spent: dict[str, float] | None = None
    t0 = time.monotonic()
    try:
        fn = modal.Function.from_name(APP, FUNCTION)
        kw: dict[str, Any] = dict(
            job_id=job_id, source_key=source_key, settings=settings,
            token=token, degraded=bool(degraded),
            env=modal_analyze.forward_env(), bucket=storage.bucket())
        if gate is not None:
            kw["gate"] = True
        call = fn.spawn(**kw)
        call_id = getattr(call, "object_id", None)
        if on_spawned is not None and call_id:
            try:
                on_spawned(str(call_id))
            except Exception as e:
                _log(f"[modal] storing the call id of job {job_id} failed: "
                     f"{e}")
        _log(f"[modal] analyze_r2 for job {job_id} (attempt {token}) "
             f"spawned ({call_id}), deadline {limit_s:.0f} s")
        while True:
            if cancel_check is not None and cancel_check():
                raise InterruptedError("Cancelled")
            remaining = t0 + limit_s - time.monotonic()
            if remaining <= 0:
                raise pipeline._ModalGiveUp(
                    "render_timeout",
                    f"no result from Modal within {limit_s:.0f} s")
            wait_s = min(poll_s, remaining)
            t_poll = time.monotonic()
            try:
                out = call.get(timeout=wait_s)
                break
            except Exception as e:
                # As pipeline._await_modal_call: only a builtin
                # TimeoutError after the whole wait means "not yet".
                if not (pipeline._is_poll_timeout(e)
                        and time.monotonic() - t_poll >= wait_s / 2):
                    raise
            now = time.monotonic()
            began = life_at is None
            if ch.relay(progress):
                life_at = now
            hb = ch.alive()
            idle = None
            if isinstance(hb, dict):
                spent = _usage_of(hb) or spent
            if hb is UNREADABLE:
                blind_at = now
            elif hb is not None:
                if hb.get("n") != beat:
                    beat, beat_at, life_at = hb.get("n"), now, now
                    if isinstance(hb.get("idle"), (int, float)):
                        idle = float(hb["idle"])
            if began and life_at is not None and on_started is not None:
                try:
                    on_started()
                except Exception as e:
                    _log(f"[modal] job {job_id}: noting that Modal runs it "
                         f"failed: {type(e).__name__}")
            if watch and hb is not UNREADABLE:
                since = max(t0, blind_at or t0)
                if life_at is None:
                    if life_start_s > 0 and now - since >= life_start_s:
                        raise pipeline._ModalGiveUp(
                            "render_unavailable",
                            f"no sign of life from the analysis within "
                            f"{now - t0:.0f} s (not started, or gone "
                            "before its first word)")
                elif beat_at is not None and life_silence_s > 0:
                    quiet = now - max(beat_at, since)
                    if quiet >= life_silence_s:
                        raise pipeline._ModalGiveUp(
                            "render_stalled",
                            f"the analysis went silent: no heartbeat for "
                            f"{quiet:.0f} s")
                if idle is not None and stuck_s > 0 and idle >= stuck_s:
                    raise pipeline._ModalGiveUp(
                        "render_stalled",
                        f"the analysis is stuck: its container is alive "
                        f"but nothing moved for {idle:.0f} s")
            if not gated:
                asked = ch.read_gate()
                if asked is not None:
                    gated = True
                    try:
                        verdict = gate(asked.get("seconds"),
                                       asked.get("streams"))
                    except BaseException as e:
                        gate_exc = e
                        try:
                            ch.verdict({"refused": True})
                            ch.d.put(modal_analyze.fence_key(job_id),
                                     f"{token}:stop")
                        except Exception:
                            pass
                        raise
                    ch.verdict({"settings": verdict})
            elapsed = time.monotonic() - t0
            if start_s > 0 and not started and elapsed >= start_s:
                state = pipeline._modal_call_state(fn, call,
                                                   log=probes % 30 == 0)
                probes += 1
                started = state == "started"
                stuck = stuck + 1 if state == "stuck" else 0
                if stuck >= 2:
                    raise pipeline._ModalGiveUp(
                        "render_unavailable",
                        f"Modal hasn't started the analysis after "
                        f"{elapsed:.0f} s and runs no container for it "
                        "(spend limit, quota or capacity?)",
                        started=False)
        ok = True
    except InterruptedError:
        raise
    except Exception as e:
        if gate_exc is not None and e is gate_exc:
            raise
        if ch.superseded():
            # What the stopped call raised (cancelled: the job deleted
            # meanwhile, say) is nobody's failure: no alert, no
            # modal_failed — the caller sees it was taken away (also
            # before its heartbeat does: the delete stops the call before
            # its row goes).
            raise taskq.Stopped("Cancelled: stopped") from e
        no_bill = getattr(e, "started", None) is False
        code, reason = _give_up_reason(e)
        refused = pipeline.modal_refused(e, call is not None)
        if refused:
            code = "analyze_unavailable"
        costs.record_event("modal_failed")
        _log_error(f"[modal] ANALYSIS {code.upper()} — job {job_id} "
                   f"(attempt {token}): {reason[:500]}")
        if code == "analyze_missing":
            mark_missing()
            _log_error(f"[modal] analyze_r2 IS NOT DEPLOYED (app {APP}) — "
                       "analyses run on this box (local limits) for the "
                       f"next {MISSING_RECHECK_S:.0f} s; run 'Deploy Modal "
                       "render' with the secret cleocuts-ai (DEPLOY.md 11.5)")
        raise ModalIngestError(reason, code, refused) from e
    finally:
        if not ok and call is not None:
            pipeline._cancel_modal_call(call)
        if call is not None and not no_bill:
            costs.record_modal(time.monotonic() - t0,
                               costs.RATES["modal_analyze_cores"],
                               costs.RATES["modal_analyze_gib"],
                               analysis=True)
        if not ok and call is not None:
            # No result, so no usage with it: what the container paid
            # for (Groq, Claude) as its last heartbeat said.
            last = ch.alive()
            spent = (_usage_of(last) if isinstance(last, dict)
                     else None) or spent
            if spent:
                costs.merge(spent)
        ch.close()
    if not isinstance(out, dict) or not (
            isinstance(out.get("error"), dict) or "res" in out):
        raise ModalIngestError(f"analyze_r2 returned {out!r}"[:300])
    return out
