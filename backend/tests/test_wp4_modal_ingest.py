"""WP4 phase P1: the analysis on Modal (CLEO_EXECUTOR_INGEST=modal).

The Modal call is faked like the render tests fake render_r2
(test_wp3_render.py FakeR2Modal): spawn() runs the very code analyze_r2
runs in the container — backend/modal_analyze.py run, on the moto R2 —
with the analysis itself (pipeline.analyze_only) stubbed as in
test_wp4_queue.py. Covers dispatch (no local disk gate, the running
limit), the commit, retries, Modal's timeout / crash / deadline, the
fence (in the API and in the container), progress, the parity of a
local and a Modal analysis of the same upload, and that nothing changes
with the switch unset.
"""
from __future__ import annotations

import ast
import dataclasses
import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

import backend.main as M
from backend import (accounts, costs, errors, executor_modal, jobs, leader as
                     task_leader, media, modal_analyze, pipeline, storage,
                     taskq, worker)
from backend import doc as edit_doc
from backend.jobs import store
from conftest import REPO
from test_analysis_doc import _clip, fake_transcription  # noqa: F401 (fixture)
from test_normalize_progress import NORMALIZE, _realtime_ffmpeg, _script

pytestmark = pytest.mark.no_task_leader

V = taskq.WORKER_PROTOCOL


@pytest.fixture(autouse=True)
def queue_on(monkeypatch):
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    monkeypatch.setenv("CLEO_TASK_RETRY_BACKOFF_S", "0,0,0")
    monkeypatch.setenv("CLEO_TASK_HEARTBEAT_S", "0.05")
    monkeypatch.setenv("CLEO_PROVIDER_RETRY_MIN_S", "0")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.02")
    monkeypatch.setenv("CLEO_MODAL_START_TIMEOUT_S", "0")
    for k in ("CLEO_MAX_ANALYZE", "CLEO_MAX_RENDER", "CLEO_MAX_QUEUE",
              "CLEO_MAX_ACTIVE_PER_USER", "CLEO_MAX_RUNNING_INGEST",
              "CLEO_MAX_RUNNING_RENDER", "CLEO_GROQ_ASH_BUDGET",
              "CLEO_PROVIDER_HOLD_S", "CLEO_RENDER_HOLD_S",
              "CLEO_LLM_HOLD_S", "CLEO_LLM_OUTAGE_POLICY",
              "CLEO_FAULT_GROQ_429", "CLEO_TASK_LEASE_S", "MODAL_TOKEN_ID",
              "CLEO_DISK_FACTOR", "CLEO_EXECUTOR_INGEST",
              "CLEO_EXECUTOR_RENDER", "CLEO_MODAL_ANALYZE_DEADLINE_S_MAX"):
        monkeypatch.delenv(k, raising=False)
    import backend.llm
    monkeypatch.setattr(backend.llm, "_client", lambda: None)
    monkeypatch.setattr(executor_modal, "_missing_until", 0.0)


def ts():
    return jobs.task_store()


@pytest.fixture
def leader():
    ld = task_leader.Leader(M._QueueOps(periodic=False))
    yield ld
    ld.stop(grace_s=5)


def _at_work(ld) -> bool:
    """A worker is still at it. It says first what came of its task, then
    books what the attempt cost and clears up: a test that looks at the
    costs, or for what isn't in them, waits for its end."""
    return any(ex.running() for ex in ld._executors.values())


def _settle(ld, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ld.dispatch_once()
        ld.finalize_once()
        s = ts()
        if (not any(s.counts(k)[0] or s.counts(k)[1]
                    for k in ("ingest", "render")) and not s.unfinalized()
                and not _at_work(ld)):
            return
        time.sleep(0.02)
    raise AssertionError(f"queue didn't settle: {ts().queued()} "
                         f"{ts().unfinalized()}")


def _wait_for(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def _events(kind=None):
    """Job events of `kind`; without: the lifecycle events (all but the
    spend ledger's, costs.tracking)."""
    return [e for e in store.events(0)
            if (e["kind"] == kind if kind else e["kind"] != "spend")]


# ── the stubbed analysis (the same for the local and the Modal path) ──

SUBS = [{"start": 0.5, "end": 1.4, "text": "hallo zusammen",
         "original_start": 0.5, "original_end": 1.4},
        {"start": 2.0, "end": 3.1, "text": "und willkommen",
         "original_start": 2.5, "original_end": 3.6}]


def _full_result(output_dir, duration=30.0):
    """What analyze_only returns, with every artifact it stores."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, body in (("normalized.mp4", b"mezz-bytes"),
                       ("proxy.mp4", b"proxy"), ("preview.mp4", b"preview"),
                       ("peaks.bin", b"\x00\x01" * 8),
                       ("poster.jpg", b"jpg"), ("filmstrip.jpg", b"strip")):
        (out / name).write_bytes(body)
    segments = [(0.0, 1.6), (2.4, duration)]
    subs = [dict(s) for s in SUBS]
    doc = edit_doc.build_doc(edit_doc.words_from_units(subs), "de", {},
                             segments=segments)
    return {"normalized_path": str(out / "normalized.mp4"),
            "preview_path": str(out / "preview.mp4"),
            "segments": segments, "subtitles": subs, "duration": duration,
            "cut_ranges": [{"start": 1.6, "end": 2.4, "kind": "pause"}],
            "language": "de", "scene_events": [],
            "audio_warnings": ["audio_quiet"],
            "audio_levels": {"mean_db": -30.5, "max_db": -3.0},
            "doc": doc, "mezz_fps": 30.0, "mezz_cfr": True,
            "audio_loudness": {"I": -18.0}, "format_warning": None,
            "peaks_path": str(out / "peaks.bin"),
            "poster_path": str(out / "poster.jpg"), "font_files": {},
            "filmstrip_path": str(out / "filmstrip.jpg"),
            "filmstrip_meta": {"n": 4, "w": 90, "h": 160}}


@pytest.fixture
def analysis(monkeypatch):
    """analyze_only for both paths (M.analyze_only for the local
    executor, pipeline.analyze_only in the Modal container): `plan`
    holds an exception or a result factory per call."""
    state = {"plan": [], "calls": 0, "dirs": [], "gate": None}

    def analyze(input_path, output_dir, settings, progress_cb, **kw):
        state["calls"] += 1
        state["dirs"].append(output_dir)
        state.setdefault("settings", []).append(dict(settings))
        assert Path(input_path).read_bytes() == b"upload-bytes"
        progress_cb("Transcribing…", 40)
        if state["gate"] is not None:
            assert state["gate"].wait(20)
        state["cancel_check"] = kw.get("cancel_check")
        step = state["plan"].pop(0) if state["plan"] else None
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            return step(output_dir)
        return _full_result(output_dir)
    monkeypatch.setattr(M, "analyze_only", analyze)
    monkeypatch.setattr(pipeline, "analyze_only", analyze)
    return state


# ── fake Modal ───────────────────────────────────────────────────────


class FunctionTimeoutError(Exception):
    """Same class name as modal.exception.FunctionTimeoutError."""


class AtSpawn:
    """spawn() itself raises `exc`: Modal didn't take the call."""

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc


class FakeModal:
    """modal.Function.from_name("cleocuts-render", "analyze_r2"),
    modal.FunctionCall.from_id and the modal.Dict channel. spawn() runs
    backend/modal_analyze.py in a thread, as the real analyze_r2 runs it
    in its container (unless `plan` says otherwise: an exception get()
    raises, AtSpawn(…), "hang" = never a result until cancelled, a
    callable(kw) = its return value, run in the thread)."""

    def __init__(self):
        self.plan: list = []
        self.spawns: list[dict] = []
        self.names: list[str] = []
        self.cancelled = 0
        self.cancelled_ids: list[str] = []
        self.calls: dict[str, object] = {}
        self.data: dict = {}
        # True: every Dict operation fails (a Modal Dict incident).
        self.dict_down = False
        # Containers Modal says the function has (get_current_stats).
        self.runners = 1
        self.dict_names: list[str] = []
        self.progress_seen: list = []
        fake = self

        class _Call:
            def __init__(self, outcome, n):
                self.object_id = f"fc-fake{n}"
                self.stop = threading.Event()
                self.result = None
                self.error = None
                self.thread = None
                if outcome == "hang" or callable(outcome) and not isinstance(
                        outcome, BaseException):
                    def body():
                        try:
                            if outcome == "hang":
                                self.stop.wait(30)
                                raise RuntimeError("cancelled")
                            self.result = outcome(fake.spawns[n])
                            if self.result == "hang":
                                self.stop.wait(30)
                                raise RuntimeError("cancelled")
                        except BaseException as e:
                            self.error = e
                    self.thread = threading.Thread(target=body, daemon=True)
                    self.thread.start()
                elif isinstance(outcome, BaseException):
                    self.error = outcome
                else:
                    self.result = outcome

            def get(self, timeout=None):
                if self.thread is not None:
                    self.thread.join(timeout)
                    if self.thread.is_alive():
                        raise TimeoutError()
                if self.error is not None:
                    raise self.error
                return self.result

            def cancel(self):
                fake.cancelled += 1
                fake.cancelled_ids.append(self.object_id)
                self.stop.set()

            def get_call_graph(self):
                return []

        class _Fn:
            def spawn(self, **kw):
                n = len(fake.spawns)
                fake.spawns.append(kw)
                out = fake.plan.pop(0) if fake.plan else "ok"
                if isinstance(out, AtSpawn):
                    raise out.exc
                if out == "ok":
                    out = fake.run
                call = _Call(out, n)
                fake.calls[call.object_id] = call
                return call

            def get_current_stats(self):
                return types.SimpleNamespace(num_total_runners=fake.runners,
                                             backlog=0)

        class _Function:
            @staticmethod
            def from_name(app, name):
                fake.names.append(f"{app}/{name}")
                return _Fn()

        class _FunctionCall:
            @staticmethod
            def from_id(call_id):
                return fake.calls[call_id]

        class _DictObj:
            def get(self, key, default=None):
                if fake.dict_down:
                    raise ConnectionError("dict down")
                return fake.data.get(key, default)

            def put(self, key, value, skip_if_exists=False):
                if fake.dict_down:
                    raise ConnectionError("dict down")
                if key.startswith("progress:"):
                    fake.progress_seen.append(value)
                fake.data[key] = value
                return True

            def pop(self, key, default=None):
                if fake.dict_down:
                    raise ConnectionError("dict down")
                return fake.data.pop(key, default)

        class _Dict:
            @staticmethod
            def from_name(name, create_if_missing=False):
                fake.dict_names.append(name)
                return _DictObj()

        self.module = types.SimpleNamespace(Function=_Function, Dict=_Dict,
                                            FunctionCall=_FunctionCall)

    def run(self, kw):
        """What analyze_r2 does in the container."""
        modal_analyze.apply_env(kw.get("env"))
        return modal_analyze.run(kw["job_id"], kw["source_key"],
                                 kw["settings"], token=kw["token"],
                                 degraded=kw.get("degraded", False),
                                 bucket=kw.get("bucket"),
                                 gate=kw.get("gate", False))


@pytest.fixture
def fake_modal(monkeypatch):
    fake = FakeModal()
    monkeypatch.setitem(sys.modules, "modal", fake.module)
    return fake


@pytest.fixture
def modal_on(monkeypatch, r2, fake_modal):
    monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "modal")
    monkeypatch.setenv("MODAL_TOKEN_ID", "tok")
    return fake_modal


def _r2_upload_job(r2, owner=None, seconds=None, settings=None, size=0.0,
                   body=b"upload-bytes"):
    key = f"uploads/{os.urandom(16).hex()}.mp4"
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=body)
    job = store.create(None, settings or {}, owner_id=owner, source_key=key,
                       media_store="r2")
    if owner and seconds:
        accounts.charge(job.id, owner, seconds, enforce=False)
    tid, _ = ts().enqueue(
        job.id, "ingest", {"v": V, "job_id": job.id, "source_key": key,
                           "charged_s": seconds, "est_audio_s": 10,
                           "size": float(size)},
        owner_id=owner, max_attempts=taskq.max_attempts(),
        job_change=dict(status="processing", message="queued"))
    return store.get(job.id), tid


