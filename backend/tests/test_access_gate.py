"""Phase 2 access gate (backend/access.py, plan §5.5, D3, D4, D9), end to
end with real identities (a fake Clerk), the owner list and the beta
list — no stubbed access functions: off is today; shadow meters signed-in
uploads, refuses nobody and records what "on" would refuse; on refuses
paid work without a sign-in (fail closed, also with accounts off) or
without access, before any byte moves, at every way paid work starts.
Placeholder addresses only."""
from __future__ import annotations

import json
import re
import time
import types
import urllib.error

import pytest

import backend.main as M
from backend import access, accounts, exports, identity, provider_keys
from backend import storage
from backend import doc as D
from backend import worker as task_worker
from backend.auth import User
from backend.jobs import DEFAULT_PLAN, store
from conftest import add_sub

BETA = "beta@example.com"
NOBODY = "nobody@example.com"
UNITS = [{"start": 0.2, "end": 0.6, "text": "Hello"},
         {"start": 0.6, "end": 1.0, "text": "world."}]
WORDS = [{"text": t, "start": s, "end": e} for t, s, e in [
    ("we", 0.0, 0.4), ("are", 0.5, 0.9), ("back", 5.0, 5.4),
    ("again", 5.5, 5.9)]]


@pytest.fixture
def probe(monkeypatch):
    """Probed length of the next form uploads (seconds)."""
    box = {"seconds": 60.0}
    monkeypatch.setattr(M, "_probe_duration", lambda path: box["seconds"])
    return box


@pytest.fixture
def r2_calls(monkeypatch):
    """What reached R2 from an init or a presign (nothing may, before the
    access check answers)."""
    calls: list[str] = []
    real_create, real_presign = storage.mpu_create, storage.presign_upload

    def create(*a, **k):
        calls.append("init")
        return real_create(*a, **k)

    def presign(**k):
        calls.append("presign")
        return real_presign(**k)
    monkeypatch.setattr(storage, "mpu_create", create)
    monkeypatch.setattr(storage, "presign_upload", presign)
    return calls


@pytest.fixture
def people(fake_clerk, beta_add):
    """user_n: a verified address on no list; user_b: an approved one
    (its grant starts at its first sign-in); user_u: the approved address,
    unverified."""
    fake_clerk.set("user_n", NOBODY)
    fake_clerk.set("user_b", BETA)
    fake_clerk.set("user_u", BETA, verified=False)
    beta_add(BETA)
    return fake_clerk


def _upload(client, headers=None):
    return client.post("/jobs", headers=headers or {},
                       data={"settings": "{}", "filename": "v.mp4"},
                       files={"file": ("v.mp4", b"x" * 100, "video/mp4")})


def _presign(client, headers=None, duration=None):
    body = {"filename": "a.mp4", "size": 1234}
    if duration is not None:
        body["duration"] = duration
    return client.post("/uploads/presign", headers=headers or {}, json=body)


def _init(client, headers=None):
    return client.post("/uploads/multipart/init", headers=headers or {},
                       json={"filename": "a.mp4", "content_type": "video/mp4",
                             "size": 1234})


def _code(r):
    return r.status_code, r.json()["code"]


def _put(r2, key):
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"x" * 100)


def _stored(r2, key):
    return r2.list_objects_v2(Bucket=storage.bucket(),
                              Prefix=key).get("KeyCount", 0) == 1


def _review_job(owner=None):
    """A job in review: exportable, with an edit doc (span)."""
    job = store.create(None, {}, filename="take.mov", owner_id=owner)
    segs = [(0.0, 1.0), (5.0, 6.0)]
    store.update(job.id, status="awaiting_review", segments=segs,
                 duration=6.0, subtitles=[dict(u) for u in UNITS],
                 language="en", mezz_key=f"jobs/{job.id}/mezz.mp4",
                 render_gen=0,
                 doc=D.build_doc(D.words_from_transcript(WORDS), "en", {}),
                 analysis_segments_hash=exports.segments_hash(segs))
    return store.get(job.id)


