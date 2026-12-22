"""Phase 2 seams (backend plan §8, WP0b): where backend/main.py and
backend/worker.py ask backend/access.py (the access gate, the owner) and
backend/guard.py (the per-account cost guard) before paid work starts or
a per-account limit holds.

With every switch off the stubs answer as the code did before (the whole
suite pins that, unchanged). These tests put other answers into the
stubs (monkeypatch) and pin what each call site then does: the refusal
and where it comes (before any byte moves, before the instant export),
the upload deleted or kept, the per-account limits the owner passes, the
deferred charge's job errors, the claim window, the speculative render.
WP1 / WP2 fill in the stubs' bodies behind the same calls."""
from __future__ import annotations

import argparse
import os
import time
import types

import pytest

import backend.main as M
from backend import (access, accounts, auth, captions_v2, exports, guard,
                     pipeline, storage, whisper_groq)
from backend import doc as D
from backend import worker as task_worker
from backend.auth import User
from backend.jobs import DEFAULT_PLAN, store
from conftest import add_sub

# A reset time and how the API words it (UTC, like GET /me's dates).
RESETS = 1798000000.0
RESETS_ISO = "2026-12-23T04:26:40Z"

UNITS = [{"start": 0.2, "end": 0.6, "text": "Hello"},
         {"start": 0.6, "end": 1.0, "text": "world."}]
WORDS = [{"text": t, "start": s, "end": e} for t, s, e in [
    ("we", 0.0, 0.4), ("are", 0.5, 0.9), ("back", 5.0, 5.4),
    ("again", 5.5, 5.9)]]


def _review_job(owner=None, **fields):
    """A job in review: exportable, with an edit doc (span) and what a
    speculative render reads."""
    job = store.create(None, {}, filename="take.mov", owner_id=owner)
    segs = [(0.0, 1.0), (5.0, 6.0)]
    base = dict(status="awaiting_review", segments=segs, duration=6.0,
                subtitles=[dict(u) for u in UNITS], language="en",
                doc=D.build_doc(D.words_from_transcript(WORDS), "en", {}),
                mezz_key=f"jobs/{job.id}/mezz.mp4", render_gen=0,
                analysis_segments_hash=exports.segments_hash(segs))
    base.update(fields)
    store.update(job.id, **base)
    return store.get(job.id)


def _presign(client, headers=None, size=1234):
    return client.post("/uploads/presign", headers=headers or {},
                       json={"filename": "a.mp4", "size": size})


def _init(client, headers=None):
    return client.post("/uploads/multipart/init", headers=headers or {},
                       json={"filename": "a.mp4", "content_type": "video/mp4",
                             "size": 1234})


def _render(client, job_id, headers=None):
    return client.post(f"/jobs/{job_id}/render", headers=headers or {},
                       json={"subtitles": UNITS, "client": "v2"})


def _span(client, job_id, headers=None):
    M._SPAN_RATE._events.clear()
    return client.post(f"/jobs/{job_id}/transcribe-span",
                       headers=headers or {},
                       json={"start": 1.2, "end": 4.6, "base_rev": 0.0,
                             "rev": 1727700000001})


def _put(r2, key):
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"x" * 100)


def _stored(r2, key):
    return r2.list_objects_v2(Bucket=storage.bucket(),
                              Prefix=key).get("KeyCount", 0) == 1


def _answer(r):
    body = r.json()
    return (r.status_code, body["code"], r.headers.get("Retry-After"),
            body["params"])


@pytest.fixture
def deny(monkeypatch):
    """The access gate refuses every caller: access.check raises the
    no-access answer (403 no_access while billing is off). Returns the
    actions it was asked about, in order."""
    asked: list[str] = []

    def check(user, action):
        asked.append(action)
        raise access.no_access_error()
    monkeypatch.setattr(access, "check", check)
    return asked