def _keys(r2, job_id):
    out = r2.list_objects_v2(Bucket=storage.bucket(),
                             Prefix=f"jobs/{job_id}/").get("Contents", [])
    return sorted(o["Key"][len(f"jobs/{job_id}/"):] for o in out)


# ── dispatch + commit ────────────────────────────────────────────────


def test_modal_analysis_dispatch_and_commit(leader, analysis, modal_on, r2,
                                            monkeypatch):
    # The local executor's disk gate would hold this upload for ever:
    # the Modal executor doesn't look at this box's disk.
    monkeypatch.setenv("CLEO_DISK_FACTOR", "1e9")
    job, tid = _r2_upload_job(r2, size=2e9, seconds=None,
                              settings={"style": "tight"})
    _settle(leader)
    [kw] = modal_on.spawns
    assert modal_on.names == ["cleocuts-render/analyze_r2"]
    assert (kw["job_id"], kw["source_key"]) == (job.id, job.source_key)
    assert kw["token"] == f"{tid}:1" and kw["bucket"] == storage.bucket()
    assert kw["settings"]["style"] == "tight"
    assert kw["settings"]["_max_seconds"] == 30 * 60 + 1   # CLEO_MAX_MINUTES
    t = ts().get(tid)
    assert (t.state, t.executor, t.attempts) == ("succeeded", "modal", 1)
    assert t.result["executor"] == "modal"
    assert set(t.result["modal_timings"]) >= {"get", "analyze", "put",
                                              "total"}
    got = store.get(job.id)
    p = f"jobs/{job.id}/"
    assert got.status == "awaiting_review" and got.media_store == "r2"
    assert (got.mezz_key, got.proxy_key, got.preview_key) == (
        p + "mezz.mp4", p + "proxy.mp4", p + "preview/v1.mp4")
    assert got.peaks_key == p + "peaks.bin" and got.poster_key
    assert got.filmstrip_key and got.filmstrip_meta == {"n": 4, "w": 90,
                                                         "h": 160}
    assert got.doc and got.doc["language"] == "de"
    assert got.segments == [(0.0, 1.6), (2.4, 30.0)]
    assert _keys(r2, job.id) == ["filmstrip.jpg", "mezz.mp4", "peaks.bin",
                                 "poster.jpg", "preview/v1.mp4", "proxy.mp4"]
    assert got.media_bytes[p + "mezz.mp4"] == len(b"mezz-bytes")
    # Ran in the "container"'s own temp dir, not in this box's workspace.
    assert not analysis["dirs"][0].startswith(str(M._TMP_ROOT))
    assert not (Path(M._TMP_ROOT) / "jobs" / job.id).exists()
    # The upload object is gone after the commit, as on the local path.
    assert media.size(job.source_key, store="r2") is None
    assert [e["kind"] for e in _events()] == ["analysis_done"]
    assert "modal_s" in got.costs and got.costs["usd_modal"] > 0
    # What the container stored is no upload from the API (GET
    # /admin/costs' egress estimate): it left Modal, which bills it.
    stored = sum(got.media_bytes.values())
    assert got.costs["modal_stored_bytes"] == stored
    assert got.costs["modal_egress_bytes"] == stored
    assert got.costs["usd_egress"] == pytest.approx(
        stored / 2**30 * costs.RATES["modal_egress_gib"])
    # The progress channel is cleaned up.
    assert not [k for k in modal_on.data if k.startswith("progress:")]
    assert modal_on.data[f"fence:{job.id}"] == f"{tid}:1"


def test_parity_local_and_modal_store_the_same(leader, analysis, r2,
                                               fake_modal, monkeypatch):
    """The same upload analysed by the local executor and by the Modal
    one: identical job fields and artifact keys."""
    local, ltid = _r2_upload_job(r2, settings={"style": "tight"})
    _settle(leader)
    assert ts().get(ltid).executor == "local" and not fake_modal.spawns
    monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "modal")
    monkeypatch.setenv("MODAL_TOKEN_ID", "tok")
    remote, rtid = _r2_upload_job(r2, settings={"style": "tight"})
    _settle(leader)
    assert ts().get(rtid).executor == "modal" and len(fake_modal.spawns) == 1
    assert analysis["settings"][0] == analysis["settings"][1]

    def norm(value, job_id):
        if isinstance(value, str):
            return value.replace(job_id, "<id>")
        if isinstance(value, dict):
            return {norm(k, job_id): norm(v, job_id) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(norm(v, job_id) for v in value)
        return value
    skip = {"id", "created_at", "updated_at", "expires_at", "costs",
            "source_key", "analysis_started_at"}

    def fields(job):
        d = dataclasses.asdict(store.get(job.id))
        return {k: norm(v, job.id) for k, v in d.items() if k not in skip}
    a, b = fields(local), fields(remote)
    assert a.keys() == b.keys()
    assert {k: (a[k], b[k]) for k in a if a[k] != b[k]} == {}
    assert a["status"] == "awaiting_review" and a["doc"]
    assert _keys(r2, local.id) == _keys(r2, remote.id)
    tl, tr = ts().get(ltid).result, ts().get(rtid).result
    assert {k: v for k, v in tl.items() if k not in ("work_s", "worker")} == {
        k: v for k, v in tr.items()
        if k not in ("work_s", "worker", "executor", "modal_timings")}


def _without_preview(output_dir):
    """analyze_only's result with CLEO_PROXY_VIDEO=direct: no preview.mp4."""
    res = _full_result(output_dir)
    Path(res["preview_path"]).unlink()
    res["preview_path"] = None
    return res


@pytest.mark.parametrize("executor", ["local", "modal"])
def test_proxy_playback_stores_no_first_preview(leader, analysis, r2, fake_modal,
                                                monkeypatch, executor):
    """CLEO_PROXY_VIDEO=direct reaches the Modal container with the call (the
    analysis there skips the first preview too), and both executors
    commit a job without one: version 0, no segments, no preview key."""
    monkeypatch.setenv("CLEO_PROXY_VIDEO", "direct")
    if executor == "modal":
        monkeypatch.setenv("CLEO_DISK_FACTOR", "1e9")
        monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "modal")
        monkeypatch.setenv("MODAL_TOKEN_ID", "tok")
    analysis["plan"].append(_without_preview)
    job, tid = _r2_upload_job(r2)
    _settle(leader)
    assert ts().get(tid).executor == executor
    if executor == "modal":
        [kw] = fake_modal.spawns
        assert kw["env"]["CLEO_PROXY_VIDEO"] == "direct"
    got = store.get(job.id)
    p = f"jobs/{job.id}/"
    assert got.status == "awaiting_review"
    assert (got.proxy_key, got.preview_key) == (p + "proxy.mp4", None)
    assert (got.preview_version, got.preview_segments) == (0, [])
    assert got._has_proxy()
    assert _keys(r2, job.id) == ["filmstrip.jpg", "mezz.mp4", "peaks.bin",
                                 "poster.jpg", "proxy.mp4"]


def test_job_outside_r2_is_analysed_here(leader, analysis, modal_on):
    """A job whose upload is a file on this box (from before the switch
    to R2) can't go to Modal: analysed locally, as before."""
    src = Path(M._WORK_ROOT) / "uploads"
    src.mkdir(parents=True, exist_ok=True)
    f = src / f"in-{time.time_ns()}.mp4"
    f.write_bytes(b"upload-bytes")
    job = store.create(str(f), {})
    tid, _ = ts().enqueue(job.id, "ingest", {"v": V, "job_id": job.id,
                                             "est_audio_s": 10, "size": 0},
                          job_change=dict(status="processing"))
    _settle(leader)
    assert not modal_on.spawns
    assert ts().get(tid).state == "succeeded"
    assert store.get(job.id).status == "awaiting_review"


# ── retries, timeout, crash, deadline ────────────────────────────────


def test_modal_timeout_fails_at_once_and_refunds(leader, analysis, modal_on,
                                                 r2, auth_on):
    """Modal's function timeout: as the local executor's timeout — the
    same input would hit it again: no retry, refunded."""
    job, tid = _r2_upload_job(r2, owner="user_a", seconds=40)
    modal_on.plan = [FunctionTimeoutError("7200 s")]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts, t.error_code) == ("failed", 1, taskq.TIMEOUT)
    assert "analyze_timeout" in t.last_error
    assert len(modal_on.spawns) == 1
    got = store.get(job.id)
    assert got.status == "error" and got.refunded
    assert accounts.get_usage(job.id)["refunded"]
    [ev] = _events()
    assert ev["kind"] == "analysis_failed" and ev["data"]["refunded"]


def test_modal_crash_exhausted_fails_and_refunds_once(leader, analysis,
                                                      modal_on, r2, auth_on):
    job, tid = _r2_upload_job(r2, owner="user_a", seconds=40)
    modal_on.plan = [RuntimeError("container exited (OOM)")] * 3
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("dead", 3)
    got = store.get(job.id)
    assert (got.status, got.error_code, got.refunded) == (
        "error", "processing_interrupted", True)
    assert accounts.get_usage(job.id)["refunded"]
    [ev] = _events()
    assert ev["kind"] == "analysis_failed" and ev["data"]["refunded"]
    assert analysis["calls"] == 0
    # The upload goes with the failed job now; jobs/{id}/ only after
    # Modal's function timeout (a put of a call still running).
    gc = {r["prefix"]: r["not_before"] for r in store.gc_all()}
    now = time.time()
    assert gc[job.source_key] <= now + 1
    assert gc[media.job_prefix(job.id)] >= now + executor_modal.FUNCTION_TIMEOUT_S


def test_no_result_within_the_deadline_cancels_and_fails(
        leader, analysis, modal_on, r2, monkeypatch):
    monkeypatch.setenv("CLEO_MODAL_ANALYZE_DEADLINE_S_MAX", "0.3")
    job, tid = _r2_upload_job(r2)
    modal_on.plan = ["hang"]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts, t.error_code) == ("failed", 1, taskq.TIMEOUT)
    assert "analyze_timeout" in t.last_error
    assert modal_on.cancelled >= 1
    assert store.get(job.id).status == "error"
    # the metrics name it (it was "unknown")
    [ev] = _events("analysis_failed")
    assert ev["data"]["code"] == "analyze_timeout"


# ── signs of life (2026-11-30) ───────────────────────────────────────
# A 1-min upload's call never delivered: the job waited for the whole
# deadline (900 + 3 x 60 + 2 = 1082 s, the measured ~18 min), then failed
# without another attempt and was counted as "unknown". The container
# now beats (modal_analyze.ALIVE_EVERY_S); the API ends an attempt without
# any sign of life, or whose heartbeat stopped, as ours: retried.


def test_no_sign_of_life_is_given_up_and_retried_on_a_fresh_container(
        leader, analysis, modal_on, r2, monkeypatch):
    monkeypatch.setenv("CLEO_MODAL_LIFE_START_S", "1.0")
    job, tid = _r2_upload_job(r2)
    modal_on.plan = ["hang"]          # then the real container code
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 2)
    assert len(modal_on.spawns) == 2
    assert modal_on.cancelled_ids[:1] == ["fc-fake0"]   # the silent one
    assert store.get(job.id).status == "awaiting_review"
    assert [e["kind"] for e in _events()] == ["analysis_done"]
    # the API drops each attempt's heartbeat key when the attempt ends
    assert not [k for k in modal_on.data if k.startswith("alive:")]


def test_a_silent_container_is_given_up_and_retried(leader, analysis,
                                                     modal_on, r2,
                                                     monkeypatch):
    monkeypatch.setenv("CLEO_MODAL_LIFE_SILENCE_S", "1.0")
    # (the retry, a real container run, keeps beating)
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")

    beats = []

    def beat_once_then_hang(kw):
        key = modal_analyze.alive_key(kw["job_id"], kw["token"])
        modal_on.data[key] = {"t": 1.0, "n": 1}
        beats.append(key)
        return "hang"
    job, tid = _r2_upload_job(r2)
    modal_on.plan = [beat_once_then_hang]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 2)
    assert modal_on.cancelled_ids[:1] == ["fc-fake0"]
    assert store.get(job.id).status == "awaiting_review"
    # The gone container's heartbeat doesn't stay behind in the channel.
    assert beats and beats[0] not in modal_on.data