def _render(client, job_id, headers=None):
    return client.post(f"/jobs/{job_id}/render", headers=headers or {},
                       json={"subtitles": UNITS, "client": "v2"})


def _span(client, job_id, headers=None):
    M._SPAN_RATE._events.clear()
    return client.post(f"/jobs/{job_id}/transcribe-span",
                       headers=headers or {},
                       json={"start": 1.2, "end": 4.6, "base_rev": 0.0,
                             "rev": 1727700000001})


def _shadow_events():
    return [e["data"] for e in store.events(0, kinds=("access_shadow",))]


# ── off: today ───────────────────────────────────────────────────────


def test_off_changes_nothing(client, people, auth_on, bearer, probe,
                             monkeypatch):
    """CLEO_ACCESS_GATE unset (production): anonymous uploads as today;
    with accounts on, signed-in uploads as today — nothing metered,
    nobody refused, no event, and Clerk is never asked."""
    monkeypatch.delenv("CLERK_ISSUER")
    assert access.gate() == "off"
    assert _upload(client).status_code == 200
    monkeypatch.setenv("CLERK_ISSUER", "https://clerk.test.example")
    r = _upload(client, bearer("user_n"))
    assert r.status_code == 200
    assert accounts.get_usage(r.json()["job_id"]) is None
    assert _shadow_events() == [] and people.calls == []


def test_anonymous_production_never_opens_the_accounts_database(
        client, probe, r2, monkeypatch, capsys):
    """Every switch at its default and accounts off (production today):
    the paid-work paths ask nothing of the accounts database — no
    identity, no grant, no entitlement — and answer as before."""
    def no_db():
        raise AssertionError("the accounts database was opened")
    monkeypatch.setattr(accounts, "_db", no_db)
    assert client.get("/me").json() == {"auth_enabled": False}
    assert _presign(client).status_code == 200
    r = _upload(client)
    assert r.status_code == 200, r.text
    job = _review_job()
    monkeypatch.setattr(M, "_promote_spec", lambda *a: False)
    assert access.config_problem() is None
    assert M._spec_allowed(None) in (True, False)
    assert client.get(f"/jobs/{job.id}").status_code == 200
    access.check(None, "render")
    access.upload_soft_check(None, 60.0)
    assert not access.limits_exempt(None) and not access.is_owner(None)
    access.log_status()
    # the startup line of a gate switched without accounts: no beta counts
    monkeypatch.setenv("CLEO_ACCESS_GATE", "shadow")
    capsys.readouterr()
    access.log_status()
    out = capsys.readouterr().out
    assert out.startswith("[access] gate=shadow") and "beta" not in out


# ── shadow: metered, nobody refused, would-be refusals recorded ─────


def test_shadow_meters_and_records_without_refusing(client, people, auth_on,
                                                    bearer, probe, r2, gate):
    gate("shadow")
    h = bearer("user_n")
    assert _presign(client, h).status_code == 200
    r = _upload(client, h)
    assert r.status_code == 200
    usage = accounts.get_usage(r.json()["job_id"])
    assert (usage["seconds_billed"], usage["beta_seconds"]) == (60, 0.0)
    events = _shadow_events()
    assert [(e["action"], e["code"], e["status"]) for e in events] == [
        ("upload", "no_access", 403)] * 2
    who = {e["who"] for e in events}
    assert len(who) == 1 and re.fullmatch(r"[0-9a-f]{12}", who.pop())
    assert all("user_n" not in str(e) for e in events)


def test_shadow_records_a_would_be_quota_refusal(client, people, auth_on,
                                                 bearer, r2, gate,
                                                 monkeypatch):
    """A beta user with fewer minutes left than the video: "on" would
    answer 402 quota_exceeded — in shadow it goes through, recorded."""
    gate("shadow")
    monkeypatch.setenv("CLEO_BETA_MINUTES", "1")
    h = bearer("user_b")
    assert client.get("/me", headers=h).status_code == 200   # signs in
    assert _presign(client, h, duration=30).status_code == 200
    assert _shadow_events() == []
    assert _presign(client, h, duration=61).status_code == 200
    assert [(e["action"], e["code"]) for e in _shadow_events()] == [
        ("upload", "quota_exceeded")]


