"""Phase 2 end to end (backend plan §7, WP4): the closed beta through the
HTTP API as the web app and the owner's dashboard drive it — nothing of
backend/access.py, guard.py or admin_api.py is stubbed:

* every switch at its default: production today, exactly (anonymous, the
  old daily cap; with accounts on nothing is metered or refused);
* shadow: nobody is refused, signed-in uploads are metered, and the
  owner's overview counts what "on" would have refused;
* on: the owner is unlimited; an address the owner approves through the
  admin API starts its grant at the first sign-in with it (D1 as the
  owner changed it): 300 minutes a grant month, grant month k from
  add_months(activated_at, k), for 12 months; a signed-in account
  without access gets 403 no_access before any byte moves; used-up
  minutes 402 quota_exceeded with resets_at; an account at its budget
  429 usage_limit; the breaker 503 beta_full_today; no sign-in 401
  auth_required; removing the address stops new paid work at once.

Signed in with test auth (`X-Test-User: <id>;email=<address>`: a
verified address); the owner is CLEO_OWNER_EMAILS' placeholder. Uploads
are form uploads with a faked probe (M._probe_duration), the analysis
never starts (conftest), exports render with test_ux11_exports' fake.
Placeholder addresses only."""
from __future__ import annotations

import math
import time

import pytest

import backend.main as M
from backend import access, accounts, errors, exports, identity, storage
from backend import doc as D
from backend import guard as G
from backend.db import ts
from backend.jobs import DEFAULT_PLAN, store
from conftest import OWNER_EMAIL
from test_ux11_exports import _env, _settled, render  # noqa: F401 (fixtures)

DAY = 86400.0
TOKEN = "admin-token-for-the-flow-tests"
PERSON = "person@example.com"
OTHER = "other@example.com"
STRANGER = "stranger@example.com"
UNITS = [{"start": 0.2, "end": 0.6, "text": "Hello"},
         {"start": 0.6, "end": 1.0, "text": "world."}]
WORDS = [{"text": t, "start": s, "end": e} for t, s, e in [
    ("we", 0.0, 0.4), ("are", 0.5, 0.9), ("back", 5.0, 5.4),
    ("again", 5.5, 5.9)]]


def who(user_id: str, address: str | None = None) -> dict[str, str]:
    """Test auth's sign-in: `address` as the account's verified primary
    address."""
    return {"X-Test-User": user_id + (f";email={address}" if address
                                      else "")}


OWNER = who("user_owner", OWNER_EMAIL)
PERSON_H = who("user_person", PERSON)
OTHER_H = who("user_other", OTHER)
STRANGER_H = who("user_stranger", STRANGER)