def test_the_last_silent_attempt_names_its_cause(leader, analysis, modal_on,
                                                 r2, monkeypatch):
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    monkeypatch.setenv("CLEO_MODAL_LIFE_START_S", "1.0")
    job, tid = _r2_upload_job(r2)
    modal_on.plan = ["hang"]
    _settle(leader)
    t = ts().get(tid)
    assert t.state == "dead" and "analyze_unavailable" in t.last_error
    assert store.get(job.id).error_code == "processing_interrupted"
    [ev] = _events("analysis_failed")
    assert ev["data"]["code"] == "analyze_unavailable"


def test_the_last_stalled_attempt_names_its_cause(leader, analysis, modal_on,
                                                  r2, monkeypatch):
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    monkeypatch.setenv("CLEO_MODAL_LIFE_SILENCE_S", "1.0")

    def beat_once_then_hang(kw):
        key = modal_analyze.alive_key(kw["job_id"], kw["token"])
        modal_on.data[key] = {"t": 1.0, "n": 1, "idle": 0.0}
        return "hang"
    job, tid = _r2_upload_job(r2)
    modal_on.plan = [beat_once_then_hang]
    _settle(leader)
    t = ts().get(tid)
    assert t.state == "dead" and "analyze_stalled" in t.last_error
    assert "went silent" in t.last_error
    assert store.get(job.id).error_code == "processing_interrupted"
    [ev] = _events("analysis_failed")
    assert ev["data"]["code"] == "analyze_stalled"


def test_the_last_stuck_attempt_names_its_cause(leader, analysis, modal_on,
                                                r2, monkeypatch):
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    monkeypatch.setenv("CLEO_MODAL_STUCK_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.05")
    release = threading.Event()

    def hangs(output_dir):
        release.wait(10)
        return _full_result(output_dir)
    analysis["plan"] = [hangs]
    job, tid = _r2_upload_job(r2)
    try:
        _settle(leader)
        t = ts().get(tid)
        assert t.state == "dead" and "analyze_stalled" in t.last_error
        assert "is stuck" in t.last_error
        [ev] = _events("analysis_failed")
        assert ev["data"]["code"] == "analyze_stalled"
    finally:
        release.set()
        th = modal_on.calls["fc-fake0"].thread
        th.join(10)
        assert not th.is_alive()


def test_a_beating_container_is_not_cut_off(leader, analysis, modal_on, r2,
                                            monkeypatch):
    """A long step without progress (a long transcription): the heartbeat
    keeps the attempt alive past the silence limit."""
    monkeypatch.setenv("CLEO_MODAL_LIFE_START_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_LIFE_SILENCE_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")

    def slow(output_dir):
        time.sleep(2.5)
        return _full_result(output_dir)
    analysis["plan"] = [slow]
    job, tid = _r2_upload_job(r2)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 1)
    assert len(modal_on.spawns) == 1 and modal_on.cancelled == 0
    assert store.get(job.id).status == "awaiting_review"


def test_a_container_without_heartbeat_keeps_the_deadline(
        leader, analysis, modal_on, r2, monkeypatch):
    """A container from before the heartbeat (a deploy in between) writes
    progress only: the silence rule never applies to it; the deadline
    still does."""
    monkeypatch.setenv("CLEO_MODAL_LIFE_SILENCE_S", "0.2")
    monkeypatch.setenv("CLEO_MODAL_ANALYZE_DEADLINE_S_MAX", "1.0")

    def progress_once_then_hang(kw):
        key = modal_analyze.progress_key(kw["job_id"], kw["token"])
        modal_on.data[key] = {"text": "Transcribing…", "code": None,
                              "params": {}, "pct": 40.0, "t": 1.0}
        return "hang"
    job, tid = _r2_upload_job(r2)
    modal_on.plan = [progress_once_then_hang]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts, t.error_code) == ("failed", 1, taskq.TIMEOUT)
    assert "analyze_timeout" in t.last_error


class _PlainDict(dict):
    def put(self, key, value, skip_if_exists=False):
        self[key] = value
        return True

    def pop(self, key, default=None):
        return dict.pop(self, key, default)


def test_container_heartbeat_runs_until_the_end():
    d = _PlainDict()
    key = modal_analyze.alive_key("abcdefabcdef", "7:1")
    ch = modal_analyze.Channel(d, "abcdefabcdef", "7:1")
    ch.start_alive(0.02)
    assert _wait_for(lambda: (d.get(key) or {}).get("n", 0) >= 3, 5)
    ch.stop_alive()
    n = d[key]["n"]
    time.sleep(0.1)
    assert d[key]["n"] == n           # the thread is gone: no late write
    assert modal_analyze.Channel(None, "abcdefabcdef", "7:1").start_alive(
        0.02) is None                 # no channel: nothing to do


def test_container_heartbeat_says_how_long_the_analysis_was_quiet():
    """idle: seconds since the analysis last reported progress or checked
    for a cancel — what tells a stuck call from a long step."""
    d = _PlainDict()
    key = modal_analyze.alive_key("abcdefabcdef", "7:1")
    ch = modal_analyze.Channel(d, "abcdefabcdef", "7:1")
    ch.start_alive(0.02)
    try:
        assert _wait_for(lambda: d[key]["idle"] >= 0.3, 5)
        ch.progress("Transcribing…", 40)
        assert _wait_for(lambda: d[key]["idle"] < 0.1, 5)
        assert _wait_for(lambda: d[key]["idle"] >= 0.3, 5)
        ch.fenced()                    # a cancel check counts too
        assert _wait_for(lambda: d[key]["idle"] < 0.1, 5)
    finally:
        ch.stop_alive()


def test_container_heartbeat_carries_the_usage_so_far():
    """usage: the attempt's costs as they grow (Groq, Claude) — what the
    API books when the call never comes back."""
    d = _PlainDict()
    key = modal_analyze.alive_key("abcdefabcdef", "7:1")
    usage: dict[str, float] = {}
    ch = modal_analyze.Channel(d, "abcdefabcdef", "7:1")
    ch.start_alive(0.02, usage)
    try:
        assert _wait_for(lambda: d[key].get("usage") == {}, 5)
        usage["usd_groq"] = 0.0185
        assert _wait_for(lambda: d[key]["usage"] == {"usd_groq": 0.0185}, 5)
    finally:
        ch.stop_alive()


def test_a_given_up_attempt_books_what_its_container_spent(
        leader, analysis, modal_on, r2, monkeypatch):
    """Its call never comes back, so no usage with it: the Groq / Claude
    its last heartbeat reported go into the job's costs and the spend
    ledger all the same (also a job deleted mid-analysis, a timeout).
    Before: lost — the daily cost guard saw only the Modal time."""
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    monkeypatch.setenv("CLEO_MODAL_LIFE_SILENCE_S", "1.0")

    def paid_then_hang(kw):
        key = modal_analyze.alive_key(kw["job_id"], kw["token"])
        modal_on.data[key] = {"t": 1.0, "n": 1, "idle": 0.0, "usage": {
            "groq_audio_s": 600.0, "usd_groq": 0.0185, "usd_claude": 0.004,
            "bogus": "x", "flag": True}}
        return "hang"
    job, tid = _r2_upload_job(r2)
    modal_on.plan = [paid_then_hang]
    _settle(leader)
    assert ts().get(tid).state == "dead"
    got = store.get(job.id)
    assert got.costs["usd_groq"] == pytest.approx(0.0185)
    assert got.costs["usd_claude"] == pytest.approx(0.004)
    assert got.costs["groq_audio_s"] == 600.0
    assert "bogus" not in got.costs and "flag" not in got.costs
    [spend] = [e["data"] for e in store.events(0, kinds=("spend",))
               if e["job_id"] == job.id and e["data"]["stage"] == "analyze"]
    assert spend["usd"] >= 0.0185 + 0.004


def test_a_returned_call_books_its_usage_once(leader, analysis, modal_on,
                                              r2, monkeypatch):
    """The heartbeats carried the usage too; the call's own result is what
    counts — once."""
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.05")

    def pays(output_dir):
        costs.record_groq(600.0)
        time.sleep(0.4)                   # a few heartbeats carry it
        return _full_result(output_dir)
    analysis["plan"] = [pays]
    job, tid = _r2_upload_job(r2)
    _settle(leader)
    assert ts().get(tid).state == "succeeded"
    assert store.get(job.id).costs["groq_audio_s"] == 600.0


def test_a_channel_down_from_the_start_leaves_the_deadline_alone(
        leader, analysis, modal_on, r2, monkeypatch):
    """No working channel when the call is spawned (a Modal Dict
    incident): no heartbeat can come, so the life rules don't apply —
    the analysis finishes as before."""
    monkeypatch.setenv("CLEO_MODAL_LIFE_START_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_LIFE_SILENCE_S", "1.0")
    modal_on.dict_down = True

    def slow(output_dir):
        time.sleep(2.5)
        return _full_result(output_dir)
    analysis["plan"] = [slow]
    job, tid = _r2_upload_job(r2)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 1)
    assert modal_on.cancelled == 0
    assert store.get(job.id).status == "awaiting_review"


def test_a_channel_that_stops_answering_is_not_silence(
        leader, analysis, modal_on, r2, monkeypatch):
    """The Dict fails for a while mid-analysis: the API can't read the
    heartbeat, which says nothing about the container — silence counts
    again only once the channel answers."""
    monkeypatch.setenv("CLEO_MODAL_LIFE_START_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_LIFE_SILENCE_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.05")

    def outage(output_dir):
        modal_on.dict_down = True
        time.sleep(2.5)                  # longer than the silence limit
        modal_on.dict_down = False
        time.sleep(0.3)
        return _full_result(output_dir)
    analysis["plan"] = [outage]
    job, tid = _r2_upload_job(r2)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 1)
    assert modal_on.cancelled == 0
    assert store.get(job.id).status == "awaiting_review"


def test_a_stuck_analysis_is_given_up_and_retried(
        leader, analysis, modal_on, r2, monkeypatch):
    """The container is alive (its heartbeat goes on) but the analysis
    hangs — an RPC or an encode without a bound: it is given up as
    stalled and retried, not waited out to a final timeout."""
    monkeypatch.setenv("CLEO_MODAL_STUCK_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.05")
    release = threading.Event()

    def hangs(output_dir):
        release.wait(10)                  # no progress, no cancel check
        return _full_result(output_dir)
    analysis["plan"] = [hangs]
    job, tid = _r2_upload_job(r2)
    try:
        _settle(leader)
        t = ts().get(tid)
        assert (t.state, t.attempts) == ("succeeded", 2)
        assert modal_on.cancelled_ids[:1] == ["fc-fake0"]
        assert store.get(job.id).status == "awaiting_review"
        assert [e["kind"] for e in _events()] == ["analysis_done"]
    finally:
        release.set()
        th = modal_on.calls["fc-fake0"].thread
        th.join(10)
        assert not th.is_alive()


def test_a_long_step_that_checks_for_cancel_is_not_stuck(
        leader, analysis, modal_on, r2, monkeypatch):
    monkeypatch.setenv("CLEO_MODAL_STUCK_S", "1.0")
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.05")

    def long_step(output_dir):
        end = time.monotonic() + 3.0
        while time.monotonic() < end:
            analysis["cancel_check"]()
            time.sleep(0.05)
        return _full_result(output_dir)
    analysis["plan"] = [long_step]
    job, tid = _r2_upload_job(r2)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 1)
    assert modal_on.cancelled == 0


def test_stuck_limit_defaults(monkeypatch):
    monkeypatch.delenv("CLEO_MODAL_STUCK_S", raising=False)
    assert executor_modal.stuck_limit(1082.0) == 900.0     # 1-min video
    assert executor_modal.stuck_limit(7500.0) == 3750.0    # the longest
    monkeypatch.setenv("CLEO_MODAL_STUCK_S", "0")
    assert executor_modal.stuck_limit(7500.0) == 0.0       # off


# ── a long normalize: its progress (the real analysis in the container) ──


@pytest.fixture
def real_analysis(monkeypatch, tmp_path, fake_transcription):  # noqa: F811
    """pipeline.analyze_only itself in the "container" (transcription and
    the LLM stubbed), on a real upload; its progress reports quicker."""
    monkeypatch.setenv("CLEO_MODAL_ALIVE_EVERY_S", "0.05")
    monkeypatch.setenv("CLEO_MODAL_POLL_S", "0.05")
    # (modal_analyze.run sets it for the container's process: kept here)
    monkeypatch.setenv("CLEO_FFMPEG_THREADS", "2")
    monkeypatch.setattr(pipeline, "_PROGRESS_EVERY_S", 0.25)
    return tmp_path


