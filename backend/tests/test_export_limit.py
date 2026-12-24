"""A video can be exported three times (the owner's rule, Dec 2026;
backend/exports.py, main.py _ExportRules, backend/access.py
exports_limited).

After CLEO_EXPORTS_PER_VIDEO (3) exports that ended with a finished video
none starts any more, whatever the minutes say, and the project can't be
opened again: 409 export_limit, before anything starts or is written. The
instant export counts, one that failed, was cancelled or interrupted
doesn't, and no export ever costs minutes. The rule holds for the
accounts whose uploads are metered, but not for the owner; it refuses
where uploads are refused, and in shadow is recorded.

Through the HTTP API with test auth (`X-Test-User`), a faked
pipeline.render_to_keys around the real render paths: the WP1 thread, or
the task queue's worker with CLEO_TEST_QUEUE=1 — on the suite's database
(SQLite, or Postgres with CLEO_TEST_DB=postgres: parallel requests on
connections of their own). Placeholder addresses only."""
from __future__ import annotations

import dataclasses
import threading
import time
import uuid

import pytest

import backend.main as M
from backend import access, accounts, auth, exports, jobs, taskq
from backend import leader as task_leader
from backend.auth import User
from backend.db import ts
from backend.jobs import store
from conftest import OWNER_EMAIL, TEST_QUEUE
from test_ux11_exports import (  # noqa: F401  (fixtures)
    V2_BODY, _env, _export, _reopen, _review_job, _settled, _spec_done,
    _wait_for, render, spec_on)

PERSON = "person@example.com"
# What the videos here render: 41 s of an upload of 120 s.
CUT = [(0.0, 20.0), (40.0, 61.0)]
GRANT_S = 300 * 60      # a beta grant's month
# The refusal's body: the usual envelope.
REFUSED = {"detail": "export_limit", "limit": 3, "code": "export_limit",
           "params": {"limit": 3}}
# What these answers don't say any more: exports cost nothing.
GONE = {"fair_use", "free_renders_left", "next_render_cost_seconds",
        "cost_seconds"}


def who(user: str = "user_a", address: str | None = PERSON,
        plan: str | None = None) -> dict[str, str]:
    """Test auth's sign-in: `address` as the verified primary address."""
    return {"X-Test-User": user + (f";plan={plan}" if plan else "")
            + (f";email={address}" if address else "")}


@pytest.fixture(autouse=True)
def _accounts_on(monkeypatch):
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")


def _used(user: str, seconds: float, grant: str | None = None,
          job_id: str | None = None, ago: float = 0.0) -> None:
    """A ledger row of before: `seconds` of the plan's minutes, or of beta
    grant `grant`'s."""
    row = (job_id or f"before-{uuid.uuid4().hex}", user, float(seconds),
           ts(time.time() - ago), float(seconds) if grant else 0.0, grant)
    accounts._tx(lambda conn: conn.execute(
        "INSERT INTO usage (job_id, user_id, seconds_billed, created_at, "
        "beta_seconds, grant_id) VALUES (?, ?, ?, ?, ?, ?)", row))


@pytest.fixture
def left(beta_add):
    """left(beta=, plan=, user=, address=): the account with exactly so
    many seconds left on a beta grant and / or a starter plan (None:
    without one). Returns its request headers."""
    def _left(beta: float | None = None, plan: float | None = None,
              user: str = "user_a", address: str = PERSON) -> dict[str, str]:
        accounts.set_identity(user, address, True)
        if beta is not None:
            row = beta_add(address, activated_at=time.time() - 60,
                           user_id=user)
            _used(user, GRANT_S - beta, row["grant_id"])
        if plan is not None:
            _used(user, accounts.limit_seconds("starter") - plan)
        return who(user, address, "starter" if plan is not None else None)
    return _left


def _video(done: int = 0, owner: str | None = "user_a", **fields):
    """A video in review (CUT) that was exported `done` times; its upload
    was charged in an earlier month."""
    job = _review_job(owner=owner, **{
        "duration": 120.0, "segments": list(CUT), "renders_ok": done,
        "analysis_segments_hash": exports.segments_hash(CUT), **fields})
    if owner is not None:
        _used(owner, 120, job_id=job.id, ago=40 * 86400)
    return job


def _post(client, job_id: str, h: dict | None = None, /, **body):
    return client.post(f"/jobs/{job_id}/render", headers=h or {},
                       json={**V2_BODY, **body})


