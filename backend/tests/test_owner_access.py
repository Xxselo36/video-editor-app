"""Phase 2 owner (backend/access.py, backend/identity.py; decision D8):
the verified primary address on CLEO_OWNER_EMAILS has access with the
gate on, is never refused for minutes (usage still recorded), gets the
studio plan, is exempt from the per-account limits (jobs in progress —
also in the task queue's admission — upload starts, exports at once and
per video a day) but not from the caps that protect everyone (size,
length, server_busy, the span budget); an unverified owner address is
nobody; GET /me's admin flag is the owner's only. A placeholder owner
address only (conftest OWNER_EMAIL)."""
from __future__ import annotations

import time

import pytest

import backend.main as M
from backend import access, accounts, auth, exports, identity
from backend import doc as D
from backend.auth import User
from backend.jobs import DEFAULT_PLAN, store

UNITS = [{"start": 0.2, "end": 0.6, "text": "Hello"},
         {"start": 0.6, "end": 1.0, "text": "world."}]
WORDS = [{"text": t, "start": s, "end": e} for t, s, e in [
    ("we", 0.0, 0.4), ("are", 0.5, 0.9), ("back", 5.0, 5.4),
    ("again", 5.5, 5.9)]]


@pytest.fixture
def owner(fake_clerk, owner_email, auth_on, gate):
    """The gate on; user_o signs in with the owner's verified address,
    user_b with an approved beta address, user_u with the owner's address
    unverified."""
    gate("on")
    fake_clerk.set("user_o", owner_email)
    fake_clerk.set("user_u", owner_email, verified=False)
    fake_clerk.set("user_b", "beta@example.com")
    accounts.beta_upsert(["beta@example.com"])
    return fake_clerk


@pytest.fixture
def probe(monkeypatch):
    box = {"seconds": 60.0}
    monkeypatch.setattr(M, "_probe_duration", lambda path: box["seconds"])
    return box


def _upload(client, headers):
    return client.post("/jobs", headers=headers,
                       data={"settings": "{}", "filename": "v.mp4"},
                       files={"file": ("v.mp4", b"x" * 100, "video/mp4")})


def _presign(client, headers, **body):
    return client.post("/uploads/presign", headers=headers,
                       json={"filename": "a.mp4", "size": 1234, **body})


def _code(r):
    return r.status_code, r.json()["code"]


def _review_job(owner_id, **fields):
    job = store.create(None, {}, filename="take.mov", owner_id=owner_id)
    segs = [(0.0, 1.0), (5.0, 6.0)]
    base = dict(status="awaiting_review", segments=segs, duration=6.0,
                subtitles=[dict(u) for u in UNITS], language="en",
                doc=D.build_doc(D.words_from_transcript(WORDS), "en", {}),
                mezz_key=f"jobs/{job.id}/mezz.mp4", render_gen=0,
                analysis_segments_hash=exports.segments_hash(segs))
    base.update(fields)
    store.update(job.id, **base)
    return store.get(job.id)


# ── access, minutes, plan ────────────────────────────────────────────


def test_the_owner_processes_without_plan_or_minutes(client, owner, bearer,
                                                     probe, r2):
    h = bearer("user_o")
    assert _presign(client, h).status_code == 200
    # far beyond any allowance: never refused, still booked
    accounts.charge("earlier", "user_o", 10 ** 6, enforce=True)
    r = _upload(client, h)
    assert r.status_code == 200, r.text
    job = store.get(r.json()["job_id"])
    assert job.plan == "studio"
    usage = accounts.get_usage(job.id)
    assert (usage["seconds_billed"], usage["beta_seconds"],
            usage["grant_id"]) == (60, 0.0, None)
    me = client.get("/me", headers=h).json()
    assert me["access"]["sources"] == ["owner"] and me["admin"] is True
    m = me["minutes"]
    assert m["unlimited"] is True and m["limit"] is None
    assert m["used_seconds"] >= 10 ** 6 + 60


def test_an_unverified_owner_address_is_nobody(client, owner, bearer, r2):
    h = bearer("user_u")
    assert _code(_presign(client, h)) == (403, "no_access")
    me = client.get("/me", headers=h).json()
    assert me["admin"] is False and me["access"]["owner"] is False
    assert not access.is_owner(User(id="user_u"))
    assert not access.is_owner_id("user_u")
    assert access.owner_ids() == set()


