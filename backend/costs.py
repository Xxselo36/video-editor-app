"""Per-job cost tracking — what one video costs us to process.

Every paid step records its usage against the job that is running in
the current worker thread:

    with costs.tracking(job_id, "analyze"):
        ...  # Groq, Claude, CPU, Modal calls inside record themselves

Usage is summed into Job.costs (raw units + USD), so GET /admin/costs
can report cost per job and per video minute — the basis for pricing.
Each stage also books what it cost when it ends (a "spend" job event:
GET /admin/costs spend_last_24h_usd, the daily cost guard), so a job
deleted afterwards, or while the stage ran, still counts — and, by
account, a row of the spend ledger (store.record_spend: the job's owner
when the stage started, the providers' USD apart from the Railway
estimate; the per-account cost guard and the owner's dashboard read
it).

All rates are ESTIMATES in USD and can be overridden without a deploy
via CLEO_COST_RATES='{"railway_vcpu_s": 0.0000077, ...}'. Check them
against the providers' current price pages before relying on them.
"""
from __future__ import annotations

import json
import os
import resource
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

RATES: dict[str, float] = {
    # Claude, $ per token (input, output; cache write 1.25x, read 0.1x)
    "claude-haiku-5-5:in": 0.10 / 1e6,
    "claude-haiku-5-5:out": 0.50 / 1e6,
    "claude-sonnet-5-6:in": 2.00 / 1e6,
    "claude-sonnet-5-6:out": 10.00 / 1e6,
    # what is asked when one of those declines a text (backend/llm.py)
    "claude-haiku-4-5:in": 1.00 / 1e6,
    "claude-haiku-4-5:out": 5.00 / 1e6,
    "claude-sonnet-4-6:in": 3.00 / 1e6,
    "claude-sonnet-4-6:out": 15.00 / 1e6,
    # Groq Whisper, $ per audio second (whisper-large-v3: $0.111 / hour)
    "groq_whisper_s": 0.111 / 3600,
    # Railway: $20 per vCPU-month, $10 per GB-month (RAM), $0.15 per
    # GB-month (volume)
    "railway_vcpu_s": 20.0 / (30 * 86400),
    "railway_ram_gb_s": 10.0 / (30 * 86400),
    "railway_volume_gb_month": 0.15,
    # Cloudflare R2: $ per GB-month stored (egress is free; operations
    # are ~$4.50 / $0.36 per million, negligible per job)
    "r2_gb_month": 0.015,
    # Railway network egress, $ per GB (source + preview streamed to the
    # editor, final videos downloaded)
    "railway_egress_gb": 0.05,
    # Modal: per physical core-second and GiB-second; the render
    # function asks for cpu=8, memory=8 GiB (backend/modal_render.py)
    "modal_core_s": 0.0000131,
    "modal_gib_s": 0.00000222,
    "modal_cores": 8,
    "modal_gib": 8,
    # The analysis function (analyze_r2, CLEO_EXECUTOR_INGEST=modal):
    # cpu=8, memory=16 GiB
    "modal_analyze_cores": 8,
    "modal_analyze_gib": 16,
    # Our own speech recognition (backend/modal_ears.py): the GPU's price,
    # with its cpu=4, memory=8 GiB
    "modal_a10_s": 0.000275,
    "modal_l4_s": 0.000206,
    "ears_cores": 4,
    "ears_gib": 8,
    # Data that leaves Modal, $ per GiB: billed since 2026-10-01, and what
    # a container stores in R2 counts (its volume doesn't). The first TiB
    # of a month is free; booked as if it were used up: what a video costs
    # must not depend on the day of the month.
    "modal_egress_gib": 0.04,
}
try:
    RATES.update(json.loads(os.environ.get("CLEO_COST_RATES", "") or "{}"))
except ValueError:
    print("[costs] CLEO_COST_RATES is not valid JSON — using defaults",
          flush=True)

_local = threading.local()