def _job(client, job_id: str, h: dict | None = None) -> dict:
    r = client.get(f"/jobs/{job_id}", headers=h or {})
    assert r.status_code == 200, r.text
    return r.json()


def _said(body: dict) -> tuple:
    """(exports_limit, exports_left) of an answer — without a word of
    what it said before."""
    assert not GONE & set(body)
    return body["exports_limit"], body["exports_left"]


def _look(client, job_id: str, h: dict | None = None) -> tuple:
    return _said(_job(client, job_id, h))


def _ledger() -> list[tuple]:
    return sorted((r["job_id"], r["seconds_billed"], bool(r["refunded"]))
                  for r in accounts._read(
                      "SELECT job_id, seconds_billed, refunded FROM usage"))


def _shadow_events() -> list[tuple]:
    return [(e["data"]["action"], e["data"]["code"], e["data"]["status"])
            for e in store.events(0, kinds=("access_shadow",))]


def _stored(job_id: str):
    """The job as stored, but for its costs: an export books them once its
    video is saved, so the last one's may still be on their way."""
    return dataclasses.replace(store.get(job_id), costs={})


def _refused(client, render, job_id: str, h: dict, /, **body) -> None:
    """POST /render answers export_limit, and nothing of an export
    started or was written: no generation, no request time for the daily
    cap, no task, no render, nothing in the ledger."""
    before, ledger, calls = _stored(job_id), _ledger(), len(render.calls)
    tasks = [t.id for t in store.tasks.for_job(job_id)]
    r = _post(client, job_id, h, **body)
    assert (r.status_code, r.json()) == (409, REFUSED)
    assert _stored(job_id) == before and before.status == "awaiting_review"
    assert [t.id for t in store.tasks.for_job(job_id)] == tasks
    assert len(render.calls) == calls and job_id not in M._active_jobs
    assert _ledger() == ledger


def _closed(client, job_id: str, h: dict) -> None:
    """POST /reopen answers the same, and the project stays finished."""
    before = _stored(job_id)
    r = client.post(f"/jobs/{job_id}/reopen", headers=h)
    assert (r.status_code, r.json()) == (409, REFUSED)
    assert _stored(job_id) == before and before.status == "done"


# ── three exports, and no fourth ─────────────────────────────────────


@pytest.mark.parametrize("have", [
    dict(beta=0), dict(plan=0), dict(beta=0, plan=0),
    dict(beta=9000), dict(plan=5000), dict(beta=4000, plan=5000)],
    ids=["beta, no minutes", "plan, no minutes", "both, no minutes",
         "beta", "plan", "both"])
def test_three_exports_whatever_the_minutes_say(client, render, gate, left,
                                                have):
    """The first three run with no minutes left, the fourth doesn't with
    plenty; none of them is in the ledger."""
    gate("on")
    h = left(**have)
    job = _video()
    ledger = _ledger()
    assert _look(client, job.id, h) == (3, 3)
    for n in (1, 2, 3):
        render.gate = threading.Event()
        r = _post(client, job.id, h)
        assert r.status_code == 200, r.text
        # Not one less before it is a finished video.
        assert (_said(r.json()), r.json()["gen"], r.json()["instant"]) == (
            (3, 4 - n), n, False)
        assert _look(client, job.id, h) == (3, 4 - n)
        render.gate.set()
        assert _settled(job.id, "done")
        assert _look(client, job.id, h) == (3, 3 - n)
        assert store.get(job.id).renders_ok == n
        if n < 3:
            assert _said(_reopen(client, job.id, headers=h)) == (3, 3 - n)
    _closed(client, job.id, h)
    # Open all the same (it was when its last one ended): no fourth.
    store.update(job.id, status="awaiting_review")
    _refused(client, render, job.id, h)
    assert _look(client, job.id, h) == (3, 0)
    assert len(render.calls) == 3 and _ledger() == ledger
    minutes = client.get("/me", headers=h).json()["minutes"]
    assert minutes["remaining_seconds"] == sum(have.values())