def test_a_long_normalize_that_moves_on_is_not_stuck(
        leader, modal_on, r2, monkeypatch, real_analysis):
    """The normalize runs far longer than the stuck limit (7 s, read at
    real time, against 3 s) and reports its progress as it goes: the
    heartbeat's idle stays low and the attempt is not given up, and the
    percent moved during it (3 to 9). Before, it said nothing until it
    ended: a 60-min 4K 60 fps HDR take (over an hour of normalize, the
    stuck limit 3,750 s) was given up as stuck on every attempt."""
    monkeypatch.setenv("CLEO_MODAL_STUCK_S", "3.0")
    rt = _realtime_ffmpeg(real_analysis)  # written once (see there)
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: rt)
    clip = _clip(real_analysis / "in.mp4", 7.0)
    job, tid = _r2_upload_job(r2, body=clip.read_bytes())
    t0 = time.monotonic()
    _settle(leader, timeout=120)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 1), t.last_error
    assert modal_on.cancelled == 0 and len(modal_on.spawns) == 1
    # The normalize really ran at real time. -re reads about the first
    # 0.5 s at once (ffmpeg's initial read burst): the 7 s clip takes
    # about 6.5 s on its own, still twice the 3 s stuck limit.
    assert time.monotonic() - t0 >= 6.0
    got = store.get(job.id)
    assert got.status == "awaiting_review" and got.mezz_key and got.proxy_key
    norm = [v["pct"] for v in modal_on.progress_seen
            if v.get("code") == "analyze.normalize" and v["pct"] > 3]
    assert len(norm) >= 3 and norm == sorted(norm) and norm[-1] <= 9, norm


def test_a_normalize_that_hangs_is_still_stuck(leader, modal_on, r2,
                                              monkeypatch, real_analysis):
    """An encode whose output stands still while ffmpeg goes on printing
    its report (a hung decoder) reports nothing: the stuck rule gives the
    attempt up as before — progress is no blanket sign of life."""
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    monkeypatch.setenv("CLEO_MODAL_STUCK_S", "1.5")
    hung = _script(real_analysis, "ffmpeg-hung", (
        f"real = {pipeline.get_ffmpeg_path()!r}\n"
        f"if {NORMALIZE!r} in ' ' + ' '.join(args) + ' ':\n"
        "    for _ in range(80):            # 4 s at the same time\n"
        "        block(0.4)\n"
        "        time.sleep(0.05)\n"
        "    sys.exit(1)\n"
        "os.execv(real, [real, *args])\n"))
    monkeypatch.setattr(pipeline, "get_ffmpeg_path", lambda: hung)
    clip = _clip(real_analysis / "in.mp4", 3.0)
    job, tid = _r2_upload_job(r2, body=clip.read_bytes())
    try:
        _settle(leader, timeout=60)
        t = ts().get(tid)
        assert t.state == "dead" and "analyze_stalled" in t.last_error
        assert "is stuck" in t.last_error
        assert modal_on.cancelled_ids[:1] == ["fc-fake0"]
    finally:
        th = modal_on.calls["fc-fake0"].thread
        th.join(30)
        assert not th.is_alive()


def test_the_media_goes_first_when_the_run_is_cancelled_at_its_end(
        analysis, r2, fake_modal, monkeypatch):
    """Modal cancels an input by raising in the run's thread: one landing
    while the heartbeat stops must not leave the user's video on a warm
    container."""
    class InputCancellation(BaseException):
        pass

    def cancelled_here(self):
        raise InputCancellation()
    monkeypatch.setattr(modal_analyze.Channel, "stop_alive", cancelled_here)
    made = []
    real_mkdtemp = modal_analyze.tempfile.mkdtemp

    def mkdtemp(*a, **k):
        made.append(real_mkdtemp(*a, **k))
        return made[-1]
    monkeypatch.setattr(modal_analyze.tempfile, "mkdtemp", mkdtemp)
    job, tid = _r2_upload_job(r2)
    with pytest.raises(InputCancellation):
        modal_analyze.run(job.id, job.source_key, {}, token=f"{tid}:1")
    assert made and not Path(made[0]).exists()


def test_modal_unavailable_is_infra_retried(leader, analysis, modal_on, r2,
                                            monkeypatch):
    class AuthError(Exception):
        pass
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    job, tid = _r2_upload_job(r2)
    modal_on.plan = [AuthError("token rejected")]
    _settle(leader)
    t = ts().get(tid)
    assert t.state == "dead" and t.error_code == taskq.ATTEMPTS_EXHAUSTED
    assert "analyze_unavailable" in t.last_error
    assert store.get(job.id).error_code == "processing_interrupted"


def _named(name: str, base: type = Exception) -> BaseException:
    """An exception with the class name of one of Modal's client."""
    return type(name, (base,), {})("not now")


def _until_waiting(ld, tid):
    for _ in range(200):
        ld.dispatch_once()
        ld.finalize_once()
        t = ts().get(tid)
        if t.provider_waits or t.finalized_at:
            assert _wait_for(lambda: not _at_work(ld))
            return t
        time.sleep(0.02)
    raise AssertionError(f"still under way: {t}")


def _of_modal(job_id) -> dict:
    """What a job pays Modal for: time, and the data it sent."""
    booked = store.get(job_id).costs
    assert "wall_s_analyze" in booked        # (its attempt is in there)
    return {k: v for k, v in booked.items()
            if k.startswith(("modal_", "usd_modal", "usd_egress"))
            and k != "modal_failed"}


@pytest.mark.parametrize("exc", [
    # the spend limit, a quota, or throttled for a minute; the token
    _named("ResourceExhaustedError"), _named("AuthError"),
    _named("PermissionDeniedError"),
    # its API can't be reached, or is in trouble itself
    _named("ConnectionError"), _named("ServiceError"),
    _named("InternalError"), _named("StreamTerminatedError"),
    ConnectionRefusedError(111, "refused"), TimeoutError("connecting"),
], ids=lambda e: type(e).__name__)
def test_a_call_modal_doesnt_take_waits_for_free(leader, analysis, modal_on,
                                                 r2, auth_on, exc):
    """Nothing ran and nothing is billed: the task goes back in line, no
    attempt spent, and the breaker hears of it. Nobody's failure: no
    event, no error report; it goes on when Modal is back."""
    job, tid = _r2_upload_job(r2, owner="user_a", seconds=40)
    modal_on.plan = [AtSpawn(exc)]
    t = _until_waiting(leader, tid)
    assert (t.state, t.error_code, t.provider_waits, t.counted) == (
        "queued", taskq.PROVIDER_MODAL, 1, 1)
    assert "analyze_unavailable" in t.last_error
    assert t.started_at is None              # no Groq audio
    assert ts().breaker("modal").failures == 1
    got = store.get(job.id)
    assert (got.status, got.stage) == ("processing", "queued")
    assert _of_modal(job.id) == {}
    _settle(leader)
    assert ts().get(tid).state == "succeeded"
    # Paid for once: the call that was served.
    sent = sum(store.get(job.id).media_bytes.values())
    assert _of_modal(job.id)["modal_egress_bytes"] == sent
    assert ts().breaker("modal").failures == 0
    assert not accounts.get_usage(job.id)["refunded"]
    assert [e["kind"] for e in _events()] == ["analysis_done"]


def test_a_call_modal_never_starts_waits_for_free(leader, analysis, modal_on,
                                                  r2, monkeypatch):
    """Taken, but no container for it within the start timeout and none at
    all for the function: cancelled, not billed, waits like the above."""
    monkeypatch.setenv("CLEO_MODAL_START_TIMEOUT_S", "0.05")
    job, tid = _r2_upload_job(r2)
    modal_on.plan, modal_on.runners = ["hang"], 0
    t = _until_waiting(leader, tid)
    assert (t.state, t.error_code) == ("queued", taskq.PROVIDER_MODAL)
    assert modal_on.cancelled_ids == ["fc-fake0"]
    assert _of_modal(job.id) == {}


@pytest.mark.parametrize("outcome", [
    # The call ran: the same words from get() are a container that went
    # away with the outage, or its end.
    _named("ResourceExhaustedError"), _named("AuthError"),
    _named("ConnectionError"), _named("InternalError"),
    _named("ExecutionError"), RuntimeError("container exited (OOM)"),
    # Ours: a call Modal can't make sense of.
    AtSpawn(_named("InvalidError")), AtSpawn(TypeError("unexpected 'gate'")),
    AtSpawn(_named("RequestSizeError")),
], ids=lambda o: (f"at-spawn-{type(o.exc).__name__}"
                  if isinstance(o, AtSpawn) else type(o).__name__))
def test_every_other_failure_costs_an_attempt(leader, analysis, modal_on, r2,
                                              outcome):
    """A video that kills each container must not be tried for hours: three
    attempts, and the breaker doesn't hear of it."""
    job, tid = _r2_upload_job(r2)
    modal_on.plan = [outcome] * 3
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts, t.provider_waits) == (
        "dead", taskq.ATTEMPTS_EXHAUSTED, 3, 0)
    assert len(modal_on.spawns) == 3
    assert store.get(job.id).status == "error"
    b = ts().breaker("modal")
    assert (b.failures, b.opens) == (0, 0)


def test_a_container_without_a_word_costs_an_attempt(leader, analysis,
                                                     modal_on, r2,
                                                     monkeypatch):
    """Not started, or gone before its first word: nobody can tell, so it
    counts (its call may have been billed)."""
    monkeypatch.setenv("CLEO_MODAL_LIFE_START_S", "0.2")
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    _job, tid = _r2_upload_job(r2)
    modal_on.plan = ["hang"]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.provider_waits) == ("dead", 0)
    assert "no sign of life" in t.last_error


def _open(provider, seconds):
    now = time.time()
    ts().update_breaker(provider, lambda b: taskq.Breaker(
        provider, open_until=now + seconds, opens=1, window_start=now - 60,
        updated_at=now))


def test_no_analysis_goes_to_a_modal_that_is_away(leader, analysis, modal_on,
                                                  r2):
    """While the breaker is open the analyses that need Modal wait; the
    ones for this box go on. When the open time is over one asks, and as
    soon as its container shows life the others follow: they don't wait
    for the end of its analysis."""
    analysis["gate"] = threading.Event()
    remote = [_r2_upload_job(r2)[1] for _ in range(3)]
    _job, local = _file_job()
    _open("modal", 60)
    try:
        leader.dispatch_once()
        assert [ts().get(t).state for t in remote] == ["queued"] * 3
        assert ts().get(local).executor == "local"
        assert ts().position(ts().get(remote[0]).job_id) == (1, "capacity")
        ts().update_breaker("modal", lambda b: taskq.Breaker(
            **{**b.__dict__, "open_until": time.time() - 1}))
        leader.dispatch_once()
        leader.dispatch_once()
        assert [ts().get(t).state == "queued" for t in remote] == [
            False, True, True]
        assert _wait_for(lambda: ts().breaker("modal").opens == 0)
        assert ts().get(remote[0]).state == "running"
        leader.dispatch_once()
        assert not any(ts().get(t).state == "queued" for t in remote)
    finally:
        analysis["gate"].set()
    _settle(leader)


@pytest.mark.parametrize("ends", ["no_speech", "groq"])
def test_a_call_that_came_back_says_that_modal_is_back(leader, analysis,
                                                       modal_on, r2, ends):
    """Whatever it came back with, a video without speech or Groq's refusal:
    Modal took the call. Also when nobody could hear its container (the
    channel is down); before, only a finished analysis said so then."""
    from backend.whisper_groq import GroqTranscriptionError
    modal_on.dict_down = True
    analysis["plan"] = [pipeline.NoSpeechError() if ends == "no_speech" else
                        GroqTranscriptionError("transcription_unavailable")]
    _job, tid = _r2_upload_job(r2)
    _open("modal", -1)
    _until_waiting(leader, tid)
    assert ts().get(tid).error_code == {"no_speech": taskq.CONTENT_NO_SPEECH,
                                        "groq": taskq.PROVIDER_GROQ}[ends]
    assert ts().breaker("modal").opens == 0


