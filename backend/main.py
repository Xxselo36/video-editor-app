"""Cleo Web Backend — FastAPI app.

Replaces the standalone HTTP server in plugins/premiere/ for web-app use.
Imports the same pipeline code from src/ so there is exactly one
implementation of analyze/render/SmartCam/voice-triggers across both
the desktop plugin and the web app.

Loads repo-root .env on import so ANTHROPIC_API_KEY (and other secrets)
are available to backend.llm without manual `export` per shell.

Accounts (backend/auth.py, Clerk) and billing (backend/billing.py +
backend/accounts.py, Stripe) are off until their env vars are set;
while off, every route works anonymously exactly as before. So do the
access gate and the cost guard (backend/access.py, backend/guard.py:
CLEO_ACCESS_GATE, CLEO_COST_GUARD) and the owner's admin API
(backend/admin_api.py). Those modules are imported only here (and
access by the task queue worker's length gate, in this process) — the
desktop app and the Modal image load backend.pipeline & co. without
them (and without PyJWT).

Run dev server:
    ./venv313/bin/uvicorn backend.main:app --reload --port 8000

Production:
    ./venv313/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000 \\
        --workers 1

Exactly ONE process: jobs run as threads of it, admission control (the
analysis/render queues, per-user limits, disk reservations) and editor
save ordering are in-process state. A second worker would double every
limit, and the boot recovery (mark_stuck_as_error) and the orphaned-job
sweep (_sweep_orphaned_jobs) would fail the other worker's running jobs. The database is not the limit any more: with
DATABASE_URL set, Postgres (backend/db.py, backend/pg.py) is the source
of truth and safe across processes (row locks, compare-and-set, advisory
locks for the quota) — but keep --workers 1 until the task queue (WP4)
replaces the in-process state. The SQLite store (no DATABASE_URL) is
one-process only.

Job media (backend/media.py): every byte of a job — upload, mezzanine,
proxy, previews, renders — lives under jobs/{id}/ (uploads/ for browser
uploads) in the job's store (Job.media_store): the local disk
(CLEO_MEDIA_ROOT, the default) or, for jobs created while
CLEO_MEDIA_BACKEND=r2, R2 — media routes then answer with a 307 to a
presigned GET. Analyses and local renders work in a per-job workspace
under CLEO_TMP_ROOT (default <work root>/tmp), removed when they end.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Allow `from src...` imports when run from repo root
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Load repo-root .env so ANTHROPIC_API_KEY etc. are available without
# requiring an explicit `export` in every shell.
try:
    from dotenv import load_dotenv
    load_dotenv(_REPO_ROOT / ".env")
except ImportError:
    pass

import asyncio
import copy  # noqa: E402
import errno
import functools
import hashlib
import hmac
import inspect
import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Iterable, Iterator
from urllib.parse import urlencode
from weakref import WeakValueDictionary

from contextlib import asynccontextmanager, contextmanager
import time

from fastapi import (
    BackgroundTasks, Body, Depends, FastAPI, File, Form, Header, HTTPException,
    Request, UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

import backend.pipeline as pipeline
from backend import accounts, auth, billing, costs, db, media, observability
# Phase 2 (backend plan §5): who may start paid work, the per-account
# cost guard, the owner's admin API.
from backend import access, admin_api, guard, identity  # noqa: E402
# Phase 3, behind the billing switch: ordering, changing and ending a
# contract, and the owner's side of it. Deleting an account isn't.
from backend import (account_deletion, admin_accounts,  # noqa: E402
                     admin_contracts, admin_credits, change_api, contract_api,
                     contract_deps, contract_loop, orders, orders_api,
                     stripe_setup)
from backend import doc as edit_doc  # noqa: E402
from backend import captions_v2  # noqa: E402
from backend import font_subset  # noqa: E402
from backend import ears  # noqa: E402
from backend import errors  # noqa: E402
from backend import exports  # noqa: E402
from backend import length_cap  # noqa: E402
from backend import limits  # noqa: E402
from backend import storage
from backend import taskq  # noqa: E402
from backend import leader as task_leader  # noqa: E402
from backend import uploads as upl
from backend import prefs as user_prefs  # noqa: E402
from backend import provider_keys  # noqa: E402
from backend import recut  # noqa: E402
from backend import span_transcribe as span_tx  # noqa: E402
from backend.whisper_groq import SPOKEN_LANGUAGES  # noqa: E402
from backend import worker as task_worker  # noqa: E402
from backend.auth import (
    User, current_user, download_user, media_user, require_user,
)
from backend.jobs import (
    DEFAULT_PLAN, EDIT_GRACE_S, EVENTS_KEEP_DAYS, PLAN_RETENTION_DAYS,
    RUNNING_STATUSES, STORAGE_GRACE_S, TRANSCRIPT, DuplicateKey, Job,
    edit_days, end_of_editing, keep_days, new_job_id, retention_days,
    storage_answer, storage_dates, storage_rule, store, timeline_seconds,
    transcript_but, was_exported,
)
from backend.pipeline import EXPORT_FORMATS, analyze_only
from backend.security_headers import SecurityHeadersMiddleware

# Media tokens (?t=) must not end up in the access log, nor a flood of
# refused requests.
auth.install_log_filter()
limits.install_log_filter()

# Error monitoring (Sentry): a no-op unless SENTRY_DSN is set.
observability.init_sentry()

# Track active worker threads so shutdown can wait for them before
# letting the container die. Deploys used to kill mid-flight jobs;
# now they wait up to _SHUTDOWN_GRACE_SEC for work in progress.
_active_jobs: set[str] = set()
_active_lock = threading.Lock()
_shutdown_grace_sec = float(os.environ.get("CLEO_SHUTDOWN_GRACE_SEC", "180"))


def _register_active(job_id: str) -> None:
    with _active_lock:
        _active_jobs.add(job_id)


def _release_active(job_id: str) -> None:
    with _active_lock:
        _active_jobs.discard(job_id)


# Jobs deleted by their owner (DELETE /jobs/{id}) while a thread of this
# process may still work on them (the WP1 path): their analysis or
# render stops at its next check, stores nothing more and settles
# nothing — no error state, refund, event or error report. (The task
# queue's workers learn it from their heartbeat: fenced out.) Kept a
# day, longer than any analysis or render runs.
_DELETED_HERE: dict[str, float] = {}
_DELETED_KEEP_S = 86400.0


def _note_deleted(job_id: str) -> None:
    now = time.time()
    with _active_lock:
        for old in [k for k, at in _DELETED_HERE.items()
                    if now - at > _DELETED_KEEP_S]:
            del _DELETED_HERE[old]
        _DELETED_HERE[job_id] = now


def _forget_deleted(job_id: str) -> None:
    """The delete didn't go through: its work goes on."""
    with _active_lock:
        _DELETED_HERE.pop(job_id, None)


def _deleted_meanwhile(job_id: str) -> bool:
    """Was the job deleted while this process worked on it?"""
    return job_id in _DELETED_HERE


def _stop_if_deleted(job_id: str) -> None:
    """Before a worker stores a file: none for a deleted job."""
    if _deleted_meanwhile(job_id):
        raise InterruptedError("the job was deleted")


# ── Admission control ────────────────────────────────────────────────
# Overload becomes a visible queue instead of a crash. At most
# CLEO_MAX_ANALYZE analyses and CLEO_MAX_RENDER renders run at once; the
# others wait in line (status "processing", message "queued", with a
# queue_position). Beyond CLEO_MAX_QUEUE waiting analyses new uploads get
# 503 server_busy (+ Retry-After), one account may have at most
# CLEO_MAX_ACTIVE_PER_USER jobs in flight (429 too_many_active_jobs),
# uploads are capped in size and length (413) and each one reserves disk
# space for what its analysis will write (507). All in-process state —
# this backend is exactly one process (module docstring).


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return float(default)


def _env_int(name: str, default: int) -> int:
    return int(_env_float(name, default))


def _plain(n: float) -> float | int:
    """4.0 → 4 in error bodies."""
    return int(n) if float(n).is_integer() else n


class ApiRefusal(Exception):
    """A deliberate refusal, answered as {"detail": code, **extra} with
    `headers` (exception handler below)."""

    def __init__(self, status: int, detail: str,
                 headers: dict[str, str] | None = None, **extra: Any) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.headers = headers
        self.extra = extra


def _max_upload_gb() -> float:
    """The upload cap in decimal GB (CLEO_MAX_UPLOAD_GB, default 10: an
    iPhone original of 4K at 60 fps reaches 10 GB at about 12 minutes).
    Safe at 10 with the production setup (uploads go to R2 in parts,
    analysis on Modal): nothing on this server downloads the upload."""
    return _env_float("CLEO_MAX_UPLOAD_GB", 10)


# R2, like S3, takes at most 5 GiB in one PUT: the single-PUT upload
# (/uploads/presign, any CLEO_UPLOAD_MODE but multipart) can't send
# more, whatever CLEO_MAX_UPLOAD_GB says. 5 GB (decimal, as every cap
# here) stays under it.
_SINGLE_PUT_MAX_GB = 5.0


def _upload_cap_gb(single_put: bool = False) -> float:
    """The cap an upload is held to: CLEO_MAX_UPLOAD_GB, and no more than
    one PUT takes for a single-PUT upload."""
    cap = _max_upload_gb()
    return min(cap, _SINGLE_PUT_MAX_GB) if single_put else cap


def _web_upload_cap_gb() -> float:
    """The cap the web app sends files under (GET /config): the
    single-PUT one unless uploads are multipart."""
    return _upload_cap_gb(single_put=_upload_mode() != "multipart")


def _max_minutes(light: bool = False) -> float:
    """The length cap of a source of this class (backend/length_cap.py):
    CLEO_MAX_MINUTES for heavy and unknown ones, CLEO_MAX_MINUTES_LIGHT
    for light ones."""
    return length_cap.minutes(light)


def _too_big(size: float | None, single_put: bool = False) -> bool:
    return size is not None and size > _upload_cap_gb(single_put) * 1e9


def _too_long(seconds: float | None, light: bool = False) -> bool:
    # +1 s: container durations and the browser's reading round a bit.
    # A cap <= 0: no cap (like _cap_settings and GET /config).
    return length_cap.too_long(seconds, light)


def _min_seconds() -> float:
    """The shortest upload that is analysed (CLEO_MIN_SECONDS, default 3;
    0 turns the check off)."""
    return _env_float("CLEO_MIN_SECONDS", 3)


def _too_short(seconds: float | None) -> bool:
    # 0.1 s of slack for how containers round their length. Unknown
    # (None) passes: the analysis finds out.
    return (seconds is not None and _min_seconds() > 0
            and seconds < _min_seconds() - 0.1)


def _file_too_large(single_put: bool = False) -> ApiRefusal:
    return ApiRefusal(413, "file_too_large",
                      max_gb=_plain(_upload_cap_gb(single_put)))


def _video_too_long(light: bool = False) -> ApiRefusal:
    """413 video_too_long naming the cap that applied (the class's)."""
    return ApiRefusal(413, "video_too_long",
                      max_minutes=_plain(_max_minutes(light)))


def _picture_too_large(picture: length_cap.Picture | None) -> ApiRefusal | None:
    """413 picture_too_large for more pixels than are taken, a frame or a
    second (backend/length_cap.py Picture.too_large; + max_fps where only
    the frame rate is too high); None for any other picture, also an
    unknown one."""
    if picture is None or not picture.too_large:
        return None
    return ApiRefusal(413, "picture_too_large", **picture.too_large_params)


def _cap_settings(settings: dict) -> dict:
    """settings["_max_seconds"] no higher than the cap of the job's class
    (settings[length_cap.LIGHT_KEY], set by POST /jobs)."""
    return length_cap.cap_settings(settings)


def _client_picture(payload: dict) -> length_cap.Picture | None:
    """The picture as the browser read it (presign / multipart init:
    `width`, `height`, `fps` next to `duration`); None when not sent."""
    return length_cap.picture_from(payload.get("width"),
                                   payload.get("height"), payload.get("fps"))


def _server_busy() -> ApiRefusal:
    return ApiRefusal(503, "server_busy", headers={"Retry-After": "120"})


def _log_error(line: str, logger: str = "backend.main") -> None:
    """An ERROR line: Railway's log and, with SENTRY_DSN, Sentry (as
    backend/leader.py _log_error)."""
    print(line, flush=True)
    logging.getLogger(logger).error(line)


# ── The daily spend cap (the open beta's hard budget stop) ──────────
# Every paid stage books what it cost when it ends (the spend ledger,
# costs.tracking — GET /admin/costs spend_last_24h_usd). Once the
# non-test spend of the last 24 h reaches CLEO_SPEND_CAP_USD_PER_DAY
# (default 25; <= 0 switches the cap off) new uploads are refused —
# multipart init, presign, POST /jobs — with 503 beta_full_today and
# Retry-After 3600; new exports only from twice the cap, so projects
# already analysed can still be finished. Running work is never
# stopped. The sum is read at most once a minute per process; a read
# that fails keeps the last value. The cost tests' own spend (jobs
# tagged _cost_test, which needs the admin token: _clean_settings)
# doesn't count: checking the system must not fill the beta.
_SPEND_TTL_S = 60.0
_SPEND_LOCK = threading.Lock()
# at: when it was last read (monotonic); usd: the sum then (None: never
# read); error: that read failed; state: what this process last saw
# (_spend_state), for the one log line per change; until: guard.full_until
# while something is refused.
_SPEND: dict[str, Any] = {"at": float("-inf"), "usd": None, "error": False,
                          "state": "open", "until": (None, None)}


def _spend_cap_usd() -> float:
    return _env_float("CLEO_SPEND_CAP_USD_PER_DAY", 25)


def _spend_alert_usd() -> float:
    """GET /status spend_high from this (CLEO_SPEND_ALERT_USD_PER_DAY,
    default 10; <= 0: off). The daily cost guard on GitHub reads it from
    GET /admin/costs (.github/scripts/cost_guard.py)."""
    return _env_float("CLEO_SPEND_ALERT_USD_PER_DAY", 10)


def _bookings(since: float, exclude_tests: bool = False
              ) -> list[tuple[float, float]]:
    """(time, USD) of what the spend ledger booked from `since` on."""
    return [(float(e["at"]), float((e.get("data") or {}).get("usd") or 0.0))
            for e in store.events(since, kinds=("spend",))
            if not (exclude_tests and (e.get("data") or {}).get("test"))]


def spend_since(since: float, exclude_tests: bool = False) -> float:
    """What the spend ledger booked from `since` on (GET /admin/costs
    spend_last_24h_usd); `exclude_tests`: without the cost tests' own."""
    return sum(usd for _, usd in _bookings(since, exclude_tests))


def _spend_state(usd: float | None) -> str:
    """"open", "uploads" (new uploads refused) or "all" (exports too)."""
    cap = _spend_cap_usd()
    if usd is None or cap <= 0 or usd < cap:
        return "open"
    return "all" if usd >= 2 * cap else "uploads"


_SPEND_FLIPS = {
    "uploads": "DAILY SPEND CAP REACHED — new uploads refused (503 "
               "beta_full_today), exports go on up to twice the cap",
    "all": "TWICE THE DAILY SPEND CAP — new uploads and exports refused "
           "(503 beta_full_today)",
    "open": "spend under the daily cap again — uploads and exports "
            "accepted",
}


def _spend_24h() -> float | None:
    """The non-test spend of the last 24 h, read at most _SPEND_TTL_S
    ago (None: not read yet, or never readable). Logs one ERROR line
    when the cap state this process sees changes (numbers only)."""
    with _SPEND_LOCK:
        if time.monotonic() - _SPEND["at"] < _SPEND_TTL_S:
            return _SPEND["usd"]
        _SPEND["at"] = time.monotonic()
        try:
            _SPEND["usd"] = spend_since(time.time() - 86400,
                                        exclude_tests=True)
            _SPEND["error"] = False
        except Exception as e:
            _SPEND["error"] = True
            print(f"[spend] reading the spend ledger failed "
                  f"({type(e).__name__}) — the last value stays",
                  flush=True)
        usd = _SPEND["usd"]
        state, before = _spend_state(usd), _SPEND["state"]
        _SPEND["state"] = state
        _SPEND["until"] = _spend_until() if state != "open" else (None, None)
    if state != before:
        _log_error(f"[spend] {_SPEND_FLIPS[state]}: {usd or 0:.2f} USD in the "
                   f"last 24 h, cap {_spend_cap_usd():g} USD per day "
                   "(CLEO_SPEND_CAP_USD_PER_DAY)")
    return usd


def _spend_until() -> tuple[float | None, float | None]:
    """guard.full_until of the cap; only the refusal's words need it, so a
    read that fails changes nothing else."""
    now = time.time()
    try:
        return guard.full_until(_bookings(now - 86400, exclude_tests=True),
                                now, _spend_cap_usd())
    except Exception as e:
        print(f"[spend] until when the cap holds is not known "
              f"({type(e).__name__})", flush=True)
        return None, None


def _check_spend_cap(export: bool = False) -> None:
    """503 beta_full_today (+ Retry-After) for a new upload from the daily
    spend cap on, for a new export (`export`) from twice the cap;
    params.resets_at: when it goes on, as far as is booked now."""
    state = _spend_state(_spend_24h())
    if state == "all" or (state == "uploads" and not export):
        raise _beta_full(_SPEND["until"][export])


def _beta_full(resets_at: float | None) -> ApiRefusal:
    return ApiRefusal(503, "beta_full_today",
                      headers={"Retry-After": "3600"},
                      **errors.resets_at_param(resets_at))


# ── The cost gate: the daily cap, or the per-account guard ──────────
# Phase 2 (backend/guard.py, CLEO_COST_GUARD): with the guard on, a
# signed-in caller meets an account's fair-use budget and the global
# breaker instead of the daily cap above; anonymous callers (accounts
# off) keep the cap. Off (the default) and in shadow the cap holds for
# everyone as before; shadow records what the guard would refuse.


def _retry_after(seconds: Any) -> str:
    """Retry-After of a usage_limit: whole seconds, 60 s to a day."""
    try:
        s = math.ceil(float(seconds))
    except (TypeError, ValueError, OverflowError):
        s = 3600
    return str(min(86400, max(60, s)))


def _cost_gate(user: User | None, export: bool = False,
               action: str = "upload") -> None:
    """Where paid work starts — a new upload (multipart init, presign,
    POST /jobs) or, `export`, a new export / span re-transcription (from
    twice the daily cap, as before): the cost limits. An anonymous
    caller, or anyone while the guard is off, meets the daily spend cap
    (_check_spend_cap); in shadow the guard only records what it would
    refuse, then the cap holds. On: 429 usage_limit (+ scope, resets_at,
    Retry-After) when the account's budget is used up, 503
    beta_full_today (+ resets_at, Retry-After 3600) when the breaker holds
    `action` back. Blocking (the guard reads the spend ledger)."""
    mode = guard.mode() if user is not None else "off"
    if mode == "on":
        try:
            guard.check(user, action=action, export=export)
        except guard.UsageLimit as e:
            raise ApiRefusal(429, "usage_limit",
                             headers={"Retry-After": _retry_after(
                                 e.retry_after_s)},
                             scope=e.scope,
                             **errors.resets_at_param(e.resets_at))
        except guard.BreakerOpen as e:
            raise _beta_full(e.resets_at)
        return
    if mode == "shadow":
        try:
            guard.shadow(user, action=action, export=export)
        except Exception as e:   # recording must never refuse anybody
            print(f"[guard] shadow check failed: {type(e).__name__}",
                  flush=True)
    _check_spend_cap(export)


class _SlotQueue:
    """Work slots handed out in arrival order: at most limit() jobs hold
    one, the others wait and know their 1-based place in line — a fair
    threading.BoundedSemaphore that can tell positions."""

    def __init__(self, limit: Callable[[], int]) -> None:
        self._limit = limit
        self._cond = threading.Condition()
        self._running: set[str] = set()
        self._waiting: list[str] = []
        # enqueue()d places whose worker hasn't called acquire() yet.
        self._owners: dict[str, threading.Thread] = {}
        # Place each waiter last reported through on_wait.
        self._published: dict[str, int] = {}
        # Winners still writing their start status (on_start).
        self._starting = 0
        self._closed = False
        # Places given up (withdraw: the job was deleted) whose worker
        # still has to learn it: its acquire() returns False.
        self._withdrawn: set[str] = set()

    def limit(self) -> int:
        return max(1, self._limit())

    def _prune(self) -> None:
        """Drop enqueue()d places whose worker ended without taking them."""
        dead = [j for j, t in self._owners.items()
                if t.ident is not None and not t.is_alive()]
        for job_id in dead:
            del self._owners[job_id]
            self._published.pop(job_id, None)
            if job_id in self._waiting:
                self._waiting.remove(job_id)
        if dead:
            self._cond.notify_all()

    def _position(self, job_id: str) -> int | None:
        self._prune()
        if job_id not in self._waiting:
            return None
        free = max(0, self.limit() - len(self._running))
        pos = self._waiting.index(job_id) + 1 - free
        return pos if pos > 0 else None

    def _may_publish(self, job_id: str) -> bool:
        """New places are shown front to back, and only once the jobs
        that just got a slot no longer show theirs (on_start): no two
        jobs ever show the same place in line."""
        if self._starting:
            return False
        for other in self._waiting[:self._waiting.index(job_id)]:
            if self._published.get(other) != self._position(other):
                return False
        return True

    def enqueue(self, job_id: str, worker: threading.Thread) -> int | None:
        """Take `job_id`'s place in line now, from the request handler,
        for `worker` (a thread about to start and call acquire(), which
        takes the place over). Returns the real position — concurrent
        requests can't compute the same one — or None: a slot is free.
        Also for a job whose last worker still holds its slot (an export
        tried again the moment the failed one is back in review, while
        that one's thread clears up): this one waits for it."""
        with self._cond:
            if self._closed or job_id in self._waiting:
                return None
            self._waiting.append(job_id)
            self._owners[job_id] = worker
            pos = self._position(job_id)
            if pos is not None:  # what the handler answers and shows
                self._published[job_id] = pos
            return pos

    def acquire(self, job_id: str,
                on_wait: Callable[[int], None] | None = None,
                on_start: Callable[[], None] | None = None) -> bool:
        """Block until `job_id` may run. on_wait(position) is called
        (without the lock) whenever its place in line changes; on_start()
        once it got a slot, before the others in line publish their new
        places (_may_publish: two jobs never both show #1). A job has one
        slot at a time: a worker enqueue()d while the job's last one
        still holds it starts once that has let go (release) — they share
        a workspace. False, with nothing acquired, for a job that is
        already queued or running (unless enqueue()d for this thread),
        and once the queue is closed (shutdown)."""
        with self._cond:
            if job_id in self._withdrawn:
                self._withdrawn.discard(job_id)
                return False
            if self._owners.get(job_id) is threading.current_thread():
                del self._owners[job_id]
            elif (self._closed or job_id in self._running
                    or job_id in self._waiting):
                return False
            else:
                self._waiting.append(job_id)
        reported: int | None = None
        try:
            while True:
                with self._cond:
                    while True:
                        if self._closed:
                            return False
                        if job_id in self._withdrawn:
                            self._withdrawn.discard(job_id)
                            return False
                        pos = self._position(job_id)
                        if pos is None and job_id not in self._running:
                            self._waiting.remove(job_id)
                            self._running.add(job_id)
                            self._starting += 1
                            break
                        if (pos is not None and pos != reported
                                and self._may_publish(job_id)):
                            break
                        self._cond.wait()
                if pos is None:
                    break
                reported = pos
                if on_wait is not None:
                    try:
                        on_wait(pos)
                    except Exception as e:
                        print(f"[queue] position update for {job_id} "
                              f"failed: {e}", flush=True)
                with self._cond:
                    self._published[job_id] = pos
                    self._cond.notify_all()
        finally:
            with self._cond:
                self._published.pop(job_id, None)
                if job_id in self._waiting:
                    self._waiting.remove(job_id)
                    self._cond.notify_all()
        try:
            if on_start is not None:
                on_start()
        except Exception as e:
            print(f"[queue] start update for {job_id} failed: {e}",
                  flush=True)
        finally:
            with self._cond:
                self._starting -= 1
                self._cond.notify_all()
        return True

    def withdraw(self, job_id: str) -> bool:
        """The job was deleted while it waits in line (or before its
        worker took its place): the place goes now — the others move up
        — and its worker's acquire() returns False. True if it waited
        (not for a job that holds a slot: its work stops at its next
        check)."""
        with self._cond:
            if job_id not in self._waiting and job_id not in self._owners:
                return False
            self._withdrawn.add(job_id)
            self._owners.pop(job_id, None)
            self._published.pop(job_id, None)
            if job_id in self._waiting:
                self._waiting.remove(job_id)
            self._cond.notify_all()
            return True

    def cancel(self, job_id: str) -> None:
        """Give up an enqueue()d place whose worker never started."""
        with self._cond:
            self._withdrawn.discard(job_id)
            if self._owners.pop(job_id, None) is not None:
                self._published.pop(job_id, None)
                if job_id in self._waiting:
                    self._waiting.remove(job_id)
                self._cond.notify_all()

    def release(self, job_id: str) -> None:
        with self._cond:
            self._running.discard(job_id)
            self._cond.notify_all()

    def position(self, job_id: str) -> int | None:
        with self._cond:
            if job_id not in self._waiting:
                return None
            return self._position(job_id)

    def waiting_count(self) -> int:
        """How many wait for a slot now (beyond the free ones)."""
        with self._cond:
            self._prune()
            free = max(0, self.limit() - len(self._running))
            return max(0, len(self._waiting) - free)

    def close(self) -> None:
        """Shutdown: nobody waiting starts any more (the boot after the
        restart fails / refunds those jobs, like interrupted ones)."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()


_ANALYZE_SLOTS = _SlotQueue(lambda: _env_int("CLEO_MAX_ANALYZE", 2))
# Modal renders mostly wait on Modal (a thread + the mezzanine upload
# each); without Modal a render is a local MoviePy encode, as heavy as
# an analysis.
_RENDER_SLOTS = _SlotQueue(lambda: _env_int(
    "CLEO_MAX_RENDER", 4 if os.environ.get("MODAL_TOKEN_ID") else 2))


def _bytes_on_disk(entry: dict) -> int:
    """What an in-flight job has written so far (upload + workspace)."""
    total = 0
    paths = []
    if entry.get("upload"):
        paths.append(Path(entry["upload"]))
    if entry.get("job_id"):
        for job_dir in (_workspace(entry["job_id"]),
                        _WORK_ROOT / entry["job_id"]):
            if job_dir.is_dir():
                paths.extend(p for p in job_dir.iterdir())
    for path in paths:
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass
    return total


# What the analysis of an R2 upload writes into its workspace
# (_run_analyze_inner + pipeline.analyze_only): the downloaded source
# (S); normalized.mp4, the mezz (M: libx264 crf 18 "fast" at 1080p — its
# size follows the length, not the upload); the 720p proxy (same pass)
# and the cut preview. The source is deleted right after the normalize
# (on_normalized), so the peak is S + M (normalizing) or M + M' (SmartCam
# writing its reframed copy next to the mezz), plus proxy + preview:
# max(S, M) + M + small (S + M + small without SmartCam).
# Measured (10 s clips through _normalize_orientation):
# 4K30 / 4K60 HEVC phone clips (46 / 56 Mbit/s) → 9–11 Mbit/s mezz (0.2×
# the upload); 1080p30 H.264 16 Mbit/s → 15; 1080p60 HEVC 18 → 16; a
# pathological 1080p60 of pure sensor noise 33 → 45; proxy ≤ 0.6.
# CLEO_DISK_MEZZ_MBPS (40) is M's ceiling, CLEO_DISK_PREVIEW_MBPS (10)
# that of proxy + preview together. Without a known length (a legacy body
# upload, a streamed WebM) the need stays the old CLEO_DISK_FACTOR × S,
# and it is never more than that either.


def _disk_factor() -> float:
    return _env_float("CLEO_DISK_FACTOR", 3.5)


def _disk_mezz_mbps() -> float:
    return _env_float("CLEO_DISK_MEZZ_MBPS", 40)


def _disk_preview_mbps() -> float:
    return _env_float("CLEO_DISK_PREVIEW_MBPS", 10)


def _disk_need(size: float | None, seconds: float | None = None,
               smartcam: bool = True) -> float:
    """Bytes the analysis of an upload of `size` bytes and `seconds`
    length writes at its peak (see above); `smartcam` False (the job's
    settings ask for no reframe): no second mezz, S + M + small."""
    size = max(0.0, float(size or 0.0))
    legacy = _disk_factor() * size
    try:
        secs = float(seconds or 0.0)
    except (TypeError, ValueError):
        secs = 0.0
    if not (secs > 0 and math.isfinite(secs)):
        return legacy
    mezz = secs * _disk_mezz_mbps() * 1e6 / 8
    small = secs * _disk_preview_mbps() * 1e6 / 8
    peak = (max(size, mezz) + mezz) if smartcam else size + mezz
    return min(legacy, peak + small)


class DiskRefusal(HTTPException):
    """507 server_storage_full (the same body as before) with the numbers
    behind it, for the upload_refused event — never sent to the client."""

    def __init__(self, free: float, reserved: float, need: float) -> None:
        super().__init__(507, "server_storage_full")
        self.free, self.reserved, self.need = free, reserved, need


def _upload_entry_ttl_s() -> float:
    """An upload being accepted (kind "upload", no thread) older than
    this is a leftover (CLEO_UPLOAD_ENTRY_TTL_S, default 2 h; 0 = never
    swept): POST /jobs releases its entry in a finally, within seconds."""
    return _env_float("CLEO_UPLOAD_ENTRY_TTL_S", 7200)


class _Inflight:
    """This process's work in flight, per owner: uploads being accepted
    by POST /jobs (kind "upload") and analysis / render worker threads.
    Feeds the per-user limit, the queue cap, queue-position hints and
    the disk reservations. Entries of worker threads drop out by
    themselves once the thread has ended; thread-less ones when released
    — or, should one ever be left behind, after _upload_entry_ttl_s (it
    would otherwise count against the queue cap and hold its disk
    reservation against every upload until a restart)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, dict] = {}

    def _live(self) -> list[dict]:
        now = time.monotonic()
        ttl = _upload_entry_ttl_s()
        dead = [k for k, e in self._entries.items()
                if (e["thread"] is not None and not e["thread"].is_alive())
                or (e["thread"] is None and ttl > 0
                    and now - e.get("at", now) > ttl)]
        for k in dead:
            e = self._entries.pop(k)
            if e["thread"] is None:
                print(f"[jobs] dropped a stale {e['kind'] or 'upload'} "
                      f"entry ({now - e.get('at', now):.0f} s old, "
                      f"{e['need'] / 1e9:.1f} GB reserved)", flush=True)
        return list(self._entries.values())

    @staticmethod
    def _entry(owner: str | None, kind: str) -> dict:
        return {"owner": owner, "kind": kind, "thread": None, "need": 0.0,
                "upload": None, "job_id": None, "at": time.monotonic()}

    def _check(self, user: User | None, exempt: bool = False) -> None:
        live = self._live()
        if user is not None and not user.is_service and not exempt:
            limit = _env_int("CLEO_MAX_ACTIVE_PER_USER", 2)
            if limit > 0 and sum(e["owner"] == user.id for e in live) >= limit:
                raise ApiRefusal(429, "too_many_active_jobs")
        backlog = sum(e["kind"] in ("upload", "analyze") for e in live)
        waiting = backlog + 1 - _ANALYZE_SLOTS.limit()
        if waiting > _env_int("CLEO_MAX_QUEUE", 20):
            raise _server_busy()

    def check(self, user: User | None, exempt: bool = False) -> None:
        """Would one more upload be admitted? (presign: say no before the
        bytes are sent). Raises ApiRefusal 429 / 503. `exempt`: the
        caller's per-account limit doesn't apply (access.limits_exempt,
        asked outside the lock); the queue's does."""
        with self._lock:
            self._check(user, exempt)

    def admit(self, user: User | None, exempt: bool = False) -> str:
        """Hold a place for one upload (POST /jobs) or refuse it (429 /
        503). Returns the token for reserve_disk / attach / release.
        `exempt` as for check."""
        with self._lock:
            self._check(user, exempt)
            token = f"upload:{uuid.uuid4().hex}"
            self._entries[token] = self._entry(user.id if user else None,
                                               "upload")
            return token

    def reserve_disk(self, token: str | None, size: float,
                     upload_path: str | None = None,
                     seconds: float | None = None,
                     smartcam: bool = True) -> None:
        """Size-aware free-space check: what the upload's analysis will
        write (_disk_need: from its length when known, else
        CLEO_DISK_FACTOR (3.5) × the upload) must fit beside what the
        other jobs in flight will still write, plus the
        CLEO_MIN_FREE_GB floor — so parallel uploads can't all pass the
        same check. The editor's proxy cache (on the same disk) is
        emptied first when that makes it fit. Recorded under `token`
        (None = only check, for presign / multipart init). Raises 507
        server_storage_full (DiskRefusal)."""
        need = _disk_need(size, seconds, smartcam)
        for attempt in (1, 2):
            # The filesystem is scanned WITHOUT the lock: the event loop
            # takes it too (admit / attach / release), and a scan per
            # entry per upload under it turned a burst of uploads into
            # loop stalls.
            with self._lock:
                self._live()
                snapshot = [e for k, e in self._entries.items()
                            if k != token]
            written = {id(e): _bytes_on_disk(e) for e in snapshot}
            # Where the analysis writes: its workspace (CLEO_TMP_ROOT).
            free = shutil.disk_usage(_TMP_ROOT).free
            with self._lock:
                # Entries that came in meanwhile count in full; bytes
                # written since the scan are both in `free` and in the
                # reservations, so the stale numbers still add up.
                others = sum(max(0.0, e["need"] - written.get(id(e), 0))
                             for k, e in self._entries.items() if k != token)
                short = need + _MIN_FREE_BYTES - (free - others)
                if short <= 0:
                    entry = self._entries.get(token) if token else None
                    if entry is not None:
                        entry["need"] = need
                        entry["upload"] = upload_path
                    return
            # A cache, not work: give its room to the upload when that is
            # enough (it refills from the media store on demand). Only
            # for a real reservation: a check (token None) deletes
            # nothing — it passes when the room could be made.
            if attempt == 1 and token is None:
                if _proxy_cache_reclaim(short, dry_run=True) >= short:
                    return
                break
            if attempt == 1 and _proxy_cache_reclaim(short) >= short:
                continue
            break
        print(f"[jobs] refusing upload: {free / 1e9:.1f} GB free, "
              f"{others / 1e9:.1f} GB reserved, "
              f"{need / 1e9:.1f} GB needed", flush=True)
        raise DiskRefusal(free, others, need)

    def room(self) -> tuple[float, float]:
        """(free bytes on CLEO_TMP_ROOT, bytes the jobs in flight will
        still write there) — reserve_disk's numbers, for reports."""
        with self._lock:
            self._live()
            snapshot = list(self._entries.values())
        others = sum(max(0.0, e["need"] - _bytes_on_disk(e))
                     for e in snapshot)
        return float(shutil.disk_usage(_TMP_ROOT).free), others

    def snapshot(self) -> list[dict[str, Any]]:
        """The live entries, for /admin/capacity and the upload_refused
        events: kind, age, reservation, whether a worker thread runs —
        no owners, no job ids."""
        now = time.monotonic()
        with self._lock:
            live = self._live()
            return [{"kind": e["kind"] or "upload",
                     "age_s": round(now - e.get("at", now), 1),
                     "need_gb": round(e["need"] / 1e9, 3),
                     "has_thread": e["thread"] is not None}
                    for e in live]

    def counts(self) -> dict[str, Any]:
        """Live entries per kind and their reservations in all (GB)."""
        out: dict[str, Any] = {"n_upload": 0, "n_analyze": 0, "n_render": 0}
        reserved = 0.0
        for e in self.snapshot():
            key = f"n_{e['kind']}"
            out[key] = out.get(key, 0) + 1
            reserved += e["need_gb"]
        out["reserved_gb"] = round(reserved, 3)
        return out

    def attach(self, token: str, job_id: str,
               thread: threading.Thread) -> None:
        """The upload became job `job_id`, analysed by `thread`."""
        with self._lock:
            entry = self._entries.pop(token, None) or self._entry(None, "")
            entry.update(kind="analyze", job_id=job_id, thread=thread)
            self._entries[job_id] = entry

    def track(self, job_id: str, owner: str | None, kind: str,
              thread: threading.Thread) -> None:
        with self._lock:
            entry = self._entry(owner, kind)
            entry.update(job_id=job_id, thread=thread)
            self._entries[job_id] = entry

    def release(self, key: str,
                worker: threading.Thread | None = None) -> None:
        """`worker`: only while the entry is this thread's (track) — the
        job's next run has one of its own under the same key."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and (worker is None
                                      or entry["thread"] is worker):
                del self._entries[key]

    def job_ids(self) -> set[str]:
        """Jobs with a live worker thread (analysis or render, also
        while it waits in line) in this process."""
        with self._lock:
            return {e["job_id"] for e in self._live() if e["job_id"]}


_INFLIGHT = _Inflight()


class _ProgressWriter:
    """progress_cb of a worker: at most one store write per
    CLEO_PROGRESS_INTERVAL_S (1 s) per job — ticks in between are
    coalesced and the newest is written when the interval ends. Writes
    only while the job is still 'processing', so a late tick can never
    overwrite the result (awaiting_review / done / error) the worker
    stored; close() before storing it.

    The progress it writes never goes down within the run (one writer
    each), as backend/worker.py's ProgressWriter: the analysis' steps
    report up to 90 before its cleanup reports 85 — a page opened fresh
    must not show less than before."""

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
        # The write happens under our lock: ticks stay in order, and
        # close() returns only after an in-progress write is done.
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
                store.update_if(self.job_id, "processing", **fields)
            except Exception as e:
                # (never the message: Postgres quotes the row it failed
                # on — here the progress text, words of the transcript)
                print(f"[job {self.job_id}] progress write failed: "
                      f"{errors.failure_summary(e)}", flush=True)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._pending = None
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()


def _queued_writer(job_id: str, expect: tuple[str, ...]
                   ) -> Callable[[int], None]:
    """on_wait for _SlotQueue.acquire: show the job as waiting in line."""
    def _write(pos: int) -> None:
        store.update_if(job_id, expect, status="processing",
                        **errors.stage("queued"), queue_position=pos)
    return _write


def _start_writer(job_id: str, expect: tuple[str, ...], message: str
                  ) -> Callable[[], None]:
    """on_start for _SlotQueue.acquire: the job left the line.
    `message`: its progress text (a StageMessage writes the stage too)."""
    def _write() -> None:
        store.update_if(job_id, expect, status="processing",
                        **errors.stage_fields(message),
                        progress=1.0, queue_position=None)
    return _write


def _log_llm_key() -> None:
    """Startup: without ANTHROPIC_API_KEY backend/llm.py leaves its steps
    out without a word — every export without post text and hashtags, no
    bonus clips. Say it as an ERROR (GET /status: anthropic_key)."""
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        _log_error("[llm] ANTHROPIC_API_KEY is not set: exports come "
                   "without post text and hashtags, and no bonus clips "
                   "are cut", logger="backend.llm")


def _accepts(fn: Callable, name: str) -> bool:
    """Does fn take keyword `name`? (analyze_only's on_normalized.)"""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is p.VAR_KEYWORD
                                 for p in params.values())


@asynccontextmanager
async def lifespan(app_: FastAPI):
    # STARTUP: never with test auth (CLEO_AUTH_TEST) in production or next
    # to a live Clerk secret — it would let anyone sign in as anyone.
    try:
        auth.check_test_auth()
    except auth.TestAuthRefused as e:
        print(f"[auth] NOT STARTING: {e}", flush=True)
        raise
    # Then pick the database — with DATABASE_URL this opens
    # Postgres and, on the first boot, copies the SQLite data into it
    # (backend/db.py). Raises (no start) on a bad CLEO_DB_BACKEND, or if
    # Postgres is gone after the cutover.
    try:
        db.startup()
    except (db.ConfigError, db.Unavailable) as e:
        print(f"[db] NOT STARTING: {e}", flush=True)
        raise
    try:
        media_backend = media.backend()
    except media.ConfigError as e:
        print(f"[media] NOT STARTING: {e}", flush=True)
        raise
    print(f"[media] new jobs' media: {media_backend}"
          + (f" (bucket {os.environ.get('R2_BUCKET')})"
             if media_backend == "r2" else f" ({media.local_root()})")
          + "; existing jobs stay in their own store"
          + f"; R2 {'configured' if storage.r2_available() else 'NOT configured'}"
          + f"; uploads {_upload_mode()}"
          + f"; render {os.environ.get('CLEO_MODAL_RENDER_FN') or 'render_burn_concat'}"
          + f"; proxy-video {'on' if media.proxy_playback() else 'off'}"
          + f"; orphan sweep {'on' if _orphan_sweep_enabled() else 'off'}"
          + f"; tmp {_TMP_ROOT}", flush=True)
    global _LEADER
    queue = taskq.enabled()
    if queue:
        # The task queue (WP4): interrupted work lives on as tasks; the
        # leader re-dispatches it (reaper) and re-enqueues or settles
        # jobs left without a task (_QueueOps.on_leadership) — the WP1
        # boot scans below would fail jobs that only wait in line.
        try:
            task_leader.check_config()
        except task_leader.ConfigError as e:
            print(f"[queue] NOT STARTING: {e}", flush=True)
            raise
    else:
        if taskq.executor("ingest") == "modal":
            print("[queue] CLEO_EXECUTOR_INGEST=modal is ignored without "
                  "CLEO_TASK_QUEUE=1 — analyses run on this box (WP1)",
                  flush=True)
        # Any job stuck in 'processing'/'pending' from the previous
        # container generation is unrecoverable — its worker thread died
        # with the process. Surface it as a real error so the frontend
        # can show a retry button instead of polling forever, refund it
        # and free its files.
        stuck = _mark_stuck()
        if stuck:
            print(f"[startup] marked {stuck} stuck job(s) as error "
                  f"(container restart)", flush=True)
        _refund_interrupted()
        _clean_interrupted()
    _clean_workspaces()
    _exports_maintenance(boot=True)
    if db.fell_back():
        threading.Thread(target=_cutover_watch, daemon=True).start()
    if queue:
        # Retention, media GC, the Postgres backup and the Stripe
        # reconcile run under the leader (one process at a time).
        _LEADER = task_leader.Leader(_QueueOps()).start()
        print(f"[queue] task queue ON (CLEO_TASK_QUEUE=1): executors "
              f"ingest={taskq.executor('ingest')} "
              f"render={taskq.executor('render')}, running limits "
              f"{taskq.running_limit('ingest')}/"
              f"{taskq.running_limit('render')}, queue cap "
              f"{taskq.max_queue()}", flush=True)
    else:
        threading.Thread(target=_retention_loop, daemon=True).start()
    threading.Thread(target=_prerender_caption_previews, daemon=True).start()
    auth.install_log_filter()
    auth.log_status()
    billing.log_status()
    _log_llm_key()
    if auth.production():
        print(f"[api] /docs, /redoc and /openapi.json off "
              f"({auth.production()})", flush=True)
    if (billing.enabled() or stripe_setup.wanted()) and not queue:
        threading.Thread(target=billing.reconcile_loop, daemon=True).start()
    if auth.auth_enabled() and not queue:
        threading.Thread(target=contract_loop.loop, daemon=True).start()
    yield
    if queue and _LEADER is not None:
        # SHUTDOWN: no new dispatches; running local tasks get the grace
        # period, then they are interrupted and the next leader runs
        # them again (their tasks are durable).
        leader, _LEADER = _LEADER, None
        left = await asyncio.to_thread(leader.stop, _shutdown_grace_sec)
        print("[shutdown] task queue: all local tasks finished" if not left
              else f"[shutdown] task queue: {left} task(s) interrupted — "
                   "the next leader runs them again", flush=True)
        return
    # SHUTDOWN: wait for in-flight worker threads to finish before
    # letting Uvicorn exit. Railway sends SIGTERM, then SIGKILL after
    # RAILWAY_DEPLOYMENT_DRAINING_SECONDS (default 0!) — set that to
    # match CLEO_SHUTDOWN_GRACE_SEC (default 180 s). Jobs still waiting
    # in line don't start any more; the next boot fails (and refunds)
    # them like other interrupted jobs, and frees their uploads.
    _ANALYZE_SLOTS.close()
    _RENDER_SLOTS.close()
    deadline = time.monotonic() + _shutdown_grace_sec
    while True:
        with _active_lock:
            remaining = len(_active_jobs)
        if remaining == 0:
            print("[shutdown] all jobs completed, exiting cleanly",
                  flush=True)
            break
        if time.monotonic() > deadline:
            print(f"[shutdown] grace period expired, "
                  f"{remaining} job(s) will be killed", flush=True)
            break
        print(f"[shutdown] waiting for {remaining} job(s) to finish "
              f"(grace {int(deadline - time.monotonic())}s left)",
              flush=True)
        await asyncio.sleep(2.0)


def _api_docs() -> dict[str, str | None]:
    """FastAPI's interactive docs: /docs, /redoc and /openapi.json — off
    in production (auth.production: CLEO_ENV=production or Railway's
    production environment). Nobody there uses them, and /docs and
    /redoc load scripts from a CDN and fonts from Google into the
    visitor's browser; local runs, the tests and the e2e stub keep them."""
    if auth.production():
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc",
            "openapi_url": "/openapi.json"}


app = FastAPI(
    title="Cleo Web Backend",
    version="0.1.0",
    description="Voice-first AI video editor — backend for web app.",
    lifespan=lifespan,
    **_api_docs(),
)

# Where uploads + outputs live during processing. Phase 2: local disk.
# Phase 3: swap for S3 / Cloudflare R2.
def _default_work_root() -> Path:
    """Legacy job files (from before the media keys: upload, normalized
    source, preview, outputs), uploads of the local media backend, and
    its media root (<work root>/media, backend/media.py).

    CLEO_WORK_ROOT wins; otherwise a mounted persistent volume at /data
    (Railway volume) is used so jobs survive redeploys; /tmp only as a
    last resort (wiped on every restart)."""
    return media.work_root()


_WORK_ROOT = _default_work_root()
_WORK_ROOT.mkdir(parents=True, exist_ok=True)
# Scratch space: analysis workspaces (jobs/{id}/), the editor's proxy
# cache (proxy-cache/) and spooled legacy uploads with media in R2
# (uploads/). Nothing in it outlives the work that made it. Default:
# <work root>/tmp, i.e. on the volume, like the analysis before WP3.
# Moving it to the container disk (CLEO_TMP_ROOT=/tmp/cleo) is a later,
# separate step: only after `df -h /tmp` in the Railway shell shows the
# room (reserve_disk measures this path; on overlayfs that is the
# host's free space, not the plan's cap).
def _default_tmp_root(work_root: Path) -> Path:
    return Path(os.environ.get("CLEO_TMP_ROOT", "").strip()
                or str(work_root / "tmp"))


_TMP_ROOT = _default_tmp_root(_WORK_ROOT)
_TMP_ROOT.mkdir(parents=True, exist_ok=True)


def _workspace(job_id: str, sub: str | None = None) -> Path:
    """A job's scratch folder: CLEO_TMP_ROOT/jobs/{id}[/sub]."""
    ws = _TMP_ROOT / "jobs" / job_id
    return ws / sub if sub else ws


# Creating a sub-workspace and removing the job's (then empty) folder
# are serialized: otherwise one preview rebuild's cleanup can remove the
# folder between another's mkdir of it and of its own sub-folder.
_WS_LOCK = threading.Lock()


def _make_workspace(path: Path) -> Path:
    with _WS_LOCK:
        path.mkdir(parents=True, exist_ok=True)
    return path


def _drop_workspace(path: Path) -> None:
    """rmtree a workspace (or a sub-folder of one), and the job's folder
    when that leaves it empty."""
    shutil.rmtree(path, ignore_errors=True)
    parent = path.parent
    if parent != _TMP_ROOT / "jobs" and parent.parent == _TMP_ROOT / "jobs":
        with _WS_LOCK:
            try:
                parent.rmdir()
            except OSError:
                pass


def _clean_workspaces() -> None:
    """Boot: workspaces, spooled uploads and half-fetched proxies older
    than this process belong to work that died with the previous one."""
    removed = 0
    cache = _proxy_cache_dir()
    for parent in (_TMP_ROOT / "jobs", _TMP_ROOT / "uploads", cache):
        if not parent.is_dir():
            continue
        for path in parent.iterdir():
            try:
                if (path.stat().st_mtime >= _PROCESS_START
                        or (parent == cache and path.suffix == ".mp4")):
                    continue
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink()
                removed += 1
            except OSError:
                pass
    if removed:
        print(f"[startup] removed {removed} stale workspace(s) in "
              f"{_TMP_ROOT}", flush=True)
# Modal volume folders of renders, until they are surely gone
# (pipeline.sweep_modal_folders, run by the retention loop).
pipeline.MODAL_LEDGER_DIR = str(_WORK_ROOT / "modal_folders")
# Free space that must remain on the work volume after an upload's disk
# reservation (_Inflight.reserve_disk) — for the job DB, previews, renders.
_MIN_FREE_BYTES = float(os.environ.get("CLEO_MIN_FREE_GB", "1")) * 1e9

def _remove_upload(path: str | None) -> None:
    """Delete an uploaded source file (only inside our work / tmp root)."""
    if not path:
        return
    resolved = Path(path).resolve()
    if (resolved.is_relative_to(_WORK_ROOT.resolve())
            or resolved.is_relative_to(_TMP_ROOT.resolve())):
        try:
            os.remove(path)
        except OSError:
            pass


# Folders of the work root that aren't job folders.
_WORK_ROOT_RESERVED = frozenset({"media", "uploads", "modal_folders", "jobs",
                                 "tmp"})


def _media_of(job: Job) -> list[str]:
    """media_gc entries that remove everything a job has stored: its
    jobs/{id}/ prefix and its upload object."""
    entries = []
    if media.valid_job_id(job.id):
        entries.append(media.job_prefix(job.id))
    src = job.source_ref()
    if src and not src.startswith(tuple(entries)):
        entries.append(src)
    return entries


def _delete_job(job, late: bool = False,
                check: Callable[[Job], bool] | None = None) -> bool:
    """Remove a job: in one transaction its row goes and its media
    (jobs/{id}/ + the upload) are queued in media_gc — in EVERY store
    (store "": local, and R2 when configured), not only the job's: a
    backfill whose commit was refused, a move that lost its
    compare-and-set, or a move committing while this runs leaves copies
    in the other store that nothing else would delete (a missing prefix
    costs one LIST). Then that GC is tried right away (best effort — the
    GC loop retries). Legacy local files (work dir, upload) are removed
    directly.

    `late` (DELETE /jobs/{id}: maybe while an analysis or a render runs)
    — and always after an analysis on Modal was stopped — jobs/{id}/
    goes once more after _late_write_gc_delay_s: a put already under way
    lands after the GC above (one on Modal can't be stopped; a worker
    here stops at its next check, a task queue worker at its next
    heartbeat). That pass is in the job's own store, where they write:
    its own media_gc row, which the one above (every store) can't
    swallow while a retry of it waits (an entry keeps its earliest
    time).

    The row (with its tasks) goes before the local files: a task worker
    here whose workspace or upload then vanishes finds its task gone at
    its next heartbeat and stops quietly — the delete's own doing is
    never reported as its failure.

    With `check` the job goes only while check(job) says yes to its row as
    it is by then (store.delete). False: it stays, nothing was deleted."""
    entries = _media_of(job)
    where = None  # every store (media.gc_stores)
    remote = _stop_modal_calls(job.id)
    if not store.delete(job.id, gc=entries, gc_store=where, check=check):
        return False
    if job.id and job.id not in _WORK_ROOT_RESERVED and "/" not in job.id:
        shutil.rmtree(_WORK_ROOT / job.id, ignore_errors=True)
        shutil.rmtree(_workspace(job.id), ignore_errors=True)
    _remove_upload(job.input_path)
    _proxy_cache_drop(job.id)
    with _EDIT_GUARD:
        _EDIT_SEQ.pop(job.id, None)
        _PREVIEW_LOCKS.pop(job.id, None)
    for entry in entries:
        _gc_one(entry, where)
    if (late or remote) and media.valid_job_id(job.id):
        _gc_later([media.job_prefix(job.id)], _late_write_gc_delay_s(),
                  store_=media.store_of(job))
    return True


def _ingest_gc_delay_s() -> float:
    """_render_gc_delay_s for an analysis on Modal (analyze_r2's own,
    longer function timeout)."""
    from backend import executor_modal
    return executor_modal.FUNCTION_TIMEOUT_S + 300.0


def _late_write_gc_delay_s() -> float:
    """After a delete while the job may still be worked on: past the
    longest a write of it can still land (Modal's function timeouts —
    an analysis there, a render's call — far beyond a worker here, which
    stops at its next check or heartbeat once its upload under way is
    done)."""
    return max(_ingest_gc_delay_s(), _render_gc_delay_s())


def _stop_modal_calls(job_id: str) -> bool:
    """Before a job's tasks go with its row: their calls on Modal, an
    analysis (CLEO_EXECUTOR_INGEST=modal) or an export, are stopped
    (executor_modal.stop_job). True if one was."""
    if not taskq.enabled():
        return False
    try:
        from backend import executor_modal
        return executor_modal.stop_job(_tasks(), job_id)
    except Exception as e:
        print(f"[job {job_id}] stopping its Modal calls failed: {e}",
              flush=True)
        return False


def delete_user_media(user_id: str, until: float | None = None
                      ) -> dict[str, Any]:
    """Account deletion (backend/account_deletion.py): each of the user's
    projects goes as DELETE /jobs/{id} does it (_delete_now), also one Cleo
    is working on, queued in media_gc in its row's transaction, so an R2
    error is retried, not left half-done. Then everything under the user's
    upload prefix the same way, and the uploads that were never finished:
    their parts would lie there until the bucket's rule (r2_setup).

    Until time.monotonic() reaches `until`; one that fails holds up none of
    the others. {"jobs", "uploads": how many went, "left": something is
    still there, call again}."""
    out: dict[str, Any] = {"jobs": 0, "uploads": 0, "left": False}
    failed: list[str] = []

    def over() -> bool:
        return until is not None and time.monotonic() >= until
    for one in _owner_jobs(user_id):
        if over():
            return {**out, "left": True}
        try:
            job = store.get(one.id)     # whole, one at a time
            if job is not None:
                _delete_now(job)
                out["jobs"] += 1
        except Exception as e:
            failed.append(type(e).__name__)
    if storage.r2_available():
        prefix = auth.upload_prefix(User(id=user_id))
        for key, upload_id in storage.mpu_list(prefix):
            storage.mpu_abort(key, upload_id)
            out["uploads"] += 1
        keys = [o["key"] for o in storage.list_r2(prefix)
                if media.gc_entry_ok(o["key"])]
        if keys:
            store.gc_add(keys, store="r2")
            for key in keys:
                _gc_one(key, "r2")
        out["uploads"] += len(keys)
    if failed:
        _log_error(f"[media] an account's deletion: {len(failed)} project(s) "
                   f"failed ({', '.join(sorted(set(failed)))}), tried again")
        out["left"] = True
    return out


def _busy_job_ids() -> set[str]:
    """Jobs the retention sweeps leave alone, whatever their status says:
    a thread here still works on them, or a task of theirs isn't
    settled."""
    with _active_lock:
        busy = set(_active_jobs)
    if taskq.enabled():
        busy |= _tasks().unsettled_job_ids()
    return busy


def purge_expired_jobs(now: float | None = None) -> int:
    """The plan rule: delete jobs idle longer than their plan's retention
    period (backend.jobs.PLAN_RETENTION_DAYS; the privacy page states the
    same). While the storage rule holds, sweep_storage runs instead.

    Legacy jobs without updated_at get stamped now, so they get the
    full retention period instead of being wiped on the first sweep.
    Returns the number of deleted jobs.
    """
    now = time.time() if now is None else now
    active = _busy_job_ids()
    deleted = 0
    for job in store.retention_candidates(_retention_cutoff(now)):
        if job.id in active or job.status in ("processing", "pending"):
            continue
        if not job.updated_at:
            store.update(job.id, updated_at=now)
            continue
        expires = job.expires_at()
        if expires is not None and job.promised_until is not None:
            # The storage rule held for it: its dates, and its hours after
            # them, still do.
            expires += STORAGE_GRACE_S
        if expires is None or expires > now:
            continue
        _delete_job(job)
        deleted += 1
    return deleted


def _retention_cutoff(now: float) -> float | None:
    """Jobs idle since before this can have expired (the shortest
    retention of any plan); None: retention is off. The store only
    returns those (indexed on Postgres), purge checks each one."""
    days = [d for d in (retention_days(p) for p in (*PLAN_RETENTION_DAYS,
                                                     None)) if d > 0]
    return now - min(days) * 86400 if days else None


# ── the storage rule's sweep (jobs.storage_rule, jobs.storage_dates) ──


def _storage_due(job: Job, now: float) -> str | None:
    """What the storage rule takes of `job` at `now`, STORAGE_GRACE_S
    after its dates: "editing_over", the recording and everything only
    editing needs; the whole project as "never_exported" or, with its
    finished video, "video_over". None: nothing yet, or Cleo is working
    on it."""
    if job.status in RUNNING_STATUSES:
        return None
    dates = job.storage_dates()

    def over(date: float | None) -> bool:
        return date is not None and date + STORAGE_GRACE_S <= now
    if over(dates.expires_at):
        return "video_over" if dates.keep_until else "never_exported"
    if dates.keep_until and not job.edit_ended_at and over(dates.edit_until):
        return "editing_over"
    return None


# What the last storage sweep of this process did or, in report mode,
# would do (sweep_storage): GET /admin/capacity, ops-inspect prints it.
_LAST_STORAGE_SWEEP: dict[str, Any] = {}


class FinishedVideoMissing(RuntimeError):
    """A project's editing is over, but its finished video isn't where its
    row says."""


def sweep_storage(now: float | None = None) -> dict[str, list[int]] | None:
    """The storage rule's sweep, hourly in place of purge_expired_jobs
    while the rule holds: ends the editing of exported projects
    (_end_editing) and deletes whole ones (_delete_job), each once more
    checked against its row as it is by then. In report mode it only
    counts. A project that fails is tried again by the next sweep and
    holds up none of the others; so does one whose finished video isn't
    there: its recording is all that is left of it.

    Returns {reason: [projects, bytes]} for _storage_due's reasons: what
    it deleted, in report mode what it would — None while the rule is
    off."""
    rule = storage_rule()
    if rule == "off":
        return None
    now = time.time() if now is None else now
    busy = _busy_job_ids()
    out = {"never_exported": [0, 0], "editing_over": [0, 0],
           "video_over": [0, 0]}
    failed: list[str] = []

    def take(job: Job, why: str) -> bool:
        if why == "editing_over":
            return _end_editing(job, now)
        return _delete_job(job, check=lambda cur: _storage_due(cur, now) == why)
    # (one second more: the stores compare with "before")
    for job_id in store.storage_candidates(
            now - edit_days() * 86400 - STORAGE_GRACE_S + 1):
        if job_id in busy:
            continue
        try:
            job = store.get(job_id)
            if job is None:
                continue
            if not job.updated_at:
                # A legacy job without a date: its days begin now, as
                # under the plan rule.
                store.update(job.id, updated_at=now)
                continue
            if job.promised_until is None and job.expires_at() is not None:
                # From before the rule: any write notes what it was
                # promised until then (jobs._note_storage).
                store.modify(job.id, lambda cur: {"updated_at": cur.updated_at})
            why = _storage_due(job, now)
            if why is None:
                if job.edit_ended_at and rule == "on":
                    _drop_edit_files(job)
                continue
            video = (job.output_keys or {}).get("primary")
            if why == "editing_over" and not (
                    media.exists(video, store=media.store_of(job)) if video
                    else job._has_output()):
                raise FinishedVideoMissing
            stored, volume = _stored_bytes(job), _volume_bytes(job)
            if rule == "on" and not take(job, why):
                continue        # it changed, or another sweep took it
        except Exception as e:
            failed.append(type(e).__name__)
            continue
        out[why][0] += 1
        out[why][1] += stored[0] + volume[0]
        if why != "editing_over":
            out[why][1] += stored[1] + volume[1]
    said = ", ".join(f"{why} {n} project(s) {size} bytes"
                     for why, (n, size) in out.items())
    if rule == "report":
        print(f"[retention] storage rule report: would delete {said}",
              flush=True)
    elif any(n for n, _size in out.values()):
        print(f"[retention] storage rule on: deleted {said}", flush=True)
    if failed:
        _log_error(f"[retention] storage rule: {len(failed)} project(s) "
                   f"failed ({', '.join(sorted(set(failed)))}), tried again "
                   "at the next sweep")
    _LAST_STORAGE_SWEEP.clear()
    _LAST_STORAGE_SWEEP.update(
        at=now, rule=rule, failed=len(failed),
        **{why: {"projects": n, "gb": _gb(size)}
           for why, (n, size) in out.items()})
    return out


def _storage_rule_report(now: float) -> dict[str, Any]:
    """GET /admin/capacity "storage_rule": the rule in force, its days and
    the last sweep (None: none since this process started, or the rule is
    off)."""
    last = dict(_LAST_STORAGE_SWEEP)
    if last:
        last["age_s"] = round(now - last.pop("at"))
    return {"rule": storage_rule(), "edit_days": _plain(edit_days()),
            "keep_days": _plain(keep_days()),
            "last_sweep": last if last and storage_rule() != "off" else None}


def _end_editing(job: Job, now: float) -> bool:
    """End the editing of an exported project: what remains is its
    finished video. Its row says so first (store.end_editing), in one step
    with the GC's order for the recording and the working files: an export
    or an edit that comes before it wins, after it the stores refuse both
    (jobs.editing_closed), and a sweep that dies from here on is finished
    by the GC and by the next sweep. False: the project isn't due any
    more, nothing was done."""
    entries = [media.edit_entry(job.id), *_media_of(job)[1:]]

    def change(cur: Job) -> dict | None:
        if _storage_due(cur, now) != "editing_over":
            return None
        return end_of_editing(cur, now, exports.output_aspect(cur))
    if store.end_editing(job.id, change, entries) is None:
        return False
    _drop_edit_files(job)
    for entry in entries:
        _gc_one(entry)
    # And once more for a file that was on its way (a preview, a backfill),
    # in rows of their own, as _delete_job's `late`.
    for where in media.gc_stores(None):
        _gc_later(entries[:1], _late_write_gc_delay_s(), store_=where)
    return True


def _drop_edit_files(job: Job) -> None:
    """What the end of a project's editing deletes on this machine (its
    media store is the GC's): the files of one from before the media store
    but for its finished video, its upload, the proxy cached for the
    editor. Every sweep comes back here until the project goes, so one
    that died half-way is finished."""
    for path in _volume_files(job)[0]:
        _remove_upload(str(path))
    _proxy_cache_drop(job.id)
    if job.input_path:
        store.modify(job.id, lambda cur: {"input_path": None,
                                          "updated_at": cur.updated_at})


def _volume_files(job: Job) -> tuple[dict[Path, int], dict[Path, int]]:
    """The files on the work volume of a project from before the media
    store, with its upload, and their sizes: ({only for editing}, {its
    finished video: the formats, the bonus clips, the picture}). Told
    apart by the file itself, not by its name; a second link to one counts
    0 bytes."""
    def ident(path: str | Path) -> tuple[int, int] | None:
        try:
            st = os.stat(path)
        except OSError:
            return None
        return (st.st_dev, st.st_ino)
    out = job.output_path
    finished = {ident(p) for p in (
        out, out and Path(out).with_name("cleo_thumbnail.jpg"),
        *(job.outputs or {}).values(),
        *(c.get("path") for c in job.hook_clips or ())) if p}
    paths = [f for f in (_WORK_ROOT / job.id).rglob("*")
             if f.is_file()] if media.valid_job_id(job.id) else []
    if job.input_path and Path(job.input_path).is_file():
        paths.append(Path(job.input_path))
    sides: tuple[dict[Path, int], dict[Path, int]] = ({}, {})
    seen: set[tuple[int, int] | None] = set()
    for path in paths:
        one = ident(path)
        sides[one in finished][path] = (
            0 if one is None or one in seen else path.stat().st_size)
        seen.add(one)
    return sides


def _volume_bytes(job: Job) -> tuple[int, int]:
    """_volume_files in bytes: (only for editing, finished video)."""
    editing, finished = _volume_files(job)
    return sum(editing.values()), sum(finished.values())


def _stored_bytes(job: Job) -> tuple[int, int]:
    """What `job` keeps in its media store, in bytes: (only for editing,
    its finished video)."""
    kept = job.finished_keys()
    sizes = {k: int(v) for k, v in (job.media_bytes or {}).items()}
    finished = sum(v for k, v in sizes.items() if k in kept)
    return sum(sizes.values()) - finished, finished


def _backup_tick() -> None:
    """Nightly Postgres backup to R2 (backend/pg_backup.py): runs at most
    once per 24 h across all processes, only with Postgres + R2."""
    if not db.is_postgres():
        return
    from backend import pg_backup
    key = pg_backup.maybe_run()
    if key:
        print(f"[backup] Postgres backup uploaded to R2: {key}", flush=True)


# How often a process on the SQLite fallback checks whether another one
# cut over to Postgres meanwhile (_cutover_watch).
_CUTOVER_WATCH_S = 30.0


def _exit_process(code: int) -> None:  # replaced in tests
    os._exit(code)


def _cutover_watch() -> None:
    """While this process runs on the SQLite fallback after a failed
    cutover (backend/db.py): if another process — a second worker or
    replica, or a later boot — cuts over to Postgres, what this one
    writes to SQLite from then on would never reach Postgres. Stop it
    (exit status 1, so the platform restarts it; the new boot runs on
    Postgres)."""
    while db.fell_back():
        time.sleep(_CUTOVER_WATCH_S)
        try:
            why = db.peer_cut_over()
        except Exception as e:
            print(f"[db] cutover check failed: {e}", flush=True)
            continue
        if why:
            since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(
                (db._fallback or {}).get("since", 0)))
            print(f"[db] !!! another process cut over to Postgres ({why}) "
                  f"while this one runs on the SQLite fallback (since "
                  f"{since}) — exiting, the restart runs on Postgres. What "
                  "this process wrote to SQLite since then is NOT in "
                  "Postgres. !!!", flush=True)
            _exit_process(1)
            return


# ── media GC (media_gc table, backend/jobs.py / backend/pg.py) ──────
# Deleting media is a durable queue: _delete_job, a failed analysis, a
# superseded render or preview (+24 h: someone may still stream it) add
# rows; the retention loop deletes what is due every _GC_TICK_S and
# drops the row, or counts the failure (attempts) and tries again next
# time. An entry is a `jobs/{id}/…` prefix (ends with "/") or one key; the
# end of a project's editing has one of its own (media.edit_entry).

_GC_TICK_S = 300.0
# Superseded renders / preview versions stay this long (a player may
# still stream the old one).
_SUPERSEDED_KEEP_S = 24 * 3600.0
_GC_STUCK_ATTEMPTS = 10
_GC_RUN = threading.Lock()   # one GC runner per process


def _gc_later(entries: list[str], delay_s: float = 0.0,
              store_: str | None = None) -> None:
    """Queue media (in store `store_`, the job's) for deletion (best
    effort: a failure is logged)."""
    entries = [e for e in entries if e]
    if not entries:
        return
    try:
        store.gc_add(entries, time.time() + delay_s, store=store_)
    except Exception as e:
        print(f"[media] could not queue {entries} for deletion: {e}",
              flush=True)


def _gc_edit_files(job_id: str, where: str | None) -> int:
    """The GC's order for a project whose editing has ended
    (media.edit_entry). Its row decides now, not the order: one open for
    editing (a database restored from before the end) loses nothing.
    Raises while the row can't be read."""
    job = store.get(job_id)
    if job is None and store.exists(job_id):
        raise RuntimeError("its project can't be read")
    if job is not None and not job.edit_ended_at:
        return 0
    return media.delete_edit_files(
        job_id, media._job_keys(job) if job is not None else (), where)


def _drop_work_folder(entry: str) -> None:
    """With a deleted project's jobs/{id}/ goes its folder on the work
    volume (a project from before the media store): the delete itself takes
    it right after the row (_delete_job), but may have died in between. The
    folder of a project that is still there stays."""
    job_id = entry.removeprefix("jobs/").removesuffix("/")
    if not media.valid_job_id(job_id) or entry != media.job_prefix(job_id):
        return
    folder = _WORK_ROOT / job_id
    if folder.is_dir() and not store.exists(job_id):
        shutil.rmtree(folder)


def _gc_one(entry: str, where: str | None = None) -> bool:
    """Delete one media_gc entry (in its store) now; drop its row on
    success, otherwise count the failure (the row's next try is pushed
    back, jobs.gc_backoff_s). True once it is gone."""
    try:
        edited = media.edit_entry_job(entry)
        n = (_gc_edit_files(edited, where) if edited
             else media.delete_any(entry, where))
        _drop_work_folder(entry)
    except Exception as e:
        try:
            attempts = store.gc_failed(entry, f"{type(e).__name__}: {e}",
                                       store=where)
        except Exception:
            attempts = 0
        if attempts >= _GC_STUCK_ATTEMPTS or isinstance(e, ValueError):
            line = (f"[media] GC STUCK — {entry} ({where or 'both'}): "
                    f"{attempts} attempts, last error: {e}")
            print(line, flush=True)
            logging.getLogger("backend.media").error(line)
        else:
            print(f"[media] deleting {entry} failed (attempt {attempts}): "
                  f"{e}", flush=True)
        return False
    try:
        store.gc_done(entry, store=where)
    except Exception as e:
        print(f"[media] {entry} deleted, but its GC row stays: {e}",
              flush=True)
    if n:
        print(f"[media] deleted {entry} ({n} object(s))", flush=True)
    return True


def run_media_gc(now: float | None = None, limit: int = 500) -> int:
    """Delete the media_gc entries that are due. Returns how many went.
    One runner per process (a second caller returns 0 at once)."""
    if not _GC_RUN.acquire(blocking=False):
        return 0
    try:
        done = 0
        for row in store.gc_due(now, limit):
            if _gc_one(row["prefix"], row.get("store")):
                done += 1
        return done
    finally:
        _GC_RUN.release()


# Weekly, OPT-IN (CLEO_MEDIA_ORPHAN_SWEEP=1): jobs/{id}/ prefixes without
# a job row (a delete whose GC row was lost) older than 2 days →
# media_gc. "No row in MY database" only proves an orphan if the store
# belongs to this database: jobs/.owner must hold this database's
# media_owner_id (meta), else the sweep refuses, loudly. meta is copied
# by a clone, a dump or a restore, so the id alone proves nothing: it
# is also bound to where it was made (media_owner_fp: the database's
# physical identity + RAILWAY_ENVIRONMENT_ID, _owner_fingerprint). A
# database whose fingerprint differs (a clone, a restore, a cutover) or
# that has the id without one (the dump leaves it out) refuses until an
# operator re-arms it (CLEO_MEDIA_OWNER_REARM=<its fingerprint>). The
# first sweep runs a week after the first boot (the stamp is seeded).
_ORPHAN_SWEEP_EVERY_S = 7 * 86400.0
_ORPHAN_MIN_AGE_S = 2 * 86400.0
_ORPHAN_OWNER_META = "media_owner_id"
_ORPHAN_FP_META = "media_owner_fp"
_ORPHAN_STAMP_META = "media_orphan_sweep_at"


def _orphan_sweep_enabled() -> bool:
    return os.environ.get("CLEO_MEDIA_ORPHAN_SWEEP", "").strip() == "1"


def _orphan_max() -> int:
    """At most this many prefixes per sweep (CLEO_MEDIA_ORPHAN_MAX)."""
    return max(1, _env_int("CLEO_MEDIA_ORPHAN_MAX", 200))


def _media_owner_id() -> str:
    """meta media_owner_id; a new one is bound to where it's made
    (media_owner_fp, written before the id exists)."""
    if accounts.meta_get(_ORPHAN_OWNER_META) is None:
        accounts.meta_get_or_create(_ORPHAN_FP_META, _owner_fingerprint)
    return accounts.meta_get_or_create(_ORPHAN_OWNER_META,
                                       lambda: uuid.uuid4().hex)


def _owner_fingerprint() -> str:
    """Where this database is: its physical identity (accounts.db_identity
    — not copied by a clone or restore) and the Railway environment."""
    raw = "|".join((accounts.db_identity(),
                    os.environ.get("RAILWAY_ENVIRONMENT_ID", "").strip()))
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _media_owner() -> str | None:
    """This database's media_owner_id — or None (loud) when the id isn't
    bound to this database: made elsewhere (a clone, a restored backup,
    the SQLite→Postgres cutover) and not re-armed by the operator."""
    mine = _media_owner_id()
    fp = _owner_fingerprint()
    bound = accounts.meta_get(_ORPHAN_FP_META)
    if bound == fp:
        return mine
    if os.environ.get("CLEO_MEDIA_OWNER_REARM", "").strip() == fp:
        accounts.meta_set(_ORPHAN_FP_META, fp)
        print(f"[media] orphan sweep re-armed: media owner {mine} bound to "
              f"this database ({fp}); remove CLEO_MEDIA_OWNER_REARM",
              flush=True)
        return mine
    print(f"[media] ORPHAN SWEEP REFUSED: this database is not where its "
          f"media owner id was made (bound to {bound!r}, this is {fp!r}) — "
          "a clone, a restored backup or the move to Postgres. Nothing "
          "deleted. A clone or staging copy: turn CLEO_MEDIA_ORPHAN_SWEEP "
          "off and give it its own bucket. Only if this IS the deployment "
          f"the store belongs to (and no rows were lost): set "
          f"CLEO_MEDIA_OWNER_REARM={fp} once.", flush=True)
    logging.getLogger("backend.media").error(
        "orphan sweep refused: media owner id not bound to this database")
    return None


def _claim_store_owner(where: str) -> bool:
    """Is `where`'s jobs/ ours? Writes jobs/.owner when there is none
    yet — only when the store has no job prefixes at all or every one
    of them has a row here (a fresh bucket, or ours from before the
    marker). False (loud) otherwise, and when our id isn't bound to this
    database (_media_owner: a clone or a restore)."""
    mine = _media_owner()
    if mine is None:
        return False
    owner = media.read_owner(where)
    if owner == mine:
        return True
    if owner is not None:
        print(f"[media] ORPHAN SWEEP REFUSED ({where}): jobs/.owner is "
              f"{owner!r}, this database is {mine!r} — the store belongs "
              "to another deployment. "
              "Nothing deleted. Fix: point R2_BUCKET / CLEO_MEDIA_ROOT at "
              "this deployment's own store, or turn "
              "CLEO_MEDIA_ORPHAN_SWEEP off.", flush=True)
        logging.getLogger("backend.media").error(
            "orphan sweep refused: store %s owned by %s", where, owner)
        return False
    # Known ids (and ids that aren't job ids — never swept) aren't
    # looked into; anything listed is a prefix nobody here owns.
    for job_id, _newest in media.list_job_prefixes(
            where, skip=lambda j: (not media.valid_job_id(j)
                                   or store.exists(j))):
        if not store.exists(job_id):
            print(f"[media] ORPHAN SWEEP REFUSED ({where}): no jobs/.owner "
                  f"and jobs/{job_id}/ has no row in this database — "
                  "can't tell whose store this is. Nothing deleted. If "
                  "the store is this deployment's, write "
                  f"{mine!r} to jobs/.owner.", flush=True)
            logging.getLogger("backend.media").error(
                "orphan sweep refused: store %s has no owner marker", where)
            return False
    media.write_owner(where, mine)
    print(f"[media] {where}: jobs/.owner set to this database ({mine})",
          flush=True)
    return True


def sweep_media_orphans(now: float | None = None) -> int:
    """Queue job prefixes whose job is gone (newest object older than
    _ORPHAN_MIN_AGE_S; uploads/ is left to the bucket's lifecycle rule)
    in every store — only where jobs/.owner is ours (_claim_store_owner),
    only well-formed job ids, existence checked on the raw row (a row
    get() can't read still owns its media), at most _orphan_max() per
    run. Returns how many were queued.

    A project whose editing has ended has a row, so its finished video is
    no orphan; a recording or a working file still there beside it is: the
    GC's order for those (media.edit_entry) is given once more."""
    now = time.time() if now is None else now
    stores = ["local"] + (["r2"] if storage.r2_available() else [])
    ended = [media.edit_entry(job.id) for job in store.scan()
             if job.edit_ended_at]
    cap = _orphan_max()
    queued = 0
    for where in stores:
        if not _claim_store_owner(where):
            continue
        _gc_later(ended, store_=where)
        found = []
        for job_id, newest in media.list_job_prefixes(
                where, skip=lambda j: (not media.valid_job_id(j)
                                       or store.exists(j))):
            if newest >= now - _ORPHAN_MIN_AGE_S:
                continue
            if store.exists(job_id):  # still gone? (a race with create)
                continue
            found.append(media.job_prefix(job_id))
            if queued + len(found) >= cap:
                break
        if found:
            _gc_later(found, store_=where)
            queued += len(found)
            print(f"[media] orphan sweep ({where}): {len(found)} job "
                  "prefix(es) without a job queued for deletion", flush=True)
        if queued >= cap:
            print(f"[media] orphan sweep: cap of {cap} reached, the rest "
                  "waits for the next run", flush=True)
            break
    return queued


def _orphan_sweep_due(now: float) -> bool:
    """CLEO_MEDIA_ORPHAN_SWEEP=1 and at most once per
    _ORPHAN_SWEEP_EVERY_S, across restarts and processes (a stamp in
    meta, seeded with the first boot's time: never due at once)."""
    if not _orphan_sweep_enabled():
        return False
    last = _to_float(accounts.meta_get_or_create(
        _ORPHAN_STAMP_META, lambda: repr(now)))
    if now - last < _ORPHAN_SWEEP_EVERY_S:
        return False
    accounts.meta_set(_ORPHAN_STAMP_META, repr(now))
    return True


# The uploads/ lifecycle rules (expire abandoned or refused browser
# uploads, abort open multipart uploads) are the only retention uploads/
# has — nothing else deletes an upload nobody turned into a job. Checked
# at runtime once a day while R2 is configured, not only by
# `r2_setup --check`: missing rules are logged as an error every day
# until fixed.
_LIFECYCLE_EVERY_S = 86400.0
_lifecycle_checked_at = float("-inf")


def check_uploads_lifecycle(now: float | None = None) -> list[str] | None:
    """Problems of the bucket's uploads/ lifecycle rules ([] = fine), or
    None when there is no R2 / the check isn't due / the token may not
    read them (said once a day in the log)."""
    global _lifecycle_checked_at
    if not storage.r2_available():
        return None
    now = time.monotonic() if now is None else now
    if now - _lifecycle_checked_at < _LIFECYCLE_EVERY_S:
        return None
    _lifecycle_checked_at = now
    from backend import r2_setup
    try:
        rules = storage._client().get_bucket_lifecycle_configuration(
            Bucket=storage.bucket()).get("Rules") or []
    except Exception as e:
        if "NoSuchLifecycleConfiguration" not in str(e):
            print(f"[media] can't read the R2 lifecycle rules "
                  f"({type(e).__name__}) — check that uploads/ expires "
                  "(DEPLOY.md §10, r2_setup --print-config)", flush=True)
            return None
        rules = []
    problems = r2_setup.lifecycle_problems(rules)
    if problems:
        line = ("[media] R2 LIFECYCLE MISSING: " + "; ".join(problems)
                + " — abandoned uploads stay forever. Apply "
                "`python -m backend.r2_setup --print-config`'s lifecycle "
                "rules (DEPLOY.md §10)")
        print(line, flush=True)
        logging.getLogger("backend.media").error(line)
    return problems


def _backfill_tick() -> None:
    """CLEO_BACKFILL=1: move a few legacy jobs' local files to the media
    store per hour (backend/r2_backfill.py; one runner)."""
    if os.environ.get("CLEO_BACKFILL", "").strip() != "1":
        return
    from backend import r2_backfill
    summary = r2_backfill.run(limit=_env_int("CLEO_BACKFILL_BATCH", 5),
                              max_mbps=_env_float("CLEO_BACKFILL_MBPS", 40))
    if summary and summary.get("jobs"):
        print(f"[backfill] {summary}", flush=True)


# Did the last retention sweep fail as a whole, so that nothing that had
# expired was deleted (GET /status cleanup_failing; until one works, or a
# restart, which sweeps again at once)?
_SWEEP = {"failed": False}


def _hourly() -> None:
    # The retention sweeps (projects, Modal folders, orphaned media,
    # events) and the backup fail as ERROR lines (Sentry): expired data
    # that stays, or no nightly dump, are nothing a print in the log
    # would make anyone notice (GET /status also says cleanup_failing, and
    # backup_stale after 36 h).
    try:
        # The storage rule's sweep; the plan rule's while that is off.
        n = purge_expired_jobs() if sweep_storage() is None else 0
        _SWEEP["failed"] = False
        if n:
            print(f"[retention] deleted {n} expired job(s)", flush=True)
    except Exception as e:
        _SWEEP["failed"] = True
        _log_error(f"[retention] sweep failed: {e}")
    try:
        n = _sweep_stale_claims()
        if n:
            print(f"[claims] settled {n} upload claim(s) whose request "
                  "died", flush=True)
    except Exception as e:
        print(f"[claims] sweep failed: {e}", flush=True)
    _exports_maintenance()
    _settle_lost_jobs()
    try:
        _backup_tick()
    except Exception as e:
        _log_error(f"[backup] Postgres backup FAILED: {e} — the next "
                   "hourly tick tries again")
    try:
        db.drop_sqlite_copy()
    except Exception as e:
        print(f"[db] removing the SQLite file from before the cutover "
              f"failed: {e}", flush=True)
    try:
        n = pipeline.sweep_modal_folders()
        if n:
            print(f"[retention] removed {n} leftover Modal volume "
                  f"folder(s)", flush=True)
    except Exception as e:
        _log_error(f"[retention] Modal volume sweep failed: {e}")
    try:
        if _orphan_sweep_due(time.time()):
            sweep_media_orphans()
    except Exception as e:
        # A retention sweep too: media of deleted projects would stay.
        _log_error(f"[media] orphan sweep failed: {e}")
    try:
        check_uploads_lifecycle()
    except Exception as e:
        print(f"[media] lifecycle check failed: {e}", flush=True)
    try:
        _backfill_tick()
    except Exception as e:
        print(f"[backfill] failed: {e}", flush=True)
    try:
        store.prune_events(time.time() - EVENTS_KEEP_DAYS * 86400)
    except Exception as e:
        # The events' retention (EVENTS_KEEP_DAYS): an ERROR as the others.
        _log_error(f"[events] pruning failed: {e}")
    try:
        if auth.auth_enabled():
            accounts.drop_left()
    except Exception as e:
        _log_error("[accounts] what deleted accounts left couldn't be "
                   f"cleared: {type(e).__name__}")


def _settle_lost_jobs() -> None:
    """_sweep_orphaned_jobs without the task queue (with it the reaper
    settles lost work by its leases; the sweep would fail jobs that only
    wait in line). Never raises."""
    if taskq.enabled():
        return
    try:
        n = _sweep_orphaned_jobs()
        if n:
            print(f"[jobs] settled {n} running job(s) whose worker is "
                  "gone", flush=True)
    except Exception as e:
        print(f"[jobs] orphaned-job sweep failed: {e}", flush=True)


def _retention_loop() -> None:
    """Hourly: retention, stale claims, orphaned jobs, the Postgres
    backup, the Modal volume sweep, the weekly media orphan sweep and
    the backfill. Every _GC_TICK_S (5 min): the media GC and, with
    accounts on, orphaned jobs too (the exports a boot left alone)."""
    last_hourly = float("-inf")
    while True:
        if time.monotonic() - last_hourly >= 3600:
            last_hourly = time.monotonic()
            _hourly()
        elif auth.auth_enabled():
            _settle_lost_jobs()
        try:
            run_media_gc()
        except Exception as e:
            print(f"[media] GC run failed: {e}", flush=True)
        time.sleep(_GC_TICK_S)


# ── Minutes quota (backend/accounts.py) ──────────────────────────────
# Charged once, at POST /jobs, from the probed length of the upload;
# trued up after analysis; refunded only when WE failed.


def _to_float(value: str) -> float:
    """A number, or 0.0 for junk: not a number, NaN, or an integer too
    large for a float (a JSON body's size or duration of 400 digits)."""
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return v if v == v else 0.0  # NaN


# An upload is probed next to everybody's requests: ffprobe gets this much
# memory for it (address space, KB; 300 MB are its own, a frame of 8K
# ProRes takes it to 470), and may write this much about what is broken
# (blocks of 512 bytes: 1 MB, thousands of lines). With more it ends, not
# this server, and the upload goes on as one the probe couldn't read.
_PROBE_MEMORY_KB = 800_000
_PROBE_ERROR_BLOCKS = 2_000


def _small(cmd: list[str]) -> list[str]:
    """The command that runs `cmd` within these limits (and leaves no core
    file when it ends on them)."""
    return ["sh", "-c", f"ulimit -c 0; ulimit -f {_PROBE_ERROR_BLOCKS}; "
            f'ulimit -v {_PROBE_MEMORY_KB} 2>/dev/null; exec "$@"', "sh", *cmd]


def _run_small(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    """subprocess.run(cmd, capture_output=True, text=True) as _small. The
    errors go through a file: that is what `ulimit -f` holds."""
    with tempfile.TemporaryFile("w+", encoding="utf-8",
                                errors="replace") as said:
        r = subprocess.run(_small(cmd), stdout=subprocess.PIPE, stderr=said,
                           text=True, timeout=timeout)
        if r.stderr is None:
            said.seek(0)
            r.stderr = said.read()
    return r


def _probe_duration(path: str) -> float | None:
    """Length of an upload in seconds, or None if ffprobe can't tell.

    Streamed WebM (MediaRecorder) has no duration in its header
    (format=duration is N/A), so fall back to the last packet timestamp.
    """
    from src.ffmpeg_utils import (get_ffprobe_path, last_packet_s,
                                  upload_input)

    def _cmd(*args: str) -> list[str]:
        return [get_ffprobe_path(), "-v", "error", *args, *upload_input(path)]

    try:
        r = _run_small(_cmd("-show_entries", "format=duration", "-of",
                            "default=noprint_wrappers=1:nokey=1"), timeout=30)
        dur = _to_float(r.stdout.strip()) if r.returncode == 0 else 0.0
    except (OSError, subprocess.TimeoutExpired):
        dur = 0.0
    if dur > 0:
        return dur
    try:
        return last_packet_s(_small(_cmd(
            "-show_entries", "packet=pts_time", "-of", "csv=p=0")), 180) or None
    except (OSError, subprocess.TimeoutExpired):
        return None


# Failure classification: backend/errors.py (shared with the task
# queue's worker, backend/worker.py).
_is_infra_failure = errors.is_infra_failure
_analysis_error_code = errors.analysis_error_code
_render_error_code = errors.render_error_code

# A "no speech" failure with less detected speech than this gets its
# minutes back (owner decision, PLAN 6.1 #10): the user uploaded music
# or a silent screen recording by mistake — nothing was worth charging.
NO_SPEECH_REFUND_S = _env_float("CLEO_NO_SPEECH_REFUND_S", 10.0)


def _refund_content_failure(exc: BaseException, code: str | None) -> bool:
    """errors.refund_content_failure with NO_SPEECH_REFUND_S."""
    return errors.refund_content_failure(exc, code, NO_SPEECH_REFUND_S)


# ── Job events (reliability numbers, GET /admin/metrics) ─────────────
# analysis_done / analysis_failed / analysis_refused, render_done /
# render_failed: one row each in the store's job_events log (kept
# EVENTS_KEEP_DAYS, outlives the jobs). Only codes, durations and flags —
# no content, no user data.


def _since(t: float | None) -> float | None:
    return round(time.time() - t, 3) if t else None


def _record_event(kind: str, job_id: str | None, **data: Any) -> None:
    """Append one job event. Never raises: statistics must not fail a
    job. `test` (a cost-test job, settings._cost_test) is looked up when
    the caller doesn't pass it."""
    try:
        if "test" not in data and job_id:
            job = store.get(job_id)
            data["test"] = bool(job and (job.settings or {}).get("_cost_test"))
        clean = {k: v for k, v in data.items()
                 if v is None or isinstance(v, (str, int, float, bool))}
        store.record_event(kind, job_id, clean)
    except Exception as e:
        print(f"[events] {kind} for {job_id} not recorded: {e}", flush=True)


def _output_seconds(job: Job) -> float:
    """Length of the video a render of `job` makes: its saved timeline,
    each segment at its speed (unrounded; the stored Job.output_seconds
    is the same sum to 1 ms)."""
    return timeline_seconds(job.edit_segments())


def _true_up(job_id: str, duration: float) -> None:
    if not auth.auth_enabled():
        return
    try:
        extra = accounts.true_up(job_id, float(duration or 0))
        if extra:
            print(f"[job {job_id}] video longer than probed: charged "
                  f"{extra:.0f}s more", flush=True)
    except Exception as e:  # never fail a job over bookkeeping
        print(f"[job {job_id}] usage true-up failed: {e}", flush=True)


def _true_up_from_file(job_id: str, job_dir: Path) -> None:
    """True-up for an analysis that failed after normalizing: its result
    (with the duration) never came, so probe the normalized file."""
    if not auth.auth_enabled():
        return
    for name in ("normalized.mp4", "normalized_smartcam.mp4"):
        path = job_dir / name
        if not path.exists():
            continue
        try:
            seconds = _probe_duration(str(path))
        except Exception as e:
            print(f"[job {job_id}] duration probe failed: {e}", flush=True)
            return
        if seconds:
            _true_up(job_id, seconds)
        return


def _refund(job_id: str, note: str) -> bool:
    """Give the job's minutes back (if any were charged). Blocking (a DB
    transaction): from async code only via run_in_threadpool. Returns
    False when the database call failed — the ledger is settled
    otherwise (refunded now, before, or nothing charged)."""
    if not auth.auth_enabled():
        return True
    try:
        if accounts.refund(job_id, note):
            print(f"[job {job_id}] minutes refunded ({note[:60]})",
                  flush=True)
        return True
    except Exception as e:
        print(f"[job {job_id}] refund failed: {e}", flush=True)
        return False


def _refund_interrupted() -> None:
    """Startup: analyses killed by the last restart get their minutes
    back (mark_stuck_as_error tagged them container_restart). Idempotent."""
    if not auth.auth_enabled():
        return
    for job_id in store.job_ids("error", error="container_restart"):
        _refund(job_id, "container_restart")


def _discard_upload(input_path: str | None, storage_key: str | None,
                    where: str | None = None) -> None:
    """Throw away a refused upload (local copy + its object, in store
    `where`: the job's; uploads/ are in R2 anyway). An object that can't
    be deleted now goes to media_gc."""
    _remove_upload(input_path)
    if storage_key:
        try:
            media.delete(storage_key, store=where)
        except ValueError:
            pass   # not a key of ours
        except Exception as e:
            print(f"[media] deleting {storage_key} failed: {e}", flush=True)
            _gc_later([storage_key], store_=where)


# ── Upload claims (POST /jobs) ───────────────────────────────────────
# POST /jobs inserts the job row BEFORE it charges the minutes: status
# pending, settings._accepting set — a claim on the upload (its storage
# key is the row's UNIQUE idempotency key). A second request for the
# same key, in any process, runs into that constraint before it touches
# the quota and answers with the claimed job once it is accepted, or
# claims the key itself if the first request was refused (402). The
# claim becomes the job when the charge went through (update_if
# pending: settings without _accepting, the plan); a refused or failed
# request deletes it again.

# How long a request waits for another request's claim on its upload to
# be accepted or dropped (normally milliseconds: one charge).
_CLAIM_WAIT_S = 30.0
# A claim this old belongs to a request that died (process killed, the
# database failing while it cleaned up): _sweep_stale_claims settles it.
_CLAIM_STALE_S = 900.0


def _is_claim(job: Job) -> bool:
    return job.status == "pending" and bool(
        (job.settings or {}).get("_accepting"))


async def _settled(job: Job | None) -> Job | None:
    """`job` once no request is accepting it any more: as it is if it's
    not a claim, re-read until its request accepted it, None if that
    request dropped it (refused). After _CLAIM_WAIT_S as it is."""
    deadline = time.monotonic() + _CLAIM_WAIT_S
    delay = 0.02
    while (job is not None and _is_claim(job)
           and time.monotonic() < deadline):
        await asyncio.sleep(delay)
        delay = min(delay * 2, 0.5)
        job = await run_in_threadpool(store.get, job.id)
    return job


def _abandon_claim(job_id: str, input_path: str | None,
                   storage_key: str | None, refund_note: str | None) -> None:
    """POST /jobs gives up its claim (refused, or failed after claiming):
    the minutes back first (refund_note: they were charged), then the
    row, the local copy and — with storage_key — the R2 object. If the
    refund or the delete fails, the row stays a claim and
    _sweep_stale_claims settles it later. Blocking: run_in_threadpool."""
    try:
        if refund_note is None or _refund(job_id, refund_note):
            store.delete(job_id)
    except Exception as e:
        print(f"[job {job_id}] dropping the upload claim failed: {e} — "
              "the stale-claim sweep settles it", flush=True)
    try:
        _discard_upload(input_path, storage_key)
    except Exception as e:
        print(f"[job {job_id}] dropping the upload failed: {e}", flush=True)


def _sweep_stale_claims(now: float | None = None) -> int:
    """Claims older than _CLAIM_STALE_S (their POST /jobs died): minutes
    back if any were charged, then failed like a job interrupted by a
    restart (error container_restart) and their upload freed. A refund
    that fails leaves the claim for the next sweep. Returns how many
    were settled."""
    cutoff = (time.time() if now is None else now) - _CLAIM_STALE_S
    settled = 0
    for job in store.each("pending"):
        if not _is_claim(job) or (job.created_at or 0) > cutoff:
            continue
        if not _refund(job.id, "container_restart"):
            continue
        settings = {k: v for k, v in (job.settings or {}).items()
                    if k != "_accepting"}
        if not store.update_if(
                job.id, "pending", status="error", error="container_restart",
                **errors.job_error("processing_interrupted"),
                progress=0.0, queue_position=None, input_path=None,
                settings=settings):
            continue
        try:
            _discard_upload(job.input_path, job.source_ref(),
                            media.store_of(job))
        except Exception as e:  # R2 unreachable: retention later
            print(f"[claims] dropping the upload of {job.id} failed: {e}",
                  flush=True)
        _gc_later(_media_of(job), store_=media.store_of(job))
        settled += 1
    return settled


# A running job (pending / processing) with no worker thread in this
# process that hasn't changed for this long lost its worker: it died on
# a database outage its retries (_db_retry) couldn't ride out, or the
# request that started it failed half-way. _sweep_orphaned_jobs settles
# it like the boot does (mark_stuck_as_error): a render goes back to
# review, an analysis fails with its minutes refunded and its files
# freed. Relies on this backend being ONE process (module docstring).
_ORPHAN_STALE_S = 600.0


# The exports _mark_stuck left alone: (job id, generation).
_LEFT_BY_BOOT: set[tuple[str, int]] = set()


def _mark_stuck() -> int:
    """WP1 boot: store.mark_stuck_as_error. With accounts on, an export
    written to a moment ago is left alone: while a deploy overlaps, the
    process before this one may still render it. The sweep settles it
    once nothing has written to it for _ORPHAN_STALE_S; until then it
    doesn't hold up its account's other exports (_running_renders_of):
    most likely nobody renders it any more."""
    if not auth.auth_enabled():
        return store.mark_stuck_as_error()
    marked = store.mark_stuck_as_error(exports_idle_s=_ORPHAN_STALE_S)
    _LEFT_BY_BOOT.clear()
    _LEFT_BY_BOOT.update((j.id, int(j.render_gen or 0))
                         for j in store.each("processing")
                         if j.segments)
    return marked


def _sweep_orphaned_jobs(now: float | None = None) -> int:
    """Settle running jobs whose worker is gone (see _ORPHAN_STALE_S)
    instead of leaving them 'processing' until the next deploy (DELETE
    and render answer 409 meanwhile). A refund that fails leaves the job
    for the next sweep. Returns how many were settled."""
    cutoff = (time.time() if now is None else now) - _ORPHAN_STALE_S
    with _active_lock:
        live = set(_active_jobs)
    live |= _INFLIGHT.job_ids()
    settled = 0
    for job in store.each(*RUNNING_STATUSES):
        if (job.id in live or _is_claim(job)
                or (job.updated_at or 0) > cutoff):
            continue
        if job.segments and job.has_mezz():
            # A render: analysis + edits are intact, back to review.
            if store.update_if(job.id, job.status, status="awaiting_review",
                               progress=100.0, message="render_failed",
                               error="container_restart",
                               error_code="render_failed",
                               queue_position=None):
                settled += 1
            continue
        if not _refund(job.id, "container_restart"):
            continue
        if not store.update_if(
                job.id, job.status, status="error", error="container_restart",
                **errors.job_error("processing_interrupted"),
                progress=0.0, queue_position=None, input_path=None):
            continue
        try:
            _discard_upload(job.input_path, job.source_ref(),
                            media.store_of(job))
        except Exception as e:  # R2 unreachable: retention later
            print(f"[jobs] dropping the upload of {job.id} failed: {e}",
                  flush=True)
        shutil.rmtree(_WORK_ROOT / job.id, ignore_errors=True)
        shutil.rmtree(_workspace(job.id), ignore_errors=True)
        _gc_later(_media_of(job), store_=media.store_of(job))
        settled += 1
    return settled


# Process start: files in uploads/ older than this can't belong to an
# upload this process is accepting.
_PROCESS_START = time.time()


def _clean_interrupted() -> None:
    """Startup, after mark_stuck_as_error: analyses the last restart
    killed or never started (error container_restart) can't be resumed —
    the user uploads again — so free their upload (local copy + R2
    object) and partial job folder now, like a failed analysis does,
    instead of keeping them for the whole retention period. Then delete
    files in uploads/ that no job refers to (a restart in the middle of
    POST /jobs). Idempotent."""
    for job in store.each("error", error="container_restart"):
        job_dir = _WORK_ROOT / job.id
        if job.input_path or job.source_key or job_dir.exists():
            try:
                _discard_upload(job.input_path, job.source_ref(),
                            media.store_of(job))
            except Exception as e:  # R2 unreachable: retention later
                print(f"[startup] dropping the upload of {job.id} "
                      f"failed: {e}", flush=True)
            shutil.rmtree(job_dir, ignore_errors=True)
            # Whatever the interrupted analysis had stored already.
            _gc_later(_media_of(job), store_=media.store_of(job))
            store.update(job.id, input_path=None, source_key=None,
                         updated_at=job.updated_at)
    # Uploads of all other jobs (the ones above have none any more).
    referenced = {Path(p).resolve() for p in store.input_paths()}
    uploads = _WORK_ROOT / "uploads"
    if not uploads.is_dir():
        return
    removed = 0
    for path in uploads.iterdir():
        try:
            if (path.is_file() and path.resolve() not in referenced
                    and path.stat().st_mtime < _PROCESS_START):
                path.unlink()
                removed += 1
        except OSError:
            pass
    if removed:
        print(f"[startup] removed {removed} upload(s) no job refers to",
              flush=True)


# Every video is analysed and exported at 1080p at most (backend/
# pipeline.py). 1080 is what the web app sends; who asks for more (a page
# or a script from before Dec 2026) gets that too, not an error. Anything
# else is dropped.
_RESOLUTIONS = ("1080", "1440", "2160", "4k")
_SMARTCAM_FORMATS = ("portrait", "landscape")


def _clean_settings(parsed: dict, user: User | None,
                    admin_token: bool = False) -> dict:
    """Only the settings the web app sends, with sane values. Everything
    else is dropped: internal keys (a forged _r2_storage_key would make
    us delete someone else's upload), whisper_model (server default —
    the client must not pick a local model size), unknown resolutions
    and formats. _cost_test (cost_test.py tagging) stays for the service
    user, and while auth is off for a request with the admin token
    (`admin_token`, auth.admin_request): a tagged job's spend is left
    out of the daily spend cap and the alerts, so nobody else may tag
    one."""
    out: dict[str, Any] = {}
    # As before UX6 (additive only): any style string is kept. The
    # pipeline cuts tight for every pace but "none" (no cuts).
    for key in ("caption_preset", "style", "caption_style_hint"):
        value = parsed.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()[:64]
    # The whole style picked on the start screen, {presetId, overrides}
    # (a bare preset id is the hint's job); the doc starts with it. A
    # live preset with its look, never one video's caption positions, as
    # small as a saved default. Dropped, never refused: the hint stays.
    # (Also a style validate_style can't even read: an integer too big
    # for a float, overrides nested hundreds deep.)
    style = parsed.get("caption_style")
    if isinstance(style, dict):
        try:
            style = edit_doc.validate_style(style)
            style["overrides"].pop("captions", None)
            if (len(json.dumps(style, separators=(",", ":")))
                    <= user_prefs.CAPTION_STYLE_MAX_BYTES):
                out["caption_style"] = style
        except Exception:  # DocError, OverflowError, RecursionError, …
            pass
    if parsed.get("target_aspect") in edit_doc.ASPECTS:
        out["target_aspect"] = parsed["target_aspect"]
    # The spoken language (ISO 639-1); "auto" = detect it (not stored).
    lang = parsed.get("spoken_language")
    if isinstance(lang, str) and lang.strip().lower() in SPOKEN_LANGUAGES:
        out["spoken_language"] = lang.strip().lower()
    for key in ("voice_triggers", "remove_fillers", "smartcam_enabled"):
        if isinstance(parsed.get(key), bool):
            out[key] = parsed[key]
    if parsed.get("smartcam_format") in _SMARTCAM_FORMATS:
        out["smartcam_format"] = parsed["smartcam_format"]
    resolution = parsed.get("resolution")
    if (isinstance(resolution, (str, int)) and not isinstance(resolution, bool)
            and str(resolution).strip().lower() in _RESOLUTIONS):
        out["resolution"] = "1080"
    formats = parsed.get("output_formats")
    if isinstance(formats, list):
        out["output_formats"] = list(dict.fromkeys(
            f for f in formats if isinstance(f, str) and f in EXPORT_FORMATS))
    if "_cost_test" in parsed and (user.is_service if user is not None
                                   else admin_token):
        out["_cost_test"] = parsed["_cost_test"]
        # Whose speech recognition this one gets (backend/ears.py), whoever
        # does it for the others.
        if parsed.get("_ears") in ears.ENGINES:
            out["_ears"] = parsed["_ears"]
    return out


def _short(value: str | None, limit: int) -> str | None:
    value = (value or "").strip()
    return value[:limit] or None


def _quota_error(code: str, **extra) -> HTTPException:
    return HTTPException(402, {"code": code, **extra})


# ── Error bodies: {"detail", "code", "params"} (backend/errors.py) ────
# `detail` exactly as before (clients from before UX5 read it), the
# refusals' extra fields next to it as before; `code` is always a
# catalogue code and `params` its numbers.


@app.exception_handler(ApiRefusal)
async def _api_refusal(request: Request, exc: ApiRefusal):
    return JSONResponse(errors.http_body(exc.status, exc.detail, exc.extra),
                        status_code=exc.status, headers=exc.headers)


@app.exception_handler(accounts.AccountGone)
async def _account_gone(request: Request, exc: accounts.AccountGone):
    """Its deletion began while the request was on its way, or in another
    process a moment ago (auth._refuse_gone answers the others)."""
    return JSONResponse(errors.http_body(401, "account_deleted"),
                        status_code=401)


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    headers = getattr(exc, "headers", None)
    if exc.status_code in (204, 304):
        return Response(status_code=exc.status_code, headers=headers)
    return JSONResponse(errors.http_body(exc.status_code, exc.detail),
                        status_code=exc.status_code, headers=headers)


@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    body = errors.http_body(422, jsonable_encoder(exc.errors()))
    return JSONResponse(body, status_code=422)


# ── Request body limits ──────────────────────────────────────────────
# FastAPI reads (and parses) the whole body before auth runs: one 400 MB
# JSON POST used to cost ~1 GB of RAM before its 401. Bodies over the
# limit get 413 straight from Content-Length, or as soon as a chunked
# body grows past it.

_KIB = 1024
_MIB = 1024 * 1024


def _body_limit(scope) -> tuple[int, dict]:
    """(max body bytes, 413 answer) for a request."""
    method, path = scope.get("method"), scope.get("path")
    if method == "POST" and path == "/billing/webhook":
        return 256 * _KIB, errors.refusal_body("request_too_large")
    if method == "POST" and path == "/jobs":
        # Legacy multipart upload through Railway; big files go to R2.
        limit = int(_env_float("CLEO_MAX_FORM_UPLOAD_MB", 100) * _MIB)
        return limit, errors.refusal_body(
            "file_too_large", max_gb=_plain(round(limit / 1e9, 2)))
    return (int(_env_float("CLEO_MAX_BODY_KB", 1024) * _KIB),
            errors.refusal_body("request_too_large"))


class _BodyTooLarge(StarletteHTTPException):
    """Raised from the body stream; an HTTPException so FastAPI's body
    parsing passes it on instead of turning it into a 400."""

    def __init__(self, body: dict) -> None:
        super().__init__(413, body.get("detail"))
        self.body = body


@app.exception_handler(_BodyTooLarge)
async def _body_too_large(request: Request, exc: _BodyTooLarge):
    return JSONResponse(exc.body, status_code=413,
                        headers={"Connection": "close"})


class _BodyLimitMiddleware:
    """Pure ASGI (no buffering). Added before CORSMiddleware, so CORS
    wraps it and the browser can read the 413."""

    def __init__(self, app_) -> None:
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit, answer = _body_limit(scope)
        for name, value in scope.get("headers") or ():
            if name == b"content-length":
                try:
                    too_big = int(value) > limit
                except ValueError:
                    too_big = False
                if too_big:
                    response = JSONResponse(answer, status_code=413,
                                            headers={"Connection": "close"})
                    return await response(scope, receive, send)
                break
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body") or b"")
                if received > limit:
                    raise _BodyTooLarge(answer)
            return message

        started = False

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge as e:
            if started:
                raise
            response = JSONResponse(e.body, status_code=413,
                                    headers={"Connection": "close"})
            await response(scope, receive, send)


app.add_middleware(_BodyLimitMiddleware)


# ── The ceiling of requests ──────────────────────────────────────────
# A net in front of everything (backend/limits.py RequestCeiling): what one
# address may ask in a minute, before the sign-in and before a body is
# read. Somebody who edits asks 100 to 150 times a minute, and 500 times in
# the busiest there is (saves as fast as the editor saves, a second tab, a
# video whose every jump asks us for a piece); a full projects page takes
# 30 to open. So 3000 are twenty to thirty people at work behind one
# address. Once an address is over it, whoever is signed in there may ask as
# much again for himself: nobody is held up by who else has his address.
def _requests_per_min() -> float:
    """CLEO_MAX_REQUESTS_PER_MIN (3000; 0 = no ceiling)."""
    return max(0.0, _env_float("CLEO_MAX_REQUESTS_PER_MIN", 3000))


# A minute's worth may come at once.
_REQUESTS = limits.Buckets(lambda: (_requests_per_min() / 60,
                                    _requests_per_min()))
_PEOPLE = limits.Buckets(_REQUESTS.rate)

# Inside the CORS and header middlewares: the browser can read its 429.
app.add_middleware(limits.RequestCeiling, requests=_REQUESTS, people=_PEOPLE,
                   operator=lambda scope: auth.admin_request(Request(scope)),
                   person=lambda scope: auth.who_asks(scope))

# nosniff, no-referrer, DENY, HSTS and Cross-Origin-Resource-Policy:
# cross-origin on every response (also the body limit's 413s). The
# frontend runs with COEP=require-corp (ffmpeg.wasm), so without CORP the
# browser blocks thumbnails, videos and uploads. Pure ASGI: never buffers
# streamed or Range video.
app.add_middleware(SecurityHeadersMiddleware)

# CORS configuration:
#   - Dev (default): allow LAN IPs on :3000 for phone/tablet testing.
#   - Prod: set CLEO_ALLOWED_ORIGINS="https://cleo.video,https://www.cleo.video"
#     and the regex falls away in favor of an explicit allow-list.
# ETag (GET /jobs/status), Retry-After (503 server_busy) and Date (our
# clock, for a device whose own is wrong: web/src/lib/serverClock.ts) are
# exposed so the web app can read them.
import os as _cors_os

_EXPOSED = ["ETag", "Retry-After", "Date"]
_allowed_origins_env = _cors_os.environ.get("CLEO_ALLOWED_ORIGINS", "").strip()
if _allowed_origins_env:
    _origins = [o.strip() for o in _allowed_origins_env.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=_EXPOSED,
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=(
            r"http://(localhost|127\.0\.0\.1|192\.168\.[0-9]+\.[0-9]+|"
            r"10\.[0-9]+\.[0-9]+\.[0-9]+):3000"
        ),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=_EXPOSED,
    )




@app.get("/")
def root():
    """`commit`: the git commit this deployment runs (Railway sets
    RAILWAY_GIT_COMMIT_SHA; the repo is public), so a deploy can be
    checked from outside; None when not deployed from git."""
    return {
        "service": "cleo-backend",
        "version": app.version,
        "commit": os.environ.get("RAILWAY_GIT_COMMIT_SHA", "").strip()[:7] or None,
        "status": "ok",
    }


@app.get("/health")
async def health():
    """Liveness: answered on the event loop, whatever the threads do."""
    return {"status": "ok"}


def public_config() -> dict[str, Any]:
    """Body of GET /config: what the web app needs to know about this
    deployment before it sends anything (it used to be baked into the
    build as NEXT_PUBLIC_MAX_*)."""

    def cap(minutes: float) -> float | int | None:
        # None: no length cap (<= 0).
        return _plain(minutes * 60) if minutes > 0 else None

    return {
        "limits": {
            # The single-PUT cap (5 GB) unless uploads are multipart.
            "max_upload_bytes": int(_web_upload_cap_gb() * 1e9),
            # The heavy cap (CLEO_MAX_MINUTES): every source outside the
            # light rule below, and every one whose picture the browser
            # can't read — what this always was.
            "max_seconds": cap(_max_minutes(light=False)),
            "min_seconds": _plain(_min_seconds()),
            # Sources within this rule (backend/length_cap.py): the short
            # side at most max_short_side px, the frame rate rounded to a
            # whole number at most max_fps; their cap
            # (CLEO_MAX_MINUTES_LIGHT, 60 minutes by default). Send the
            # reading with the upload start (width, height, fps), or the
            # server judges the upload heavy before POST /jobs probes it.
            "light": {
                "max_seconds": cap(_max_minutes(light=True)),
                "max_short_side": length_cap.LIGHT_MAX_SHORT_SIDE,
                "max_fps": length_cap.LIGHT_MAX_FPS,
            },
            # The largest picture taken, whatever the length: pixels a
            # frame and a second (413 picture_too_large).
            "picture": {
                "max_pixels": length_cap.MAX_PIXELS,
                "max_pixels_per_second": length_cap.MAX_PIXELS_PER_S,
            },
            # Where minutes count, an upload is charged at least this many
            # seconds (accounts.charged_seconds). 0: just its length.
            "min_charge_seconds": accounts.min_charge_seconds(),
        },
        "formats": list(EXPORT_FORMATS),
        # v1 engine presets (the configure screen's picker). `scripts`:
        # null = not declared per preset yet (UT4/UT5 fill it for the v2
        # engine).
        "caption_presets": [
            {"id": p, "name_key": f"app.captions.{p}", "status": "live",
             "scripts": None}
            for p in CAPTION_PRESETS
        ],
        # The v2 presets the start screen offers and POST /jobs
        # caption_style accepts (CLEO_CAPTION_PRESETS_LIVE); "none" always.
        "caption_styles_live": edit_doc.live_presets(),
        # What the upload may name as its spoken language (UX6); "auto"
        # = Whisper detects it.
        "spoken_languages": ["auto", *SPOKEN_LANGUAGES],
        # How often a video can be exported (backend/exports.py). None:
        # no limit (accounts off, or it is switched off). Whether one
        # holds for a caller: exports_limit of GET /jobs/{id}.
        "exports_per_video": (exports.exports_per_video() or None
                              if auth.auth_enabled() else None),
        # The storage rule (backend/jobs.py storage_rule): days a project
        # can be edited after its upload, days its finished video stays
        # after the last export. Projects carry edit_until / keep_until
        # then. None: the rule is off, a project has expires_at only.
        "storage": ({"edit_days": _plain(edit_days()),
                     "keep_days": _plain(keep_days())}
                    if storage_rule() != "off" else None),
        "billing": {"enabled": billing.enabled()},
        # Incident banner (UX20: admin-editable).
        "incident": None,
    }


@app.get("/config")
async def get_config():
    """Public deployment settings for the web app; cacheable a minute."""
    return JSONResponse(await run_in_threadpool(public_config),
                        headers={"Cache-Control": "public, max-age=60"})


class _OneCheck:
    """A check anybody may ask for, as often as they like: one runs at a
    time, on a thread of its own, and whoever asks meanwhile gets that
    one's answer. A hung database makes checks time out instead of piling
    up."""

    def __init__(self, name: str) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)
        self._running: Future | None = None

    async def ask(self, check: Callable[[], Any], timeout: float) -> Any:
        # (On the event loop: nothing comes between the look and the start.)
        if self._running is None or self._running.done():
            self._running = self._pool.submit(check)
        return await asyncio.wait_for(asyncio.shield(
            asyncio.wrap_future(self._running)), timeout)


_READY_CHECK = _OneCheck("ready")


@app.get("/ready")
async def ready():
    """Readiness: the job DB answers a trivial query within 2 s."""
    try:
        await _READY_CHECK.ask(store.ping, 2.0)
    except asyncio.TimeoutError:
        return JSONResponse({"status": "not_ready", "reason": "db_timeout"},
                            status_code=503)
    except Exception as e:
        print(f"[ready] db check failed: {e}", flush=True)
        return JSONResponse({"status": "not_ready", "reason": "db_error"},
                            status_code=503)
    return {"status": "ready"}


# The external monitor's HTTP(s) check (OPERATIONS.md) asks with HEAD
# and only retries with GET, and FastAPI's GET routes answer HEAD 405:
# /ready (and /status below) answer it like GET, without a body.
app.add_api_route("/ready", ready, methods=["HEAD"], include_in_schema=False)


# ── GET /status: what the external monitor watches ──────────────────
# Public, no auth: an uptime service polls it (OPERATIONS.md: a keyword
# monitor on "ALL_OK", every 5 min) and alerts when the word is gone.
# Never cached, always 200: {"status": "ALL_OK", "alerts": []} or
# {"status": "ALERT", "alerts": [codes]} — codes only (STATUS_CODES,
# what to do per code: OPERATIONS.md), never a number, id or name. The
# checks run at most once a minute per process, the provider keys at
# most once an hour (backend/provider_keys.py).
STATUS_CODES = ("spend_high", "spend_cap", "analyses_failing",
                "breaker_open", "backup_stale", "cleanup_failing",
                "anthropic_key", "groq_key", "groq_low", "ears_failed",
                "modal_half", "modal_high",
                "access_config", "status_error")
_STATUS_TTL_S = 60.0
# Longer than this (a hung database): status_error.
_STATUS_TIMEOUT_S = 20.0
# Failed analyses that are the upload's doing, not ours: the metrics'
# USER_CAUSED_CODES plus the refusals of a file that can't be used, and an
# export of words our captions have no letters for.
_CONTENT_FAILURES = frozenset({
    "no_speech", "no_audio", "no_video", "video_too_short", "video_too_long",
    "unreadable_video", "audio_silent", "file_too_large", "empty_file",
    "picture_too_large",
    "caption_characters"})
_STATUS_LOCK = threading.Lock()
_STATUS: dict[str, Any] = {"at": float("-inf"), "alerts": None}
# As /ready: a hung database makes them time out (status_error).
_STATUS_CHECK = _OneCheck("status")


def _analyses_failing(now: float) -> bool:
    """3 or more analyses of the last 24 h failed for a reason of ours
    (not the upload's: _CONTENT_FAILURES), more than 20 % of those that
    ended — cost tests left out. A failure the worker itself calls ours
    (`infra`) counts whatever its code: an ffmpeg that breaks on every
    upload says unreadable_video too (errors.analysis_error_code)."""
    done = failed = 0
    for e in store.events(now - 86400,
                          kinds=("analysis_done", "analysis_failed")):
        data = e.get("data") or {}
        if data.get("test"):
            continue
        if e.get("kind") == "analysis_done":
            done += 1
        elif data.get("infra") or data.get("code") not in _CONTENT_FAILURES:
            failed += 1
    return failed >= 3 and failed > 0.2 * (done + failed)


def _breaker_open(now: float) -> bool:
    """A provider takes nothing (taskq.Breaker.away: Groq, Anthropic's
    spend limit, Modal): analyses or renders wait or go without. Or it was
    away and has answered nobody since, and somebody waits (half-open)."""
    if not taskq.enabled():
        return False
    ts = _tasks()
    breakers = [ts.breaker(p) for p in taskq.PROVIDERS]
    if any(b.away(now) for b in breakers):
        return True
    waiting = [t for t in map(ts.oldest_queued, task_leader.KINDS) if t]
    return (bool(waiting) and now - min(waiting) >= taskq.REFUSING_S
            and any(b.state(now) == "half_open" for b in breakers))


# GET /status groq_low: under this share of the day's requests is left.
_GROQ_LOW = 0.3


def _groq_share_left(now: float) -> float | None:
    """Groq, which writes down what is said, allows all of us together so
    many requests in 24 h (100 on its free level): the share of them that
    is left, by its newest answer. They come back evenly over the day (its
    reset-requests header). None: it said nothing for a day."""
    last = store.events(now - 86400, kinds=("groq_quota",), limit=1,
                        newest=True)
    if not last:
        return None
    limit, left = (float(last[0]["data"][k]) for k in ("limit", "left"))
    return left / limit + (now - last[0]["at"]) / 86400


def _groq_low(now: float) -> bool:
    """Few are left. This ends by itself; at none left, analyses wait."""
    left = _groq_share_left(now)
    return left is not None and left < _GROQ_LOW


# GET /status ears_failed: for so long after Groq last had to step in.
_EARS_FAILED_S = 6 * 3600.0


def _ears_failed(now: float) -> bool:
    """Our own speech recognition is to do the work, and a little while ago
    it couldn't: Groq did (backend/ears.py)."""
    return ears.engine() == "own" and bool(store.events(
        now - _EARS_FAILED_S, kinds=("ears_failed",), limit=1, newest=True))


def _groq_works(now: float) -> bool:
    """Does Groq write down what is said now: always, or as the reserve?"""
    return ears.engine() != "own" or _ears_failed(now)


def status_alerts(now: float | None = None) -> list[str]:
    """The codes GET /status answers with, checked now (STATUS_CODES
    order). A check that can't run adds status_error (its exception's
    class in the log), the others still count."""
    now = time.time() if now is None else now
    alerts: list[str] = []

    def check(code: str, fn: Callable[[], bool]) -> None:
        try:
            if fn():
                alerts.append(code)
        except Exception as e:
            print(f"[status] check {code} failed: {type(e).__name__}",
                  flush=True)
            if "status_error" not in alerts:
                alerts.append("status_error")

    alert_usd = _spend_alert_usd()
    if guard.mode() == "on":
        # The guard's numbers: the provider spend of the last 24 h (the
        # owner's included, the cost tests' not) and its breaker instead
        # of the daily cap.
        def high() -> bool:
            spent = guard.status_usd()
            return spent is not None and alert_usd > 0 and spent >= alert_usd
        check("spend_high", high)
        check("spend_cap", lambda: guard.breaker_state() != "open")
    else:
        usd = _spend_24h()
        check("spend_high", lambda: (usd is not None and alert_usd > 0
                                     and usd >= alert_usd))
        check("spend_cap", lambda: _spend_state(usd) != "open")
    check("analyses_failing", lambda: _analyses_failing(now))
    check("breaker_open", lambda: _breaker_open(now))

    def backup_stale() -> bool:
        # Postgres only (pg_backup needs psycopg; SQLite is the file on
        # the volume: no nightly dump to miss).
        if db.active() != "postgres":
            return False
        from backend import pg_backup
        return pg_backup.stale(now)
    check("backup_stale", backup_stale)
    check("cleanup_failing", lambda: _SWEEP["failed"])
    keys = provider_keys.states()
    for provider in provider_keys.PROVIDERS:
        check(f"{provider}_key",
              # (Groq as the reserve: a refused key is told before it is
              # needed, a missing one is meant so.)
              lambda p=provider: provider_keys.bad(keys.get(p, ""))
              and (p != "groq" or keys.get(p) == "rejected"
                   or _groq_works(now)))
    check("groq_low", lambda: _groq_low(now) and _groq_works(now))
    check("ears_failed", lambda: _ears_failed(now))
    for code in ("modal_half", "modal_high"):
        check(code, lambda c=code: costs.modal_warning(now) == c)
    # The access settings can't work as set (e.g. the gate on without a
    # way to read verified e-mail addresses): nobody would get in.
    check("access_config", lambda: access.config_problem() is not None)
    if _SPEND["error"] and "status_error" not in alerts:
        alerts.append("status_error")   # the spend ledger can't be read
    return sorted(alerts, key=STATUS_CODES.index)


def _status_body(alerts: list[str]) -> dict[str, Any]:
    return {"status": "ALERT" if alerts else "ALL_OK", "alerts": alerts}


def _status_cached() -> dict[str, Any] | None:
    """GET /status's body from checks under _STATUS_TTL_S old, else None."""
    with _STATUS_LOCK:
        if (_STATUS["alerts"] is None
                or time.monotonic() - _STATUS["at"] >= _STATUS_TTL_S):
            return None
        return _status_body(list(_STATUS["alerts"]))


def status_report() -> dict[str, Any]:
    """GET /status's body, from checks at most _STATUS_TTL_S old. (The
    checks run outside the lock: the event loop reads the cache under it,
    _status_cached, and must never wait for the database.)"""
    body = _status_cached()
    if body is not None:
        return body
    alerts = status_alerts()
    with _STATUS_LOCK:
        _STATUS.update(alerts=alerts, at=time.monotonic())
    return _status_body(list(alerts))


@app.get("/status")
async def public_status():
    """For an external uptime monitor (keyword "ALL_OK"): 200 always,
    never cached; see STATUS_CODES."""
    # Fresh checks answer on the loop: anyone may call this, and only a
    # due refresh takes the status thread.
    body = _status_cached()
    if body is None:
        try:
            body = await _STATUS_CHECK.ask(status_report, _STATUS_TIMEOUT_S)
        except Exception as e:  # a hung database, a check that broke
            print(f"[status] no answer: {type(e).__name__}", flush=True)
            body = _status_body(["status_error"])
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


app.add_api_route("/status", public_status, methods=["HEAD"],
                  include_in_schema=False)


# Caption-style previews are pre-rendered as PIL images, used by the
# style picker in the configure screen so the user sees the actual
# typeface/effect rather than a CSS approximation.
CAPTION_PRESETS = [
    "clean", "classic", "clipper", "highlight",
    "flash", "punch", "elegant", "subtle", "none",
]
# The sizes they are drawn in: those the web app asks for and the route's
# default. Any other request gets the nearest of them.
_CAPTION_SIZES = ((320, 110), (200, 72), (240, 90), (280, 100))
_caption_png: dict[tuple[str, int, int], bytes] = {}
_caption_lock = threading.Lock()


def _caption_size(w: int, h: int) -> tuple[int, int]:
    return min(_CAPTION_SIZES, key=lambda s: abs(s[0] - w) + abs(s[1] - h))


def _render_caption_png(preset: str, w: int, h: int) -> bytes:
    """PNG bytes of one preview, drawn once: whoever asks for it while it
    is being drawn waits for that one."""
    key = (preset, w, h)
    with _caption_lock:
        png = _caption_png.get(key)
        if png is None:
            from src import caption_preview as cp
            img = cp.render_caption_preview(preset, size=(w, h))
            # (src.caption_preview keeps the images as well.)
            getattr(cp, "_CACHE", {}).pop((preset, (w, h)), None)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            png = _caption_png[key] = buf.getvalue()
        return png


def _prerender_caption_previews() -> None:
    """Startup: every preset in every size, so that no request has to wait
    for its picture."""
    try:
        for w, h in _CAPTION_SIZES:
            for preset in CAPTION_PRESETS:
                _render_caption_png(preset, w, h)
    except Exception as e:
        print(f"[caption-previews] prerender failed: {e}", flush=True)


@app.get("/caption-previews/{preset}.png")
async def caption_preview(preset: str, w: int = 280, h: int = 100):
    if preset not in CAPTION_PRESETS:
        raise HTTPException(404, "unknown caption preset")
    size = _caption_size(w, h)
    png = _caption_png.get((preset, *size))
    if png is None:
        png = await run_in_threadpool(_render_caption_png, preset, *size)
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


# The worker threads' job-state writes ride out a database outage
# (Postgres restarting or failing over) this long before they give up:
# retried with backoff from _DB_RETRY_DELAY_S up to 15 s between tries.
_DB_RETRY_S = 180.0
_DB_RETRY_DELAY_S = 1.0


def _db_retry(job_id: str, what: str, fn: Callable[..., Any], /,
              *args: Any, **kwargs: Any) -> Any:
    """fn(*args, **kwargs), tried again while the database is
    unavailable (db.is_transient: Postgres down, the pool timing out),
    for up to _DB_RETRY_S. Other errors — and the last one — are
    raised. Only for reads and writes that may run twice (store.update
    sets the same fields again; update_if's expected status allows the
    state it sets)."""
    deadline = time.monotonic() + _DB_RETRY_S
    delay = _DB_RETRY_DELAY_S
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            left = deadline - time.monotonic()
            if not db.is_transient(e) or left <= 0:
                raise
            print(f"[job {job_id}] {what}: database unavailable ({e}) — "
                  f"trying again for up to {left:.0f} s", flush=True)
            time.sleep(min(delay, left))
            delay = min(delay * 2, 15.0)


class MediaTransferError(RuntimeError):
    """Fetching the upload from / storing results in the media store
    failed (R2 unreachable, …): our fault, the minutes go back."""


def _analysis_failed(job_id: str, job_dir: Path, exc: Exception,
                     drop_upload: Callable[[], None],
                     media_entries: list[str] | None = None,
                     where: str | None = None) -> None:
    """An analysis failed (or its result couldn't be saved): the minutes
    back first when it was our fault, then the error state, then free
    the upload + partial files (the workspace, and `media_entries` —
    jobs/{id}/ and the upload object — into media_gc). Raises when the
    refund or the error state can't be written — then the job stays
    running, nothing is deleted, and _sweep_orphaned_jobs (or the next
    boot) refunds and settles it later.

    A job deleted meanwhile (_note_deleted: its owner deleted it while
    this ran) has nothing to settle: only the files go — no refund, no
    error report, no event."""
    if _deleted_meanwhile(job_id):
        print(f"[job {job_id}] analysis stopped: the job was deleted",
              flush=True)
        drop_upload()
        shutil.rmtree(job_dir, ignore_errors=True)
        # Every store: an entry in the job's own would pull the delete's
        # second pass (_delete_job `late`) forward to now.
        if media_entries:
            _gc_later(media_entries)
        return
    # The class and ffmpeg's own words, never the message (it can hold
    # what the upload carries): `error` keeps it (admins), Sentry too.
    print(f"[job {job_id}] ANALYZE FAILED: {errors.failure_summary(exc)}\n"
          f"{errors.failure_frames(exc)}", flush=True)
    observability.capture(exc, job_id=job_id, phase="analyze")
    msg = str(exc)
    if "No space left on device" in msg:
        msg = "server_storage_full"
    code = _analysis_error_code(exc, msg)
    if not db.is_transient(exc):
        # A content failure ("No speech detected") comes after the
        # transcription was paid for: charge what was really processed
        # (before the files go; refunds below still win).
        _true_up_from_file(job_id, job_dir)
    infra = (_is_infra_failure(exc, msg)
             or isinstance(exc, MediaTransferError))
    refunded: bool | None = None
    if (infra or _refund_content_failure(exc, code)) and auth.auth_enabled():
        # Before the error state: once that is stored nothing refunds
        # the job any more (the boot and the sweep only settle running
        # jobs), so a refund that fails — or the process dying while the
        # upload is dropped below — would charge the user for our
        # failure for good. accounts.refund is idempotent.
        if _db_retry(job_id, "refunding", accounts.refund, job_id,
                     code or msg):
            print(f"[job {job_id}] minutes refunded "
                  f"(code={code or 'uncoded'})", flush=True)
            refunded = True
    # The raw text only in `error` (admins; Sentry has it above).
    _db_retry(job_id, "saving the failure", store.update, job_id,
              status="error", error=msg[:2000], **errors.job_error(code),
              refunded=refunded, input_path=None)
    # Whose failure it was, as the queue's worker says it
    # (worker._never_readable): an upload the normalize can't use is the
    # file's, never counted by /status — refunded above all the same
    # (`infra`).
    ours = (bool(infra)
            and getattr(exc, "code", None) not in errors.UNUSABLE_MEDIA)
    _record_event("analysis_failed", job_id, code=code or "unknown",
                  infra=ours, refunded=bool(refunded))
    # Nothing of a failed analysis can be reused (the user uploads
    # again), so free the upload + partial files right away — a failed
    # 10 min job used to leave ~1.5 GB on the volume.
    drop_upload()
    shutil.rmtree(job_dir, ignore_errors=True)
    if media_entries:
        _gc_later(media_entries, store_=where)


class AnalysisRefused(Exception):
    """The analysis worker refuses an upload before transcribing it
    (_length_gate): too long, unreadable, over the minutes left. `text`
    is the job's error (the code, JSON with the limit like the HTTP
    refusals, so the web app can word it)."""

    def __init__(self, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.code = code
        self.params = extra   # the job's error_params
        self.text = (json.dumps({"detail": code, **extra},
                                separators=(",", ":"))
                     if extra else code)


def _length_gate(job: Job, input_path: str,
                 progress: Callable[[str, float], None]) -> dict:
    """Before the analysis: the settings to analyse with. For an upload
    accepted without a known length (POST /jobs: _measure_length) the
    local copy is measured (packet scan) — a picture larger than what is
    taken → picture_too_large; over the cap of its class
    (the one POST /jobs's probe found, backend/length_cap.py: heavy when
    it found none) → video_too_long; metered (_charge) → charged here,
    refused quota_exceeded / no_access (subscription_required with
    billing on) / unreadable_video (enforced) exactly like POST /jobs
    would have. A class POST /jobs left open (its probe read nothing:
    UNDECIDED_KEY) is read from the local copy, whose length (else the
    one admitted) then meets that class's cap. _max_seconds is capped
    at the cap for every job. Raises
    AnalysisRefused; the flags leave the stored settings (with the plan
    of the charge and the class)."""
    settings = dict(job.settings or {})
    measure = bool(settings.pop("_measure_length", False))
    charge = settings.pop("_charge", None)
    undecided = bool(settings.pop(length_cap.UNDECIDED_KEY, False))
    if measure or undecided:
        picture = _picture(_probe_streams(input_path))
        if picture is not None and picture.too_large:
            raise AnalysisRefused("picture_too_large",
                                  **picture.too_large_params)
        if undecided and length_cap.is_light(picture):
            settings[length_cap.LIGHT_KEY] = True
    light = length_cap.job_is_light(settings)
    changed: dict[str, Any] = {}
    seconds: float | None = None
    if measure or undecided:
        progress(errors.stage_message("analyze.normalize",
                                      "Checking the video…"), 1)
        seconds = _probe_duration(input_path)
        judged = seconds if seconds or measure else (job.duration or None)
        if _too_long(judged, light):
            raise AnalysisRefused("video_too_long",
                                  max_minutes=_plain(_max_minutes(light)))
    if measure:
        if charge in ("enforce", "record") and job.owner_id:
            enforce = charge == "enforce"
            if seconds is None and enforce:
                raise AnalysisRefused("unreadable_video")
            email = None
            try:
                email = (accounts.get_user(job.owner_id) or {}).get("email")
            except Exception:
                pass
            # Deleted while it was measured (the probe can take minutes):
            # not charged.
            _stop_if_deleted(job.id)
            try:
                # Once (usage is keyed by the job): not through _db_retry.
                ent = accounts.charge(job.id, job.owner_id, seconds or 0.0,
                                      email=email, enforce=enforce)
            except accounts.SubscriptionRequired:
                # no_access (subscription_required with billing on)
                raise AnalysisRefused(access.no_access_code(job.owner_id))
            except accounts.QuotaExceeded as e:
                raise AnalysisRefused(
                    "quota_exceeded",
                    remaining_seconds=round(e.remaining_seconds),
                    needed_seconds=round(e.needed_seconds),
                    **errors.resets_at_param(getattr(e, "resets_at", None)))
            if ent is not None:
                changed["plan"] = access.job_plan(ent)
            if enforce:
                task_worker.limit_to_length(settings, seconds or 0.0)
        if seconds:
            # Billed or not: the analysis stops at the measured length.
            task_worker.limit_to_length(settings, seconds)
    _cap_settings(settings)
    if measure or charge or settings != (job.settings or {}):
        changed["settings"] = settings
    if changed:
        _db_retry(job.id, "saving the settings", store.update, job.id,
                  **changed)
    return settings


def _analysis_refused(job_id: str, job_dir: Path, exc: AnalysisRefused,
                      drop_upload: Callable[[], None],
                      media_entries: list[str] | None = None,
                      where: str | None = None,
                      source_key: str | None = None) -> None:
    """_length_gate refused the upload: whatever was charged back, the
    error state, the upload and the workspace freed (nothing was
    transcribed; like a refused POST /jobs). Raises like
    _analysis_failed when the database won't take it. A job deleted
    meanwhile: no error state and no event, its files in every store
    (the delete's second pass, in the job's own, stays where it is)."""
    print(f"[job {job_id}] refused before analysis: {exc.text}", flush=True)
    deleted = _deleted_meanwhile(job_id)
    refunded: bool | None = None
    if auth.auth_enabled():
        if _db_retry(job_id, "refunding", accounts.refund, job_id, exc.code):
            refunded = True
    if not deleted:
        _db_retry(job_id, "saving the refusal", store.update, job_id,
                  status="error", error=exc.text[:2000],
                  **errors.job_error(exc.code, **exc.params),
                  refunded=refunded, progress=0.0, input_path=None)
        _record_event("analysis_refused", job_id, code=exc.code)
    drop_upload()
    shutil.rmtree(job_dir, ignore_errors=True)
    if source_key:
        # Retrying can't help: the upload goes now (media_gc if R2 fails).
        _discard_upload(None, source_key, where)
    if media_entries:
        _gc_later([e for e in media_entries if e != source_key],
                  store_=None if deleted else where)


def _render_failed(job_id: str, exc: Exception, gen: int,
                   started_at: float | None = None) -> None:
    """Export `gen` failed (or its result couldn't be saved): back to
    review instead of a dead 'error' — the user's edits and the source
    are still on disk, so they can open the editor and render again
    without re-uploading. Raises when that can't be written (the sweep
    settles the job later). `started_at` (time.time() of the request)
    only goes into the render_failed event. A job deleted meanwhile
    (_note_deleted) has nothing to settle."""
    if _deleted_meanwhile(job_id):
        print(f"[job {job_id}] render stopped: the job was deleted",
              flush=True)
        return
    code = _render_error_code(exc)
    print(f"[job {job_id}] RENDER FAILED: "
          f"{errors.failure_summary(exc, code=code)}\n"
          f"{errors.failure_frames(exc)}", flush=True)
    observability.capture(exc, job_id=job_id, phase="render")
    # message "render_failed": what clients before UX5 look for.
    _write_export(job_id, gen, "saving the failure",
                  status="awaiting_review", progress=100.0,
                  message="render_failed", error=str(exc)[:500],
                  error_code=code,
                  error_params=errors.render_error_params(exc))
    _record_event("render_failed", job_id, code=code, gen=gen,
                  wall_s=_since(started_at))


def _run_analyze(job_id: str) -> None:
    """Worker thread: wait in line for an analysis slot, then analyze.
    The wait isn't billed to the job's costs."""
    try:
        waiting = ("pending", "processing")
        if not _ANALYZE_SLOTS.acquire(
                job_id, on_wait=_queued_writer(job_id, waiting),
                on_start=_start_writer(job_id, waiting, errors.stage_message(
                    "analyze.normalize", "Starting…"))):
            return
        try:
            with costs.tracking(job_id, "analyze"):
                _run_analyze_inner(job_id)
        finally:
            _ANALYZE_SLOTS.release(job_id)
    finally:
        _INFLIGHT.release(job_id)


def _store_analysis(job_id: str, res: dict,
                    progress: Callable[[str, float], None],
                    where: str) -> dict:
    """Upload what the analysis made — the render source (normalized or
    SmartCam output) as mezz.mp4, the editor proxy, the first preview as
    preview/v1.mp4 (when it made one: pipeline.first_preview_wanted) —
    into store `where` (the job's) and return the job fields for them,
    media_store included ("Saving…", 96–99 %). Raises
    MediaTransferError; InterruptedError before a file once the job was
    deleted (_note_deleted)."""
    prefix = media.job_prefix(job_id)
    mezz = Path(res["normalized_path"])
    items = [(mezz, prefix + "mezz.mp4", "mezz_key")]
    proxy = mezz.with_name(pipeline.PROXY_NAME)
    if proxy.is_file():
        items.append((proxy, prefix + "proxy.mp4", "proxy_key"))
    preview = res.get("preview_path")
    if preview and Path(preview).is_file():
        items.append((Path(preview), prefix + "preview/v1.mp4",
                      "preview_key"))
    fields: dict[str, Any] = {"media_bytes": {}, "media_store": where}
    for i, (path, key, field_name) in enumerate(items):
        progress(errors.stage_message("analyze.cuts", "Saving…"), 96 + i)
        _stop_if_deleted(job_id)
        try:
            size = media.put_file(path, key, content_type="video/mp4",
                                  store=where)
        except Exception as e:
            raise MediaTransferError(
                f"storing {key} failed: {type(e).__name__}: {e}") from e
        fields[field_name] = key
        fields["media_bytes"][key] = size

    def put(path: str, key: str, ctype: str) -> int:
        _stop_if_deleted(job_id)
        try:
            return media.put_file(path, key, content_type=ctype, store=where)
        except Exception as e:
            raise MediaTransferError(
                f"storing {key} failed: {type(e).__name__}: {e}") from e
    extra, sizes = pipeline.store_analysis_extras(res, job_id, put)
    fields.update(extra)
    fields["media_bytes"].update(sizes)
    return fields


def _run_analyze_inner(job_id: str) -> None:
    """Worker: fetch the upload into the job's workspace (CLEO_TMP_ROOT/
    jobs/{id}), normalize + analyze there, store mezz / proxy / preview
    in the media store, then one write with the keys and
    status=awaiting_review; the workspace is removed in any case. Its
    state writes ride out a short database outage (_db_retry); if they
    still fail the thread ends, and _sweep_orphaned_jobs settles the job
    later."""
    _register_active(job_id)
    progress: _ProgressWriter | None = None
    ws = _workspace(job_id)
    # Under the floor mid-analysis: this job stops (its ffmpeg killed) as
    # server_storage_full instead of filling the volume for every job.
    # ... and deleted meanwhile: its ffmpeg (normalize, the proxy) goes
    # too, and SmartCam stops at its next frame (cancel_check).
    guard = task_worker.DiskGuard(job_id, ws, _TMP_ROOT, _MIN_FREE_BYTES,
                                  halt=lambda: _deleted_meanwhile(job_id))
    work_started = time.time()
    try:
        job = _db_retry(job_id, "reading the job", store.get, job_id)
        source_key = job.source_ref() if job is not None else None
        if job is None or (job.input_path is None and not source_key):
            return
        where = media.store_of(job)
        # Start exactly once, and only while the job still waits to start
        # (its time left counts from here: analysis_started_at).
        if not _db_retry(job_id, "starting", store.update_if, job_id,
                         ("pending", "processing"), status="processing",
                         **errors.stage_fields(errors.stage_message(
                             "analyze.normalize", "Starting…")),
                         progress=1.0, queue_position=None,
                         analysis_started_at=time.time()):
            return

        ws.mkdir(parents=True, exist_ok=True)
        progress = _ProgressWriter(job_id)
        upload_gone = False
        local_copy: Path | None = None
        media_entries = _media_of(job)

        def _drop_upload(*_args: Any, **_kwargs: Any) -> None:
            """The source is only needed to build normalized.mp4;
            everything after (SmartCam, transcription, editing, render,
            and a failed analysis' true-up) works from that. Free the
            LOCAL copy as soon as it exists: the workspace copy of the
            upload, or the upload itself on the work volume (local
            media, legacy body upload). The upload object stays until
            the analysis ends (WP4 may retry from it)."""
            nonlocal upload_gone
            if upload_gone:
                return
            upload_gone = True
            try:
                if local_copy is not None:
                    local_copy.unlink(missing_ok=True)
                if job.input_path:
                    _remove_upload(job.input_path)
                    store.update(job_id, input_path=None)
            except Exception as e:
                print(f"[job {job_id}] dropping the upload failed: {e}",
                      flush=True)

        # backend.pipeline calls on_normalized right after normalizing
        # (older pipelines don't know it: then the upload goes below).
        extra: dict[str, Any] = {}
        if _accepts(analyze_only, "on_normalized"):
            extra["on_normalized"] = _drop_upload
        if _accepts(analyze_only, "cancel_check"):
            # Under the disk floor, or deleted meanwhile: it stops.
            extra["cancel_check"] = guard.cancel_check(
                lambda: _deleted_meanwhile(job_id))
        try:
            guard.start()
            input_path = job.input_path
            if not input_path:
                progress(errors.stage_message("analyze.normalize",
                                              "Fetching upload…"), 1)
                local_copy = ws / ("source" + upl.upload_ext(source_key))
                try:
                    media.get_file(source_key, local_copy, store=where)
                except Exception as e:
                    err = MediaTransferError(
                        f"fetching the upload failed: "
                        f"{type(e).__name__}: {e}")
                    if media.is_missing(e):
                        # processing_interrupted: upload it again
                        err.code = errors.UPLOAD_MISSING
                    raise err from e
                input_path = str(local_copy)
            guard.check()
            # (Before the length gate, which may charge the minutes.)
            _stop_if_deleted(job_id)
            settings = _length_gate(job, input_path, progress)
            res = analyze_only(
                input_path=input_path,
                output_dir=str(ws),
                settings=settings,
                progress_cb=guard.progress(progress),
                **extra,
            )
            guard.check()
            stored = _store_analysis(job_id, res, progress, where)
        except AnalysisRefused as e:
            guard.stop()
            progress.close()
            _analysis_refused(job_id, ws, e, _drop_upload, media_entries,
                              where, source_key)
            return
        except Exception as e:
            guard.stop()
            progress.close()
            # Whatever the killed step raised: the disk was full.
            _analysis_failed(job_id, ws, guard.error(e), _drop_upload,
                             media_entries, where)
            return
        guard.stop()
        progress.close()
        try:
            # Pause here: status "awaiting_review" tells the UI to show the
            # subtitle editor. Render starts when client POSTs /jobs/{id}/render.
            # Only while the job is still ours to finish ("processing"):
            # a job another process settled meanwhile (error
            # container_restart, its media GC'd) or deleted must not come
            # back with keys pointing at deleted objects.
            # The doc's style is settled against the job as stored now
            # (a style picked while this ran: settings.caption_style;
            # one picked after the commit goes into the doc itself,
            # PATCH /jobs/{id}).
            change = edit_doc.commit_change(dict(
                status="awaiting_review",
                **errors.stage("analyze.done"),
                progress=100.0,
                segments=res["segments"],
                # preview/v1, unless the editor plays the proxy (then
                # none until a player falls back: GET /preview-video)
                **pipeline.first_preview_fields(res["segments"], stored),
                subtitles=res["subtitles"],
                duration=res.get("duration", 0.0),
                cut_ranges=res.get("cut_ranges", []),
                language=res["language"],
                audio_warnings=res.get("audio_warnings", []),
                audio_levels=res.get("audio_levels", {}),
                scene_events=res.get("scene_events", []),
                # UX11: bonus clips only while the timeline is this one.
                analysis_segments_hash=exports.segments_hash(res["segments"]),
                **pipeline.analysis_fields(res),
                **stored,
            ), res, prefs=edit_doc.load_prefs(job.owner_id))
            # One read-check-write (store.modify): the style is resolved
            # and the doc written under the same lock, so a PATCH /jobs
            # caption_style can't land between the two and be lost.
            committed = _db_retry(
                job_id, "saving the analysis", store.modify,
                job_id, change) is not None
            cur = None
            if not committed:
                # A retry after a write that did land (the connection
                # broke on the answer) finds its own commit: go on.
                cur = _db_retry(job_id, "reading the job", store.get, job_id)
                committed = (cur is not None
                             and cur.status == "awaiting_review"
                             and cur.mezz_key == stored.get("mezz_key")
                             and media.store_of(cur) == where)
        except Exception as e:
            # Not saved (the database stayed down, or a bad result): a
            # failed analysis — refunded when the database was the cause.
            _analysis_failed(job_id, ws, e, _drop_upload, media_entries,
                             where)
            return
        if not committed:
            # Settled elsewhere (error: nothing of it is used again) or
            # deleted: what this run stored belongs to nobody. The upload
            # object is left to whoever settled the job.
            gone = cur is None or cur.status == "error"
            print(f"[job {job_id}] analysis finished, but the job is no "
                  f"longer processing ({cur.status if cur else 'deleted'})"
                  " — not saved" + ("; its stored files queued for "
                                    "deletion" if gone else ""), flush=True)
            _drop_upload()
            if gone and media.valid_job_id(job_id):
                # Deleted: in every store, which leaves the delete's
                # second pass (the job's store) where it is.
                _gc_later([media.job_prefix(job_id)],
                          store_=None if _deleted_meanwhile(job_id) else where)
            return
        _true_up(job_id, res.get("duration", 0.0))
        _after_analysis(job_id)
        _record_event("analysis_done", job_id, work_s=_since(work_started),
                      duration_s=round(float(res.get("duration") or 0.0), 3),
                      test=bool((job.settings or {}).get("_cost_test")))
        _drop_upload()  # if the pipeline didn't already
        if source_key:
            # Committed: the upload object isn't needed any more.
            _discard_upload(None, source_key, where)
    finally:
        guard.stop()
        if progress is not None:
            progress.close()
        shutil.rmtree(ws, ignore_errors=True)
        _release_active(job_id)


def _run_render(
    job_id: str,
    edited_subtitles: list,
    disabled_cuts: list[int] | None = None,
    gen: int | None = None,
) -> None:
    """Worker thread: wait in line for a render slot, then render export
    `gen` (the generation POST /render gave it)."""
    requested_at = time.time()  # the thread starts with POST /render
    try:
        if not _RENDER_SLOTS.acquire(
                job_id, on_wait=_queued_writer(job_id, ("processing",)),
                on_start=_start_writer(job_id, ("processing",),
                                       errors.stage_message(
                                           "render.prepare", "Rendering…"))):
            return
        try:
            with costs.tracking(job_id, "render"):
                _run_render_inner(job_id, edited_subtitles, disabled_cuts,
                                  requested_at=requested_at, gen=gen)
        finally:
            _RENDER_SLOTS.release(job_id)
    finally:
        _INFLIGHT.release(job_id, threading.current_thread())


# The post caption + hashtags (one LLM call: up to its timeout × (1 +
# retries), backend/llm.py) are written while the video renders instead
# of after it, so a slow LLM never holds a render slot. They only need
# the edited transcript. (As many as exports run at once without the task
# queue; with it backend/worker.py's pool writes them.)
_SOCIAL_POOL = ThreadPoolExecutor(
    max_workers=max(1, _env_int("CLEO_SOCIAL_WORKERS", 4)),
    thread_name_prefix="social")
# How long a finished render waits for its caption before saving
# without one (past the LLM client's own limit: 2 × 30 s).
_SOCIAL_WAIT_S = 75.0
_NO_SOCIAL: dict = {"caption": "", "hashtags": []}


def _social_caption(subtitles: list, language: str | None
                    ) -> tuple[dict, dict[str, float]]:
    """_SOCIAL_POOL worker: the post caption for the (possibly edited)
    transcript, and the LLM usage it recorded (the render thread adds it
    to the render's costs). Soft-fails to no caption (no API key, API
    error)."""
    usage: dict[str, float] = {}
    social: dict = dict(_NO_SOCIAL)
    with costs.collecting(usage):
        try:
            from backend import llm
            full = " ".join(
                (s.get("text") or "").strip()
                for s in subtitles
                if isinstance(s, dict) and (s.get("text") or "").strip())
            social = llm.generate_social_caption(full, language=language)
        except Exception as e:
            print(f"[social] caption skipped: {e}", flush=True)
    return social, usage


def _social_result(job: Job, future) -> dict:
    """The caption of `future` (_social_caption), its usage merged into
    this thread's costs — or none if it isn't there in _SOCIAL_WAIT_S
    (what it used is booked once it ends)."""
    try:
        social, usage = future.result(timeout=_SOCIAL_WAIT_S)
    except Exception as e:
        print(f"[job {job.id}] social-caption skipped: "
              f"{type(e).__name__}: {e}", flush=True)
        costs.book_helper(job, "render", future)
        return dict(_NO_SOCIAL)
    costs.merge(usage)
    return social if isinstance(social, dict) else dict(_NO_SOCIAL)


def _run_render_inner(
    job_id: str,
    edited_subtitles: list,
    disabled_cuts: list[int] | None = None,
    requested_at: float | None = None,
    gen: int | None = None,
) -> None:
    """Worker: render + concat into final MP4. Its state writes ride out
    a short database outage (_db_retry); if they still fail the thread
    ends, and _sweep_orphaned_jobs sends the job back to review later.
    `requested_at` (time.time() of POST /render, else now) is where the
    render events measure the wait from; `gen` the export's generation
    (else the job's)."""
    requested_at = requested_at or time.time()
    _register_active(job_id)
    progress: _ProgressWriter | None = None
    ws = _workspace(job_id, "render")
    out_prefix: str | None = None
    social_future = None
    try:
        job = _db_retry(job_id, "reading the job", store.get, job_id)
        if job is None:
            return
        gen = gen or max(1, int(job.render_gen or 0))
        if not _write_export(job_id, gen, "starting the render",
                             status="processing", **errors.stage_fields(
                                 errors.stage_message("render.prepare",
                                                      "Rendering…")),
                             progress=1.0, queue_position=None,
                             render_started_at=time.time()):
            print(f"[job {job_id}] export r{gen} was settled while it "
                  "waited — not rendered", flush=True)
            return
        progress = _ProgressWriter(job_id)
        out_prefix = f"{media.job_prefix(job_id)}r{gen}/"
        where = media.store_of(job)
        work_started = time.time()
        _make_workspace(ws)
        try:
            if not job.has_mezz():
                raise FileNotFoundError("the render source is gone")
            mezz_key = job.mezz_key or _backfill_mezz(job, progress, where)
            # UT4: pins the job's caption engine at its first render;
            # a v2 spec only when captions_v2.decide() says so.
            captions = captions_v2.prepare_render(store, job_id, job,
                                                  edited_subtitles)
            # A timeline the render can't read fails here: before the
            # LLM calls (the post text, the hook moments) are paid for.
            pipeline._prepare_render(job.segments, job.settings,
                                     job.cut_ranges, disabled_cuts,
                                     job.duration)
            # The post text, as before; a v2 export (accounts on: every
            # one) keeps one made from the same transcript and cut
            # (exports.keep_social).
            accounts_on = auth.auth_enabled()
            if not exports.keep_social(job, edited_subtitles, accounts_on):
                social_future = _SOCIAL_POOL.submit(
                    _social_caption, edited_subtitles, job.language)
            # Deleted meanwhile: it stops (a call on Modal is cancelled).
            stop = ({"cancel_check": lambda: _deleted_meanwhile(job_id)}
                    if _accepts(pipeline.render_to_keys, "cancel_check")
                    else {})
            # A quality below the mezz's: the export scaled down.
            short = exports.out_short_side(job, job.render_quality)
            if short and _accepts(pipeline.render_to_keys, "out_short"):
                stop["out_short"] = short
            result = pipeline.render_to_keys(
                job_id=job_id, gen=gen, mezz_key=mezz_key,
                out_prefix=out_prefix, store=where,
                mezz_bytes=(job.media_bytes or {}).get(mezz_key),
                segments=job.segments,
                subtitles=edited_subtitles,
                settings=exports.settings_for_render(
                    job, _output_seconds(job), accounts_on),
                language=job.language,
                cut_ranges=job.cut_ranges,
                disabled_cuts=disabled_cuts or [],
                duration=job.duration,
                workspace=str(ws),
                progress_cb=progress,
                **({"captions": captions} if captions else {}),
                **stop,
            )
        except Exception as e:
            progress.close()
            # Paid for, though nobody uses it now: booked by itself.
            costs.book_helper(job, "render", social_future)
            # Partial outputs of this generation — not before a Modal
            # call that wasn't really stopped (_cancel_modal_call doesn't
            # kill its container) can't write there any more.
            _gc_later([out_prefix], _render_gc_delay_s(), store_=where)
            _render_failed(job_id, e, gen, requested_at)
            return
        # Social caption / hashtags from the (possibly edited)
        # transcript, written meanwhile. Soft-fails to none.
        social = (_social_result(job, social_future)
                  if social_future is not None else None)
        progress.close()
        try:
            # Nothing else writes these fields while the job renders
            # (edits need awaiting_review): computed from a fresh read.
            cur = _db_retry(job_id, "reading the job", store.get, job_id)
            if cur is None:
                _gc_later([out_prefix], _render_gc_delay_s(), store_=where)
                return
            done, superseded = _render_commit(cur, result, out_prefix, social,
                                              edited_subtitles)
            if not _write_export(job_id, gen, "saving the render", **done):
                print(f"[job {job_id}] export r{gen} finished, but was "
                      "settled meanwhile — not saved, its files queued for "
                      "deletion", flush=True)
                _gc_later([out_prefix], _render_gc_delay_s(), store_=where)
                return
        except Exception as e:
            saved = _export_saved(job_id, out_prefix)
            if saved is False:
                _gc_later([out_prefix], _render_gc_delay_s(), store_=where)
            if not saved:
                _render_failed(job_id, e, gen, requested_at)
                return
        _record_event("render_done", job_id, gen=gen,
                      wall_s=_since(requested_at),
                      work_s=_since(work_started),
                      output_s=round(_output_seconds(cur), 3),
                      test=bool((cur.settings or {}).get("_cost_test")))
        # The previous render stays a day: someone may still stream it.
        _gc_later(superseded, _SUPERSEDED_KEEP_S, store_=where)
    finally:
        if progress is not None:
            progress.close()
        _drop_workspace(ws)
        _release_active(job_id)


def _write_export(job_id: str, gen: int, what: str, **fields: Any) -> bool:
    """A write of export `gen`'s worker to its job: its start, its
    result, its failure. With accounts on only while that export is the
    one the job runs: another process may have taken it for interrupted
    and sent the project back to review — it doesn't count then, so its
    video isn't kept and it ends no later export either. False when the
    write came too late (or the job is gone); True also when a try before
    got through and only its answer was lost. Accounts off: written
    whatever became of the export, as ever."""
    if not auth.auth_enabled():
        _db_retry(job_id, what, store.update, job_id, **fields)
        return True
    prefix = f"{media.job_prefix(job_id)}r{gen}/"
    saved = False

    def change(cur: Job) -> dict | None:
        nonlocal saved
        saved = _has_export(cur, prefix)
        return fields if _runs_export(cur, gen) else None
    return (_db_retry(job_id, what, store.modify, job_id, change) is not None
            or saved)


def _runs_export(job: Job, gen: int | None) -> bool:
    """Is export `gen` (None: whichever) the one the job is rendering?
    Accounts off: whichever it renders, as ever."""
    return job.status == "processing" and (
        gen is None or not auth.auth_enabled()
        or max(1, int(job.render_gen or 0)) == gen)


def _has_export(job: Job, prefix: str) -> bool:
    """Does the job have the video of the export under `prefix`?"""
    return any(k.startswith(prefix) for k in (job.output_keys or {}).values())


def _export_saved(job_id: str, prefix: str) -> bool | None:
    """The write that saves an export raised in the end: is it saved all
    the same, and only the answer never came? Then it counts, so its files
    must stay. None: can't tell (the job can't be read). Accounts off: no,
    as ever."""
    if not auth.auth_enabled():
        return False
    try:
        job = store.get(job_id)
    except Exception:
        return None
    return job is not None and _has_export(job, prefix)


def _render_commit(cur: Job, result: dict, out_prefix: str,
                   social: dict | None,
                   subtitles: list | None = None) -> tuple[dict, list[str]]:
    """The job fields of a finished render (pipeline.render_to_keys'
    result) and the prefixes of the render(s) it supersedes. `social`
    None keeps the job's post text (made at analysis, UX11)."""
    output_keys, sizes, hook_clips, thumb = _render_files(result)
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
        renders_ok=int(cur.renders_ok or 0) + 1,
        export_captions=exports.export_captions(
            subtitles, cur, exports.doc_offset_ms(cur)),
    )
    if social is not None:
        done.update(social_caption=social.get("caption", ""),
                    social_hashtags=social.get("hashtags", []),
                    social_source=exports.social_digest(subtitles,
                                                        cur.segments))
    return done, superseded


def _gc_ingest_media(t: taskq.Task, job: Job, where: str | None,
                     upload: bool = True) -> None:
    """A failed analysis' media (jobs/{id}/, and the upload) into the
    GC. Analysed on Modal: jobs/{id}/ only after Modal's function
    timeout (as a failed render's prefix, _ingest_gc_delay_s), so a put
    of a call that is still running can't recreate files after it."""
    entries = _media_of(job) if upload else (
        [media.job_prefix(job.id)] if media.valid_job_id(job.id) else [])
    if t.executor != "modal" or not media.valid_job_id(job.id):
        _gc_later(entries, store_=where)
        return
    prefix = media.job_prefix(job.id)
    _gc_later([e for e in entries if e != prefix], store_=where)
    _gc_later([prefix], _ingest_gc_delay_s(), store_=where)


def _render_gc_delay_s() -> float:
    """How long a failed render's r{g}/ prefix waits for the GC: past
    Modal's function timeout, so a call that kept running after we gave
    up can't write into it after the delete."""
    return pipeline._MODAL_FUNCTION_TIMEOUT_S + 300.0


def _backfill_mezz(job: Job, progress: Callable[[str, float], None],
                   where: str) -> str:
    """A job from before the media keys: its local normalized file
    becomes jobs/{id}/mezz.mp4 in store `where` (lazy backfill, before
    its first render after WP3; the job's store is recorded with it).
    Returns the key."""
    key = media.job_prefix(job.id) + "mezz.mp4"
    progress(errors.stage_message("render.prepare"), 2)
    size = media.put_file(job.normalized_path, key, content_type="video/mp4",
                          store=where)

    def _set(cur: Job) -> dict | None:
        if cur.media_store and cur.media_store != where:
            return None   # moved to another store meanwhile (backfill)
        return {"mezz_key": key,
                "media_store": cur.media_store or where,
                "media_bytes": {**(cur.media_bytes or {}), key: size},
                "updated_at": cur.updated_at}
    if store.modify(job.id, _set) is None:
        raise RuntimeError(f"job {job.id} is gone or its media moved "
                           "meanwhile")
    return key


# ── WP4 task queue (CLEO_TASK_QUEUE=1, backend/taskq.py) ─────────────
# With the queue on, POST /jobs and POST /render insert a durable task
# in the job's transaction instead of starting a thread; the leader
# (backend/leader.py, in this process: CLEO_ROLE=all, phase P0)
# dispatches it to the `local` executor — backend/worker.py in a thread
# of this process, running the functions bound below — and its
# finalizer settles the outcome here (_QueueOps): the job's terminal
# state, refunds / true-ups, media GC and the job event. Off (the
# default), none of this runs and the WP1 path above is unchanged.

# The local executor runs the API process's own implementations (looked
# up per call, so they are the ones the WP1 path uses).
task_worker.bind(analyze_only=lambda: analyze_only,
                 probe_duration=lambda: _probe_duration,
                 probe_picture=lambda: lambda path: _picture(
                     _probe_streams(path)),
                 tmp_root=lambda: _TMP_ROOT)

_LEADER: task_leader.Leader | None = None


def _tasks():
    from backend.jobs import task_store
    return task_store()


def _queue_soft_check(user: User | None) -> None:
    """Queue mode, before any bytes move (presign, multipart init, POST
    /jobs): the WP1 refusals from the database, without a lock — 429
    too_many_active_jobs (not for the owner: access.limits_exempt), 503
    server_busy. POST /jobs checks again, binding, in the enqueue
    transaction."""
    owner = user.id if (user is not None and not user.is_service) else None
    n_user, queued, active = _tasks().admission_counts(owner)
    limit = taskq.max_active_per_user()
    if (owner and limit > 0 and n_user >= limit
            and not access.limits_exempt(user)):
        raise ApiRefusal(429, "too_many_active_jobs")
    if queued + active + 1 - taskq.running_limit("ingest") > taskq.max_queue():
        raise _server_busy()


def _queue_disk_check(size: float | None, seconds: float | None = None,
                      smartcam: bool = True) -> None:
    """Queue mode with the local ingest executor: could this upload's
    analysis (_disk_need + CLEO_MIN_FREE_GB) fit on this box at all? 507
    otherwise. Each analysis also waits for room before it is dispatched
    (_QueueOps.local_room). Nothing with Modal."""
    if taskq.executor("ingest") != "local":
        return
    need = _disk_need(size, seconds, smartcam)
    free = shutil.disk_usage(_TMP_ROOT).free
    if free < need + _MIN_FREE_BYTES:
        print(f"[jobs] refusing upload: {free / 1e9:.1f} GB free, "
              f"{need / 1e9:.1f} GB needed", flush=True)
        raise DiskRefusal(free, 0.0, need)


def _queue_position_now(task_id: int | None, kind: str) -> int | None:
    """The place in line of a task just enqueued (the leader's
    queue_positions only has it from its next tick): its rank among the
    queued tasks of its kind minus the free slots; None = it starts now."""
    if task_id is None:
        return None
    ts = _tasks()
    rank = ts.rank(task_id)
    if rank is None:
        return None
    free = max(0, taskq.running_limit(kind) - ts.active_count(kind))
    pos = rank - free
    return pos if pos > 0 else None


def _queue_admit(job_id: str, user: User | None, parsed: dict, plan: str,
                 seconds: float | None, size: float | None,
                 source_key: str | None, unprobed: bool = False) -> str:
    """POST /jobs after the charge: admission + the claim becoming the
    job (processing / queued) + its ingest task, in one transaction.
    `unprobed`: POST /jobs's probe read nothing of the upload (the
    worker doesn't retry an ffmpeg failure on it as ours)."""
    service = user is not None and user.is_service
    charged = seconds if seconds else parsed.get("_max_seconds")
    payload = {"v": taskq.WORKER_PROTOCOL, "job_id": job_id,
               "source_key": source_key, "charged_s": seconds,
               "max_seconds": parsed.get("_max_seconds"),
               "est_audio_s": taskq.est_audio_s(charged),
               "size": float(size or 0.0),
               # What _disk_need sized the admission by (local_room
               # dispatches by the same formula).
               "smartcam": bool(pipeline.smartcam_plan(parsed)[0]),
               **({"unprobed": True} if unprobed else {})}
    fields = dict(settings=parsed, plan=plan, status="processing",
                  **errors.stage("queued"), progress=0.0, queue_position=None)
    return _tasks().admit_ingest(
        job_id, owner_id=user.id if user else None,
        # The per-account limit: not for the service user nor the owner.
        count_user=bool(user is not None and not service
                        and not access.limits_exempt(user)),
        user_limit=taskq.max_active_per_user(),
        queue_cap=taskq.max_queue(),
        running_limit=taskq.running_limit("ingest"),
        payload=payload, plan=plan,
        sort_offset_s=taskq.priority_offset_s(plan, service),
        max_attempts=taskq.max_attempts(), job_fields=fields)


# The job fields of a render that just started (POST /render).
_RENDER_STARTED = errors.stage_fields(
    errors.stage_message("render.prepare", "Rendering…"))


def _queue_start_render(job: Job, start: Callable[[Job], dict | None],
                        sent: dict[str, Any]) -> int | None:
    """POST /render: its compare-and-set (`start`) and the render task, in
    one transaction. The task gets what `sent` holds by then (subtitles,
    disabled_cuts) and the generation `start` gave the export. None:
    `start` declined, or a render task of the job is active."""
    def _payload(written: dict | None) -> dict:
        return {"v": taskq.WORKER_PROTOCOL, "job_id": job.id,
                "gen": int((written or {}).get("render_gen") or 1),
                "subtitles": sent["subtitles"],
                "disabled_cuts": sent["disabled_cuts"]}
    try:
        task_id, written = _tasks().enqueue(
            job.id, "render", _payload, owner_id=job.owner_id, plan=job.plan,
            sort_offset_s=taskq.priority_offset_s(job.plan),
            max_attempts=taskq.max_attempts(), job_change=start)
    except taskq.TaskActive:
        return None
    return task_id if written is not None else None


def _wall_s(t: taskq.Task) -> float | None:
    if not t.finished_at or not t.created_at:
        return None
    return round(max(0.0, t.finished_at - t.created_at), 3)


def _ledger_refunded(job_id: str) -> bool | None:
    if not auth.auth_enabled():
        return None
    row = accounts.get_usage(job_id)
    return True if row and row.get("refunded") else None


class _QueueOps:
    """backend/leader.py LeaderOps: the job side of the task queue."""

    def __init__(self, periodic: bool = True) -> None:
        self._periodic = periodic

    # ── take-over ────────────────────────────────────────────────────

    def on_leadership(self) -> None:
        """Replaces the WP1 boot scans (mark_stuck_as_error,
        _refund_interrupted, _clean_interrupted): jobs pending /
        processing without an active or unsettled task — killed WP1
        threads, a rollback, a restore — are re-enqueued while their
        upload exists (the analysis runs again), else failed and
        refunded like an interrupted job; renders go back to review.
        Claims of POST /jobs in flight are left to the stale-claim
        sweep. Idempotent; runs at every takeover."""
        ts = _tasks()
        moved = 0
        for job_id in ts.running_jobs_without_tasks():
            job = store.get(job_id)
            if job is None or _is_claim(job):
                continue
            if job.segments and job.has_mezz():
                if store.update_if(job.id, job.status,
                                   status="awaiting_review", progress=100.0,
                                   message="render_failed",
                                   error="container_restart",
                                   error_code="render_failed",
                                   queue_position=None):
                    moved += 1
                continue
            where = media.store_of(job)
            src = job.source_ref()
            has_input = bool(job.input_path and Path(job.input_path).exists())
            try:
                has_src = bool(src) and media.exists(src, store=where)
            except Exception as e:
                # Can't tell (an R2 5xx, the network): queued again — the
                # analysis finds out (a missing upload fails it at once,
                # refunded: errors.UPLOAD_MISSING); failing it here would
                # drop an upload that may well be there.
                print(f"[leader] job {job.id}: its upload couldn't be "
                      f"checked ({type(e).__name__}) — queued again",
                      flush=True)
                has_src = True
            if has_input or has_src:
                seconds = ((accounts.get_usage(job.id) or {}).get(
                    "seconds_billed") if auth.auth_enabled() else None)
                settings = job.settings or {}
                cap = settings.get("_max_seconds")
                try:
                    tid, _ = ts.enqueue(
                        job.id, "ingest",
                        {"v": taskq.WORKER_PROTOCOL, "job_id": job.id,
                         "source_key": src, "charged_s": seconds,
                         "max_seconds": cap,
                         "est_audio_s": taskq.est_audio_s(seconds or cap),
                         "size": 0.0, "requeued": "takeover"},
                        owner_id=job.owner_id, plan=job.plan,
                        sort_offset_s=taskq.priority_offset_s(job.plan),
                        max_attempts=taskq.max_attempts(),
                        job_expect=("pending", "processing"),
                        job_change=dict(status="processing",
                                        **errors.stage("queued"),
                                        progress=0.0, queue_position=None))
                except taskq.TaskActive:
                    continue
                if tid is not None:
                    moved += 1
                    print(f"[leader] job {job.id}: its analysis was "
                          "interrupted — queued again", flush=True)
                continue
            if not _refund(job.id, "container_restart"):
                continue
            if not store.update_if(
                    job.id, job.status, status="error",
                    error="container_restart",
                    **errors.job_error("processing_interrupted"),
                    progress=0.0, queue_position=None, input_path=None):
                continue
            try:
                _discard_upload(job.input_path, src, where)
            except Exception as e:
                print(f"[leader] dropping the upload of {job.id} failed: "
                      f"{e}", flush=True)
            shutil.rmtree(_WORK_ROOT / job.id, ignore_errors=True)
            _gc_later(_media_of(job), store_=where)
            moved += 1
        if moved:
            print(f"[leader] took over: {moved} job(s) without a task "
                  "re-queued or settled", flush=True)

    # ── finalizer ────────────────────────────────────────────────────

    def finalize_success(self, t: taskq.Task) -> tuple | None:
        r = t.result or {}
        ts = _tasks()
        if t.kind == "ingest":
            job = store.get(t.job_id)
            if job is not None:
                _true_up(job.id, float(r.get("duration") or 0.0))
                if job.input_path:
                    _remove_upload(job.input_path)
                    store.update(job.id, input_path=None,
                                 updated_at=job.updated_at)
                src = job.source_ref()
                if src:
                    # Committed: the upload object isn't needed any more.
                    _discard_upload(None, src, media.store_of(job))
            task_leader.note_provider_success(ts, "groq")
            if r.get("executor") == "modal":
                task_leader.note_provider_success(ts, "modal")
            if r.get("llm_ok"):
                task_leader.note_provider_success(ts, "anthropic")
            _after_analysis(t.job_id)
            return ("analysis_done", t.job_id, {
                "work_s": r.get("work_s"),
                "duration_s": round(float(r.get("duration") or 0.0), 3),
                "test": bool(r.get("test"))})
        if t.kind == "render":
            if taskq.exports_wait_for_modal():
                task_leader.note_provider_success(ts, "modal")
            return ("render_done", t.job_id, {
                "gen": r.get("gen"), "wall_s": _wall_s(t),
                "work_s": r.get("work_s"), "output_s": r.get("output_s"),
                "test": bool(r.get("test"))})
        return None

    def finalize_terminal(self, t: taskq.Task) -> tuple | None:
        if t.state == "cancelled":
            return None
        if t.kind == "ingest":
            return self._ingest_ended(t)
        if t.kind == "render":
            return self._render_ended(t)
        return None

    def _ingest_ended(self, t: taskq.Task) -> tuple | None:
        r = t.result or {}
        job = store.get(t.job_id)
        if job is None:
            return None
        where = media.store_of(job)
        if t.error_code == taskq.JOB_CHANGED:
            # Settled elsewhere (the worker saw it): what an attempt
            # stored belongs to nobody if the job failed. (A job already
            # in `error` here otherwise is this finalizer's own earlier
            # pass: its steps are idempotent, the event is recorded once.)
            if job.status == "error" and media.valid_job_id(job.id):
                _gc_ingest_media(t, job, where, upload=False)
            return None
        test = bool((job.settings or {}).get("_cost_test"))
        src = job.source_ref()
        refused = r.get("refused")
        if refused:
            text = str(r.get("text") or refused)
            params = r.get("params") if isinstance(r.get("params"), dict) else {}
            refunded = None
            if auth.auth_enabled():
                accounts.refund(job.id, refused)
                refunded = _ledger_refunded(job.id)
            store.update_if(job.id, ("pending", "processing"),
                            status="error", error=text[:2000],
                            **errors.job_error(refused, **params),
                            refunded=refunded, progress=0.0,
                            input_path=None)
            _remove_upload(job.input_path)
            if src:
                _discard_upload(None, src, where)
            _gc_later([e for e in _media_of(job) if e != src], store_=where)
            return ("analysis_refused", job.id, {"code": refused,
                                                 "test": test})
        if t.state == "dead" or not r:
            msg = "Processing was interrupted. Please upload the video again."
            err = f"{t.error_code or 'failed'}: {t.last_error or ''}"
            job_code, refund, infra = None, True, True
            print(f"[job {job.id}] analysis given up: "
                  f"{t.error_code or 'failed'} (last error "
                  f"{len(t.last_error or '')} chars)", flush=True)
            # The raw text reaches only admins (job.error): Sentry too.
            observability.capture(RuntimeError(f"analysis given up: {err[:500]}"),
                                  job_id=job.id, phase="analyze")
        else:
            msg = str(r.get("message") or t.last_error or "failed")
            err = str(r.get("error") or msg)
            job_code = r.get("job_code")
            refund, infra = bool(r.get("refund")), bool(r.get("infra"))
        if not refund and r.get("processed_s"):
            # A content failure: what was really processed is charged.
            _true_up(job.id, float(r["processed_s"]))
        refunded = None
        if refund and auth.auth_enabled():
            if accounts.refund(job.id, job_code or msg):
                print(f"[job {job.id}] minutes refunded "
                      f"(code={job_code or 'uncoded'})", flush=True)
            refunded = _ledger_refunded(job.id)
        # The client sees the code and its catalogue text; the raw text
        # stays in `error` (admins).
        # (A task given up keeps its last attempt's code, e.g. Groq down.)
        client_code = job_code or r.get("job_code") or (
            "processing_interrupted" if t.state == "dead" or not r else None)
        store.update_if(job.id, ("pending", "processing"), status="error",
                        error=err[:2000], **errors.job_error(client_code),
                        refunded=refunded, input_path=None)
        _remove_upload(job.input_path)
        _gc_ingest_media(t, job, where)
        return ("analysis_failed", job.id, {
            "code": job_code or r.get("modal_code") or (
                "unknown" if t.state != "dead"
                else t.error_code or "unknown"),
            "infra": infra, "refunded": bool(refunded), "test": test})

    def _render_ended(self, t: taskq.Task) -> tuple | None:
        r = t.result or {}
        job = store.get(t.job_id)
        gen = r.get("gen") or (t.payload or {}).get("gen")
        prefix = r.get("out_prefix") or (
            f"{media.job_prefix(t.job_id)}r{gen}/" if gen
            and media.valid_job_id(t.job_id) else None)
        where = r.get("where") or (media.store_of(job) if job else None)
        if prefix:
            # Past Modal's own timeout: a call that kept running can't
            # write there after the delete.
            _gc_later([prefix], _render_gc_delay_s(), store_=where)
        if job is None or t.error_code == taskq.JOB_CHANGED:
            return None
        if t.state == "dead" or not r.get("job_code"):
            code = "render_unavailable"
            error = (f"render_unavailable: {t.error_code or 'failed'}: "
                     f"{t.last_error or ''}")
            observability.capture(RuntimeError(f"render given up: {error[:500]}"),
                                  job_id=job.id, phase="render")
        else:
            code, error = r["job_code"], str(r.get("error") or t.last_error)
        # (Settled before this leader took over, the project may render its
        # next export already: that one goes on.)
        store.modify(job.id, lambda cur: dict(
            status="awaiting_review", progress=100.0, message="render_failed",
            error=error[:500], error_code=code,
            error_params=r.get("job_params") or {})
            if _runs_export(cur, gen) else None)
        return ("render_failed", job.id, {
            "code": code, "gen": gen, "wall_s": _wall_s(t),
            "test": bool((job.settings or {}).get("_cost_test"))})

    # ── executor ─────────────────────────────────────────────────────

    def run_local(self, t: taskq.Task, stop: threading.Event) -> None:
        task_worker.run(t.kind, t.id, t.job_id, t.attempts,
                        (t.payload or {}).get("v"), stop=stop)

    def local_room(self, tasks: list[taskq.Task]) -> int:
        """How many of these analyses (in order) fit on this box's disk
        now: _disk_need (by its length when charged_s is known, else
        CLEO_DISK_FACTOR × the upload) + CLEO_MIN_FREE_GB each."""
        try:
            free = shutil.disk_usage(_TMP_ROOT).free
        except OSError:
            return len(tasks)
        n = 0
        for t in tasks:
            p = t.payload or {}
            need = _disk_need(float(p.get("size") or 0.0), p.get("charged_s"),
                              p.get("smartcam", True))
            if free - need < _MIN_FREE_BYTES:
                break
            free -= need
            n += 1
        return n

    # ── maintenance ──────────────────────────────────────────────────

    def periodic(self) -> list[task_leader.Periodic]:
        if not self._periodic:
            return []
        return [
            task_leader.Periodic("retention", 3600.0, _hourly),
            task_leader.Periodic("media GC", _GC_TICK_S, run_media_gc),
            task_leader.Periodic("billing reconcile", billing._SYNC_EVERY_S,
                                 _reconcile_once, first_s=60.0),
            task_leader.Periodic("contracts", contract_loop.PERIOD_S,
                                 contract_loop.run_once,
                                 first_s=contract_loop.PERIOD_S, apart=True),
            task_leader.Periodic("queue stats", 300.0, _queue_stats_log,
                                 first_s=300.0),
        ]


def _reconcile_once() -> None:
    if billing.enabled():
        n = billing.reconcile()
        if n:
            print(f"[billing] reconcile updated {n} subscription(s)",
                  flush=True)


def queue_stats() -> dict[str, Any]:
    """Counts per kind, the oldest waiting task, breakers (GET
    /admin/queue and the leader's 5-minute [queue] line)."""
    ts = _tasks()
    now = time.time()
    out: dict[str, Any] = {"enabled": taskq.enabled(), "kinds": {},
                           "breakers": {}, "max_queue": taskq.max_queue()}
    for kind in task_leader.KINDS:
        queued, active = ts.counts(kind)
        oldest = ts.oldest_queued(kind)
        out["kinds"][kind] = {
            "executor": taskq.executor(kind), "queued": queued,
            "running": active, "limit": taskq.running_limit(kind),
            "oldest_queued_s": round(now - oldest, 1) if oldest else None}
    for p in taskq.PROVIDERS:
        b = ts.breaker(p)
        state = b.state(now)
        if state == "closed" and b.away(now):
            state = "refusing"      # GET /status says breaker_open: this one
        out["breakers"][p] = {"state": state, "opens": b.opens,
                              "open_until": b.open_until, "reason": b.reason}
    out["leader"] = (_LEADER.id if _LEADER is not None and _LEADER.leading
                     else None)
    return out


def _queue_stats_log() -> None:
    s = queue_stats()
    parts = []
    for kind, k in s["kinds"].items():
        age = k["oldest_queued_s"]
        parts.append(f"{kind}: queued {k['queued']}"
                     + (f" (oldest {age:.0f} s)" if age else "")
                     + f", running {k['running']}/{k['limit']}")
    opened = [p for p, b in s["breakers"].items() if b["state"] != "closed"]
    print("[queue] " + "; ".join(parts)
          + (f"; breakers not closed: {', '.join(opened)}" if opened else ""),
          flush=True)


def _no_direct_upload() -> HTTPException:
    """503 of a deployment without R2 — not "server_busy", so the web app
    falls back to the legacy upload."""
    return HTTPException(
        503,
        "Direct upload not available on this deployment. "
        "Contact support if you need multi-GB uploads.")


# ── Resumable multipart upload (POST /uploads/multipart/*) ──────────
# The browser uploads parts straight to R2 through presigned UploadPart
# URLs (size-signed, one per part), can resume after a reload / network
# loss (IndexedDB on the client, ListParts here), and completes through
# the server, which completes with the ETags it lists itself — so R2 CORS
# needn't expose ETag. Stateless: the ticket (backend/uploads.py) carries
# everything, any replica can serve any call. Opt-in:
# CLEO_UPLOAD_MODE=multipart turns it on; unset / "single" (the default)
# → init, parts and sign answer 409 use_single_put and the web app uses
# the single presigned PUT (/uploads/presign) — a browser resuming a
# saved upload (parts / sign, no init) drops it and starts over with
# the single PUT too. complete / abort keep working (a finished or
# abandoned upload can still be settled).


def _upload_mode() -> str:
    mode = os.environ.get("CLEO_UPLOAD_MODE", "").strip().lower()
    return "multipart" if mode == "multipart" else "single"


def _require_multipart() -> None:
    if _upload_mode() != "multipart":
        raise ApiRefusal(409, "use_single_put")


def _ticket_secret() -> str:
    """Key of the upload tickets: the media secret (accounts DB) with
    accounts on; without accounts CLEO_MEDIA_SECRET or the R2 secret
    (the upload API needs R2 anyway, and auth off must not open the
    accounts DB)."""
    if auth.auth_enabled():
        return accounts.media_secret()
    return (os.environ.get("CLEO_MEDIA_SECRET", "").strip()
            or os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
            or "cleo-upload-tickets")


def _uid(user: User | None) -> str:
    return user.id if user is not None else ""


def _read_ticket(payload: dict, user: User | None,
                 any_age: bool = False) -> dict:
    """The claims of the caller's ticket (403 bad_ticket: not ours, not
    theirs, not under their upload prefix; 410 upload_expired). `any_age`:
    an expired one too (a read-only question about the caller's own
    upload: the signature and the user binding still prove it is)."""
    try:
        claims = upl.read_ticket(_ticket_secret(), payload.get("ticket"),
                                 _uid(user), now=0 if any_age else None)
    except upl.TicketError as e:
        raise ApiRefusal(e.status, e.code)
    if not str(claims["k"]).startswith(auth.upload_prefix(user)):
        raise ApiRefusal(403, "bad_ticket")
    return claims


def _sign_parts(t: dict, numbers: list[int]) -> list[dict]:
    expires = int(min(upl.SIGN_TTL_S, t["exp"] - time.time()))
    if expires <= 0:
        raise ApiRefusal(410, "upload_expired")
    from backend import storage
    return [{"part_number": n,
             "url": storage.mpu_sign(t["k"], t["id"], n,
                                     upl.part_length(t["s"], t["ps"],
                                                     t["n"], n),
                                     expires)}
            for n in numbers]


def _storage_call(what: str, fn: Callable, *args: Any) -> Any:
    """An R2 call of the upload API; anything but "no such upload"
    becomes 502 storage_error (retryable)."""
    from backend import storage
    try:
        return fn(*args)
    except Exception as e:
        if storage.is_no_such_upload(e):
            raise
        print(f"[upload] {what} failed: {type(e).__name__}: {e}", flush=True)
        raise ApiRefusal(502, "storage_error")


# Uploads a caller may start per hour (CLEO_UPLOAD_INITS_PER_HOUR, 0 = no
# limit): multipart inits, single presigned PUTs and POST /jobs form
# uploads. An init or a PUT is an open upload in R2 (Class-A operations,
# parts kept until the lifecycle rule aborts it, 8 days later) — POST
# /jobs's admission doesn't see them; a form upload is a body of up to
# 100 MB through Railway. Per user; per client address with auth off;
# never for the admin token (the operator's cost and load tests).
# In-process (one uvicorn process). Default 20 (the open beta: one
# address can't fill the analysis queue): a resume or a retry of a
# stopped upload continues its saved ticket (no init), so only new
# picks count — and testing resume / retry by hand never runs into it.
def _init_limit() -> int:
    return max(0, _env_int("CLEO_UPLOAD_INITS_PER_HOUR", 20))


_INIT_RATE = upl.RateLimit(_init_limit(), 3600.0)

# The ticket lifetime of new uploads (upl.resume_window_s), from the
# bucket's lifecycle rules: read on the first init, then every 6 h (10
# min after a failed read, meanwhile the 23 h of before). Per process.
_RESUME_EVERY_S = 6 * 3600.0
_RESUME_RETRY_S = 600.0
_resume_window: dict[str, float] = {}


def _upload_ttl_s(now: float | None = None) -> int:
    from backend import r2_setup, storage
    now = time.monotonic() if now is None else now
    if now < _resume_window.get("next", float("-inf")):
        return int(_resume_window["ttl"])
    try:
        rules = storage._client().get_bucket_lifecycle_configuration(
            Bucket=storage.bucket()).get("Rules") or []
        known = True
    except Exception as e:
        known = "NoSuchLifecycleConfiguration" in str(e)
        rules = []
    abort_days, expire_days = r2_setup.uploads_retention_days(rules)
    ttl = upl.resume_window_s(known, abort_days, expire_days)
    if ttl != _resume_window.get("ttl"):
        print(f"[upload] resumable for {ttl / 3600:.0f} h "
              + (f"(bucket: abort after {abort_days} d, expire after "
                 f"{expire_days} d)" if known
                 else "(the bucket's lifecycle rules can't be read)"),
              flush=True)
    _resume_window.update(
        ttl=ttl, next=now + (_RESUME_EVERY_S if known else _RESUME_RETRY_S))
    return ttl


def _client_ip(request: Request) -> str:
    """The visitor's address. The API runs behind Railway's edge, so the
    connection's peer is one of its proxies (a different one from request
    to request). The edge sets X-Real-IP to the address it saw — and
    replaces one a client sends (Ops inspect looks whether it does: GET
    /admin/capacity caller_address); X-Forwarded-For is no stable contract
    there (it is rewritten, and internal hops that change per request can
    follow the visitor). Without X-Real-IP (a local run, the tests): the
    peer."""
    real = request.headers.get("x-real-ip", "").strip()
    if real:
        return real[:64]
    return request.client.host if request.client else ""


def _check_init_rate(user: User | None, request: Request,
                     exempt: bool = False) -> str | None:
    """Count one upload start of this caller — a multipart init, a
    single presigned PUT or a POST /jobs form upload (429
    too_many_uploads past the limit). Returns the key it was counted
    under (None: no limit), for _INIT_RATE.refund when the start then
    fails. `exempt`: the caller is the owner (access.limits_exempt,
    asked by the route): not counted."""
    limit = _init_limit()
    if limit <= 0:
        return None
    if ((user is not None and user.is_service) or auth.admin_request(request)
            or exempt):
        # The operator's own tools (X-Admin-Token: the cost test, the load
        # test's bursts of form uploads) are no visitor; the daily spend
        # cap still holds them. Nor is the owner (D8).
        return None
    _INIT_RATE.limit = limit
    who = (f"u:{user.id}" if user is not None
           else f"ip:{limits.network(_client_ip(request))}")
    if not _INIT_RATE.allow(who):
        raise ApiRefusal(429, "too_many_uploads",
                         headers={"Retry-After": "600"})
    return who


# ── Upload refusals, recorded ────────────────────────────────────────
# Every refusal of the upload routes (multipart init / sign / complete,
# presign, POST /jobs) is one upload_refused row in job_events (kept
# EVENTS_KEEP_DAYS; GET /admin/capacity shows the newest): the code, the
# upload's size and length, the disk numbers and what is in flight here
# — so a refusal on production can be explained afterwards without the
# logs. Identity only as a keyed hash ("who"), like no other user data.
# At most 120 rows a minute (a refusal loop can't flood the table).
_REFUSAL_EVENTS = upl.RateLimit(120, 60.0)
# Answers of the upload protocol's normal flow, not refusals.
_NOT_REFUSALS = frozenset({"use_single_put", "parts_missing"})


def _who(user: User | None) -> str:
    """A stable, non-reversible tag of the caller for upload_refused."""
    if user is None:
        return "anon"
    if user.is_service:
        return "service"
    try:
        secret = _ticket_secret()
    except Exception:
        secret = "cleo-upload-refusals"
    return hmac.new(secret.encode(), f"refusal:{user.id}".encode(),
                    hashlib.sha256).hexdigest()[:12]


def _gb(n: float | None) -> float | None:
    return None if n is None else round(float(n) / 1e9, 3)


def _record_refusal(where: str, exc: BaseException, user: User | None,
                    size: float | None = None,
                    seconds: float | None = None) -> None:
    """One upload_refused event for `exc` (an ApiRefusal / HTTPException
    an upload route answers with). Never raises."""
    try:
        status = int(getattr(exc, "status", None)
                     or getattr(exc, "status_code", 0) or 0)
        code, _ = errors.http_code(status, getattr(exc, "detail", None))
        if status < 400 or status == 401 or code in _NOT_REFUSALS:
            return
        if not _REFUSAL_EVENTS.allow("all"):
            return
        data: dict[str, Any] = {
            "where": where, "code": code, "status": status,
            "size_gb": _gb(size) if size else None,
            "seconds": round(float(seconds), 1) if seconds else None,
            "who": _who(user), **_INFLIGHT.counts()}
        if code == "server_busy":
            data["cause"] = ("sign_in" if isinstance(
                exc, access.IdentityUnknown) else "queue")
        if isinstance(exc, DiskRefusal):
            data.update(free_gb=_gb(exc.free), reserved_gb=_gb(exc.reserved),
                        need_gb=_gb(exc.need))
        else:
            try:
                data["free_gb"] = _gb(shutil.disk_usage(_TMP_ROOT).free)
            except OSError:
                pass
        _record_event("upload_refused", None, test=False, **data)
    except Exception as e:
        print(f"[events] upload_refused not recorded: {e}", flush=True)


@contextmanager
def _refusals(where: str, user: User | None, size: Any = None,
              seconds: Any = None):
    """Record the refusal a (sync) upload route raises, then re-raise."""
    try:
        yield
    except (ApiRefusal, HTTPException) as e:
        _record_refusal(where, e, user, _to_float(size or 0) or None,
                        _to_float(seconds or 0) or None)
        raise


@app.post("/uploads/multipart/init")
def multipart_init(payload: dict, request: Request,
                   user: User | None = Depends(current_user)):
    """Start a resumable upload: {filename, content_type, size, duration?,
    width?, height?, fps?} → {ticket, storage_key, part_size,
    parts_total, expires_at, parts: [{part_number, url}] (the first up to
    8)}. Refuses like /uploads/presign, in the same order:
    401 / 403 no_access (the access gate) / 402, 400 size_required /
    empty_file (size 0), 413 (size, length, picture), 429 usage_limit /
    503 beta_full_today
    (the cost gate: the daily spend cap, or the per-account guard), 429 /
    503 server_busy, 507, 503 without R2; then 429 too_many_uploads (+
    Retry-After) past CLEO_UPLOAD_INITS_PER_HOUR (an init that fails
    after it doesn't count); 409 use_single_put unless
    CLEO_UPLOAD_MODE=multipart. A resume never inits again (/parts with
    the saved ticket)."""
    with _refusals("init", user, payload.get("size"), payload.get("duration")):
        return _multipart_init(payload, request, user)


def _empty_file() -> ApiRefusal:
    """A file of 0 bytes: nothing to upload (was 413 file_too_large)."""
    return ApiRefusal(400, "empty_file")


def _multipart_init(payload: dict, request: Request, user: User | None):
    from backend import storage
    _require_multipart()
    duration = _to_float(payload.get("duration") or 0)
    # Access and minutes first (the gate's 401 / 403, billing's 402).
    access.upload_soft_check(user, duration)
    if payload.get("size") is None:
        raise ApiRefusal(400, "size_required")
    size = _to_float(payload.get("size") or 0)
    if size <= 0:
        raise _empty_file()
    if _too_big(size):
        raise _file_too_large()
    picture = _client_picture(payload)
    if (too_large := _picture_too_large(picture)) is not None:
        raise too_large
    light = length_cap.is_light(picture)
    if _too_long(duration, light):
        raise _video_too_long(light)
    _cost_gate(user)
    exempt = access.limits_exempt(user)
    if taskq.enabled():
        _queue_soft_check(user)
        _queue_disk_check(size, duration or None)
    else:
        _INFLIGHT.check(user, exempt=exempt)
        _INFLIGHT.reserve_disk(None, size, seconds=duration or None)
    if not storage.r2_available():
        raise _no_direct_upload()
    counted = _check_init_rate(user, request, exempt=exempt)
    size = int(size)
    ps, n = upl.part_plan(size)
    key = (auth.upload_prefix(user) + uuid.uuid4().hex
           + upl.upload_ext(payload.get("filename")))
    ct = upl.upload_content_type(payload.get("content_type"))
    try:
        upload_id = _storage_call("CreateMultipartUpload",
                                  storage.mpu_create, key, ct)
    except BaseException:
        # Nothing was opened: the caller's next try isn't one more upload.
        if counted is not None:
            _INIT_RATE.refund(counted)
        raise
    exp = int(time.time() + _upload_ttl_s())
    ticket = upl.make_ticket(_ticket_secret(), {
        "u": _uid(user), "k": key, "id": upload_id, "s": size, "ps": ps,
        "n": n, "ct": ct, "exp": exp})
    claims = {"k": key, "id": upload_id, "s": size, "ps": ps, "n": n,
              "exp": exp}
    return {"ticket": ticket, "storage_key": key, "part_size": ps,
            "parts_total": n, "expires_at": exp,
            "parts": _sign_parts(claims, list(range(1, min(n, 8) + 1)))}


@app.post("/uploads/multipart/sign")
def multipart_sign(payload: dict, user: User | None = Depends(current_user)):
    """{ticket, part_numbers: [≤ 64]} → {parts: [{part_number, url}]},
    each URL signed for exactly that part's length, valid ≤ 6 h (the
    client signs again when a PUT answers 403). 409 use_single_put
    unless CLEO_UPLOAD_MODE=multipart."""
    with _refusals("sign", user):
        return _multipart_sign(payload, user)


def _multipart_sign(payload: dict, user: User | None):
    _require_multipart()
    t = _read_ticket(payload, user)
    numbers = payload.get("part_numbers")
    if (not isinstance(numbers, list) or not 1 <= len(numbers) <= 64
            or not all(isinstance(x, int) and not isinstance(x, bool)
                       and 1 <= x <= t["n"] for x in numbers)):
        raise ApiRefusal(400, "bad_part_numbers", parts_total=t["n"])
    return {"parts": _sign_parts(t, list(dict.fromkeys(numbers)))}


def _uploaded_parts(t: dict) -> list[dict] | None:
    """ListParts (all pages); None when the upload isn't open any more."""
    from backend import storage
    try:
        return _storage_call("ListParts", storage.mpu_list_parts,
                             t["k"], t["id"])
    except ApiRefusal:
        raise
    except Exception:  # NoSuchUpload: completed or aborted
        return None


def _completed_size(t: dict) -> int | None:
    from backend import storage
    return _storage_call("HeadObject", storage.head, t["k"])


@app.post("/uploads/multipart/parts")
def multipart_parts(payload: dict, user: User | None = Depends(current_user)):
    """{ticket} → {parts: [{part_number, size}]}: what R2 has. A resume
    trusts this list, not its own. Already completed → every part
    ("completed": true); gone → 410 upload_expired. 409 use_single_put
    unless CLEO_UPLOAD_MODE=multipart."""
    _require_multipart()
    t = _read_ticket(payload, user)
    parts = _uploaded_parts(t)
    if parts is None:
        if _completed_size(t) == t["s"]:
            return {"completed": True, "parts": [
                {"part_number": n,
                 "size": upl.part_length(t["s"], t["ps"], t["n"], n)}
                for n in range(1, t["n"] + 1)]}
        raise ApiRefusal(410, "upload_expired")
    return {"parts": [{"part_number": p["part_number"], "size": p["size"]}
                      for p in parts]}


@app.post("/uploads/multipart/complete")
def multipart_complete(payload: dict,
                       user: User | None = Depends(current_user)):
    """{ticket} → {storage_key, size}. Completes with the parts R2 lists
    (the client sends no ETags): parts 1..n, each exactly its size, else
    409 parts_missing + `missing` (≤ 100). The object must then have
    the announced size and fit the cap, else it is deleted → 413.
    Idempotent: an upload that is already complete answers the same."""
    with _refusals("complete", user):
        return _multipart_complete(payload, user)


def _multipart_complete(payload: dict, user: User | None):
    from backend import storage
    t = _read_ticket(payload, user)
    done = {"storage_key": t["k"], "size": t["s"]}
    parts = _uploaded_parts(t)
    if parts is None:
        if _completed_size(t) == t["s"]:
            return done
        raise ApiRefusal(410, "upload_expired")
    by_number = {p["part_number"]: p for p in parts}
    missing = [n for n in range(1, t["n"] + 1)
               if by_number.get(n, {}).get("size")
               != upl.part_length(t["s"], t["ps"], t["n"], n)]
    if missing:
        raise ApiRefusal(409, "parts_missing", missing=missing[:100])
    try:
        _storage_call("CompleteMultipartUpload", storage.mpu_complete,
                      t["k"], t["id"],
                      [by_number[n] for n in range(1, t["n"] + 1)])
    except ApiRefusal:
        raise
    except Exception:  # NoSuchUpload: a parallel complete won
        if _completed_size(t) == t["s"]:
            return done
        raise ApiRefusal(410, "upload_expired")
    got = _completed_size(t)
    if got is None:
        # Completed, and gone at once: a cancel (multipart_abort) deleted
        # it in between. Not a file that was too big.
        raise ApiRefusal(410, "upload_expired")
    if got != t["s"] or _too_big(got):
        _storage_call("DeleteObject", storage.delete, t["k"])
        raise _file_too_large()
    return done


@app.post("/uploads/multipart/abort", status_code=204)
async def multipart_abort(payload: dict,
                          user: User | None = Depends(current_user)):
    """{ticket} → 204. Idempotent (an upload that is gone is fine). A
    completed upload no job or claim holds goes too: it was given up
    before POST /jobs (cancelled while it waited for "Let's go"), and R2
    would keep it until the lifecycle rule (which still expires a single
    PUT's: it has no ticket). Checked after every abort, also one that
    failed: R2 answers the abort of a completed upload with success (S3:
    NoSuchUpload). A check that fails leaves the object to the lifecycle
    rule and still answers 204. The check and the delete take the key's
    turn like POST /jobs does (_CREATING_KEYS, in this process; a second
    API process needs a turn across processes first): a request
    accepting the upload right now keeps it, one arriving meanwhile
    finds it gone (409 upload_incomplete)."""
    t = await run_in_threadpool(_read_ticket, payload, user)
    failed: ApiRefusal | None = None
    try:
        await run_in_threadpool(_abort_multipart, t)
    except ApiRefusal as e:
        failed = e
    key = t["k"]
    while (busy := _CREATING_KEYS.get(key)) is not None:
        await busy.wait()
    guard = _CREATING_KEYS[key] = asyncio.Event()
    try:
        await run_in_threadpool(_drop_unclaimed_upload, t, user)
    except Exception as e:
        print(f"[upload] abort: completed upload not checked "
              f"({type(e).__name__})", flush=True)
    finally:
        _CREATING_KEYS.pop(key, None)
        guard.set()
    if failed is not None:
        raise failed
    return Response(status_code=204)


@app.post("/uploads/multipart/job")
async def multipart_job(payload: dict,
                        user: User | None = Depends(current_user)):
    """{ticket} → {"id"}: the job POST /jobs made from this upload, or
    404 not_found (no job holds its key, or not the caller's). For "Delete
    all my projects" (web features/settings/deleteAll): a completed upload
    whose POST /jobs answer was lost may have made a job whose id is
    nowhere on the device (an anonymous project's id is its only key).
    The ticket proves the bytes are the caller's (signed, bound to the
    user, its key under the user's upload prefix, as POST /jobs checks),
    so the answer names only a job made from them; an expired ticket too
    (a device whose clock is behind still sends one it thinks valid).
    A POST /jobs accepting this upload right now is waited for, as the
    abort does (the key's turn, _CREATING_KEYS; another process's claim:
    _settled): the answer then names the job it made, or none if it was
    refused. Read-only: the delete is DELETE /jobs/{id}."""
    t = await run_in_threadpool(_read_ticket, payload, user, True)
    key = t["k"]
    while (busy := _CREATING_KEYS.get(key)) is not None:
        await busy.wait()
    job = await _settled(await run_in_threadpool(_made_of, key, user))
    if job is None or (job.owner_id or "") != _uid(user):
        raise ApiRefusal(404, "not_found")
    return {"id": job.id}


def _abort_multipart(t: dict) -> None:
    """AbortMultipartUpload. An upload that isn't open any more is fine:
    S3 answers NoSuchUpload; R2 answers success for a completed one (seen
    live; an aborted one not checked)."""
    from backend import storage
    try:
        _storage_call("AbortMultipartUpload", storage.mpu_abort,
                      t["k"], t["id"])
    except ApiRefusal:
        raise
    except Exception:  # NoSuchUpload
        pass


def _drop_unclaimed_upload(t: dict, user: User | None) -> None:
    """Delete the completed upload of ticket `t` unless a job, or the
    claim of a POST /jobs (_claim_upload), holds its key."""
    from backend import storage
    size = _completed_size(t)
    if size is None or _made_of(t["k"], user) is not None:
        return
    _storage_call("DeleteObject", storage.delete, t["k"])
    print(f"[upload] abort: deleted a completed upload no job holds "
          f"({size / 1e6:.0f} MB)", flush=True)


_TELEMETRY = upl.RateLimit(30, 60.0)
# redo: parts a resume sends again because the re-picked file's bytes
# differ there (web lib/chunkedUpload keepParts). The browser and OS come
# from the request's own User-Agent header, not from the body: no script
# reads them on the device for this (§ 25 TDDDG); a body "ua" of an older
# page is ignored.
_TELEMETRY_FIELDS = ("event", "part", "attempt", "elapsed_ms", "loaded",
                     "redo", "status", "kind")
_TELEMETRY_VALUE = re.compile(r"[\w.:-]{1,40}", re.ASCII)


@app.post("/uploads/telemetry", status_code=204)
async def upload_telemetry(request: Request,
                           user: User | None = Depends(current_user)):
    """{ticket?, event, part?, attempt?, elapsed_ms?, loaded?} → 204:
    one "[upload] …" log line per call (the user id, never the ticket;
    ua= is the request's User-Agent header) — retries and failures of
    browser uploads, which can't be diagnosed otherwise (iOS). Body
    ≤ 2 KB, ≤ 30 per minute per user."""
    raw = await request.body()
    if len(raw) > 2048:
        raise ApiRefusal(413, "request_too_large")
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        raise ApiRefusal(400, "invalid_json")
    if not isinstance(body, dict) or not isinstance(body.get("event"), str):
        raise ApiRefusal(400, "event_required")
    who = _uid(user) or limits.network(_client_ip(request)) or "-"
    if not _TELEMETRY.allow(who):
        raise ApiRefusal(429, "too_many_requests")
    fields = []
    for k in _TELEMETRY_FIELDS:
        v = body.get(k)
        if isinstance(v, bool) or not isinstance(v, (str, int, float)):
            continue
        # a code or a number (what the web client sends), else "?": the
        # line holds nothing else whatever a client sends
        text = str(v)
        fields.append(f"{k}={text if _TELEMETRY_VALUE.fullmatch(text) else '?'}")
    ua = request.headers.get("user-agent", "")
    ua = ua.replace("\n", " ").replace("\r", " ")[:200]
    if ua:
        fields.append(f"ua={ua!r}")
    key = ""
    if body.get("ticket"):
        try:
            key = upl.read_ticket(_ticket_secret(), body["ticket"], _uid(user),
                                  now=0)["k"].rsplit("/", 1)[-1]
        except upl.TicketError:
            key = "?"
    print(f"[upload] user={_uid(user) or '-'} "
          + (f"obj={key} " if key else "") + " ".join(fields), flush=True)
    return Response(status_code=204)


@app.post("/uploads/presign")
def presign_upload_endpoint(
    payload: dict,
    request: Request,
    user: User | None = Depends(current_user),
):
    """Return a presigned URL for direct-to-R2 upload.

    Client PUTs the video body straight to R2 (bypasses Railway edge
    for multi-GB files), then calls POST /jobs with the returned
    storage_key. Falls back with 503 if R2 isn't configured.

    With accounts on, keys are namespaced `uploads/<user id>/…` (POST
    /jobs only accepts the caller's own). First the access gate (401
    without a sign-in, 403 no_access: backend/access.py) and, with the
    minutes enforced, the paywall: no plan / no minutes left (402) —
    UX only, the binding check is at POST /jobs. An optional `duration`
    (seconds, as the browser reads it) is compared with the minutes
    left; optional `width`, `height` (pixels) and `fps` (the average
    frame rate), as the browser reads them, tell the length cap of a
    light source (backend/length_cap.py) — without them the heavy cap
    applies — and a picture larger than what is taken.

    Before any bytes are sent it also refuses what POST /jobs would:
    an empty file (400 empty_file: `size` 0), `size` (bytes) /
    `duration` over the caps (413 file_too_large + max_gb /
    video_too_long + max_minutes: the cap that applied), a picture over
    the largest one (413 picture_too_large), the cost gate
    (the daily spend cap: 503 beta_full_today + Retry-After; with the
    per-account guard on also 429 usage_limit), too many jobs of this user
    in flight (429 too_many_active_jobs), a full queue (503 server_busy
    + Retry-After) and too little disk for `size` (507). The 503 of a
    deployment without R2 has a different detail (not "server_busy").
    Then a URL only with `size` (400 size_required; it is signed into
    the URL) and within the hourly upload starts of this caller (429
    too_many_uploads + Retry-After, as a multipart init).
    """
    with _refusals("presign", user, payload.get("size"),
                   payload.get("duration")):
        return _presign_upload(payload, user, request)


def _presign_upload(payload: dict, user: User | None,
                    request: Request | None = None):
    from backend.storage import r2_available, presign_upload
    # Access and paywall first, also without R2: the frontend falls back
    # to the legacy upload on 503, which would send the whole file before
    # POST /jobs could say "no access" / "no plan".
    duration = _to_float(payload.get("duration") or 0)
    access.upload_soft_check(user, duration)
    size = _to_float(payload.get("size") or 0)
    # A file of 0 bytes (no size at all: size_required below).
    if payload.get("size") is not None and size <= 0:
        raise _empty_file()
    # One PUT: R2 refuses more than 5 GiB, so this cap is never above 5 GB.
    if _too_big(size, single_put=True):
        raise _file_too_large(single_put=True)
    picture = _client_picture(payload)
    if (too_large := _picture_too_large(picture)) is not None:
        raise too_large
    light = length_cap.is_light(picture)
    if _too_long(duration, light):
        raise _video_too_long(light)
    _cost_gate(user)
    exempt = access.limits_exempt(user)
    if taskq.enabled():
        _queue_soft_check(user)
        if size > 0:
            _queue_disk_check(size, duration or None)
    else:
        _INFLIGHT.check(user, exempt=exempt)
        if size > 0:
            _INFLIGHT.reserve_disk(None, size, seconds=duration or None)
    if not r2_available():
        raise _no_direct_upload()
    # A URL only with the size, signed into it (R2 refuses another
    # length): without, it took any file up to 5 GiB — also one never
    # followed by a job, parked in the bucket until its lifecycle rule.
    if size <= 0:
        raise ApiRefusal(400, "size_required")
    # An upload start like a multipart init (the same hourly limit).
    counted = (_check_init_rate(user, request, exempt=exempt)
               if request is not None else None)
    filename = str(payload.get("filename") or "upload.mp4").strip()
    content_type = str(
        payload.get("content_type") or "video/mp4"
    ).strip() or "video/mp4"
    try:
        info = presign_upload(filename=filename, content_type=content_type,
                              prefix=auth.upload_prefix(user),
                              size=int(size))
    except Exception as e:
        if counted is not None:
            _INIT_RATE.refund(counted)
        raise HTTPException(500, f"presign failed: {e}") from e
    return info


# POST /jobs requests in progress, per storage key (one at a time; an
# abort deleting the completed upload takes its turn too).
_CREATING_KEYS: dict[str, asyncio.Event] = {}


@app.post("/jobs")
async def create_job(
    request: Request,
    file: UploadFile = File(None),
    settings: str = Form("{}"),
    storage_key: str = Form(None),
    filename: str = Form(None),
    preset_id: str = Form(None),
    preset_label: str = Form(None),
    duration: str = Form(None),
    user: User | None = Depends(current_user),
):
    """Upload + start analyze. Two paths:

    1) Small files (< ~100MB): multipart 'file' upload directly through
       Railway. Legacy path — works for everything that fits under the
       edge-router body limit.

    2) Everything else: the client uploads straight to R2
       (/uploads/multipart/*, or the single PUT of /uploads/presign),
       then calls this endpoint with `storage_key`. It answers in about a
       second whatever the size: HEAD, a header-only duration probe over
       a presigned URL (the client's `duration` form field when the
       header has none), the charge — the analysis worker downloads the
       file (409 upload_incomplete when the object isn't there).
       Idempotent on the key: repeating the call (the client gave up
       waiting, the answer got lost) returns the job the first call
       created — 200, same body — instead of a second job and charge.

    `filename`, `preset_id`, `preset_label` are stored for the Library.
    First the access gate (backend/access.py: 401 without a sign-in, 403
    no_access; the upload is deleted). With the minutes metered (the
    gate not off, or billing on) the upload's length is probed and
    charged against the caller's minutes here, once (enforced: 403
    no_access / 402 subscription_required with billing on /
    quota_exceeded; 400 unreadable_video for a body upload without a
    readable length). An R2 upload whose length neither its
    header nor the client knows (streamed WebM) is accepted; the
    analysis worker measures its copy first and refuses it there
    (error video_too_long / picture_too_large / quota_exceeded /
    unreadable_video, the upload deleted, nothing charged) or charges it
    then. Every analysis stops at the length cap of its class
    (settings._max_seconds:
    CLEO_MAX_MINUTES, or CLEO_MAX_MINUTES_LIGHT for a source the probe
    found light — backend/length_cap.py).

    Refusals (see presign): 400 empty_file, 413 file_too_large /
    video_too_long / picture_too_large, 400 no_audio (the probe read the
    streams and none is audio — before any charge), 400 unreadable_video
    (the probe says for certain the file is no video at all),
    503 beta_full_today (the daily
    spend cap, or the breaker) + Retry-After, 429 usage_limit (the
    per-account cost guard) + Retry-After, 429 too_many_active_jobs,
    503 server_busy + Retry-After, 507 server_storage_full; a form
    upload also counts as an upload start (429 too_many_uploads, as
    presign). The upload is thrown away only when retrying can't help
    (401 / 403 of the access gate, 402, 400, 413). When the
    analysis has to wait for a slot the job comes back as status
    "processing", message "queued" with its queue_position.
    """
    # The upload's size / length as far as known, for upload_refused.
    ctx: dict[str, Any] = {"seconds": _to_float(duration or 0) or None}
    try:
        return await _create_job(file, settings, storage_key, filename,
                                 preset_id, preset_label, duration, user, ctx,
                                 request)
    except (ApiRefusal, HTTPException) as e:
        await run_in_threadpool(_record_refusal, "jobs", e, user,
                                ctx.get("size"), ctx.get("seconds"))
        raise


def _created_answer(job: Job) -> JSONResponse:
    """POST /jobs for an upload that is a project already: the first
    answer, as the project is now."""
    return JSONResponse({"job_id": job.id, **job.to_dict()})


async def _create_job(file: UploadFile | None, settings: str,
                      storage_key: str | None, filename: str | None,
                      preset_id: str | None, preset_label: str | None,
                      duration: str | None, user: User | None,
                      ctx: dict[str, Any],
                      request: Request | None = None) -> dict | Response:
    try:
        parsed = json.loads(settings)
    except json.JSONDecodeError:
        raise HTTPException(400, "settings must be valid JSON")
    if not isinstance(parsed, dict):
        raise HTTPException(400, "settings must be a JSON object")
    parsed = _clean_settings(parsed, user, admin_token=(
        request is not None and auth.admin_request(request)))

    if not storage_key:
        if file is None:
            raise HTTPException(
                400, "Either 'file' (multipart) or 'storage_key' (R2) required."
            )
        return await _accept_upload(parsed, file, None, filename, preset_id,
                                    preset_label, user, ctx=ctx,
                                    request=request)
    client_duration = _to_float(duration or 0) or None

    # Only keys we handed this caller out (presign) — any other key
    # would be downloaded AND deleted after analysis.
    if (not storage_key.startswith(auth.upload_prefix(user))
            or ".." in storage_key):
        raise HTTPException(403, "storage_key not yours")
    while (busy := _CREATING_KEYS.get(storage_key)) is not None:
        await busy.wait()
    claim = _CREATING_KEYS[storage_key] = asyncio.Event()
    try:
        # A request in another process may still be accepting it.
        existing = await _settled(
            await run_in_threadpool(_made_of, storage_key, user))
        if existing is not None:
            if (user is not None and not user.is_service
                    and existing.owner_id not in (None, user.id)):
                raise HTTPException(403, "storage_key not yours")
            return await run_in_threadpool(_created_answer, existing)
        return await _accept_upload(parsed, None, storage_key, filename,
                                    preset_id, preset_label, user,
                                    client_duration, ctx=ctx)
    finally:
        _CREATING_KEYS.pop(storage_key, None)
        claim.set()


def _upload_size(file: UploadFile) -> int | None:
    size = getattr(file, "size", None)
    if size is not None:
        return int(size)
    try:
        pos = file.file.tell()
        file.file.seek(0, os.SEEK_END)
        size = file.file.tell()
        file.file.seek(pos)
        return size
    except (AttributeError, OSError, ValueError):
        return None


def _copy_upload(file: UploadFile, dest: str) -> None:
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)


async def _claim_upload(
    parsed: dict,
    file: UploadFile | None,
    input_path: str,
    storage_key: str | None,
    filename: str | None,
    preset_id: str | None,
    preset_label: str | None,
    user: User | None,
    job_id: str | None = None,
    source_key: str | None = None,
    media_store: str | None = None,
    seconds: float | None = None,
) -> Job | dict:
    """Insert this upload's job row as a claim (see _settled). Returns the
    claimed Job — or, when another request holds the storage key, that
    request's answer once it settled: its job (200, like a retry). If
    that request dropped its claim (refused), claim the key again.
    `seconds`: the upload's length as POST /jobs knows it (the header
    probe's, else the browser's reading; the packet scan of a body): the
    job's duration while it is analysed (the time left of the analysis
    is reckoned from it), until the analysis stores its own measure."""
    job_id = job_id or new_job_id()
    duration = (float(seconds) if isinstance(seconds, (int, float))
                and math.isfinite(seconds) and seconds > 0 else 0.0)
    for _ in range(5):
        try:
            return await run_in_threadpool(functools.partial(
                store.create,
                input_path=input_path,
                settings={**parsed, "_accepting": True},
                job_id=job_id,
                idempotency_key=storage_key,
                source_key=source_key,
                media_store=media_store,
                owner_id=user.id if user else None,
                plan=DEFAULT_PLAN,
                filename=_short(filename or (file.filename if file else None),
                                255),
                preset_id=_short(preset_id, 100),
                preset_label=_short(preset_label, 200),
                duration=duration,
            ))
        except DuplicateKey as dup:
            # Another request (another process: the in-process
            # _CREATING_KEYS guard can't see it) holds this upload.
            other = (await run_in_threadpool(store.get, dup.job_id)
                     if dup.job_id else None)
            other = await _settled(other)
            if other is None:
                continue  # it was refused and let go of the key
            if (user is not None and not user.is_service
                    and other.owner_id not in (None, user.id)):
                raise HTTPException(409, "upload_already_used")
            return {"job_id": other.id, **other.to_dict()}
    raise HTTPException(409, "upload_already_used")


def _upload_access(user: User | None, enforce: bool) -> bool:
    """POST /jobs, before anything of the upload is read: may `user`
    start its paid work (access.check: the gate's 401 / 403), and — its
    minutes enforced — does something grant it (else
    access.no_access_error(): 402 subscription_required with billing on,
    as before)? Raises the refusal; returns whether the per-account
    limits exempt the caller (access.limits_exempt: the owner). Blocking
    (identity, entitlement): run_in_threadpool."""
    access.check(user, "upload")
    if enforce and not access.entitled(user):
        raise access.no_access_error(user)
    return access.limits_exempt(user)


async def _accept_upload(
    parsed: dict,
    file: UploadFile | None,
    storage_key: str | None,
    filename: str | None,
    preset_id: str | None,
    preset_label: str | None,
    user: User | None,
    client_duration: float | None = None,
    ctx: dict[str, Any] | None = None,
    request: Request | None = None,
) -> dict:
    """POST /jobs after the settings / key checks: admission, caps,
    duration, charge, job row, analysis thread. `ctx` gets the upload's
    size and length as they become known (for upload_refused).

    storage_key (the browser uploaded to R2): nothing is downloaded here
    — HEAD for the size, the length from the container header over a
    presigned URL (ffprobe, no packet scan), or the client's `duration`
    when the header has none; the analysis worker fetches the object.
    Legacy body (`file`, ≤ 100 MB): probed locally; with media in R2 it
    is stored as jobs/{id}/source{ext} and nothing stays here, otherwise
    it stays in the work root (input_path) for the worker. It counts as
    an upload start of the caller (_check_init_rate, with `request`)."""
    # Metered: the upload's minutes count (the usage ledger); enforced:
    # binding (refused without access or minutes) — the access gate or
    # billing (backend/access.py).
    bills = await run_in_threadpool(access.metered, user)
    enforce = await run_in_threadpool(access.enforced, user)
    try:
        exempt = await run_in_threadpool(_upload_access, user, enforce)
    except (ApiRefusal, HTTPException) as e:
        # No access: retrying can't help — the upload goes too. (503: who
        # it is isn't known yet; the upload is kept for a retry.)
        if getattr(e, "status_code", None) != 503:
            await run_in_threadpool(_discard_upload, None, storage_key)
        raise

    ctx = {} if ctx is None else ctx
    refusal: str | None = None
    input_path: str | None = None
    # Our own copy of a legacy body in the media store: dropped on any
    # refusal or failure (nobody can retry with it).
    own_key: str | None = None
    job_id = new_job_id()
    job = None
    # The form upload's count of the hourly upload starts (given back
    # when we fail it, not when it is refused).
    counted: str | None = None
    # 503 / 429 before anything moves; the upload is kept for a retry.
    await run_in_threadpool(_cost_gate, user)
    queue = taskq.enabled()
    token: str | None = None
    if queue:
        await run_in_threadpool(_queue_soft_check, user)
    else:
        token = _INFLIGHT.admit(user, exempt=exempt)
    # Nothing between admit and this try: its finally releases the token.
    try:
        if storage_key:
            try:
                size = await run_in_threadpool(media.size, storage_key)
            except Exception as e:
                print(f"[jobs] HEAD {storage_key} failed: {e}", flush=True)
                raise ApiRefusal(503, "storage_unavailable",
                                 headers={"Retry-After": "10"})
            if size is None:
                raise ApiRefusal(409, "upload_incomplete")
            ctx["size"] = size
            if size <= 0:
                await run_in_threadpool(_discard_upload, None, storage_key)
                raise _empty_file()
            if _too_big(size):
                await run_in_threadpool(_discard_upload, None, storage_key)
                raise _file_too_large()
            probed = await _probe_upload(storage_key)
            seconds, has_audio, has_video = probed
            picture = _picture(probed)
            unreadable = (bool(getattr(probed, "unreadable", False))
                          and _refuse_unreadable())
            # The header probe read nothing at all (the worker's own
            # failure then isn't retried as ours, worker._ingest_failure).
            unprobed = seconds is None and has_audio is None and has_video is None
            if seconds is None and client_duration:
                seconds = client_duration
            if seconds:
                ctx["seconds"] = seconds
            # The analysis downloads + normalizes it in its workspace:
            # sized by its length when known (_disk_need), so after the
            # header probe; the upload stays for a retry on 507.
            disk_seconds = seconds
            disk = dict(seconds=seconds,
                        smartcam=pipeline.smartcam_plan(parsed)[0])
            if queue:
                await run_in_threadpool(functools.partial(
                    _queue_disk_check, size, **disk))
            else:
                await run_in_threadpool(functools.partial(
                    _INFLIGHT.reserve_disk, token, size, None, **disk))
        else:
            size = _upload_size(file)
            ctx["size"] = size
            if size == 0:
                raise _empty_file()
            if _too_big(size):
                raise _file_too_large()
            # An upload start like a multipart init or a presigned PUT
            # (the same hourly limit per caller).
            counted = (_check_init_rate(user, request, exempt=exempt)
                       if request is not None else None)
            r2_media = media.is_r2()
            job_input_dir = (_TMP_ROOT if r2_media else _WORK_ROOT) / "uploads"
            job_input_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                delete=False, suffix=upl.upload_ext(file.filename),
                dir=str(job_input_dir)
            ) as f:
                input_path = f.name
            # Refuse early instead of failing halfway through
            # normalization when the disk is (nearly) full.
            if queue:
                await run_in_threadpool(_queue_disk_check, size or 0)
            else:
                await run_in_threadpool(_INFLIGHT.reserve_disk, token,
                                        size or 0, input_path)
            await run_in_threadpool(_copy_upload, file, input_path)
            seconds = await run_in_threadpool(_probe_duration, input_path)
            disk_seconds = seconds  # measured (packet scan): the cut too
            streams = await run_in_threadpool(_probe_streams, input_path)
            has_audio, has_video = streams
            picture = _picture(streams)
            # The legacy body keeps its answer (accepted, the analysis
            # tells): the certain refusal is the header probe's, for an
            # upload in R2 (the web app's path).
            unreadable = False
            unprobed = seconds is None and has_audio is None and has_video is None

        if unreadable:
            # The header probe says for certain the object is no audio /
            # video file at all (_probe_remote): refused before the
            # claim, the upload goes — not 3 minutes of "processing" and
            # two retries before the same answer.
            await run_in_threadpool(_discard_upload, input_path, storage_key)
            input_path = None
            raise ApiRefusal(400, "unreadable_video")
        if (too_large := _picture_too_large(picture)) is not None:
            await run_in_threadpool(_discard_upload, input_path, storage_key)
            input_path = None
            raise too_large
        # The length cap of the upload's class, from what the probe read
        # of its picture (unknown: heavy) — kept with the job for every
        # later check (the analysis' length gate, _max_seconds). A header
        # probe that read nothing at all (a timeout, a network fault)
        # leaves it open while the classes' caps differ: the analysis
        # reads it from its copy (_length_gate), and until then the looser
        # cap holds — never refused, and deleted, for a picture nobody
        # read (backend/length_cap.py UNDECIDED_KEY).
        light = length_cap.is_light(picture)
        undecided = (unprobed and bool(storage_key) and not light
                     and length_cap.classes_differ())
        if light:
            parsed[length_cap.LIGHT_KEY] = True
        elif undecided:
            parsed[length_cap.UNDECIDED_KEY] = True
        if (_too_long(seconds, True) and _too_long(seconds, False)
                if undecided else _too_long(seconds, light)):
            await run_in_threadpool(_discard_upload, input_path, storage_key)
            input_path = None
            raise _video_too_long(light)
        # Content the analysis can't use, refused before the claim and the
        # charge — 0 minutes, and the upload goes (a retry can't help):
        # an audio file (no_video), a video without a sound track
        # (nothing to transcribe: no_audio), a clip too short to cut.
        content_refusal: ApiRefusal | None = None
        if has_video is False:
            content_refusal = ApiRefusal(400, "no_video")
        elif has_audio is False:
            content_refusal = ApiRefusal(400, "no_audio")
        elif _too_short(seconds):
            content_refusal = ApiRefusal(
                400, "video_too_short", min_seconds=_plain(_min_seconds()))
        if content_refusal is not None:
            await run_in_threadpool(_discard_upload, input_path, storage_key)
            input_path = None
            raise content_refusal

        plan = DEFAULT_PLAN
        # Charged in the analysis worker instead of here (see
        # _length_gate): "enforce" / "record" (billing not enforced).
        deferred: str | None = None
        if seconds is None and storage_key:
            # Neither the container header (streamed / fragmented WebM)
            # nor the browser knows the length. Accepted: the worker
            # measures its local copy (packet scan) before anything is
            # transcribed, refuses it there when it is too long (or,
            # billed, over the minutes left) and charges then.
            parsed["_measure_length"] = True
            if bills:
                deferred = "enforce" if enforce else "record"
                parsed["_charge"] = deferred
        elif bills and seconds is None:
            # A body upload was packet-scanned already: really unreadable.
            if enforce:
                await run_in_threadpool(_discard_upload, input_path,
                                        storage_key)
                input_path = None
                raise HTTPException(400, "unreadable_video")
            seconds = 0.0  # not enforced: the true-up after analysis fixes it

        source_key = storage_key
        # The job's store is recorded with its first own key (here, or
        # the analysis' mezz; media.store_of until then).
        media_store: str | None = None
        if not storage_key and media.is_r2():
            # The body goes to the media store; nothing stays on this box.
            own_key = (media.job_prefix(job_id) + "source"
                       + upl.upload_ext(file.filename or filename))
            try:
                await run_in_threadpool(functools.partial(
                    media.put_file, input_path, own_key, store="r2",
                    content_type=upl.upload_content_type(file.content_type)))
            except Exception as e:
                print(f"[jobs] storing the upload failed: {e}", flush=True)
                raise ApiRefusal(503, "storage_unavailable",
                                 headers={"Retry-After": "10"})
            await run_in_threadpool(_remove_upload, input_path)
            input_path = None
            source_key = own_key
            media_store = "r2"

        # Claim first, charge second (see _settled / _abandon_claim): a
        # parallel request for this upload in another process waits for
        # this one instead of charging — or being refused — on its own.
        claimed = await _claim_upload(parsed, file, input_path, storage_key,
                                      filename, preset_id, preset_label,
                                      user, job_id=job_id,
                                      source_key=source_key,
                                      media_store=media_store,
                                      seconds=seconds)
        if isinstance(claimed, dict):  # another request's job: a retry
            await run_in_threadpool(_remove_upload, input_path)
            input_path = None
            return claimed
        charged = False
        try:
            if bills and deferred is None:
                # Quota check + ledger insert are atomic inside charge()
                # (one transaction under the user's lock — across
                # processes with Postgres), so two uploads of one user
                # can't both spend the last minutes.
                try:
                    ent = await run_in_threadpool(functools.partial(
                        accounts.charge, job_id, user.id, seconds,
                        email=user.email, enforce=enforce))
                except accounts.SubscriptionRequired:
                    raise access.no_access_error(user)
                except accounts.QuotaExceeded as e:
                    raise _quota_error(
                        "quota_exceeded",
                        remaining_seconds=round(e.remaining_seconds),
                        needed_seconds=round(e.needed_seconds),
                        **errors.resets_at_param(
                            getattr(e, "resets_at", None)))
                charged = True
                if ent is not None:
                    # fixed per job: a downgrade never shortens retention
                    plan = access.job_plan(ent)
                if enforce:
                    # The charge trusts the container's duration header
                    # (or the client's reading), which the uploader
                    # controls: analyse no more than was charged (+ the
                    # true-up tolerance), or a file claiming 1 s would be
                    # transcribed in full, however long it really is.
                    task_worker.limit_to_length(parsed, seconds)
            if disk_seconds:
                # Billed or not: the disk was reserved for this length
                # (_disk_need), the uploader's claim — the analysis
                # (mezz, proxy, transcript) stops there.
                task_worker.limit_to_length(parsed, disk_seconds)
            # Never more than the cap of its class, billed or not: the
            # length this was accepted with may be the uploader's claim.
            _cap_settings(parsed)
            # Accepted: the claim becomes the job.
            if queue:
                # ... with its ingest task, after the binding admission
                # checks, in one transaction (the task queue).
                outcome = await run_in_threadpool(functools.partial(
                    _queue_admit, job_id, user, parsed, plan, seconds, size,
                    source_key, unprobed=unprobed))
                if outcome == "too_many_active_jobs":
                    refusal = outcome
                    raise ApiRefusal(429, outcome)
                if outcome == "server_busy":
                    refusal = outcome
                    raise _server_busy()
                if outcome != "ok":
                    raise RuntimeError(f"job {job_id} vanished while its "
                                       "upload was being accepted")
            elif not await run_in_threadpool(functools.partial(
                    store.update_if, job_id, "pending", settings=parsed,
                    plan=plan)):
                raise RuntimeError(f"job {job_id} vanished while its upload "
                                   "was being accepted")
        except HTTPException:
            # Refused (402, 403 no_access): retrying can't help — the
            # upload goes too.
            await run_in_threadpool(_abandon_claim, job_id, input_path,
                                    source_key, None)
            input_path = own_key = None
            raise
        except BaseException:
            # Failed: minutes back; the client's R2 object stays for a
            # retry (our own copy of a body doesn't).
            await run_in_threadpool(_abandon_claim, job_id, input_path,
                                    own_key, (refusal or "create_failed")
                                    if charged else None)
            input_path = own_key = None
            raise
        claimed.settings, claimed.plan = parsed, plan
        job = claimed
        if queue:
            # The leader dispatches it (woken by the enqueue); answer
            # with its place in line when it has to wait.
            task = await run_in_threadpool(_tasks().active_task, job.id,
                                           "ingest")
            pos = await run_in_threadpool(
                _queue_position_now, task.id if task else None, "ingest")
            job = await run_in_threadpool(store.get, job.id) or job
            out = job.to_dict()
            if pos is not None:
                out["queue_position"] = pos
            return {"job_id": job.id, **out}
        thread = threading.Thread(target=_run_analyze, args=(job.id,),
                                  daemon=True)
        # The place in line is taken right here (no await in between), so
        # concurrent uploads get distinct, real positions; the worker's
        # acquire() takes it over.
        pos = _ANALYZE_SLOTS.enqueue(job.id, thread)
        try:
            thread.start()
        except BaseException:
            _ANALYZE_SLOTS.cancel(job.id)
            raise
        _INFLIGHT.attach(token, job.id, thread)
        if pos is not None:
            # Answer with the place in line right away — unless the
            # worker already wrote its own state (the row isn't 'pending'
            # any more); it keeps the position current while it waits.
            await run_in_threadpool(functools.partial(
                store.update_if, job.id, "pending", status="processing",
                **errors.stage("queued"), queue_position=pos))
            job = await run_in_threadpool(store.get, job.id) or job
        return {"job_id": job.id, **job.to_dict()}
    except BaseException as e:
        if job is None:
            # Refused or failed before the job existed: nothing will
            # ever read the local copy or our copy of the body (the
            # client's R2 object stays unless discarded above — the
            # client may retry with its key).
            if input_path is not None:
                _remove_upload(input_path)
            if own_key is not None:
                _gc_later([own_key], store_="r2")
            status = (getattr(e, "status", None)
                      or getattr(e, "status_code", None))
            if counted is not None and not (isinstance(status, int)
                                            and status < 500):
                # Ours (storage, a full queue, a bug), not the upload's:
                # the caller's next try isn't one more upload start.
                _INIT_RATE.refund(counted)
        raise
    finally:
        if token is not None:
            _INFLIGHT.release(token)


# The duration probe (ffprobe over a presigned URL, header only) runs in
# a pool of its own, never in the default threadpool: a slow storage
# answer can't starve the API's other requests.
_PROBE_POOL = ThreadPoolExecutor(
    max_workers=max(1, _env_int("CLEO_PROBE_WORKERS", 4)),
    thread_name_prefix="probe")


def _audio_verdict(streams: Any) -> bool | None:
    """From ffprobe's stream list: True = there is a sound track, False =
    streams were read and none is audio (a screen recording without a
    mic, a video exported without sound), None = unknown (nothing could
    be read) — only a clear False refuses an upload (no_audio)."""
    if not isinstance(streams, list) or not streams:
        return None
    kinds = {s.get("codec_type") for s in streams if isinstance(s, dict)}
    return "audio" in kinds


def _video_verdict(streams: Any) -> bool | None:
    """From ffprobe's stream list: True = there is a picture, False =
    streams were read and none is video (an audio file; its cover art —
    an attached picture — doesn't count), None = unknown. Only a clear
    False refuses an upload (no_video)."""
    if not isinstance(streams, list) or not streams:
        return None
    for s in streams:
        if not isinstance(s, dict) or s.get("codec_type") != "video":
            continue
        disp = s.get("disposition") if isinstance(s.get("disposition"), dict) else {}
        if not disp.get("attached_pic"):
            return True
    return False


# One ffprobe run tells length, sound and picture — and the size and
# frame rates the length cap's class is read from (backend/length_cap.py).
_PROBE_ENTRIES = (f"stream={length_cap.STREAM_FIELDS}"
                  f":stream_disposition={length_cap.DISPOSITION_FIELDS}")


class _Streams(tuple):
    """A probe's plain tuple, as it always was, plus `picture`: what it
    read of the video's size and frame rate (length_cap.Picture; None
    when it read none — the length cap of a heavy source applies)."""

    picture: length_cap.Picture | None

    def __new__(cls, values: tuple,
                picture: length_cap.Picture | None = None) -> "_Streams":
        obj = super().__new__(cls, values)
        obj.picture = picture
        return obj


def _probe_streams(path: str) -> tuple[bool | None, bool | None]:
    """(has a sound track, has a picture) of a local upload
    (_audio_verdict, _video_verdict); `.picture` (_Streams) its size and
    frame rate."""
    from src.ffmpeg_utils import (get_ffprobe_path, is_sound_format,
                                  other_format, upload_input)
    nothing = _Streams((None, None))
    try:
        r = _run_small(
            [get_ffprobe_path(), "-v", "error", "-show_entries",
             _PROBE_ENTRIES, "-of", "json", *upload_input(path)], timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return nothing
    if is_sound_format(other_format(r.stderr)):
        return _Streams((True, False))
    streams = length_cap.streams_of(r)
    if streams is None:
        return nothing
    return _Streams((_audio_verdict(streams), _video_verdict(streams)),
                    picture=length_cap.picture_of(streams))


class _Probed(_Streams):
    """_probe_remote's answer — the plain (length, sound, picture) tuple
    it always was — plus `unreadable`: ffprobe said for certain that the
    object is no audio or video file at all (_no_media); POST /jobs
    then refuses it with 400 unreadable_video before a job exists — and
    `picture` (_Streams)."""

    unreadable: bool

    def __new__(cls, values: tuple, unreadable: bool = False,
                picture: length_cap.Picture | None = None) -> "_Probed":
        obj = super().__new__(cls, values, picture)
        obj.unreadable = unreadable
        return obj


def _picture(probed: Any) -> length_cap.Picture | None:
    """`.picture` of a probe's answer (a plain tuple — a stand-in — has
    none: unknown)."""
    pic = getattr(probed, "picture", None)
    return pic if isinstance(pic, length_cap.Picture) else None


# ffprobe's own line when opening the input fails with AVERROR_INVALIDDATA.
_INVALID_DATA = ": Invalid data found when processing input"


def _refuse_unreadable() -> bool:
    """CLEO_REFUSE_UNREADABLE_UPLOADS (default on): POST /jobs refuses an
    upload in R2 that the header probe proves is no audio or video file
    (_no_media). Off ("0") only for the e2e stub, whose suites upload
    random bytes as stand-ins for videos (its analysis never reads them)."""
    return os.environ.get("CLEO_REFUSE_UNREADABLE_UPLOADS", "1").strip() != "0"


def _no_media(stderr: str | None) -> bool:
    """Is a failed header probe over a presigned URL (-v error) proof that
    the object is no video file at all? Only when ffprobe's whole answer
    is that one line: no container format matched the object's first
    bytes — or the two lines that say it is a file of another kind (a
    song, a photo, a text: src/ffmpeg_utils.py other_format). Those bytes
    come in order from offset 0, and a network fault there says so in a
    line of its own ("Server returned …", "Stream ends prematurely …",
    "Connection timed out", "End of file"). What a demuxer says is never
    taken for proof: "moov atom not found" is also what a valid MP4 with
    its moov atom at the end gives when the ranged GET for the moov fails
    (500, 403, a dropped connection — measured with ffprobe against a
    server failing those GETs). Such a file goes on to the analysis,
    which tells."""
    from src.ffmpeg_utils import other_format
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    if other_format(stderr):
        return len(lines) == 2
    return (len(lines) == 1 and not lines[0].startswith("[")
            and lines[0].endswith(_INVALID_DATA))


def _probe_audio(path: str) -> bool | None:
    """Does a local upload have a sound track? (_audio_verdict)"""
    return _probe_streams(path)[0]


def _probe_remote(url: str) -> tuple[float | None, bool | None, bool | None]:
    """(length, has a sound track, has a picture) of a remote file from
    its container header, in one ffprobe run: a few ranged GETs (moov at
    the end of an MP4 included), no packet scan — that would read the
    whole object. The length is None if the header doesn't say (streamed
    WebM), the verdicts as _audio_verdict / _video_verdict; all None if
    nothing can be read within 20 s — and `.unreadable` (_Probed) when
    ffprobe said twice in a row that no video format matches the data
    (_no_media): a one-off fault can't refuse a good video. A file of
    sound alone, said as surely, has a sound track and no picture.
    `.picture`: the video's size and frame rate (length_cap.picture_of;
    None when unknown), from the same run."""
    from src.ffmpeg_utils import (get_ffprobe_path, is_sound_format,
                                  other_format, upload_input)
    nothing = _Probed((None, None, None))
    for attempt in (1, 2):
        try:
            r = _run_small(
                [get_ffprobe_path(), "-v", "error", "-rw_timeout", "15000000",
                 "-show_entries", f"format=duration:{_PROBE_ENTRIES}",
                 "-of", "json", *upload_input(url)], timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return nothing
        streams = length_cap.streams_of(r)
        if r.returncode == 0:
            break
        if streams is not None:     # a picture too large to decode
            return _Probed((None, None, True),
                           picture=length_cap.picture_of(streams))
        if not _no_media(r.stderr):
            return nothing
        if attempt == 2:
            if is_sound_format(other_format(r.stderr)):
                return _Probed((None, True, False))
            return _Probed((None, None, None), unreadable=True)
    try:
        data = json.loads(r.stdout or "{}")
    except ValueError:
        return nothing
    if not isinstance(data, dict):
        return nothing
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    dur = _to_float(str(fmt.get("duration") or 0))
    return _Probed(((dur if dur > 0 else None), _audio_verdict(streams),
                    _video_verdict(streams)),
                   picture=length_cap.picture_of(streams))


async def _probe_upload(key: str
                        ) -> tuple[float | None, bool | None, bool | None]:
    """_probe_remote of an upload in R2 (over a presigned GET)."""
    try:
        url = media.presign_get(key)
    except Exception as e:
        print(f"[jobs] presign for the probe of {key} failed: {e}", flush=True)
        return None, None, None
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_PROBE_POOL, _probe_remote, url)


def _is_admin(user: User | None) -> bool:
    """The caller may see a job's raw error text (Job.to_dict): the
    service user (X-Admin-Token, backend/auth.py)."""
    return user is not None and user.is_service


# Fields of GET /jobs rows (the Library's server-side list).
_LIST_FIELDS = (
    "id", "status", "message", "progress", "error", "error_code",
    "error_params", "refunded", "stage", "stage_params",
    "filename", "preset_id",
    "preset_label", "created_at", "updated_at", "expires_at", "has_output",
    "outputs", "hook_clips", "social_caption", "social_hashtags", "duration",
    "queue_position",
)


# GET /jobs reads the caller's projects in keyset pages of this many
# (index-backed on Postgres, each query bounded).
_LIST_LIMIT = 200


def _owner_jobs(owner_id: str) -> list[Job]:
    """All jobs of one account (list fields only), page by page — or in
    one call where every page would scan the whole table (SQLite)."""
    if not store.PAGES_BY_INDEX:
        return store.list_by_owner(owner_id, summary=True)
    rows: list[Job] = []
    before: tuple[float, str] | None = None
    while True:
        page = store.list_by_owner(owner_id, limit=_LIST_LIMIT,
                                   before=before, summary=True)
        rows.extend(page)
        if len(page) < _LIST_LIMIT:
            return rows
        before = (page[-1].created_at, page[-1].id)


# GET /jobs?fields=summary (UX12): what a Projects tile shows — no
# outputs or hook clips (the tile's menu asks GET /jobs/{id} for those);
# renders_ok: the export's generation in the menu's download link;
# has_poster: GET /jobs/{id}/poster has the row's picture;
# output_seconds: the cut's length (None: not stored yet — duration);
# analysis_started_at: a running analysis' time left counts from it.
_SUMMARY_FIELDS = (
    "id", "status", "message", "progress", "error_code", "error_params",
    "refunded", "stage", "stage_params", "queue_position", "filename",
    "title", "preset_id", "preset_label", "created_at", "updated_at",
    "expires_at", "has_output", "duration", "renders_ok",
    "has_poster", "output_seconds", "analysis_started_at",
)


# ── Answers that hold a project ──────────────────────────────────────
# A project can be long (an hour has 12 000 words), and there is one
# process for everybody. So a route reads only what it answers with
# (jobs.TRANSCRIPT: all the words and captions of it are left out where
# nobody asked for them), and writes its answer as JSON itself, in its own
# thread (JSONResponse): a dict that a route returns is taken apart value
# by value first, in Python and on the event loop, while everybody waits.
#
# And what one account asks for is answered one after the other (_turn): all
# of it needs the same core, so nobody waits longer for it, and however much
# somebody asks for at once, everybody else's requests go in between.

# Whose turn it is, for as long as somebody has it or waits for it.
_TURNS: WeakValueDictionary[tuple, asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def _turn(user: User | None, job_id: str) -> AsyncIterator[None]:
    """This caller's account's turn. (Whoever waits for it holds no thread.
    By event loop, as its lock is: the server has one, the tests many.)"""
    whose = _whose_reads(user, job_id)
    if not whose:
        yield
        return
    async with _TURNS.setdefault((asyncio.get_running_loop(), whose[0]),
                                 asyncio.Lock()):
        yield


def _in_turn(known: Callable[..., Any]) -> list:
    """For a route that reads projects, or saves one, and waits for nothing
    else. `known`: the dependency that says who asks."""
    async def turn(request: Request, user: User | None = Depends(known)
                   ) -> AsyncIterator[None]:
        async with _turn(user, request.path_params.get("job_id", "")):
            yield
    return [Depends(turn, scope="function")]


_IN_TURN = _in_turn(current_user)


@app.get("/jobs", dependencies=_in_turn(require_user))
def list_jobs(request: Request, fields: str = "",
              user: User = Depends(require_user)):
    """The caller's projects, newest first — all of them: the Projects
    page shows this list as the projects of every device (404
    not_available while accounts are off — the frontend keeps its
    localStorage list then). Beta jobs show up once claimed (POST
    /me/claim, or any /jobs/{id} request).

    `?fields=summary` (UX12): the slim rows of the Projects tiles
    (_SUMMARY_FIELDS), with a weak ETag — send it back as If-None-Match
    and an unchanged list is an empty 304. Without it: the full rows
    (_LIST_FIELDS) as before."""
    out = []
    _may_read(user, "")
    admin = _is_admin(user)
    keys = _SUMMARY_FIELDS if fields == "summary" else _LIST_FIELDS
    if storage_rule() != "off":
        keys += ("edit_until", "keep_until")
    for job in (store.scan() if user.is_service else _owner_jobs(user.id)):
        _count_read(user, "", job.read_bytes)
        d = job.to_dict(admin=admin)
        out.append({k: d.get(k) for k in keys})
    out.sort(key=lambda d: d["created_at"] or d["updated_at"] or 0,
             reverse=True)
    if fields != "summary":
        _add_download_tokens(out, user)
        return JSONResponse(out)
    raw = json.dumps(out, separators=(",", ":")).encode()
    etag = f'W/"{hashlib.sha1(raw).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if _etag_matches(request.headers.get("if-none-match", ""), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json",
                    headers=headers)


# GET /jobs/status: at most this many ids per call.
_STATUS_MAX_IDS = 50


def _as_dict(value: Any) -> dict:
    """A status row's object field (nested JSON text in some rows)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return dict(value) if isinstance(value, dict) else {}


def _as_seconds(value: Any) -> float | None:
    """A status row's seconds (output_seconds): a finite number as a
    float, anything else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _status_rows(ids: list[str], user: User | None) -> dict:
    """Body of GET /jobs/status. Same visibility as GET /jobs/{id}
    (get_owned_job, including claiming beta jobs while
    auth.anon_claims_open()); jobs the caller can't see — or that are
    gone — are listed under "missing"."""
    first = "".join(ids[:1])
    _may_read(user, first)
    rows = store.status_many(ids)
    _count_read(user, first, sum(r["read_bytes"] for r in rows.values()))
    claims_open = auth.anon_claims_open()
    jobs, missing = [], []
    for job_id in ids:
        row = rows.get(job_id)
        if row is not None and user is not None and not user.is_service:
            owner = row["owner_id"]
            if owner is None and claims_open:
                owner = store.claim(job_id, user.id)
            if owner != user.id:
                row = None
        if row is None:
            missing.append(job_id)
            continue
        out = row.get("output_path")
        keys = row.get("output_keys")
        if isinstance(keys, str):  # nested JSON text (Postgres)
            try:
                keys = json.loads(keys)
            except ValueError:
                keys = None
        has_output = (bool(keys.get("primary")) if isinstance(keys, dict)
                      and keys else bool(out) and Path(out).exists())
        code = row.get("error_code")
        params = _as_dict(row.get("error_params"))
        message = row["message"]
        if row["status"] == "error" and not _is_admin(user):
            message = errors.public_text(code, params)
        dates = storage_dates(       # as Job.storage_dates
            plan=row.get("plan"), created_at=row.get("created_at"),
            updated_at=row["updated_at"],
            promised_until=row.get("promised_until"),
            exported_at=((row.get("exported_at") or row["updated_at"] or None)
                         if was_exported(keys, out, row.get("renders_ok"),
                                         row.get("exported_at")) else None),
            running=row["status"] in RUNNING_STATUSES)
        jobs.append({
            "id": job_id,
            "status": row["status"],
            "message": message,
            "progress": row["progress"],
            "queue_position": row["queue_position"],
            # The raw text only for admins (Job.to_dict).
            "error": (row["error"] if _is_admin(user)
                      else errors.public_error(row["error"], code, params)),
            "error_code": code,
            "error_params": params,
            "refunded": row.get("refunded"),
            "stage": row.get("stage"),
            "stage_params": _as_dict(row.get("stage_params")),
            "has_output": has_output,
            "updated_at": row["updated_at"] or None,
            "preview_version": row["preview_version"],
            # UX12: the Projects tile (name, length, lifetime). The length
            # is known while the analysis runs (POST /jobs stored it), so
            # is the analysis' start: its time left counts from there.
            "title": row.get("title"),
            "duration": row.get("duration") or None,
            "analysis_started_at": _as_seconds(row.get("analysis_started_at")),
            "created_at": row.get("created_at") or None,
            "expires_at": dates.expires_at,
            **storage_answer(dates),
            # The export's generation: the tile menu's download link.
            "renders_ok": int(row.get("renders_ok") or 0),
            # The Projects row: GET /jobs/{id}/poster has its picture
            # (told from poster_key, which is never served) ...
            "has_poster": bool(row.get("poster_key")),
            # ... and the length of the cut video (None: not stored yet).
            "output_seconds": _as_seconds(row.get("output_seconds")),
        })
    _add_download_tokens(jobs, user)
    return {"jobs": jobs, "missing": missing}


def _etag_matches(if_none_match: str, etag: str) -> bool:
    """Weak comparison (RFC 9110 §13.1.2)."""
    opaque = etag.removeprefix("W/")
    for tag in if_none_match.split(","):
        tag = tag.strip()
        if tag == "*" or tag.removeprefix("W/") == opaque:
            return True
    return False


@app.get("/jobs/status")
async def jobs_status(request: Request, ids: str = "",
                      user: User | None = Depends(current_user)):
    """Status of several jobs in one request, for the dashboard poll:
    `?ids=a,b,c` (at most 50) → {"jobs": [{id, status, message, progress,
    queue_position, error (its code unless admin), error_code,
    error_params, refunded, stage, stage_params, has_output, updated_at,
    preview_version, title, duration, analysis_started_at, created_at,
    expires_at, renders_ok, has_poster, output_seconds}], "missing": [ids
    that don't exist or aren't the caller's]} — with edit_until and
    keep_until while the storage rule holds, and a finished video's
    download_token with accounts on. duration: the source's
    length, from POST /jobs on (None while unknown); analysis_started_at:
    when the analysis (its current attempt) began, None before.
    has_poster: GET /jobs/{id}/poster has a
    picture (a row asks for it only then); output_seconds: the length of
    the video the saved timeline renders to (speeds applied), None until
    a timeline write stored it — show `duration` (the source's) then.
    With a weak ETag: send it back as If-None-Match and an unchanged
    answer is an empty 304."""
    wanted = list(dict.fromkeys(i.strip() for i in ids.split(",")
                                if i.strip()))
    if len(wanted) > _STATUS_MAX_IDS:
        raise HTTPException(400, "too_many_ids")
    async with _turn(user, "".join(wanted[:1])):
        body = await run_in_threadpool(_status_rows, wanted, user)
    raw = json.dumps(body, separators=(",", ":")).encode()
    etag = f'W/"{hashlib.sha1(raw).hexdigest()}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if _etag_matches(request.headers.get("if-none-match", ""), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json",
                    headers=headers)


@app.get("/jobs/{job_id}", dependencies=_IN_TURN)
def get_job(job_id: str, request: Request,
            user: User | None = Depends(current_user)):
    job = get_owned_job(job_id, user, TRANSCRIPT)
    out = _job_out(job, user)
    if auth.admin_request(request):
        # Admin only: is it a cost test's own job? cost_test.py's
        # --inspect / --delete refuse every other one (their ids would go
        # into a public log) — also while accounts are off.
        out["cost_test"] = bool((job.settings or {}).get("_cost_test"))
    return JSONResponse(out)


# /doc and /subtitles answer from the project's row alone. So they carry the
# row's state as their ETag, the browser asks with it by itself the next
# time, and as long as nobody wrote the row it goes on with what it has: no
# word is read again, nor sent. (Another start of the server may be other
# code, which may answer otherwise.)
_ETAG_START = uuid.uuid4().hex[:8]


def _row_headers(job: Job) -> dict[str, str]:
    return {"ETag": f'W/"{_ETAG_START}{job.row_state}"',
            "Cache-Control": "private, no-cache"}


def _unchanged(job_id: str, user: User | None,
               request: Request) -> Response | None:
    """304 for a caller who may see the project and has this answer about it
    already (If-None-Match), else None."""
    has = request.headers.get("if-none-match")
    if not has:
        return None
    headers = _row_headers(get_owned_job(job_id, user, TRANSCRIPT))
    return (Response(status_code=304, headers=headers)
            if _etag_matches(has, headers["ETag"]) else None)


# ── What saves may write ─────────────────────────────────────────────
# A save writes the project's whole row again, whatever it changed: in
# Postgres 0.1 MB for ten minutes of video, 0.7 MB for an hour. The rows it
# replaces keep their place until autovacuum has been there (about once a
# minute), so what is written in a minute or two needs room beside the data.
# Hence CLEO_SAVE_MB_PER_MIN for one account, counted by what was written
# and not by calls, and four times that for all of them together. The
# fastest the editor can save an hour's video for an hour on end stays
# below it (tests/test_save_limits.py, web session/saveRate.test.ts). Whoever
# is over it is told to wait; the web app keeps the change and sends it again.


def _save_mb_per_min() -> float:
    """CLEO_SAVE_MB_PER_MIN (120; 0 = no limit)."""
    return max(0.0, _env_float("CLEO_SAVE_MB_PER_MIN", 120))


def _save_rate(minutes: float, accounts_: float = 1.0) -> tuple[float, float]:
    per_min = _save_mb_per_min() * 1e6 * accounts_
    return per_min / 60, per_min * minutes


_SAVES = limits.Buckets(lambda: _save_rate(1.0))
_SAVES_ALL = limits.Buckets(lambda: _save_rate(0.5, 4.0))


def _too_many(wait_s: float) -> ApiRefusal:
    return ApiRefusal(429, "too_many_requests",
                      headers=limits.retry_after(wait_s))


def _saver(user: User | None, job_id: str) -> str | None:
    """Whom a save of this caller's counts for, asked before anything is
    read: 429 too_many_requests while its account has written its share,
    503 server_busy while all of them together have (+ Retry-After). None:
    the operator's own tools, not counted."""
    if user is not None and user.is_service:
        return None
    who = _uid(user) or f"job:{job_id}"
    wait = _SAVES.wait_s(who)
    if wait:
        raise _too_many(wait)
    wait = _SAVES_ALL.wait_s("")
    if wait:
        raise ApiRefusal(503, "server_busy", headers=limits.retry_after(wait))
    return who


def _count_save(who: str | None, job_id: str) -> None:
    """A save has just written the project's row. (It is in: whatever goes
    wrong here must not say otherwise.)"""
    if who is None:
        return
    try:
        size = store.row_bytes(job_id)
    except Exception as e:
        print(f"[saves] the size of {job_id} is not known: "
              f"{type(e).__name__}", flush=True)
        return
    _SAVES.spend(who, size)
    _SAVES_ALL.spend("", size)


# ── What reading may take ────────────────────────────────────────────
# What a request about projects costs goes with how much of them it reads:
# the rows as the database has them, and what of those comes here to be
# answered with, or to be changed and written again. A megabyte of that takes
# up to 25 ms of the one core this process has. Hence CLEO_READ_MB_PER_MIN for
# one account: whatever it asks for and however often, that is half a core.
# It is above what an hour's talk needs with three windows open that all
# save and look as fast as they may (tests/test_read_limits.py). Whoever is
# over it is told to wait, and the web app does (web/src/lib/api.ts).


def _read_mb_per_min() -> float:
    """CLEO_READ_MB_PER_MIN (1200; 0 = no limit)."""
    return max(0.0, _env_float("CLEO_READ_MB_PER_MIN", 1200))


def _read_rate(a_minute: float, at_once: float
               ) -> Callable[[], tuple[float, float]]:
    """These parts of a minute's worth."""
    return lambda: (_read_mb_per_min() * 1e6 * a_minute / 60,
                    _read_mb_per_min() * 1e6 * at_once)


_READS = limits.Buckets(_read_rate(1, 1 / 4))
# People pass the address of a finished video on (auth.download_tokens), and
# whoever opens it must keep neither its owner waiting nor anybody else who
# has it. So what is opened this way has stores of its own: one for each
# address it is opened from, and one for all of an owner's. (The owner's own
# player and downloads have the same address: from where he is signed in they
# go on when the others have used up that one.)
_LINK_READS_FROM = limits.Buckets(_read_rate(1 / 4, 1 / 4))
_LINK_READS = limits.Buckets(_read_rate(1 / 2, 1 / 2))
# What a request counts besides, whatever it finds.
_READ_LEAST = 250_000
# Going through a project's words in Python (a caption file; cuts that must
# not end inside one) takes as long as reading so much more for each.
_READ_PER_WORD = 1000


def _whose_reads(user: User | None, job_id: str
                 ) -> list[tuple[limits.Buckets, str]]:
    """The stores that what this caller reads counts in, and his key in
    each. None for the operator's own tools."""
    if user is not None and user.is_service:
        return []
    if user is not None and user.by_link:
        here = (_LINK_READS_FROM, f"{user.id} {user.by_link}")
        return [here] if user.at_his else [here, (_LINK_READS, user.id)]
    return [(_READS, _uid(user) or f"job:{job_id}")]


def _may_read(user: User | None, job_id: str) -> None:
    """Asked before anything is read: 429 too_many_requests while this
    caller's account has read its share."""
    for reads, who in _whose_reads(user, job_id):
        wait = reads.wait_s(who)
        if wait:
            raise _too_many(wait)
    _count_read(user, job_id, _READ_LEAST)


def _count_read(user: User | None, job_id: str, size: int) -> None:
    """So much was read for this caller, or something else that takes as
    long as reading it."""
    for reads, who in _whose_reads(user, job_id):
        reads.spend(who, size)


def get_owned_job(job_id: str, user: User | None,
                  without: Iterable[str] = ()) -> Job:
    """auth.get_owned_job for a request, counted for its account."""
    _may_read(user, job_id)
    return auth.get_owned_job(
        job_id, user, without,
        lambda job: _count_read(user, job_id, job.read_bytes))


def _made_of(key: str, user: User | None) -> Job | None:
    """The project that the caller's upload `key` has become, counted as
    get_owned_job. (Whose it is, the caller has to look.)"""
    _may_read(user, key)
    job = store.find_by_key(key, TRANSCRIPT)
    if job is not None:
        _count_read(user, key, job.read_bytes)
    return job


def _as_saved(job_id: str, user: User | None) -> Job:
    """The project as a save of this caller's has left it, for the answer:
    counted, but never refused, for the save is in. 404: deleted meanwhile."""
    job = store.get(job_id, TRANSCRIPT)
    if job is None:
        raise HTTPException(404, "job not found")
    _count_read(user, job_id, _READ_LEAST + job.read_bytes)
    return job


def _save_project(who: str | None, job_id: str,
                  change: Callable[[Job], dict[str, Any] | None]
                  ) -> dict[str, Any] | None:
    """store.modify for a save (`who`: _saver), counted for its account: the
    project is read whole for it, and written whole if anything is new."""
    def look(cur: Job) -> dict[str, Any] | None:
        if who is not None:
            _READS.spend(who, cur.read_bytes)
        return change(cur)
    written = store.modify(job_id, look)
    if written is not None:
        _count_save(who, job_id)
    return written


class _Unwritten:
    """A save that changes nothing isn't written, and its sender is told all
    the same that its revision is in: the next one builds on it. So this
    remembers, per project and kind of save, which stored revision it stands
    for. In memory, like the order of the saves below (_EDIT_SEQ)."""
    _KEEP = 2000

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._told: OrderedDict[tuple[str, str],
                                tuple[float, float]] = OrderedDict()

    def note(self, kind: str, job_id: str, stored: float,
             told: float) -> None:
        with self._lock:
            self._told[kind, job_id] = (float(stored), float(told))
            self._told.move_to_end((kind, job_id))
            while len(self._told) > self._KEEP:
                self._told.popitem(last=False)

    def newest(self, kind: str, job_id: str, stored: float) -> float:
        """The newest revision anybody was told is in."""
        with self._lock:
            of, told = self._told.get((kind, job_id), (None, 0.0))
        return max(told, stored) if of == stored else stored

    def base(self, kind: str, job_id: str, stored: float,
             base: float) -> float:
        """`base` as the stored revision, if it stands for it."""
        return stored if base == self.newest(kind, job_id, stored) else base


_UNWRITTEN = _Unwritten()


# ── Edit document (UT3) ──────────────────────────────────────────────
# job.doc (backend/doc.py) is built at analysis end for new jobs. GET it
# in review (editable) or later (read-only); PATCH it in review with the
# client's revision rule: base_rev must be the stored rev (409 stale_rev:
# another tab or device saved meanwhile), rev must be newer.


def _doc_refusal(e: edit_doc.DocError) -> ApiRefusal:
    return ApiRefusal(e.status, e.code, **e.extra)


def _no_doc(job: Job) -> ApiRefusal:
    if job.edit_ended_at:
        return ApiRefusal(410, "media_expired")
    if job.status in ("pending", "processing"):
        return ApiRefusal(409, "doc_not_ready")
    return ApiRefusal(404, "no_doc")


@app.get("/jobs/{job_id}/doc", dependencies=_IN_TURN)
def get_doc(job_id: str, request: Request,
            user: User | None = Depends(current_user)):
    """{doc, rev, read_only}. 409 doc_not_ready while the analysis runs,
    404 no_doc for a job analysed before the doc existed. A transcript in a
    script no caption font has: style "none", as its export. An empty 304
    while nothing has changed (_unchanged)."""
    if (same := _unchanged(job_id, user, request)) is not None:
        return same
    job = get_owned_job(job_id, user, transcript_but("doc.words"))
    if job.doc is None:
        raise _no_doc(job)
    doc = job.doc
    if edit_doc.script_of_lang(doc.get("language") or job.language) == "none":
        doc = {**doc, "style": captions_v2.style_for(job)}
    # UX10: a doc from before hid the words of every filler range; they
    # become cut: "filler" words (captioned once a clip plays them) — on
    # the first read, stored under the row lock while in review.
    words, changed = edit_doc.migrate_cut_words(
        list(doc.get("words") or []), doc.get("language"))
    if changed:
        doc = {**doc, "words": words}
        if job.status == "awaiting_review":
            def _migrate(cur: Job) -> dict | None:
                if cur.doc is None or cur.status != "awaiting_review":
                    return None
                ws, ch = edit_doc.migrate_cut_words(
                    list(cur.doc.get("words") or []), cur.doc.get("language"))
                return {"doc": {**cur.doc, "words": ws}} if ch else None
            store.modify(job_id, _migrate)
    return JSONResponse({"doc": doc, "rev": job.doc_rev,
                         "read_only": job.status != "awaiting_review",
                         **_doc_captions(job)}, headers=_row_headers(job))


def _doc_captions(job: Job) -> dict[str, Any]:
    """What the editor's caption layer and Style panel need (UT5):
    caption_engine — "v2" / "v1" (pinned or the server's mode) or
    "optin" (the browser's ?captions=v2 decides); render_style — the
    style an export draws right now (captions_v2.style_for: before the
    first editor save a v1 caption_preset still decides the look);
    presets_live — the presets the Style panel offers and PATCH accepts;
    recommended — the top three for this transcript (doc.recommended)."""
    doc = job.doc or {}
    lang = doc.get("language") or job.language
    aspect = (doc.get("format") or {}).get("aspect")
    try:
        wps = edit_doc.words_per_second(doc.get("words") or [], job.segments)
    except Exception:
        wps = None
    style = captions_v2.style_for(job)
    return {
        "caption_engine": captions_v2.editor_engine(job),
        "render_style": style,
        "presets_live": edit_doc.live_presets(),
        "recommended": [p for p in edit_doc.recommended(lang, aspect, wps, style["presetId"],
                                                         edit_doc.doc_version(doc))
                        if p != "none"][:3],
    }


def _doc_state_refusal(job: Job) -> ApiRefusal | None:
    if job.doc is None:
        return _no_doc(job)
    if job.status != "awaiting_review":
        return ApiRefusal(409, "doc_read_only", job_status=job.status)
    return None


@app.patch("/jobs/{job_id}/doc")
async def patch_doc(job_id: str, request: Request,
                    user: User | None = Depends(current_user)):
    """{base_rev, rev, style?, format?, words?: {upsert: [Word], delete:
    [id]}} → {rev}. Small by design (the debounced autosave and the
    unload flush): bodies over 64 KB are refused (413 doc_patch_too_large).
    Validation (backend/doc.py apply_patch): ≤ 50 000 words, starts in
    order, a known live preset or v1 alias, overrides in range."""
    raw = await request.body()
    if len(raw) > edit_doc.MAX_PATCH_BYTES:
        raise ApiRefusal(413, "doc_patch_too_large",
                         max_bytes=edit_doc.MAX_PATCH_BYTES)
    try:
        payload = json.loads(raw or b"null")
    except (ValueError, UnicodeDecodeError):
        raise ApiRefusal(400, "invalid_json")
    async with _turn(user, job_id):
        return await run_in_threadpool(_patch_doc, job_id, payload, user)


def _patch_doc(job_id: str, payload: Any, user: User | None) -> dict:
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    refusal = _doc_state_refusal(job)
    if refusal is not None:
        raise refusal
    try:  # validation outside the row lock
        prep = edit_doc.prepare_patch(payload, edit_doc.live_presets())
    except edit_doc.DocError as e:
        raise _doc_refusal(e)
    outcome: dict[str, Any] = {}

    def change(cur: Job) -> dict | None:
        if _doc_state_refusal(cur) is not None:
            outcome["refusal"] = _doc_state_refusal(cur)
            return None
        stored = float(cur.doc_rev or 0)
        base = _UNWRITTEN.base("doc", job_id, stored, prep["base_rev"])
        try:
            doc, rev = edit_doc.apply_prepared(
                cur.doc, stored, {**prep, "base_rev": base},
                duration=cur.duration)
        except edit_doc.DocError as e:
            outcome["refusal"] = _doc_refusal(e)
            return None
        outcome["rev"] = rev
        if {**doc, "rev": None} == {**cur.doc, "rev": None}:
            _UNWRITTEN.note("doc", job_id, stored, rev)
            return None
        return {"doc": doc, "doc_rev": rev}
    _save_project(who, job_id, change)
    if "refusal" in outcome:
        raise outcome["refusal"]
    if "rev" not in outcome:  # deleted meanwhile
        raise HTTPException(404, "job not found")
    return {"rev": outcome["rev"]}


# ── One span transcribed on demand (backlog #20, backend/span_transcribe.py)
_SPAN_RATE = upl.RateLimit(span_tx.RATE_PER_MIN, 60.0)
# Spans of all of us together in a day while nobody knows what Groq has
# left (_groq_share_left).
_SPAN_BLIND = upl.RateLimit(span_tx.PER_DAY_BLIND, 86400.0)
_SPAN_LOCKS: OrderedDict[str, threading.Lock] = OrderedDict()
_SPAN_LOCKS_GUARD = threading.Lock()


def _span_lock(job_id: str) -> threading.Lock:
    """One span transcription per job at a time (a second call while one
    runs is refused: 409 busy, Retry-After)."""
    with _SPAN_LOCKS_GUARD:
        lock = _SPAN_LOCKS.pop(job_id, None) or threading.Lock()
        _SPAN_LOCKS[job_id] = lock
        while len(_SPAN_LOCKS) > 256:
            _SPAN_LOCKS.popitem(last=False)
        return lock


def _check_span_requests(user: User | None) -> None:
    """An account may have, with the others of its beta approval
    (access.budget_scope), at most span_tx.PER_DAY spans in 24 h (429
    usage_limit + scope, resets_at), counted in the spend ledger. Not for
    the owner."""
    now = time.time()
    if user is not None and not access.limits_exempt(user):
        mine = [r["at"] for r in store.spend_rows(
            now - 86400, owner_ids=access.budget_scope(user.id, now).accounts,
            include_tests=True) if r["stage"] == "span"]
        if len(mine) >= span_tx.PER_DAY:
            until = mine[-span_tx.PER_DAY] + 86400
            raise ApiRefusal(429, "usage_limit", scope="day",
                             headers=limits.retry_after(until - now),
                             **errors.resets_at_param(until))


def _check_groq_share() -> None:
    """Groq counts requests, whatever they cost, and everybody's together:
    a span may only take one while the analyses keep their share of the
    day's (503 transcription_unavailable; Retry-After: when it is back, as
    far as anybody knows now)."""
    left = _groq_share_left(time.time())
    if left is None:
        if _SPAN_BLIND.allow("all"):
            return
        wait = 3600.0
    elif left > span_tx.FOR_ANALYSES:
        return
    else:           # they come back evenly over the day
        wait = (span_tx.FOR_ANALYSES - left) * 86400
    raise ApiRefusal(503, "transcription_unavailable",
                     headers=limits.retry_after(wait))


# Our own speech recognition: so many spans of all of us at once, each of
# them a thread of this server for up to ears.PASSAGE_WAIT_S.
_OWN_SPANS = threading.BoundedSemaphore(ears.PASSAGES_AT_ONCE)


@contextmanager
def _own_turn(listener: ears.Listener) -> Iterator[None]:
    """One of those (503 transcription_unavailable when all are taken: the
    editor asks again by itself). Groq's need none."""
    if listener.engine != "own":
        yield
        return
    if not _OWN_SPANS.acquire(blocking=False):
        raise ApiRefusal(503, "transcription_unavailable",
                         headers={"Retry-After": "10"})
    try:
        yield
    finally:
        _OWN_SPANS.release()


def _span_answer(doc: dict, span: dict, rev: float,
                 changed: bool) -> JSONResponse:
    return JSONResponse({
        "words": span_tx.words_in(doc, span["start"], span["end"]),
        "rev": rev, "changed": changed})


@app.post("/jobs/{job_id}/transcribe-span")
def transcribe_span(job_id: str, payload: Any = Body(...),
                    user: User | None = Depends(current_user)):
    """{start, end, base_rev, rev} → {words, rev, changed}: the words of
    one span of the recording (SOURCE seconds, ≤ 60 s) that the edit doc
    has none for, transcribed now and merged into the doc with the
    PATCH /jobs/{id}/doc revision rule (409 stale_rev). Same owner and
    state rules as the doc routes (in review only). Idempotent (module
    doc of backend/span_transcribe.py); at most span_tx.RATE_PER_MIN
    calls a minute (429 too_many_requests). Never charged: billing is
    off for it (no minutes, no credits). Paid by us, so bounded: per
    video at most its own length in Groq's billed seconds (409
    span_limit), and none from twice the daily spend cap (503
    beta_full_today, like an export; with the per-account cost guard on
    also 429 usage_limit). So many a day of one account (429 usage_limit:
    _check_span_requests), and none of the requests at Groq that the
    analyses need (503 transcription_unavailable: _check_groq_share). Paid
    work, so it needs access when it starts (the access gate: 403
    no_access, backend/access.py)."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    refusal = _doc_state_refusal(job)
    if refusal is not None:
        raise refusal
    access.check_video(user, "span", job_id)
    try:
        span = span_tx.parse(payload, job.duration)
    except span_tx.SpanError as e:
        raise ApiRefusal(e.status, e.code, **e.extra)
    if not _SPAN_RATE.allow(_uid(user) or f"job:{job_id}"):
        raise ApiRefusal(429, "too_many_requests", headers={"Retry-After": "60"})
    lock = _span_lock(job_id)
    # never wait for another span of this job: a request thread is held
    # for its ffmpeg + listening at most once (the editor retries later)
    if not lock.acquire(blocking=False):
        raise ApiRefusal(409, "busy", headers={"Retry-After": "5"})
    try:
        job = get_owned_job(job_id, user, transcript_but("doc.words"))
        refusal = _doc_state_refusal(job)
        if refusal is not None:
            raise refusal
        span["base_rev"] = _UNWRITTEN.base(
            "doc", job_id, float(job.doc_rev or 0), span["base_rev"])
        done = span_tx.covered(job.doc, span["start"], span["end"])
        if done is not False:
            # this very request committed before (its answer was lost)
            mine = (isinstance(done, list) and done[2] == span["base_rev"]
                    and done[3] == float(job.doc_rev or 0))
            return _span_answer(job.doc, span, float(job.doc_rev or 0), mine)
        try:        # (looked at again when the words are stored)
            edit_doc.check_rev(job.doc_rev, span)
        except edit_doc.DocError as e:
            raise _doc_refusal(e)
        # What this call costs, against what the video may still use
        # (job.costs is written by the server only).
        cost = span_tx.billed_s(span, job.duration)
        budget = span_tx.budget_s(job.duration)
        used = float((job.costs or {}).get("span_audio_s") or 0.0)
        if used + cost > budget:
            raise ApiRefusal(409, "span_limit", limit_s=round(budget))
        _cost_gate(user, export=True, action="span")
        _check_span_requests(user)
        # Who writes it down. Groq's share of the day matters where Groq
        # does, in our own's place too.
        listener = ears.Listener((job.settings or {}).get("_ears"),
                                 passage=True, reserve=_check_groq_share)
        if listener.engine != "own":
            _check_groq_share()
        key = job.proxy_key or job.mezz_key
        if not key:
            raise ApiRefusal(409, "media_expired")
        where = media.store_of(job)
        cached = _proxy_cache_dir() / f"{job_id}.mp4"
        if where == "local":
            source = str(media.local_path(key))
        elif job.proxy_key and cached.is_file():
            source = str(cached)
        else:
            if not storage.r2_available():
                raise ApiRefusal(503, "storage_unavailable",
                                 headers={"Retry-After": "60"})
            source = media.presign_get(key)
        language = ((job.settings or {}).get("spoken_language")
                    or (job.doc or {}).get("language") or None)
        try:
            # Paid by us (the job's costs, the spend ledger). The call
            # counts against the video's budget even when it fails
            # (merged into job.costs as the stage ends, whatever happens).
            with (_own_turn(listener),
                  costs.tracking(job_id, "span") as bucket):
                bucket["span_audio_s"] = cost
                raw, offset = span_tx.transcribe(source, span, language,
                                                 job.duration, listener)
                # what Groq billed, if more (a second language pass)
                bucket["span_audio_s"] = max(
                    cost, float(bucket.get("groq_audio_s") or 0.0))
        except span_tx.SpanError as e:
            raise ApiRefusal(e.status, e.code, **e.extra)
        outcome: dict[str, Any] = {}

        def change(cur: Job) -> dict | None:
            refused = _doc_state_refusal(cur)
            if refused is not None:
                outcome["refusal"] = refused
                return None
            words = span_tx.new_words(raw, offset, span["start"], span["end"], cur.doc)
            try:
                doc, rev = span_tx.commit(cur.doc, cur.doc_rev, span, words,
                                          cur.duration)
            except edit_doc.DocError as e:
                outcome["refusal"] = _doc_refusal(e)
                return None
            outcome["doc"], outcome["rev"] = doc, rev
            return {"doc": doc, "doc_rev": rev}
        _save_project(who, job_id, change)
        if "refusal" in outcome:
            raise outcome["refusal"]
        if "rev" not in outcome:  # deleted meanwhile
            raise HTTPException(404, "job not found")
    finally:
        lock.release()
    print(f"[span] {job_id}: {span['start']:.2f}-{span['end']:.2f}s "
          f"→ {len(span_tx.words_in(outcome['doc'], span['start'], span['end']))} "
          f"word(s)", flush=True)
    return _span_answer(outcome["doc"], span, outcome["rev"], True)


# A project name (PATCH /jobs/{id} {title}): at most this many characters.
_TITLE_MAX = 120


def _clean_title(value: Any) -> str | None:
    """A title as stored: trimmed, control characters dropped, at most
    _TITLE_MAX characters; "" or null = back to the file name (None)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ApiRefusal(400, "invalid_title")
    # Line breaks and tabs are spaces; other control and format
    # characters go — except the joiners and the emoji variation selector
    # that scripts and emoji need (ZWNJ U+200C, ZWJ U+200D, VS16 U+FE0F).
    text = "".join(
        " " if c in "\n\r\t" else c for c in value
        if c.isprintable() or c in "\n\r\t " or c in _TITLE_KEEP)
    text = " ".join(text.split())[:_TITLE_MAX].strip()
    return text or None


# Format characters (not str.isprintable) a title keeps.
_TITLE_KEEP = frozenset("\u200c\u200d\ufe0f")


@app.patch("/jobs/{job_id}", dependencies=_IN_TURN)
def patch_job(job_id: str, payload: dict,
              user: User | None = Depends(current_user)):
    """{title?, caption_style?} (at least one).

    title (UX12): the project's name — any status; "" or null resets it
    to the file name. caption_style: a preset id (or v1 alias) or
    {presetId, overrides}. Accepted while the job waits or is analysed
    (the doc build at analysis end reads it: settings.caption_style) and
    in review (for a doc no editor saved yet, the doc's style too).
    Returns the job."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    allowed = {"caption_style", "title"}
    if set(payload) - allowed or not set(payload) & allowed:
        raise ApiRefusal(400, "unknown_field",
                         field=sorted(set(payload) - allowed
                                      or {"caption_style"})[0])
    title = _clean_title(payload["title"]) if "title" in payload else None
    style = None
    if "caption_style" in payload:
        try:
            style = edit_doc.validate_style(payload["caption_style"])
        except edit_doc.DocError as e:
            raise _doc_refusal(e)
    editable = ("pending", "processing", "awaiting_review")
    if style is not None and job.status not in editable:
        raise ApiRefusal(409, "not_editable", job_status=job.status)
    refused: list[str] = []

    def change(cur: Job) -> dict | None:
        out: dict[str, Any] = {}
        if "title" in payload and title != cur.title:
            out["title"] = title
            # A rename while the job runs (the statuses the orphan sweep,
            # _sweep_orphaned_jobs, checks) is housekeeping: updated_at
            # stays. In any other status it counts as activity and moves
            # the expiry later.
            if style is None and cur.status in RUNNING_STATUSES:
                out["updated_at"] = cur.updated_at
        if style is not None:
            if cur.status not in editable:
                refused.append(cur.status)
                return None
            if style != (cur.settings or {}).get("caption_style"):
                out["settings"] = {**(cur.settings or {}),
                                   "caption_style": style}
            if (cur.status == "awaiting_review" and cur.doc is not None
                    and not cur.doc_rev and style != cur.doc.get("style")):
                out["doc"] = {**cur.doc, "style": style}
        return out or None
    _save_project(who, job_id, change)
    if refused:
        raise ApiRefusal(409, "not_editable", job_status=refused[0])
    return JSONResponse(_as_saved(job_id, user).to_dict())


# A subset takes one to three seconds of this server's time.
_FONT_RATE = upl.RateLimit(5, 60.0)


@app.post("/jobs/{job_id}/fonts/refresh")
def refresh_fonts(job_id: str, user: User | None = Depends(current_user)):
    """Re-subset the job's CJK caption font when the doc's text holds
    characters the current subset lacks (an edit added them; the client
    debounces). → {font_subsets} (as in GET /jobs/{id}). 429
    too_many_requests (+ Retry-After) after 5 of them in a minute."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, transcript_but("doc.words"))
    if job.doc is None:
        raise _no_doc(job)
    font_id = font_subset.font_for(job.doc.get("language"))
    text = font_subset.text_of(job.doc.get("words"))
    current = dict(job.font_subsets or {})
    if not font_id or font_subset.covers(current.get(font_id), text):
        return {"font_subsets": font_subset.public(current)}
    if not _FONT_RATE.allow(_uid(user) or f"job:{job_id}"):
        raise _too_many(60)
    subsets = font_subset.refresh(store, job_id, job, text,
                                  _workspace(job_id, "fonts"))
    _count_save(who, job_id)
    return {"font_subsets": font_subset.public(subsets)}


@app.get("/jobs/{job_id}/fonts/{name}")
def job_font(job_id: str, name: str, user: User | None = Depends(media_user)):
    """A file of the job's CJK caption font subset (woff2, ttf, metrics
    json) by the name font_subsets / the metrics name it."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    hit = font_subset.key_of(job.font_subsets, name)
    if hit is None:
        raise HTTPException(404, "font_not_found")
    return _media(job, hit[0], hit[1], "font_not_found",
                  cache="private, max-age=604800, immutable")


@app.get("/jobs/{job_id}/peaks")
def job_peaks(job_id: str, user: User | None = Depends(media_user)):
    """peaks.bin: the mezz audio's 100 Hz RMS envelope, one int8 per 10 ms
    (0 = −96 dBFS … 127 = full scale; `peaks` in GET /jobs/{id})."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if not job.peaks_key:
        raise HTTPException(404, "peaks_not_ready")
    # The body itself, also for R2 jobs (UX10): the editor fetch()es it
    # from the web origin, and a fetch that follows the 307 to R2 is
    # refused by the bucket's CORS (Origin: null). 100 bytes a second:
    # PEAKS_MAX_BYTES covers far more than the longest upload.
    where = media.store_of(job)
    if where == "r2" and not storage.r2_available():
        raise ApiRefusal(503, "storage_unavailable", headers={"Retry-After": "60"})
    try:
        return media.small_response(job.peaks_key, media_type="application/octet-stream",
                                    max_bytes=PEAKS_MAX_BYTES, store=where,
                                    cache="private, max-age=604800, immutable")
    except FileNotFoundError:
        raise HTTPException(409, "peaks_not_ready")
    except ValueError:
        raise HTTPException(404, "peaks_not_ready")


# peaks.bin is 100 bytes per second of audio: 8 MB ≈ 22 hours.
PEAKS_MAX_BYTES = 8 * 1024 * 1024


# A poster miss is never kept: the analysis may be making it right now.
_POSTER_MISS_HEADERS = {"Cache-Control": media.NO_STORE}


@app.get("/jobs/{job_id}/poster")
def job_poster(job_id: str, user: User | None = Depends(media_user)):
    """poster.jpg: the frame at the start of the first kept clip, as the
    analysis cut it (`has_poster` in GET /jobs/{id}, the summary list and
    the status rows). The editor shows it until its video has a frame of
    its own (UT5), the Projects list as the row's picture; after the
    user changes the first clip it may be stale, which the editor knows.

    No poster (not made yet, or none: an analysis from before UT5 or one
    whose poster failed): 404 poster_not_ready; its stored file missing:
    409 poster_not_ready. Both with Cache-Control: no-store, so a browser
    asks again instead of keeping the miss."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if not job.poster_key:
        raise HTTPException(404, "poster_not_ready",
                            headers=_POSTER_MISS_HEADERS)
    return _media(job, job.poster_key, "image/jpeg",
                  "poster_not_ready", cache="private, max-age=604800, immutable",
                  miss_headers=_POSTER_MISS_HEADERS)


# ── Filmstrip (UX7b) ─────────────────────────────────────────────────
# The analysis makes it (pipeline.make_filmstrip, stored by
# store_analysis_extras). A job from before gets it on the first GET:
# made from its stored proxy (else mezz, via the proxy cache) in
# _FILMSTRIP_POOL, one at a time, best effort — 202 filmstrip_pending
# meanwhile, 404 filmstrip_unavailable when it can't be made (no stored
# source, or it failed here within the last _FILMSTRIP_RETRY_S).
_FILMSTRIP_POOL = ThreadPoolExecutor(max_workers=1,
                                     thread_name_prefix="filmstrip")
_FILMSTRIP_GUARD = threading.Lock()
_FILMSTRIP_BUSY: set[str] = set()
_FILMSTRIP_FAILED: dict[str, float] = {}
_FILMSTRIP_RETRY_S = 3600.0
# More waiting than this: answered pending without queueing (the
# client's next poll queues it).
_FILMSTRIP_MAX_QUEUE = 8


def _filmstrip_lazy(job_id: str) -> bool:
    """Make, store and commit the filmstrip of a job without one. True
    once the job has one. Raises on failure (the caller logs it). The
    commit is a compare-and-set: only while the job has none, its media
    is still in the store the sprite went to; a sprite the job didn't
    take is queued for deletion."""
    job = store.get(job_id)
    if job is None:
        return False
    if job.filmstrip_key:
        return True
    if not (job.proxy_key or job.mezz_key):
        raise FileNotFoundError(f"job {job_id} has no stored video")
    ws = _make_workspace(_workspace(job_id,
                                    f"filmstrip-{uuid.uuid4().hex[:8]}"))
    try:
        out = ws / pipeline.FILMSTRIP_NAME
        with _proxy_in_use(job_id):
            source = _cached_proxy(job)
            meta = pipeline.make_filmstrip(source, str(out),
                                           job.duration or None)
        if not meta:
            raise RuntimeError("the sprite could not be made")
        where = media.store_of(job)
        key = media.job_prefix(job_id) + pipeline.FILMSTRIP_NAME
        size = media.put_file(out, key, content_type="image/jpeg",
                              store=where)
    finally:
        _drop_workspace(ws)

    def _set(cur: Job) -> dict | None:
        if cur.filmstrip_key or media.store_of(cur) != where:
            return None
        return {"filmstrip_key": key, "filmstrip_meta": meta,
                "media_bytes": {**(cur.media_bytes or {}), key: size},
                # not a use of the project
                "updated_at": cur.updated_at}
    if store.modify(job_id, _set) is not None:
        return True
    cur = store.get(job_id)
    if cur is not None and cur.filmstrip_key == key \
            and media.store_of(cur) == where:
        return True     # another process stored the same key meanwhile
    _gc_later([key], store_=where)
    return False


def _filmstrip_run(job_id: str) -> None:
    try:
        if not _filmstrip_lazy(job_id):
            raise RuntimeError("not committed")
    except Exception as e:
        print(f"[filmstrip] {job_id}: lazy filmstrip failed: "
              f"{type(e).__name__}: {e}", flush=True)
        with _FILMSTRIP_GUARD:
            _FILMSTRIP_FAILED[job_id] = time.monotonic()
    finally:
        with _FILMSTRIP_GUARD:
            _FILMSTRIP_BUSY.discard(job_id)


def _filmstrip_start(job: Job) -> bool:
    """Queue the lazy filmstrip of `job` (at most once at a time). False
    when it can't be made (no stored video, failed recently)."""
    if not (job.proxy_key or job.mezz_key):
        return False
    with _FILMSTRIP_GUARD:
        failed = _FILMSTRIP_FAILED.get(job.id)
        if failed is not None:
            if time.monotonic() - failed < _FILMSTRIP_RETRY_S:
                return False
            _FILMSTRIP_FAILED.pop(job.id, None)
        if job.id in _FILMSTRIP_BUSY or \
                len(_FILMSTRIP_BUSY) >= _FILMSTRIP_MAX_QUEUE:
            return True
        _FILMSTRIP_BUSY.add(job.id)
    try:
        _FILMSTRIP_POOL.submit(_filmstrip_run, job.id)
    except Exception:
        with _FILMSTRIP_GUARD:
            _FILMSTRIP_BUSY.discard(job.id)
        raise
    return True


@app.get("/jobs/{job_id}/filmstrip")
def job_filmstrip(job_id: str, meta: int = 0,
                  user: User | None = Depends(media_user)):
    """The timeline's thumbnail sprite (JPEG, `filmstrip` in GET
    /jobs/{id}: n tiles of tileW x tileH px side by side, tile i the
    frame at i * interval s). `?meta=1`: that meta as JSON instead.
    A job without one (from before UX7b) gets it made now: 202
    filmstrip_pending (Retry-After) until it is there; 404
    filmstrip_unavailable when it can't be made."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if job.filmstrip_key and job.filmstrip_meta:
        if meta:
            return JSONResponse(dict(job.filmstrip_meta),
                                headers={"Cache-Control": "private, no-cache"})
        return _media(job, job.filmstrip_key, "image/jpeg",
                      "filmstrip_unavailable",
                      cache="private, max-age=604800, immutable")
    if not _filmstrip_start(job):
        raise HTTPException(404, "filmstrip_unavailable")
    raise ApiRefusal(202, "filmstrip_pending", headers={"Retry-After": "3"})


@app.get("/me")
def me(user: User | None = Depends(current_user)):
    """Who is signed in, their plan and minutes, and the media token for
    <video>/<img> URLs (`?t=`). {"auth_enabled": false} with auth off.

    Phase 2 (backend/access.py, plan §5.8), additive: `access` {gate,
    can_process, sources, owner, beta {active, activated_at, until,
    minutes_per_month} | null}, `admin` (the owner), and `minutes`
    (with `unlimited` and the beta / plan `buckets`) whenever the
    uploads are metered — billing on, or the access gate not off — and
    something grants access. While the gate or the owner list needs it,
    the e-mail is the Clerk-verified identity (`user.email_verified`),
    looked up once CLEO_IDENTITY_TTL_S has passed; the first sign-in
    with an approved address starts its beta grant.

    `billing.enabled` is this account's: before the sale has started, and
    with a sandbox key, it is true for the testers only
    (billing.enabled_for; `reason` testers_only)."""
    if user is None:
        return {"auth_enabled": False}
    began = time.monotonic()
    on, reason = billing.status()
    out: dict = {
        "user": {"id": user.id, "email": None},
        "auth_enabled": True,
        "billing": {"enabled": on, "enforce": billing.enforce(),
                    "test_mode": accounts.test_mode()},
        "plan": None,
        "subscription": None,
        "minutes": None,
        "media_token": auth.media_token(user.id),
    }
    if reason:
        out["billing"]["reason"] = reason
    if user.is_service:
        return out
    ident = access.sign_in(user)
    if ident is None:
        email = billing.user_email(user)
    else:
        email = ident.email
        out["user"]["email_verified"] = ident.verified
    out["user"]["email"] = email
    if on and billing.testers_only():
        identity.resolve(user)      # a tester listed by address
        if not billing.enabled_for(user.id):
            on = False
            out["billing"].update(enabled=False, reason="testers_only")
    if on:
        # Both together, whatever they ask, and with what Clerk has taken.
        with billing.in_a_hurry(began):
            billing.refresh_user(user.id)
            billing._guarded("me", lambda: orders.look_again(user.id))
    ent = accounts.entitlement(user.id, email)
    if on:
        sub = (ent.subscription if ent and ent.subscription
               else accounts.latest_subscription(user.id))
        out["plan"] = ent.plan if ent else None
        out["subscription"] = accounts.subscription_public(sub)
        if ent is not None:
            out["comp"] = ent.source == "comp"
        # Phase 3: the account's order and contract. Never fails the
        # answer: the editor's media token is in it, too.
        out.update(billing._guarded(
            "me", lambda: orders.me_fields(user, ent)) or {})
    out.update(access.me_fields(user, ent))
    return out


@app.get("/me/prefs")
def get_my_prefs(user: User | None = Depends(current_user)):
    """The signed-in user's remembered upload defaults (backend/prefs.py;
    {} when none are saved). 404 with accounts off: the browser keeps
    them itself."""
    if user is None:
        raise HTTPException(404, "not_available")
    if user.is_service:
        return {}
    return user_prefs.get(user.id) or {}


# Saved once as an upload starts, and with "Save as default".
_PREFS_RATE = upl.RateLimit(30, 60.0)


@app.put("/me/prefs")
def put_my_prefs(payload: Any = Body(...),
                 user: User | None = Depends(current_user)):
    """Merge the given keys into the user's prefs (null removes one) and
    return them. 400 bad_prefs (with `field`) for an unknown key or a
    bad value, 429 too_many_requests (+ Retry-After) from the 31st in a
    minute on."""
    if user is None:
        raise HTTPException(404, "not_available")
    if user.is_service:
        raise HTTPException(403, "forbidden")
    if not _PREFS_RATE.allow(user.id):
        raise _too_many(60)
    try:
        return user_prefs.put(user.id, payload)
    except user_prefs.BadPrefs as e:
        raise HTTPException(400, {"code": "bad_prefs", "field": e.field})


# POST /me/claim (UX12): ids per call, calls per minute and user.
_CLAIM_MAX_IDS = 200
_CLAIM_RATE = upl.RateLimit(10, 60.0)


def _id_like(job_id: str) -> bool:
    """Shaped like a job id (ASCII letters, digits, _ and -; ≤ 64)."""
    return 0 < len(job_id) <= 64 and all(
        c.isascii() and (c.isalnum() or c in "_-") for c in job_id)


@app.post("/me/claim")
def claim_jobs(payload: dict, user: User = Depends(require_user)):
    """{job_ids: [id, …]} (at most 200) → {claimed, owned_elsewhere,
    missing}: the projects this browser made before its user signed in
    (the anonymous beta kept them in localStorage) become the caller's.

    A job without an owner is claimed (store.claim, the same step every
    /jobs/{id} request of a signed-in user takes — the job id is the only
    key to an anonymous job) while auth.anon_claims_open(), else it is
    missing; the caller's own jobs count as claimed; a
    job of another account is left alone and listed under
    owned_elsewhere; unknown ids under missing. The web drops the ids of
    the last two from its list. Idempotent; 10 calls a minute per user
    (429 too_many_requests). 404 not_available while accounts are off."""
    ids = payload.get("job_ids") if isinstance(payload, dict) else None
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ApiRefusal(400, "invalid_payload")
    if len(ids) > _CLAIM_MAX_IDS:
        raise ApiRefusal(400, "too_many_ids", max=_CLAIM_MAX_IDS)
    if user.is_service:
        raise ApiRefusal(403, "forbidden")
    if not _CLAIM_RATE.allow(user.id):
        raise ApiRefusal(429, "too_many_requests",
                         headers={"Retry-After": "60"})
    claimed: list[str] = []
    elsewhere: list[str] = []
    missing: list[str] = []
    wanted = list(dict.fromkeys(i.strip() for i in ids))
    # Once the window for claiming the anonymous beta's projects has
    # closed (auth.anon_claims_open), nothing is claimed: one without an
    # owner is missing, as for GET /jobs/{id}.
    claims_open = auth.anon_claims_open()
    rows = ({} if claims_open else
            store.status_many([i for i in wanted if _id_like(i)]))
    for job_id in wanted:
        if not _id_like(job_id):
            owner = None
        elif claims_open:
            owner = store.claim(job_id, user.id)
        else:
            owner = (rows.get(job_id) or {}).get("owner_id")
        if owner is None:
            missing.append(job_id)
        elif owner == user.id:
            claimed.append(job_id)
        else:
            elsewhere.append(job_id)
    if claimed:
        print(f"[auth] {user.id} claimed {len(claimed)} job(s) "
              f"({len(elsewhere)} elsewhere, {len(missing)} missing)",
              flush=True)
    return {"claimed": claimed, "owned_elsewhere": elsewhere,
            "missing": missing}


@app.post("/me/delete")
async def delete_me(request: Request, background: BackgroundTasks,
                    user: User = Depends(contract_deps.signed_in)):
    """{confirm: true} → delete the account of whoever is signed in, for
    good, also while nothing is sold (backend/account_deletion.py): {done};
    false: the rest goes by itself. From here on its tokens answer 401
    account_deleted.

    409 plan_running {plan, plan_name, started, ends_at, cancelled,
    withdraw, withdraw_until} while a contract runs, also a cancelled one:
    only with end_plan: true, and it ends at once, without money back. If it
    hasn't started, everything goes back; started: false beside end_plan
    says that this was promised (409 again if it has started since). 409
    not_deletable {reason: "owner"}. 502 bad_gateway or clerk_unavailable:
    Stripe or Clerk doesn't answer, nothing has begun. `lang`, "de" or
    "en": of the mail that says that the plan has ended."""
    body = await contract_deps.json_body(request)
    if body.get("confirm") is not True:
        raise contract_deps.bad_field("confirm")
    gone = await run_in_threadpool(functools.partial(
        account_deletion.delete, user.id, lang=body.get("lang"),
        end_plan=body.get("end_plan") is True,
        unstarted=body.get("started") is False))
    background.add_task(account_deletion.finish, user.id)
    return {"done": gone["done"]}


def _require_billing() -> None:
    if not billing.enabled():
        raise HTTPException(404, "billing_disabled")


@app.get("/billing/config")
def billing_config():
    """Public: is billing on, and the plans (price, minutes, retention)."""
    return billing.config()


@app.post("/billing/checkout")
def billing_checkout(payload: dict, user: User = Depends(require_user)):
    """The way to pay before there were orders. It would sell a plan without
    a contract, so it only says where to go now: 409 order_required (GET
    /billing/order, then POST /billing/orders)."""
    _require_billing()
    raise HTTPException(409, "order_required")


@app.get("/billing/portal")
def billing_portal(user: User = Depends(require_user)):
    """A fresh Stripe customer-portal session URL (they expire within
    minutes, so none is stored). 404 no_subscription without a Stripe
    customer; 502 bad_gateway when Stripe refuses or is down (the web
    shows its "portal failed" message)."""
    _require_billing()
    try:
        url = None if user.is_service else billing.portal_url(user.id)
    except (billing.BillingProviderError, KeyError, TypeError) as e:
        print(f"[billing] portal session failed: {type(e).__name__} "
              f"status={getattr(e, 'status', None)}", flush=True)
        raise HTTPException(502, "bad_gateway")
    if not url:
        raise HTTPException(404, "no_subscription")
    return {"url": url}


@app.post("/billing/webhook")
async def billing_webhook(request: Request):
    """Stripe webhook (snapshot events). Stripe-Signature over the raw
    body; 200 once applied (or deliberately ignored), 400 bad signature,
    500 when processing failed so Stripe retries."""
    await run_in_threadpool(_require_billing)
    raw = await request.body()
    if not await run_in_threadpool(
            billing.verify_signature, raw,
            request.headers.get("stripe-signature", "")):
        billing.unsigned()
        raise HTTPException(400, "bad signature")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "invalid json")
    if not isinstance(payload, dict):
        raise HTTPException(400, "invalid payload")
    event = payload.get("type")
    try:
        result = await run_in_threadpool(billing.process_event, payload)
    except Exception as e:
        print(f"[billing] webhook {event} FAILED: "
              f"{errors.failure_summary(e)}\n{errors.failure_frames(e)}",
              flush=True)
        observability.capture(e, phase="billing_webhook")
        raise HTTPException(500, "webhook processing failed")
    # Without the subscription's id: the log names nobody's objects.
    said = {k: v for k, v in result.items() if k != "subscription"}
    print(f"[billing] webhook {event}: {said}", flush=True)
    return {"ok": True, **result}


def _require_admin(x_admin_token: str) -> None:
    """The /admin/* routes: CLEO_ADMIN_TOKEN sent as X-Admin-Token; 404
    while that env var is unset, 401 for a wrong token. Compared as bytes
    (as auth._admin_user): a header with characters beyond ASCII is a
    wrong token too, not a TypeError (500)."""
    token = os.environ.get("CLEO_ADMIN_TOKEN", "")
    if not token:
        raise HTTPException(404, "not found")
    if not hmac.compare_digest(x_admin_token.encode("latin-1", "replace"),
                               token.encode()):
        raise HTTPException(401, "bad admin token")


@app.get("/admin/costs")
def admin_costs(x_admin_token: str = Header(default=""),
                exclude_tests: bool = False):
    """What processing costs us — per job and per video minute.

    Protected by CLEO_ADMIN_TOKEN (send it as X-Admin-Token); disabled
    (404) while that env var is unset. Storage is estimated for keeping
    each job's files for its plan's full retention period: the stored
    objects from job.media_bytes (R2 price when the media are in R2),
    plus legacy local files. While the storage rule holds: what only
    editing needs for the edit days (also after its deletion: the job's
    costs remember its size, edit_stored_bytes), the finished video for
    its own days. Egress: R2 serves for free; what Modal stores there is
    booked with its stage (usd_egress, costs.record_modal_egress); the
    API's uploads of the analysis results (mezz / proxy / previews) and
    legacy local files served from here are Railway egress, an estimate
    (usd_egress_est).

    spend_last_24h_usd: what the last 24 h cost as booked when it
    happened (costs.tracking, every stage), deleted jobs included — the
    daily cost guard's number (.github/scripts/cost_guard.py). Providers
    and Railway compute; neither storage nor the egress estimate.
    spend_ledger_complete: the ledger reaches back a whole day (its
    oldest booking is older; not so on the first day after the ledger
    came, or after a database cutover or restore — job_events moves
    with neither). Until then the guard also looks at
    active_last_24h_usd: usd_all_in of the jobs created or updated in
    the last 24 h (the guard's number before the ledger).
    alert_usd_per_day: CLEO_SPEND_ALERT_USD_PER_DAY, the guard's limit too
    unless the repo has a secret of its own for it.
    """
    _require_admin(x_admin_token)
    day_ago = time.time() - 86400
    active_24h = 0.0
    rows = []
    for job in store.scan():
        c = dict(job.costs or {})
        if not c:
            continue
        r2 = media.store_of(job) == "r2"
        stored = {k: int(v) for k, v in (job.media_bytes or {}).items()}
        job_dir = _WORK_ROOT / job.id
        files = {
            str(f.relative_to(job_dir)): f.stat().st_size
            for f in job_dir.rglob("*") if f.is_file()
        } if job_dir.exists() else {}
        served = sum(files.values())
        if job.input_path and Path(job.input_path).exists():
            files["(original upload)"] = Path(job.input_path).stat().st_size
        # Disk use counts hard-linked files once (a same-size format
        # export is a link to the primary, see pipeline._export_format).
        inodes: dict[tuple[int, int], int] = {}
        for f in (job_dir.rglob("*") if job_dir.exists() else []):
            if f.is_file():
                st = f.stat()
                inodes[(st.st_dev, st.st_ino)] = st.st_size
        size = sum(inodes.values()) + files.get("(original upload)", 0)
        prefix = f"jobs/{job.id}/"
        for key, n in stored.items():
            files[key.removeprefix(prefix)] = n
        stored_bytes = sum(stored.values())
        # What it stored for editing until that ended (end_of_editing).
        gone = int(c.get("edit_stored_bytes") or 0)
        rate = "r2_gb_month" if r2 else "railway_volume_gb_month"
        if storage_rule() == "off":
            c["usd_storage"] = (
                costs.storage_usd(size, retention_days(job.plan))
                + costs.storage_usd(stored_bytes, retention_days(job.plan),
                                    rate=rate))
        else:
            editing, finished = _stored_bytes(job)
            editing_here, finished_here = _volume_bytes(job)
            c["usd_storage"] = (
                costs.storage_usd(editing_here, edit_days())
                + costs.storage_usd(finished_here, keep_days())
                + costs.storage_usd(editing + gone, edit_days(), rate=rate)
                + costs.storage_usd(finished, keep_days(), rate=rate))
        size += stored_bytes
        # Everything in the legacy job folder is sent to the browser at
        # least once (source + preview in the editor, the final
        # downloads); stored objects: the API uploaded the analysis
        # results (renders are Modal's), R2 serves them for free — but
        # not what an analysis on Modal stored itself (modal_stored_bytes,
        # worker._analyze_remote; an estimate: a first preview the API
        # replaced later stays subtracted).
        uploaded = max(0, gone + sum(
            n for k, n in stored.items()
            if not k.removeprefix(prefix).startswith("r"))
            - int(c.get("modal_stored_bytes") or 0))
        c["usd_egress_est"] = costs.egress_usd(
            served + (uploaded if r2 else stored_bytes + gone))
        total = c.get("usd_total", 0.0) + c["usd_storage"] + c["usd_egress_est"]
        # Minutes of analysed video: a job knows its length from POST
        # /jobs on, but counts here only once its analysis is done (its
        # timeline), as before (the load tests' rate per minute).
        minutes = (job.duration or 0) / 60 if job.segments else 0.0
        is_test = bool((job.settings or {}).get("_cost_test"))
        if exclude_tests and is_test:
            continue
        if max(job.created_at or 0, job.updated_at or 0) >= day_ago:
            active_24h += total
        rows.append({
            "job_id": job.id,
            "owner_id": job.owner_id,
            "test": is_test,
            "status": job.status,
            "plan": job.plan,
            "video_minutes": round(minutes, 2),
            "storage_mb": round(size / 1e6, 1),
            "files_mb": {k: round(v / 1e6, 1) for k, v in
                         sorted(files.items(), key=lambda kv: -kv[1])},
            "usd": {k: round(v, 5) for k, v in c.items() if k.startswith("usd_")},
            "usd_all_in": round(total, 5),
            "usd_per_video_minute": round(total / minutes, 5) if minutes else None,
            "usage": {k: round(v, 2) for k, v in c.items() if not k.startswith("usd_")},
        })
    minutes = sum(r["video_minutes"] for r in rows)
    spent = sum(r["usd_all_in"] for r in rows)
    parts: dict[str, float] = {}
    for r in rows:
        for k, v in r["usd"].items():
            if k != "usd_total":
                parts[k] = parts.get(k, 0.0) + v
    # The spend ledger (costs.tracking books every stage when it ends):
    # what the last 24 h cost, deleted jobs included — the daily cost
    # guard's number (and, without the tests, the daily spend cap's:
    # _spend_24h). Provider and Railway costs, no storage estimate.
    spent_24h = spend_since(day_ago, exclude_tests=exclude_tests)
    oldest = store.events(0, kinds=("spend",), limit=1)
    return {
        "note": "Estimates from backend/costs.py RATES — check provider prices.",
        "spend_last_24h_usd": round(spent_24h, 4),
        "spend_ledger_complete": bool(oldest) and oldest[0]["at"] <= day_ago,
        "active_last_24h_usd": round(active_24h, 4),
        "alert_usd_per_day": _spend_alert_usd(),
        "jobs": len(rows),
        "video_minutes": round(minutes, 2),
        "usd_total": round(spent, 4),
        "usd_per_video_minute": round(spent / minutes, 5) if minutes else None,
        "usd_per_video_minute_by_part": {
            k: round(v / minutes, 5) for k, v in parts.items()
        } if minutes else {},
        "rows": sorted(rows, key=lambda r: -r["usd_all_in"]),
    }


# ── Reliability metrics (the launch gates, PLAN_TECH §1.8) ────────────
# Analysis failures the video caused, not we: left out of the analysis
# success rate (they still show under by_code).
USER_CAUSED_CODES = frozenset({"no_speech", "no_audio", "no_video",
                               "video_too_short", "picture_too_large"})
# ...and unreadable_video when the worker said so (infra false: no
# picture ffmpeg can decode, pipeline.UnusableMediaError); with infra
# true it can be our ffmpeg failing every upload — counted, as /status
# does (_analyses_failing).
# Launch gates over the window (UX18): analysis ≥ 97 %, render ≥ 98 %,
# p50 of render wall time / video length ≤ 1.
METRIC_GATES = {"analysis_success": 0.97, "render_success": 0.98,
                "render_p50_ratio": 1.0}
_METRIC_EVENTS = ("analysis_done", "analysis_failed", "render_done",
                  "render_failed")


def _percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile (None for no values)."""
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, math.ceil(pct / 100 * len(ordered)) - 1))
    return ordered[k]


def _rate(ok: int, total: int) -> float | None:
    return round(ok / total, 4) if total else None


def metrics_summary(events: list[dict[str, Any]], *, days: float,
                    since: float, until: float) -> dict[str, Any]:
    """GET /admin/metrics from job_events rows ({kind, data, …})."""
    by_kind: dict[str, list[dict[str, Any]]] = {k: [] for k in _METRIC_EVENTS}
    for ev in events:
        if ev.get("kind") in by_kind:
            by_kind[ev["kind"]].append(ev.get("data") or {})

    def codes(rows: list[dict[str, Any]]) -> dict[str, int]:
        out: dict[str, int] = {}
        for d in rows:
            code = str(d.get("code") or "unknown")
            out[code] = out.get(code, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    a_ok = len(by_kind["analysis_done"])
    a_failed = by_kind["analysis_failed"]
    a_user = [d for d in a_failed if d.get("code") in USER_CAUSED_CODES
              or (d.get("code") == "unreadable_video"
                  and d.get("infra") is False)]
    a_counted = len(a_failed) - len(a_user)
    r_ok = by_kind["render_done"]
    r_failed = by_kind["render_failed"]

    def num(d: dict[str, Any], key: str) -> float | None:
        v = d.get(key)
        return float(v) if isinstance(v, (int, float)) and v == v else None

    ratios, work_ratios, walls = [], [], []
    for d in r_ok:
        wall, work, out = num(d, "wall_s"), num(d, "work_s"), num(d, "output_s")
        if wall is not None:
            walls.append(wall)
        if out and out > 0:
            if wall is not None:
                ratios.append(wall / out)
            if work is not None:
                work_ratios.append(work / out)

    def rounded(v: float | None, n: int = 3) -> float | None:
        return round(v, n) if v is not None else None

    analysis_rate = _rate(a_ok, a_ok + a_counted)
    render_rate = _rate(len(r_ok), len(r_ok) + len(r_failed))
    p50_ratio = rounded(_percentile(ratios, 50))

    def gate(name: str, value: float | None, higher_is_better: bool) -> dict:
        target = METRIC_GATES[name]
        ok = None if value is None else (
            value >= target if higher_is_better else value <= target)
        return {"target": target, "value": value, "ok": ok}

    return {
        "days": days,
        "since": since,
        "until": until,
        "analysis": {
            "done": a_ok,
            "failed": a_counted,
            "user_caused": len(a_user),
            "success_rate": analysis_rate,
            "by_code": codes(a_failed),
        },
        "render": {
            "done": len(r_ok),
            "failed": len(r_failed),
            "success_rate": render_rate,
            "by_code": codes(r_failed),
            # Wall time from POST /render (queue included) per second of
            # rendered video; work = from the render slot on.
            "p50_ratio": p50_ratio,
            "p90_ratio": rounded(_percentile(ratios, 90)),
            "p50_work_ratio": rounded(_percentile(work_ratios, 50)),
            "p50_wall_s": rounded(_percentile(walls, 50), 1),
            "p90_wall_s": rounded(_percentile(walls, 90), 1),
            "samples": len(ratios),
        },
        # Lost-edit reports come with the feedback table (UX11/UX20).
        "lost_edit_reports": None,
        "gates": {
            "analysis_success": gate("analysis_success", analysis_rate, True),
            "render_success": gate("render_success", render_rate, True),
            "render_p50_ratio": gate("render_p50_ratio", p50_ratio, False),
        },
    }


@app.get("/admin/metrics")
def admin_metrics(days: float = 14, include_tests: bool = False,
                  x_admin_token: str = Header(default="")):
    """Reliability over the last `days` (default 14, at most
    EVENTS_KEEP_DAYS): analysis and render success rates, render wall
    time per video second (p50 / p90) and the launch gates. From the
    job_events log, so deleted jobs still count; cost-test jobs are left
    out unless include_tests. Admin only (see /admin/costs)."""
    _require_admin(x_admin_token)
    if not days == days or days <= 0:  # NaN / zero / negative
        raise HTTPException(400, "days must be positive")
    days = min(float(days), EVENTS_KEEP_DAYS)
    until = time.time()
    since = until - days * 86400
    events = store.events(since, kinds=_METRIC_EVENTS)
    if not include_tests:
        events = [e for e in events if not (e.get("data") or {}).get("test")]
    return metrics_summary(events, days=days, since=since, until=until)


@app.get("/admin/queue")
def admin_queue(x_admin_token: str = Header(default="")):
    """The task queue (WP4): per kind queued / running / limit and the
    age of the oldest waiting task, the provider breakers, this
    process's leadership. Admin only (see /admin/costs)."""
    _require_admin(x_admin_token)
    return queue_stats()


# The limits GET /admin/capacity shows (as in effect: the env value, else
# the default the code uses).
_CAPACITY_LIMITS: dict[str, Callable[[], Any]] = {
    "CLEO_DISK_FACTOR": _disk_factor,
    "CLEO_DISK_MEZZ_MBPS": _disk_mezz_mbps,
    "CLEO_DISK_PREVIEW_MBPS": _disk_preview_mbps,
    "CLEO_MIN_FREE_GB": lambda: _MIN_FREE_BYTES / 1e9,
    "CLEO_MAX_UPLOAD_GB": _max_upload_gb,
    "CLEO_MAX_MINUTES": lambda: _max_minutes(light=False),
    "CLEO_MAX_MINUTES_LIGHT": lambda: _max_minutes(light=True),
    # With the task queue its own cap (taskq.max_queue: 500 with the
    # Modal executor), not the WP1 default.
    "CLEO_MAX_QUEUE": lambda: (taskq.max_queue() if taskq.enabled()
                               else _env_int("CLEO_MAX_QUEUE", 20)),
    "CLEO_MAX_ANALYZE": lambda: _ANALYZE_SLOTS.limit(),
    "CLEO_MAX_RENDER": lambda: _RENDER_SLOTS.limit(),
    "CLEO_MAX_ACTIVE_PER_USER": lambda: _env_int("CLEO_MAX_ACTIVE_PER_USER", 2),
    "CLEO_UPLOAD_INITS_PER_HOUR": _init_limit,
    "CLEO_MAX_REQUESTS_PER_MIN": lambda: _plain(_requests_per_min()),
    "CLEO_SAVE_MB_PER_MIN": lambda: _plain(_save_mb_per_min()),
    "CLEO_READ_MB_PER_MIN": lambda: _plain(_read_mb_per_min()),
    "CLEO_UPLOAD_ENTRY_TTL_S": _upload_entry_ttl_s,
    "CLEO_PROXY_CACHE_GB": lambda: _gb(_proxy_cache_limit()),
    "CLEO_UPLOAD_MODE": _upload_mode,
    "CLEO_TASK_QUEUE": lambda: taskq.enabled(),
}
# With the task queue (CLEO_TASK_QUEUE=1) these limit what runs at once
# instead of the WP1 slots CLEO_MAX_ANALYZE / CLEO_MAX_RENDER.
_QUEUE_LIMITS: dict[str, Callable[[], Any]] = {
    "CLEO_MAX_RUNNING_INGEST": lambda: taskq.running_limit("ingest"),
    "CLEO_MAX_RUNNING_RENDER": lambda: taskq.running_limit("render"),
}
# Whom a limit holds, where not every caller (ops-inspect prints it next
# to the value): the per-user cap counts signed-in users only — with
# accounts off nobody. A cap per address for anonymous visitors is left
# out on purpose: mobile carriers put many people behind one address
# (OPERATIONS.md).
_LIMIT_SCOPE = {"CLEO_MAX_ACTIVE_PER_USER": "signed_in_only"}


def limits_in_effect() -> dict[str, Any]:
    """GET /admin/capacity "limits": the CLEO_* limits as they hold now
    (the env value, else the default the code uses)."""
    queue = taskq.enabled()
    out = {k: f() for k, f in _CAPACITY_LIMITS.items()
           if not (queue and k in ("CLEO_MAX_ANALYZE", "CLEO_MAX_RENDER"))}
    if queue:
        out.update({k: f() for k, f in _QUEUE_LIMITS.items()})
    return out


_REFUSAL_FIELDS = ("where", "code", "cause", "status", "size_gb",
                   "seconds", "free_gb", "reserved_gb", "need_gb",
                   "n_upload", "n_analyze", "n_render", "who")


def _disk_of(path: Path) -> dict[str, Any]:
    try:
        u = shutil.disk_usage(path)
    except OSError as e:
        return {"error": type(e).__name__}
    return {"total_gb": _gb(u.total), "used_gb": _gb(u.used),
            "free_gb": _gb(u.free)}


def capacity_report(now: float | None = None) -> dict[str, Any]:
    """GET /admin/capacity: the numbers behind upload refusals."""
    now = time.time() if now is None else now
    try:
        same = os.stat(_TMP_ROOT).st_dev == os.stat(_WORK_ROOT).st_dev
    except OSError:
        same = None
    free, others = _INFLIGHT.room()
    room = free - others - _MIN_FREE_BYTES
    # What fits right now, for a 10-minute video of these sizes (1080p).
    fits = [{"size_gb": s, "minutes": 10,
             "need_gb": _gb(_disk_need(s * 1e9, 600)),
             "fits": _disk_need(s * 1e9, 600) <= room}
            for s in (0.5, 1, 2, 3, 4)]
    # Where an upload's analysis runs. "local": on this box, so it needs
    # room on this disk, and an upload too big for it alone gets 507
    # (fits_now). "modal": CLEO_EXECUTOR_INGEST=modal with the task queue,
    # so Railway never downloads the upload and this disk limits nothing
    # (_queue_disk_check).
    queue = taskq.enabled()
    ingest = taskq.executor("ingest") if queue else "local"
    work = {"queue": queue, "ingest": ingest,
            "max_queue": (taskq.max_queue() if queue
                          else _env_int("CLEO_MAX_QUEUE", 20)),
            "running_ingest": (taskq.running_limit("ingest") if queue
                               else _ANALYZE_SLOTS.limit()),
            "speech": ears.engine()}
    # Counts per code over each whole window (grouped in the database),
    # and the 50 newest refusals (newest first).
    by_code = {label: store.event_counts(now - span, "upload_refused",
                                         "code")
               for label, span in (("24h", 86400), ("7d", 7 * 86400))}
    events = store.events(now - EVENTS_KEEP_DAYS * 86400,
                          kinds=["upload_refused"], limit=50, newest=True)
    recent = [{"at": e["at"], "age_s": round(now - e["at"]),
               **{k: (e.get("data") or {}).get(k) for k in _REFUSAL_FIELDS}}
              for e in events]
    return {
        "tmp_root": {"same_disk_as_work_root": same, **_disk_of(_TMP_ROOT)},
        "work_root": _disk_of(_WORK_ROOT),
        "reserved_gb": _gb(others),
        "room_gb": _gb(room),
        "proxy_cache_gb": _gb(_proxy_cache_bytes()),
        "work": work,
        "fits_now": fits,
        "inflight": {**_INFLIGHT.counts(), "entries": _INFLIGHT.snapshot()},
        "init_rate": {"limit_per_hour": _init_limit(), **_INIT_RATE.stats()},
        # Refused since this process started, and how many addresses and
        # accounts are remembered.
        "ceilings": {
            "requests": {"refused": _REQUESTS.refused,
                         "addresses": _REQUESTS.keys(),
                         # by a ceiling of their own, at a full address
                         "people": _PEOPLE.keys()},
            "saves": {"refused": _SAVES.refused + _SAVES_ALL.refused,
                      "accounts": _SAVES.keys()},
            "reads": {"refused": _READS.refused + _LINK_READS.refused
                      + _LINK_READS_FROM.refused,
                      "accounts": _READS.keys()}},
        "limits": limits_in_effect(),
        "limit_scope": dict(_LIMIT_SCOPE),
        "refusals": {"by_code": by_code, "recent": recent},
        "database": _database_report(now),
        "storage_rule": _storage_rule_report(now),
        "places": _places(),
        # The providers' API keys of this process: ok / missing /
        # rejected / error / unchecked (backend/provider_keys.py); while
        # accounts are on also the sign-in service's.
        "keys": {**provider_keys.states(),
                 **({provider_keys.CLERK:
                     provider_keys.state(provider_keys.CLERK)}
                    if auth.auth_enabled() else {})},
    }


def _places() -> dict[str, str | None]:
    """The regions this deployment stands in (codes of Railway and
    Cloudflare): the page that tells customers where their data is names
    the country (backend/terms_text.py DATA_PAGE)."""
    out = {"api": (os.environ.get("RAILWAY_REPLICA_REGION", "").strip()
                   .lower().replace("-", "_") or None)}
    if storage.r2_available():
        for name, bucket in (("media", storage.bucket),
                             ("backups", storage.backup_bucket)):
            try:
                out[name] = storage.location(bucket())
            except Exception as e:  # never fail the report over it
                out[name] = type(e).__name__
    return out


def _database_report(now: float) -> dict[str, Any]:
    """Which database, its backups (backend/pg_backup.report) and the
    SQLite file from before the cutover (db.sqlite_copy)."""
    from backend import pg_backup
    try:
        out = pg_backup.report(now)
    except Exception as e:  # never fail the capacity report over it
        return {"error": type(e).__name__}
    try:
        out["sqlite_copy"] = db.sqlite_copy(now)
    except Exception as e:
        out["sqlite_copy"] = {"error": type(e).__name__}
    return out


@app.get("/admin/capacity")
def admin_capacity(request: Request, x_admin_token: str = Header(default="")):
    """Why uploads are refused: disk total / free of CLEO_TMP_ROOT (and
    the work root), what the jobs in flight reserve, what a 10-minute
    upload of 0.5–4 GB needs and whether it fits now, the _Inflight
    entries (kind, age, reservation, thread), the multipart-init rate
    state, the CLEO_* limits in effect, the newest 50 upload_refused
    events with counts per code, and the database with its nightly
    backups (counts and ages). Admin only (see /admin/costs);
    .github/workflows/ops-inspect.yml prints it.

    `caller_address`: what kind of address this very request carries in
    X-Real-IP, and which it comes from (limits.kind_of_address). Ops inspect
    sends a made-up X-Real-IP along: "public" here says that the edge put
    the visitor's own in its place."""
    _require_admin(x_admin_token)
    peer = request.client.host if request.client else None
    return {**capacity_report(), "caller_address": {
        "x_real_ip": limits.kind_of_address(request.headers.get("x-real-ip")),
        "connection": limits.kind_of_address(peer)}}


@app.post("/admin/sentry-test")
def admin_sentry_test(x_admin_token: str = Header(default="")):
    """Send a test error to Sentry — the check that error reports arrive
    after SENTRY_DSN was set. {"sentry": false} while it is off."""
    _require_admin(x_admin_token)
    on = observability.enabled()
    if on:
        observability.capture(
            RuntimeError("CleoCuts test error (POST /admin/sentry-test)"),
            phase="sentry_test")
    return {"sentry": on, "release": observability.release()}


# The owner's admin API (backend/admin_api.py: the dashboard's overview,
# beta list, users, videos), behind the owner's sign-in or the token.
app.include_router(admin_api.router)
# Orders, changes of plan, cancelling and withdrawing, and the owner's side
# of them: 404 billing_disabled on every route while billing is off
# (backend/contract_deps.py), but for deleting an account.
for _part in (orders_api, change_api, contract_api, admin_contracts,
              admin_credits, admin_accounts):
    app.include_router(_part.router)


@app.delete("/jobs/{job_id}")
def delete_job(job_id: str, user: User | None = Depends(current_user)):
    """Delete a project and all its files right away (user request) — in
    every state, also while Cleo works on it: its analysis or render
    stops and stores nothing more. A thread of this process (WP1) stops
    at its next check (_note_deleted), a task queue worker on its next
    heartbeat (its task goes with the row: fenced out), an analysis on
    Modal is cancelled; one waiting in line leaves it once its turn
    comes (no job any more). What a put already under way stores after
    the GC goes in a second pass (_delete_job `late`). The minutes stay
    charged, as for any delete."""
    _delete_now(get_owned_job(job_id, user, TRANSCRIPT))
    return {"deleted": job_id}


def _delete_now(job: Job) -> None:
    """Delete a project in whatever state it is: DELETE /jobs/{id} and the
    deletion of its account (delete_user_media)."""
    late = _may_be_worked_on(job)
    _note_deleted(job.id)
    try:
        _delete_job(job, late=late)
    except BaseException:
        _forget_deleted(job.id)   # the row is still there
        raise
    # Waiting in line here (WP1): it leaves the line now, not when its
    # turn comes, and with it what it holds for admission (_INFLIGHT:
    # its owner's jobs in flight, the queue cap, its disk reservation).
    # (Its worker's own release follows; it is idempotent.)
    if _ANALYZE_SLOTS.withdraw(job.id) | _RENDER_SLOTS.withdraw(job.id):
        _INFLIGHT.release(job.id)


def _may_be_worked_on(job: Job) -> bool:
    """Might something still store files of `job`: an analysis or a
    render (running or in line; a thread here, a task queue worker), a
    speculative render? Can't tell (the database): yes — the second GC
    pass of a delete costs one LIST."""
    if job.status in RUNNING_STATUSES:
        return True
    if isinstance(job.spec, dict) and job.spec.get("status") == "running":
        return True
    with _active_lock:
        if job.id in _active_jobs:
            return True
    if job.id in _INFLIGHT.job_ids():
        return True
    if not taskq.enabled():
        return False
    try:
        return any(t.state in taskq.ACTIVE_STATES
                   for t in _tasks().for_job(job.id))
    except Exception as e:
        print(f"[job {job.id}] its tasks unknown ({e}): deleting it as "
              "if one ran", flush=True)
        return True


@app.get("/jobs/{job_id}/subtitles", dependencies=_IN_TURN)
def get_subtitles(job_id: str, request: Request,
                  user: User | None = Depends(current_user)):
    """Subtitles produced by analyze, for the review editor. An empty 304
    while nothing has changed (_unchanged)."""
    if (same := _unchanged(job_id, user, request)) is not None:
        return same
    job = get_owned_job(job_id, user,
                        transcript_but("subtitles", "edited_phrases"))
    if job.status != "awaiting_review":
        raise HTTPException(409, f"job not ready for review (status={job.status})")
    return JSONResponse({
        "subtitles": job.subtitles,
        "language": job.language,
        # Transcript as edited in review, if the user changed anything.
        "phrases": job.edited_phrases,
        # Its revision (the client's ms timestamp of that save, 0 = none):
        # the v2 editor compares it with the edit doc's rev to tell a
        # newer v1 edit from an older one (UX8, web state/reconcile.ts).
        "phrases_rev": job.edited_phrases_rev or 0,
    }, headers=_row_headers(job))


# ── Media routes ─────────────────────────────────────────────────────
# media_user (header, or the ?t= day token; download_user: or the
# project's own) → get_owned_job (404 for other people's jobs) → the
# object: with media in R2 a 307 to a presigned GET (same URL all UTC day,
# valid ≥ 24 h; Range works there; no media bytes pass through the API),
# with local media a FileResponse.
# Jobs from before the media keys are still served from their local
# files.


def _media_store(job: Job) -> str:
    """The job's store (media.store_of); 503 storage_unavailable when its
    media is in R2 but R2_* are missing / incomplete: never answer from
    the local disk instead."""
    where = media.store_of(job)
    if where == "r2" and not storage.r2_available():
        print(f"[media] job {job.id} has its media in R2, but R2 is not "
              "configured (R2_* env vars)", flush=True)
        raise ApiRefusal(503, "storage_unavailable",
                         headers={"Retry-After": "60"})
    return where


def _media(job: Job, key: str, media_type: str, not_ready: str,
           download_name: str | None = None,
           cache: str | None = None,
           miss_headers: dict[str, str] | None = None):
    """`key` of `job`, from the job's store (media.store_of). A local
    object that is missing: 409 `not_ready`, with `miss_headers`."""
    where = _media_store(job)
    try:
        return media.media_response(key, media_type=media_type,
                                    download_name=download_name, cache=cache,
                                    store=where)
    except FileNotFoundError:
        raise HTTPException(409, not_ready, headers=miss_headers)


@app.get("/jobs/{job_id}/proxy-video")
def proxy_video(job_id: str, user: User | None = Depends(media_user)):
    """The proxy: the whole normalized source at ≤ 720p and ≤ 30 fps
    (seconds = source seconds), which the editor and the project page play
    and cut client-side with direct playback on (media.proxy_playback).
    404 proxy_not_ready without it, or without a proxy: they then play
    preview-video."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if not media.proxy_playback():
        raise HTTPException(404, "proxy_not_ready")
    if job.proxy_key:
        return _media(job, job.proxy_key, "video/mp4", "proxy_not_ready",
                      cache="private, max-age=86400")
    if job.normalized_path:
        legacy = Path(job.normalized_path).with_name(pipeline.PROXY_NAME)
        if legacy.is_file():
            return FileResponse(path=str(legacy), media_type="video/mp4",
                                headers={"Accept-Ranges": "bytes",
                                         "Cache-Control":
                                         "private, max-age=86400"})
    raise HTTPException(404, "proxy_not_ready")


@app.get("/jobs/{job_id}/preview-video")
async def preview_video(job_id: str, v: str | None = None,
                        user: User | None = Depends(media_user)):
    """The cut preview (segments concatenated, no captions) —
    preview/v{n}.mp4. Range works (FileResponse, or R2 behind the 307).

    `?v=n` (the preview_version the client maps through its
    preview_segments): exactly that version, never another — the current
    one, or an older one still stored (a superseded version is kept a
    day, _SUPERSEDED_KEEP_S), so a player keeps streaming the file it
    has the mapping for while newer versions arrive; 409
    preview_not_ready {preview_version} when it isn't stored (any more,
    or not yet). Without `?v=`: the current one.

    A preview that doesn't show the stored timeline and isn't being
    built (proxy playback skips the rebuilds, _preview_needed) is built
    now in the background; this request still gets the version asked
    for (GET /jobs/{id} shows the new one when it is there) — unless
    the job has no preview at all (the analysis made none: the editor
    plays the proxy, pipeline.first_preview_wanted): then the one being
    built is the first, and this request waits for it and gets it
    (_await_first_preview), so a player that falls back to the preview
    has something to play. `?v=0` (the version GET /jobs/{id} names
    until then) is that first preview, v1, from then on. (Async: a
    waiting request holds no worker thread.)"""
    job = await run_in_threadpool(get_owned_job, job_id, user, TRANSCRIPT)
    await run_in_threadpool(_build_stored_preview, job)
    if (not (job.preview_key or job.preview_path)
            and _version_of(v) in (None, int(job.preview_version or 0))):
        job = await _await_first_preview(job)
    return await run_in_threadpool(_preview_response, job, v)


# How long GET /preview-video waits for a job's first preview, and how
# often it looks.
_FIRST_PREVIEW_POLL_S = 0.2
# Not there by then, others are built first: ask again after this long.
_PREVIEW_RETRY_S = 10


def _first_preview_wait_s() -> float:
    """CLEO_FIRST_PREVIEW_WAIT_S (default 120 s; the encode of a 3 min
    phone clip takes a few seconds)."""
    return max(0.0, _env_float("CLEO_FIRST_PREVIEW_WAIT_S", 120.0))


async def _await_first_preview(job: Job) -> Job:
    """`job` once it has a preview: one with none at all (its analysis
    made none) whose player fell back to the preview. Waits while a
    build is queued or running — starting one when none is and the
    stored timeline has no preview yet (_build_stored_preview: not
    after a failure for it) — at most _first_preview_wait_s(). Returns
    the job as it is then; still without a preview, the answer is 409
    preview_not_ready with its preview_status (_preview_response).

    Whether to start one is decided on the job as stored at that moment
    (a build that just ended has stored its preview or its failure
    before it stops counting in _PREVIEW_BUILDS): a stale read never
    starts a second encode after a failed one. One that a parallel
    request started meanwhile is waited for like our own."""
    async def now() -> Job:
        got = await run_in_threadpool(store.get, job.id, TRANSCRIPT)
        if got is None:
            raise HTTPException(404, "job not found")
        return got
    end = time.monotonic() + _first_preview_wait_s()
    cur = job
    while not (cur.preview_key or cur.preview_path):
        if not _PREVIEW_BUILDS.get(job.id):
            cur = await now()
            if cur.preview_key or cur.preview_path:
                break
            if (not await run_in_threadpool(_build_stored_preview, cur)
                    and not _PREVIEW_BUILDS.get(job.id)):
                # None on its way: it failed, the job isn't editable, or a
                # parallel request's was over before we looked. The job
                # as it is now says which.
                cur = await now()
                break
        if time.monotonic() >= end:
            break
        # (Nothing to read before the build is over.)
        await asyncio.sleep(_FIRST_PREVIEW_POLL_S)
    return cur


def _version_of(v: str | None) -> int | None:
    try:
        n = int(str(v).strip()) if v is not None else None
    except ValueError:
        return None   # a cache-buster of an old client: the current one
    return n


def _preview_response(job: Job, v: str | None):
    cur = int(job.preview_version or 0)
    want = _version_of(v)
    if job.preview_key:
        if want == 0:
            # Version 0 is what GET /jobs/{id} names before a job's first
            # preview exists (its analysis made none: proxy playback). A
            # player that opened the job then streams the first one, v1:
            # every range request of that src the same file.
            want = 1
        if want is None or want == cur:
            # A version's key never changes content: cacheable as such
            # when asked by version (local files; R2 has its 307).
            return _media(job, job.preview_key, "video/mp4",
                          "preview video not ready",
                          cache="no-cache" if want is None
                          else "private, max-age=86400, immutable")
        key = f"{media.job_prefix(job.id)}preview/v{want}.mp4"
        if 0 < want < cur and media.exists(key, store=media.store_of(job)):
            return _media(job, key, "video/mp4", "preview video not ready",
                          cache="private, max-age=86400, immutable")
        raise ApiRefusal(409, "preview_not_ready", preview_version=cur)
    if want not in (None, cur):
        raise ApiRefusal(409, "preview_not_ready", preview_version=cur)
    # Legacy job: prefer the cut preview, fall back to the normalized file.
    path = job.preview_path if job.preview_path else job.normalized_path
    if not path or not Path(path).exists():
        # The first preview still isn't there (_await_first_preview): it
        # says why, and when to ask again while one is being built.
        state = _preview_fields(job)
        raise ApiRefusal(
            409, "preview_not_ready", preview_version=cur, **state,
            headers={"Retry-After": str(_PREVIEW_RETRY_S)}
            if state["preview_status"] == "building" else None)
    return FileResponse(
        path=path,
        media_type="video/mp4",
        # The file is rebuilt in place on every edit; make the browser
        # revalidate instead of reusing a stale copy on re-entry.
        headers={"Accept-Ranges": "bytes", "Cache-Control": "no-cache"},
    )


@app.post("/jobs/{job_id}/preview")
def post_preview(job_id: str, user: User | None = Depends(current_user)):
    """Build the cut preview of the stored timeline now (the editor's
    "Retry" after preview_status "failed", or a player that needs the
    preview while it is "stale"): started in the background unless it is
    ready or already being built. Answers {preview_status, preview_error,
    preview_version, preview_segments} at once."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if job.status != "awaiting_review":
        raise HTTPException(409, f"job not in review state (status={job.status})")
    if not job.has_mezz():
        raise HTTPException(410, "normalized video no longer on disk")
    if _preview_fields(job)["preview_status"] == "failed":
        # a retry: the failure no longer stops a build
        store.update(job_id, preview_error=None)
        _count_save(who, job_id)
        job = store.get(job_id, TRANSCRIPT)
        if job is None:
            raise HTTPException(404, "job not found")
    fields = (_BUILDING if _build_stored_preview(job)
              else _preview_fields(job))
    d = job.to_dict()
    return JSONResponse({"preview_version": d["preview_version"],
                         "preview_segments": d["preview_segments"], **fields})


# Per-job ordering for timeline saves. Each /edit-segments request gets
# a sequence number and stores its segments under _EDIT_GUARD, so the
# newest request always wins even when several run at once. Preview
# rebuilds are serialized per job and skipped when a newer request has
# already arrived (it will rebuild instead). Both are process memory
# (one worker, DEPLOY.md 8.1): across processes the save ORDER isn't
# kept — but every read-modify-write of the job itself (merged
# settings, preview_version + 1, the phrases revision check) runs in
# store.modify, under the row lock, so no process loses another's write.
_EDIT_GUARD = threading.Lock()
_EDIT_SEQ: dict[str, int] = {}
_PREVIEW_LOCKS: dict[str, asyncio.Lock] = {}

# Preview rebuilds (an ffmpeg encode each) run here, behind async
# handlers: waiting saves hold no threadpool token, so a burst of edits
# can't starve every other request (42 concurrent saves used to take
# /health to 54 s).
_REBUILD_POOL = ThreadPoolExecutor(
    max_workers=max(1, _env_int("CLEO_REBUILD_WORKERS", 2)),
    thread_name_prefix="rebuild")


def _preview_lock(job_id: str) -> asyncio.Lock:
    """Per-job rebuild lock. Only used on the preview loop — no
    _EDIT_GUARD here, that one is held across DB writes; setdefault is
    atomic."""
    return _PREVIEW_LOCKS.setdefault(job_id, asyncio.Lock())


# Every preview build runs on this event loop (a thread of its own),
# not on the request's: a save is answered while its build goes on, a
# request that is cancelled or ends leaves the build — and the job's
# lock — to finish there, and the per-job locks never meet a second
# loop. The encodes themselves run in _REBUILD_POOL.
_PREVIEW_LOOP: asyncio.AbstractEventLoop | None = None
_PREVIEW_LOOP_GUARD = threading.Lock()


def _preview_loop() -> asyncio.AbstractEventLoop:
    global _PREVIEW_LOOP
    with _PREVIEW_LOOP_GUARD:
        if _PREVIEW_LOOP is None or _PREVIEW_LOOP.is_closed():
            loop = asyncio.new_event_loop()
            threading.Thread(target=loop.run_forever, name="preview-loop",
                             daemon=True).start()
            _PREVIEW_LOOP = loop
        return _PREVIEW_LOOP


async def _off_loop(fn, *args):
    """fn(*args) in the default thread pool, from the preview loop."""
    return await asyncio.get_running_loop().run_in_executor(None, fn, *args)


def _preview_source(normalized_path: str | None) -> str | None:
    """What previews are cut from: the 720p proxy when the pipeline made
    one (backend.pipeline.preview_source), else the normalized source.
    None for a job with media keys: _rebuild_preview then takes it from
    the proxy cache (_cached_proxy), in the rebuild pool."""
    if not normalized_path:
        return None
    fn = getattr(pipeline, "preview_source", None)
    if fn is not None:
        try:
            src = fn(normalized_path)
            if src:
                return str(src)
        except Exception as e:
            print(f"[preview] preview_source failed: {type(e).__name__}", flush=True)
    return normalized_path


def _job_preview_source(job: Job) -> str | None:
    """A local file previews of `job` are cut from, or None:
    _rebuild_preview gets the source itself (in the pool, from the
    proxy cache). While the job has no proxy_key, a legacy job's local
    720p proxy (or normalized file) is still preferred — also after the
    lazy mezz backfill of its first render, which would otherwise make
    every rebuild download the full-resolution mezz."""
    if job.proxy_key or not job.normalized_path:
        return None
    local = Path(job.normalized_path)
    if job.mezz_key:
        proxy = local.with_name(pipeline.PROXY_NAME)
        if proxy.is_file():
            return str(proxy)
        return str(local) if local.is_file() else None
    return _preview_source(job.normalized_path)


def _preview_shows(job: Job | None, segments, effects) -> bool:
    """Does the job's stored preview already show `segments` with
    `effects` baked in (_preview_effects)? Then a save of them — a
    speed change (the player applies it), an undo back to the built
    cut, the same list again — needs no encode."""
    if job is None or not job.preview_segments or not (
            job.preview_key or job.preview_path):
        return False
    shown = [[float(a), float(b)] for a, b in job.preview_segments]
    return (shown == [[float(a), float(b)] for a, b in segments]
            and (job.preview_effects or None) == (effects or None))


# Why a preview rebuild failed (Job.preview_error["code"], GET /jobs/{id}
# preview_error): the client says "Preview couldn't update" and offers a
# retry; the log line has these and numbers only (no ffmpeg text, no
# paths).
PREVIEW_ERROR_CODES = ("source_missing", "encode_failed", "storage_failed",
                       "job_changed", "internal")


class PreviewMoved(RuntimeError):
    """The job is gone, or its media moved to another store, while its
    preview was being built: nothing was stored."""


def _preview_error_code(e: BaseException) -> str:
    if isinstance(e, PreviewMoved):
        return "job_changed"
    if isinstance(e, FileNotFoundError):
        return "source_missing"
    if (isinstance(e, (MediaTransferError, ConnectionError, TimeoutError))
            or type(e).__module__.split(".")[0] in ("botocore", "boto3")):
        return "storage_failed"
    if isinstance(e, (RuntimeError, ValueError, subprocess.SubprocessError)):
        return "encode_failed"
    if isinstance(e, OSError):
        return "storage_failed"
    return "internal"


async def _rebuild_in_pool(job_id: str, source: str | None, segments,
                           seq: int | None = None,
                           effects: list[dict] | None = None
                           ) -> tuple[bool, bool, str | None]:
    """_rebuild_preview in _REBUILD_POOL, one at a time per job.
    With `seq`, skipped when a newer /edit-segments save arrived.
    `effects`: what the preview bakes in (_preview_effects; None: none).
    No encode when the stored preview already shows exactly this
    (_preview_shows, checked under the job's lock: a rebuild still
    running for an older save is waited for first).
    Returns (built or already shown, superseded, failure code or None);
    a failure is logged with numbers only.

    The job's lock is held until the encode really ends, even if the
    request is cancelled meanwhile: two rebuilds of one job must never
    overlap (preview.mp4 and preview_segments would disagree)."""
    lock = _preview_lock(job_id)
    await lock.acquire()
    try:
        # A plain read (atomic in CPython): seqs only grow, and a save
        # that increments it after this check rebuilds after us.
        if seq is not None and _EDIT_SEQ.get(job_id) != seq:
            lock.release()
            return False, True, None
        if _preview_shows(await _off_loop(store.get, job_id, TRANSCRIPT),
                          segments, effects):
            lock.release()
            return True, False, None
        args = (job_id, source, segments) + (() if effects is None else (effects,))
        started = time.monotonic()
        fut = asyncio.get_running_loop().run_in_executor(
            _REBUILD_POOL, _rebuild_preview, *args)
    except BaseException:
        lock.release()
        raise

    def _done(f: asyncio.Future) -> None:
        lock.release()
        if not f.cancelled():
            f.exception()  # retrieved: no "never retrieved" warning
    fut.add_done_callback(_done)
    try:
        await asyncio.shield(fut)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        code = _preview_error_code(e)
        seconds = sum(float(b) - float(a) for a, b in segments)
        print(f"[preview] rebuild failed: job={job_id} code={code} "
              f"error={type(e).__name__} segments={len(segments)} "
              f"seconds={seconds:.1f} "
              f"elapsed={time.monotonic() - started:.1f}", flush=True)
        return False, False, code
    return True, False, None


def _stored_baked(job: Job) -> list[dict] | None:
    """What a preview of the job's stored timeline bakes in
    (_preview_effects of its segment_effects; None: nothing)."""
    effects = (job.settings or {}).get("segment_effects")
    if not isinstance(effects, list) or len(effects) != len(job.segments or []):
        return None
    try:
        return _preview_effects([{
            "speed": _effect(e.get("speed"), 1.0, 0.25, 4.0),
            "fadeIn": _effect(e.get("fadeIn"), 0.0, 0.0, 2.0),
            "fadeOut": _effect(e.get("fadeOut"), 0.0, 0.0, 2.0),
            "volume": _effect(e.get("volume"), 1.0, 0.0, 2.5)}
            for e in effects])
    except AttributeError:   # not a list of objects
        return None


# Preview builds this process has queued or running, per job: GET
# /jobs/{id} says "building" while one is.
_PREVIEW_BUILDS: dict[str, int] = {}
_PREVIEW_BUILDS_GUARD = threading.Lock()


def _count_build(job_id: str, step: int) -> None:
    with _PREVIEW_BUILDS_GUARD:
        n = _PREVIEW_BUILDS.get(job_id, 0) + step
        if n > 0:
            _PREVIEW_BUILDS[job_id] = n
        else:
            _PREVIEW_BUILDS.pop(job_id, None)


# preview_status of an answer that has just started a build. The job in it was
# read before: a build that is over by now (it can fail at once) isn't there.
_BUILDING: dict[str, Any] = {"preview_status": "building",
                             "preview_error": None}


def _preview_needed(job: Job) -> bool:
    """Does anything need the job's cut preview rebuilt after a timeline
    save? Not when the editor plays the proxy (Job.plays_proxy) — it
    follows the edit list itself, and no export, share or download reads
    preview.mp4; GET /preview-video or POST /jobs/{id}/preview builds it
    then, on the first request for it (a player fallen back to preview
    mode, a tab with a website from before that plays no fast video's
    proxy)."""
    return not job.plays_proxy()


def _preview_fields(job: Job) -> dict[str, Any]:
    """preview_status of GET /jobs/{id} (and the /edit-segments answer):
    "building" a rebuild is queued or running (for this timeline, or an
               older one first): poll GET /jobs/{id} — preview_version
               grows with every one stored
    "ready"    preview_version shows the stored timeline (preview_segments
               = the clips, its volume and fades baked; the player applies
               the speed), and nothing is about to replace it
    "failed"   the rebuild for the stored timeline failed (preview_error:
               PREVIEW_ERROR_CODES) — POST /jobs/{id}/preview retries
    "stale"    none is being built (proxy playback skips it, or the
               server restarted meanwhile): GET /preview-video or POST
               /jobs/{id}/preview starts one
    The preview on screen is always the one preview_segments describe."""
    if _PREVIEW_BUILDS.get(job.id):
        status = "building"
    elif _preview_shows(job, job.segments, _stored_baked(job)):
        status = "ready"
    elif (isinstance(job.preview_error, dict)
          and float(job.preview_error.get("rev") or 0) == float(job.edit_rev or 0)):
        status = "failed"
    else:
        status = "stale"
    return {"preview_status": status,
            "preview_error": (job.preview_error or {}).get("code")
            if status == "failed" else None}


def _note_preview_failure(job_id: str, code: str, rev: float | None) -> None:
    def _set(cur: Job) -> dict:
        return {"preview_error": {"code": code, "at": round(time.time(), 3),
                                  "rev": float(cur.edit_rev or 0)
                                  if rev is None else float(rev)}}
    try:
        store.modify(job_id, _set)
    except Exception as e:  # best effort: the log line has it anyway
        print(f"[preview] could not record a failure for {job_id}: "
              f"{type(e).__name__}", flush=True)


async def _tracked_rebuild(job_id: str, source: str | None, segments,
                           seq: int | None = None,
                           effects: list[dict] | None = None,
                           rev: float | None = None) -> tuple[bool, bool]:
    """_rebuild_in_pool on the preview loop, counted in _PREVIEW_BUILDS
    while it is queued or running; a failure is stored on the job
    (preview_error, for `rev`: the timeline revision it was built for).
    (built or already shown, superseded). Awaitable from any loop."""
    return await asyncio.wrap_future(
        _submit_build(job_id, source, segments, seq, effects, rev))


def _submit_build(job_id: str, source: str | None, segments,
                  seq: int | None, effects: list[dict] | None,
                  rev: float | None):
    """Queue a build on the preview loop; its concurrent.futures.Future
    (of (ok, superseded))."""
    _count_build(job_id, +1)   # now: a GET right after already says so

    async def run() -> tuple[bool, bool]:
        ok, superseded, code = await _rebuild_in_pool(
            job_id, source, segments, seq=seq, effects=effects)
        if code is not None:
            await _off_loop(_note_preview_failure, job_id, code, rev)
        return ok, superseded
    try:
        fut = asyncio.run_coroutine_threadsafe(run(), _preview_loop())
    except BaseException:
        _count_build(job_id, -1)
        raise
    fut.add_done_callback(lambda _f: _count_build(job_id, -1))
    return fut


def _settle_preview_builds(timeout: float) -> bool:
    """Wait (up to `timeout` s) until no preview build is queued or
    running. True when none is."""
    end = time.monotonic() + timeout
    while _PREVIEW_BUILDS:
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


def _start_preview_build(job_id: str, source: str | None, segments,
                         seq: int | None = None,
                         effects: list[dict] | None = None,
                         rev: float | None = None) -> None:
    """A build in the background: nothing waits for it; GET /jobs/{id}
    follows it (preview_status)."""
    fut = _submit_build(job_id, source, segments, seq, effects, rev)

    def done(f) -> None:
        if not f.cancelled() and f.exception() is not None:
            print(f"[preview] background build of {job_id} ended: "
                  f"{type(f.exception()).__name__}", flush=True)
    fut.add_done_callback(done)


def _build_stored_preview(job: Job) -> bool:
    """Start a background build of the job's stored timeline when its
    preview is "stale" (not shown, not building, not failed for this
    rev) and it can be edited. True when one was started."""
    if (job.status != "awaiting_review" or not job.segments
            or not job.has_mezz()
            or _preview_fields(job)["preview_status"] != "stale"):
        return False
    segments = [(float(a), float(b)) for a, b in job.segments]
    _start_preview_build(job.id, _job_preview_source(job), segments,
                         seq=_EDIT_SEQ.get(job.id), effects=_stored_baked(job),
                         rev=float(job.edit_rev or 0))
    return True


def _exact_fps(fps: float) -> float:
    """The exact rate of a stored mezz_fps (rounded to 4 decimals):
    29.97 → 30000/1001 (also 23.976, 59.94, …), 30.0002 → 30. The twin of
    the web's timeline/mechanics.ts exactFps."""
    ntsc = round(fps * 1.001)
    if (ntsc in (24, 30, 48, 60, 120) and abs(fps * 1.001 - ntsc) < 0.002
            and abs(fps - ntsc) > 0.01):
        return ntsc * 1000 / 1001
    whole = round(fps)
    return float(whole) if abs(fps - whole) < 0.002 else fps


def _edit_edge(x: float, fps: float | None) -> float:
    """A clip edge as stored by /edit-segments: rounded to ms, except an
    edge exactly on a frame boundary k / fps of the job's mezz (the v2
    editor's released trim, UX10 review 13), which is kept as sent: only
    k / fps itself starts both the v1 burn (MoviePy) and the v2 render
    on frame k (tests/captions/test_frame_edges.py)."""
    if fps and fps > 0:
        f = _exact_fps(float(fps))
        k = round(x * f)
        if k > 0 and abs(x - k / f) < 1e-7:
            return k / f
    return round(x, 3)


def _effect(value, default: float, lo: float, hi: float) -> float:
    """Parse one effect value. Only a missing value means "default" —
    `x or default` used to turn volume 0 (mute) into 1.0."""
    if value is None or value == "":
        return default
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v:  # NaN
        return default
    return max(lo, min(hi, v))


def _preview_effects(effects: list[dict]) -> list[dict] | None:
    """What the server preview bakes in of the clips' effects
    (pipeline._ffmpeg_cuts_preview): volume and fades — with the speed,
    which sets a fade's length in source time (the preview plays at 1x,
    the player applies the speed itself). None when every clip plays as
    cut."""
    out: list[dict] = []
    baked = False
    for e in effects:
        fades = e["fadeIn"] > 0 or e["fadeOut"] > 0
        baked = baked or fades or e["volume"] != 1.0
        out.append({"volume": e["volume"], "fadeIn": e["fadeIn"],
                    "fadeOut": e["fadeOut"],
                    "speed": e["speed"] if fades else 1.0})
    return out if baked else None


def _timeline_revs(payload: dict) -> tuple[float, float] | None:
    """(base_rev, rev) of an /edit-segments save; None for a client that
    sends neither (it overwrites, as before). 400 bad_rev when one is
    missing or not a number."""
    if "base_rev" not in payload and "rev" not in payload:
        return None
    revs = (payload.get("base_rev"), payload.get("rev"))
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and math.isfinite(v) for v in revs):
        raise ApiRefusal(400, "bad_rev")
    return float(revs[0]), float(revs[1])


def _server_rev(cur: float) -> float:
    """A rev for a save that brought none: newer than `cur` and than any
    rev a client made before now (µs timestamps, docSave.ts uniqueRev)."""
    return float(max(math.floor(cur) + 1, int(time.time() * 1e6)))


# ── Editor preview rebuilds (§9 of WP3: only while /edit-segments still
# rebuilds server-side; WP5's editor plays the proxy instead) ────────
# The source comes from a local LRU cache of proxies
# (CLEO_TMP_ROOT/proxy-cache/{id}.mp4, filled from proxy_key, else
# mezz_key, on a miss; _proxy_cache_limit); the preview is put
# together in the job's workspace from the one before it (backend/recut.py;
# else encoded whole) and stored as preview/v{n+1}.mp4; one write then
# points the job at it; the old version is deleted a day later (media_gc).
# The newest stays in the cache, {id}.{hash of its key}.mp4: the next edit
# starts from it.

_PROXY_CACHE_LOCKS: dict[str, threading.Lock] = {}
_PROXY_CACHE_GUARD = threading.Lock()
# Job ids whose cached proxy an ffmpeg call is reading right now (count
# of readers, under _PROXY_CACHE_GUARD): never deleted from under it.
_PROXY_IN_USE: dict[str, int] = {}


@contextmanager
def _proxy_in_use(job_id: str):
    """Around _cached_proxy + the ffmpeg call reading it: the cached file
    stays (_proxy_cache_reclaim / _proxy_cache_trim skip it)."""
    with _PROXY_CACHE_GUARD:
        _PROXY_IN_USE[job_id] = _PROXY_IN_USE.get(job_id, 0) + 1
    try:
        yield
    finally:
        with _PROXY_CACHE_GUARD:
            n = _PROXY_IN_USE.get(job_id, 0) - 1
            if n > 0:
                _PROXY_IN_USE[job_id] = n
            else:
                _PROXY_IN_USE.pop(job_id, None)


def _proxy_busy(path: Path) -> bool:
    with _PROXY_CACHE_GUARD:
        return _PROXY_IN_USE.get(_cached_job(path), 0) > 0


def _cached_job(path: Path) -> str:
    """The project a file of the cache belongs to: {id}.mp4 its proxy,
    {id}.{hash}.mp4 a preview of it."""
    return path.name.split(".", 1)[0]


def _proxy_cache_dir() -> Path:
    return _TMP_ROOT / "proxy-cache"


def _proxy_cache_lock(job_id: str) -> threading.Lock:
    with _PROXY_CACHE_GUARD:
        return _PROXY_CACHE_LOCKS.setdefault(job_id, threading.Lock())


def _proxy_cache_drop(job_id: str) -> None:
    (_proxy_cache_dir() / f"{job_id}.mp4").unlink(missing_ok=True)
    _drop_cached_previews(job_id)
    with _PROXY_CACHE_GUARD:
        _PROXY_CACHE_LOCKS.pop(job_id, None)


# The cache's share of the disk it is on, at most. The live server's has
# 4.8 GB: with the 5 GB of the setting alone the cache filled it, and once
# it was full every further preview failed.
_PROXY_CACHE_SHARE = 0.4


def _proxy_cache_limit() -> float:
    """Bytes the cache may hold: CLEO_PROXY_CACHE_GB (default 5), and no
    more than _PROXY_CACHE_SHARE of its disk."""
    return min(_env_float("CLEO_PROXY_CACHE_GB", 5) * 1e9,
               _PROXY_CACHE_SHARE * shutil.disk_usage(_TMP_ROOT).total)


def _proxy_cache_trim(keep: Path, room: float = 0.0) -> int:
    """Oldest (mtime) first until the cache, with `room` bytes more, fits
    _proxy_cache_limit. Returns the bytes freed."""
    files = _proxy_cache_files()
    over = sum(size for _, size, _ in files) + room - _proxy_cache_limit()
    freed = 0
    for _, size, path in files:
        if freed >= over:
            break
        if path == keep or _proxy_busy(path):
            continue
        path.unlink(missing_ok=True)
        freed += size
    return freed


def _proxy_cache_files() -> list[tuple[float, int, Path]]:
    """(mtime, size, path) of the cached proxies, oldest first."""
    out = []
    try:
        paths = list(_proxy_cache_dir().glob("*.mp4"))
    except OSError:
        return []
    for p in paths:
        try:
            st = p.stat()
        except OSError:
            continue
        out.append((st.st_mtime, st.st_size, p))
    return sorted(out, key=lambda e: e[0])


def _proxy_cache_bytes() -> int:
    return sum(size for _, size, _ in _proxy_cache_files())


def _proxy_reclaim_min_age_s() -> float:
    """A cached proxy used (fetched or read) more recently than this
    (CLEO_PROXY_RECLAIM_MIN_AGE_S, 10 min) is an editor session going
    on: never reclaimed for an upload."""
    return _env_float("CLEO_PROXY_RECLAIM_MIN_AGE_S", 600)


def _proxy_cache_reclaim(want: float, dry_run: bool = False) -> int:
    """An upload's disk reservation is `want` bytes short: delete cached
    proxies, oldest first, until that much is free — only when the cache
    holds enough to make it fit (otherwise nothing goes). Never one read
    right now (_proxy_in_use), used in the last
    _proxy_reclaim_min_age_s, or being fetched (its _proxy_cache_lock is
    taken for the delete). Returns the bytes freed; `dry_run` (a check
    without a reservation: presign / multipart init) deletes nothing
    and returns what could be freed."""
    if want <= 0:
        return 0
    cutoff = time.time() - _proxy_reclaim_min_age_s()
    files = [(m, size, p) for m, size, p in _proxy_cache_files()
             if m < cutoff and not _proxy_busy(p)
             and not _proxy_cache_lock(_cached_job(p)).locked()]
    reclaimable = sum(size for _, size, _ in files)
    if reclaimable < want:
        return 0
    if dry_run:
        return reclaimable
    freed = 0
    for _, size, path in files:
        if freed >= want:
            break
        lock = _proxy_cache_lock(_cached_job(path))
        if not lock.acquire(blocking=False):
            continue   # being fetched / refreshed right now
        try:
            # Checked again under the lock: read or refreshed meanwhile.
            if _proxy_busy(path) or path.stat().st_mtime >= cutoff:
                continue
            path.unlink()
            freed += size
        except OSError:
            pass
        finally:
            lock.release()
    print(f"[jobs] proxy cache: {freed / 1e9:.2f} GB freed for an upload",
          flush=True)
    return freed


def _cached_proxy(job: Job) -> str:
    """Local copy of the job's preview source (proxy, else mezz), from
    the cache or fetched into it. Raises when neither is stored."""
    key = job.proxy_key or job.mezz_key
    if not key:
        raise FileNotFoundError(f"job {job.id} has no stored source")
    path = _proxy_cache_dir() / f"{job.id}.mp4"
    with _proxy_cache_lock(job.id):
        if path.is_file():
            os.utime(path)  # LRU by mtime
            return str(path)
        where = media.store_of(job)
        _proxy_cache_trim(path, room=(job.media_bytes or {}).get(key)
                          or media.size(key, store=where) or 0)
        try:
            _fetch_proxy(key, path, where)
        except OSError as e:
            # Full all the same (whatever else is on this disk): the whole
            # cache gives way, and if that made room, once more.
            freed = (_proxy_cache_trim(path, room=math.inf)
                     if e.errno == errno.ENOSPC else 0)
            if not freed:
                raise
            print(f"[preview] disk full: {freed / 1e9:.2f} GB of cached "
                  "proxies dropped, fetching once more", flush=True)
            _fetch_proxy(key, path, where)
    _proxy_cache_trim(keep=path)
    return str(path)


def _fetch_proxy(key: str, path: Path, where: str) -> None:
    tmp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.part")
    try:
        media.get_file(key, tmp, store=where)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _cached_preview_path(job_id: str, key: str) -> Path:
    name = hashlib.sha256(key.encode()).hexdigest()[:12]
    return _proxy_cache_dir() / f"{job_id}.{name}.mp4"


def _drop_cached_previews(job_id: str, but: Path | None = None) -> None:
    for path in _proxy_cache_dir().glob(f"{job_id}.*.mp4"):
        if path != but:
            path.unlink(missing_ok=True)


def _cached_preview(job: Job) -> str:
    """Local copy of the job's stored preview, from the cache or fetched
    into it."""
    path = _cached_preview_path(job.id, job.preview_key)
    if path.is_file():
        os.utime(path)
        return str(path)
    where = media.store_of(job)
    size = ((job.media_bytes or {}).get(job.preview_key)
            or media.size(job.preview_key, store=where) or 0)
    _proxy_cache_trim(path, room=size)
    _fetch_proxy(job.preview_key, path, where)
    _drop_cached_previews(job.id, but=path)
    return str(path)


def _keep_preview(out: Path, job_id: str, key: str) -> None:
    """Move the preview just stored under `key` into the cache, in place of
    the one before it. Best effort: without it the next edit fetches it."""
    path = _cached_preview_path(job_id, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(out, path)
        _drop_cached_previews(job_id, but=path)
        _proxy_cache_trim(keep=path)
    except OSError as e:
        print(f"[preview] not kept: {type(e).__name__}", flush=True)


def _recut_preview(job: Job, source: str, segments,
                   effects: list[dict] | None, out: Path) -> bool:
    """The preview from the job's stored one (backend/recut.py). False when
    it has to be made whole: there is none, it doesn't fit, or anything at
    all went wrong."""
    if (not job.preview_key or not job.preview_segments
            or not _env_int("CLEO_RECUT", 1)):
        return False
    started = time.monotonic()
    try:
        done = recut.recut(source, _cached_preview(job), job.preview_segments,
                           job.preview_effects, segments, effects, str(out))
    except recut.FullPass as e:
        why = str(e)
    except Exception as e:  # noqa: BLE001 - the full pass is the way out
        why = type(e).__name__
    else:
        print(f"[preview] recut: job={job.id} pieces={done['pieces']} "
              f"encoded={done['encoded']}/{done['frames']} "
              f"elapsed={time.monotonic() - started:.1f}", flush=True)
        return True
    print(f"[preview] made whole: job={job.id} reason={why} "
          f"after={time.monotonic() - started:.1f}", flush=True)
    return False


def _rebuild_preview(job_id: str, source: str | None, segments,
                     effects: list[dict] | None = None) -> None:
    """Render the cut preview from `source` (a local file: the proxy or
    the normalized video of a legacy job; None: the job's stored proxy,
    via the cache) in the job's workspace, store it as
    preview/v{n+1}.mp4 and point the job at it (with the segments it
    shows and the effects it bakes in, _preview_effects). Raises on
    failure; the old preview stays in that case."""
    from backend.pipeline import _ffmpeg_cuts_preview
    job = store.get(job_id)
    if job is None:
        raise PreviewMoved(f"job {job_id} is gone")
    ws = _make_workspace(_workspace(job_id,
                                    f"preview-{threading.get_ident()}"))
    try:
        out = ws / "preview.mp4"
        with _proxy_in_use(job_id):
            if source is None:
                source = _cached_proxy(job)
            if _recut_preview(job, source, segments, effects, out):
                pass
            elif effects is None:
                _ffmpeg_cuts_preview(source, segments, str(out))
            else:
                _ffmpeg_cuts_preview(source, segments, str(out), effects)
        version = (job.preview_version or 0) + 1
        key = f"{media.job_prefix(job_id)}preview/v{version}.mp4"
        where = media.store_of(job)
        size = media.put_file(out, key, content_type="video/mp4",
                              store=where)
        if where != "local":
            _keep_preview(out, job_id, key)
    finally:
        _drop_workspace(ws)
    shown = [[float(s), float(e)] for s, e in segments]
    old: list[str] = []

    def _point(cur: Job) -> dict | None:
        old.clear()
        if cur.media_store and cur.media_store != where:
            return None   # moved to another store meanwhile (backfill)
        if cur.preview_key and cur.preview_key != key:
            old.append(cur.preview_key)
        sizes = {k: v for k, v in (cur.media_bytes or {}).items()
                 if k not in old}
        sizes[key] = size
        # preview_version + 1 on the stored value, under the row lock.
        return {"preview_key": key, "preview_segments": shown,
                "preview_effects": effects,
                "preview_version": (cur.preview_version or 0) + 1,
                "preview_error": None,
                "media_store": cur.media_store or where,
                "media_bytes": sizes}
    if store.modify(job_id, _point) is None:
        _gc_later([key], 0.0, store_=where)
        raise PreviewMoved(f"job {job_id} is gone or its media moved "
                           "meanwhile — preview not stored")
    # (The save it was built for is only half of what that save writes.)
    if job.owner_id != auth.SERVICE_USER.id:
        _count_save(job.owner_id or f"job:{job_id}", job_id)
    # A player may still stream the previous version for a while.
    _gc_later(old, _SUPERSEDED_KEEP_S, store_=where)


@app.post("/jobs/{job_id}/edit-segments")
async def post_edit_segments(job_id: str, payload: dict,
                             user: User | None = Depends(current_user)):
    """Accept a user-edited segment list (the timeline) and store it.

    Frontend sends the segment list (with per-segment effects) after the
    user has trimmed, split, deleted, reordered or changed effects in the
    timeline editor. We clamp against the normalized video duration,
    keep the user's ORDER, store segments + effects, then (when the
    editor plays the server preview) re-render the preview MP4 so the
    player can follow the edit.

    Payload:
        {"segments": [{"start", "end", "speed"?, "fadeIn"?, "fadeOut"?,
                       "volume"?}, ...],
         "base_rev"?, "rev"?}
    base_rev / rev: the edit doc's revision rule (PATCH /jobs/{id}/doc)
    for the timeline — base_rev must be the stored edit_rev, rev newer
    (409 stale_rev {rev}: another tab or device saved meanwhile; nothing
    is stored). Without them the save overwrites, as before.

    A save with base_rev / rev is answered as soon as it is stored — the
    preview is rebuilt in the background (preview_status "building";
    GET /jobs/{id} shows the new preview_version once it is there), and
    not at all while the editor plays the proxy (_preview_needed: built
    on the first GET /preview-video instead). A save without them (an
    editor from before) is answered after its rebuild, as before.

    Response: the job dict (edit_rev: this save's rev; the stored one
    when it changed nothing and so wasn't written) plus
        preview_ok     – the preview in this answer (preview_version /
                         preview_segments) shows exactly these segments
                         (with their volume and fades; the player
                         applies the speed)
        superseded     – a newer save arrived; its response is
                         authoritative
        preview_status – _preview_fields ("ready" / "building" /
                         "failed" / "stale"), preview_error its code
    """
    async with _turn(user, job_id):
        saved = await run_in_threadpool(_save_edit_segments, job_id, payload,
                                        user)
        job = await run_in_threadpool(_as_saved, job_id, user)
    needed = _preview_needed(job)
    rebuilt = False
    if not saved.revs:
        # An editor from before: answered after the rebuild, with its
        # outcome (preview_ok / superseded as they always were).
        ok, superseded = False, False
        if needed:
            before = job.preview_version
            ok, superseded = await _tracked_rebuild(
                job_id, saved.source, saved.segments, seq=saved.seq,
                effects=saved.baked, rev=saved.rev)
            job = await run_in_threadpool(_as_saved, job_id, user)
            rebuilt = ok and job.preview_version != before
        else:
            ok = _preview_shows(job, saved.segments, saved.baked)
        fields = _preview_fields(job)
    else:
        # Answered now. A rebuild still queued or running for an older
        # save may replace the stored preview: then this one is built
        # after it, whatever the stored preview shows now.
        if needed and (_PREVIEW_BUILDS.get(job_id) or not _preview_shows(
                job, saved.segments, saved.baked)):
            _start_preview_build(job_id, saved.source, saved.segments,
                                 seq=saved.seq, effects=saved.baked,
                                 rev=saved.rev)
            fields = _BUILDING
        else:
            fields = _preview_fields(job)
        superseded = _EDIT_SEQ.get(job_id) != saved.seq
        # From the same read as preview_version / preview_segments: the
        # preview this answer names shows exactly this save, and no
        # rebuild is on its way to replace it.
        ok = (fields["preview_status"] == "ready" and not superseded
              and _preview_shows(job, saved.segments, saved.baked))
    return await run_in_threadpool(_saved_answer, job, {
        "preview_ok": ok, "superseded": superseded,
        # This save made a new preview_version (False: the stored one
        # already showed it, a newer save superseded it, or it is built
        # later).
        "preview_rebuilt": rebuilt, **fields})


def _saved_answer(job: Job, more: dict[str, Any]) -> JSONResponse:
    """The project as the timeline's saves answer it, and `more`."""
    return JSONResponse({**job.to_dict(), **more})


def _max_edit_segments() -> int:
    """Most segments a timeline save may have. Analysis of a 30 min
    video gives a few hundred; each one costs a preview rebuild ~15 ms
    (pipeline._concat_preview) in the shared rebuild pool."""
    return max(1, _env_int("CLEO_MAX_EDIT_SEGMENTS", 2000))


def _source_seconds(duration: float, settings: dict | None = None) -> float:
    """The source's length: one that isn't known counts as long as the
    length cap of the job's class (`settings`, the job's:
    backend/length_cap.py)."""
    return (duration if duration > 0 else
            _max_minutes(length_cap.job_is_light(settings)) * 60)


def _timeline_limit(duration: float, settings: dict | None = None) -> float:
    """The most seconds a timeline may have: it may repeat parts of the
    source (trimmed clips can overlap), but not balloon — twice the source
    (+ 1 min)."""
    return 2 * _source_seconds(duration, settings) + 60


def _export_length_limit(duration: float,
                         settings: dict | None = None) -> float:
    """The most seconds an export may play: _timeline_limit, and not more
    than a render finishes in its time (pipeline.longest_render_s) — it
    would be stopped, not count, and could start again. An upload Cleo took
    can always be exported whole (+ 1 min)."""
    return min(_timeline_limit(duration, settings),
               max(pipeline.longest_render_s(),
                   _source_seconds(duration, settings) + 60))


def _check_timeline_length(segments, duration: float,
                           settings: dict | None = None) -> None:
    """400 timeline_too_long for a timeline save over _timeline_limit, in
    source seconds: the preview rebuild encodes all of them, whatever the
    clips' speed. How long its export plays is looked at when one starts
    (_ExportRules.too_long)."""
    limit = _timeline_limit(duration, settings)
    if sum(float(e) - float(s) for s, e in segments) > limit:
        raise ApiRefusal(400, "timeline_too_long",
                         max_seconds=_plain(round(limit, 3)))


def _refuse_overtaken(cur: Job) -> None:
    """Under a timeline save's row lock: 409 when an export started since
    the save read the project (a double tap, another tab), as for one that
    comes a moment later — the export renders the timeline it was checked
    with (_ExportRules). Accounts off: the save lands in the running
    export, as ever."""
    if auth.auth_enabled() and cur.status != "awaiting_review":
        raise HTTPException(
            409, f"job not in review state (status={cur.status})")


class _SavedTimeline:
    """What _save_edit_segments stored: the save's sequence number, its
    rev (edit_rev now) and whether the client sent revisions, the preview
    source, the cleaned segments and what their preview bakes in."""
    __slots__ = ("seq", "rev", "revs", "source", "segments", "baked")

    def __init__(self, seq, rev, revs, source, segments, baked):
        self.seq, self.rev, self.revs = seq, rev, revs
        self.source, self.segments, self.baked = source, segments, baked


def _save_edit_segments(job_id: str, payload: dict, user: User | None
                        ) -> _SavedTimeline:
    """The quick part of /edit-segments (threadpool): validate, store the
    segments + effects (with the revision rule)."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if job.status != "awaiting_review":
        raise HTTPException(
            409, f"job not in review state (status={job.status})"
        )
    if not job.has_mezz():
        raise HTTPException(410, "normalized video no longer on disk")

    revs = _timeline_revs(payload)
    raw = payload.get("segments") or []
    if not isinstance(raw, list) or not raw:
        raise HTTPException(400, "segments must be a non-empty list")
    if len(raw) > _max_edit_segments():
        raise ApiRefusal(400, "too_many_segments",
                         max_segments=_max_edit_segments())

    dur = float(job.duration or 0.0)
    cleaned: list[tuple[float, float]] = []
    effects: list[dict] = []
    for s in raw:
        if not isinstance(s, dict):
            continue
        try:
            ss = max(0.0, float(s.get("start") or 0))
            ee = float(s.get("end") or 0)
        except (TypeError, ValueError):
            continue
        if dur > 0:
            ee = min(ee, dur)
        if ee - ss < 0.05:
            continue
        cleaned.append((_edit_edge(ss, job.mezz_fps), _edit_edge(ee, job.mezz_fps)))
        # Per-segment effects. Clamped to safe ranges — render step
        # applies these via ffmpeg atempo / fade / volume filters.
        effects.append({
            "speed": _effect(s.get("speed"), 1.0, 0.25, 4.0),
            "fadeIn": _effect(s.get("fadeIn"), 0.0, 0.0, 2.0),
            "fadeOut": _effect(s.get("fadeOut"), 0.0, 0.0, 2.0),
            "volume": _effect(s.get("volume"), 1.0, 0.0, 2.5),
        })
    if not cleaned:
        raise HTTPException(400, "no valid segments after cleaning")
    _check_timeline_length(cleaned, dur, job.settings)

    stale: dict[str, float] = {}
    stored: dict[str, float] = {}
    unchanged: dict[str, float] = {}

    def _save(cur: Job) -> dict | None:
        # On the stored job, under its row lock: settings merged into
        # what is there now, not into what we read above.
        _refuse_overtaken(cur)
        cur_rev = float(cur.edit_rev or 0)
        if revs is not None and (_UNWRITTEN.base(
                "timeline", job_id, cur_rev, revs[0]) != cur_rev
                or revs[1] <= cur_rev):
            stale["rev"] = cur_rev
            return None
        if cur.edit_segments() == [{"start": a, "end": b, **fx} for
                                   (a, b), fx in zip(cleaned, effects)]:
            unchanged["rev"] = cur_rev
            if revs is not None:
                _UNWRITTEN.note("timeline", job_id, cur_rev, revs[1])
            return None
        new_settings = dict(cur.settings or {})
        new_settings["segment_effects"] = effects
        stored["rev"] = revs[1] if revs is not None else _server_rev(cur_rev)
        out = {"segments": [list(seg) for seg in cleaned],
               "settings": new_settings,
               "edit_rev": stored["rev"]}
        if not cur.preview_segments and (cur.preview_key
                                         or cur.preview_path):
            # Job from before preview_segments existed: its preview.mp4
            # was built from the segments we are about to replace. (One
            # without any preview — its analysis made none: proxy
            # playback — keeps none: GET /jobs/{id} names the stored
            # timeline for version 0, what its first build shows.)
            out["preview_segments"] = [[float(a), float(b)]
                                       for a, b in cur.segments]
        return out

    # Store under the guard so the request with the highest sequence
    # number is also the one whose segments end up in the store.
    with _EDIT_GUARD:
        written = _save_project(who, job_id, _save) is not None
        if not (written or stale or unchanged):
            _refuse_ended(job_id)
            raise HTTPException(404, "job not found")
        if stale:
            raise ApiRefusal(409, "stale_rev", rev=_plain(stale["rev"]))
        seq = _EDIT_SEQ.get(job_id, 0) + 1
        _EDIT_SEQ[job_id] = seq
    return _SavedTimeline(seq, {**stored, **unchanged}.get("rev"),
                          revs is not None,
                          _job_preview_source(job), cleaned,
                          _preview_effects(effects))


@app.post("/jobs/{job_id}/phrases", dependencies=_IN_TURN)
def post_phrases(job_id: str, payload: dict,
                 user: User | None = Depends(current_user)):
    """Save the review transcript (edited text, deleted lines) so it
    survives leaving and re-entering the job. GET /subtitles returns it
    as `phrases`. The render still takes the subtitles the client sends.
    400 too_many_words for more lines, or more text, than anybody says in
    a video of that length (doc.max_words, doc.max_text: the lines are
    made of the document's words, so it may have as many as those)."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if job.status != "awaiting_review":
        raise HTTPException(
            409, f"job not in review state (status={job.status})"
        )
    raw = payload.get("phrases")
    if not isinstance(raw, list):
        raise HTTPException(400, "phrases must be a list")
    seconds = _source_seconds(float(job.duration or 0.0), job.settings)

    def over(n: int, most: Callable[..., int]) -> int | None:
        """The number that `n` is over, or None. (How many words the
        document has is looked up only where that decides.)"""
        if n <= most(seconds):
            return None
        doc = get_owned_job(job_id, user, transcript_but("doc.words")).doc
        cap = most(seconds, len((doc or {}).get("words") or ()))
        return cap if n > cap else None
    cap = over(len(raw), edit_doc.max_words)
    if cap is not None:
        raise ApiRefusal(400, "too_many_words", max=cap)
    cleaned: list[dict] = []
    for p in raw:
        if not isinstance(p, dict):
            continue
        try:
            item = {
                "start": float(p.get("start") or 0),
                "end": float(p.get("end") or 0),
                "original_start": float(p.get("original_start") or 0),
                "original_end": float(p.get("original_end") or 0),
                "confidence": float(
                    1.0 if p.get("confidence") is None else p.get("confidence")
                ),
                "text": str(p.get("text") or "")[:2000],
            }
        except (TypeError, ValueError):
            continue
        cleaned.append(item)
    cap = over(sum(len(p["text"]) for p in cleaned), edit_doc.max_text)
    if cap is not None:
        raise ApiRefusal(400, "too_many_words", max_characters=cap)
    # Saves can arrive out of order (slow network, flush on leave while
    # a debounced save is still in flight): keep the newest revision.
    # Check and write in one store.modify (row lock), so an older save
    # can't overwrite a newer one, whichever process handles either.
    try:
        rev = float(payload.get("rev") or 0)
    except (TypeError, ValueError):
        rev = 0.0
    stale = False

    def _save(cur: Job) -> dict | None:
        nonlocal stale
        stored = float(cur.edited_phrases_rev or 0)
        if rev and rev < _UNWRITTEN.newest("phrases", job_id, stored):
            stale = True
            return None
        if cleaned == cur.edited_phrases:
            _UNWRITTEN.note("phrases", job_id, stored, rev)
            return None
        return {"edited_phrases": cleaned, "edited_phrases_rev": rev}
    if _save_project(who, job_id, _save) is None:
        _refuse_ended(job_id)
    if stale:
        return {"ok": True, "count": len(cleaned), "stale": True}
    return {"ok": True, "count": len(cleaned)}


@app.post("/jobs/{job_id}/recompute-scenes")
async def post_recompute_scenes(job_id: str, payload: dict,
                                user: User | None = Depends(current_user)):
    """Recompute cut segments from an edited scene-event list.

    Frontend sends the user-edited event list (some toggled off, maybe
    some new ones added). We recompute the cut ranges from scratch,
    remap subtitles onto the new timeline, and update the job so the
    preview + review UI refresh.

    Payload:
        {"events": [{"type": "start"|"restart"|"keep"|"finish",
                     "start": float, "end": float,
                     "confirmed": bool (optional)}, ...]}

    An event the analysis found (job.scene_events, posted back as it
    is) acts as it did there — before a "Cleo start" it removes at most
    a minute on its own, the rest stays a suggestion — unless it is
    "confirmed": true; every other event is the creator's own and acts
    in full (_save_recomputed_scenes).
    """
    async with _turn(user, job_id):
        source, new_segments = await run_in_threadpool(
            _save_recomputed_scenes, job_id, payload, user)
        job = await run_in_threadpool(_as_saved, job_id, user)
    # Rebuild the preview video so the review UI reflects the new cuts
    # (not while the editor plays the proxy: _preview_needed).
    if _preview_needed(job):
        await _tracked_rebuild(job_id, source, new_segments,
                               rev=float(job.edit_rev or 0))
        job = await run_in_threadpool(_as_saved, job_id, user)
    return await run_in_threadpool(_saved_answer, job, _preview_fields(job))


def _job_peaks(job: Job) -> list[int] | None:
    """The job's peaks envelope (audio_analysis.decode_peaks), or None."""
    from backend import audio_analysis
    if not job.peaks_key:
        return None
    try:
        if media.store_of(job) == "r2":
            blob = storage.get_bytes(job.peaks_key, PEAKS_MAX_BYTES)
        else:
            path = media.local_path(job.peaks_key)
            blob = path.read_bytes() if path.is_file() else None
    except Exception as e:
        print(f"[snap] peaks of {job.id} unavailable: {type(e).__name__}",
              flush=True)
        return None
    return audio_analysis.decode_peaks(blob) if blob else None


def _snap_scene_cuts(job: Job, ranges) -> list[tuple[float, float]]:
    """Recomputed command cuts with their edges in the pauses between the
    job's words, as the analysis snaps them (src/edge_snap.py, command
    window): on its peaks envelope when stored, else on an envelope made
    from the doc's word times — either way never inside a word. Without
    doc words they stay as computed."""
    from src import edge_snap
    if not ranges:
        return list(ranges or [])
    words = [{"start": w["start"], "end": w["end"]}
             for w in ((job.doc or {}).get("words") or [])
             if isinstance(w, dict) and "start" in w and "end" in w]
    if not words:
        return [(float(a), float(b)) for a, b in ranges]
    peaks = _job_peaks(job)
    env = (edge_snap.peaks_envelope(peaks) if peaks
           else edge_snap.word_envelope(words, job.duration or None))
    try:
        out = edge_snap.snap_removals(edge_snap.merge_touching(ranges), words,
                                      env, edge_snap.WINDOW_COMMAND_S,
                                      duration=job.duration or None)
    except Exception as e:
        print(f"[snap] recompute-scenes cuts unsnapped: {type(e).__name__}",
              flush=True)
        return [(float(a), float(b)) for a, b in ranges]
    return [(round(a, 3), round(b, 3)) for a, b in out if b > a]


# A posted event this close (s, both ends) to one the analysis found is
# that one (/recompute-scenes): the analysis rounds its times to 1 ms.
_SAME_EVENT_S = 0.05


def _job_stop_go_resumes(job: Job) -> list[float]:
    """Where a take begins after each "Cleo stop … go" pair of the job's
    words (src/scene_triggers.py stop_go_resumes); none without words."""
    from src.scene_triggers import stop_go_resumes
    words = [{"word": str(w.get("text") or ""), "start": w["start"], "end": w["end"]}
             for w in ((job.doc or {}).get("words") or [])
             if isinstance(w, dict) and "start" in w and "end" in w]
    try:
        return stop_go_resumes(words) if words else []
    except Exception as e:
        print(f"[recompute-scenes] stop/go anchors skipped: "
              f"{type(e).__name__}", flush=True)
        return []


def _save_recomputed_scenes(job_id: str, payload: dict, user: User | None
                            ) -> tuple[str, list]:
    """The quick part of /recompute-scenes (threadpool): recompute and
    store the cuts. Returns (preview source, new segments)."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user)
    if job.status not in ("awaiting_review",):
        raise HTTPException(
            409, f"job not in review state (status={job.status})"
        )
    if not job.has_mezz():
        raise HTTPException(410, "normalized video no longer on disk")

    events_in = payload.get("events") or []
    # (Each command makes a cut at most, and each cut a clip more.)
    if isinstance(events_in, list) and len(events_in) > _max_edit_segments():
        raise ApiRefusal(400, "too_many_segments",
                         max_segments=_max_edit_segments())
    try:
        clean: list[tuple[str, float, float, bool]] = []
        for e in events_in:
            t = str(e.get("type") or "").lower()
            if t not in ("start", "restart", "keep", "finish"):
                continue
            s = max(0.0, float(e.get("start") or 0))
            end = max(float(e.get("end") or s), s)
            clean.append((t, s, end, e.get("confirmed") is True))
        clean.sort(key=lambda x: x[1])
    except Exception as e:
        raise HTTPException(400, f"invalid events payload: {e}") from e
    # (A command takes about as long as a word.)
    _count_read(user, job_id, _READ_PER_WORD
                * (len(clean) + len((job.doc or {}).get("words") or ())))

    # Re-apply scene semantics to compute cut ranges + kept segments.
    from src.scene_triggers import Command, heard, plan_commands
    # An event as the analysis found it (posted back unchanged, not
    # "confirmed": true) acts as it did there (review I2): heard the same
    # (a misheard start opens no session, a guess stays one) and before a
    # "Cleo start" limited to src/scene_triggers.py IMPLICIT_CUT_MAX_S —
    # a suggested finish posted back stays a suggestion. Every other one
    # is the creator's own: clear and never limited.
    found = [d for d in (job.scene_events or [])
             if isinstance(d, dict) and d.get("source") != "user"]

    def as_found(t: str, s: float, end: float) -> dict | None:
        for d in found:
            try:
                if (d.get("type") == t and abs(float(d["start"]) - s) <= _SAME_EVENT_S
                        and abs(float(d["end"]) - end) <= _SAME_EVENT_S):
                    return d
            except (KeyError, TypeError, ValueError):
                continue
        return None

    commands: list[Command] = []
    scene_events: list[dict] = []
    for (t, s, end, confirmed) in clean:
        d = None if confirmed else as_found(t, s, end)
        how = str((d or {}).get("heard") or "clear")
        c = Command(t, s, end, guess=how == "guess", weak=how != "clear",
                    limited=d is not None)
        commands.append(c)
        ev = {"type": t, "start": s, "end": end,
              "source": "user" if d is None else "analysis"}
        if d is not None:
            ev["heard"] = heard(c)
            if d.get("raw_text"):
                ev["raw_text"] = d["raw_text"]
        scene_events.append(ev)
    # Before a "Cleo start" a take begins after a "Cleo stop … go" pair,
    # as in the analysis: the pairs of the job's words. The analysis'
    # suggestions go (its reading of the commands this list replaces):
    # what is left to suggest comes from the found events here.
    cut_ranges_scene, suggested = plan_commands(
        commands, clip_duration=job.duration or None,
        last_end=max((c.end for c in commands), default=0.0),
        resumes=_job_stop_go_resumes(job),
    )
    # The analysis puts these edges on the audio (src/edge_snap.py); the
    # events' times alone would cut into the words around a command.
    cut_ranges_scene = _snap_scene_cuts(job, cut_ranges_scene)

    # Merge with the existing full pipeline: start from the original
    # analyze segments then apply the NEW scene cuts.
    from src.filler_detection import FillerDetector
    _det = FillerDetector()
    # We need the ORIGINAL segments (pre-scene). We didn't store them
    # separately, so we rebuild from cut_ranges + duration: take
    # `job.segments` and re-expand the scene cuts we previously applied.
    # Simpler: recompute cut_ranges as inverse of current segments and
    # apply the new scene cuts on top of a "no cuts" baseline.
    # For MVP we simply add the new scene cuts to the existing segments.
    base_segments = [tuple(s) for s in job.segments]
    new_segments = _det.filter_segments(base_segments, cut_ranges_scene)
    if len(new_segments) > _max_edit_segments():
        raise ApiRefusal(400, "too_many_segments",
                         max_segments=_max_edit_segments())
    # their edges on the audio too, as the analysis puts them
    cut_suggestions = pipeline.cut_suggestions_of(
        [{"start": a, "end": b} for a, b in _snap_scene_cuts(job, suggested)],
        new_segments, job.duration or 0.0)

    def _save(cur: Job) -> dict | None:
        # On the stored job, under its row lock (store.modify): the new
        # scene cuts go next to the cut_ranges stored now, and settings
        # are merged into the stored ones.
        _refuse_overtaken(cur)
        old_cut_ranges = list(cur.cut_ranges or [])
        next_id = (max((c.get("id", 0) for c in old_cut_ranges),
                       default=-1)) + 1
        # (The cuts of the same commands asked for before are there.)
        there = {(c.get("start"), c.get("end")) for c in old_cut_ranges
                 if c.get("source") == "user_edit"}
        new_cut_range_dicts = []
        for (rs, re_) in cut_ranges_scene:
            if (float(rs), float(re_)) in there:
                continue
            new_cut_range_dicts.append({
                "id": next_id, "start": float(rs), "end": float(re_),
                "source": "user_edit",
                # a scene command's cut (UX10 cut_kinds)
                "kind": "voice_cmd",
            })
            next_id += 1
        cuts = old_cut_ranges + new_cut_range_dicts
        if new_cut_range_dicts and len(cuts) > _max_edit_segments():
            raise ApiRefusal(400, "too_many_segments",
                             max_segments=_max_edit_segments())
        out = {"segments": new_segments, "cut_ranges": cuts,
               "scene_events": scene_events,
               "cut_suggestions": cut_suggestions}
        if all(list(map(tuple, v)) == list(map(tuple, cur.segments))
               if k == "segments" else v == getattr(cur, k)
               for k, v in out.items()):
            return None
        # a new timeline: an editor tab holding the old one is stale
        out["edit_rev"] = _server_rev(float(cur.edit_rev or 0))
        # Segment count may have changed, so per-segment effects no
        # longer line up with it — reset them rather than apply them to
        # wrong clips.
        if len(new_segments) != len(cur.segments):
            settings = dict(cur.settings or {})
            settings.pop("segment_effects", None)
            out["settings"] = settings
        return out
    # A new timeline, like a /edit-segments save: preview builds queued
    # for the one before are skipped (_rebuild_in_pool's seq check).
    with _EDIT_GUARD:
        if _save_project(who, job_id, _save) is None:
            _refuse_ended(job_id)
        _EDIT_SEQ[job_id] = _EDIT_SEQ.get(job_id, 0) + 1
    return _job_preview_source(job), new_segments


# ── UX11: exports after the first one (backend/exports.py) ──────────
# Re-edit (POST /reopen), the export limit, the caps, the instant export
# of a speculative render, and what the Done view needs (post text, SRT /
# VTT, download names). Caption engine: the job keeps the engine its
# FIRST render pinned (UT4, review F11) through every re-edit and
# re-export — a project exported before UT4 (no pin, outputs present:
# captions_v2.exported_before) stays v1; one pinned to v2 renders v2
# again. The speculative render is a job's first render and pins it.


def _export_clips(job: Job, disabled_cuts: list) -> list[dict[str, Any]]:
    """The clips an export of `job` plays: its saved timeline — with the
    request's `disabled_cuts` (_check_export) the one the render makes of
    them (those cuts' parts are in it again)."""
    if not disabled_cuts:
        return job.edit_segments()
    segments, effects = pipeline._prepare_render(
        job.segments, job.settings, job.cut_ranges, disabled_cuts,
        job.duration)
    return [{**fx, "start": a, "end": b}
            for (a, b), fx in zip(segments, effects)]


class _ExportRules:
    """What an export of this caller's has to meet when it starts (the
    rules: backend/exports.py). The caller is looked up here
    (access.exports_limited), so make it before the compare-and-set that
    starts the export and ask it again in there, on the job as stored.

    limit    exports per video; None: no limit holds for this caller
    binding  the rules refuse (access.enforced), else they are recorded
             while the gate is in shadow"""

    def __init__(self, user: User | None) -> None:
        self._user = user
        self._hold = access.exports_limited(user)
        self.limit = (exports.exports_per_video() or None if self._hold
                      else None)
        self.binding = self._hold and access.enforced(user)

    def none_left(self, job: Job) -> ApiRefusal | None:
        """409 export_limit: the video has had all its exports."""
        limit = self.limit_of(job)
        if limit is None or exports.exports_done(job) < limit:
            return None
        return ApiRefusal(409, "export_limit", limit=limit)

    def limit_of(self, job: Job) -> int | None:
        """`limit` for this video: more where the owner gave one back."""
        return (None if self.limit is None
                else exports.exports_allowed(job, self.limit))

    def too_long(self, job: Job, disabled_cuts: list) -> ApiRefusal | None:
        """400 timeline_too_long: the finished video would play longer
        than an export may (_export_length_limit) — a save holds only the
        source seconds to _timeline_limit, and clips slowed down play up to
        four times as long."""
        if not self._hold:
            return None
        limit = round(_export_length_limit(float(job.duration or 0.0),
                                           job.settings), 3)
        plays = round(timeline_seconds(_export_clips(job, disabled_cuts)), 3)
        if plays <= limit:
            return None
        return ApiRefusal(400, "timeline_too_long", max_seconds=_plain(limit))

    def meet(self, refusal: ApiRefusal | None,
             action: str | None = None) -> None:
        """Raises `refusal` (of the two above; None: met) where the rules
        bind. Where they don't it is recorded as `action`'s, if one is
        named: before anything starts, not in the compare-and-set."""
        if refusal is None:
            return
        if self.binding:
            raise refusal
        if action is not None:
            access.record_shadow(self._user, action, refusal.status,
                                 refusal.detail)


def _export_fields(job: Job, user: User | None) -> dict[str, Any]:
    """What GET /jobs/{id} and the answers of render and reopen say of the
    job's exports: how many a video of the caller's gets and how many this
    one has left (both None when no limit holds for the caller: accounts
    off, the owner, …), and what the export sheet needs."""
    limit = _ExportRules(user).limit_of(job)
    try:
        ready = exports.spec_ready(job, captions_v2.style_for(job))
    except Exception:
        ready = False
    return {
        "exports_limit": limit,
        "exports_left": (None if limit is None
                         else max(0, limit - exports.exports_done(job))),
        "spec_ready": bool(ready and job.status == "awaiting_review"),
        # The primary's frame ("9:16", "16:9" or "original").
        "output_aspect": exports.output_aspect(job),
        # The export's quality: the ones it offers (up to the video's
        # own) and the one picked unless the user picks another.
        "export_qualities": exports.export_qualities(job),
        "export_quality_default": exports.default_quality(job),
        # The file name each download gets (Save / Share names the file).
        "download_names": {
            fmt: _download_name(job, fmt)
            for fmt in [d["format"] for d in job._downloads()]
            + [h.get("key") for h in job.hook_clips or []
               if isinstance(h, dict) and h.get("key")]},
    }


def _add_download_tokens(rows: list[dict[str, Any]],
                         user: User | None) -> None:
    """`download_token` for the caller's projects in `rows` that have a
    finished video: what the addresses of its files carry
    (auth.download_user). Not with accounts off, nor for the service user,
    whom the header lets in."""
    if user is None or user.is_service:
        return
    done = [row for row in rows if row["has_output"]]
    tokens = auth.download_tokens(user.id, [row["id"] for row in done])
    for row in done:
        row["download_token"] = tokens[row["id"]]


def _job_out(job: Job | None, user: User | None) -> dict[str, Any]:
    """The project as its owner sees it. None (read again after a write,
    and another device deleted it in between): 404 not_found."""
    if job is None:
        raise ApiRefusal(404, "not_found")
    out = job.to_dict(admin=_is_admin(user))
    out.update(_export_fields(job, user))
    out.update(_preview_fields(job))
    _add_download_tokens([out], user)
    if "download_token" in out:
        # For the player's address (/watch), said apart: while a release is
        # on its way the website may be newer than the server, and one from
        # before this says nothing, and takes the account's token there.
        out["watch_token"] = out["download_token"]
    return out


def _running_renders_of(owner_id: str, exclude: str) -> int:
    """Exports of one account running or waiting now, without that of
    `exclude` and those of the process before this one (_mark_stuck)."""
    return sum(1 for job_id, gen in _tasks().exports_of(owner_id)
               if job_id != exclude and (job_id, gen) not in _LEFT_BY_BOOT)


def _render_backlog() -> int:
    """Exports waiting for a render slot."""
    if taskq.enabled():
        return _tasks().counts("render")[0]
    return _RENDER_SLOTS.waiting_count()


def _render_caps(job: Job, user: User | None) -> None:
    """The abuse guards of POST /render: 429 render_limit (where the
    export limit binds, only exports that fail get there), 429
    too_many_renders (the owner is exempt from both, D8), 503 server_busy,
    then the cost gate: 503 beta_full_today (from twice the daily spend
    cap: below it a project already analysed can still be finished), with
    the per-account guard on also 429 usage_limit."""
    rules = _ExportRules(user)
    day = exports.max_renders_per_job_day(rules.limit_of(job) if rules.binding
                                          else None)
    recent = sorted(exports.recent_renders(job.render_times))
    if day and len(recent) >= day and not access.is_owner(user):
        # (The last 24 hours count, not the day: the next one goes when
        # enough of these are older.)
        raise ApiRefusal(429, "render_limit", limit=day,
                         **errors.resets_at_param(recent[-day] + exports.DAY_S))
    per_user = exports.max_renders_per_user()
    if (per_user and user is not None and not user.is_service
            and _running_renders_of(user.id, job.id) >= per_user
            and not access.limits_exempt(user)):
        raise ApiRefusal(429, "too_many_renders", limit=per_user)
    queue_cap = exports.max_render_queue()
    if queue_cap and _render_backlog() >= queue_cap:
        raise _server_busy()
    _cost_gate(user, export=True, action="render")


def _render_start_fields(cur: Job, v2: bool = False,
                         quality: str | None = None) -> dict[str, Any]:
    """What every user export writes when it starts, besides the status:
    which client exported (exports.is_v2), its quality (the render reads
    it from the job), its request time (the daily cap counts every
    export) and a speculative render it doesn't take over marked stale."""
    out: dict[str, Any] = {"export_client": "v2" if v2 else None,
                           "render_quality": quality,
                           "render_started_at": None,
                           "render_times": [
                               *exports.recent_renders(cur.render_times),
                               time.time()]}
    spec = cur.spec if isinstance(cur.spec, dict) else None
    if spec and spec.get("status") in ("running", "done"):
        out["spec"] = {**spec, "status": "stale"}
    return out


def _drop_stale_spec(before: Job) -> None:
    """A finished speculative render nobody took: its files go (they
    were never served)."""
    spec = before.spec if isinstance(before.spec, dict) else None
    if spec and spec.get("status") == "done" and spec.get("gen"):
        _gc_later([f"{media.job_prefix(before.id)}r{int(spec['gen'])}/"],
                  store_=media.store_of(before))


def _check_export(job: Job, units: list | None,
                  disabled_cuts: list) -> list | None:
    """Accounts on: an export's request looked at before anything starts.
    An export that ends without a video doesn't count, so none may start
    whose own request is bound to fail it — some of them only once the
    video is made and its save reads the request: 400 invalid_payload for
    caption units no editor sends (exports.request_units) and for
    `disabled_cuts` that are no cuts of this video, 400 invalid_segments
    for a stored timeline with nothing to play, or a clip without a length
    (a NaN a save let through). Returns the units as the render gets them
    (None: the stored source's, _stored_units). Accounts off: the request
    as it came; it starts and fails as ever."""
    if not auth.auth_enabled():
        return units
    ids = {c.get("id") for c in job.cut_ranges or [] if isinstance(c, dict)}
    if any(isinstance(i, bool) or not isinstance(i, int) or i not in ids
           for i in disabled_cuts):
        raise HTTPException(400, "payload.disabled_cuts must be ids of the "
                                 "video's cuts")
    clips = _export_clips(job, disabled_cuts)
    if (not all(math.isfinite(c[edge]) for c in clips
                for edge in ("start", "end"))
            or not timeline_seconds(clips) > 0):
        raise HTTPException(400, "no valid segments in the saved timeline")
    if units is None:
        return None
    try:
        return exports.request_units(units)
    except ValueError as e:
        raise HTTPException(400, f"payload.subtitles: {e}")


def _stored_units(job: Job) -> list[dict]:
    """The stored source's caption units (exports.stored_units), with
    accounts on as an export can save them (exports.clean_units)."""
    units = exports.stored_units(job)
    return exports.clean_units(units) if auth.auth_enabled() else units


def _settle_stale_specs(older_than_s: float | None = None) -> int:
    """Speculative renders a restart cut off stay 'running': past the
    Modal timeout plus a margin (_render_gc_delay_s; or every one with
    older_than_s=0 — the WP1 boot, where no thread survived) their r{g}/
    is queued for deletion and the claim undone like a failure
    (_spec_failed: the pin, never the generation). Returns how many."""
    limit = _render_gc_delay_s() if older_than_s is None else older_than_s
    now = time.time()
    n = 0
    # (Their ids only: it runs before the server answers, and hourly, and
    # reading every finished project for it took all the memory there is.)
    for job_id in store.spec_running_ids():
        job = store.get(job_id)
        if job is None or job.status not in ("awaiting_review", "done",
                                             "processing"):
            continue
        spec = job.spec if isinstance(job.spec, dict) else None
        if not spec or spec.get("status") != "running":
            continue
        age = now - float(spec.get("at") or 0)
        if age < limit:
            continue
        gen = int(spec.get("gen") or 0)
        if gen:
            # A Modal call may still write into r{gen}/ until its timeout.
            wait = max(0.0, _render_gc_delay_s() - age)
            _gc_later([f"{media.job_prefix(job.id)}r{gen}/"], wait,
                      store_=media.store_of(job))
        _spec_failed(job.id, gen)
        n += 1
    return n


def _exports_maintenance(boot: bool = False) -> None:
    """Boot and hourly: cut-off speculative renders. Never raises."""
    try:
        # WP1 is one process: at its boot no speculative thread survived.
        n = _settle_stale_specs(0.0 if boot and not taskq.enabled() else None)
        if n:
            print(f"[spec] settled {n} speculative render(s) cut off by a "
                  "restart", flush=True)
    except Exception as e:
        print(f"[spec] stale speculative-render sweep failed: {e}", flush=True)


# ── speculative render: the instant export (review E1, PLAN 2.10) ───
# CLEO_SPECULATIVE_RENDER=1: a job whose first render will be v2 is
# rendered once, right after its analysis, as analysed — on its own
# small pool, never holding a user's render slot, dropped when exports
# are waiting (over half of CLEO_MAX_RENDER_QUEUE). It takes the job's
# next render generation (jobs/{id}/r{g}/, the layout render_r2 checks)
# and pins its caption engine (it IS the first render); the job stays in
# review. POST /render of the same state and captions then takes its
# files (the instant export). Any edit makes it stale; a stale or unused
# one is deleted when the next export starts.

_SPEC_POOL = ThreadPoolExecutor(
    max_workers=max(1, _env_int("CLEO_SPEC_WORKERS", 1)),
    thread_name_prefix="spec")


def _spec_busy() -> bool:
    cap = exports.max_render_queue()
    return bool(cap) and _render_backlog() * 2 > cap


def _spec_current(job: Job | None, gen: int) -> bool:
    spec = job.spec if job is not None and isinstance(job.spec, dict) else None
    return bool(spec and spec.get("gen") == gen
                and spec.get("status") == "running")


def _spec_allowed(owner_id: str | None) -> bool:
    """May a render on a guess (paid work nobody asked for) start for a
    job of `owner_id`? Asked quietly — nothing is refused or recorded.
    With the access gate on, only for an owner something grants paid
    work (D9: access.describe, from the cached identity; the service
    user's jobs always, an anonymous job never). Then the cost limits:
    the guard's quiet check (guard.allows) while it is on and the job
    has an owner, else none while the daily spend cap holds new uploads
    back (the export asked for still may, up to twice it)."""
    if (access.gate() == "on" and owner_id != auth.SERVICE_USER.id
            and (owner_id is None
                 or not access.describe(owner_id).get("sources"))):
        return False
    if owner_id is not None and guard.mode() == "on":
        return guard.allows(owner_id, "spec_render")
    return _spend_state(_spend_24h()) == "open"


def _maybe_speculate(job_id: str) -> bool:
    """Start the speculative render of a job just analysed, if it is due
    one (and _spec_allowed for its owner). True when started."""
    if not exports.speculative_enabled():
        return False
    job = store.get(job_id)
    if (job is None or job.status != "awaiting_review" or not job.mezz_key
            or job.spec is not None or job.output_keys or job.renders_ok):
        return False
    if not _spec_allowed(job.owner_id):
        return False
    try:
        engine, _why = captions_v2.decide(job)
    except Exception:
        return False
    if engine != "v2" or _spec_busy():
        return False
    claimed: dict[str, Any] = {}

    def claim(cur: Job) -> dict | None:
        if (cur.status != "awaiting_review" or cur.spec is not None
                or cur.output_keys):
            return None
        gen = int(cur.render_gen or 0) + 1
        units = exports.analysis_units(cur)
        claimed.update(gen=gen, units=units)
        out: dict[str, Any] = {"render_gen": gen, "spec": {
            "gen": gen, "status": "running", "at": time.time(),
            "state": exports.state_fingerprint(cur, captions_v2.style_for(cur)),
            "units": exports.spec_unit_digests(cur, units),
            "pinned": cur.caption_engine is None}}
        if cur.caption_engine is None:
            out["caption_engine"] = "v2"
        return out
    if store.modify(job_id, claim) is None or not claimed:
        return False
    _SPEC_POOL.submit(_run_spec, job_id, claimed["gen"], claimed["units"])
    print(f"[job {job_id}] speculative render r{claimed['gen']} queued",
          flush=True)
    return True


def _render_files(result: dict) -> tuple[dict, dict, list, dict | None]:
    """(output_keys, sizes, hook_clips, thumb) of render_to_keys' result
    — what _render_commit stores."""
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
    return output_keys, sizes, hook_clips, thumb


def _run_spec(job_id: str, gen: int, units: list[dict]) -> None:
    """_SPEC_POOL worker: the speculative render (see above)."""
    out_prefix = f"{media.job_prefix(job_id)}r{gen}/"
    ws = _workspace(job_id, f"spec{gen}")
    where: str | None = None
    started = time.time()
    try:
        job = store.get(job_id)
        if not _spec_current(job, gen) or job.status != "awaiting_review":
            return
        if _spec_busy():
            raise RuntimeError("exports are waiting: dropped")
        where = media.store_of(job)
        _make_workspace(ws)
        with costs.tracking(job_id, "spec_render"):
            captions = captions_v2.prepare_render(store, job_id, job, units)
            if not captions:
                raise RuntimeError("not a v2 render")
            result = pipeline.render_to_keys(
                job_id=job_id, gen=gen, mezz_key=job.mezz_key,
                out_prefix=out_prefix, store=where,
                mezz_bytes=(job.media_bytes or {}).get(job.mezz_key),
                segments=job.segments, subtitles=units,
                settings=exports.render_settings(job, _output_seconds(job)),
                language=job.language, cut_ranges=job.cut_ranges,
                disabled_cuts=[], duration=job.duration,
                workspace=str(ws), captions=captions,
                # The job deleted meanwhile: it stops.
                **({"cancel_check": lambda: _deleted_meanwhile(job_id)}
                   if _accepts(pipeline.render_to_keys, "cancel_check")
                   else {}))
        output_keys, sizes, hook_clips, thumb = _render_files(result)

        def done(cur: Job) -> dict | None:
            if not _spec_current(cur, gen) or cur.status != "awaiting_review":
                return None
            return {"spec": {
                **cur.spec, "status": "done", "done_at": time.time(),
                "output_keys": output_keys, "media_bytes": sizes,
                "thumb_key": thumb["key"] if thumb else None,
                "hook_clips": hook_clips,
                "export_captions": exports.export_captions(
                    units, cur, exports.doc_offset_ms(cur))}}
        if store.modify(job_id, done) is None:
            _gc_later([out_prefix], store_=where)   # stale meanwhile
            return
        _record_event("spec_render_done", job_id, gen=gen,
                      wall_s=_since(started))
    except Exception as e:
        print(f"[job {job_id}] speculative render r{gen} failed: "
              f"{errors.failure_summary(e, code=_render_error_code(e))}",
              flush=True)
        if where:
            _gc_later([out_prefix], _render_gc_delay_s(), store_=where)
        if _deleted_meanwhile(job_id):
            return
        _spec_failed(job_id, gen)
        _record_event("spec_render_failed", job_id, gen=gen,
                      error=type(e).__name__)
    finally:
        _drop_workspace(ws)


def _spec_failed(job_id: str, gen: int) -> None:
    """Undo the engine pin of the claim while nothing else rendered: the
    job's first real render then decides its engine as if there had been
    no speculative one. The generation is never handed back (its prefix
    is queued for deletion)."""
    def change(cur: Job) -> dict | None:
        if not _spec_current(cur, gen):
            return None
        out: dict[str, Any] = {"spec": {**cur.spec, "status": "failed"}}
        # render_gen stays: r{gen}/ is queued for deletion, so the next
        # export must take a new generation (captions_v2.exported_before
        # doesn't count a speculative generation).
        untouched = (cur.status == "awaiting_review" and not cur.output_keys
                     and int(cur.render_gen or 0) == gen)
        if untouched and cur.spec.get("pinned"):
            out["caption_engine"] = None
            out["render_doc"] = None
        return out
    try:
        store.modify(job_id, change)
    except Exception as e:
        print(f"[job {job_id}] speculative render: saving the failure "
              f"failed: {e}", flush=True)


def _promote_spec(job_id: str, units_digest: str, quality: str | None,
                  rules: _ExportRules) -> bool:
    """POST /render of exactly what the finished speculative render
    shows: its files become the job's export, at once. It is one of the
    video's exports (exports.exports_done) and doesn't start when none is
    left (`rules`); nothing is rendered, so renders_ok and the daily cap
    don't count it."""
    info: dict[str, Any] = {}

    def change(cur: Job) -> dict | None:
        spec = cur.spec if isinstance(cur.spec, dict) else None
        if (cur.status != "awaiting_review" or spec is None
                or rules.binding and rules.none_left(cur)):
            return None
        if not exports.spec_ready(cur, captions_v2.style_for(cur)):
            info["miss"] = "the project changed since"
            return None
        accepted = spec.get("units")
        if units_digest not in (accepted if isinstance(accepted, list)
                                else [accepted]):
            info["miss"] = "other captions"
            return None
        keys = dict(spec["output_keys"])
        prefix = media.key_prefix_of(next(iter(keys.values())))
        old = set((cur.output_keys or {}).values())
        if cur.thumb_key:
            old.add(cur.thumb_key)
        superseded = sorted({media.key_prefix_of(k) for k in old
                             if not k.startswith(prefix)})
        media_bytes = {k: v for k, v in (cur.media_bytes or {}).items()
                       if media.key_prefix_of(k) not in superseded}
        media_bytes.update(spec.get("media_bytes") or {})
        info.update(superseded=superseded, gen=spec.get("gen"))
        return dict(
            status="done",
            **errors.stage_fields(errors.stage_message("render.finish", "Done")),
            progress=100.0, **errors.no_error(), queue_position=None,
            output_keys=keys, thumb_key=spec.get("thumb_key"),
            hook_clips=list(spec.get("hook_clips") or []),
            media_bytes=media_bytes,
            export_captions=spec.get("export_captions"),
            render_quality=quality,
            spec={**spec, "status": "promoted"})
    try:
        if store.modify(job_id, change) is None:
            if info.get("miss"):
                print(f"[job {job_id}] speculative render not taken: "
                      f"{info['miss']}", flush=True)
            return False
    except Exception as e:
        print(f"[job {job_id}] instant export failed: {e}", flush=True)
        return False
    job = store.get(job_id)
    if info.get("superseded"):
        _gc_later(info["superseded"], _SUPERSEDED_KEEP_S,
                  store_=media.store_of(job) if job else None)
    _record_event("render_instant", job_id, gen=info.get("gen"))
    return True


def _after_analysis(job_id: str) -> None:
    """A job just reached review (both paths): its speculative render.
    Never raises."""
    for step in (_maybe_speculate,):
        try:
            step(job_id)
        except Exception as e:
            print(f"[job {job_id}] {step.__name__} failed: {e}", flush=True)


def _refuse_past_editing(job: Job) -> None:
    """410 media_expired for reopening or exporting a project whose time
    for editing is over: the day of the storage rule's edit_until is
    (EDIT_GRACE_S after it), or its recording is gone (Job.edit_ended_at).
    While it is being analysed or exported, and after a failed analysis,
    the routes' own refusals. An export that began in time and broke off
    may start again until the sweep comes, STORAGE_GRACE_S after the date:
    the video is paid for, and its recording still there."""
    if job.status not in ("awaiting_review", "done"):
        return
    until = (job.storage_dates().edit_until if storage_rule() != "off"
             else None)
    if until is not None:
        until += EDIT_GRACE_S
    if job.edit_ended_at or (until is not None and until <= time.time()
                             and not _export_broke_off(job, until)):
        raise ApiRefusal(410, "media_expired")


def _export_broke_off(job: Job, before: float) -> bool:
    """Did an export that began before `before` end without a video, and
    none succeed since?"""
    return bool(job.status == "awaiting_review" and job.error_code
                and any((job.exported_at or 0.0) < t < before
                        for t in job.render_times or ()))


def _refuse_ended(job_id: str) -> None:
    """The store refused an edit or an export: 404 when the project was
    deleted meanwhile (another tab or device), 410 when it is because the
    sweep ended its editing meanwhile (jobs.editing_closed)."""
    cur = store.get(job_id, TRANSCRIPT)
    if cur is None:
        raise ApiRefusal(404, "not_found")
    _refuse_past_editing(cur)


@app.post("/jobs/{job_id}/render", dependencies=_IN_TURN)
def post_render(job_id: str, payload: dict,
                user: User | None = Depends(current_user)):
    """Kick off the render with (possibly edited) subtitles. Exactly one
    of several concurrent calls (double click, second tab, retry) starts
    it; the others get 409. When all render slots are taken the job
    waits in line (message "queued", queue_position).

    UX11: a finished project is exported again after POST /reopen. Every
    export needs access when it starts (the access gate: 403 no_access,
    before anything else, the instant one too), and one of the video's
    exports to be left: 409 export_limit {limit} after
    CLEO_EXPORTS_PER_VIDEO finished ones (_ExportRules: accounts whose
    uploads are metered, not the owner), looked at again in the
    compare-and-set that starts it. The caps answer 429 render_limit /
    too_many_renders and 503 server_busy / beta_full_today (twice the
    daily spend cap or the breaker; 429 usage_limit with the per-account
    guard on: _render_caps). A matching speculative render is taken at
    once: the job comes back done with "instant": true. The answer
    carries "gen", the export's generation.

    With accounts on a request the render or its save can't use answers
    400 instead of starting and failing (_check_export), and so does a
    video that would play longer than an export may (slowed clips, a
    long upload twice): timeline_too_long {max_seconds}.

    {"client": "v2", "source": "stored"} without subtitles: the export of
    the job as stored, with the captions the editor would send
    (exports.stored_units, taken from the job the compare-and-set that
    starts the render reads) — the Vorschau's "Fertigstellen", no editor
    open. 422 needs_editor (nothing starts) when only the editor can make
    those captions (exports.needs_editor: sentence edits without an edit
    doc)."""
    job = get_owned_job(job_id, user)
    _refuse_past_editing(job)
    if job.status != "awaiting_review":
        raise HTTPException(409, f"job not in review state (status={job.status})")
    # Paid work needs access when it starts (D9): every export, the
    # instant one of a speculative render too (the access gate: 403
    # no_access, backend/access.py).
    access.check_video(user, "render", job_id)
    rules = _ExportRules(user)
    rules.meet(rules.none_left(job), "render")
    # UX11 rules only for the v2 export sheet; without the marker the
    # export behaves as before UX11 — the export limit and the abuse caps
    # (_render_caps) aside, which hold for every export.
    v2 = payload.get("client") == "v2"

    edited = payload.get("subtitles")
    stored = edited is None and v2 and payload.get("source") == "stored"
    if stored and exports.needs_editor(job):
        raise ApiRefusal(422, "needs_editor")
    if not stored and not isinstance(edited, list):
        raise HTTPException(400, "payload.subtitles must be a list")
    disabled_cuts = payload.get("disabled_cuts") or []
    if not isinstance(disabled_cuts, list):
        raise HTTPException(400, "payload.disabled_cuts must be a list")
    # The export's quality: up to the video's own (one above it is
    # capped there), the default without one (exports.pick_quality).
    try:
        quality = exports.pick_quality(job, payload.get("quality"))
    except ValueError:
        raise HTTPException(400, "payload.quality must be one of "
                                 + ", ".join(exports.QUALITIES))

    edited = _check_export(job, None if stored else edited, disabled_cuts)
    rules.meet(rules.too_long(job, disabled_cuts), "render")

    # The instant export compares the captions with the speculative
    # render's (its own compare-and-set re-checks every revision). The
    # speculative render has the mezz's size: not for a quality below it.
    if (v2 and isinstance(job.spec, dict) and job.spec.get("status") == "done"
            and not disabled_cuts
            and exports.is_own_size(job, quality)
            and _promote_spec(job_id, exports.units_hash(
                _stored_units(job) if stored else edited), quality, rules)):
        out = _job_out(store.get(job_id, TRANSCRIPT), user)
        out.update(instant=True, gen=job.spec.get("gen"))
        return JSONResponse(out)

    # The abuse guards hold for every export (a request without
    # {"client": "v2"} — a script, the v1 editor — too); the other UX11
    # rules stay v2's.
    _render_caps(job, user)
    # UT4 opt-in (CLEO_CAPTION_ENGINE=optin): this request's
    # "caption_engine": "v2" asks for the v2 captions at the job's first
    # render. Kept on the job before the render starts; ignored in the
    # other modes and once the job's engine is pinned.
    if captions_v2.engine_default() == "optin":
        requested = payload.get("caption_engine")
        store.modify(job_id, lambda cur: captions_v2.optin_fields(cur, requested)
                     if cur.status == "awaiting_review" else None)
    before: dict[str, Job] = {}
    sent: dict[str, Any] = {"subtitles": edited, "disabled_cuts": disabled_cuts}

    def start(cur: Job) -> dict | None:
        """The compare-and-set that starts the export: only one request
        gets to, and only with an export left. The job is processing (and
        a previous render error gone) from here on, so a poll between
        this response and the worker's start can't see the old
        'awaiting_review + error'; the same write takes the render's
        generation (its outputs go under jobs/{id}/r{gen}/)."""
        if cur.status != "awaiting_review":
            return None
        rules.meet(rules.none_left(cur) or rules.too_long(cur, disabled_cuts))
        if stored:
            # The stored source's captions come from the job as it is now:
            # a save another tab or device made since the read above is in
            # them (from here on the job takes no saves).
            if exports.needs_editor(cur):
                raise ApiRefusal(422, "needs_editor")
            sent["subtitles"] = _stored_units(cur)
        before["job"] = copy.deepcopy(cur)
        return dict(status="processing", **_RENDER_STARTED, progress=1.0,
                    **errors.no_error(), queue_position=None,
                    render_gen=int(cur.render_gen or 0) + 1,
                    **_render_start_fields(cur, v2, quality))

    def not_in_review() -> HTTPException:
        # (404 when it was deleted, 410 when the sweep ended its editing
        # meanwhile.)
        _refuse_ended(job_id)
        cur = store.get(job_id)
        return HTTPException(
            409, f"job not in review state (status={cur.status if cur else None})")

    if taskq.enabled():
        # The compare-and-set and the render task in one transaction
        # (the unique active-task index guards it too, across replicas).
        task_id = _queue_start_render(job, start, sent)
        if task_id is None:
            raise not_in_review()
        pos = _queue_position_now(task_id, "render")
        if pos is not None:
            t = _tasks().get(task_id)
            if t is not None and t.state == "queued":
                store.patch_status(job_id, "processing",
                                   **errors.stage("queued"))
        out = _render_started(job_id, user, before)
        if pos is not None:
            out["queue_position"] = pos
        return JSONResponse(out)

    started = store.modify(job_id, start)
    if not started:
        raise not_in_review()
    thread = threading.Thread(
        target=_run_render,
        args=(job_id, sent["subtitles"], disabled_cuts, started["render_gen"]),
        daemon=True,
    )
    # Only the winner of the compare-and-set takes a place in line.
    pos = _RENDER_SLOTS.enqueue(job_id, thread)
    try:
        if pos is not None:
            store.update_if(job_id, "processing", **errors.stage("queued"),
                            queue_position=pos)
        thread.start()
    except BaseException:
        _RENDER_SLOTS.cancel(job_id)
        raise
    _INFLIGHT.track(job_id, job.owner_id, "render", thread)
    return JSONResponse(_render_started(job_id, user, before))


def _render_started(job_id: str, user: User | None,
                    before: dict[str, Job]) -> dict[str, Any]:
    """POST /render's answer once the export started: the job and its
    export's generation."""
    prev = before.get("job")
    if prev is not None:
        _drop_stale_spec(prev)
    cur = store.get(job_id, TRANSCRIPT)
    out = _job_out(cur, user)
    out.update(gen=int(cur.render_gen or 0), instant=False)
    return out


@app.post("/jobs/{job_id}/reopen")
def reopen_job(job_id: str, user: User | None = Depends(current_user)):
    """Edit a finished project again (flows.md §3.10): done →
    awaiting_review as a compare-and-set. Its export (output_keys,
    thumbnail, bonus clips, post text, SRT / VTT) stays downloadable
    until the next export replaces it. The plan rule starts the project's
    days again (expires_at follows updated_at), the storage rule doesn't.
    Already in review: the job as it is. 409 busy while it runs, 409
    media_unavailable without its source, 410 media_expired past its
    retention (the storage rule: past the day of edit_until, also in
    review), 409
    not_editable after a failed analysis, and 409 export_limit when the
    video has no export left (_ExportRules, as POST /render): nobody
    edits for nothing."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    _refuse_past_editing(job)
    if job.status == "awaiting_review":
        return JSONResponse(_job_out(job, user))
    if job.status in ("pending", "processing"):
        raise ApiRefusal(409, "busy", job_status=job.status)
    if job.status != "done":
        raise ApiRefusal(409, "not_editable", job_status=job.status)
    exp = job.expires_at()
    if exp is not None and exp < time.time():
        raise ApiRefusal(410, "media_expired")
    if not job.has_mezz() or not job.segments:
        raise ApiRefusal(409, "media_unavailable")
    rules = _ExportRules(user)
    rules.meet(rules.none_left(job), "reopen")
    refused: list[str] = []

    def change(cur: Job) -> dict | None:
        if cur.status != "done":
            refused.append(cur.status)
            return None
        rules.meet(rules.none_left(cur))
        return dict(status="awaiting_review",
                    **errors.stage_fields(errors.stage_message(
                        "analyze.done", "Ready for review")),
                    progress=100.0, **errors.no_error(), queue_position=None)
    if store.modify(job_id, change) is None and not refused:
        _refuse_ended(job_id)
    if refused and refused[0] != "awaiting_review":
        raise ApiRefusal(409, "busy", job_status=refused[0])
    _record_event("reopened", job_id, renders_ok=int(job.renders_ok or 0))
    return JSONResponse(_job_out(store.get(job_id, TRANSCRIPT), user))


_SOCIAL_MAX_CHARS = 5000


@app.post("/jobs/{job_id}/social-caption", dependencies=_IN_TURN)
def save_social_caption(job_id: str, payload: dict,
                        user: User | None = Depends(current_user)):
    """{text}: the post text as the user edited it (saved only; there is
    no regenerate, review G7). Empty text goes back to the generated one."""
    who = _saver(user, job_id)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    text = payload.get("text")
    if not isinstance(text, str):
        raise HTTPException(400, "payload.text must be a string")
    text = text.replace("\r\n", "\n").strip()[:_SOCIAL_MAX_CHARS]
    _save_project(who, job.id, lambda cur: None
                  if (cur.social_caption_edited or "") == text
                  else {"social_caption_edited": text or None,
                        "updated_at": cur.updated_at})
    return {"text": text}


def _caption_file(job_id: str, user: User | None, kind: str) -> Response:
    job = get_owned_job(job_id, user, transcript_but("export_captions.units"))
    if not job.export_captions:
        raise HTTPException(409, "requested format not ready")
    _count_read(user, job_id, _READ_PER_WORD
                * len(job.export_captions.get("units") or ()))
    cues = exports.caption_cues(job.export_captions)
    body = exports.to_srt(cues) if kind == "srt" else exports.to_vtt(cues)
    name = exports.download_name(job.title or job.filename, "primary", None,
                                 job.created_at)[:-4] + f".{kind}"
    ctype = "application/x-subrip" if kind == "srt" else "text/vtt"
    return Response(content=body.encode("utf-8"),
                    media_type=f"{ctype}; charset=utf-8",
                    headers={"Content-Disposition":
                             f'attachment; filename="{name}"',
                             "Cache-Control": "private, no-cache"})


@app.get("/jobs/{job_id}/captions.srt", dependencies=_in_turn(download_user))
def captions_srt(job_id: str,
                 user: User | None = Depends(download_user)):
    """The latest export's captions as SubRip, in output time."""
    return _caption_file(job_id, user, "srt")


@app.get("/jobs/{job_id}/captions.vtt", dependencies=_in_turn(download_user))
def captions_vtt(job_id: str,
                 user: User | None = Depends(download_user)):
    """The latest export's captions as WebVTT, in output time."""
    return _caption_file(job_id, user, "vtt")


_FEEDBACK_KINDS = ("post_export",)
# The survey asks once after an export: answers an hour of one account and
# of everybody, and how many different ones a project keeps.
_FEEDBACK_RATE = upl.RateLimit(20, 3600.0)
_FEEDBACK_ALL = upl.RateLimit(600, 3600.0)
_FEEDBACK_PER_PROJECT = 5
_FEEDBACK_LOCK = threading.Lock()


@app.post("/feedback", status_code=204)
def post_feedback(payload: dict, user: User | None = Depends(current_user)):
    """{kind, job_id, answer?, text?}: the Done view's survey "Did you have
    to edit this video anywhere else?" (review A5), about an export of the
    caller's own (404 not_found, 409 format_not_ready before its first) —
    one job event (kind feedback_{kind}), no content beyond the answer and
    ≤ 300 characters of text. The same answer again is no second event. 429
    too_many_requests (+ Retry-After)."""
    kind = payload.get("kind")
    if kind not in _FEEDBACK_KINDS:
        raise ApiRefusal(400, "invalid_payload", field="kind")
    answer = payload.get("answer")
    if answer not in ("yes", "no", None):
        raise ApiRefusal(400, "invalid_payload", field="answer")
    text = payload.get("text")
    text = text.strip()[:300] if isinstance(text, str) else None
    job_id = payload.get("job_id")
    if not isinstance(job_id, str):
        raise ApiRefusal(400, "invalid_payload", field="job_id")
    if not _FEEDBACK_RATE.allow(_uid(user) or f"job:{job_id}"):
        raise _too_many(3600)
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if not was_exported(job.output_keys, job.output_path, job.renders_ok,
                        job.exported_at):
        raise HTTPException(409, "requested format not ready")
    said = {"answer": answer, "text": text or None}
    with _FEEDBACK_LOCK:
        had = [e["data"] for e in store.events(
            0, kinds=(f"feedback_{kind}",), job_id=job_id)]
        if len(had) < _FEEDBACK_PER_PROJECT and all(
                {k: d.get(k) for k in said} != said for d in had):
            if not _FEEDBACK_ALL.allow("all"):
                raise _too_many(3600)
            _record_event(f"feedback_{kind}", job_id, **said,
                          user=user.id if user is not None else None,
                          test=bool((job.settings or {}).get("_cost_test")))
    return Response(status_code=204)


@app.get("/jobs/{job_id}/download")
def download_job(request: Request, job_id: str, format: str = "primary",
                 name: str | None = None,
                 user: User | None = Depends(download_user)):
    """A rendered format as an attachment (cleo_{id}_{format}.mp4). With
    name=v2 (the v2 Done view, UX11 review F9) named after the project:
    {slug}_cleocuts_{aspect}.mp4 — exports.download_name. Never stored,
    its 307 to R2 neither (no-store): the same link names the next export
    once there is one. Other query parameters are ignored (the web adds
    the export's generation, v=).

    as=url: {"url", "name"} (no-store) instead of the file, for a page
    that fetch()es it: a fetch() that follows the 307 to R2 is
    redirect-tainted (Origin: null), which the bucket's CORS rules refuse
    (the iPhone's "Video sichern"). `url`: the presigned R2 GET itself;
    with local media this route's own URL, relative to the API, without
    `as` and the token (fetched like any API call)."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    as_url = request.query_params.get("as") == "url"
    safe = "".join(c if c.isalnum() or c in "_-" else "-"
                   for c in format.replace(":", "-"))
    v2_name = _download_name(job, format) if name == "v2" else None
    if job.output_keys:
        key = job.output_keys.get(format)
        if not key:
            raise HTTPException(409, "requested format not ready")
        filename = v2_name or f"cleo_{job_id}_{safe}.mp4"
        if not as_url:
            return _media(job, key, "video/mp4", "requested format not ready",
                          download_name=filename)
        try:
            url = media.direct_url(key, media_type="video/mp4",
                                   download_name=filename,
                                   store=_media_store(job))
        except FileNotFoundError:
            raise HTTPException(409, "requested format not ready")
        return _download_url(url or _this_url(request, "as", "t"), filename)
    path = job.outputs.get(format) or (
        job.output_path if format == "primary" else None
    )
    if not path or not Path(path).exists():
        raise HTTPException(409, "requested format not ready")
    safe = format.replace(":", "-")
    filename = v2_name or f"cleo_{job_id}_{safe}.mp4"
    if as_url:
        return _download_url(_this_url(request, "as", "t"), filename)
    return FileResponse(
        path=path,
        media_type="video/mp4",
        filename=filename,
        headers={"Cache-Control": media.NO_STORE},
    )


def _this_url(request: Request, *drop: str) -> str:
    """This request's path and query without the parameters `drop`,
    relative to the API (the page puts the API's origin before it)."""
    query = [(k, v) for k, v in request.query_params.multi_items()
             if k not in drop]
    return request.url.path + (f"?{urlencode(query)}" if query else "")


def _download_url(url: str, name: str) -> JSONResponse:
    """/download?as=url's answer: where the file is, and its name."""
    return JSONResponse({"url": url, "name": name},
                        headers={"Cache-Control": media.NO_STORE})


def _download_name(job: Job, fmt: str) -> str:
    return exports.download_name(job.title or job.filename, fmt,
                                 exports.output_aspect(job),
                                 job.created_at)


@app.get("/jobs/{job_id}/watch")
def watch_job(job_id: str, format: str = "primary",
              user: User | None = Depends(download_user)):
    """Same file as /download but without the attachment header, so
    the page can play it inline via <video src=...>. Supports
    HTTP Range so seeking works without downloading the whole file."""
    job = get_owned_job(job_id, user, TRANSCRIPT)
    if job.output_keys:
        key = job.output_keys.get(format)
        if not key:
            raise HTTPException(409, "requested format not ready")
        return _media(job, key, "video/mp4", "requested format not ready")
    path = job.outputs.get(format) or (
        job.output_path if format == "primary" else None
    )
    if not path or not Path(path).exists():
        raise HTTPException(409, "requested format not ready")
    return FileResponse(
        path=path,
        media_type="video/mp4",
        headers={"Accept-Ranges": "bytes"},
    )


@app.get("/jobs/{job_id}/thumbnail")
def job_thumbnail(job_id: str, user: User | None = Depends(media_user)):
    """Serve the poster-frame JPG generated at render time. The file
    lives next to the primary output at a fixed filename so we can
    derive the path without storing it on the Job.

    An export stored without its thumbnail (made best effort at render
    time): the analysis' poster (GET /jobs/{id}/poster) — a frame of the
    source without captions, where the first kept clip started at
    analysis time; after the first clip was edited it may be one the
    export cut (job_poster). Still better than a dark frame: on iOS
    Safari the finished page's frame shows nothing but this image
    before a tap. An export with its thumbnail always gets that.

    No thumbnail (an expired or unknown project, none rendered yet): the
    status with an EMPTY body (UX12) — an <img> that gets a JSON error
    body is blocked by the browser (ERR_BLOCKED_BY_ORB) and logged."""
    try:
        return _thumbnail(job_id, user)
    except HTTPException as e:
        if e.status_code in (404, 409):
            return Response(status_code=e.status_code,
                            headers={"Cache-Control": "no-store"})
        raise


def _thumbnail(job_id: str, user: User | None):
    job = get_owned_job(job_id, user, TRANSCRIPT)
    # Behind a per-user token once accounts are on: no shared caches.
    cache = ("private" if auth.auth_enabled() else "public") + ", max-age=86400"
    if job.thumb_key:
        return _media(job, job.thumb_key, "image/jpeg", "thumbnail not ready",
                      cache=cache)
    if job.output_keys:
        if job.poster_key:
            return _media(job, job.poster_key, "image/jpeg",
                          "thumbnail not ready", cache=cache)
        raise HTTPException(404, "thumbnail not ready")
    if not job.output_path:
        raise HTTPException(409, "thumbnail not ready")
    thumb = Path(job.output_path).parent / "cleo_thumbnail.jpg"
    if not thumb.exists():
        raise HTTPException(404, "thumbnail not ready")
    return FileResponse(
        path=str(thumb),
        media_type="image/jpeg",
        headers={"Cache-Control": cache},
    )