def test_the_refusals_are_the_same_for_every_export(client, render, gate,
                                                    left):
    """The Vorschau's export without the editor, the old editor's or a
    script's without the client's marker, any quality, a request that is
    no export at all: with none left there is one answer."""
    gate("on")
    h = left(beta=1000)
    job = _video(3)
    for body in ({"subtitles": None, "source": "stored"}, {"client": None},
                 {"quality": "720"}, {"disabled_cuts": ["x"]},
                 {"subtitles": "no list"}):
        _refused(client, render, job.id, h, **body)
    # Needs the editor (422) — but nobody opens it for nothing.
    store.update(job.id, edited_phrases=[])
    _refused(client, render, job.id, h, subtitles=None, source="stored")
    store.update(job.id, renders_ok=2)
    r = _post(client, job.id, h, subtitles=None, source="stored")
    assert (r.status_code, r.json()["code"]) == (422, "needs_editor")


def test_an_open_project_can_still_be_edited(client, render, gate, left):
    """With none left only the export is refused: the timeline, the
    sentences, the title can be saved."""
    gate("on")
    h = left(beta=0)
    job = _video(3)
    assert _said(client.post(f"/jobs/{job.id}/reopen", headers=h).json()) == (
        3, 0)                               # open: as it is
    r = client.post(f"/jobs/{job.id}/edit-segments", headers=h, json={
        "segments": [{"start": 0, "end": 4}], "base_rev": 0, "rev": 1})
    assert r.status_code == 200, r.text
    r = client.post(f"/jobs/{job.id}/phrases", headers=h, json={
        "phrases": [{"start": 0, "end": 1, "text": "Hi"}], "rev": 1})
    assert r.status_code == 200, r.text
    r = client.patch(f"/jobs/{job.id}", headers=h, json={"title": "x"})
    assert r.status_code == 200, r.text
    cur = store.get(job.id)
    assert (cur.segments, cur.title, len(cur.edited_phrases)) == (
        [(0.0, 4.0)], "x", 1)
    M._settle_preview_builds(15)        # (there is no video to build it from)
    _refused(client, render, job.id, h)


# ── who, and in which mode ───────────────────────────────────────────


def _exports_on(client, job_id: str, h: dict, said: tuple) -> None:
    """The next export runs and the project opens again; both and GET
    /jobs/{id} say `said`, before and after."""
    assert _look(client, job_id, h) == said
    assert _said(_export(client, job_id, headers=h))[0] == said[0]
    assert _look(client, job_id, h) == said
    assert _said(_reopen(client, job_id, headers=h)) == said


def test_the_gate_off_has_no_limit(client, render, gate, left):
    """Accounts on, the gate and billing off: no upload is metered."""
    gate("off")
    h = left(beta=0)
    job = _video(9)
    _exports_on(client, job.id, h, (None, None))
    assert _shadow_events() == []


def test_in_shadow_nobody_is_refused(client, render, gate, left):
    """The numbers are there, the export runs; what "on" would refuse is
    an access_shadow event, as for an upload."""
    gate("shadow")
    h = left(beta=0)
    job = _video(2)
    assert _look(client, job.id, h) == (3, 1)
    _export(client, job.id, headers=h)
    assert _shadow_events() == []
    _reopen(client, job.id, headers=h)
    assert _shadow_events() == [("reopen", "export_limit", 409)]
    assert _said(_export(client, job.id, headers=h)) == (3, 0)
    assert _shadow_events() == [("reopen", "export_limit", 409),
                                ("render", "export_limit", 409)]
    assert (_look(client, job.id, h), store.get(job.id).renders_ok) == (
        (3, 0), 4)


def test_in_shadow_without_access_only_the_gate_is_recorded(client, render,
                                                            gate):
    """"On" would have refused such a caller before."""
    gate("shadow")
    h = who("user_n", "nobody@example.com")
    job = _video(7, owner="user_n")
    _export(client, job.id, headers=h)
    assert _shadow_events() == [("render", "no_access", 403)]


def test_billing_on_without_enforcement_only_counts(client, render,
                                                    billing_on, left):
    h = left(plan=0)
    job = _video(3)
    _exports_on(client, job.id, h, (3, 0))
    assert _shadow_events() == []


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_billing_enforced_refuses_whatever_the_gate(client, render, enforce,
                                                    gate, left, mode):
    gate(mode)
    h = left(plan=1000)
    job = _video(2)
    _export(client, job.id, headers=h)
    _closed(client, job.id, h)
    store.update(job.id, status="awaiting_review")
    _refused(client, render, job.id, h)
    assert _shadow_events() == []