@pytest.mark.parametrize("where", ["modal", "here"])
def test_a_video_past_its_transcription_says_that_groq_is_back(
        leader, modal_on, r2, monkeypatch, where):
    """Groq was away and one video asks. The others follow as soon as it
    goes on with its transcript, on Modal or on this box (before: when all
    of its analysis was done, a quarter of an hour after its upload for an
    hour of video)."""
    monkeypatch.setenv("CLEO_MAX_ANALYZE", "3")
    monkeypatch.setattr(modal_analyze, "_PROGRESS_EVERY_S", 0.0)
    begun, heard, go = (threading.Event() for _ in range(3))

    def analyze(input_path, output_dir, settings, progress_cb, **kw):
        progress_cb(errors.stage_message("analyze.transcribe"), 10)
        begun.set()
        assert heard.wait(20)
        progress_cb(errors.stage_message("analyze.cleanup"), 85)
        assert go.wait(20)
        return _full_result(output_dir)
    monkeypatch.setattr(M, "analyze_only", analyze)
    monkeypatch.setattr(pipeline, "analyze_only", analyze)
    tids = [(_r2_upload_job(r2) if where == "modal" else _file_job())[1]
            for _ in range(3)]
    _open("groq", -1)
    try:
        leader.dispatch_once()
        assert begun.wait(10)
        time.sleep(0.2)                  # (ten looks at the container)
        leader.dispatch_once()
        assert [ts().get(t).state == "queued" for t in tids] == [
            False, True, True]
        assert ts().breaker("groq").opens == 1
        heard.set()
        assert _wait_for(lambda: ts().breaker("groq").opens == 0)
        assert ts().get(tids[0]).state == "running"
        leader.dispatch_once()
        assert not any(ts().get(t).state == "queued" for t in tids)
    finally:
        heard.set()
        go.set()
    _settle(leader)
    assert {j.status for j in store.list_all()} == {"awaiting_review"}


def test_a_transcript_from_before_the_outage_proves_nothing(
        leader, modal_on, r2, monkeypatch):
    """Groq goes away while a video is past its transcription. What it does
    then is no sign that Groq is back."""
    monkeypatch.setattr(modal_analyze, "_PROGRESS_EVERY_S", 0.0)
    had, away, go = (threading.Event() for _ in range(3))

    def analyze(input_path, output_dir, settings, progress_cb, **kw):
        progress_cb(errors.stage_message("analyze.cleanup"), 85)
        had.set()
        assert away.wait(20)
        progress_cb(errors.stage_message("analyze.cuts"), 95)
        assert go.wait(20)
        return _full_result(output_dir)
    monkeypatch.setattr(pipeline, "analyze_only", analyze)
    job, _tid = _r2_upload_job(r2)
    try:
        leader.dispatch_once()
        assert had.wait(10)
        assert _wait_for(lambda: store.get(job.id).stage == "analyze.cleanup")
        _open("groq", -1)
        away.set()
        assert _wait_for(lambda: store.get(job.id).stage == "analyze.cuts")
        assert ts().breaker("groq").opens == 1
    finally:
        away.set()
        go.set()
    _settle(leader)


def test_the_steps_after_the_transcription_are_named_right():
    """What worker._TRANSCRIBED takes for "Groq is done with it" comes after
    the transcription in the real analysis, and nothing before does."""
    source = (REPO / "backend" / "pipeline.py").read_text()
    source = source[source.index("def analyze_only("):
                    source.index("class NoSpeechError")]
    before, after = source.split("result = analyze_video(")
    for code in worker._TRANSCRIBED:
        assert code in errors.STAGES
        assert f'"{code}"' in after and f'"{code}"' not in before


def test_who_waits_for_this_box_is_not_given_up_for_modal(
        leader, analysis, modal_on, r2, clock, monkeypatch):
    """Modal away for three hours: the analyses that need it end; one that
    runs here (its upload a file on this box) only waits for its slot."""
    _job, remote = _r2_upload_job(r2)
    _job, local = _file_job()
    now = time.time()
    ts().update_breaker("modal", lambda b: taskq.Breaker(
        "modal", open_until=now + 4 * 3600, opens=9, window_start=now,
        updated_at=now))
    clock.forward(3 * 3600)
    # (Postgres' own clock made the rows: as old as the test's time says.)
    old = [t for t in (ts().get(remote), ts().get(local))]
    monkeypatch.setattr(ts(), "held", lambda kind, before: (
        old if kind == "ingest" else []))
    assert leader.reap_once(force=True) == 1
    assert ts().get(remote).error_code == taskq.PROVIDER_HOLD
    assert ts().get(local).state == "queued"


def test_analyze_r2_not_deployed_falls_back_to_this_box(leader, analysis,
                                                        modal_on, r2,
                                                        monkeypatch, caplog):
    """NotFoundError: no failure of the job — back to the queue for free,
    analysed here (local executor), loudly; Modal again after the
    re-check interval."""
    class NotFoundError(Exception):
        pass
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    job, tid = _r2_upload_job(r2)
    modal_on.plan = [NotFoundError("App 'cleocuts-render' has no analyze_r2")]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.executor, t.attempts) == ("succeeded", "local", 2)
    assert len(modal_on.spawns) == 1 and analysis["calls"] == 1
    assert store.get(job.id).status == "awaiting_review"
    assert [e["kind"] for e in _events()] == ["analysis_done"]
    assert "IS NOT DEPLOYED" in caplog.text
    assert not executor_modal.available()
    # After the re-check interval the next analysis goes to Modal again.
    monkeypatch.setattr(executor_modal, "_missing_until", 0.0)
    job2, tid2 = _r2_upload_job(r2)
    _settle(leader)
    assert ts().get(tid2).executor == "modal" and len(modal_on.spawns) == 2


def test_lease_kept_while_modal_works_and_fence_cancels(leader, analysis,
                                                        modal_on, r2,
                                                        monkeypatch):
    """The worker heartbeats while it waits for Modal (the reaper takes
    nothing); a task taken away meanwhile cancels the Modal call and
    commits nothing; the next attempt runs."""
    monkeypatch.setenv("CLEO_TASK_LEASE_S", "0.3")
    job, tid = _r2_upload_job(r2)
    modal_on.plan = ["hang", "ok"]
    leader.dispatch_once()
    assert _wait_for(lambda: ts().get(tid).state == "running")
    assert _wait_for(lambda: (ts().get(tid).modal_call_id or "") == "fc-fake0")
    time.sleep(0.6)                                  # 2 leases
    assert leader.reap_once(force=True) == 0
    assert ts().get(tid).state == "running"
    # Lease lost (e.g. the database said so): requeued, attempt 1 fenced.
    assert ts().requeue(tid, expect_states=("running",), attempts=1) == "queued"
    assert _wait_for(lambda: modal_on.cancelled == 1)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 2)
    assert store.get(job.id).status == "awaiting_review"


# ── orphans: calls nobody waits for ──────────────────────────────────


def _orphan(fake, r2, who="dead-worker", lease_s=0.01):
    """A task whose worker (`who`) died mid-analysis (a Railway restart): its
    lease ran out, its Modal call (hanging) still runs."""
    job, tid = _r2_upload_job(r2)
    fake.plan = ["hang"]
    call = fake.module.Function.from_name("cleocuts-render",
                                          "analyze_r2").spawn(job_id=job.id)
    [t] = ts().claim_for_dispatch("ingest", 1, "old-leader", 0.01, "modal")
    assert ts().worker_claim(tid, t.attempts, who, lease_s)
    assert ts().mark_spawned(tid, t.attempts, call.object_id)
    time.sleep(0.05)
    return job, tid, call


def test_reaper_stops_the_call_of_an_expired_lease(leader, modal_on, r2):
    job, tid, call = _orphan(modal_on, r2)
    assert leader.reap_once(force=True) == 1
    assert modal_on.cancelled_ids == [call.object_id]
    fence = modal_on.data[modal_analyze.fence_key(job.id)]
    assert fence == f"{tid}:1:stop"
    # The orphan (attempt 1) stops before its next put; attempt 2 runs.
    assert modal_analyze.newer(fence, f"{tid}:1")
    assert not modal_analyze.newer(fence, f"{tid}:2")
    t = ts().get(tid)
    assert t.state == "queued" and t.modal_call_id is None


def test_after_a_deploy_the_next_attempt_runs_within_a_minute(
        leader, analysis, modal_on, r2, monkeypatch):
    """The new server doesn't wait for the old one's lease and its own grace:
    the call that nobody waits for is stopped, the analysis starts again."""
    for name in ("CLEO_TASK_HEARTBEAT_S", "CLEO_TASK_LEASE_S",
                 "CLEO_TASK_RETRY_BACKOFF_S"):
        monkeypatch.delenv(name, raising=False)
    job, tid, call = _orphan(modal_on, r2,
                             who="local:0d5e1f3a-old:host.7.ab12cd:140",
                             lease_s=taskq.lease_s() - 50)
    modal_on.plan = ["ok"]
    leader.leader_since = time.monotonic()
    assert leader.reap_once() == 1
    assert modal_on.cancelled_ids == [call.object_id]
    assert modal_on.data[modal_analyze.fence_key(job.id)] == f"{tid}:1:stop"
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts, t.counted) == ("succeeded", 2, 1)
    assert store.get(job.id).status == "awaiting_review"


def _export(r2, body=b"the export"):
    """What render_r2 does: the files under the prefix, their keys back."""
    def render(kw):
        key = kw["out_prefix"] + "primary.mp4"
        r2.put_object(Bucket=storage.bucket(), Key=key, Body=body)
        return {"outputs": {"primary": {"key": key, "size": len(body)}},
                "thumb": None, "hooks": [], "timings": {}}
    return render


@pytest.fixture
def export(monkeypatch, r2, modal_on):
    """A video whose export has been asked for: (job, task)."""
    monkeypatch.setenv("CLEO_MODAL_RENDER_FN", "render_r2")
    monkeypatch.setenv("CLEO_CAPTION_ENGINE", "v1")
    job = store.create(None, {})
    mezz = f"jobs/{job.id}/mezz.mp4"
    r2.put_object(Bucket=storage.bucket(), Key=mezz, Body=b"mezz")
    store.update(job.id, status="processing", segments=[(0.0, 20.0)],
                 duration=20.0, mezz_key=mezz, media_store="r2", render_gen=1)
    tid, _ = ts().enqueue(job.id, "render", {"v": V, "job_id": job.id,
                                             "gen": 1, "subtitles": []})
    return job, tid


def test_an_export_of_the_old_server_is_stopped(leader, modal_on, r2, export,
                                                monkeypatch):
    """Modal goes on with it, whoever asked for it, and writes the files that
    the next attempt writes: its call is cancelled first."""
    for name in ("CLEO_TASK_HEARTBEAT_S", "CLEO_TASK_LEASE_S",
                 "CLEO_TASK_RETRY_BACKOFF_S"):
        monkeypatch.delenv(name, raising=False)
    job, tid = export
    modal_on.plan = ["hang", _export(r2)]
    old = modal_on.module.Function.from_name("cleocuts-render", "render_r2"
                                             ).spawn(job_id=job.id)
    assert ts().claim_for_dispatch("render", 1, "L", 300, "local")
    assert ts().worker_claim(tid, 1, "local:0d5e1f3a-old:host.7.ab12cd:140",
                             taskq.lease_s() - 50)
    assert ts().mark_spawned(tid, 1, old.object_id)
    leader.leader_since = time.monotonic()
    assert leader.reap_once() == 1
    assert modal_on.cancelled_ids == [old.object_id]
    assert modal_on.data == {}              # (the fence is for analyses)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts, t.counted) == ("succeeded", 2, 1)
    got = store.get(job.id)
    assert got.status == "done" and got.renders_ok == 1


@pytest.mark.parametrize("end", ["deleted", "boot"])
def test_an_export_knows_its_call(leader, modal_on, r2, export, client, end):
    """Noted as soon as Modal has it, so that a deletion stops it at once,
    and the next server at its start."""
    job, tid = export
    modal_on.plan = ["hang"]
    leader.dispatch_once()
    assert _wait_for(lambda: ts().get(tid).modal_call_id == "fc-fake0")
    if end == "deleted":
        assert client.delete(f"/jobs/{job.id}").status_code == 200
        # A put under way can still land: its folder is deleted once more.
        assert f"jobs/{job.id}/" in {r["prefix"] for r in store.gc_all()}
    else:
        late = time.time() + taskq.lease_s() + 1
        assert [t.id for t in ts().modal_orphans(late, late)] == [tid]
        assert executor_modal.stop_task(ts().get(tid), "x", settled=False)
    assert modal_on.cancelled_ids[0] == "fc-fake0"
    assert modal_on.data == {}