@pytest.fixture
def accounts_on(monkeypatch, owner_email):
    """Accounts on through test auth, the owner's placeholder address on
    CLEO_OWNER_EMAILS, the admin token set (GET /admin/capacity), and the
    breaker reading the ledger on every check (its 60 s cache would hide
    what a test books)."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    monkeypatch.setattr(G, "_BREAKER_TTL_S", 0.0)


@pytest.fixture
def probe(monkeypatch):
    """The probed length of the next form uploads (seconds)."""
    box = {"seconds": 60.0}
    monkeypatch.setattr(M, "_probe_duration", lambda path: box["seconds"])
    return box


@pytest.fixture
def r2_calls(monkeypatch):
    """What reached R2 from a multipart init or a presign."""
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


# ── helpers ──────────────────────────────────────────────────────────


def _answer(r) -> tuple[int, str | None]:
    return r.status_code, r.json().get("code")


def _presign(client, h=None, duration=None):
    body: dict = {"filename": "take.mp4", "size": 1234}
    if duration is not None:
        body["duration"] = duration
    return client.post("/uploads/presign", headers=h or {}, json=body)


def _init(client, h=None):
    return client.post("/uploads/multipart/init", headers=h or {},
                       json={"filename": "take.mp4",
                             "content_type": "video/mp4", "size": 1234})


def _upload(client, h=None):
    """A form upload (POST /jobs with the file: the length is probed)."""
    return client.post("/jobs", headers=h or {},
                       data={"settings": "{}", "filename": "take.mp4"},
                       files={"file": ("take.mp4", b"x" * 100, "video/mp4")})


def _uploaded(client, h) -> str:
    r = _upload(client, h)
    assert r.status_code == 200, r.text
    return r.json()["job_id"]


def _me(client, h) -> dict:
    r = client.get("/me", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _admin(client, method, path, body=None, h=OWNER) -> dict:
    r = client.request(method, path, json=body, headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()


def _approve(client, *addresses, note=None) -> dict:
    body: dict = {"emails": list(addresses)}
    if note is not None:
        body["note"] = note
    return _admin(client, "POST", "/admin/beta", body)


def _beta_row(client, address) -> dict:
    rows = _admin(client, "GET", "/admin/beta")["emails"]
    return next(r for r in rows if r["email"] == address)


def _key(address) -> str:
    return identity.normalize_email(address)


def _set_beta(address, **fields) -> None:
    """Move a beta row's times (Unix seconds): a grant approved or first
    used at another time than now."""
    sets = ", ".join(f"{k} = ?" for k in fields)
    accounts._tx(lambda conn: conn.execute(
        f"UPDATE beta_emails SET {sets} WHERE email_norm = ?",
        (*[ts(v) for v in fields.values()], _key(address))))


def _set_usage_time(job_id, at) -> None:
    accounts._tx(lambda conn: conn.execute(
        "UPDATE usage SET created_at = ? WHERE job_id = ?",
        (ts(at), job_id)))


def _review_job(owner_id):
    """A job of `owner_id` in review: exportable."""
    job = store.create(None, {}, filename="take.mov", owner_id=owner_id)
    segs = [(0.0, 1.0), (5.0, 6.0)]
    store.update(job.id, status="awaiting_review", segments=segs,
                 duration=6.0, subtitles=[dict(u) for u in UNITS],
                 language="en", mezz_key=f"jobs/{job.id}/mezz.mp4",
                 render_gen=0,
                 doc=D.build_doc(D.words_from_transcript(WORDS), "en", {}),
                 analysis_segments_hash=exports.segments_hash(segs))
    return store.get(job.id)


def _export(client, job_id, h):
    return client.post(f"/jobs/{job_id}/render", headers=h,
                       json={"subtitles": UNITS, "client": "v2"})


def _iso(t) -> str | None:
    return accounts.iso(t)


def _refused(*codes) -> list[str]:
    """The upload_refused events' codes among `codes`, oldest first."""
    return [e["data"]["code"] for e in store.events(
        0, kinds=("upload_refused",)) if e["data"]["code"] in codes]


# ── every switch at its default: production today ───────────────────


def test_every_switch_at_its_default_is_production_today(client, r2, probe,
                                                         monkeypatch):
    """CLEO_ACCESS_GATE, CLEO_COST_GUARD and CLEO_OWNER_EMAILS unset —
    shipping phase 2 changes nothing. Accounts off: GET /me is
    {"auth_enabled": false} and nothing else, anonymous uploads go
    through, nothing is recorded, the owner's API answers 404, and the
    old daily spend cap is what refuses everybody alike. Accounts on as
    well (the next step of the switch-on): signed-in uploads are neither
    metered nor refused, GET /me only adds its access block, and the old
    cap still refuses everybody alike."""
    assert (access.gate(), G.mode()) == ("off", "off")
    assert not identity.owner_emails()
    assert client.get("/me").json() == {"auth_enabled": False}
    assert _presign(client).status_code == 200
    job_id = _uploaded(client, None)
    for path in ("/admin/overview", "/admin/beta", "/admin/users"):
        assert _answer(client.get(path)) == (404, "not_found")
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "5")
    store.record_event("spend", job_id, {"usd": 6.0, "stage": "analyze"})
    M._SPEND["at"] = float("-inf")
    r = _presign(client)
    assert (*_answer(r), r.headers["Retry-After"]) == (
        503, "beta_full_today", "3600")
    assert store.events(0, kinds=("access_shadow", "guard_shadow")) == []

    # accounts on, every phase 2 switch still at its default
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    a = who("user_a", "a@example.com")
    assert _answer(_presign(client, a)) == (503, "beta_full_today")
    monkeypatch.delenv("CLEO_SPEND_CAP_USD_PER_DAY")
    M._SPEND["at"] = float("-inf")
    job_id = _uploaded(client, a)
    assert accounts.get_usage(job_id) is None
    assert store.get(job_id).plan == DEFAULT_PLAN
    me = _me(client, a)
    assert me["access"] == {"gate": "off", "can_process": True,
                            "sources": [], "owner": False, "beta": None}
    assert (me["admin"], me["minutes"]) == (False, None)
    assert _answer(client.get("/admin/overview", headers=a)) == (
        404, "not_found")
    assert store.events(0, kinds=("access_shadow", "guard_shadow")) == []


