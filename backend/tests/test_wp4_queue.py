"""WP4 phase P0: the durable task queue with the `local` executor.

Enqueue with admission (HTTP contract of WP1: 429 / 503 + Retry-After,
queue positions), the render compare-and-set as one task, the leader's
dispatcher / reaper / finalizer, the worker's fencing (attempts), crash
safety (a worker dying mid-analysis or mid-render: lease → reaper →
retry, or dead + refund / back to review), duplicate delivery, a job
deleted while its task runs, the take-over of jobs without a task (the
boot path), error classes and refund rules, provider breakers (Groq,
Anthropic), deploy skew, progress writes and finalizer idempotency.

Runs on the suite's database (SQLite, or Postgres with
CLEO_TEST_DB=postgres); the Postgres-only parts (two dispatchers on two
connections, leader election) use a server of their own.
"""
from __future__ import annotations

import collections
import dataclasses
import sys
import threading
import time
import types
from pathlib import Path

import pytest

import backend.main as M
from backend import accounts, jobs, leader as task_leader, llm, pipeline
from backend import errors, taskq, worker
from backend.jobs import store
from conftest import R2_ENV, add_sub, analysis_result

pytestmark = pytest.mark.no_task_leader

V = taskq.WORKER_PROTOCOL


@pytest.fixture(autouse=True)
def queue_on(monkeypatch):
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    monkeypatch.setenv("CLEO_TASK_RETRY_BACKOFF_S", "0,0,0")
    monkeypatch.setenv("CLEO_TASK_HEARTBEAT_S", "0.05")
    monkeypatch.setenv("CLEO_PROVIDER_RETRY_MIN_S", "0")
    for k in ("CLEO_MAX_ANALYZE", "CLEO_MAX_RENDER", "CLEO_MAX_QUEUE",
              "CLEO_MAX_ACTIVE_PER_USER", "CLEO_MAX_RUNNING_INGEST",
              "CLEO_MAX_RUNNING_RENDER", "CLEO_GROQ_ASH_BUDGET",
              "CLEO_PROVIDER_HOLD_S", "CLEO_RENDER_HOLD_S",
              "CLEO_LLM_HOLD_S", "CLEO_LLM_OUTAGE_POLICY",
              "CLEO_FAULT_GROQ_429", "CLEO_TASK_LEASE_S", "MODAL_TOKEN_ID",
              "CLEO_DISK_FACTOR"):
        monkeypatch.delenv(k, raising=False)
    import backend.llm
    monkeypatch.setattr(backend.llm, "_client", lambda: None)


def ts():
    return jobs.task_store()


@pytest.fixture
def leader():
    """A leader driven by hand (no threads of its own besides the
    workers it spawns): dispatch_once / finalize_once / reap_once."""
    ld = task_leader.Leader(M._QueueOps(periodic=False))
    yield ld
    ld.stop(grace_s=5)


def _wait_for(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def _settle(ld, timeout=15.0):
    """Dispatch and finalize until nothing is in flight."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ld.dispatch_once()
        ld.finalize_once()
        s = ts()
        if (not any(s.counts(k)[0] or s.counts(k)[1] for k in ("ingest",
                                                                "render"))
                and not s.unfinalized()):
            return True
        time.sleep(0.02)
    raise AssertionError(f"queue didn't settle: {ts().queued()} "
                         f"{ts().unfinalized()}")


def _upload_job(owner=None, seconds=None, settings=None, enqueue=True,
                source_key=None, payload=None):
    src = Path(M._WORK_ROOT) / "uploads"
    src.mkdir(parents=True, exist_ok=True)
    f = src / f"in-{time.time_ns()}.mp4"
    f.write_bytes(b"x")
    job = store.create(str(f), settings or {}, owner_id=owner,
                       source_key=source_key)
    if owner and seconds:
        accounts.charge(job.id, owner, seconds, enforce=False)
    tid = None
    if enqueue:
        tid, _ = ts().enqueue(
            job.id, "ingest", {"v": V, "job_id": job.id, "est_audio_s": 10,
                               "size": 0, **(payload or {})},
            owner_id=owner, job_change=dict(status="processing",
                                            message="queued"))
    return store.get(job.id), tid


def _review_job(**fields):
    job = store.create(None, {})
    base = dict(status="awaiting_review", segments=[(0.0, 4.0)],
                mezz_key=f"jobs/{job.id}/mezz.mp4", render_gen=0)
    base.update(fields)
    store.update(job.id, **base)
    return store.get(job.id)


def _ok_render(**kw):
    return {"outputs": {"primary": {"key": kw["out_prefix"] + "p.mp4",
                                    "size": 1}},
            "thumb": None, "hooks": []}


@pytest.fixture
def analysis(monkeypatch):
    """The analysis the worker runs (M.analyze_only, bound through
    backend.worker): behaviour per call from `plan` (a result factory
    or an exception), `gate` an optional Event it waits for."""
    state = {"plan": [], "calls": 0, "gate": None, "started": []}

    def analyze(input_path, output_dir, settings, progress_cb, **kw):
        state["calls"] += 1
        state["started"].append(output_dir)
        progress_cb("Analyzing audio…", 10)
        if state["gate"] is not None:
            assert state["gate"].wait(20)
        step = state["plan"].pop(0) if state["plan"] else None
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            return step(output_dir)
        return analysis_result(output_dir, 30.0)
    monkeypatch.setattr(M, "analyze_only", analyze)
    return state


def _events(kind=None):
    """Job events of `kind`; without: the lifecycle events (all but the
    spend ledger's, costs.tracking)."""
    return [e for e in store.events(0)
            if (e["kind"] == kind if kind else e["kind"] != "spend")]


# ── store: enqueue, claim, fencing ───────────────────────────────────


def test_one_active_task_per_job_and_kind():
    job, tid = _upload_job()
    with pytest.raises(taskq.TaskActive):
        ts().enqueue(job.id, "ingest", {"v": V})
    assert [t.id for t in ts().for_job(job.id)] == [tid]
    # A task of another kind is fine; a terminal one frees the slot.
    rid, _ = ts().enqueue(job.id, "render", {"v": V})
    assert rid is not None


def test_claim_increments_attempts_and_fences_old_attempts():
    job, tid = _upload_job()
    [t] = ts().claim_for_dispatch("ingest", 5, "L", 300, "local")
    assert (t.state, t.attempts) == ("dispatching", 1)
    assert ts().worker_claim(tid, 1, "w1", 180).state == "running"
    assert ts().heartbeat(tid, 1, 180)
    # Lease lost → requeued; the old attempt is fenced out everywhere.
    assert ts().requeue(tid, expect_states=("running",), attempts=1) == "queued"
    assert not ts().heartbeat(tid, 1, 180)
    [t2] = ts().claim_for_dispatch("ingest", 5, "L", 300, "local")
    assert t2.attempts == 2
    assert ts().commit_success(tid, 1, {}, job.id, "processing",
                               {"status": "done"}) == "fenced"
    assert not ts().report_failure(tid, 1, "infra", "x", True)
    assert ts().worker_claim(tid, 1, "zombie", 180) is None
    assert store.get(job.id).status == "processing"


def test_attempts_never_decrease():
    job, tid = _upload_job()
    seen = []

    def attempts():
        seen.append(ts().get(tid).attempts)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    attempts()
    # A spawn that never ran: back without spending the attempt.
    ts().requeue(tid, expect_states=("dispatching",), attempts=1, free=True)
    attempts()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    ts().worker_claim(tid, 2, "w", 180)
    ts().report_failure(tid, 2, taskq.PROVIDER_GROQ, "429", True,
                        {"retry_after_s": 1})
    ts().requeue(tid, expect_states=("failed",), attempts=2, free=True,
                 provider_wait=True)
    attempts()
    t = ts().get(tid)
    assert (t.provider_waits, t.max_attempts) == (1, 5)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    attempts()
    assert seen == sorted(seen) and seen[-1] == 3


def _export_task(words=3, **payload):
    """An export in line, with its captions like POST /render sends them."""
    job = _review_job()
    units = [{"start": i, "end": i + 0.5, "text": "Wort"}
             for i in range(words)]
    tid, _ = ts().enqueue(
        job.id, "render", {"v": V, "job_id": job.id, "gen": 1,
                           "subtitles": units, "disabled_cuts": [7],
                           **payload},
        job_change=dict(status="processing", message="queued"))
    return job, tid


def test_only_the_worker_reads_the_captions_of_an_export(leader, monkeypatch):
    """An export's captions are a megabyte for a long video. The leader
    looks at the whole line every second, the owner's view at all of it:
    they leave the captions in the database (before, 200 waiting exports
    were loaded whole, second by second)."""
    monkeypatch.setenv("CLEO_MAX_RUNNING_RENDER", "1")
    seen: list[dict] = []
    real = taskq.task_from_row

    def row(r):
        t = real(r)
        seen.append(t.payload)
        return t
    monkeypatch.setattr(taskq, "task_from_row", row)
    handed = []
    leader._executors["render"] = types.SimpleNamespace(
        spawn=handed.append, shutdown=lambda grace_s: 0)
    ids = [_export_task()[1] for _ in range(4)]
    # A row SQLite can't take for JSON (accounts off: as the browser sent it).
    odd = _export_task(at=float("nan"))[1]
    leader.dispatch_once()
    leader.dispatch_once()
    M.queue_stats()
    M._queue_position_now(ids[-1], "render")
    [t] = handed
    assert (t.id, t.payload["gen"], t.payload["v"]) == (ids[0], 1, V)
    assert ts().get(ids[1]).payload["gen"] == 1
    assert ts().requeue(ids[0], expect_states=("dispatching",), attempts=1,
                        delay_s=0, provider_wait=True, wait_since=1.0,
                        free=True) == "queued"
    ts().held("render", time.time())
    leader.dispatch_once()
    leader.reap_once(force=True)
    t = handed[-1]
    assert not any("subtitles" in p or "disabled_cuts" in p for p in seen
                   if "at" not in p)
    # The worker's claim has them, and what it leaves behind has not.
    claimed = ts().worker_claim(t.id, t.attempts, "w", 180)
    assert (len(claimed.payload["subtitles"]),
            claimed.payload["disabled_cuts"]) == (3, [7])
    seen.clear()
    assert ts().report_failure(t.id, t.attempts, taskq.INFRA, "x", True)
    leader.finalize_once()
    assert ts().get(t.id).state == "queued"
    assert seen and not any("subtitles" in p for p in seen if "at" not in p)
    assert ts().get(odd).payload["gen"] == 1


def test_the_line_as_the_positions_and_the_owner_read_it(leader, monkeypatch):
    """Places per kind by upload time and plan, the oldest by its upload."""
    monkeypatch.setenv("CLEO_MAX_RUNNING_RENDER", "1")
    monkeypatch.setenv("CLEO_MAX_RUNNING_INGEST", "1")
    leader._executors = {k: types.SimpleNamespace(
        spawn=lambda t: None, shutdown=lambda grace_s: 0)
        for k in task_leader.KINDS}
    a, b, c = (_review_job() for _ in range(3))
    for job, offset in ((a, 0.0), (b, 0.0), (c, -120.0)):
        ts().enqueue(job.id, "render", {"v": V}, sort_offset_s=offset)
    up = [_upload_job()[0] for _ in range(3)]
    line = [(up[0].id, "ingest"), (up[1].id, "ingest"), (up[2].id, "ingest"),
            (c.id, "render"), (a.id, "render"), (b.id, "render")]
    assert ts().waiting() == line == [(t.job_id, t.kind)
                                      for t in ts().queued()]
    kinds = M.queue_stats()["kinds"]
    first = {k: min(t.created_at for t in ts().queued(k))
             for k in ("ingest", "render")}
    for kind, at in first.items():
        assert ts().oldest_queued(kind) == pytest.approx(at, abs=0.01)
        assert kinds[kind]["oldest_queued_s"] == pytest.approx(
            time.time() - at, abs=2.0)
    leader.dispatch_once()
    assert [ts().position(j.id)[0] for j in (*up, c, a, b)] == [
        None, 1, 2, None, 1, 2]
    for t in ts().queued():
        ts().requeue(t.id, expect_states=("queued",), attempts=0, dead=True)
    assert ts().waiting() == [] and ts().oldest_queued("render") is None
    assert M.queue_stats()["kinds"]["render"]["oldest_queued_s"] is None


# ── the happy path through the queue ─────────────────────────────────


def test_analysis_runs_through_the_queue(leader, analysis, auth_on):
    job, tid = _upload_job(owner="user_a", seconds=40)
    _settle(leader)
    got = store.get(job.id)
    assert got.status == "awaiting_review" and got.mezz_key
    assert got.input_path is None                       # upload freed
    assert not Path(job.input_path).exists()
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 1) and t.finalized_at
    assert [e["kind"] for e in _events()] == ["analysis_done"]
    assert accounts.get_usage(job.id)["seconds_actual"] == 30.0  # true-up
    # Nothing is written into jobs.data.queue_position with the queue.
    assert got.queue_position is None


def test_render_through_the_queue_and_superseded_render_gc(leader,
                                                           monkeypatch,
                                                           client):
    monkeypatch.setattr(pipeline, "render_to_keys", _ok_render)
    job = _review_job(output_keys={"primary": "jobs/x/r0/p.mp4"})
    job = _review_job()
    r = client.post(f"/jobs/{job.id}/render", json={"subtitles": []})
    assert r.status_code == 200 and r.json()["status"] == "processing"
    _settle(leader)
    got = store.get(job.id)
    assert (got.status, got.render_gen) == ("done", 1)
    [ev] = _events("render_done")
    assert ev["data"]["gen"] == 1 and ev["data"]["wall_s"] >= 0
    # Render again: the new commit queues the old r1/ for a day later.
    store.update(job.id, status="awaiting_review")
    assert client.post(f"/jobs/{job.id}/render",
                       json={"subtitles": []}).status_code == 200
    _settle(leader)
    rows = store.gc_all()
    assert [r["prefix"] for r in rows] == [f"jobs/{job.id}/r1/"]
    assert rows[0]["not_before"] > time.time() + 86000


def test_render_cas_one_task_for_thirty_posts(client):
    job = _review_job()
    codes: list[int] = []
    barrier = threading.Barrier(30)

    def post():
        barrier.wait()
        codes.append(client.post(f"/jobs/{job.id}/render",
                                 json={"subtitles": []}).status_code)
    threads = [threading.Thread(target=post) for _ in range(30)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200] + [409] * 29
    assert [t.kind for t in ts().for_job(job.id)] == ["render"]
    assert store.get(job.id).render_gen == 1


# ── admission over HTTP (ported from WP1) ────────────────────────────


def _body_upload(client, headers=None):
    return client.post("/jobs", headers=headers or {},
                       data={"settings": "{}"},
                       files={"file": ("clip.mp4", b"x" * 64, "video/mp4")})


def test_positions_move_and_only_the_limit_runs(client, leader, analysis,
                                                monkeypatch):
    monkeypatch.setenv("CLEO_MAX_RUNNING_INGEST", "1")
    monkeypatch.setattr(M, "_probe_duration", lambda p: 10.0)
    analysis["gate"] = threading.Event()
    ids = []
    for i in range(3):
        r = _body_upload(client)
        assert r.status_code == 200, r.text
        body = r.json()
        assert (body["status"], body["message"]) == ("processing", "queued")
        assert body["queue_position"] == (None if i == 0 else i)
        ids.append(body["job_id"])
    leader.dispatch_once()
    assert _wait_for(lambda: analysis["calls"] == 1)

    def status():
        rows = client.get("/jobs/status",
                          params={"ids": ",".join(ids)}).json()["jobs"]
        return [(j["message"], j["queue_position"]) for j in rows]
    st = status()
    assert st[0][1] is None and st[1:] == [("queued", 1), ("queued", 2)]
    analysis["gate"].set()
    _settle(leader)
    assert [store.get(i).status for i in ids] == ["awaiting_review"] * 3
    assert [s[1] for s in status()] == [None] * 3


def test_queue_cap_is_503_with_retry_after(client, monkeypatch):
    monkeypatch.setattr(M, "_probe_duration", lambda p: 10.0)
    monkeypatch.setenv("CLEO_MAX_RUNNING_INGEST", "1")
    monkeypatch.setenv("CLEO_MAX_QUEUE", "1")
    assert _body_upload(client).status_code == 200   # would run
    assert _body_upload(client).status_code == 200   # waits (1 in line)
    r = _body_upload(client)
    assert r.status_code == 503 and r.headers["retry-after"] == "120"
    assert r.json() == {"detail": "server_busy", "code": "server_busy", "params": {}}
    assert len(store.list_all()) == 2                 # the claim is gone
    assert client.post("/uploads/presign", json={}).json() == {
        "detail": "server_busy", "code": "server_busy", "params": {}}


def test_ten_concurrent_uploads_of_one_user(client, enforce, bearer,
                                            monkeypatch):
    """Exactly the per-user limit gets in; the others are refused 429
    and have no charge left in the ledger."""
    add_sub(plan="pro", period_start=time.time() - 60)
    monkeypatch.setattr(M, "_probe_duration", lambda p: 60.0)
    monkeypatch.setattr(M, "_probe_streams", lambda p: (True, True))
    # Past the soft check at once (it has no lock): the binding check in
    # the enqueue transaction decides.
    monkeypatch.setattr(M, "_queue_soft_check", lambda user: None)
    codes: list[int] = []
    barrier = threading.Barrier(10)

    def post():
        barrier.wait()
        codes.append(_body_upload(client, bearer()).status_code)
    threads = [threading.Thread(target=post) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 200] + [429] * 8
    active = [j for j in store.list_all()
              if j.status in ("pending", "processing")]
    assert len(active) == 2
    rows = accounts._read("SELECT * FROM usage")
    assert sum(1 for r in rows if not r["refunded"]) == 2
    assert {r["job_id"] for r in rows if not r["refunded"]} == {
        j.id for j in active}


def test_service_user_yields_in_order(monkeypatch):
    monkeypatch.setenv("CLEO_PRIORITY_OFFSETS_S", '{"service": 600}')
    svc = store.create(None, {})
    ts().enqueue(svc.id, "ingest", {"v": V},
                 sort_offset_s=taskq.priority_offset_s(None, service=True))
    user = store.create(None, {})
    ts().enqueue(user.id, "ingest", {"v": V},
                 sort_offset_s=taskq.priority_offset_s("starter"))
    studio = store.create(None, {})
    ts().enqueue(studio.id, "ingest", {"v": V},
                 sort_offset_s=taskq.priority_offset_s("studio"))
    assert [t.job_id for t in ts().queued("ingest")] == [
        studio.id, user.id, svc.id]


def test_delete_while_processing_takes_its_task_along(client):
    """Deleted while its analysis waits in line: the task goes with the
    row (a worker of it is fenced out), and jobs/{id}/ goes once more in
    the job's own store after the longest write that may still land."""
    job, _tid = _upload_job()
    t0 = time.time()
    assert client.delete(f"/jobs/{job.id}").json() == {"deleted": job.id}
    assert store.get(job.id) is None and ts().for_job(job.id) == []
    late = [r for r in store.gc_all() if r["prefix"] == f"jobs/{job.id}/"
            and r["store"] == M.media.store_of(job)]
    assert len(late) == 1
    assert late[0]["not_before"] >= t0 + M._late_write_gc_delay_s()


def test_delete_takes_a_stale_task_of_a_settled_job_along(client):
    job, _tid = _upload_job()
    store.update(job.id, status="error")      # settled elsewhere
    assert client.delete(f"/jobs/{job.id}").status_code == 200
    assert ts().for_job(job.id) == []
    # Its worker may still be storing: the second pass is queued too.
    assert (f"jobs/{job.id}/", M.media.store_of(job)) in {
        (r["prefix"], r["store"]) for r in store.gc_all()}


def test_presign_per_user_limit_from_the_database(client, auth_on, bearer,
                                                  monkeypatch, r2):
    monkeypatch.setenv("CLEO_MAX_ACTIVE_PER_USER", "1")
    _upload_job(owner="user_a")
    r = client.post("/uploads/presign", headers=bearer("user_a"), json={})
    assert (r.status_code, r.json()) == (429,
                                         {"detail": "too_many_active_jobs", "code": "too_many_active_jobs", "params": {}})
    assert client.post("/uploads/presign", headers=bearer("user_b"),
                       json={"size": 1000}).status_code == 200


# ── crash safety ─────────────────────────────────────────────────────


def _kill_worker_mid_task(tid, attempt):
    """A worker that claimed the task and died: no heartbeat, its lease
    is in the past."""
    assert ts().worker_claim(tid, attempt, "dead-worker", 0.01)
    time.sleep(0.05)


def test_worker_death_mid_analysis_is_retried(leader, analysis, auth_on):
    job, tid = _upload_job(owner="user_a", seconds=40)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    _kill_worker_mid_task(tid, 1)
    assert leader.reap_once(force=True) == 1
    t = ts().get(tid)
    assert (t.state, t.attempts, t.error_code) == ("queued", 1,
                                                   "lease_expired")
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 2)
    assert store.get(job.id).status == "awaiting_review"
    assert len(_events("analysis_done")) == 1
    assert not accounts.get_usage(job.id)["refunded"]