def test_settled_task_stops_its_call_and_delays_the_prefix_gc(
        leader, modal_on, r2, monkeypatch):
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    job, tid, call = _orphan(modal_on, r2)
    assert leader.reap_once(force=True) == 1
    assert ts().get(tid).state == "dead"
    assert ts().get(tid).modal_call_id == call.object_id
    leader.finalize_once()
    assert modal_on.cancelled_ids == [call.object_id, call.object_id]
    fence = modal_on.data[modal_analyze.fence_key(job.id)]
    assert fence == f"{tid}:stop"
    assert all(modal_analyze.newer(fence, f"{tid}:{a}") for a in (1, 2, 9))
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "processing_interrupted")
    gc = {r["prefix"]: r["not_before"] for r in store.gc_all()}
    assert gc[media.job_prefix(job.id)] > time.time() + 3600


def test_job_delete_stops_its_call(modal_on, r2):
    job, tid, call = _orphan(modal_on, r2)
    M._delete_job(store.get(job.id))
    assert store.get(job.id) is None and ts().get(tid) is None
    assert modal_on.cancelled_ids == [call.object_id]
    assert modal_on.data[modal_analyze.fence_key(job.id)] == "stop"
    gc = {r["prefix"]: r["not_before"] for r in store.gc_all()}
    assert gc[media.job_prefix(job.id)] > time.time() + 3600


def test_boot_pass_stops_orphans(modal_on, r2, monkeypatch):
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "1")
    job, tid, call = _orphan(modal_on, r2)          # lease ran out
    job2, tid2, call2 = _orphan(modal_on, r2)
    ts().requeue(tid2, expect_states=("running",), attempts=1, dead=True,
                 error_code="x", last_error="settled")
    assert task_leader._stop_orphans() == 2
    assert sorted(modal_on.cancelled_ids) == sorted([call.object_id,
                                                     call2.object_id])
    assert modal_on.data[modal_analyze.fence_key(job.id)] == f"{tid}:1:stop"
    assert modal_on.data[modal_analyze.fence_key(job2.id)] == f"{tid2}:stop"


def test_delete_while_the_modal_analysis_runs_is_quiet(client, modal_on, r2,
                                                      analysis, monkeypatch,
                                                      caplog):
    """DELETE while the worker waits for its Modal call: the call is
    stopped (stop_job) and what the cancelled call raises reaches the
    worker before its heartbeat fences it — nobody's failure: no alert,
    no modal_failed, no error report, nothing reported to the leader."""
    import logging
    reports: list[str] = []
    monkeypatch.setattr(M.observability, "capture",
                        lambda exc, **kw: reports.append(type(exc).__name__))
    failed: list[str] = []
    real_event = costs.record_event
    monkeypatch.setattr(costs, "record_event", lambda name: (
        failed.append(name) if name == "modal_failed" else None,
        real_event(name))[1])
    job, tid = _r2_upload_job(r2)
    modal_on.plan = ["hang"]          # runs until cancelled
    [t] = ts().claim_for_dispatch("ingest", 1, "L", 300, "modal")
    out: list[dict] = []
    th = threading.Thread(target=lambda: out.append(
        worker.run("ingest", tid, job.id, t.attempts, V)))
    th.start()
    assert _wait_for(lambda: len(modal_on.spawns) == 1)
    caplog.set_level(logging.ERROR)
    # The delete stops the call before its row goes: here the worker
    # hears of it while the row (and its task) are still there — the
    # order a slower database shows (CI's Postgres).
    real_delete = store.delete
    deleting = threading.Event()

    def held_delete(*a, **kw):
        assert deleting.wait(20)
        return real_delete(*a, **kw)
    monkeypatch.setattr(store, "delete", held_delete)
    answers: list[int] = []
    deleter = threading.Thread(target=lambda: answers.append(
        client.delete(f"/jobs/{job.id}").status_code))
    deleter.start()
    th.join(20)
    assert not th.is_alive()
    assert ts().get(tid) is not None           # its row not gone yet
    deleting.set()
    deleter.join(20)
    assert answers == [200]
    assert out == [{"skipped": "fenced"}]
    assert modal_on.cancelled_ids, "the call was stopped"
    assert reports == [] and failed == []
    assert [r.getMessage() for r in caplog.records
            if r.levelno >= logging.ERROR] == []


def test_job_without_modal_calls_is_deleted_as_before(client, r2):
    job, _tid = _r2_upload_job(r2)
    assert not M._stop_modal_calls(job.id)
    M._delete_job(store.get(job.id))
    assert store.get(job.id) is None


def test_container_stops_before_any_put_on_a_stop_fence(analysis, r2,
                                                        fake_modal):
    for fence in ("stop", "{tid}:stop", "{tid}:1:stop"):
        job, tid = _r2_upload_job(r2)
        fake_modal.data[modal_analyze.fence_key(job.id)] = fence.format(
            tid=tid)
        out = modal_analyze.run(job.id, job.source_key, {}, token=f"{tid}:1")
        assert out["error"]["fenced"], fence
        assert _keys(r2, job.id) == []


# ── local fallbacks keep the local limits ────────────────────────────


def _file_job(size=0.0):
    src = Path(M._WORK_ROOT) / "uploads"
    src.mkdir(parents=True, exist_ok=True)
    f = src / f"in-{time.time_ns()}.mp4"
    f.write_bytes(b"upload-bytes")
    job = store.create(str(f), {})
    tid, _ = ts().enqueue(job.id, "ingest", {"v": V, "job_id": job.id,
                                             "est_audio_s": 10,
                                             "size": float(size)},
                          job_change=dict(status="processing"))
    return job, tid


def test_tasks_that_cant_go_to_modal_use_the_local_limit(leader, analysis,
                                                         modal_on, r2):
    analysis["gate"] = threading.Event()
    local = [_file_job() for _ in range(4)]
    remote = [_r2_upload_job(r2) for _ in range(4)]
    try:
        leader.dispatch_once()
        per = ts().active_by_executor("ingest")
        assert per == {"local": 2, "modal": 4}       # CLEO_MAX_ANALYZE 2
        assert all(ts().get(t).executor == "modal" for _, t in remote)
        assert sum(ts().get(t).state == "queued" for _, t in local) == 2
    finally:
        analysis["gate"].set()
    _settle(leader)
    assert all(ts().get(t).state == "succeeded" for _, t in local + remote)


def test_tasks_that_cant_go_to_modal_get_the_disk_check(leader, analysis,
                                                        modal_on, r2,
                                                        monkeypatch):
    monkeypatch.setenv("CLEO_DISK_FACTOR", "1e9")
    _job, ltid = _file_job(size=2e9)
    _job2, rtid = _r2_upload_job(r2, size=2e9)
    leader.dispatch_once()
    assert ts().get(ltid).state == "queued"           # no room here
    assert ts().get(rtid).executor == "modal"
    assert leader._disk_held
    assert ts().get(rtid).state in ("dispatching", "running", "succeeded")


# ── the length of an upload POST /jobs couldn't measure ──────────────


def test_length_measured_in_the_container_too_long_is_refused(
        leader, analysis, modal_on, r2, monkeypatch):
    """Measured on the container's copy, judged here before any heavy
    work: too long → refused, nothing analysed, nothing stored."""
    probed = []
    monkeypatch.setattr(modal_analyze, "measure_s",
                        lambda p: probed.append(p) or 99999.0)
    monkeypatch.setattr(M, "_probe_duration", lambda p: pytest.fail(
        "probed on the API box"))
    job, tid = _r2_upload_job(r2, settings={"_measure_length": True})
    _settle(leader)
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "video_too_long")
    assert probed and analysis["calls"] == 0
    assert modal_on.spawns[0]["gate"] is True
    assert modal_on.cancelled >= 1
    assert _keys(r2, job.id) == []
    assert [e["kind"] for e in _events()] == ["analysis_refused"]
    assert _wait_for(lambda: not [k for k in list(modal_on.data)
                                  if k.startswith(("gate:", "verdict:"))])


def test_length_measured_in_the_container_then_analysed(
        leader, analysis, modal_on, r2, monkeypatch, auth_on):
    monkeypatch.setattr(modal_analyze, "measure_s", lambda p: 25.0)
    job, tid = _r2_upload_job(r2, owner="user_a", settings={
        "_measure_length": True, "_charge": "record"})
    _settle(leader)
    assert ts().get(tid).state == "succeeded"
    got = store.get(job.id)
    assert got.status == "awaiting_review"
    assert "_measure_length" not in got.settings
    # The analysis ran with the gate's settings; the charge is recorded.
    [s] = analysis["settings"]
    assert "_measure_length" not in s and "_charge" not in s
    assert accounts.get_usage(job.id)["seconds_billed"] >= 25.0


@pytest.mark.parametrize("light,outcome", [
    (True, "analysed"), (False, ("video_too_long", {"max_minutes": 30}))])
def test_length_measured_in_the_container_by_the_class_cap(
        leader, analysis, modal_on, r2, monkeypatch, light, outcome):
    """Web launch P1: 45 minutes measured on Modal pass for a source POST
    /jobs found light (CLEO_MAX_MINUTES_LIGHT=60), and are refused with
    the heavy cap otherwise — the Modal call is sent with the class's
    cap and the gate's verdict keeps it."""
    monkeypatch.setenv("CLEO_MAX_MINUTES", "30")
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "60")
    monkeypatch.setattr(modal_analyze, "measure_s", lambda p: 45 * 60.0)
    settings = {"_measure_length": True, **({"_light": True} if light else {})}
    job, tid = _r2_upload_job(r2, settings=settings)
    _settle(leader)
    got = store.get(job.id)
    assert modal_on.spawns[0]["settings"]["_max_seconds"] == (
        3601 if light else 1801)
    if outcome == "analysed":
        assert ts().get(tid).state == "succeeded"
        assert got.status == "awaiting_review"
        assert analysis["settings"] == [
            {"_light": True, "_max_seconds": 2700 + accounts.TRUE_UP_TOLERANCE_S}]
    else:
        assert (got.status, got.error_code, got.error_params) == (
            "error", *outcome)
        assert analysis["calls"] == 0


@pytest.mark.parametrize("picture,outcome", [
    ("light", "analysed"),
    ("heavy", ("video_too_long", {"max_minutes": 30})),
    # a container that reports no picture (none read, or a build from
    # before): heavy, as the class always was without one
    (None, ("video_too_long", {"max_minutes": 30}))])
@pytest.mark.parametrize("measure", [False, True], ids=["known", "measured"])
def test_an_undecided_class_is_read_in_the_container(
        leader, analysis, modal_on, r2, monkeypatch, picture, outcome,
        measure):
    """Web launch P1: POST /jobs's header probe read nothing, so it left
    the class open (CLEO_MAX_MINUTES_LIGHT=60). The container measures
    its copy and reports its picture with the length; the gate decides
    the class from it. The call goes out with the looser cap, and the
    verdict keeps the class's."""
    from backend import length_cap
    monkeypatch.setenv("CLEO_MAX_MINUTES", "30")
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "60")
    monkeypatch.setattr(modal_analyze, "measure_s", lambda p: 45 * 60.0)
    probed = []
    streams = {"light": [{"codec_type": "video", "width": 1080,
                          "height": 1920, "avg_frame_rate": "30/1",
                          "r_frame_rate": "30/1", "disposition": {}}],
               "heavy": [{"codec_type": "video", "width": 2160,
                          "height": 3840, "avg_frame_rate": "60/1",
                          "r_frame_rate": "60/1", "disposition": {}}],
               None: None}[picture]
    monkeypatch.setattr(length_cap, "probe_streams",
                        lambda p: probed.append(p) or streams)
    monkeypatch.setattr(M, "_probe_streams", lambda p: pytest.fail(
        "probed on the API box"))
    tol = accounts.TRUE_UP_TOLERANCE_S
    settings = {length_cap.UNDECIDED_KEY: True,
                **({"_measure_length": True} if measure
                   else {"_max_seconds": 2700 + tol})}
    job, tid = _r2_upload_job(r2, settings=settings)
    _settle(leader)
    got = store.get(job.id)
    assert probed and modal_on.spawns[0]["gate"] is True
    sent = modal_on.spawns[0]["settings"]
    assert length_cap.UNDECIDED_KEY not in sent
    assert sent["_max_seconds"] == (3601 if measure else 2700 + tol)
    if outcome == "analysed":
        assert ts().get(tid).state == "succeeded"
        assert got.status == "awaiting_review"
        assert analysis["settings"] == [
            {"_light": True, "_max_seconds": 2700 + tol}]
        assert got.settings["_light"] is True
        assert length_cap.UNDECIDED_KEY not in got.settings
    else:
        assert (got.status, got.error_code, got.error_params) == (
            "error", *outcome)
        assert analysis["calls"] == 0