# ── shadow: nobody refused, counted for the owner ───────────────────


def test_shadow_refuses_nobody_and_the_owner_sees_what_on_would(
        client, accounts_on, r2, probe, gate, guard, spent, monkeypatch):
    """The gate and the guard in shadow (step B of the switch-on): every
    upload goes through and is metered; what "on" would refuse — an
    account without access, a video longer than the minutes left, an
    account at its budget — is recorded and counted in the owner's
    overview (its shadow_refusals warning). Then on: the same requests
    are refused."""
    gate("shadow")
    guard("shadow")
    monkeypatch.setenv("CLEO_BETA_MINUTES", "1")        # 60 s a month
    assert _approve(client, PERSON)["added"] == 1
    assert _me(client, PERSON_H)["access"]["beta"]["active"] is True

    assert _presign(client, STRANGER_H).status_code == 200
    job_id = _uploaded(client, STRANGER_H)
    assert accounts.get_usage(job_id)["seconds_billed"] == 60
    assert _presign(client, PERSON_H, duration=61).status_code == 200
    # A minute's budgets: 0.075 USD a day, 0.15 USD in 30 days.
    spent("user_person", 0.1, ago=60)
    assert _presign(client, PERSON_H, duration=30).status_code == 200

    access_codes = sorted(e["data"]["code"] for e in store.events(
        0, kinds=("access_shadow",)))
    assert access_codes == ["no_access", "no_access", "quota_exceeded"]
    guard_scopes = [e["data"]["scope"] for e in store.events(
        0, kinds=("guard_shadow",))]
    assert guard_scopes == ["day"]
    body = _admin(client, "GET", "/admin/overview")
    assert body["switches"]["access_gate"] == "shadow"
    assert body["switches"]["cost_guard"] == "shadow"
    assert body["access"]["shadow_refusals_24h"] == 3
    assert body["access"]["shadow_by_code_24h"] == [
        {"code": "no_access", "count": 2},
        {"code": "quota_exceeded", "count": 1}]
    assert body["guard"]["shadow_refusals_24h"] == 1
    assert {"code": "shadow_refusals", "level": "warn", "count": 4} \
        in body["warnings"]
    assert _refused("no_access", "quota_exceeded", "usage_limit") == []

    gate("on")
    guard("on")
    assert _answer(_presign(client, STRANGER_H)) == (403, "no_access")
    assert _answer(_presign(client, PERSON_H, duration=30)) == (
        429, "usage_limit")


# ── on: the closed beta from the approval to the removal ────────────