@pytest.fixture
def guard_on(monkeypatch):
    """The cost guard on: guard.check records every call (user id,
    action, export) and raises box["raise"] (None: lets it through)."""
    box: dict = {"raise": None, "calls": []}

    def check(user, *, action, export):
        box["calls"].append((user.id, action, export))
        if box["raise"] is not None:
            raise box["raise"]
    monkeypatch.setattr(guard, "mode", lambda: "on")
    monkeypatch.setattr(guard, "check", check)
    return box


@pytest.fixture
def no_paid_work(monkeypatch):
    """Renders and Groq must not start: each records what got that far."""
    calls: list[str] = []
    monkeypatch.setattr(pipeline, "render_to_keys",
                        lambda **kw: calls.append("render") or {})
    monkeypatch.setattr(whisper_groq, "transcribe_via_groq",
                        lambda *a, **k: calls.append("groq") or None)
    return calls


# ── the stubs: every switch off ──────────────────────────────────────


def test_every_switch_is_off_by_default():
    """CLEO_ACCESS_GATE, CLEO_COST_GUARD and CLEO_OWNER_EMAILS unset:
    today's production — no gate, no guard, no owner."""
    user = User(id="user_a")
    assert access.gate() == "off" and guard.mode() == "off"
    assert access.check(user, "upload") is None
    assert access.check(None, "render") is None
    assert not access.is_owner(user) and not access.is_owner_id("user_a")
    assert access.owner_ids() == set() and not access.limits_exempt(user)
    assert access.config_problem() is None
    assert guard.check(user, action="upload", export=False) is None
    assert guard.shadow(user, action="render", export=True) is None
    assert guard.allows("user_a", "spec_render") is True


def test_metering_follows_billing_while_the_gate_is_off(request,
                                                         monkeypatch):
    """metered / enforced: an upload's minutes count with the gate not
    off or billing on, bind with the gate on or billing enforced — never
    for the service user, never without a sign-in (what main._bills and
    billing.enforce() decided before)."""
    user, svc = User(id="user_a"), auth.SERVICE_USER

    def both(u):
        return access.metered(u), access.enforced(u)
    assert both(None) == (False, False)
    request.getfixturevalue("auth_on")
    assert both(user) == (False, False) and both(svc) == (False, False)
    for gate, want in (("shadow", (True, False)), ("on", (True, True))):
        monkeypatch.setattr(access, "gate", lambda g=gate: g)
        assert both(user) == want and both(svc) == (False, False)
        assert both(None) == (False, False)
    monkeypatch.setattr(access, "gate", lambda: "off")
    request.getfixturevalue("billing_on")
    assert both(user) == (True, False) and both(svc) == (False, False)
    request.getfixturevalue("enforce")
    assert both(user) == (True, True) and both(svc) == (False, False)


def test_no_access_is_403_while_billing_is_off(request):
    """D3: signed in without access — 403 no_access; with billing on the
    paywall's 402 subscription_required, with the body it always had."""
    assert access.no_access_code() == "no_access"
    e = access.no_access_error()
    assert (e.status_code, e.detail) == (403, "no_access")
    request.getfixturevalue("billing_on")
    assert access.no_access_code() == "subscription_required"
    e = access.no_access_error()
    assert (e.status_code, e.detail) == (
        402, {"code": "subscription_required"})


def test_entitlement_plan_and_allowance(monkeypatch):
    accounts.set_test_plan("user_s", "starter")
    assert access.entitled(None) is False
    assert access.entitled(auth.SERVICE_USER) is True
    assert access.entitled(User(id="user_a")) is False
    assert access.entitled(User(id="user_s")) is True
    # the plan a job gets from its charge (D8: the owner's jobs studio)
    ent = types.SimpleNamespace
    assert access.job_plan(accounts.Entitlement("pro", "test")) == "pro"
    assert access.job_plan(ent(plan=None, source="owner")) == "studio"
    assert access.job_plan(ent(plan=None, source="beta")) == DEFAULT_PLAN
    # the cost guard's M (D6): a plan's minutes; without one budgeted like
    # a beta user while the gate is not on; the service user unlimited
    assert access.allowance_minutes(auth.SERVICE_USER.id) is None
    starter = accounts.PLAN_MINUTES["starter"]
    assert access.allowance_minutes("user_s") == starter
    assert access.allowance_minutes("user_a") == 300.0
    monkeypatch.setenv("CLEO_BETA_MINUTES", "120")
    assert access.allowance_minutes("user_a") == 120.0
    monkeypatch.setattr(access, "gate", lambda: "on")
    assert access.allowance_minutes("user_a") == 0.0
    assert access.describe("user_s")["sources"] == ["plan"]
    assert access.describe("user_a")["sources"] == []