def test_slow_length_probe_is_ours_never_unreadable(leader, analysis,
                                                    modal_on, r2,
                                                    monkeypatch):
    def slow(path):
        raise modal_analyze.GateError("length probe timed out after 900 s")
    monkeypatch.setattr(modal_analyze, "measure_s", slow)
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "2")
    job, tid = _r2_upload_job(r2, settings={"_measure_length": True,
                                            "_charge": "enforce"},
                              owner="user_a")
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("dead", 2)
    got = store.get(job.id)
    assert got.error_code == "processing_interrupted"
    assert got.error_code != "unreadable_video" and analysis["calls"] == 0


def test_measure_s_bounds_the_probe(monkeypatch, tmp_path):
    from src import ffmpeg_utils
    slow = tmp_path / "ffprobe"
    slow.write_text('#!/bin/sh\ncase "$*" in\n'
                    '  *packet=pts_time*) echo 1.5; exec sleep 30;;\n'
                    'esac\necho N/A\n')
    slow.chmod(0o755)
    monkeypatch.setattr(ffmpeg_utils, "get_ffprobe_path", lambda: str(slow))
    monkeypatch.setattr(modal_analyze, "_PROBE_SCAN_S", 0.5)
    with pytest.raises(modal_analyze.GateError, match="timed out"):
        modal_analyze.measure_s(tmp_path / "x.webm")


# ── the analysis' own failures: classified like the local path ───────


@pytest.mark.parametrize("speech,refunded", [(0.0, True), (40.0, False)])
def test_no_speech_on_modal_is_content_with_the_refund_rule(
        leader, analysis, modal_on, r2, auth_on, monkeypatch, speech,
        refunded):
    monkeypatch.setattr(modal_analyze, "_probe_s", lambda p: 25.0)
    job, tid = _r2_upload_job(r2, owner="user_a", seconds=100)

    def fail(output_dir):
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        Path(output_dir, "normalized.mp4").write_bytes(b"n")
        raise pipeline.NoSpeechError(speech_seconds=speech)
    analysis["plan"] = [fail]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == (
        "failed", taskq.CONTENT_NO_SPEECH, 1)
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "no_speech")
    assert got.error == "No speech detected in the video."
    usage = accounts.get_usage(job.id)
    assert bool(usage["refunded"]) is refunded
    if not refunded:
        # Trued up by what Modal really processed.
        assert usage["seconds_actual"] == 25.0


def test_groq_failure_on_modal_waits_like_a_local_one(leader, analysis,
                                                      modal_on, r2):
    from backend.whisper_groq import GroqTranscriptionError
    err = GroqTranscriptionError("transcription_unavailable: 429")
    err.retry_after_s = 5.0
    job, tid = _r2_upload_job(r2)
    analysis["plan"] = [err]
    for _ in range(50):
        leader.dispatch_once()
        leader.finalize_once()
        if ts().get(tid).provider_waits:
            break
        time.sleep(0.02)
    t = ts().get(tid)
    assert t.state == "queued" and t.provider_waits == 1
    assert t.error_code == taskq.PROVIDER_GROQ
    assert store.get(job.id).status == "processing"


def test_upload_missing_in_r2_fails_at_once(leader, analysis, modal_on,
                                            r2, auth_on, monkeypatch):
    """NoSuchKey on the upload in the container: gone, not a hiccup —
    one attempt (not one container start and full download per retry),
    refunded, 'Please upload the video again'."""
    monkeypatch.setenv("CLEO_TASK_MAX_ATTEMPTS", "3")
    job, tid = _r2_upload_job(r2, owner="user_a", seconds=40)
    r2.delete_object(Bucket=storage.bucket(), Key=job.source_key)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == ("failed", taskq.INFRA, 1)
    assert len(modal_on.spawns) == 1 and analysis["calls"] == 0
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "processing_interrupted")
    assert got.error == "upload_missing" and got.refunded is True
    [ev] = _events("analysis_failed")
    assert (ev["data"]["code"], ev["data"]["infra"]) == (
        "processing_interrupted", True)


def test_unusable_media_on_modal_fails_at_once(leader, analysis, modal_on,
                                               r2, auth_on):
    """The normalize in the container found no picture ffmpeg can decode:
    rebuilt with its code, settled like the local path — one attempt,
    content, unreadable_video, refunded."""
    job, tid = _r2_upload_job(r2, owner="user_a", seconds=40)
    exc = pipeline.UnusableMediaError(
        "ffmpeg orientation-normalize: no video stream ffmpeg can decode")
    analysis["plan"] = [exc, exc, exc]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == ("failed", taskq.CONTENT, 1)
    assert len(modal_on.spawns) == 1
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "unreadable_video")
    assert got.refunded is True
    [ev] = _events("analysis_failed")
    assert (ev["data"]["code"], ev["data"]["infra"]) == ("unreadable_video",
                                                         False)


def test_spend_limit_on_modal_holds(leader, analysis, modal_on, r2):
    from backend import llm

    def hit_limit(output_dir):
        obs = llm._observer()
        obs.failed.append(("cleanup", llm.SPEND_LIMIT))
        obs.spend_limit, obs.detail = True, "BadRequestError in cleanup"
        return _full_result(output_dir)
    job, tid = _r2_upload_job(r2)
    analysis["plan"] = [hit_limit]
    t = _until_waiting(leader, tid)
    assert t.error_code == taskq.PROVIDER_ANTHROPIC and t.provider_waits == 1
    assert ts().breaker("anthropic").state(time.time()) == "open"
    # The result isn't used, but it was stored: Modal bills it all the same.
    assert store.get(job.id).costs["modal_egress_bytes"] == sum(
        media.size(f"jobs/{job.id}/{k}", store="r2")
        for k in _keys(r2, job.id))


# ── the container side ───────────────────────────────────────────────


def test_tokens_order_by_attempt():
    tok = modal_analyze.attempt_token
    assert modal_analyze.newer(tok(7, 2), tok(7, 1))
    assert not modal_analyze.newer(tok(7, 1), tok(7, 2))   # a stale fence
    assert not modal_analyze.newer(tok(7, 1), tok(7, 1))
    assert not modal_analyze.newer(None, tok(7, 1))
    assert not modal_analyze.newer("garbage", tok(7, 1))


def test_container_fenced_by_a_newer_attempt_stores_nothing(
        analysis, r2, fake_modal):
    """A call the API lost track of: a later attempt wrote the fence —
    the zombie stops before its first upload."""
    job, tid = _r2_upload_job(r2)
    fake_modal.data[modal_analyze.fence_key(job.id)] = f"{tid}:2"
    out = modal_analyze.run(job.id, job.source_key, {}, token=f"{tid}:1")
    assert out["error"]["fenced"] and out["error"]["interrupted"]
    assert _keys(r2, job.id) == []
    # The attempt that owns the job stores.
    out = modal_analyze.run(job.id, job.source_key, {}, token=f"{tid}:2")
    assert "error" not in out and out["stored"]["mezz_key"]
    assert set(out["res"]) & set(modal_analyze.LOCAL_PATH_KEYS) == set()
    assert "mezz.mp4" in _keys(r2, job.id)


def test_container_without_a_channel_still_works(analysis, r2, monkeypatch):
    """No modal.Dict (or it fails): no progress, no remote fence — the
    analysis goes on."""
    class Broken:
        @staticmethod
        def from_name(*a, **k):
            raise ConnectionError("dict service down")
    monkeypatch.setitem(sys.modules, "modal",
                        types.SimpleNamespace(Dict=Broken))
    job, tid = _r2_upload_job(r2)
    out = modal_analyze.run(job.id, job.source_key, {}, token=f"{tid}:1")
    assert "error" not in out


def test_container_refuses_another_bucket(analysis, r2, fake_modal):
    job, tid = _r2_upload_job(r2)
    with pytest.raises(ValueError, match="bucket mismatch"):
        modal_analyze.run(job.id, job.source_key, {}, token="1:1",
                          bucket="someone-elses")


def test_env_forwarding(monkeypatch):
    assert modal_analyze.forward_env()["CLEO_PROXY_VIDEO"] == "0"   # by itself
    monkeypatch.setenv("CLEO_PROXY_VIDEO", "direct")
    monkeypatch.setenv("CLEO_DISFLUENT_PROMPT", "0")
    monkeypatch.setenv("GROQ_API_KEY", "secret")
    env = modal_analyze.forward_env()
    assert env == {"CLEO_DISFLUENT_PROMPT": "0",     # never a key
                   "CLEO_PROXY_VIDEO": "direct", "CLEO_EARS": "groq"}
    monkeypatch.setenv("CLEO_SUSTAINED_VOWEL_CUTS", "1")
    modal_analyze.apply_env(env)                       # a warm container
    assert os.environ["CLEO_DISFLUENT_PROMPT"] == "0"
    assert "CLEO_SUSTAINED_VOWEL_CUTS" not in os.environ
    # direct playback (no first preview at analysis) always comes with the
    # call, on or off; an API that says nothing of it: off
    assert media.proxy_playback()
    monkeypatch.setenv("CLEO_PROXY_VIDEO", "0")
    assert modal_analyze.forward_env()["CLEO_PROXY_VIDEO"] == "0"
    monkeypatch.delenv("CLEO_PROXY_VIDEO")
    for silent in ({"CLEO_DISFLUENT_PROMPT": "0"}, {}, None):
        modal_analyze.apply_env(silent)
        assert not media.proxy_playback()


def test_rebuilt_errors_classify_like_local_ones():
    from backend import errors
    from backend.whisper_groq import GroqTranscriptionError
    e = executor_modal.rebuild_error(
        {"type": "GroqTranscriptionError", "message": "x",
         "retry_after_s": 7.0})
    assert isinstance(e, GroqTranscriptionError) and e.retry_after_s == 7.0
    e = executor_modal.rebuild_error(
        {"type": "NoSpeechError", "message": "No speech detected in the "
         "video.", "code": "no_speech", "speech_seconds": 3.0,
         "processed_s": 12.0})
    assert isinstance(e, pipeline.NoSpeechError) and e.speech_seconds == 3.0
    assert e._cleo_processed_s == 12.0
    e = executor_modal.rebuild_error(
        {"type": "OSError", "message": "[Errno 28] No space left on device",
         "oserror": True})
    assert errors.is_infra_failure(e, str(e))
    e = executor_modal.rebuild_error(
        {"type": "RuntimeError", "message": "ffmpeg normalize failed"})
    assert errors.analysis_error_code(e, str(e)) == "unreadable_video"
    assert not errors.is_infra_failure(e, "x")
    # the code rides along on every class (a transfer's OSError too)
    e = executor_modal.rebuild_error(
        {"type": "TransferError", "message": "fetching the upload failed: "
         "NoSuchKey", "oserror": True, "code": errors.UPLOAD_MISSING})
    assert isinstance(e, OSError) and e.code == errors.UPLOAD_MISSING
    assert errors.analysis_error_code(e, str(e)) == "processing_interrupted"
    e = executor_modal.rebuild_error(
        {"type": "NoVideoError", "message": "ffmpeg orientation-normalize: "
         "no video stream, only audio", "code": "no_video"})
    assert errors.analysis_error_code(e, str(e)) == "no_video"
    e = executor_modal.rebuild_error({"type": "Fenced", "message": "x",
                                      "interrupted": True, "fenced": True})
    assert isinstance(e, InterruptedError)