def test_the_closed_beta_from_approval_to_removal(client, accounts_on, r2,
                                                  r2_calls, probe, gate,
                                                  guard, monkeypatch):
    """The owner approves an address through the dashboard's API; the
    grant starts at that person's first sign-in (not at the approval):
    300 minutes in the grant month from it, 12 months from it. Their
    upload counts against it (GET /me and the owner's lists agree); an
    account without access is refused before any byte moves; the owner
    uploads without a limit; removing the address refuses the person's
    next upload at once, while their video keeps going."""
    gate("on")
    guard("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")

    me = _me(client, OWNER)
    assert me["access"] == {"gate": "on", "can_process": True,
                            "sources": ["owner"], "owner": True,
                            "beta": None}
    assert me["admin"] is True
    assert me["minutes"]["unlimited"] is True
    assert (me["minutes"]["limit_seconds"], me["minutes"]["buckets"]) == (
        None, [])

    got = _approve(client, PERSON, "not an address", note="wave 1")
    assert (got["added"], got["reactivated"], got["already"],
            got["invalid"]) == (1, 0, 0, [{"index": 1}])
    row = _beta_row(client, PERSON)
    assert (row["status"], row["activated_at"], row["until"],
            row["signed_in"], row["month"], row["note"]) == (
        "pending", None, None, False, None, "wave 1")
    # approved 40 days ago: the add date doesn't start the months
    added = time.time() - 40 * DAY
    _set_beta(PERSON, added_at=added)

    me = _me(client, PERSON_H)                         # the first sign-in
    act = accounts.beta_get(_key(PERSON))["activated_at"]
    assert time.time() - 60 < act <= time.time()
    until = accounts.add_months(act, 12)
    assert _iso(until) != _iso(accounts.add_months(added, 12))
    assert me["access"] == {
        "gate": "on", "can_process": True, "sources": ["beta"],
        "owner": False,
        "beta": {"active": True, "activated_at": _iso(act),
                 "until": _iso(until), "minutes_per_month": 300.0}}
    assert me["admin"] is False
    month = (_iso(act), _iso(accounts.add_months(act, 1)))
    m = me["minutes"]
    assert (m["limit_seconds"], m["used_seconds"], m["remaining_seconds"],
            m["unlimited"]) == (18000, 0, 18000, False)
    assert (m["period_start"], m["period_end"]) == month
    assert [b["kind"] for b in m["buckets"]] == ["beta"]
    row = _beta_row(client, PERSON)
    assert (row["status"], row["activated_at"], row["until"],
            row["signed_in"]) == ("active", _iso(act), _iso(until), True)
    assert (row["month"]["start"], row["month"]["end"],
            row["month"]["used_seconds"],
            row["month"]["limit_seconds"]) == (*month, 0, 18000)

    # an upload of a minute: the person's minutes drop, everywhere alike
    job_id = _uploaded(client, PERSON_H)
    assert store.get(job_id).plan == DEFAULT_PLAN
    usage = accounts.get_usage(job_id)
    assert (usage["seconds_billed"], usage["beta_seconds"],
            usage["grant_id"]) == (
        60, 60.0, accounts.beta_get(_key(PERSON))["grant_id"])
    m = _me(client, PERSON_H)["minutes"]
    assert (m["used_seconds"], m["remaining_seconds"], m["used"],
            m["remaining"]) == (60, 17940, 1.0, 299.0)
    assert _beta_row(client, PERSON)["month"]["used_seconds"] == 60

    # signed in, not approved: refused before anything reaches R2
    me = _me(client, STRANGER_H)
    assert me["access"]["can_process"] is False
    assert (me["access"]["sources"], me["minutes"]) == ([], None)
    assert _answer(_presign(client, STRANGER_H)) == (403, "no_access")
    assert _answer(_init(client, STRANGER_H)) == (403, "no_access")
    key = "uploads/user_stranger/" + "ab" * 16 + ".mp4"
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"x" * 100)
    r = client.post("/jobs", headers=STRANGER_H,
                    data={"settings": "{}", "storage_key": key})
    assert _answer(r) == (403, "no_access")
    assert r2.list_objects_v2(Bucket=storage.bucket(),
                              Prefix=key).get("KeyCount", 0) == 0
    assert _answer(_upload(client, STRANGER_H)) == (403, "no_access")
    assert [j.owner_id for j in store.list_all()] == ["user_person"]
    assert r2_calls == []

    # the owner: no limit, still recorded, the best plan
    probe["seconds"] = 1700.0
    owner_job = _uploaded(client, OWNER)
    assert store.get(owner_job).plan == "studio"
    usage = accounts.get_usage(owner_job)
    assert (usage["seconds_billed"], usage["beta_seconds"],
            usage["grant_id"]) == (1700, 0.0, None)
    m = _me(client, OWNER)["minutes"]
    assert (m["unlimited"], m["used_seconds"]) == (True, 1700)

    users = _admin(client, "GET", "/admin/users?sort=created")
    rows = {u["id"]: u for u in users["users"]}
    assert users["counts"] == {"all": 3, "owner": 1, "plan": 0, "beta": 1,
                               "none": 1}
    assert rows["user_owner"]["access"] == {"sources": ["owner"],
                                            "beta_until": None}
    assert rows["user_owner"]["minutes"]["unlimited"] is True
    assert rows["user_person"]["access"] == {"sources": ["beta"],
                                             "beta_until": _iso(until)}
    pm = rows["user_person"]["minutes"]
    assert (pm["used_seconds"], pm["limit_seconds"],
            pm["remaining_seconds"], pm["period_end"]) == (
        60, 18000, 17940, month[1])
    assert rows["user_person"]["budget"]["day_usd"] == 22.5
    assert rows["user_person"]["budget"]["month_usd"] == 45.0
    assert rows["user_stranger"]["access"]["sources"] == []
    assert rows["user_stranger"]["minutes"] is None
    assert rows["user_person"]["email"] == PERSON

    # removed: new paid work stops at once, the running video goes on
    got = _admin(client, "POST", "/admin/beta/remove", {"emails": [PERSON]})
    assert (got["removed"], got["not_found"]) == (1, 0)
    assert _answer(_presign(client, PERSON_H)) == (403, "no_access")
    me = _me(client, PERSON_H)
    assert me["access"]["can_process"] is False
    assert (me["access"]["sources"], me["access"]["beta"],
            me["minutes"]) == ([], None, None)
    assert store.get(job_id).status != "error"
    assert accounts.get_usage(job_id)["refunded"] in (False, 0)

    body = _admin(client, "GET", "/admin/overview")
    assert body["switches"] == {"auth": "test", "access_gate": "on",
                                "cost_guard": "on", "billing": "off"}
    assert body["identity"]["owner_configured"] is True
    assert body["beta"]["removed"] == 1 and body["beta"]["active"] == 0
    assert body["users"] == {"total": 3, "seen_7d": 3, "with_access": 1}
    assert body["access"]["shadow_refusals_24h"] == 0
    assert not [w for w in body["warnings"]
                if w["code"] in ("access_config", "guard_off")]
    assert body["unavailable"] == []
    # the stranger's four tries and the person's one after the removal
    assert _refused("no_access") == ["no_access"] * 5
    capacity = client.get("/admin/capacity",
                          headers={"X-Admin-Token": TOKEN}).json()
    assert capacity["refusals"]["by_code"]["24h"]["no_access"] == 5