# Usage keys whose newest stage replaces the job's value instead of
# adding to it: what the analysis that stands stored itself on Modal
# (worker._analyze_remote; 0 after an analysis on this box) — a retry
# doesn't count it twice.
LATEST = frozenset({"modal_stored_bytes"})

# What Groq says of our day's requests (record_groq_quota) comes along
# with the usage, from Modal too, but is none: the newest word counts, and
# _book makes an event of it instead of a cost of the job.
_QUOTA = ("groq_day_limit", "groq_day_left")

# Our own speech recognition failed and Groq was asked (record_ears_failed):
# counted on the job, and _book makes an event of it (GET /status
# ears_failed).
_EARS_FAILED = "ears_failed"


def _cpu_seconds() -> float:
    """Process + child-process CPU time (ffmpeg runs as a subprocess)."""
    own = resource.getrusage(resource.RUSAGE_SELF)
    kids = resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime + kids.ru_utime + kids.ru_stime


def _add(bucket: dict[str, float], key: str, value: float) -> None:
    bucket[key] = bucket.get(key, 0.0) + float(value)


# A longer prompt costs this many times as much, answer included. (The
# hook search of an hour's video comes near it.)
_LONG_PROMPT: dict[str, tuple[int, float]] = {
    "claude-haiku-5-5": (100_000, 5.0)}


def _current() -> dict[str, float] | None:
    return getattr(_local, "bucket", None)


def record_claude(model: str, usage: Any) -> None:
    """Add one messages.create() usage block (tokens + USD)."""
    bucket = _current()
    if bucket is None or usage is None:
        return
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    c_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    c_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    rate_in = RATES.get(f"{model}:in", RATES["claude-sonnet-4-6:in"])
    rate_out = RATES.get(f"{model}:out", RATES["claude-sonnet-4-6:out"])
    longest, times = _LONG_PROMPT.get(model, (0, 1.0))
    if inp + c_write + c_read > longest:
        rate_in, rate_out = rate_in * times, rate_out * times
    _add(bucket, "claude_tokens_in", inp + c_write + c_read)
    _add(bucket, "claude_tokens_out", out)
    _add(bucket, "usd_claude",
         inp * rate_in + c_write * rate_in * 1.25 + c_read * rate_in * 0.1
         + out * rate_out)


def record_groq(audio_seconds: float) -> None:
    """Add one Groq transcription request (billed min. 10 s each)."""
    bucket = _current()
    if bucket is None:
        return
    billed = max(10.0, float(audio_seconds or 0))
    _add(bucket, "groq_audio_s", billed)
    _add(bucket, "usd_groq", billed * RATES["groq_whisper_s"])


def record_groq_quota(limit: int, left: int) -> None:
    """How many requests a day Groq allows our account, and how many of
    them are left by its newest answer (GET /status groq_low)."""
    bucket = _current()
    if bucket is not None:
        bucket.update(zip(_QUOTA, (float(limit), float(left))))


def record_ears(seconds: float, gpu: str = "A10") -> None:
    """Add seconds of a GPU machine that wrote down speech for us
    (backend/modal_ears.py _paid: the start and the idle time after are in
    them)."""
    bucket = _current()
    if bucket is None:
        return
    per_s = (RATES.get(f"modal_{gpu.lower()}_s", RATES["modal_a10_s"])
             + RATES["modal_core_s"] * RATES["ears_cores"]
             + RATES["modal_gib_s"] * RATES["ears_gib"])
    _add(bucket, "ears_s", seconds)
    _add(bucket, "usd_ears", seconds * per_s)


def record_ears_failed() -> None:
    """Our own speech recognition failed, Groq has to do it."""
    record_event(_EARS_FAILED)