@pytest.mark.parametrize("value", [None, "", "120", " 18 ", "0", "-3",
                                   "lots", "2.5", "inf"])
def test_the_allowance_reads_the_grant_size_as_the_grants_do(monkeypatch,
                                                              value):
    """CLEO_BETA_MINUTES is read in one place, accounts.beta_minutes (the
    size of a grant month): the cost guard's M of an account without a
    plan while the gate is not on is that same number — a value below 0
    is 0 minutes for both, not 0 for the grants and 300 for the budget."""
    if value is None:
        monkeypatch.delenv("CLEO_BETA_MINUTES", raising=False)
    else:
        monkeypatch.setenv("CLEO_BETA_MINUTES", value)
    assert access.allowance_minutes("user_a") == accounts.beta_minutes()


def test_the_guards_refusals_carry_their_numbers():
    e = guard.UsageLimit("month", RESETS, 90.0)
    assert (e.scope, e.resets_at, e.retry_after_s) == ("month", RESETS, 90.0)
    assert isinstance(guard.BreakerOpen("all"), Exception)
    assert M._retry_after(1234.2) == "1235"
    assert M._retry_after(5) == "60" and M._retry_after(10 ** 7) == "86400"
    assert M._retry_after(None) == "3600"
    assert M._retry_after(float("nan")) == "3600"


# ── uploads: access first ────────────────────────────────────────────


def test_init_and_presign_ask_for_access_before_anything_else(
        client, monkeypatch):
    """access.upload_soft_check is the first check (where the paywall
    was), with the length the browser read: before the size checks and
    before any R2 call — a refused caller sends no byte. Recorded like
    every upload refusal."""
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    asked: list[float] = []

    def soft_check(user, duration):
        asked.append(duration)
        raise access.no_access_error()
    monkeypatch.setattr(access, "upload_soft_check", soft_check)
    r2_calls: list[str] = []
    monkeypatch.setattr(storage, "mpu_create",
                        lambda *a, **k: r2_calls.append("init"))
    monkeypatch.setattr(storage, "presign_upload",
                        lambda **k: r2_calls.append("presign"))
    # no size at all (400 size_required otherwise), 0 bytes (empty_file)
    r = client.post("/uploads/multipart/init",
                    json={"filename": "a.mp4", "duration": 61.5})
    assert _answer(r) == (403, "no_access", None, {})
    r = client.post("/uploads/presign", json={"filename": "a.mp4", "size": 0})
    assert _answer(r) == (403, "no_access", None, {})
    assert asked == [61.5, 0.0] and r2_calls == []
    assert [e["data"]["code"] for e in store.events(
        0, kinds=("upload_refused",))] == ["no_access"] * 2


def test_post_jobs_without_access_deletes_the_upload(client, r2, deny):
    """POST /jobs asks before it reads anything of the upload; refused,
    the upload goes (retrying can't help) and no job row is made."""
    key = "uploads/" + "ab" * 16 + ".mp4"
    _put(r2, key)
    r = client.post("/jobs", data={"settings": "{}", "storage_key": key})
    assert _answer(r) == (403, "no_access", None, {})
    assert not _stored(r2, key)
    r = client.post("/jobs", data={"settings": "{}"},
                    files={"file": ("a.mp4", b"data", "video/mp4")})
    assert _answer(r) == (403, "no_access", None, {})
    assert store.list_all() == [] and deny == ["upload", "upload"]