def test_admin_is_the_owners_only(client, owner, bearer, monkeypatch):
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    accounts.set_test_plan("user_p", "pro")
    flags = {uid: client.get("/me", headers=bearer(uid)).json()["admin"]
             for uid in ("user_o", "user_b", "user_u", "user_n")}
    assert flags == {"user_o": True, "user_b": False, "user_u": False,
                     "user_n": False}
    plan = client.get("/me", headers={"X-Test-User": "user_p;plan=pro"})
    assert plan.json()["admin"] is False
    # the owner list applies at once: removed, nobody is the owner
    monkeypatch.delenv("CLEO_OWNER_EMAILS")
    assert client.get("/me", headers=bearer("user_o")).json()["admin"] is False
    assert not access.is_owner(User(id="user_o"))


def test_the_service_user_is_never_the_owner(owner):
    assert not access.is_owner(auth.SERVICE_USER)
    assert not access.is_owner_id(auth.SERVICE_USER.id)
    assert not access.is_owner(None)


def test_owner_ids_lists_the_owners_verified_accounts(owner, monkeypatch,
                                                      owner_email):
    """For the breaker: every account whose cached verified address is an
    owner's — reused for 5 minutes while the list is the same."""
    clock = {"mono": 1000.0}
    monkeypatch.setattr(access.time, "monotonic", lambda: clock["mono"])
    identity.resolve(User(id="user_o"))
    identity.resolve(User(id="user_u"))
    identity.resolve(User(id="user_b"))
    assert access.owner_ids() == {"user_o"}
    accounts.set_identity("user_o2", owner_email.upper(), True)
    assert access.owner_ids() == {"user_o"}            # reused
    clock["mono"] += access._OWNER_IDS_TTL_S
    assert access.owner_ids() == {"user_o", "user_o2"}
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "beta@example.com")
    assert access.owner_ids() == {"user_b"}            # a new list: now
    monkeypatch.delenv("CLEO_OWNER_EMAILS")
    assert access.owner_ids() == set()


# ── per-account limits: exempt ───────────────────────────────────────


@pytest.mark.wp1_only("the in-process admission (_INFLIGHT)")
def test_the_owner_passes_jobs_in_progress_and_upload_starts(
        client, owner, bearer, r2, monkeypatch):
    monkeypatch.setenv("CLEO_MAX_ACTIVE_PER_USER", "1")
    monkeypatch.setenv("CLEO_UPLOAD_INITS_PER_HOUR", "1")
    tokens = [M._INFLIGHT.admit(User(id="user_o")),
              M._INFLIGHT.admit(User(id="user_b"))]
    try:
        for _ in range(3):
            assert _presign(client, bearer("user_o")).status_code == 200
        assert _code(_presign(client, bearer("user_b"))) == (
            429, "too_many_active_jobs")
    finally:
        for t in tokens:
            M._INFLIGHT.release(t)
    assert _presign(client, bearer("user_b")).status_code == 200
    assert _code(_presign(client, bearer("user_b"))) == (
        429, "too_many_uploads")


@pytest.mark.no_task_leader
def test_the_owner_passes_the_queues_admission(owner, monkeypatch):
    """The task queue: the soft check and the binding admission (one
    transaction) don't count the owner's jobs."""
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    monkeypatch.setenv("CLEO_MAX_ACTIVE_PER_USER", "1")
    for uid in ("user_o", "user_b"):
        busy = store.create(None, {}, owner_id=uid)
        M._tasks().enqueue(busy.id, "ingest", {"job_id": busy.id},
                           owner_id=uid,
                           job_change=dict(status="processing"))
    o, b = User(id="user_o"), User(id="user_b")
    M._queue_soft_check(o)
    with pytest.raises(M.ApiRefusal) as e:
        M._queue_soft_check(b)
    assert e.value.detail == "too_many_active_jobs"

    def admit(user):
        job = store.create(None, {"_accepting": True}, owner_id=user.id)
        return M._queue_admit(job.id, user, {}, DEFAULT_PLAN, 10.0, 100.0,
                              None)
    assert admit(o) == "ok"
    assert admit(b) == "too_many_active_jobs"


def test_the_owner_passes_the_export_limits(owner, monkeypatch):
    """Exports at once and per video a day: the owner passes both; a beta
    user meets them; the service user keeps the per-video day cap."""
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_JOB_DAY", "1")
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_USER", "1")

    def refusal(uid, user):
        job = _review_job(uid, render_times=[time.time()])
        running = _review_job(uid)
        store.update(running.id, status="processing")
        try:
            M._render_caps(store.get(job.id), user)
        except M.ApiRefusal as e:
            return e.detail
        return None
    assert refusal("user_o", User(id="user_o")) is None
    assert refusal("user_b", User(id="user_b")) == "render_limit"
    assert refusal("user_x", auth.SERVICE_USER) == "render_limit"
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_JOB_DAY", "0")
    assert refusal("user_b", User(id="user_b")) == "too_many_renders"
    assert refusal("user_o", User(id="user_o")) is None