def test_a_plan_that_ended_keeps_its_exports_without_the_gate(
        client, render, enforce, gate):
    """Only billing enforced: a video whose plan is over can still be
    exported — three times, like any other."""
    gate("off")
    h = who(plan="none")
    job = _video(2)
    _export(client, job.id, headers=h)
    _closed(client, job.id, h)


@pytest.mark.parametrize("mode", ["shadow", "on", "billing"])
def test_the_owner_has_no_limit(client, render, gate, owner_email, request,
                                mode):
    """From the first request on: nobody has looked this account up yet
    (no GET /me before)."""
    gate(mode if mode != "billing" else "off")
    if mode == "billing":
        request.getfixturevalue("enforce")
    h = who("user_o", OWNER_EMAIL)
    job = _video(9, owner="user_o")
    _exports_on(client, job.id, h, (None, None))
    assert _shadow_events() == []


def test_the_owners_first_request_may_be_the_export(client, render, gate,
                                                    owner_email):
    gate("on")
    h = who("user_o", OWNER_EMAIL)
    job = _video(9, owner="user_o")
    assert _said(_export(client, job.id, headers=h)) == (None, None)


def test_the_service_user_has_no_limit(client, render, gate, left,
                                       monkeypatch):
    """The admin token on a customer's video: no limit for it — and what
    it exports is one of the customer's, a finished video like any. (How
    the owner helps out: OPERATIONS.md, export_limit.)"""
    gate("on")
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    h, admin = left(beta=0), {"X-Admin-Token": "s3cret"}
    job = _video(2)
    _exports_on(client, job.id, admin, (None, None))
    assert _look(client, job.id, h) == (3, 0)
    _refused(client, render, job.id, h)
    r = client.post(f"/jobs/{job.id}/render", headers=admin,
                    json={"client": "v2", "source": "stored"})
    assert r.status_code == 200 and _settled(job.id, "done")
    _closed(client, job.id, h)
    _reopen(client, job.id, headers=admin)
    assert _look(client, job.id, h) == (3, 0)


def test_whose_exports_have_the_limit(gate, owner_email, request):
    """access.exports_limited: everyone whose uploads are metered but the
    owner."""
    accounts.set_identity("user_o", OWNER_EMAIL, True)
    accounts.set_identity("user_p", PERSON, True)

    def limited():
        return [access.exports_limited(u) for u in (
            None, auth.SERVICE_USER, User(id="user_o"), User(id="user_p"))]
    assert limited() == [False] * 4
    for mode in ("shadow", "on"):
        gate(mode)
        assert limited() == [False, False, False, True]
    gate("off")
    request.getfixturevalue("billing_on")
    assert limited() == [False, False, False, True]


def test_polling_doesnt_ask_clerk_every_time(client, gate, owner_email,
                                             fake_clerk):
    """GET /jobs/{id} runs every second or two: an account is looked up
    once, also one Clerk has no address of."""
    gate("on")
    fake_clerk.set("user_a", PERSON)
    for user in ("user_a", "user_x"):
        job = _video(1, owner=user)
        h = who(user, address=None)
        assert [_look(client, job.id, h) for _ in range(4)] == [(3, 2)] * 4
        assert fake_clerk.calls.count(user) == 1


# ── which exports count ──────────────────────────────────────────────


def test_a_failed_export_doesnt_count(client, render, gate, left):
    gate("on")
    h = left(beta=0)
    job = _video(2)
    render.fail = True
    for _ in range(3):
        _export(client, job.id, headers=h, status="awaiting_review")
        assert _look(client, job.id, h) == (3, 1)
    render.fail = False
    _export(client, job.id, headers=h)
    _closed(client, job.id, h)


@pytest.mark.parametrize("place", ["running", "waiting"])
def test_a_cancelled_export_makes_no_video(client, render, gate, left,
                                           monkeypatch, place):
    """Deleting the project is how an export is cancelled: whether it
    runs or waits in line, it ends without a video, and what its worker
    still reports is about nobody's project."""
    gate("on")
    h = left(beta=0)
    monkeypatch.setenv("CLEO_MAX_RENDER", "1")
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_USER", "0")
    render.gate = threading.Event()
    other = _video(2)
    if place == "waiting":
        assert _post(client, other.id, h).status_code == 200
        assert _wait_for(lambda: len(render.calls) == 1)
    job = _video()
    assert _post(client, job.id, h).status_code == 200
    if place == "running":
        assert _wait_for(lambda: len(render.calls) == 1)
    ledger = _ledger()
    assert client.delete(f"/jobs/{job.id}", headers=h).status_code == 200
    render.gate.set()
    if place == "waiting":
        assert _settled(other.id, "done")
    assert _wait_for(lambda: job.id not in M._active_jobs)
    assert store.get(job.id) is None and _ledger() == ledger
    assert [e["job_id"] for e in store.events(0, ["render_done"])] == (
        [other.id] if place == "waiting" else [])
    # Its other videos have what they had.
    assert _look(client, other.id, h) == (3, 0 if place == "waiting" else 1)