def test_minutes_enforced_by_the_gate_answer_no_access(client, auth_on,
                                                       fake_clerk,
                                                       bearer, r2,
                                                       monkeypatch):
    """With the gate on an upload's minutes are enforced: an account
    nothing grants access gets 403 no_access (not the paywall's 402
    while billing is off) and its upload goes."""
    monkeypatch.setattr(access, "gate", lambda: "on")
    key = "uploads/user_a/" + "cd" * 16 + ".mp4"
    _put(r2, key)
    r = client.post("/jobs", headers=bearer(),
                    data={"settings": "{}", "storage_key": key})
    assert _answer(r) == (403, "no_access", None, {})
    assert not _stored(r2, key) and store.list_all() == []


# ── the cost gate ────────────────────────────────────────────────────


def test_usage_limit_refuses_new_uploads(client, auth_on, bearer, r2,
                                         guard_on, monkeypatch):
    """Guard on: an account over its budget gets 429 usage_limit (scope,
    resets_at, Retry-After) at every way an upload starts; at POST /jobs
    the upload is kept for a retry. The breaker answers 503
    beta_full_today."""
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    guard_on["raise"] = guard.UsageLimit("day", RESETS, 1234.2)
    want = (429, "usage_limit", "1235",
            {"scope": "day", "resets_at": RESETS_ISO})
    assert _answer(_presign(client, bearer())) == want
    assert _answer(_init(client, bearer())) == want
    key = "uploads/user_a/" + "ef" * 16 + ".mp4"
    _put(r2, key)
    r = client.post("/jobs", headers=bearer(),
                    data={"settings": "{}", "storage_key": key})
    assert _answer(r) == want
    assert r.json()["scope"] == "day"      # next to `detail`, as every refusal
    assert _stored(r2, key) and store.list_all() == []
    assert guard_on["calls"] == [("user_a", "upload", False)] * 3
    guard_on["raise"] = guard.BreakerOpen("uploads")
    assert _answer(_presign(client, bearer())) == (
        503, "beta_full_today", "3600", {})


def test_usage_limit_refuses_exports_and_span(client, auth_on, bearer,
                                              guard_on, no_paid_work):
    """An export and a span re-transcription are asked as exports
    (export=True: the breaker holds them back only from twice its
    level); refused, the job stays in review and nothing starts."""
    guard_on["raise"] = guard.UsageLimit("month", RESETS, 30)
    job = _review_job(owner="user_a")
    want = (429, "usage_limit", "60",
            {"scope": "month", "resets_at": RESETS_ISO})
    assert _answer(_render(client, job.id, bearer())) == want
    assert _answer(_span(client, job.id, bearer())) == want
    assert store.get(job.id).status == "awaiting_review"
    assert guard_on["calls"] == [("user_a", "render", True),
                                 ("user_a", "span", True)]
    assert no_paid_work == []


def test_anonymous_callers_keep_the_daily_cap(client, r2, guard_on,
                                              monkeypatch):
    """Accounts off: nobody to budget — the old daily spend cap holds,
    the guard isn't asked."""
    guard_on["raise"] = guard.UsageLimit("day", RESETS, 60)
    assert _presign(client).status_code == 200
    monkeypatch.setattr(M, "_spend_state", lambda usd: "uploads")
    assert _answer(_presign(client)) == (503, "beta_full_today", "3600", {})
    assert guard_on["calls"] == []