def test_grant_months_start_at_the_first_sign_in(client, accounts_on, r2,
                                                 probe, gate):
    """D1 as the owner changed it: an approved address counts nothing
    until its first sign-in; from then grant month k runs from
    add_months(activated_at, k) to add_months(activated_at, k + 1) with
    300 new minutes each, and the grant ends at add_months(activated_at,
    12). Approved again after that, the next sign-in starts a new grant
    under the same grant id."""
    gate("on")
    _approve(client, PERSON)
    grant_id = accounts.beta_get(_key(PERSON))["grant_id"]
    _set_beta(PERSON, added_at=time.time() - 100 * DAY)
    assert accounts.beta_grant(_key(PERSON)) is None        # pending

    me = _me(client, PERSON_H)
    act = accounts.beta_get(_key(PERSON))["activated_at"]
    assert me["access"]["beta"]["until"] == _iso(accounts.add_months(act, 12))
    job_id = _uploaded(client, PERSON_H)
    assert _me(client, PERSON_H)["minutes"]["used_seconds"] == 60

    # a grant month later: 300 new minutes
    act = accounts.add_months(time.time(), -1) - 3600
    _set_beta(PERSON, activated_at=act)
    _set_usage_time(job_id, act + 60)
    m = _me(client, PERSON_H)["minutes"]
    month = (_iso(accounts.add_months(act, 1)),
             _iso(accounts.add_months(act, 2)))
    assert (m["period_start"], m["period_end"]) == month
    assert (m["used_seconds"], m["remaining_seconds"]) == (0, 18000)
    row = _beta_row(client, PERSON)
    assert (row["month"]["start"], row["month"]["end"],
            row["month"]["used_seconds"]) == (*month, 0)
    assert _presign(client, PERSON_H, duration=600).status_code == 200

    # twelve grant months later: over
    act = accounts.add_months(time.time(), -12) - 3600
    _set_beta(PERSON, activated_at=act)
    me = _me(client, PERSON_H)
    assert me["access"]["can_process"] is False
    assert me["access"]["beta"] == {
        "active": False, "activated_at": _iso(act),
        "until": _iso(accounts.add_months(act, 12)),
        "minutes_per_month": 300.0}
    assert me["minutes"] is None
    assert _answer(_presign(client, PERSON_H)) == (403, "no_access")
    assert _beta_row(client, PERSON)["status"] == "expired"

    # approved again: pending until the next sign-in, the same grant
    assert _approve(client, PERSON)["reactivated"] == 1
    row = _beta_row(client, PERSON)
    assert (row["status"], row["until"], row["signed_in"]) == (
        "pending", None, False)
    assert _answer(_presign(client, STRANGER_H)) == (403, "no_access")
    me = _me(client, PERSON_H)
    new = accounts.beta_get(_key(PERSON))
    assert new["grant_id"] == grant_id
    assert me["access"]["beta"]["until"] == _iso(
        accounts.add_months(new["activated_at"], 12))
    assert me["minutes"]["remaining_seconds"] == 18000