def test_reaper_waits_out_its_grace(leader):
    _job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    _kill_worker_mid_task(tid, 1)
    leader.leader_since = time.monotonic()
    assert leader.reap_once() == 0                  # just took over
    assert ts().get(tid).state == "running"


@pytest.fixture
def live_times(monkeypatch):
    """The times of the real server (the other tests here hurry)."""
    for name in ("CLEO_TASK_HEARTBEAT_S", "CLEO_TASK_RETRY_BACKOFF_S",
                 "CLEO_TASK_LEASE_S", "CLEO_START_TIMEOUT_S",
                 "CLEO_REAPER_GRACE_S"):
        monkeypatch.delenv(name, raising=False)


def _left_by(tid, attempt, who, silent_s):
    """The task in the hands of `who`, last heard of `silent_s` ago."""
    assert ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    assert ts().worker_claim(tid, attempt, who, taskq.lease_s() - silent_s)


BEFORE_THE_DEPLOY = "local:0d5e1f3a-old:host.7.ab12cd:140"


def test_what_a_deploy_interrupted_starts_again_at_once(
        leader, analysis, auth_on, live_times):
    """Railway ends the old server without waiting. Its videos stood still
    for the lease and the new leader's grace: four minutes."""
    job, tid = _upload_job(owner="user_a", seconds=40)
    _left_by(tid, 1, BEFORE_THE_DEPLOY, 50)
    leader.leader_since = time.monotonic()          # just took over
    assert leader.reap_once() == 1
    t = ts().get(tid)
    assert (t.state, t.error_code, t.modal_call_id) == (
        "queued", taskq.INTERRUPTED, None)
    assert t.run_after <= time.time() and t.counted == 1
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts, t.counted) == ("succeeded", 2, 1)
    assert store.get(job.id).status == "awaiting_review"
    assert len(_events("analysis_done")) == 1
    assert not accounts.get_usage(job.id)["refunded"]


def test_nobody_is_taken_over_before_a_heartbeat_is_missing(leader,
                                                            live_times):
    _job, tid = _upload_job()
    leader.leader_since = time.monotonic()
    _left_by(tid, 1, BEFORE_THE_DEPLOY, 40)
    assert leader.reap_once() == 0
    assert ts().get(tid).state == "running"
    # It is alive, and says so just before it is taken: it keeps the task.
    assert ts().worker_claim(tid, 1, BEFORE_THE_DEPLOY, taskq.lease_s() - 50)
    [stale] = ts().expired(time.time() + taskq.lease_s() - 45)
    assert ts().heartbeat(tid, 1, taskq.lease_s())
    assert not leader._take_back(ts(), stale, time.time() + taskq.lease_s()
                                 - 45, "x", free=True)
    assert ts().get(tid).state == "running"
    assert leader.reap_once() == 0


def test_our_own_work_and_names_that_say_nothing_get_the_whole_lease(
        leader, live_times):
    _job, tid = _upload_job()
    leader.leader_since = time.monotonic()
    for attempt, who in enumerate((worker.local_call_id(), "fc-1", "w"), 1):
        _left_by(tid, attempt, who, 170)
        assert leader.reap_once() == 0, who
        assert ts().requeue(tid, expect_states=("running",), attempts=attempt,
                            free=True) == "queued"


def _crashed():
    """A process of this deploy, before it started again."""
    who = f"local:{taskq._DEPLOY}:host.7.ab12cd:140"
    assert taskq.left_behind(who) == "process"
    return who


def _wait_is_over(tid, attempt):
    assert ts().requeue(tid, expect_states=("queued",),
                        attempts=attempt) == "queued"