def record_modal(wall_seconds: float, cores: float | None = None,
                 gib: float | None = None, analysis: bool = False) -> None:
    """Add one Modal call (container time ≈ call wall time), by default
    of the render function's size. `analysis`: the upload's analysis
    (analyze_r2), also counted as modal_analyze_s (GET /admin/costs'
    usage: the analyses' share of modal_s)."""
    bucket = _current()
    if bucket is None:
        return
    cores = RATES["modal_cores"] if cores is None else cores
    gib = RATES["modal_gib"] if gib is None else gib
    per_s = (RATES["modal_core_s"] * cores + RATES["modal_gib_s"] * gib)
    _add(bucket, "modal_s", wall_seconds)
    if analysis:
        _add(bucket, "modal_analyze_s", wall_seconds)
    _add(bucket, "usd_modal", wall_seconds * per_s)


def record_modal_egress(stored: dict[str, Any] | None) -> None:
    """Add what a Modal call stored in R2 ({key: bytes}): data that left
    Modal, which it bills besides the call's time."""
    bucket = _current()
    n = sum(v for v in (stored or {}).values() if isinstance(v, (int, float)))
    if bucket is None or not n:
        return
    _add(bucket, "modal_egress_bytes", n)
    _add(bucket, "usd_egress", n / 2**30 * RATES["modal_egress_gib"])


def record_event(name: str) -> None:
    """Count a notable event on the job (e.g. modal_failed → local render)."""
    bucket = _current()
    if bucket is not None:
        _add(bucket, name, 1)


def egress_usd(total_bytes: int) -> float:
    """Railway outbound traffic for serving `total_bytes` once."""
    return total_bytes / 1e9 * RATES["railway_egress_gb"]


def storage_usd(total_bytes: int, days: float,
                rate: str = "railway_volume_gb_month") -> float:
    """Cost of keeping `total_bytes` for `days` (the Railway volume, or
    rate="r2_gb_month")."""
    gb = total_bytes / 1e9
    return gb * RATES[rate] * days / 30


def dir_bytes(path: Path) -> int:
    total = 0
    if path.exists():
        for f in path.rglob("*"):
            try:
                if f.is_file():
                    total += f.stat().st_size
            except OSError:
                pass
    return total


@contextmanager
def collecting(bucket: dict[str, float]):
    """Record this thread's usage into `bucket` (a helper thread of a
    tracked stage, e.g. the post caption next to the render); the owner
    of the stage adds it to its own with merge(). Restores the thread's
    previous bucket afterwards."""
    previous = _current()
    _local.bucket = bucket
    try:
        yield bucket
    finally:
        _local.bucket = previous


def merge(usage: dict[str, float] | None) -> None:
    """Add usage collected elsewhere (collecting) to this thread's
    bucket; nothing outside a tracked stage."""
    bucket = _current()
    if bucket is None or not usage:
        return
    for key, value in usage.items():
        if key in _QUOTA:
            bucket[key] = float(value)
        else:
            _add(bucket, key, value)


@contextmanager
def tracking(job_id: str, stage: str):
    """Collect this thread's usage for `stage` and save it on the job.

    CPU time is measured for the whole process, so jobs that run at
    the same time share their numbers — fine for averages, not exact
    per job. RAM is estimated as 2 GB while the stage runs.
    """
    from backend.jobs import store

    # Whose work this is — known before the stage in case its row is
    # gone by the end.
    try:
        owner_id, test = _whose(store.get(job_id))
    except Exception:
        owner_id, test = None, False
    bucket: dict[str, float] = {}
    _local.bucket = bucket
    cpu0, t0 = _cpu_seconds(), time.monotonic()
    try:
        yield bucket
    finally:
        _local.bucket = None
        cpu_s = max(0.0, _cpu_seconds() - cpu0)
        wall_s = time.monotonic() - t0
        _add(bucket, "railway_cpu_s", cpu_s)
        _add(bucket, f"wall_s_{stage}", wall_s)
        _add(bucket, "usd_railway",
             cpu_s * RATES["railway_vcpu_s"]
             + wall_s * 2 * RATES["railway_ram_gb_s"])

        _book(job_id, stage, bucket, owner_id, test)