def test_shadow_without_sign_in_records_and_lets_through(client, r2, gate):
    gate("shadow")
    assert _presign(client).status_code == 200
    assert [(e["code"], e["who"]) for e in _shadow_events()] == [
        ("auth_required", "anon")]


def test_shadow_events_are_capped(people, auth_on, gate, monkeypatch):
    gate("shadow")
    monkeypatch.setattr(access, "_SHADOW_EVENTS_PER_MIN", 3)
    for _ in range(5):
        access.check(User(id="user_n"), "render")
    assert len(_shadow_events()) == 3


# ── on: no sign-in fails closed (D4) ─────────────────────────────────


def test_on_without_sign_in_refuses_paid_work_everywhere(client, r2,
                                                         r2_calls, gate,
                                                         monkeypatch):
    """The gate on while accounts are off (CLERK_ISSUER removed by
    mistake): every way paid work starts answers 401 — before any R2
    call, the upload deleted, no job row; the admin token signs nobody
    in. Viewing a project stays as it is."""
    gate("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    assert _code(_presign(client)) == (401, "auth_required")
    assert _code(_init(client)) == (401, "auth_required")
    assert _code(_presign(client, {"X-Admin-Token": "s3cret"})) == (
        401, "auth_required")
    key = "uploads/" + "ab" * 16 + ".mp4"
    _put(r2, key)
    r = client.post("/jobs", data={"settings": "{}", "storage_key": key})
    assert _code(r) == (401, "auth_required")
    assert not _stored(r2, key)
    assert _code(_upload(client)) == (401, "auth_required")
    assert store.list_all() == [] and r2_calls == []
    job = _review_job()
    assert client.get(f"/jobs/{job.id}").status_code == 200
    assert _code(_render(client, job.id)) == (401, "auth_required")
    assert _code(_span(client, job.id)) == (401, "auth_required")
    assert store.get(job.id).status == "awaiting_review"
    assert access.config_problem() == "auth_off"


# ── on: signed in without access ─────────────────────────────────────


def test_on_refuses_an_account_without_access_before_any_byte(
        client, people, auth_on, bearer, r2, r2_calls, gate, monkeypatch):
    gate("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    for user in ("user_n", "user_u"):        # unlisted, unverified
        h = bearer(user)
        assert _code(_presign(client, h)) == (403, "no_access")
        assert _code(_init(client, h)) == (403, "no_access")
        key = f"uploads/{user}/" + "cd" * 16 + ".mp4"
        _put(r2, key)
        r = client.post("/jobs", headers=h,
                        data={"settings": "{}", "storage_key": key})
        assert _code(r) == (403, "no_access")
        assert not _stored(r2, key)
        assert _code(_upload(client, h)) == (403, "no_access")
    assert store.list_all() == [] and r2_calls == []
    # the unverified address's sign-ins didn't start the grant
    assert accounts.beta_get(BETA)["activated_at"] is None


def test_a_claimed_old_project_can_be_viewed_not_exported(client, people,
                                                          auth_on, bearer,
                                                          gate):
    """D9: claiming an anonymous project of the open beta gives it to the
    account — view, edit, download — but no paid work without access:
    no export, no span re-transcription, no speculative render."""
    gate("on")
    job = _review_job()
    h = bearer("user_n")
    assert client.get(f"/jobs/{job.id}", headers=h).status_code == 200
    assert store.get(job.id).owner_id == "user_n"
    assert _code(_render(client, job.id, h)) == (403, "no_access")
    assert _code(_span(client, job.id, h)) == (403, "no_access")
    assert store.get(job.id).status == "awaiting_review"
    assert M._spec_allowed("user_n") is False
    assert client.get("/jobs", headers=h).status_code == 200


def test_on_with_billing_on_answers_the_paywall(client, people, enforce,
                                                bearer, gate):
    """D3: with billing on the same situation is the paywall's 402."""
    gate("on")
    r = _presign(client, bearer("user_n"))
    assert r.status_code == 402
    assert r.json()["detail"] == {"code": "subscription_required"}


# ── on: with access ──────────────────────────────────────────────────


def test_on_lets_an_approved_address_upload_on_its_grant(client, people,
                                                         auth_on, bearer,
                                                         probe, r2, gate):
    gate("on")
    h = bearer("user_b")
    assert _presign(client, h).status_code == 200      # first sign-in
    row = accounts.beta_get(BETA)
    assert row["activated_at"] is not None and row["user_id"] == "user_b"
    r = _upload(client, h)
    assert r.status_code == 200, r.text
    job = store.get(r.json()["job_id"])
    assert job.plan == DEFAULT_PLAN
    usage = accounts.get_usage(job.id)
    assert (usage["seconds_billed"], usage["beta_seconds"],
            usage["grant_id"]) == (60, 60.0, row["grant_id"])
    assert M._spec_allowed("user_b") is True


def test_on_lets_a_plan_upload(client, people, auth_on, bearer, probe, gate):
    gate("on")
    add_sub(user_id="user_n", plan="pro", period_start=time.time() - 60)
    r = _upload(client, bearer("user_n"))
    assert r.status_code == 200, r.text
    job = store.get(r.json()["job_id"])
    assert job.plan == "pro"
    usage = accounts.get_usage(job.id)
    assert (usage["beta_seconds"], usage["grant_id"]) == (0.0, None)


def test_on_enforces_the_minutes(client, people, auth_on, bearer, probe,
                                 r2, gate, monkeypatch):
    """The gate on enforces the minutes (billing off): 402 quota_exceeded
    with resets_at at the soft check and at the binding charge."""
    gate("on")
    monkeypatch.setenv("CLEO_BETA_MINUTES", "1")
    h = bearer("user_b")
    r = _presign(client, h, duration=61)
    assert _code(r) == (402, "quota_exceeded")
    grant = accounts.beta_grant(BETA)
    want = {"remaining_seconds": 60, "needed_seconds": 61,
            "resets_at": accounts.iso(grant.month()[1])}
    assert r.json()["params"] == want
    probe["seconds"] = 61
    r = _upload(client, h)
    assert _code(r) == (402, "quota_exceeded")
    assert r.json()["params"] == want
    probe["seconds"] = 60
    assert _upload(client, h).status_code == 200


# ── the deferred charge (length unknown at POST /jobs) ──────────────


def _gate_of(which, job):
    if which == "api":
        return M._length_gate(store.get(job.id), "in.mov", lambda *a: None)
    ctx = types.SimpleNamespace(fence_ok=lambda: True)
    return task_worker._length_gate(ctx, store.get(job.id), "in.mov",
                                    lambda *a: None, measured=(90.0,))


@pytest.mark.parametrize("which", ["api", "worker"])
def test_a_deferred_charge_is_refused_as_a_job_error(which, people, auth_on,
                                                      gate, monkeypatch):
    """Charged in the length gate (the WP1 path and the task queue's
    worker): no access → the job's error no_access; too few minutes →
    quota_exceeded with resets_at; with access the plan is the job's."""
    gate("on")
    monkeypatch.setattr(M, "_probe_duration", lambda path: 90.0)

    def deferred(owner):
        return store.create(None, {"_measure_length": True,
                                   "_charge": "enforce"}, owner_id=owner)
    access.sign_in(User(id="user_n"))       # GET /me before the upload
    with pytest.raises(Exception) as e:
        _gate_of(which, deferred("user_n"))
    assert e.value.code == "no_access"
    access.sign_in(User(id="user_b"))
    monkeypatch.setenv("CLEO_BETA_MINUTES", "0.25")          # 15 s
    with pytest.raises(Exception) as e:
        _gate_of(which, deferred("user_b"))
    grant = accounts.beta_grant(BETA)
    assert (e.value.code, e.value.params) == ("quota_exceeded", {
        "remaining_seconds": 15, "needed_seconds": 90,
        "resets_at": accounts.iso(grant.month()[1])})
    monkeypatch.setenv("CLEO_BETA_MINUTES", "300")
    job = deferred("user_b")
    _gate_of(which, job)
    assert store.get(job.id).plan == DEFAULT_PLAN
    assert accounts.get_usage(job.id)["beta_seconds"] == 90.0


# ── the switch ───────────────────────────────────────────────────────


@pytest.mark.parametrize("raw,mode,problem", [
    (None, "off", None), ("", "off", None), ("off", "off", None),
    (" OFF ", "off", None), ("0", "off", None), ("false", "off", None),
    ("no", "off", None), ("shadow", "shadow", None),
    ("Shadow", "shadow", None), ("on", "on", None), ("1", "on", None),
    ("true", "on", None), ("yes", "on", None),
    ("enforce", "on", "gate_invalid"), ("shadoww", "on", "gate_invalid")])
def test_the_gate_switch_fails_closed(monkeypatch, raw, mode, problem):
    """Unset is off (production); a value that is none of the modes
    reads as on — fail closed — and GET /status says access_config."""
    if raw is None:
        monkeypatch.delenv("CLEO_ACCESS_GATE", raising=False)
    else:
        monkeypatch.setenv("CLEO_ACCESS_GATE", raw)
    assert access.gate() == mode
    assert (access.config_problem() == problem
            if problem else access.config_problem() in (None, "auth_off"))


# ── the settings: GET /status access_config, the startup line ───────


@pytest.mark.parametrize("env,problem", [
    ({}, None),
    ({"CLEO_ACCESS_GATE": "shadow"}, None),           # shadow, accounts off
    ({"CLEO_ACCESS_GATE": "on"}, "auth_off"),
    ({"CLEO_ACCESS_GATE": "on", "CLERK_ISSUER": "https://c.example"},
     "identity_unavailable"),
    ({"CLEO_ACCESS_GATE": "shadow", "CLERK_ISSUER": "https://c.example"},
     "identity_unavailable"),
    ({"CLEO_ACCESS_GATE": "on", "CLERK_ISSUER": "https://c.example",
      "CLERK_SECRET_KEY": "clerk-test-key"}, None),
    ({"CLEO_ACCESS_GATE": "on", "CLEO_AUTH_TEST": "1"}, None),
    ({"CLEO_OWNER_EMAILS": "owner@example.com"}, None),   # accounts off
    ({"CLEO_OWNER_EMAILS": "owner@example.com",
      "CLERK_ISSUER": "https://c.example"}, "identity_unavailable"),
    ({"CLEO_OWNER_EMAILS": "owner@example.com, not-an-address"},
     "owner_invalid"),
    ({"CLEO_ANON_CLAIM_UNTIL": "soon"}, "claim_until_invalid"),
    ({"CLEO_ACCESS_GATE": "enforce"}, "gate_invalid"),
])
def test_config_problems(monkeypatch, env, problem):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert access.config_problem() == problem
    if problem:
        assert problem in access.CONFIG_PROBLEMS


def test_a_config_problem_is_a_status_alert(monkeypatch, gate):
    gate("on")                                   # accounts off: auth_off
    assert "access_config" in M.status_alerts()
    monkeypatch.setenv("CLEO_ACCESS_GATE", "off")
    assert "access_config" not in M.status_alerts()


def test_a_refused_clerk_key_is_a_config_problem(monkeypatch, gate, auth_on):
    """A wrong key looks like nothing at all from outside: people sign in
    and are told the servers are busy. GET /status says so, once Clerk has
    refused twice; an answer of Clerk ends it."""
    gate("on")
    monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
    assert access.config_problem() is None
    answer = {"status": 401}

    def clerk(req, timeout):
        if answer["status"] != 200:
            raise urllib.error.HTTPError(req.full_url, answer["status"],
                                         "no", {}, None)
        return json.dumps({"object": "user", "id": "user_a",
                           "email_addresses": []}).encode()
    monkeypatch.setattr(identity, "_send", clerk)
    identity.lookup("user_a")
    assert access.config_problem() is None
    identity.lookup("user_a")
    assert access.config_problem() == "identity_refused"
    assert "identity_refused" in access.CONFIG_PROBLEMS
    assert "access_config" in M.status_alerts()
    answer["status"] = 200
    identity.lookup("user_a")
    assert access.config_problem() is None
    assert "access_config" not in M.status_alerts()


def test_a_refused_clerk_key_shows_before_anybody_signs_in(monkeypatch, gate,
                                                           auth_on):
    """The first evening with accounts on, GET /status said ALL_OK while
    Clerk refused the server: it came out when the first one tried. The
    hourly look at the key says it from the start; what Clerk answers for
    an account counts more."""
    asked = []

    def probe(provider, key):
        asked.append((provider, key))
        return "rejected"
    monkeypatch.setattr(provider_keys, "probe", probe)
    monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
    # Nothing is asked while accounts aren't used for access.
    assert access.config_problem() is None and asked == []
    gate("on")
    access.log_status()                     # the startup starts the look
    assert provider_keys.state("clerk", wait=True) == "rejected"
    assert asked == [("clerk", "clerk-test-key")]
    assert access.config_problem() == "identity_refused"
    assert "access_config" in M.status_alerts()
    monkeypatch.setattr(identity, "_send", lambda req, timeout: json.dumps(
        {"id": "user_a", "email_addresses": []}).encode())
    identity.lookup("user_a")
    assert access.config_problem() is None


@pytest.mark.parametrize("state", ["ok", "error"])
def test_a_key_that_is_taken_or_not_known_is_no_problem(monkeypatch, gate,
                                                        auth_on, state):
    gate("on")
    monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
    monkeypatch.setattr(provider_keys, "probe", lambda provider, key: state)
    assert provider_keys.state("clerk", wait=True) == state
    assert access.config_problem() is None


def test_the_startup_line_is_silent_while_everything_is_off(capsys):
    access.log_status()
    assert capsys.readouterr().out == ""


def test_the_startup_line_prints_numbers_only(capsys, auth_on, gate,
                                             owner_email, beta_add,
                                             monkeypatch):
    gate("shadow")
    monkeypatch.setenv("CLEO_ANON_CLAIM_UNTIL", "2999-01-01")
    now = time.time()
    beta_add("one@example.com")
    beta_add("two@example.com", now=now, activated_at=now)
    beta_add("three@example.com")
    accounts.beta_remove(["three@example.com"])
    from backend import billing
    billing.log_status()            # the startup calls this; it logs access
    out = capsys.readouterr().out
    line = [ln for ln in out.splitlines() if ln.startswith("[access]")]
    assert line == ["[access] gate=shadow, owner addresses: 1, identity: none, "
                    "beta: 1 active, 1 not signed in yet, 0 expired, "
                    "1 removed, claim window: open until 2999-01-01T00:00:00Z",
                    "[access] WARNING: access_config identity_unavailable: "
                    + access.CONFIG_PROBLEMS["identity_unavailable"]]
    assert "@" not in out


def test_shadow_events_tag_the_caller_like_upload_refusals(monkeypatch):
    """access_shadow's `who` is the keyed hash upload_refused rows carry
    (main._who): the admin overview counts accounts across both."""
    from backend.auth import SERVICE_USER
    for on in (False, True):
        if on:
            monkeypatch.setenv("CLEO_AUTH_TEST", "1")
        user = User(id="user_a")
        assert access._who(user) == M._who(user)
        assert access._who(user) != access._who(User(id="user_b"))
        assert access._who(None) == M._who(None) == "anon"
        assert access._who(SERVICE_USER) == M._who(SERVICE_USER) == "service"