def test_shadow_records_and_the_daily_cap_still_holds(client, auth_on,
                                                      bearer, r2,
                                                      monkeypatch):
    """Shadow: guard.shadow is told about every start, nobody is refused
    by the guard, the old cap still holds — and a shadow check that
    breaks refuses nobody."""
    seen: list[tuple] = []
    monkeypatch.setattr(guard, "mode", lambda: "shadow")
    monkeypatch.setattr(guard, "shadow", lambda user, *, action, export:
                        seen.append((user.id, action, export)))
    monkeypatch.setattr(guard, "check", lambda *a, **k: pytest.fail(
        "the guard refuses nobody in shadow"))
    assert _presign(client, bearer()).status_code == 200
    assert seen == [("user_a", "upload", False)]
    monkeypatch.setattr(M, "_spend_state", lambda usd: "uploads")
    assert _answer(_presign(client, bearer())) == (
        503, "beta_full_today", "3600", {})
    monkeypatch.setattr(M, "_spend_state", lambda usd: "open")

    def broken(user, *, action, export):
        raise RuntimeError("ledger gone")
    monkeypatch.setattr(guard, "shadow", broken)
    assert _presign(client, bearer()).status_code == 200


# ── exports and span: access when they start ─────────────────────────


def test_exports_and_span_need_access(client, auth_on, bearer, deny,
                                      no_paid_work, monkeypatch):
    """D9: every export (the instant one of a speculative render too) and
    every span re-transcription needs access when it starts — refused
    after the state check (a job not in review answers 409 as before),
    before anything else."""
    promoted: list[str] = []

    def promote(job_id, units_hash, quality):
        promoted.append(job_id)
        return True
    monkeypatch.setattr(M, "_promote_spec", promote)
    monkeypatch.setattr(exports, "out_short_side", lambda job, quality: None)
    job = _review_job(owner="user_a",
                      spec={"gen": 1, "status": "done", "at": time.time()})
    assert _answer(_render(client, job.id, bearer())) == (
        403, "no_access", None, {})
    assert _answer(_span(client, job.id, bearer())) == (
        403, "no_access", None, {})
    assert promoted == [] and no_paid_work == []
    assert store.get(job.id).status == "awaiting_review"
    assert deny == ["render", "span"]
    # access granted: the instant export is taken as before
    monkeypatch.setattr(access, "check", lambda user, action: None)
    r = _render(client, job.id, bearer())
    assert r.status_code == 200 and r.json()["instant"] is True
    assert promoted == [job.id]
    # the state comes first
    store.update(job.id, status="processing")
    monkeypatch.setattr(access, "check", lambda user, action: pytest.fail(
        "asked before the state check"))
    assert _render(client, job.id, bearer()).status_code == 409


# ── the speculative render ───────────────────────────────────────────


@pytest.fixture
def spec_on(monkeypatch):
    """CLEO_SPECULATIVE_RENDER on, every job v2; the render itself is not
    run (the ids it would have run for)."""
    monkeypatch.setenv("CLEO_SPECULATIVE_RENDER", "1")
    monkeypatch.setattr(captions_v2, "decide",
                        lambda job, style=None: ("v2", "test"))
    started: list[str] = []
    monkeypatch.setattr(M._SPEC_POOL, "submit",
                        lambda fn, job_id, *a: started.append(job_id))
    return started


def test_speculation_asks_the_gate_and_the_guard(spec_on, monkeypatch):
    """A render on a guess is paid work nobody asked for (D9): with the
    gate on only for an owner something grants access (from the cached
    identity: access.describe), never for an anonymous job, always for
    the service user's own (cost tests); with the guard on its quiet
    check decides instead of the daily cap."""
    monkeypatch.setattr(access, "gate", lambda: "on")
    sources: dict[str, list] = {"user_a": []}
    monkeypatch.setattr(access, "describe", lambda uid: {
        "sources": sources.get(uid, []), "beta_until": None})
    job, anon = _review_job(owner="user_a"), _review_job()
    svc = _review_job(owner=auth.SERVICE_USER.id)
    assert M._maybe_speculate(job.id) is False
    assert M._maybe_speculate(anon.id) is False
    assert store.get(job.id).spec is None and store.get(anon.id).spec is None
    assert M._maybe_speculate(svc.id) is True
    # shadow: nobody is held back
    monkeypatch.setattr(access, "gate", lambda: "shadow")
    shadowed = _review_job(owner="user_a")
    assert M._maybe_speculate(shadowed.id) is True
    # access granted, the guard on: its quiet check decides
    monkeypatch.setattr(access, "gate", lambda: "on")
    sources["user_a"] = ["beta"]
    monkeypatch.setattr(guard, "mode", lambda: "on")
    asked: list[tuple] = []
    monkeypatch.setattr(guard, "allows", lambda owner_id, action: bool(
        asked.append((owner_id, action))))
    assert M._maybe_speculate(job.id) is False
    assert asked == [("user_a", "spec_render")]
    monkeypatch.setattr(guard, "allows", lambda owner_id, action: True)
    monkeypatch.setattr(M, "_spend_state", lambda usd: "uploads")
    assert M._maybe_speculate(job.id) is True
    # an anonymous job meets the daily cap, guard or not
    monkeypatch.setattr(access, "gate", lambda: "off")
    assert M._maybe_speculate(anon.id) is False
    assert spec_on == [svc.id, shadowed.id, job.id]