def _whose(job: Any) -> tuple[str | None, bool]:
    """(the spend ledger's owner of the job's work — None: an anonymous
    job, or none —, a cost test's job: GET /admin/costs exclude_tests)."""
    if job is None:
        return None, False
    return job.owner_id or None, bool((job.settings or {}).get("_cost_test"))


def _book(job_id: str, stage: str, bucket: dict[str, float],
          owner_id: str | None, test: bool) -> None:
    """What `stage` of a job used (`bucket`): added to the job's costs
    and booked as spend. Never raises."""
    from backend.jobs import store

    limit, left = (bucket.pop(k, None) for k in _QUOTA)
    if limit and left is not None:
        try:
            store.record_event("groq_quota", None,
                               {"limit": int(limit), "left": int(left)})
        except Exception as e:
            print(f"[costs] noting Groq's quota failed: {type(e).__name__}",
                  flush=True)
    if bucket.get(_EARS_FAILED):
        try:
            store.record_event("ears_failed", None, {"stage": stage})
        except Exception as e:
            print(f"[costs] noting ears_failed failed: {type(e).__name__}",
                  flush=True)

    def _merge(job):
        # On the stored job, under its row lock (store.modify): no
        # other stage's costs get lost, in any process.
        nonlocal test
        test = _whose(job)[1]
        merged = dict(job.costs or {})
        for k, v in bucket.items():
            if k in LATEST:
                merged[k] = float(v)
            else:
                _add(merged, k, v)
        merged["usd_total"] = sum(
            v for k, v in merged.items()
            if k.startswith("usd_") and k != "usd_total")
        return {"costs": merged, "updated_at": job.updated_at}
    try:
        store.modify(job_id, _merge)
    except Exception as e:  # never break a job over bookkeeping
        print(f"[costs] save failed for {job_id}: {e}", flush=True)
    # The spend ledger (GET /admin/costs spend_last_24h_usd, the daily
    # cost guard): booked when it happens, whatever becomes of the
    # job — deleted meanwhile (its row gone, the merge above dropped)
    # or later.
    usd = sum(v for k, v in bucket.items()
              if k.startswith("usd_") and k != "usd_total")
    if usd > 0:
        data: dict[str, Any] = {"usd": round(usd, 6), "stage": stage}
        if test:  # a cost-test job (GET /admin/costs exclude_tests)
            data["test"] = True
        try:
            store.record_event("spend", job_id, data)
        except Exception as e:
            print(f"[costs] booking the spend of {job_id} failed: "
                  f"{type(e).__name__}", flush=True)
        # By account: the providers (Groq, Claude, Modal) apart from
        # Railway's estimate (a share of the process's CPU, never
        # counted towards a limit).
        providers = sum(v for k, v in bucket.items()
                        if k.startswith("usd_")
                        and k not in ("usd_total", "usd_railway"))
        try:
            store.record_spend({
                "at": time.time(), "owner_id": owner_id,
                "job_id": job_id, "stage": stage,
                "usd_providers": providers,
                "usd_railway": bucket.get("usd_railway", 0.0),
                "test": test})
        except Exception as e:
            print(f"[costs] booking the spend of {job_id} in the ledger "
                  f"failed: {type(e).__name__}", flush=True)


def book_helper(job: Any, stage: str, future: Any) -> None:
    """A stage of `job` ended without its helper's result (a render that
    failed, its post text still being written): what the helper used —
    the second item of its result, from collecting() — is paid for all
    the same, so it is booked by itself once the `future` is done; nobody
    waits for it. One not started yet is called off instead."""
    if future is None or future.cancel():
        return
    owner_id, test = _whose(job)

    def book(done: Any) -> None:
        try:
            usage = dict(done.result()[1])
        except Exception:
            return                      # it used nothing it could report
        if usage:
            _book(job.id, stage, usage, owner_id, test)
    future.add_done_callback(book)