def test_a_task_that_ends_every_process_runs_out_of_attempts(
        leader, auth_on, live_times):
    """The same deploy, started again after a crash. The first one is taken
    over soon and counts; after that it waits for its lease, as ever."""
    job, tid = _upload_job(owner="user_a", seconds=40)
    leader.leader_since = time.monotonic()
    _left_by(tid, 1, _crashed(), 50)
    assert leader.reap_once() == 1
    t = ts().get(tid)
    assert (t.state, t.counted, t.error_code) == ("queued", 1, "lease_expired")
    assert t.run_after > time.time() + 20           # (30 s, then more)
    _wait_is_over(tid, 1)
    for attempt, ends in ((2, "queued"), (3, "dead")):
        _left_by(tid, attempt, _crashed(), taskq.lease_s() + 1)
        assert leader.reap_once() == 0
        assert leader.reap_once(force=True) == 1    # (its grace is over)
        assert ts().get(tid).state == ends
        if ends == "queued":
            _wait_is_over(tid, attempt)
    leader.finalize_once()
    assert store.get(job.id).status == "error"
    assert accounts.get_usage(job.id)["refunded"]


@pytest.mark.parametrize("deploys", [False, True])
def test_a_server_that_starts_again_and_again_gives_no_video_up(
        leader, analysis, live_times, deploys):
    """It runs out of memory every other minute, or has a morning full of
    deploys: nothing of that is the video's fault."""
    job, tid = _upload_job()
    who = BEFORE_THE_DEPLOY if deploys else _crashed()
    attempt = 0
    for _start in range(12):
        leader.leader_since = time.monotonic()
        t = ts().get(tid)
        if t.state == "queued":
            _wait_is_over(tid, t.attempts)
            attempt = t.attempts + 1
            _left_by(tid, attempt, who, 50)
        leader.reap_once()
    t = ts().get(tid)
    assert t.state == "running"
    # (A few deploys are free, then it is as with a crash.)
    assert (attempt, t.counted) == ((5, 2) if deploys else (2, 2))
    # One that stays up takes it back when its lease and the grace are over.
    assert ts().worker_claim(tid, attempt, who, -1)
    assert leader.reap_once(force=True) == 1
    _wait_is_over(tid, attempt)
    _settle(leader)
    assert store.get(job.id).status == "awaiting_review"


def test_nobody_waits_until_the_old_calls_are_stopped(leader, live_times,
                                                      monkeypatch):
    """A Modal that doesn't answer takes minutes to stop each one."""
    tids = [_upload_job()[1] for _ in range(3)]
    for t in ts().claim_for_dispatch("ingest", 3, "L", 300, "local"):
        assert ts().worker_claim(t.id, 1, BEFORE_THE_DEPLOY,
                                 taskq.lease_s() - 50)
    then = []
    monkeypatch.setattr(task_leader, "_stop_modal", lambda t, why, settled:
                        then.append([ts().get(i).state for i in tids]))
    leader.leader_since = time.monotonic()
    assert leader.reap_once() == 3
    assert then == [["queued"] * 3] * 3


def test_handed_out_by_a_process_that_is_gone(leader, analysis, live_times):
    """Ended between handing a task out and its worker's first word."""
    job, tid = _upload_job()
    leader.leader_since = time.monotonic()
    old = "leader:0d5e1f3a-old:host.7.ab12cd:ff00ff"
    assert ts().claim_for_dispatch("ingest", 1, old,
                                   taskq.start_timeout_s() - 40, "local")
    assert leader.reap_once() == 0
    assert ts().requeue(tid, expect_states=("dispatching",), attempts=1,
                        free=True) == "queued"
    assert ts().claim_for_dispatch("ingest", 1, old,
                                   taskq.start_timeout_s() - 50, "local")
    assert leader.reap_once() == 1
    _settle(leader)
    assert store.get(job.id).status == "awaiting_review"


def test_every_deploy_has_its_name(monkeypatch):
    mine = worker.local_call_id()
    assert taskq.left_behind(mine) is None
    assert taskq.left_behind(task_leader.Leader(
        M._QueueOps(periodic=False)).id) is None
    # The next deploy, and the same one started again.
    monkeypatch.setattr(taskq, "_PROCESS", "host.7.ffffff")
    assert taskq.left_behind(mine) == "process"
    monkeypatch.setattr(taskq, "_DEPLOY", "0d5e1f3a-new")
    assert taskq.left_behind(mine) == "deploy"
    assert taskq.left_behind(worker.local_call_id()) is None
    # A name of the version before this one.
    assert taskq.left_behind("local:6f3c0b2a9d1e:7:140020334420096") == "deploy"
    assert [taskq.left_behind(x) for x in (None, "", "w", "fc-01ABC", "a:b:c:d")
            ] == [None] * 5


def test_worker_dies_every_time_analysis_dead_and_refunded_once(
        leader, auth_on):
    job, tid = _upload_job(owner="user_a", seconds=40)
    for attempt in (1, 2, 3):
        ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
        _kill_worker_mid_task(tid, attempt)
        leader.reap_once(force=True)
    t = ts().get(tid)
    assert (t.state, t.error_code) == ("dead", taskq.ATTEMPTS_EXHAUSTED)
    leader.finalize_once()
    leader.finalize_once()
    got = store.get(job.id)
    assert got.status == "error" and got.refunded is True
    assert "interrupted" in got.message
    assert accounts.get_usage(job.id)["refunded"]
    assert [e["kind"] for e in _events()] == ["analysis_failed"]
    assert {r["prefix"] for r in store.gc_all()} >= {f"jobs/{job.id}/"}


def test_worker_death_mid_render_back_to_review_when_exhausted(leader,
                                                               client):
    job = _review_job()
    assert client.post(f"/jobs/{job.id}/render",
                       json={"subtitles": []}).status_code == 200
    [task] = ts().for_job(job.id)
    for attempt in (1, 2, 3):
        ts().claim_for_dispatch("render", 1, "L", 300, "local")
        _kill_worker_mid_task(task.id, attempt)
        leader.reap_once(force=True)
    leader.finalize_once()
    got = store.get(job.id)
    assert (got.status, got.message, got.error_code) == (
        "awaiting_review", "render_failed", "render_unavailable")
    assert got.error.startswith("render_unavailable")
    [ev] = _events("render_failed")
    assert ev["data"]["code"] == "render_unavailable"
    assert [r["prefix"] for r in store.gc_all()] == [f"jobs/{job.id}/r1/"]


def test_dispatch_never_claimed_is_taken_back(leader, analysis):
    """The leader died after the claim, before the spawn (outbox): the
    start lease runs out, the reaper requeues, the job completes."""
    job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 0.01, "local")
    time.sleep(0.05)
    assert leader.reap_once(force=True) == 1
    _settle(leader)
    assert store.get(job.id).status == "awaiting_review"
    assert ts().get(tid).attempts == 2


def test_duplicate_delivery_commits_once(analysis):
    """The same attempt run twice (a rerun under the same call): one
    commit, the other a fenced no-op."""
    job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    analysis["gate"] = threading.Event()
    out: list[dict] = []
    runs = [threading.Thread(target=lambda: out.append(
        worker.run("ingest", tid, job.id, 1, V))) for _ in range(2)]
    [r.start() for r in runs]
    assert _wait_for(lambda: analysis["calls"] == 2)
    analysis["gate"].set()
    [r.join(20) for r in runs]
    assert sorted(map(str, out)) == sorted(map(str, [
        {"committed": True}, {"skipped": "fenced"}]))
    assert store.get(job.id).status == "awaiting_review"


def test_zombie_commit_after_reclaim_changes_nothing(analysis):
    job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    analysis["gate"] = threading.Event()
    out: list[dict] = []
    th = threading.Thread(target=lambda: out.append(
        worker.run("ingest", tid, job.id, 1, V)))
    th.start()
    assert _wait_for(lambda: analysis["calls"] == 1)
    # Its lease is taken away meanwhile (a DB outage, a hang): requeued,
    # attempt 2 claimed and committed by someone else.
    assert ts().requeue(tid, expect_states=("running",),
                        attempts=1) == "queued"
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    ts().worker_claim(tid, 2, "w2", 180)
    assert ts().commit_success(tid, 2, {}, job.id, "processing", {
        "status": "awaiting_review", "mezz_key": "WINNER"}) == "ok"
    analysis["gate"].set()
    th.join(20)
    assert out == [{"skipped": "fenced"}]
    got = store.get(job.id)
    assert (got.status, got.mezz_key) == ("awaiting_review", "WINNER")


def test_job_deleted_while_its_task_runs(analysis, client):
    job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    analysis["gate"] = threading.Event()
    out: list[dict] = []
    th = threading.Thread(target=lambda: out.append(
        worker.run("ingest", tid, job.id, 1, V)))
    th.start()
    assert _wait_for(lambda: analysis["calls"] == 1)
    # The user deletes it meanwhile (DELETE /jobs/{id} — no 409 any more).
    assert client.delete(f"/jobs/{job.id}").status_code == 200
    assert ts().for_job(job.id) == []
    analysis["gate"].set()
    th.join(20)
    assert out == [{"skipped": "fenced"}]
    assert store.get(job.id) is None
    assert ts().unfinalized() == []


def test_job_deleted_while_its_task_runs_reports_nothing(analysis, client,
                                                       monkeypatch):
    """What the stopped work raises once its job is gone (here: the
    workspace the delete removed) is nobody's failure: no error report,
    no ANALYZE FAILED, no failure reported to the leader."""
    reports: list[str] = []
    monkeypatch.setattr(M.observability, "capture",
                        lambda exc, **kw: reports.append(type(exc).__name__))
    job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    analysis["gate"] = threading.Event()
    analysis["plan"] = [FileNotFoundError("its workspace went with the job")]
    out: list[dict] = []
    th = threading.Thread(target=lambda: out.append(
        worker.run("ingest", tid, job.id, 1, V)))
    th.start()
    assert _wait_for(lambda: analysis["calls"] == 1)
    assert client.delete(f"/jobs/{job.id}").status_code == 200
    analysis["gate"].set()
    th.join(20)
    assert out == [{"skipped": "fenced"}] and reports == []
    assert _events("analysis_failed") == []


def test_delete_takes_the_task_before_the_workspace(analysis, client,
                                                   monkeypatch):
    """The row (with its task) goes before the workspace: the analysis
    still finds its files while the delete's transaction runs (here a
    slow one), and the error their removal causes afterwards finds its
    task gone — nothing is reported."""
    reports: list[str] = []
    monkeypatch.setattr(M.observability, "capture",
                        lambda exc, **kw: reports.append(type(exc).__name__))
    job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    ready = threading.Event()

    def reads_its_workspace(output_dir):
        f = Path(output_dir) / "normalized.mp4"
        f.write_bytes(b"n")
        ready.set()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            f.read_bytes()          # FileNotFoundError once it's gone
            time.sleep(0.002)
        raise AssertionError("never deleted")
    analysis["plan"] = [reads_its_workspace]
    real_delete = store.delete

    def slow_delete(*a, **kw):
        time.sleep(0.3)             # a slow transaction
        return real_delete(*a, **kw)
    monkeypatch.setattr(store, "delete", slow_delete)
    out: list[dict] = []
    th = threading.Thread(target=lambda: out.append(
        worker.run("ingest", tid, job.id, 1, V)))
    th.start()
    assert ready.wait(10)
    assert client.delete(f"/jobs/{job.id}").status_code == 200
    th.join(20)
    assert out == [{"skipped": "fenced"}] and reports == []
    assert _events("analysis_failed") == []


def test_shutdown_interrupts_and_the_next_leader_reruns(analysis):
    job, tid = _upload_job()
    first = task_leader.Leader(M._QueueOps(periodic=False))
    analysis["gate"] = threading.Event()
    first.dispatch_once()
    assert _wait_for(lambda: analysis["calls"] == 1)

    def cancelled_analysis(output_dir):
        raise InterruptedError("Cancelled")
    analysis["plan"] = [cancelled_analysis]
    threading.Timer(0.3, analysis["gate"].set).start()
    first.stop(grace_s=0.1)
    t = ts().get(tid)
    assert (t.state, t.error_code) == ("failed", taskq.INTERRUPTED)
    second = task_leader.Leader(M._QueueOps(periodic=False))
    try:
        _settle(second)
    finally:
        second.stop(grace_s=5)
    t = ts().get(tid)
    assert t.state == "succeeded" and t.max_attempts == 4  # a free retry
    assert store.get(job.id).status == "awaiting_review"


# ── take-over of jobs without a task (replaces the boot scans) ───────