# ── what still holds for the owner ───────────────────────────────────


def test_the_size_and_length_caps_hold_for_the_owner(client, owner, bearer,
                                                     r2, monkeypatch):
    monkeypatch.setenv("CLEO_MAX_UPLOAD_GB", "1")
    h = bearer("user_o")
    assert _code(_presign(client, h, size=2 * 10 ** 9)) == (
        413, "file_too_large")
    r = _presign(client, h, duration=10 * 3600)
    assert _code(r) == (413, "video_too_long")


def test_server_busy_holds_for_the_owner(owner, monkeypatch):
    monkeypatch.setenv("CLEO_MAX_RENDER_QUEUE", "1")
    monkeypatch.setattr(M, "_render_backlog", lambda: 1)
    with pytest.raises(M.ApiRefusal) as e:
        M._render_caps(_review_job("user_o"), User(id="user_o"))
    assert (e.value.status, e.value.detail) == (503, "server_busy")


def test_the_span_budget_holds_for_the_owner(client, owner, bearer,
                                             monkeypatch):
    job = _review_job("user_o", costs={"span_audio_s": 10_000.0})
    M._SPAN_RATE._events.clear()
    r = client.post(f"/jobs/{job.id}/transcribe-span",
                    headers=bearer("user_o"),
                    json={"start": 1.2, "end": 4.6, "base_rev": 0.0,
                          "rev": 1727700000001})
    assert _code(r) == (409, "span_limit")


def test_the_owner_stays_the_owner_while_clerk_is_down(client, owner,
                                                       bearer, monkeypatch):
    """Once the owner's address was read, a Clerk outage changes nothing:
    the cache serves (also a stale one) and the exemptions hold."""
    h = bearer("user_o")
    assert client.get("/me", headers=h).json()["admin"] is True
    owner.down = True
    monkeypatch.setenv("CLEO_IDENTITY_TTL_S", "0")       # the cache is stale
    assert access.limits_exempt(User(id="user_o"))
    assert client.get("/me", headers=h).json()["admin"] is True
    assert owner.calls.count("user_o") == 2              # asked, failed


def test_the_ss_twin_of_the_owners_domain_is_not_the_owner(
        client, fake_clerk, auth_on, gate, bearer, monkeypatch):
    """CLEO_OWNER_EMAILS names owner@strasse.example; another person's
    verified address on straße.example — a different domain under
    IDNA 2008 (xn--strae-oqa.example) — is not the owner: no admin, no
    dashboard, no access."""
    gate("on")
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@strasse.example")
    fake_clerk.set("user_twin", "owner@straße.example")
    fake_clerk.set("user_o", "owner@STRASSE.example")
    h = bearer("user_twin")
    me = client.get("/me", headers=h).json()
    assert me["admin"] is False and me["access"]["owner"] is False
    assert me["access"]["can_process"] is False
    assert client.get("/admin/overview", headers=h).status_code == 404
    assert not access.is_owner_id("user_twin")
    assert client.get("/me", headers=bearer("user_o")).json()["admin"] is True


def test_the_owners_domain_in_punycode_or_unicode_is_one(
        client, fake_clerk, auth_on, gate, bearer, monkeypatch):
    """The owner's address written with its domain in Unicode on
    Railway, Clerk holding it in punycode (or the other way round): the
    same mailbox, the owner."""
    gate("on")
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@straße.example")
    fake_clerk.set("user_o", "owner@xn--strae-oqa.example")
    assert client.get("/me", headers=bearer("user_o")).json()["admin"] is True
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@XN--STRAE-OQA.example")
    fake_clerk.set("user_p", "Owner@Straße.example")
    assert client.get("/me", headers=bearer("user_p")).json()["admin"] is True


def test_an_owner_entry_copied_with_invisible_signs(client, owner, bearer,
                                                    monkeypatch):
    """Pasted into Railway from a contacts app: the entry looks right, and
    nothing said why nobody was the owner."""
    monkeypatch.setenv("CLEO_OWNER_EMAILS",
                       "\u202aOwner@Example.com\u202c, \u200b,")
    assert access.config_problem() is None
    assert identity.owner_emails() == {"owner@example.com"}
    assert client.get("/me", headers=bearer("user_o")).json()["admin"] is True