def _boot(job_id: str) -> None:
    store.update(job_id, updated_at=time.time() - M._ORPHAN_STALE_S - 1)
    assert M._mark_stuck() == 1


def _sweep(job_id: str) -> None:
    # (An export's thread books what it cost after the project says how it
    # ended: until then the job has a worker.)
    assert _wait_for(lambda: job_id not in M._INFLIGHT.job_ids())
    assert M._sweep_orphaned_jobs(
        now=time.time() + M._ORPHAN_STALE_S + 1) == 1


def _takeover(job_id: str) -> None:
    M._QueueOps(periodic=False).on_leadership()


@pytest.mark.no_task_leader
@pytest.mark.parametrize("settle", [_boot, _sweep, _takeover],
                         ids=["boot", "sweep", "takeover"])
def test_an_interrupted_export_doesnt_count(client, gate, left, settle):
    """A restart (the boot scan), a worker that vanished (the sweep), a
    new leader (its takeover): back in review with what was left."""
    gate("on")
    h = left(beta=0)
    job = _video(2, status="processing", render_gen=4)
    assert _look(client, job.id, h) == (3, 1)
    settle(job.id)
    cur = store.get(job.id)
    assert (cur.status, cur.error_code, cur.renders_ok) == (
        "awaiting_review", "render_failed", 2)
    assert _look(client, job.id, h) == (3, 1)


def test_the_instant_export_counts(client, render, spec_on, gate, left):
    """The finished speculative render of the untouched video: taken at
    once, and one of the three."""
    gate("on")
    h = left(beta=0)
    job = _video()
    assert M._maybe_speculate(job.id) and _spec_done(job.id)
    assert _look(client, job.id, h) == (3, 3)
    r = _post(client, job.id, h,
              subtitles=exports.analysis_units(store.get(job.id)))
    assert r.status_code == 200 and r.json()["instant"] is True
    assert (r.json()["status"], _said(r.json())) == ("done", (3, 2))
    assert store.get(job.id).renders_ok == 0 and len(render.calls) == 1
    for n in (1, 0):
        assert _said(_reopen(client, job.id, headers=h)) == (3, n + 1)
        assert _export(client, job.id, headers=h)["instant"] is False
        assert _look(client, job.id, h) == (3, n)
    _closed(client, job.id, h)


def test_the_instant_export_may_be_the_last_one(client, render, spec_on,
                                                gate, left, monkeypatch):
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", "1")
    gate("on")
    h = left(beta=0)
    job = _video()
    assert M._maybe_speculate(job.id) and _spec_done(job.id)
    units = exports.analysis_units(store.get(job.id))
    out = _post(client, job.id, h, subtitles=units).json()
    assert (out["instant"], _said(out)) == (True, (1, 0))
    r = client.post(f"/jobs/{job.id}/reopen", headers=h)
    assert (r.status_code, r.json()["params"]) == (409, {"limit": 1})


def test_a_project_taken_over_keeps_its_count(client, render, gate, left):
    """From before the accounts: what it was exported then counts now,
    the instant export too — also past the limit."""
    gate("on")
    h = left(beta=0)
    seen = {}
    for done, spec in ((2, None), (3, None), (17, None),
                       (2, {"gen": 1, "status": "promoted"}),
                       (2, {"gen": 1, "status": "stale"})):
        job = _video(done, owner=None, status="done", spec=spec)
        r = client.post("/me/claim", headers=h, json={"job_ids": [job.id]})
        assert r.status_code == 200, r.text
        assert store.get(job.id).owner_id == "user_a"
        seen[done, (spec or {}).get("status")] = _look(client, job.id, h)
        if seen[done, (spec or {}).get("status")][1]:
            assert _said(_reopen(client, job.id, headers=h)) == (3, 1)
        else:
            _closed(client, job.id, h)
    assert seen == {(2, None): (3, 1), (3, None): (3, 0), (17, None): (3, 0),
                    (2, "promoted"): (3, 0), (2, "stale"): (3, 1)}