def test_takeover_requeues_settles_and_leaves_queued_jobs(r2, auth_on):
    key = "uploads/0123456789abcdef0123456789abcdef.mp4"
    r2.put_object(Bucket="cleo-test-media", Key=key, Body=b"v")
    resumable, _ = _upload_job(enqueue=False, source_key=key,
                               owner="user_a", seconds=30)
    Path(resumable.input_path).unlink()
    store.update(resumable.id, status="processing", message="Transcribing…")
    lost, _ = _upload_job(enqueue=False, owner="user_a", seconds=30)
    Path(lost.input_path).unlink()
    store.update(lost.id, status="processing")
    rendering = _review_job(status="processing")
    queued, qtid = _upload_job()
    claim = store.create(None, {"_accepting": True})
    M._QueueOps(periodic=False).on_leadership()
    assert store.get(resumable.id).status == "processing"
    assert ts().active_task(resumable.id, "ingest") is not None
    got = store.get(lost.id)
    assert (got.status, got.error) == ("error", "container_restart")
    assert accounts.get_usage(lost.id)["refunded"]
    assert store.get(rendering.id).status == "awaiting_review"
    assert store.get(queued.id).status == "processing"
    assert [t.id for t in ts().for_job(queued.id)] == [qtid]
    assert store.get(claim.id).status == "pending"
    M._QueueOps(periodic=False).on_leadership()      # idempotent
    assert len(ts().for_job(resumable.id)) == 1


def test_takeover_requeues_a_job_whose_upload_cant_be_checked(
        r2, auth_on, monkeypatch, capsys):
    """R2 answers the takeover's check with a 5xx (or not at all): the
    job is queued again — its analysis finds out — not failed, refunded
    and its upload dropped (an upload that may well be there)."""
    from botocore.exceptions import ClientError
    from backend import media
    key = "uploads/89abcdef0123456789abcdef01234567.mp4"
    r2.put_object(Bucket="cleo-test-media", Key=key, Body=b"v")
    job, _ = _upload_job(enqueue=False, source_key=key, owner="user_a",
                         seconds=30)
    Path(job.input_path).unlink()
    store.update(job.id, status="processing", message="Transcribing…")
    real_exists = media.exists

    def unreachable(k, *, store=None):
        if k == key:
            raise ClientError({"Error": {"Code": "InternalError",
                                         "Message": "x"},
                               "ResponseMetadata": {"HTTPStatusCode": 500}},
                              "HeadObject")
        return real_exists(k, store=store)
    monkeypatch.setattr(media, "exists", unreachable)
    M._QueueOps(periodic=False).on_leadership()
    got = store.get(job.id)
    assert got.status == "processing" and got.error is None
    assert ts().active_task(job.id, "ingest") is not None
    assert not accounts.get_usage(job.id)["refunded"]
    assert r2.get_object(Bucket="cleo-test-media", Key=key)["Body"].read() == b"v"
    assert "couldn't be checked (ClientError) — queued again" in (
        capsys.readouterr().out)


def test_boot_in_queue_mode_does_not_fail_queued_jobs(monkeypatch):
    from fastapi.testclient import TestClient
    job, tid = _upload_job()
    monkeypatch.setattr(M, "_prerender_caption_previews", lambda: None)
    ld_cls = task_leader.Leader
    started = []

    class NoLoops(ld_cls):
        def start(self):
            started.append(self)
            return self
    monkeypatch.setattr(task_leader, "Leader", NoLoops)
    with TestClient(M.app):
        assert store.get(job.id).status == "processing"
        assert ts().get(tid).state == "queued"
    assert len(started) == 1


def test_task_of_a_job_settled_elsewhere_does_no_work(leader, analysis):
    """After queue → WP1 → queue: WP1's boot failed the job, its task is
    still queued. Dispatched again, it ends at once without work."""
    job, tid = _upload_job()
    store.update(job.id, status="error", error="container_restart")
    _settle(leader)
    assert analysis["calls"] == 0
    assert ts().get(tid).error_code == taskq.JOB_CHANGED
    assert store.get(job.id).error == "container_restart"
    assert _events() == []


# ── error classes ────────────────────────────────────────────────────


@pytest.mark.parametrize("speech,refunded", [(0.0, True), (40.0, False)])
def test_no_speech_is_content_no_retry_and_refund_rule(leader, analysis,
                                                       auth_on, speech,
                                                       refunded):
    job, tid = _upload_job(owner="user_a", seconds=100)
    analysis["plan"] = [pipeline.NoSpeechError(speech_seconds=speech)]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == (
        "failed", taskq.CONTENT_NO_SPEECH, 1)
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "no_speech")
    assert got.error == "No speech detected in the video."
    assert bool(accounts.get_usage(job.id)["refunded"]) is refunded
    assert got.refunded is (True if refunded else None)
    [ev] = _events("analysis_failed")
    assert ev["data"]["code"] == "no_speech"


def test_content_failure_is_trued_up_by_what_was_processed(
        leader, analysis, auth_on, monkeypatch):
    job, _tid = _upload_job(owner="user_a", seconds=100)

    def fail_after_normalize(output_dir):
        Path(output_dir, "normalized.mp4").write_bytes(b"n")
        raise ValueError("nothing to apply")
    analysis["plan"] = [fail_after_normalize]
    monkeypatch.setattr(M, "_probe_duration", lambda p: 130.0)
    _settle(leader)
    usage = accounts.get_usage(job.id)
    assert not usage["refunded"] and usage["seconds_actual"] == 130.0
    got = store.get(job.id)
    assert (got.status, got.error_code, got.refunded) == ("error", None, None)


def test_infra_failures_are_retried_then_succeed(leader, analysis,
                                                 auth_on):
    job, tid = _upload_job(owner="user_a", seconds=40)
    analysis["plan"] = [OSError("R2 hiccup"), OSError("again")]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("succeeded", 3)
    assert store.get(job.id).status == "awaiting_review"
    assert not accounts.get_usage(job.id)["refunded"]
    assert [e["kind"] for e in _events()] == ["analysis_done"]


def test_infra_failures_exhausted_error_and_one_refund(leader, analysis,
                                                       auth_on):
    job, tid = _upload_job(owner="user_a", seconds=40)
    analysis["plan"] = [OSError("disk")] * 3
    _settle(leader)
    assert ts().get(tid).state == "dead"
    got = store.get(job.id)
    assert got.status == "error" and got.refunded is True
    assert [e["kind"] for e in _events()] == ["analysis_failed"]


def test_function_timeout_is_not_retried(leader, analysis):
    class FunctionTimeoutError(Exception):
        pass
    job, tid = _upload_job()
    analysis["plan"] = [FunctionTimeoutError("3600 s")]
    _settle(leader)
    t = ts().get(tid)
    assert (t.error_code, t.attempts) == (taskq.TIMEOUT, 1)
    assert store.get(job.id).status == "error"


# What ffmpeg says of an upload that is no video (a PDF, a cut-off MP4).
NOT_MEDIA = RuntimeError(
    "ffmpeg orientation-normalize failed (hdr=False):\n"
    "[in#0 @ 0x55aa] moov atom not found\n"
    "[in#0 @ 0x55ab] Error opening input: Invalid data found when "
    "processing input\nError opening input file /w/in.mp4.")


def test_an_upload_no_probe_could_read_is_not_retried(leader, analysis,
                                                      auth_on):
    """POST /jobs's probe read nothing of it (payload "unprobed") and
    ffmpeg calls it invalid data: the file's fault — failed at once as
    unreadable_video, not retried twice over 3 minutes as ours. Nothing
    was transcribed: the minutes go back."""
    job, tid = _upload_job(owner="user_a", seconds=40,
                           payload={"unprobed": True})
    analysis["plan"] = [NOT_MEDIA, NOT_MEDIA, NOT_MEDIA]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == ("failed", taskq.CONTENT, 1)
    assert analysis["calls"] == 1
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "unreadable_video")
    assert got.refunded is True
    [ev] = _events("analysis_failed")
    assert (ev["data"]["code"], ev["data"]["infra"]) == ("unreadable_video",
                                                         False)


@pytest.mark.parametrize("payload,exc", [
    # The probe read it (a video): ffmpeg failing now is ours.
    ({}, NOT_MEDIA),
    # Unprobed, but ffmpeg says something else (killed, out of memory).
    ({"unprobed": True}, RuntimeError("ffmpeg orientation-normalize failed "
                                      "(hdr=False):\nKilled")),
])
def test_other_ffmpeg_failures_are_still_retried(leader, analysis, payload,
                                                 exc):
    job, tid = _upload_job(payload=payload)
    analysis["plan"] = [exc, exc, exc]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("dead", 3)
    assert analysis["calls"] == 3


@pytest.mark.parametrize("exc,job_code", [
    # a video stream of a codec ffmpeg doesn't know, no tracks at all, a
    # TS cut after its tables (backend/tests/test_normalize_streams.py)
    (pipeline.UnusableMediaError("ffmpeg orientation-normalize: no video "
                                 "stream ffmpeg can decode"),
     "unreadable_video"),
    # sound only in a codec ffmpeg doesn't know: never "no audio track"
    (pipeline.UnusableMediaError("ffmpeg orientation-normalize: the only "
                                 "sound is in an unknown codec"),
     "unreadable_video"),
    # sound, no picture
    (pipeline.NoVideoError("ffmpeg orientation-normalize: no video stream, "
                           "only audio"), "no_video"),
    # more pixels than are taken (backend/length_cap.py)
    (pipeline.PictureTooLargeError("ffmpeg orientation-normalize: more "
                                   "pixels than are taken"),
     "picture_too_large"),
])
def test_an_upload_without_a_usable_picture_fails_at_once(
        leader, analysis, auth_on, exc, job_code):
    """The normalize found no picture ffmpeg can decode (the overnight
    'Error opening output file' failures, retried until their attempts
    ran out): the file's fault — one attempt, content, the honest code;
    nothing was transcribed, so the minutes go back."""
    job, tid = _upload_job(owner="user_a", seconds=40)
    analysis["plan"] = [exc, exc, exc]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == ("failed", taskq.CONTENT, 1)
    assert analysis["calls"] == 1
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", job_code)
    assert got.refunded is True
    [ev] = _events("analysis_failed")
    assert (ev["data"]["code"], ev["data"]["infra"]) == (job_code, False)


def test_a_codec_this_ffmpeg_cant_decode_is_ours_but_not_retried(
        leader, analysis, auth_on):
    """A codec ffmpeg knows but this build has no decoder for: every
    attempt would fail the same way (no retry), but a build that lost a
    decoder is our failure — refunded, and the event says infra
    (/status counts it)."""
    exc = pipeline.NoDecoderError("ffmpeg orientation-normalize: this "
                                  "ffmpeg has no decoder for the video "
                                  "codec evc")
    job, tid = _upload_job(owner="user_a", seconds=40)
    analysis["plan"] = [exc, exc, exc]
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == ("failed", taskq.INFRA, 1)
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "unreadable_video")
    assert got.refunded is True
    [ev] = _events("analysis_failed")
    assert (ev["data"]["code"], ev["data"]["infra"]) == ("unreadable_video",
                                                         True)


def test_a_missing_upload_fails_at_once(leader, analysis, auth_on):
    """The upload object is gone (expired, deleted under a live job):
    every attempt would fetch nothing again — failed once, refunded,
    'Please upload the video again', never analysed."""
    key = f"uploads/{'ab' * 16}.mp4"
    job, tid = _upload_job(owner="user_a", seconds=40, source_key=key)
    Path(job.input_path).unlink()
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.error_code, t.attempts) == ("failed", taskq.INFRA, 1)
    assert analysis["calls"] == 0
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error",
                                            "processing_interrupted")
    assert got.error == "upload_missing" and got.refunded is True
    [ev] = _events("analysis_failed")
    assert (ev["data"]["code"], ev["data"]["infra"]) == (
        "processing_interrupted", True)


def test_a_workspace_file_error_on_the_fetch_is_retried(leader, analysis,
                                                      auth_on, monkeypatch):
    """A FileNotFoundError that isn't about the object (the temp file a
    download writes, a workspace folder removed underneath) is ours: the
    attempt is retried and the analysis goes on — never "the upload is
    gone" (media.is_missing: R2's 404 / NoSuchKey, the local store's
    MediaObjectMissing only)."""
    from backend import media
    key = f"uploads/{'cd' * 16}.mp4"
    job, tid = _upload_job(owner="user_a", seconds=40, source_key=key)
    Path(job.input_path).unlink()           # the analysis fetches the key
    calls = []

    def get_file(k, path, *, store=None):
        calls.append(k)
        if len(calls) == 1:
            raise FileNotFoundError(2, "No such file or directory",
                                    f"{path}.1f2e3d")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"x")
    monkeypatch.setattr(media, "get_file", get_file)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts, len(calls)) == ("succeeded", 2, 2)
    got = store.get(job.id)
    assert got.status == "awaiting_review" and not got.refunded