# ── the owner: no per-account limits (D8) ────────────────────────────


def _owner_a(user):
    return user is not None and user.id == "user_a"


@pytest.mark.wp1_only("the in-process admission (_INFLIGHT)")
def test_the_owner_passes_the_per_account_upload_limits(client, auth_on,
                                                        bearer, r2,
                                                        monkeypatch):
    """Jobs in progress and upload starts per hour: the owner passes
    both (access.limits_exempt, asked outside the admission lock), any
    other account still meets them."""
    monkeypatch.setenv("CLEO_MAX_ACTIVE_PER_USER", "1")
    monkeypatch.setenv("CLEO_UPLOAD_INITS_PER_HOUR", "1")
    token = M._INFLIGHT.admit(User(id="user_a"))   # a job of user_a in flight
    try:
        assert _answer(_presign(client, bearer()))[:2] == (
            429, "too_many_active_jobs")
        monkeypatch.setattr(access, "limits_exempt", _owner_a)
        assert _presign(client, bearer()).status_code == 200
        assert _presign(client, bearer()).status_code == 200   # not counted
        assert _presign(client, bearer("user_b")).status_code == 200
        assert _answer(_presign(client, bearer("user_b")))[:2] == (
            429, "too_many_uploads")
    finally:
        M._INFLIGHT.release(token)


def test_the_owner_passes_the_queues_per_account_limit(monkeypatch):
    """The task queue's soft check and its binding admission: the owner's
    jobs aren't counted against the per-account limit (the service
    user's never were)."""
    admitted: list[bool] = []

    class Tasks:
        def admission_counts(self, owner):
            return (2, 0, 0)

        def admit_ingest(self, job_id, **kw):
            admitted.append(kw["count_user"])
            return "ok"
    monkeypatch.setattr(M, "_tasks", lambda: Tasks())
    monkeypatch.setenv("CLEO_MAX_ACTIVE_PER_USER", "2")
    user = User(id="user_a")
    with pytest.raises(M.ApiRefusal) as e:
        M._queue_soft_check(user)
    assert e.value.detail == "too_many_active_jobs"
    M._queue_admit("j1", user, {}, DEFAULT_PLAN, 10.0, 100.0, None)
    monkeypatch.setattr(access, "limits_exempt", _owner_a)
    M._queue_soft_check(user)
    M._queue_admit("j2", user, {}, DEFAULT_PLAN, 10.0, 100.0, None)
    M._queue_admit("j3", auth.SERVICE_USER, {}, DEFAULT_PLAN, 10.0, 100.0,
                   None)
    assert admitted == [True, False, False]