# ── on: the refusals ─────────────────────────────────────────────────


def test_used_up_minutes_answer_402_quota_exceeded(client, accounts_on, r2,
                                                   probe, gate, monkeypatch):
    """Fewer minutes left than the video: 402 quota_exceeded with what is
    left, what was needed and resets_at — the next grant month's start —
    at presign (before the bytes) and at the binding charge of POST
    /jobs; in the grant's last month no resets_at (no new minutes come,
    the grant ends)."""
    gate("on")
    monkeypatch.setenv("CLEO_BETA_MINUTES", "3")          # 180 s a month
    _approve(client, PERSON)
    _me(client, PERSON_H)
    act = accounts.beta_get(_key(PERSON))["activated_at"]
    probe["seconds"] = 105.0
    _uploaded(client, PERSON_H)
    want = {"remaining_seconds": 75, "needed_seconds": 76,
            "resets_at": _iso(accounts.add_months(act, 1))}
    r = _presign(client, PERSON_H, duration=76)
    assert (_answer(r), r.json()["params"]) == ((402, "quota_exceeded"),
                                                 want)
    probe["seconds"] = 76.0
    jobs_before = len(store.list_all())
    r = _upload(client, PERSON_H)
    assert (_answer(r), r.json()["params"]) == ((402, "quota_exceeded"),
                                                 want)
    assert len(store.list_all()) == jobs_before
    probe["seconds"] = 75.0
    _uploaded(client, PERSON_H)
    r = _presign(client, PERSON_H, duration=1)
    assert _answer(r) == (402, "quota_exceeded")
    assert r.json()["params"]["remaining_seconds"] == 0
    assert _me(client, PERSON_H)["minutes"]["remaining_seconds"] == 0

    # the grant's last month: nothing renews
    act = accounts.add_months(time.time(), -11) - 3600
    _set_beta(PERSON, activated_at=act)
    accounts._tx(lambda conn: conn.execute(
        "UPDATE usage SET created_at = ?", (ts(time.time() - 60),)))
    r = _presign(client, PERSON_H, duration=1)
    assert _answer(r) == (402, "quota_exceeded")
    assert "resets_at" not in r.json()["params"]
    assert _me(client, PERSON_H)["minutes"]["period_end"] == _iso(
        accounts.add_months(act, 12))


def test_an_account_at_its_budget_gets_429_usage_limit(
        client, accounts_on, r2, probe, gate, guard, spent, render):
    """The guard on: an approved account whose provider spend of the last
    24 h reached its budget (a beta account: 22.50 USD) gets 429
    usage_limit — scope day, resets_at when that spend leaves the 24 h,
    Retry-After — for uploads and exports, while another approved
    account goes on and the owner is never refused. The owner's lists
    show who is at a budget."""
    gate("on")
    guard("on")
    _approve(client, PERSON, OTHER)
    for h in (PERSON_H, OTHER_H, OWNER):
        _me(client, h)
    row = spent("user_person", 22.5, ago=3600)
    spent("user_other", 12.0, ago=3600)
    spent("user_owner", 900.0, ago=3600)
    resets = math.floor(row["at"] + DAY) + 1      # it has left the 24 h
    want = {"scope": "day", **errors.resets_at_param(resets)}
    for r in (_presign(client, PERSON_H), _upload(client, PERSON_H),
              _export(client, _review_job("user_person").id, PERSON_H)):
        assert (_answer(r), r.json()["params"]) == ((429, "usage_limit"),
                                                     want)
        assert abs(int(r.headers["Retry-After"]) - (resets - time.time())) \
            <= 5
    assert render.calls == []

    assert _presign(client, OTHER_H).status_code == 200
    _uploaded(client, OTHER_H)
    other_job = _review_job("user_other")
    assert _export(client, other_job.id, OTHER_H).status_code == 200
    assert _settled(other_job.id, "done")
    assert _presign(client, OWNER).status_code == 200
    _uploaded(client, OWNER)

    rows = {u["id"]: u for u in
            _admin(client, "GET", "/admin/users")["users"]}
    assert rows["user_person"]["budget"] == {
        "day_usd": 22.5, "month_usd": 45.0, "day_pct": 100.0,
        "month_pct": 50.0, "limited_until": want["resets_at"]}
    assert rows["user_other"]["budget"]["limited_until"] is None
    assert rows["user_other"]["budget"]["day_pct"] == round(
        100 * 12.0 / 22.5, 1)
    assert rows["user_owner"]["budget"]["day_usd"] is None
    body = _admin(client, "GET", "/admin/overview")
    assert (body["guard"]["users_at_limit"],
            body["guard"]["users_over_half"]) == (1, 2)
    assert {"code": "user_at_limit", "level": "warn", "count": 1} \
        in body["warnings"]