def test_media_get_file_tells_a_missing_object_from_its_own_side(
        tmp_path, monkeypatch):
    from botocore.exceptions import ClientError
    from backend import media
    monkeypatch.setenv("CLEO_MEDIA_ROOT", str(tmp_path / "media"))
    key = "jobs/0123456789ab/mezz.mp4"
    with pytest.raises(media.MediaObjectMissing) as gone:
        media.get_file(key, tmp_path / "ws" / "a.mp4", store="local")
    assert isinstance(gone.value, FileNotFoundError)
    assert media.is_missing(gone.value)
    stored = media.local_path(key)
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"v")
    media.get_file(key, tmp_path / "ws" / "b.mp4", store="local")
    assert (tmp_path / "ws" / "b.mp4").read_bytes() == b"v"

    def lost_destination(src, dest):
        raise FileNotFoundError(2, "No such file or directory", str(dest))
    monkeypatch.setattr(media, "_link_or_copy", lost_destination)
    with pytest.raises(FileNotFoundError) as ours:
        media.get_file(key, tmp_path / "ws" / "c.mp4", store="local")
    assert not media.is_missing(ours.value)

    def deleted_meanwhile(src, dest):
        Path(src).unlink()
        raise FileNotFoundError(2, "No such file or directory", str(src))
    monkeypatch.setattr(media, "_link_or_copy", deleted_meanwhile)
    with pytest.raises(media.MediaObjectMissing):
        media.get_file(key, tmp_path / "ws" / "d.mp4", store="local")

    def client_error(code, status):
        return ClientError({"Error": {"Code": code, "Message": "x"},
                            "ResponseMetadata": {"HTTPStatusCode": status}},
                           "GetObject")
    assert media.is_missing(client_error("NoSuchKey", 404))
    assert media.is_missing(client_error("404", 404))
    assert not media.is_missing(client_error("SlowDown", 503))
    assert not media.is_missing(OSError(28, "No space left on device"))


def test_failure_log_lines_hold_no_message(leader, analysis, capsys):
    """The worker's ANALYZE FAILED line and the finalizer's names the
    class, the codes and ffmpeg's own words — never the message, which
    can carry what the upload holds (here: a title and a position in
    ffmpeg's dump); job.error keeps it for admins."""
    dump = ("ffmpeg orientation-normalize failed (hdr=False):\n"
            "  Metadata:\n    title           : Mein geheimes Treffen\n"
            "    location        : +52.5163+013.3777/\n"
            "[vist#0:0/none @ 0x55d0] Decoding requested, but no decoder "
            "found for: none\n"
            "Error opening output file /tmp/x/ws/normalized.mp4.\n")
    job, _tid = _upload_job()
    analysis["plan"] = [RuntimeError(dump)] * 3
    _settle(leader)
    out = capsys.readouterr().out
    assert "ANALYZE FAILED" in out
    assert "Decoding requested, but no decoder found for: none" in out
    assert "normalized.mp4" in out and "/tmp/x" not in out
    for secret in ("geheimes", "+52.5163", "Metadata"):
        assert secret not in out, secret
    assert "geheimes" in store.get(job.id).error   # admins still see it


def test_refused_upload_is_an_analysis_refused_event(leader, analysis,
                                                     monkeypatch):
    job, _tid = _upload_job(settings={"_measure_length": True})
    monkeypatch.setattr(M, "_probe_duration", lambda p: 99999.0)
    _settle(leader)
    got = store.get(job.id)
    assert (got.status, got.error_code) == ("error", "video_too_long")
    assert [e["kind"] for e in _events()] == ["analysis_refused"]
    assert analysis["calls"] == 0


@pytest.mark.parametrize("light,outcome", [
    (True, "awaiting_review"), (False, "error")])
def test_the_workers_gate_measures_by_the_class_cap(leader, analysis,
                                                    monkeypatch, light,
                                                    outcome):
    """Web launch P1: 45 minutes measured by the local worker pass for a
    source POST /jobs found light (CLEO_MAX_MINUTES_LIGHT=60) and are
    refused with the heavy cap (30) otherwise."""
    monkeypatch.setenv("CLEO_MAX_MINUTES", "30")
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "60")
    job, _tid = _upload_job(settings={
        "_measure_length": True, **({"_light": True} if light else {})})
    monkeypatch.setattr(M, "_probe_duration", lambda p: 45 * 60.0)
    _settle(leader)
    got = store.get(job.id)
    assert got.status == outcome
    if light:
        assert analysis["calls"] == 1
        assert got.settings == {"_light": True,
                                "_max_seconds": 2700 + accounts.TRUE_UP_TOLERANCE_S}
    else:
        assert (got.error_code, got.error_params) == (
            "video_too_long", {"max_minutes": 30})
        assert analysis["calls"] == 0


@pytest.mark.parametrize("exc,code", [
    (RuntimeError("Render produced no output clips."), "render_failed"),
    (pipeline.RenderUnavailableError("gave up", code="render_timeout"),
     "render_timeout"),
    (pipeline.RenderUnavailableError("spend limit",
                                     code="render_unavailable"),
     "render_unavailable"),
    # render_r2 found no mezz (pipeline.fetch_render_source): final.
    (FileNotFoundError(2, pipeline.RENDER_SOURCE_MISSING), "render_failed"),
])
def test_render_failure_codes(leader, client, monkeypatch, exc, code):
    def render(**kw):
        raise exc
    monkeypatch.setattr(pipeline, "render_to_keys", render)
    job = _review_job()
    client.post(f"/jobs/{job.id}/render", json={"subtitles": []})
    _settle(leader)
    got = store.get(job.id)
    assert (got.status, got.message, got.error_code) == (
        "awaiting_review", "render_failed", code)
    [ev] = _events("render_failed")
    assert ev["data"]["code"] == code
    assert ts().for_job(job.id)[0].attempts == 1


# ── provider breakers ────────────────────────────────────────────────


def _groq_error(retry_after):
    from backend.whisper_groq import GroqTranscriptionError
    err = GroqTranscriptionError("transcription_unavailable: 429")
    err.retry_after_s = retry_after
    return err


def test_groq_long_retry_after_opens_the_breaker_and_holds(
        leader, analysis, auth_on, monkeypatch):
    job, tid = _upload_job(owner="user_a", seconds=40)
    other, otid = _upload_job()
    monkeypatch.setenv("CLEO_MAX_RUNNING_INGEST", "1")
    analysis["plan"] = [_groq_error(900.0)]
    leader.dispatch_once()
    assert _wait_for(lambda: ts().get(tid).state == "failed")
    leader.finalize_once()
    t = ts().get(tid)
    assert (t.state, t.attempts, t.max_attempts, t.provider_waits) == (
        "queued", 1, 4, 1)
    b = ts().breaker("groq")
    assert b.state(time.time()) == "open" and b.open_until > time.time() + 800
    # Held: nothing dispatched, positions carry the capacity hint.
    assert leader.dispatch_once()["ingest"] == 0
    assert ts().position(other.id)[1] == "capacity"
    # The one that was refused is in line again, for its page too: no
    # longer at the percent its attempt had got to.
    got = store.get(job.id)
    assert (got.stage, got.message, got.progress) == ("queued", "queued", 0.0)
    assert got.queue_position == 1
    # Waiting past the hold → given up, refunded.
    monkeypatch.setenv("CLEO_PROVIDER_HOLD_S", "0")
    leader.reap_once(force=True)
    _settle(leader)
    got = store.get(job.id)
    assert got.status == "error" and got.refunded is True
    assert store.get(other.id).status == "error"


def test_groq_storm_opens_after_five_then_half_open_recovers(
        leader, analysis, monkeypatch):
    # (One after the other: a success beside the fifth refusal is counted
    # before it now and then.)
    monkeypatch.setenv("CLEO_MAX_RUNNING_INGEST", "1")
    for _ in range(5):
        _upload_job()
    analysis["plan"] = [_groq_error(None)] * 5
    for opens in (0, 0, 0, 0, 1):
        leader.dispatch_once()
        assert _wait_for(lambda: not ts().counts("ingest")[1])
        leader.finalize_once()
        assert ts().breaker("groq").opens == opens
    monkeypatch.delenv("CLEO_MAX_RUNNING_INGEST")
    b = ts().breaker("groq")
    assert b.state(time.time()) == "open" and b.opens == 1
    # The open period passes: half-open lets one probe through.
    ts().update_breaker("groq", lambda b: taskq.Breaker(
        **{**b.__dict__, "open_until": time.time() - 1}))
    assert leader.dispatch_once()["ingest"] == 1
    _settle(leader)
    assert ts().breaker("groq").state(time.time()) == "closed"
    assert all(j.status == "awaiting_review" for j in store.list_all())


def test_groq_budget_gate_holds(leader, analysis, monkeypatch):
    monkeypatch.setenv("CLEO_GROQ_ASH_BUDGET", "15")
    a, _ = _upload_job()
    b, _ = _upload_job()
    analysis["gate"] = threading.Event()
    assert leader.dispatch_once()["ingest"] == 1     # 10 of 15 audio-s
    assert ts().position(b.id) == (1, "capacity")
    analysis["gate"].set()
    _wait_for(lambda: not ts().counts("ingest")[1])
    assert leader.dispatch_once()["ingest"] == 0     # still in the hour


def test_a_picked_language_counts_half(client, monkeypatch):
    """Whisper hears a video twice, unless the uploader said what is
    spoken (backend/whisper_groq.py): then once, and it takes half of the
    hour's budget. Also once a new leader puts it in line again."""
    monkeypatch.setattr(M, "_probe_duration", lambda p: 600.0)
    assert [taskq.est_audio_s(600.0, said) for said in (
        None, "", "auto", "xx", "de", "en")] == [1220.0] * 4 + [610.0] * 2
    assert [taskq.est_audio_s(s, "de") for s in (0, 1, 300.2, None)] == [
        0.0, 6.0, 311.0, 0.0]
    for said, est in (("auto", 1220.0), ("de", 610.0)):
        r = client.post("/jobs", data={
            "settings": '{"spoken_language": "%s"}' % said},
            files={"file": ("clip.mp4", b"x" * 64, "video/mp4")})
        assert r.status_code == 200, r.text
        job_id = r.json()["job_id"]
        [t] = ts().for_job(job_id)
        assert t.payload["est_audio_s"] == est
        # Left without a task (a rollback, a restore): its length isn't
        # known without accounts, the cap of the upload counts.
        ts()._truncate_for_tests()
        store.update(job_id, settings={**store.get(job_id).settings,
                                       "_max_seconds": 600.0})
        M._QueueOps(periodic=False).on_leadership()
        [t] = ts().for_job(job_id)
        assert (t.payload["requeued"], t.payload["est_audio_s"]) == (
            "takeover", est)


class RateLimitError(Exception):
    """Same class name as anthropic.RateLimitError."""

    def __init__(self, message, body):
        super().__init__(message)
        self.message = message
        self.body = body
        self.status_code = 429


SPEND = {"type": "error", "error": {
    "type": "rate_limit_error",
    "message": "enforced_spend_limit_reached: your workspace has reached "
               "its spend limit"}}


@pytest.fixture
def spend_limited(monkeypatch):
    calls = []

    class Messages:
        def create(self, **kw):
            calls.append(kw)
            raise RateLimitError("rate limited", SPEND)
    monkeypatch.setattr(llm, "_client", lambda: types.SimpleNamespace(
        messages=Messages()))
    return calls


def test_anthropic_spend_limit_holds_then_degrades(leader, analysis,
                                                   spend_limited,
                                                   monkeypatch):
    def with_cleanup(output_dir):
        llm.cleanup_transcript([{"id": 0, "text": "hello"}])
        return analysis_result(output_dir, 30.0)
    job, tid = _upload_job()
    analysis["plan"] = [with_cleanup, with_cleanup]
    leader.dispatch_once()
    assert _wait_for(lambda: ts().get(tid).state == "failed")
    assert ts().get(tid).error_code == taskq.PROVIDER_ANTHROPIC
    leader.finalize_once()
    assert ts().breaker("anthropic").state(time.time()) == "open"
    assert ts().get(tid).state == "queued"
    assert leader.dispatch_once()["ingest"] == 0     # held (hold policy)
    # Its own hold, half an hour, not the providers' two: this wait ends
    # with a result.
    assert (taskq.llm_hold_s(), taskq.provider_hold_s()) == (1800.0, 7200.0)
    monkeypatch.setenv("CLEO_PROVIDER_HOLD_S", "0")
    assert leader.dispatch_once()["ingest"] == 0
    monkeypatch.delenv("CLEO_PROVIDER_HOLD_S")
    monkeypatch.setenv("CLEO_LLM_HOLD_S", "0")       # ... until it's over
    _settle(leader)
    got = store.get(job.id)
    assert got.status == "awaiting_review"
    assert got.processing_warnings == ["llm_skipped:cleanup"]
    assert got.to_dict()["processing_warnings"] == ["llm_skipped:cleanup"]
    assert len(spend_limited) == 1                    # skipped, not called