def test_the_owner_passes_the_export_limits(monkeypatch):
    """Exports at once (limits_exempt) and per video and day — that one
    is the owner's only (is_owner): the service user keeps it."""
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_JOB_DAY", "1")
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_USER", "1")
    user = User(id="user_a")
    job = _review_job(owner="user_a", render_times=[time.time()])
    other = _review_job(owner="user_a")
    store.update(other.id, status="processing")        # an export running

    def refusal(who=user):
        try:
            M._render_caps(store.get(job.id), who)
        except M.ApiRefusal as e:
            return e.detail
        return None
    assert refusal() == "render_limit"
    monkeypatch.setattr(access, "limits_exempt", _owner_a)
    assert refusal() == "render_limit"
    monkeypatch.setattr(access, "is_owner", _owner_a)
    assert refusal() is None
    monkeypatch.setattr(access, "limits_exempt", lambda u: False)
    assert refusal() == "too_many_renders"
    assert refusal(auth.SERVICE_USER) == "render_limit"


# ── the plan a job gets, the deferred charge ─────────────────────────


def _upload(client, headers):
    return client.post("/jobs", headers=headers,
                       data={"settings": "{}", "filename": "v.mp4"},
                       files={"file": ("v.mp4", b"x" * 100, "video/mp4")})


def test_the_jobs_plan_comes_from_access(client, billing_on, bearer,
                                         monkeypatch):
    """POST /jobs keeps the plan access.job_plan gives the charge's
    entitlement (the owner's jobs studio, D8)."""
    monkeypatch.setattr(M, "_probe_duration", lambda path: 60.0)
    add_sub(plan="pro")
    asked: list[str] = []
    monkeypatch.setattr(access, "job_plan",
                        lambda ent: asked.append(ent.plan) or "studio")
    r = _upload(client, bearer())
    assert r.status_code == 200, r.text
    assert store.get(r.json()["job_id"]).plan == "studio" and asked == ["pro"]


def test_a_quota_refusal_says_when_the_minutes_renew(client, enforce,
                                                     bearer, monkeypatch):
    """402 quota_exceeded carries resets_at once the charge knows it
    (WP1's QuotaExceeded); without, the body is the one of before."""
    monkeypatch.setattr(M, "_probe_duration", lambda path: 600.0)
    add_sub(plan="starter", period_start=time.time() - 60)

    def charge(*a, **k):
        e = accounts.QuotaExceeded(399.0, 600.0)
        e.resets_at = RESETS
        raise e
    monkeypatch.setattr(accounts, "charge", charge)
    r = _upload(client, bearer())
    assert r.status_code == 402
    assert r.json()["params"] == {"remaining_seconds": 399,
                                  "needed_seconds": 600,
                                  "resets_at": RESETS_ISO}
    assert store.list_all() == []


def _gate(which, job):
    """The length gate of the WP1 path ("api") or the task queue's
    worker, on a job whose length POST /jobs couldn't know."""
    if which == "api":
        return M._length_gate(store.get(job.id), "in.mov", lambda *a: None)
    ctx = types.SimpleNamespace(fence_ok=lambda: True)
    return task_worker._length_gate(ctx, store.get(job.id), "in.mov",
                                    lambda *a: None, measured=(30.0,))


def _deferred(monkeypatch):
    monkeypatch.setattr(M, "_probe_duration", lambda path: 30.0)
    return store.create(None, {"_measure_length": True, "_charge": "enforce"},
                        owner_id="user_a")


@pytest.mark.parametrize("which", ["api", "worker"])
def test_a_deferred_charge_without_access_is_a_no_access_job_error(
        which, request, monkeypatch):
    """Charged in the length gate (no length at POST /jobs): nothing
    grants access → the job's error no_access while billing is off,
    subscription_required with billing on (as before)."""
    job = _deferred(monkeypatch)
    with pytest.raises(Exception) as e:
        _gate(which, job)
    assert (type(e.value).__name__, e.value.code) == ("AnalysisRefused",
                                                      "no_access")
    request.getfixturevalue("billing_on")
    with pytest.raises(Exception) as e:
        _gate(which, job)
    assert e.value.code == "subscription_required"