def test_the_breaker_answers_503_beta_full_today(
        client, accounts_on, r2, probe, gate, guard, spent, render,
        monkeypatch):
    """The guard on: from 100 USD of provider spend in 24 h (anonymous
    jobs' included; the owner's and the cost tests' left out) new
    uploads get 503 beta_full_today, exports go on up to twice that; the
    owner is never refused. GET /status says spend_cap, the overview
    shows the breaker; CLEO_BREAKER_USD_PER_DAY=0 switches it off."""
    gate("on")
    guard("on")
    _approve(client, PERSON)
    _me(client, PERSON_H)
    _me(client, OWNER)
    spent(None, 99.5, ago=600)
    spent("user_owner", 500.0, ago=600)
    spent("user_cost_test", 50.0, ago=600, test=True)
    assert _presign(client, PERSON_H).status_code == 200
    spent(None, 0.5, ago=60)                               # 100 USD
    for r in (_presign(client, PERSON_H), _upload(client, PERSON_H)):
        assert (*_answer(r), r.headers["Retry-After"]) == (
            503, "beta_full_today", "3600")
    job = _review_job("user_person")
    assert _export(client, job.id, PERSON_H).status_code == 200
    assert _settled(job.id, "done")
    assert _presign(client, OWNER).status_code == 200
    _uploaded(client, OWNER)
    assert "spend_cap" in M.status_alerts()

    spent(None, 100.0, ago=60)                             # 200 USD
    store.update(job.id, status="awaiting_review")
    assert _answer(_export(client, job.id, PERSON_H)) == (
        503, "beta_full_today")
    owner_job = _review_job("user_owner")
    assert _export(client, owner_job.id, OWNER).status_code == 200
    assert _settled(owner_job.id, "done")
    breaker = _admin(client, "GET", "/admin/overview")["guard"]["breaker"]
    assert breaker == {"state": "all", "usd_24h": 200.0, "level_usd": 100.0}

    monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", "0")
    assert _presign(client, PERSON_H).status_code == 200


def test_without_a_sign_in_the_gate_on_answers_401(client, r2, r2_calls,
                                                   probe, gate,
                                                   monkeypatch):
    """The gate on: no sign-in, no paid work — 401 auth_required at every
    way an upload or an export starts, nothing reaches R2, no job is
    made. With accounts on that is the sign-in's own 401; with accounts
    off (CLERK_ISSUER removed by mistake) the gate fails closed, and
    GET /status says access_config. Opening a project stays as it was."""
    gate("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    job = _review_job(None)
    for accounts_mode in ("off", "on"):
        if accounts_mode == "on":
            monkeypatch.setenv("CLEO_AUTH_TEST", "1")
        for r in (_presign(client), _init(client), _upload(client),
                  _export(client, job.id, {})):
            assert _answer(r) == (401, "auth_required"), accounts_mode
    assert r2_calls == []
    assert [j.id for j in store.list_all()] == [job.id]
    assert store.get(job.id).status == "awaiting_review"
    monkeypatch.delenv("CLEO_AUTH_TEST")
    assert client.get(f"/jobs/{job.id}").status_code == 200
    assert access.config_problem() == "auth_off"
    assert "access_config" in M.status_alerts()