def test_render_proceeds_without_hooks_while_anthropic_is_out(
        leader, client, spend_limited, monkeypatch):
    ts().update_breaker("anthropic", lambda b: taskq.Breaker(
        provider="anthropic", open_until=time.time() + 3600, opens=1,
        updated_at=time.time()))
    hooks_seen = []

    def render(**kw):
        hooks_seen.append(llm.detect_hook_moments(
            [{"id": 0, "text": "x", "start": 0, "end": 30}]))
        return _ok_render(**kw)
    monkeypatch.setattr(pipeline, "render_to_keys", render)
    job = _review_job()
    client.post(f"/jobs/{job.id}/render",
                json={"subtitles": [{"text": "hello"}]})
    _settle(leader)
    got = store.get(job.id)
    assert got.status == "done" and hooks_seen == [[]]
    assert set(got.processing_warnings) == {"llm_skipped:hooks",
                                            "llm_skipped:caption"}
    assert spend_limited == []


def test_breaker_math():
    b = taskq.Breaker("groq")
    now = 1000.0
    for i in range(4):
        b, opened = taskq.breaker_failure(b, now + i)
        assert not opened
    b, opened = taskq.breaker_failure(b, now + 5)
    assert opened and b.open_until == now + 5 + 60
    # Half-open: one failed probe re-opens, backed off.
    b, opened = taskq.breaker_failure(b, now + 100)
    assert opened and b.open_until == now + 100 + 120 and b.opens == 2
    assert taskq.breaker_success(b, now + 300).state(now + 300) == "closed"
    b, opened = taskq.breaker_failure(taskq.Breaker("groq"), now,
                                      retry_after_s=900)
    assert opened and b.open_until == now + 900


def test_a_breaker_looks_again_soon():
    """Open for 1, 2, then 4 minutes, never longer; a provider that names
    hours (a quota the owner has raised meanwhile) is asked again after a
    quarter of an hour."""
    b, now, spans = taskq.Breaker("groq"), 1000.0, []
    b, opened = taskq.breaker_failure(b, now, retry_after_s=61)
    assert opened
    for _ in range(5):
        now = b.open_until
        b, opened = taskq.breaker_failure(b, now)
        assert opened
        spans.append(b.open_until - now)
    assert spans == [120, 240, 240, 240, 240]
    b, _ = taskq.breaker_failure(taskq.Breaker("groq"), now,
                                 retry_after_s=5 * 3600)
    assert b.open_until == now + 900
    assert [taskq.provider_wait_s(n) for n in range(4)] == [0, 0, 0, 0]


def test_the_wait_of_a_refused_task(monkeypatch):
    monkeypatch.delenv("CLEO_PROVIDER_RETRY_MIN_S")
    assert [taskq.provider_wait_s(n) for n in range(5)] == [
        60, 120, 240, 240, 240]
    assert taskq.provider_wait_s(0, 300) == 300
    assert taskq.provider_wait_s(4, 100) == 240
    assert taskq.provider_wait_s(0, 5 * 3600) == 900


def test_an_outage_begins_with_the_first_failure():
    """Not with the opening: with a few videos an hour the fifth failure
    comes long after the first one. A success ends it; failures far apart
    don't add up."""
    b = taskq.Breaker("modal")
    for at in (1000.0, 1100.0, 1200.0, 1300.0):
        b, opened = taskq.breaker_failure(b, at)
        assert not opened and b.out_since is None
    b, opened = taskq.breaker_failure(b, 1400.0)
    assert opened and b.out_since == 1000.0
    b, _ = taskq.breaker_failure(b, 1500.0)              # a failed probe
    assert b.out_since == 1000.0
    b = taskq.breaker_success(b, 1600.0)
    assert b.out_since is None
    for i in range(12):
        b, opened = taskq.breaker_failure(b, 2000.0 + 121 * i)
        assert not opened
    # (a row an earlier version wrote: the time of its last opening)
    old = taskq.Breaker("groq", open_until=99.0, opens=3, updated_at=40.0)
    assert old.out_since == 40.0


def test_waits_for_a_provider_dont_count_as_attempts(leader):
    """A task refused three times and then unlucky once waits the first
    backoff for it, not the last one (its number of attempts is four)."""
    job, tid = _upload_job()
    for attempt in (1, 2, 3):
        ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
        ts().requeue(tid, expect_states=("dispatching",), attempts=attempt,
                     free=True, provider_wait=True)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    t = ts().get(tid)
    assert (t.attempts, t.max_attempts, t.counted) == (4, 6, 1)
    ts().requeue(tid, expect_states=("dispatching",), attempts=4)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    assert ts().get(tid).counted == 2


def test_a_wait_begins_where_it_is_told_to(leader):
    """requeue(provider_wait=, wait_since=): the first wait sets when the
    task began to wait, later ones don't move it; a call that never ran
    (unstarted) leaves the hour of the Groq budget."""
    _job, tid = _upload_job()
    now = time.time()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    assert ts().groq_window_s(now - 60) == 10
    ts().requeue(tid, expect_states=("dispatching",), attempts=1, free=True,
                 provider_wait=True, wait_since=now - 500, unstarted=True)
    assert ts().get(tid).first_wait_at == pytest.approx(now - 500, abs=0.01)
    assert ts().groq_window_s(now - 60) == 0
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    ts().requeue(tid, expect_states=("dispatching",), attempts=2, free=True,
                 provider_wait=True, wait_since=now)
    t = ts().get(tid)
    assert t.first_wait_at == pytest.approx(now - 500, abs=0.01)
    assert ts().groq_window_s(now - 60) == 10
    assert [h.id for h in ts().held("ingest", now - 400)] == [tid]
    assert ts().held("ingest", now - 600) == ts().held("render", now) == []


def test_a_hold_stands_still_only_while_somebody_finds_out(leader, clock):
    """Groq's open time is over and an analysis has waited three hours. As
    long as nobody could ask Groq, and for 20 minutes after somebody did,
    it isn't given up; then the hold goes on, answer or none (before: not
    until Groq had refused somebody again)."""
    leader._executors["ingest"] = types.SimpleNamespace(
        spawn=lambda task: None, shutdown=lambda grace_s: 0)
    now = time.time()
    (_, old), (_, fresh) = _upload_job(), _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local", ids=[old])
    ts().requeue(old, expect_states=("dispatching",), attempts=1, free=True,
                 provider_wait=True, wait_since=now - 3 * 3600)
    ts().update_breaker("groq", lambda b: taskq.Breaker(
        "groq", open_until=now - 600, opens=3, window_start=now - 3 * 3600,
        updated_at=now - 700))
    assert leader.reap_once(force=True) == 0
    assert leader.dispatch_once()["ingest"] == 1
    assert ts().worker_claim(fresh, 1, "w", 24 * 3600)      # (it asks)
    clock.forward(1190)
    assert leader.reap_once(force=True) == 0
    clock.forward(20)
    assert leader.reap_once(force=True) == 1
    assert ts().get(old).state == "dead"


def test_the_one_that_asks_is_the_one_tried_least():
    """queued / claim_for_dispatch (probe=True), and only who may go now
    (due=True, created_before). Refused, or taken and never answered: both
    have had their turn."""
    (_, a), (_, b), (_, c), (_, d) = [_upload_job() for _ in range(4)]
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local", ids=[a])
    ts().requeue(a, expect_states=("dispatching",), attempts=1, free=True,
                 provider_wait=True)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local", ids=[b])
    ts().requeue(b, expect_states=("dispatching",), attempts=1, free=True,
                 delay_s=60)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local", ids=[c])
    ts().requeue(c, expect_states=("dispatching",), attempts=1)
    assert [t.id for t in ts().queued("ingest")] == [a, b, c, d]
    assert [t.id for t in ts().queued("ingest", due=True)] == [a, c, d]
    assert [t.id for t in ts().queued("ingest", due=True, probe=True)] == [
        d, a, c]
    before = ts().get(d).created_at - 0.0005
    assert d not in [t.id for t in ts().queued(
        "ingest", created_before=before)]
    [t] = ts().claim_for_dispatch("ingest", 1, "L", 300, "local", probe=True)
    assert t.id == d


def test_the_disk_hold_counts_from_when_the_disk_was_full(leader, clock,
                                                         monkeypatch):
    """Two hours in our own line and then no room on the disk for a
    moment: nobody is given up for that. No room for two hours: they are."""
    jobs_ = [_upload_job()[0] for _ in range(3)]
    room = {"n": 0}
    monkeypatch.setattr(leader.ops, "local_room", lambda tasks: room["n"])
    clock.forward(3 * 3600)
    assert leader.dispatch_once()["ingest"] == 0
    assert leader.reap_once(force=True) == 0
    clock.forward(7190)
    leader.dispatch_once()
    assert leader.reap_once(force=True) == 0
    clock.forward(20)
    leader.dispatch_once()
    assert leader.reap_once(force=True) == 3
    leader.finalize_once()
    assert {store.get(j.id).status for j in jobs_} == {"error"}
    [t] = ts().for_job(jobs_[0].id)
    assert "server_storage_full" in t.last_error


# ── exports and Modal ────────────────────────────────────────────────


@pytest.fixture
def exports_on_modal(monkeypatch):
    monkeypatch.setenv("MODAL_TOKEN_ID", "tok")
    monkeypatch.delenv("CLEO_LOCAL_RENDER_FALLBACK", raising=False)


def _refused(**kw):
    raise pipeline.RenderUnavailableError(
        "ResourceExhaustedError: spend limit", code="render_unavailable",
        refused=True)


def test_an_export_modal_refuses_waits_and_then_goes_back(
        leader, client, monkeypatch, exports_on_modal):
    """Modal takes no call: the export stays in line, no attempt spent and
    no event, the breaker knows. Past its hold it ends as ever: back in
    review, render_unavailable, once."""
    monkeypatch.setattr(pipeline, "render_to_keys", _refused)
    job = _review_job()
    assert client.post(f"/jobs/{job.id}/render",
                       json={"subtitles": []}).status_code == 200
    [task] = ts().for_job(job.id)
    leader.dispatch_once()
    assert _wait_for(lambda: ts().get(task.id).state == "failed")
    leader.finalize_once()
    t = ts().get(task.id)
    assert (t.state, t.error_code, t.provider_waits, t.counted) == (
        "queued", taskq.PROVIDER_MODAL, 1, 1)
    leader.update_positions(ts())
    got = store.get(job.id)
    assert (got.status, got.stage, got.queue_position) == ("processing",
                                                           "queued", 1)
    assert ts().breaker("modal").failures == 1
    assert _events("render_failed") == []
    monkeypatch.setenv("CLEO_RENDER_HOLD_S", "0")
    _settle(leader)
    got = store.get(job.id)
    assert (got.status, got.message, got.error_code) == (
        "awaiting_review", "render_failed", "render_unavailable")
    [ev] = _events("render_failed")
    assert ev["data"]["code"] == "render_unavailable"


@pytest.mark.parametrize("fallback", [False, True])
def test_no_export_goes_to_a_modal_that_is_away(leader, client, monkeypatch,
                                                exports_on_modal, fallback):
    """While the breaker is open the exports wait, and one asks when the
    open time is over; its success lets the others go. With
    CLEO_LOCAL_RENDER_FALLBACK=1 this box makes them: nobody waits."""
    if fallback:
        monkeypatch.setenv("CLEO_LOCAL_RENDER_FALLBACK", "1")
    go = threading.Event()

    def render(**kw):
        assert go.wait(20)
        return _ok_render(**kw)
    monkeypatch.setattr(pipeline, "render_to_keys", render)
    ts().update_breaker("modal", lambda b: taskq.Breaker(
        "modal", open_until=time.time() + 60, opens=1,
        window_start=time.time(), updated_at=time.time()))
    for _ in range(3):
        client.post(f"/jobs/{_review_job().id}/render", json={"subtitles": []})
    if fallback:
        assert leader.dispatch_once()["render"] == 3
        go.set()
        _settle(leader)
        assert {j.status for j in store.list_all()} == {"done"}
        return
    assert leader.dispatch_once()["render"] == 0
    assert ts().position(store.list_all()[0].id)[1] == "capacity"
    ts().update_breaker("modal", lambda b: taskq.Breaker(
        **{**b.__dict__, "open_until": time.time() - 1}))
    assert leader.dispatch_once()["render"] == 1
    assert leader.dispatch_once()["render"] == 0        # it still asks
    go.set()
    assert _wait_for(lambda: ts().unfinalized())
    leader.finalize_once()
    assert ts().breaker("modal").state(time.time()) == "closed"
    assert leader.dispatch_once()["render"] == 2
    _settle(leader)
    assert {j.status for j in store.list_all()} == {"done"}