def test_progress_is_relayed(r2, fake_modal):
    from backend import errors
    seen = []

    def spawn_with_progress(kw):
        key = modal_analyze.progress_key(kw["job_id"], kw["token"])
        fake_modal.data[key] = {"text": "Transcribing…",
                                "code": "analyze.transcribe",
                                "params": {}, "pct": 42.0, "t": 1.0}
        return "hang"
    fake_modal.plan = [spawn_with_progress]
    job_id = jobs.new_job_id()
    with pytest.raises(executor_modal.ModalIngestError):
        os.environ["CLEO_MODAL_ANALYZE_DEADLINE_S_MAX"] = "0.2"
        try:
            executor_modal.analyze(
                job_id=job_id, source_key="uploads/x.mp4", settings={},
                token="1:1", degraded=False, seconds=60, size=1e9,
                progress=lambda m, p: seen.append((m, p)))
        finally:
            del os.environ["CLEO_MODAL_ANALYZE_DEADLINE_S_MAX"]
    assert seen and seen[0][1] == 42.0
    assert errors.stage_fields(seen[0][0])["stage"] == "analyze.transcribe"
    # One relay per new value, not per poll.
    assert len(seen) == 1


def test_deadline_scales_with_length_and_size(monkeypatch):
    d = executor_modal.deadline_s
    assert d(600, 2e9) == 900 + 3 * 600 + 120 * 2
    assert d(None, None) == 900
    assert d(10 ** 6, 0) == executor_modal.FUNCTION_TIMEOUT_S + 300
    monkeypatch.setenv("CLEO_MODAL_ANALYZE_DEADLINE_S_MAX", "100")
    assert d(600, 2e9) == 100


def test_modal_time_is_billed_at_the_analysis_size():
    bucket: dict = {}
    with costs.collecting(bucket):
        costs.record_modal(100, costs.RATES["modal_analyze_cores"],
                           costs.RATES["modal_analyze_gib"])
    assert bucket["modal_s"] == 100
    assert bucket["usd_modal"] == pytest.approx(
        100 * (8 * costs.RATES["modal_core_s"]
               + 16 * costs.RATES["modal_gib_s"]))


# ── switches, admission, defaults ────────────────────────────────────


def test_switch_unset_is_today(monkeypatch):
    assert taskq.executor("ingest") == "local"
    assert taskq.running_limit("ingest") == 2
    assert taskq.max_queue() == 20
    task_leader.check_config()


def test_modal_limits_have_their_own_defaults(monkeypatch, r2):
    monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "modal")
    monkeypatch.setenv("CLEO_MAX_ANALYZE", "3")       # the local slots
    assert taskq.running_limit("ingest") == 20
    assert taskq.max_queue() == 200
    monkeypatch.setenv("CLEO_MAX_RUNNING_INGEST", "35")
    assert taskq.running_limit("ingest") == 35


def test_config_refusals(monkeypatch):
    monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "modal")
    monkeypatch.delenv("CLEO_MEDIA_BACKEND", raising=False)
    with pytest.raises(task_leader.ConfigError, match="CLEO_MEDIA_BACKEND=r2"):
        task_leader.check_config()


def test_config_needs_modal_credentials_and_ingest_only(monkeypatch, r2):
    monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "modal")
    with pytest.raises(task_leader.ConfigError, match="MODAL_TOKEN_ID"):
        task_leader.check_config()
    monkeypatch.setenv("MODAL_TOKEN_ID", "tok")
    task_leader.check_config()
    monkeypatch.setenv("CLEO_EXECUTOR_RENDER", "modal")
    with pytest.raises(task_leader.ConfigError, match="only ingest"):
        task_leader.check_config()


def test_admission_in_modal_mode_skips_the_disk_check(client, modal_on,
                                                      monkeypatch):
    monkeypatch.setenv("CLEO_DISK_FACTOR", "1e9")
    body = {"filename": "big.mov", "content_type": "video/quicktime",
            "size": 4e9}
    assert client.post("/uploads/presign", json=body).status_code == 200
    monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "local")
    r = client.post("/uploads/presign", json=body)
    assert r.status_code == 507 and r.json()["detail"] == "server_storage_full"


def test_admin_queue_reports_the_executor(client, modal_on, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "adm")
    q = client.get("/admin/queue", headers={"X-Admin-Token": "adm"}).json()
    assert q["kinds"]["ingest"]["executor"] == "modal"
    assert q["kinds"]["ingest"]["limit"] == 20 and q["max_queue"] == 200


# ── the Modal function and its deploy ────────────────────────────────


def test_analyze_r2_definition():
    src = (REPO / "backend" / "modal_render.py").read_text()
    tree = ast.parse(src)
    fns = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    [guard] = [n for n in tree.body if isinstance(n, ast.If)
               and any(isinstance(b, ast.FunctionDef)
                       and b.name == "analyze_r2" for b in n.body)]
    assert ast.unparse(guard.test) == "WITH_ANALYZE"
    deco = ast.unparse(fns["analyze_r2"].decorator_list[0])
    assert "Secret.from_name('cleocuts-r2')" in deco
    assert "Secret.from_name('cleocuts-ai')" in deco
    assert f"timeout={int(executor_modal.FUNCTION_TIMEOUT_S)}" in deco
    assert "image=analyze_image" in deco
    # No disk is asked for: Modal bills that as memory, 20:1 (the 512 GiB
    # asked for until December 2026 as 25.6 GiB instead of 16), and gives
    # a container 512 GiB anyway.
    assert "ephemeral_disk" not in deco
    args = [a.arg for a in fns["analyze_r2"].args.args]
    assert args == ["job_id", "source_key", "settings", "token", "degraded",
                    "env", "bucket", "gate"]
    # The keys come from the Modal secret, never from the API.
    assert not set(modal_analyze.FORWARD_ENV) & {
        "GROQ_API_KEY", "ANTHROPIC_API_KEY"}


def test_analyze_r2_only_in_a_deploy_with_both_secrets():
    pytest.importorskip("modal")
    code = ("import backend.modal_render as m; "
            "print(sorted(m.app.registered_functions))")
    for r2_flag, an_flag, want in (
            ("0", "1", ["render_burn_concat"]),
            ("1", "0", ["render_burn_concat", "render_r2"]),
            ("1", "1", ["analyze_r2", "render_burn_concat", "render_r2"])):
        env = {**os.environ, "CLEO_MODAL_R2": r2_flag,
               "CLEO_MODAL_ANALYZE": an_flag}
        out = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env,
                             capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr[-500:]
        assert out.stdout.strip().splitlines()[-1] == repr(want)


def test_modal_deploy_checks_the_ai_secret():
    wf = (REPO / ".github" / "workflows" / "modal-deploy.yml").read_text()
    deploy = wf[wf.index("- name: Deploy"):]
    assert "has_secret cleocuts-ai" in deploy
    assert "CLEO_MODAL_ANALYZE=1" in deploy and "CLEO_MODAL_ANALYZE=0" in deploy
    assert deploy.index("CLEO_MODAL_ANALYZE=1") < deploy.index("modal deploy")


def test_worker_store_path_is_the_shared_one(monkeypatch, tmp_path):
    """worker._store_analysis and the container store through
    pipeline.store_analysis_outputs: the same keys, fields and order."""
    res = _full_result(tmp_path / "ws")
    puts = []
    fields = pipeline.store_analysis_outputs(
        res, "0123456789ab", lambda p, k, c: puts.append((k, c)) or 1)
    assert [k for k, _ in puts] == [
        "jobs/0123456789ab/mezz.mp4", "jobs/0123456789ab/proxy.mp4",
        "jobs/0123456789ab/preview/v1.mp4", "jobs/0123456789ab/peaks.bin",
        "jobs/0123456789ab/poster.jpg", "jobs/0123456789ab/filmstrip.jpg"]
    assert set(fields) == {"media_bytes", "mezz_key", "proxy_key",
                           "preview_key", "peaks_key", "poster_key",
                           "filmstrip_key", "filmstrip_meta"}
    assert jobs.LEGACY_PROXY_NAME == pipeline.PROXY_NAME


def test_container_side_needs_no_api_only_modules():
    """The Modal image has no database, web framework or job store: the
    modules analyze_r2 loads must import without them."""
    code = (
        "import sys\n"
        "for m in ('fastapi', 'psycopg', 'psycopg_pool', 'backend.jobs',\n"
        "          'backend.db', 'backend.main', 'backend.worker',\n"
        "          'backend.accounts', 'backend.auth'):\n"
        "    sys.modules[m] = None\n"
        "from backend import (modal_analyze, pipeline, llm, media, storage,\n"
        "                     uploads, costs, errors, font_subset,\n"
        "                     audio_analysis, cut_kinds, whisper_groq)\n"
        "print('ok')\n")
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip().endswith("ok")


def test_analysis_image_has_what_the_api_image_has_for_an_analysis():
    """analyze_image vs backend/Dockerfile: the code, the fonts, the CJK
    faces font_subset cuts, the script table doc.py reads, the same font
    packages, and the Python packages (in the server's versions:
    test_packages.py)."""
    import re
    src = (REPO / "backend" / "modal_render.py").read_text()
    image = src.split("\nanalyze_image = (", 1)[1].split("\n)\n", 1)[0]
    dirs = set(re.findall(r'\.add_local_dir\(\s*"([^"]+)"\s*,\s*'
                          r'remote_path\s*=\s*"([^"]+)"', image))
    files = set(re.findall(r'\.add_local_file\(\s*"([^"]+)"\s*,\s*"([^"]+)"',
                           image))
    docker = (REPO / "backend" / "Dockerfile").read_text()
    copies = set(re.findall(r"^COPY\s+(\S+)\s+(/app/\S+)\s*$", docker, re.M))
    assert copies - {(a, b) for a, b in dirs | files} == set()
    assert (set(re.findall(r"fonts-[a-z0-9-]+", image))
            == set(re.findall(r"fonts-[a-z0-9-]+", docker)))
    for name in ("fonttools", "brotli", "anthropic", "openai", "moviepy",
                 "imageio_ffmpeg", "psutil", "boto3"):
        assert f'        "{name}",\n' in image, name
    assert '"CLEO_LOCAL_WHISPER": "0"' in image


def test_modal_images_take_the_apis_imageio_ffmpeg():
    """The renders use imageio-ffmpeg's ffmpeg, of the checked line (0.8,
    ffmpeg 9; captions/test_av_exact.py): the lock holds it for the server
    and for both Modal images."""
    import re
    reqs = (REPO / "backend" / "requirements.txt").read_text()
    [pin] = re.findall(r"^imageio_ffmpeg\S*", reqs, re.MULTILINE)
    assert pin == "imageio_ffmpeg>=0.8,<0.9"
    held = (REPO / "backend" / "requirements.lock").read_text()
    assert re.search(r"^imageio-ffmpeg==0\.8\.", held, re.MULTILINE)
    src = (REPO / "backend" / "modal_render.py").read_text()
    assert re.findall(r'"(imageio_ffmpeg[^"]*)"', src) == ["imageio_ffmpeg"] * 2


# ── with the capacity fix (#59): length cap, disk guard ──────────────


def test_admitted_length_cap_reaches_analyze_r2(leader, analysis, modal_on,
                                                r2):
    job, _tid = _r2_upload_job(r2, settings={"_max_seconds": 61})
    _settle(leader)
    assert modal_on.spawns[0]["settings"]["_max_seconds"] == 61
    assert analysis["settings"][0]["_max_seconds"] == 61


@pytest.mark.parametrize("measured,cap", [(25.0, None), (100.0, 40)])
def test_gate_keeps_the_admitted_cap(leader, analysis, modal_on, r2,
                                     monkeypatch, measured, cap):
    monkeypatch.setattr(modal_analyze, "measure_s", lambda p: measured)
    job, tid = _r2_upload_job(r2, settings={"_measure_length": True,
                                            "_max_seconds": 40})
    _settle(leader)
    assert ts().get(tid).state == "succeeded"
    want = cap or min(40, 25 + accounts.TRUE_UP_TOLERANCE_S)
    assert analysis["settings"][0]["_max_seconds"] == want


def test_disk_guard_only_watches_local_analyses(leader, analysis, modal_on,
                                                r2, monkeypatch):
    from backend import worker as W
    made = []

    class Guard(W.DiskGuard):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self.interval)
    monkeypatch.setattr(W, "DiskGuard", Guard)
    _r2_upload_job(r2)
    _file_job()
    _settle(leader)
    assert sorted(made) == [0, W._env_float("CLEO_DISK_GUARD_S", 2.0)]