def test_the_limit_can_change(client, render, gate, left, monkeypatch):
    """Read per request: raised, a video at its end goes on; lowered, one
    past it is refused; 0 switches the rule off, and only that."""
    gate("on")
    h = left(beta=0)
    job = _video(3)
    for value, said in (("5", (5, 2)), ("2", (2, 0)), ("0", (None, None)),
                        ("", (3, 0)), ("-1", (3, 0)), ("0.5", (3, 0)),
                        ("many", (3, 0))):
        monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", value)
        assert _look(client, job.id, h) == said, value
        assert client.get("/config").json()["exports_per_video"] == said[0]
        if said[1] == 0:
            r = _post(client, job.id, h)
            assert (r.status_code, r.json()["params"]) == (
                409, {"limit": said[0]})
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", "0")
    _exports_on(client, job.id, h, (None, None))
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", "5")
    _export(client, job.id, headers=h)
    r = client.post(f"/jobs/{job.id}/reopen", headers=h)
    assert (r.status_code, r.json()["params"]) == (409, {"limit": 5})


# ── two at once ──────────────────────────────────────────────────────


def _at_once(calls):
    """Run the calls in parallel threads, started together."""
    out: list = [None] * len(calls)
    barrier = threading.Barrier(len(calls))

    def one(i):
        barrier.wait()
        out[i] = calls[i]()
    threads = [threading.Thread(target=one, args=(i,))
               for i in range(len(calls))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return out


@pytest.fixture
def queue_on(monkeypatch):
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    monkeypatch.setenv("CLEO_TASK_RETRY_BACKOFF_S", "0,0,0")
    monkeypatch.delenv("CLEO_TASK_MAX_ATTEMPTS", raising=False)


@pytest.fixture
def leader(queue_on):
    """A leader driven by hand: dispatch_once / finalize_once."""
    ld = task_leader.Leader(M._QueueOps(periodic=False))
    yield ld
    ld.stop(grace_s=5)


def _drive(ld, job_id: str, timeout: float = 20.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ld.dispatch_once()
        ld.finalize_once()
        if all(t.finalized_at for t in store.tasks.for_job(job_id)):
            return
        time.sleep(0.02)
    raise AssertionError(store.tasks.for_job(job_id))


@pytest.mark.parametrize("n", [2, 6])
def test_of_two_requests_for_the_last_export_one_starts(client, render, gate,
                                                        left, n):
    """Two tabs, a double click, a retry: one export, and none after it."""
    gate("on")
    h = left(beta=0)
    job = _video(2)
    got = _at_once([lambda: _post(client, job.id, h)] * n)
    assert sorted(r.status_code for r in got) == [200] + [409] * (n - 1)
    assert {r.json()["code"] for r in got if r.status_code == 409} == {
        "not_in_review"}
    assert _settled(job.id, "done")
    assert store.get(job.id).renders_ok == 3 and len(render.calls) == 1
    got = _at_once([lambda: client.post(f"/jobs/{job.id}/reopen",
                                        headers=h)] * n)
    assert [r.json() for r in got] == [REFUSED] * n


@pytest.mark.no_task_leader
def test_with_the_queue_too(client, render, gate, left, leader):
    """The task queue whatever the suite runs on: refused before a task,
    one task for the last export."""
    gate("on")
    h = left(beta=0)
    job = _video(2)
    got = _at_once([lambda: _post(client, job.id, h)] * 3)
    assert sorted(r.status_code for r in got) == [200, 409, 409]
    [task] = store.tasks.for_job(job.id)
    assert (task.kind, task.state) == ("render", "queued")
    _drive(leader, job.id)
    assert (store.get(job.id).status, store.get(job.id).renders_ok) == (
        "done", 3)
    store.update(job.id, status="awaiting_review")
    _refused(client, render, job.id, h)


# While this request is on its way, the video has its last export
# elsewhere — and is open again (the admin token opens it, or the limit
# was lowered): only the compare-and-set can see it.
def _last_one_elsewhere(monkeypatch, module, name: str, job_id: str,
                        status: str) -> None:
    real = getattr(module, name)

    def meanwhile(*a, **k):
        store.update(job_id, renders_ok=3, status=status)
        return real(*a, **k)
    monkeypatch.setattr(module, name, meanwhile)


@pytest.mark.no_task_leader
@pytest.mark.parametrize("queue", [False, True], ids=["thread", "queue"])
def test_the_start_itself_looks_again(client, render, gate, left, monkeypatch,
                                      request, queue):
    if queue:
        request.getfixturevalue("queue_on")
    else:
        monkeypatch.delenv("CLEO_TASK_QUEUE", raising=False)
    gate("on")
    h = left(beta=0)
    job = _video(2)
    _last_one_elsewhere(monkeypatch, M, "_render_caps", job.id,
                        "awaiting_review")
    r = _post(client, job.id, h)
    assert (r.status_code, r.json()) == (409, REFUSED)
    cur = store.get(job.id)
    assert (cur.status, cur.render_gen, cur.render_times) == (
        "awaiting_review", 0, [])
    assert store.tasks.for_job(job.id) == [] and render.calls == []
    assert job.id not in M._INFLIGHT.job_ids()


def test_the_instant_export_itself_looks_again(client, render, spec_on, gate,
                                               left, monkeypatch):
    gate("on")
    h = left(beta=0)
    job = _video()
    assert M._maybe_speculate(job.id) and _spec_done(job.id)
    units = exports.analysis_units(store.get(job.id))
    _last_one_elsewhere(monkeypatch, M, "_promote_spec", job.id,
                        "awaiting_review")
    r = _post(client, job.id, h, subtitles=units)
    assert (r.status_code, r.json()) == (409, REFUSED)
    cur = store.get(job.id)
    assert (cur.status, cur.spec["status"], cur.output_keys) == (
        "awaiting_review", "done", {})
    assert len(render.calls) == 1                       # the speculative one


def test_the_reopening_itself_looks_again(client, gate, left, monkeypatch):
    gate("on")
    h = left(beta=0)
    job = _video(2, status="done")
    _last_one_elsewhere(monkeypatch, M.Job, "has_mezz", job.id, "done")
    r = client.post(f"/jobs/{job.id}/reopen", headers=h)
    assert (r.status_code, r.json()) == (409, REFUSED)
    assert store.get(job.id).status == "done"


# ── starts per video in 24 hours ─────────────────────────────────────


def _starts(n: int) -> list[float]:
    return [time.time() - 60 * i for i in range(1, n + 1)]


def _limited(r) -> dict:
    """The params of 429 render_limit; it says from when on it goes again
    (backend/tests/test_days_elsewhere.py)."""
    assert (r.status_code, r.json()["code"]) == (429, "render_limit")
    params = r.json()["params"]
    assert time.time() < accounts.parse_ts(params.pop("resets_at"))
    return params


def _capped(client, h, starts: int, done: int = 0) -> dict | None:
    """A video started `starts` times in the last 24 hours: the params of
    429 render_limit, None when its next export starts."""
    job = _video(done, render_times=_starts(starts))
    r = _post(client, job.id, h)
    if r.status_code == 200:
        assert _settled(job.id, "done")
        return None
    return _limited(r)


def test_only_failing_exports_meet_the_daily_cap(client, render, gate, left,
                                                 monkeypatch):
    """Three exports, and five starts more for those that fail."""
    gate("on")
    h = left(beta=0)
    job = _video()
    render.fail = True
    for _ in range(8):
        _export(client, job.id, headers=h, status="awaiting_review")
    assert _limited(_post(client, job.id, h)) == {"limit": 8}
    assert _look(client, job.id, h) == (3, 3) and len(render.calls) == 8
    render.fail = False
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", "20")
    assert _capped(client, h, 24) is None
    assert _capped(client, h, 25) == {"limit": 25}
    # The variable holds where it is lower; 0 is no cap, as ever.
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_JOB_DAY", "4")
    assert _capped(client, h, 4) == {"limit": 4}
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_JOB_DAY", "20")
    assert _capped(client, h, 20) == {"limit": 20}
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_JOB_DAY", "0")
    assert _capped(client, h, 99) is None


def test_the_daily_cap_is_twenty_where_no_limit_binds(
        client, render, gate, left, monkeypatch, request):
    """The gate off, the limit switched off, shadow, billing without
    enforcement (there every export runs, not only failing ones)."""
    h = left(beta=0)

    def twenty(done=0):
        assert _capped(client, h, 19, done) is None
        assert _capped(client, h, 20, done) == {"limit": 20}
    gate("off")
    twenty()
    gate("shadow")
    twenty(done=19)
    gate("on")
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", "0")
    twenty(done=19)
    monkeypatch.delenv("CLEO_EXPORTS_PER_VIDEO")
    gate("off")
    request.getfixturevalue("billing_on")
    twenty(done=19)


def test_the_limit_answers_before_the_caps(client, render, gate, left):
    """None left is final; that it goes again later would not be true."""
    gate("on")
    h = left(beta=0)
    job = _video(3, render_times=_starts(8))
    _video(status="processing", render_gen=1)       # another one runs
    _refused(client, render, job.id, h)
    store.update(job.id, renders_ok=2)
    assert _post(client, job.id, h).json()["code"] == "render_limit"
    store.update(job.id, render_times=[])
    assert _post(client, job.id, h).json()["code"] == "too_many_renders"


# ── what the web app is told, accounts off ───────────────────────────


def test_config_says_how_many(client, monkeypatch):
    """GET /config exports_per_video: with accounts on."""
    body = client.get("/config").json()
    assert body["exports_per_video"] == 3 and "free_renders" not in body
    monkeypatch.delenv("CLEO_AUTH_TEST")
    assert client.get("/config").json()["exports_per_video"] is None


def test_with_accounts_off_every_answer_is_as_before(client, render,
                                                     monkeypatch):
    """No limit: a video exported nine times goes on, up to the 20 starts
    a day of today. The answers' bytes are those of before the rule but
    for the fields it replaces, and nothing opens the accounts database,
    also when the export fails, is cut off or its video deleted."""
    monkeypatch.delenv("CLEO_AUTH_TEST")

    def no_db():
        raise AssertionError("the accounts database was opened")
    monkeypatch.setattr(accounts, "_db", no_db)
    job = _video(9, owner=None)
    export_part = (
        '"exports_limit":null,"exports_left":null,"spec_ready":false,'
        '"output_aspect":"original","export_qualities":["720","1080"],'
        '"export_quality_default":"1080","download_names":%s,'
        '"preview_status":')
    raw = client.get(f"/jobs/{job.id}").content.decode()
    assert raw.count(export_part % "{}") == 1
    r = _post(client, job.id)
    assert r.status_code == 200
    assert r.content.decode().endswith(',"gen":1,"instant":false}')
    assert _settled(job.id, "done")
    raw = client.post(f"/jobs/{job.id}/reopen").content.decode()
    assert raw.count(export_part % (
        '{"primary":"mein_take_cleocuts.mp4",'
        '"1:1":"mein_take_cleocuts_1x1.mp4"}')) == 1
    render.fail = True
    assert _post(client, job.id).status_code == 200
    assert _settled(job.id, "awaiting_review")
    assert store.get(job.id).renders_ok == 10
    store.update(job.id, render_times=_starts(19))
    assert _post(client, job.id).status_code == 200
    assert _settled(job.id, "awaiting_review")
    assert _limited(_post(client, job.id)) == {"limit": 20}
    store.update(job.id, status="processing")
    assert M._mark_stuck() == 1
    store.update(job.id, status="processing")
    _sweep(job.id)
    assert store.get(job.id).status == "awaiting_review"
    store.update(job.id, status="processing")
    assert client.delete(f"/jobs/{job.id}").status_code == 200


# ── the count itself ─────────────────────────────────────────────────


@pytest.mark.parametrize("fields,done", [
    ({}, 0), ({"renders_ok": 2}, 2), ({"renders_ok": None}, 0),
    ({"spec": {"status": "promoted"}}, 1),
    ({"renders_ok": 2, "spec": {"status": "promoted"}}, 3),
    ({"renders_ok": 1, "spec": {"status": "done"}}, 1),
    ({"renders_ok": 1, "spec": {"status": "stale"}}, 1),
    ({"spec": {"status": "running"}}, 0), ({"spec": {"status": "failed"}}, 0),
    ({"spec": "junk"}, 0)])
def test_what_counts(fields, done):
    assert exports.exports_done(jobs.Job(id="x", **fields)) == done


def test_the_queue_flavour_is_the_one_under_test():
    """CLEO_TEST_QUEUE=1 runs these exports through the task queue."""
    assert taskq.enabled() is TEST_QUEUE