def test_an_export_at_work_says_that_modal_is_back(leader, monkeypatch,
                                                   exports_on_modal):
    """The export that asks says so as soon as Modal has a container for it,
    and the others go while it is still at work (before: when it was done,
    eight minutes later for an hour of video). Only for the one that asks is
    Modal bothered with the question."""
    for k, v in {**R2_ENV, "CLEO_MODAL_RENDER_FN": "render_r2",
                 "CLEO_MODAL_POLL_S": "0.02"}.items():
        monkeypatch.setenv(k, v)
    go, spawned, asked = threading.Event(), [], collections.Counter()

    class Call:
        def __init__(self, kw):
            self.kw = kw
            spawned.append(kw["job_id"])

        def get(self, timeout=None):
            if not go.wait(timeout):
                raise TimeoutError()
            return _ok_render(**self.kw)

        def get_call_graph(self):
            asked[self.kw["job_id"]] += 1
            return [types.SimpleNamespace(task_id="ta-1", status=0)]

        def cancel(self):
            pass
    fn = types.SimpleNamespace(
        spawn=lambda **kw: Call(kw), get_current_stats=lambda:
        types.SimpleNamespace(num_total_runners=1, backlog=0))
    monkeypatch.setitem(sys.modules, "modal", types.SimpleNamespace(
        Function=types.SimpleNamespace(from_name=lambda app, name: fn)))
    ts().update_breaker("modal", lambda b: taskq.Breaker(
        "modal", open_until=time.time() - 1, opens=1,
        window_start=time.time() - 60, updated_at=time.time() - 60))
    for _ in range(3):
        job, _tid = _export_task()
        store.update(job.id, media_store="r2")
    try:
        assert leader.dispatch_once()["render"] == 1
        assert _wait_for(lambda: ts().breaker("modal").opens == 0)
        assert leader.dispatch_once()["render"] == 2
        assert _wait_for(lambda: len(spawned) == 3)
        time.sleep(0.2)                         # (ten looks at each call)
        assert ts().counts("render") == (0, 3)  # all of them still at work
        assert asked == {spawned[0]: 1}
    finally:
        go.set()
    _settle(leader)
    assert {j.status for j in store.list_all()} == {"done"}


@pytest.mark.parametrize("env,limit", [
    ("", 2), ("CLEO_MODAL_RENDER_FN=render_r2", 2), ("MODAL_TOKEN_ID=t", 4),
    ("MODAL_TOKEN_ID=t CLEO_MODAL_RENDER_FN=render_burn_concat", 4),
    ("MODAL_TOKEN_ID=t CLEO_MODAL_RENDER_FN=render_r2", 40),
    ("MODAL_TOKEN_ID=t CLEO_MODAL_RENDER_FN=render_r2 CLEO_MAX_RENDER=6", 6),
    ("MODAL_TOKEN_ID=t CLEO_MODAL_RENDER_FN=render_r2 CLEO_MAX_RENDER=6 "
     "CLEO_MAX_RUNNING_RENDER=70", 70)])
def test_how_many_exports_run_at_once(monkeypatch, env, limit):
    """40 where Modal reads and writes their files itself: this box only
    waits for it. As ever where they pass through this box."""
    monkeypatch.delenv("CLEO_MODAL_RENDER_FN", raising=False)
    for pair in env.split():
        monkeypatch.setenv(*pair.split("="))
    assert taskq.running_limit("render") == limit


def test_forty_exports_go_to_modal_together(leader, monkeypatch,
                                            exports_on_modal):
    monkeypatch.setenv("CLEO_MODAL_RENDER_FN", "render_r2")
    handed = []
    leader._executors["render"] = types.SimpleNamespace(
        spawn=handed.append, shutdown=lambda grace_s: 0)
    ids = [_export_task()[1] for _ in range(45)]
    assert leader.dispatch_once()["render"] == 40
    assert leader.dispatch_once()["render"] == 0
    assert [t.id for t in handed] == ids[:40]
    assert ts().counts("render") == (5, 40)


def test_the_post_texts_of_many_exports_are_written_together():
    """40 exports at once, each waits 75 s at most for its post text: with 4
    writers the last ones went without."""
    together = threading.Barrier(16)
    done = [worker._SOCIAL_POOL.submit(together.wait, 10) for _ in range(16)]
    assert sorted(f.result(15) for f in done) == list(range(16))


def test_an_analysis_made_here_does_not_ask_modal(leader, analysis,
                                                  monkeypatch,
                                                  exports_on_modal):
    """The open time is over: the first call to Modal finds out whether it
    is back. An analysis on this box says nothing about that, however long
    it takes, so the export goes at once."""
    monkeypatch.setattr(pipeline, "render_to_keys", _ok_render)
    analysis["gate"] = threading.Event()
    ts().update_breaker("modal", lambda b: taskq.Breaker(
        "modal", open_until=time.time() - 1, opens=1,
        window_start=time.time() - 60, updated_at=time.time() - 60))
    _upload_job()
    job = _review_job()
    ts().enqueue(job.id, "render", {"v": V, "gen": 1},
                 job_change=dict(status="processing", message="queued"))
    assert leader.dispatch_once() == {"ingest": 1, "render": 1}
    analysis["gate"].set()
    _settle(leader)


def test_llm_classification():
    assert llm.classify_error(RateLimitError("x", SPEND)) == llm.SPEND_LIMIT
    assert llm.classify_error(RateLimitError("slow down", {})) == \
        llm.UNAVAILABLE
    err = RuntimeError("billing")
    err.status_code = 402
    assert llm.classify_error(err) == llm.SPEND_LIMIT
    # A 400 like any bad request: the limit set in the Console, a
    # workspace's, an empty balance. (Taken for one, every step was left
    # out without a word.)
    for said, kind in (
            ("You have reached your specified API usage limits: you will "
             "regain access on 2027-01-01 at 00:00 UTC.", llm.SPEND_LIMIT),
            ("You have reached your specified workspace API usage limits.",
             llm.SPEND_LIMIT),
            ("Your credit balance is too low to access the Anthropic API. "
             "Please go to Plans & Billing to upgrade or purchase credits.",
             llm.SPEND_LIMIT),
            ("max_tokens: 0 is not a valid value", llm.OTHER)):
        err = RuntimeError(f"Error code: 400 - {said}")
        err.status_code = 400
        err.body = {"type": "error", "error": {
            "type": "invalid_request_error", "message": said}}
        assert llm.classify_error(err) == kind, said
    assert llm.classify_error(ValueError("bad json")) == llm.OTHER
    # The key: deleted / revoked (401), no access (403).
    assert llm.classify_error(AuthenticationError()) == llm.AUTH
    assert llm.classify_error(PermissionDeniedError()) == llm.AUTH
    err = RuntimeError("forbidden")
    err.status_code = 403
    assert llm.classify_error(err) == llm.AUTH
    err = RuntimeError("x")
    err.body = {"type": "error", "error": {"type": "authentication_error"}}
    assert llm.classify_error(err) == llm.AUTH


class AuthenticationError(Exception):
    """Same class name as anthropic.AuthenticationError (a deleted key)."""
    status_code = 401
    body = {"type": "error", "error": {"type": "authentication_error",
                                       "message": "invalid x-api-key"}}


class PermissionDeniedError(Exception):
    status_code = 403


def test_a_rejected_key_is_an_error_and_a_warning(leader, client,
                                                  monkeypatch, caplog):
    """A deleted or revoked ANTHROPIC_API_KEY (401): before, the export
    came without post text and nothing said why. Now an ERROR line per
    refused call (never the key) and processing_warnings on the job."""
    import logging
    caplog.set_level(logging.ERROR, logger="backend.llm")
    calls = []

    class Messages:
        def create(self, **kw):
            calls.append(kw)
            raise AuthenticationError("invalid x-api-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-secret")
    monkeypatch.setattr(llm, "_client", lambda: types.SimpleNamespace(
        messages=Messages()))
    monkeypatch.setattr(pipeline, "render_to_keys", _ok_render)
    job = _review_job(subtitles=[{"text": "hello there", "start": 0.0,
                                  "end": 4.0}])
    r = client.post(f"/jobs/{job.id}/render",
                    json={"subtitles": [{"text": "hello there"}]})
    assert r.status_code == 200, r.text
    _settle(leader)
    got = store.get(job.id)
    assert got.status == "done" and calls
    assert "llm_skipped:caption" in got.processing_warnings
    lines = [r.getMessage() for r in caplog.records]
    assert any(line.startswith("[llm] ANTHROPIC KEY REJECTED in caption: "
                               "AuthenticationError (401)") for line in lines)
    assert not any("sk-ant-test-secret" in line for line in lines)


def test_llm_without_observer_is_unchanged(spend_limited):
    """The WP1 path: no observer — the same soft skip as before."""
    assert llm.cleanup_transcript([{"id": 0, "text": "x"}]) == {}
    assert len(spend_limited) == 1


# ── deploy skew, progress, finalizer idempotency ─────────────────────


def test_protocol_mismatch_is_retried_and_passes_after_deploy(
        leader, analysis, monkeypatch):
    job, tid = _upload_job()
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    out = worker.run("ingest", tid, job.id, 1, V + 1)
    assert out == {"failed": taskq.PROTOCOL_MISMATCH}
    leader.finalize_once()
    assert ts().get(tid).state == "queued"
    # "Deploy": the worker now speaks V + 1.
    monkeypatch.setattr(worker, "WORKER_PROTOCOL", V + 1)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    assert worker.run("ingest", tid, job.id, 2, V + 1) == {"committed": True}
    assert store.get(job.id).status == "awaiting_review"


def test_schema_behind_is_retried(leader, analysis, monkeypatch):
    job, tid = _upload_job()
    monkeypatch.setattr(type(ts()), "schema_version", lambda self: 4)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    assert worker.run("ingest", tid, job.id, 1, V) == {
        "failed": taskq.SCHEMA_BEHIND}
    monkeypatch.undo()
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    monkeypatch.setenv("CLEO_TASK_RETRY_BACKOFF_S", "0,0,0")
    monkeypatch.setattr(M, "analyze_only", lambda **kw: analysis_result(
        kw["output_dir"], 30.0))
    _settle(leader)
    assert store.get(job.id).status == "awaiting_review"


def test_late_progress_never_overwrites_a_result():
    job = store.create(None, {})
    store.update(job.id, status="processing")
    p = worker.ProgressWriter(job.id, interval=0.2)
    p("working", 50.0)
    p("still working", 60.0)                 # pending, flushed by a timer
    store.update(job.id, status="awaiting_review", message="Review subtitles",
                 progress=100.0)
    time.sleep(0.35)
    got = store.get(job.id)
    assert (got.status, got.message, got.progress) == (
        "awaiting_review", "Review subtitles", 100.0)
    p.close()


def test_progress_never_steps_back_within_an_attempt(monkeypatch):
    """The analysis' steps report up to 90, then its cleanup 85
    (backend/pipeline.py): what the writer stores never goes down, also
    when the lower tick replaced a higher one still waiting to be
    written. A message alone writes no progress."""
    job = store.create(None, {})
    store.update(job.id, status="processing")
    writes = []
    real = store.patch_status
    monkeypatch.setattr(store, "patch_status",
                        lambda *a, **k: writes.append(k) or real(*a, **k))
    p = worker.ProgressWriter(job.id, interval=0)
    for pct in (26.0, 42.0, 58.0, 74.0, 90.0):
        p("…", pct)
    p(errors.stage_message("analyze.cleanup"), 85.0)
    got = store.get(job.id)
    assert (got.stage, got.progress) == ("analyze.cleanup", 90.0)
    p("a finer note", -1)
    assert writes[-1] == {"message": "a finer note"}
    p(errors.stage_message("analyze.cuts"), 95.0)
    assert [w["progress"] for w in writes if "progress" in w] == [
        26.0, 42.0, 58.0, 74.0, 90.0, 90.0, 95.0]
    p.close()
    # Coalesced: 90 waiting, then 85 in its place — written as 90.
    job2 = store.create(None, {})
    store.update(job2.id, status="processing")
    writes.clear()
    q = worker.ProgressWriter(job2.id, interval=0.3)
    q("the last pass", 74.0)
    q("mapping", 90.0)
    q(errors.stage_message("analyze.cleanup"), 85.0)
    assert _wait_for(lambda: len(writes) == 2)
    assert (writes[1]["stage"], writes[1]["progress"]) == ("analyze.cleanup",
                                                           90.0)
    q.close()