@pytest.mark.parametrize("which", ["api", "worker"])
def test_a_deferred_charge_says_when_the_minutes_renew(which, monkeypatch):
    job = _deferred(monkeypatch)

    def charge(*a, **k):
        e = accounts.QuotaExceeded(12.4, 30.0)
        e.resets_at = RESETS
        raise e
    monkeypatch.setattr(accounts, "charge", charge)
    with pytest.raises(Exception) as e:
        _gate(which, job)
    assert (e.value.code, e.value.params) == ("quota_exceeded", {
        "remaining_seconds": 12, "needed_seconds": 30,
        "resets_at": RESETS_ISO})


@pytest.mark.parametrize("which", ["api", "worker"])
def test_a_deferred_charge_sets_the_plan_from_access(which, monkeypatch):
    job = _deferred(monkeypatch)
    monkeypatch.setattr(accounts, "charge",
                        lambda *a, **k: accounts.Entitlement("pro", "test"))
    monkeypatch.setattr(access, "job_plan", lambda ent: "studio")
    _gate(which, job)
    assert store.get(job.id).plan == "studio"


# ── the claim window of anonymous projects ───────────────────────────


def test_a_closed_claim_window_leaves_anonymous_jobs_unclaimed(
        client, auth_on, bearer, monkeypatch):
    """auth.anon_claims_open() False (CLEO_ANON_CLAIM_UNTIL passed, WP1):
    GET /jobs/{id}, /jobs/status and POST /me/claim treat a job without
    an owner as missing; the caller's own and other accounts' answer as
    before; the service user still sees it. Open: claimed as before."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    anon = store.create(None, {})
    mine = store.create(None, {}, owner_id="user_a")
    theirs = store.create(None, {}, owner_id="user_b")
    monkeypatch.setattr(auth, "anon_claims_open", lambda: False)
    h = bearer("user_a")
    assert client.get(f"/jobs/{anon.id}", headers=h).status_code == 404
    rows = client.get(f"/jobs/status?ids={anon.id},{mine.id}",
                      headers=h).json()
    assert rows["missing"] == [anon.id]
    assert [r["id"] for r in rows["jobs"]] == [mine.id]
    r = client.post("/me/claim", headers=h,
                    json={"job_ids": [anon.id, mine.id, theirs.id, "nope"]})
    assert r.json() == {"claimed": [mine.id], "owned_elsewhere": [theirs.id],
                        "missing": [anon.id, "nope"]}
    assert store.get(anon.id).owner_id is None
    assert client.get(f"/jobs/{anon.id}",
                      headers={"X-Admin-Token": "s3cret"}).status_code == 200
    monkeypatch.setattr(auth, "anon_claims_open", lambda: True)
    assert client.get(f"/jobs/{anon.id}", headers=h).status_code == 200
    assert store.get(anon.id).owner_id == "user_a"


# ── the e2e stub ─────────────────────────────────────────────────────


def test_the_e2e_stub_drops_the_phase_2_switches(tmp_path):
    """A developer's shell must not switch the gate or the guard on, or
    name an owner, in the e2e stub: it starts with every one off."""
    import stub_server
    names = ("CLEO_ACCESS_GATE", "CLEO_COST_GUARD", "CLEO_OWNER_EMAILS",
             "CLEO_ANON_CLAIM_UNTIL", "CLEO_BETA_MINUTES", "CLEO_BETA_MONTHS",
             "CLEO_IDENTITY_TTL_S", "CLEO_GUARD_USD_PER_MIN",
             "CLEO_GUARD_DAY_FACTOR", "CLEO_GUARD_MONTH_FACTOR",
             "CLEO_GUARD_DAY_CEILING", "CLEO_GUARD_MONTH_CEILING",
             "CLEO_BREAKER_USD_PER_DAY")
    saved = dict(os.environ)
    try:
        os.environ.update({k: "1" for k in names})
        os.environ["CLEO_OWNER_EMAILS"] = "owner@example.com"
        stub_server._prepare_env(argparse.Namespace(
            web_origin="http://localhost:3501", auth=False), tmp_path)
        assert [k for k in names if k in os.environ] == []
    finally:
        os.environ.clear()
        os.environ.update(saved)