def test_the_job_progress_never_steps_back_while_it_is_analysed(
        leader, monkeypatch):
    """Through the queue's worker (production's path): the steps' 90,
    then the cleanup's 85, a pass counting from its own start — the job's
    progress, as a page opened fresh reads it, only goes up until the
    review."""
    monkeypatch.setenv("CLEO_PROGRESS_INTERVAL_S", "0")

    def analyze(input_path, output_dir, settings, progress_cb, **kw):
        progress_cb(errors.stage_message("analyze.transcribe"), 10)
        for pct in (26, 42, 58, 74, 90):
            progress_cb("…", pct)
        progress_cb(errors.stage_message("analyze.cleanup"), 85)
        progress_cb("a finer note", -1)
        progress_cb("Transcribing (12%)…", 10.8)
        progress_cb(errors.stage_message("analyze.cuts"), 95)
        return analysis_result(output_dir, 30.0)
    monkeypatch.setattr(M, "analyze_only", analyze)
    seen: list[tuple[str | None, float]] = []
    real = store.patch_status

    def patch(job_id, expect, **fields):
        if "progress" in fields:
            seen.append((fields.get("stage"), fields["progress"]))
        return real(job_id, expect, **fields)
    monkeypatch.setattr(store, "patch_status", patch)
    job, _tid = _upload_job()
    _settle(leader)
    got = store.get(job.id)
    assert (got.status, got.progress) == ("awaiting_review", 100.0)
    progress = [pct for _, pct in seen]
    assert progress == sorted(progress), seen
    assert ("analyze.cleanup", 90) in seen and progress[-1] >= 95


def test_progress_is_merged_into_the_row():
    job = store.create(None, {}, owner_id="u", filename="a.mp4")
    store.update(job.id, status="processing", subtitles=[{"text": "keep"}])
    assert store.patch_status(job.id, ("processing",), message="Halfway",
                              progress=50.0)
    got = store.get(job.id)
    assert (got.message, got.progress, got.filename) == ("Halfway", 50.0,
                                                         "a.mp4")
    assert got.subtitles == [{"text": "keep"}]
    store.update(job.id, status="done")
    assert not store.patch_status(job.id, ("processing",), message="late")


def test_finalizer_crash_between_side_effects_refunds_once(leader,
                                                           auth_on,
                                                           monkeypatch):
    job, tid = _upload_job(owner="user_a", seconds=40)
    ts().claim_for_dispatch("ingest", 1, "L", 300, "local")
    ts().worker_claim(tid, 1, "w", 180)
    ts().report_failure(tid, 1, taskq.INFRA, "boom", False,
                        {"refund": True, "infra": True, "message": "boom",
                         "error": "boom"})
    real = ts().mark_finalized
    fails = {"n": 1}

    def flaky(task_id, event=None):
        if fails["n"]:
            fails["n"] -= 1
            raise RuntimeError("crash after the side effects")
        return real(task_id, event=event)
    monkeypatch.setattr(ts(), "mark_finalized", flaky)
    assert leader.finalize_once() == 0
    assert leader.finalize_once() == 1
    assert leader.finalize_once() == 0
    rows = accounts._read("SELECT * FROM usage WHERE job_id = ?", (job.id,))
    assert len(rows) == 1 and rows[0]["refunded"]
    assert [e["kind"] for e in _events()] == ["analysis_failed"]
    assert store.get(job.id).refunded is True


def test_finalizer_success_true_up_once(leader, analysis, auth_on,
                                        monkeypatch):
    job, _tid = _upload_job(owner="user_a", seconds=10)
    analysis["plan"] = [lambda d: analysis_result(d, 100.0)]
    real = ts().mark_finalized
    fails = {"n": 1}

    def flaky(task_id, event=None):
        if fails["n"]:
            fails["n"] -= 1
            raise RuntimeError("crash")
        return real(task_id, event=event)
    monkeypatch.setattr(ts(), "mark_finalized", flaky)
    _settle(leader)
    usage = accounts.get_usage(job.id)
    assert usage["seconds_billed"] == 100 and usage["seconds_actual"] == 100
    assert len(_events("analysis_done")) == 1


# ── leaders and dispatchers ──────────────────────────────────────────


def test_two_leaders_in_one_process_elect_one():
    a = task_leader.Leader(M._QueueOps(periodic=False),
                           lock=task_leader._ProcessLock())
    b = task_leader.Leader(M._QueueOps(periodic=False),
                           lock=task_leader._ProcessLock())
    a.start()
    try:
        assert a.wait_leading(5)
        b.start()
        time.sleep(0.3)
        assert not b.leading
        a.stop()
        assert b.wait_leading(10)
    finally:
        a.stop()
        b.stop()


class Lead:
    """A leader's lock whose connection can be cut."""

    def __init__(self):
        self.free, self.cut, self.wake = True, False, threading.Event()

    def try_acquire(self):
        return self.free

    def wait(self, timeout):
        self.wake.wait(timeout)
        if self.cut:
            self.cut = False
            raise OSError("connection lost")
        return []

    def release(self):
        self.wake.set()


def _maintenance(jobs_):
    """The leader's periodic work: `jobs_` {name: fn}, all due at once,
    then every tenth of a second; "contracts" as main.py has it."""
    ops = M._QueueOps(periodic=False)
    real = {p.name: p for p in M._QueueOps().periodic()}
    ops.periodic = lambda: [dataclasses.replace(
        real[name], fn=fn, period_s=0.1, first_s=0.0)
        for name, fn in jobs_.items()]
    return ops


def test_the_contracts_dont_wait_for_the_nightly_backup():
    """The hourly sweep and the backup take minutes with many projects.
    Order mails, cancellations and refunds go every minute all the same;
    a round that fails is no end of it."""
    busy, go, rounds = threading.Event(), threading.Event(), []

    def sweep():
        busy.set()
        assert go.wait(30)

    def contracts():
        rounds.append(threading.current_thread().name)
        if len(rounds) == 1:
            raise RuntimeError("a bug")
    after = []
    ld = task_leader.Leader(_maintenance({
        "retention": sweep, "media GC": lambda: after.append(1),
        "contracts": contracts}), lock=Lead()).start()
    try:
        assert busy.wait(10)
        assert _wait_for(lambda: len(rounds) >= 3)
        assert after == []              # the others one after the other
        go.set()
        assert _wait_for(lambda: after)
    finally:
        go.set()
        ld.stop()
    assert not any(t.is_alive() for t in ld._threads)
    assert len(set(rounds)) == 1


def test_who_lost_the_lead_starts_no_maintenance(monkeypatch):
    """Neither the contracts nor what comes after the job that ran when it
    was lost: another process does them now. Leading again, all go on."""
    monkeypatch.setattr(task_leader, "ELECTION_RETRY_S", 0.2)
    busy, go = threading.Event(), threading.Event()
    ran = {"media GC": 0, "contracts": 0}

    def sweep():
        busy.set()
        assert go.wait(30)

    def count(name):
        return lambda: ran.__setitem__(name, ran[name] + 1)
    lock = Lead()
    ld = task_leader.Leader(_maintenance({
        "retention": sweep, "media GC": count("media GC"),
        "contracts": count("contracts")}), lock=lock).start()
    try:
        assert busy.wait(10) and _wait_for(lambda: ran["contracts"])
        lock.free, lock.cut = False, True
        lock.wake.set()
        assert _wait_for(lambda: not ld.leading)
        time.sleep(0.2)                 # a round that had begun ends
        before = dict(ran)
        go.set()
        time.sleep(2.3)
        assert ran == before == {"media GC": 0,
                                 "contracts": before["contracts"]}
        lock.free = True
        assert _wait_for(lambda: ran["media GC"]
                         and ran["contracts"] > before["contracts"])
    finally:
        go.set()
        ld.stop()


@pytest.fixture
def pg_tasks_db(pg_server):
    from backend import pg
    url = pg_server.fresh()
    database = pg.Database(url, max_size=6)
    database.apply_schema()
    yield url, pg.PgJobStore(database)
    database.close()


def test_postgres_two_dispatchers_claim_each_task_once(pg_tasks_db):
    _url, st = pg_tasks_db
    tasks = st.tasks
    for _ in range(100):
        job = st.create(None, {})
        tasks.enqueue(job.id, "ingest", {"v": V})
    claimed: dict[str, list[int]] = {"a": [], "b": []}

    def claimer(name):
        while True:
            rows = tasks.claim_for_dispatch("ingest", 3, name, 300, "local")
            if not rows:
                if not tasks.counts("ingest")[0]:
                    return
                continue
            claimed[name] += [t.id for t in rows]
    threads = [threading.Thread(target=claimer, args=(n,)) for n in "ab"]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    everything = claimed["a"] + claimed["b"]
    assert len(everything) == 100 and len(set(everything)) == 100
    assert claimed["a"] and claimed["b"]


def test_postgres_leader_election_and_takeover(pg_tasks_db):
    from backend import pg_tasks
    url, _st = pg_tasks_db
    a, b = pg_tasks.LeaderLock(url), pg_tasks.LeaderLock(url)
    try:
        assert a.try_acquire() is True
        assert b.try_acquire() is False
        assert a.alive()
        # The leader's connection dies: the other one takes over.
        a.conn.close()
        assert not a.alive()
        t0 = time.monotonic()
        while not b.try_acquire():
            assert time.monotonic() - t0 < 10
            time.sleep(0.2)
        # NOTIFY from an enqueue reaches the new leader.
        from backend import pg
        database = pg.Database(url, max_size=2)
        try:
            st = pg.PgJobStore(database)
            job = st.create(None, {})
            st.tasks.enqueue(job.id, "render", {"v": V})
        finally:
            database.close()
        assert b.wait(2.0) == ["render"]
    finally:
        a.release()
        b.release()


def test_postgres_patch_status_merges(pg_tasks_db):
    _url, st = pg_tasks_db
    job = st.create(None, {}, owner_id="u")
    st.update(job.id, status="processing", subtitles=[{"text": "keep"}])
    assert st.patch_status(job.id, ("processing",), message="x",
                           progress=5.0)
    got = st.get(job.id)
    assert (got.message, got.progress, got.subtitles) == (
        "x", 5.0, [{"text": "keep"}])
    st.update(job.id, status="error")
    assert not st.patch_status(job.id, ("processing",), message="late")


def test_a_full_disk_mid_analysis_is_storage_full_and_refunded(
        leader, analysis, auth_on, monkeypatch):
    """The disk guard in the worker: under CLEO_MIN_FREE_GB mid-analysis
    the attempt stops like a real ENOSPC (infra: retried, then dead with
    server_storage_full and one refund). Dispatch itself still sees room
    (local_room): the disk only fills while an analysis runs."""
    monkeypatch.setenv("CLEO_DISK_GUARD_S", "0.02")
    monkeypatch.setattr(M, "_MIN_FREE_BYTES", 1e9)
    monkeypatch.setenv("CLEO_MIN_FREE_GB", "1")
    state = {"low": False}
    real = M.shutil.disk_usage

    def usage(path):
        u = real(path)
        free = int(0.3e9) if state["low"] else int(50e9)
        return u._replace(total=int(100e9), free=free,
                          used=int(100e9) - free)
    monkeypatch.setattr(M.shutil, "disk_usage", usage)
    stopped = []

    def analyze(input_path, output_dir, settings, progress_cb, **kw):
        state["low"] = True
        try:
            end = time.monotonic() + 10
            while time.monotonic() < end:
                progress_cb("Analyzing audio…", 20)   # raises once tripped
                time.sleep(0.01)
            raise AssertionError("the guard never stopped the analysis")
        except worker.DiskGuardTripped:
            stopped.append(output_dir)
            raise
        finally:
            state["low"] = False
    monkeypatch.setattr(M, "analyze_only", analyze)
    job, tid = _upload_job(owner="user_a", seconds=40)
    _settle(leader)
    t = ts().get(tid)
    assert (t.state, t.attempts) == ("dead", t.max_attempts)
    assert len(stopped) == t.max_attempts
    got = store.get(job.id)
    assert got.status == "error" and got.refunded is True
    assert got.error_code == "server_storage_full", got.error
    assert accounts.get_usage(job.id)["refunded"]
    # The event names the queue's outcome (infra, retried to the end).
    [ev] = _events("analysis_failed")
    assert ev["data"]["code"] == "attempts_exhausted"
