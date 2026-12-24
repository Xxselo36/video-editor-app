"""The owner's admin API (backend/admin_api.py, backend plan §5.9, WP3):
who may call it (the owner's sign-in or the admin token; 401 / 404 for
everyone else), the beta list (add with dedupe by the matching key, at
most 50 addresses, invalid positions, notes of at most 200 characters;
re-add, remove, forget; the grant months from the first sign-in), the
accounts (minutes, provider USD windows, the guard's budgets, videos,
paging, sorting, the access filter), the overview (windows of the
dashboard's local day, the 30-day series, the ledger's start, the
guard's and the gate's numbers, warnings, the revenue placeholder), the
running and failed videos (deleted ones included, ours / the file's /
the account's), Cache-Control: no-store on every answer, a deny-list
over every answer, and log lines with counts only.

The access gate's owner and grants (WP1) and the cost guard (WP2) are
stubs here: access.is_owner / describe / owner_ids / gate and
guard.snapshot / user_spend are monkeypatched where a test needs an
answer. Placeholder addresses only (example.com)."""
from __future__ import annotations

import asyncio
import json
import math
import time
from datetime import timedelta, timezone

import pytest

import backend.main as M
from backend import (access, accounts, admin_api, contracts, errors, identity,
                     pg_backup)
from backend import guard as guard_mod
from backend.auth import User
from backend.db import ts
from backend.jobs import store
from conftest import add_sub

TOKEN = "admin-token-for-the-tests"
OWNER = "user_owner"
ADMIN = {"X-Admin-Token": TOKEN}
# 2026-12-19T10:00:00Z: a fixed "now" for the window arithmetic.
NOW = 1797674400.0
DAY = 86400.0
CET = timezone(timedelta(hours=1))

ROUTES = [
    ("GET", "/admin/overview", None),
    ("GET", "/admin/beta", None),
    ("POST", "/admin/beta", {"emails": ["person@example.com"]}),
    ("POST", "/admin/beta/remove", {"emails": ["person@example.com"]}),
    ("GET", "/admin/users", None),
    ("POST", "/admin/users/search", {"q": "a@example.com"}),
    ("GET", "/admin/jobs?view=running", None),
    ("GET", "/admin/jobs?view=failed", None),
]


def call(client, method, path, body=None, headers=None):
    return client.request(method, path, json=body, headers=headers or {})


def code_of(r):
    return r.json().get("code")


@pytest.fixture
def test_auth(monkeypatch):
    """Accounts on through test auth (X-Test-User signs a request in)."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")


@pytest.fixture
def owner(monkeypatch, test_auth):
    """Test auth on, and the account OWNER is the owner (access.is_owner
    and friends: WP1's, stubbed). Returns the owner's headers."""
    monkeypatch.setattr(access, "is_owner", lambda user: (
        user is not None and not user.is_service and user.id == OWNER))
    monkeypatch.setattr(access, "is_owner_id", lambda uid: uid == OWNER)
    monkeypatch.setattr(access, "owner_ids", lambda: {OWNER})
    return {"X-Test-User": OWNER}


def _job(owner_id=None, **fields):
    """A stored job with `fields` (owner_id None: anonymous)."""
    job = store.create(None, dict(fields.pop("settings", {})),
                       owner_id=owner_id)
    if fields:
        store.update(job.id, **fields)
    return store.get(job.id)


def _usage(job_id, user_id, seconds, at, *, grant=None, beta=None,
           refunded=False):
    """A usage row as the two-bucket charge (WP1) writes it."""
    accounts._tx(lambda conn: conn.execute(
        "INSERT INTO usage (job_id, user_id, seconds_billed, created_at, "
        "refunded, beta_seconds, grant_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (job_id, user_id, seconds, ts(at), refunded, beta, grant)))


def _spend(owner_id, usd, at, *, stage="analyze", test=False, railway=0.0,
           job_id=None):
    return store.record_spend({"at": at, "owner_id": owner_id,
                               "job_id": job_id, "stage": stage,
                               "usd_providers": usd, "usd_railway": railway,
                               "test": test})


# ── who may call ─────────────────────────────────────────────────────


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_who_may_call(client, monkeypatch, method, path, body):
    """Accounts off: 404 for everyone but the token (also a wrong one or
    one beyond ASCII: no sign-in exists to answer 401 for). Accounts on:
    no credentials 401 auth_required, a non-owner 404, the owner and the
    token 200, a token beyond ASCII a wrong token (401, never a 500);
    the token unset, the owner's session still opens every route."""
    r = call(client, method, path, body)
    assert (r.status_code, code_of(r)) == (404, "not_found")
    assert r.headers["cache-control"] == "no-store"
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    for wrong in ("nope", "töken".encode(), b"\xff\xfe"):
        r = call(client, method, path, body, {"X-Admin-Token": wrong})
        assert (r.status_code, code_of(r)) == (404, "not_found")
    r = call(client, method, path, body, ADMIN)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"

    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    monkeypatch.setattr(access, "is_owner",
                        lambda user: user.id == OWNER)
    r = call(client, method, path, body)
    assert (r.status_code, code_of(r)) == (401, "auth_required")
    assert r.headers["cache-control"] == "no-store"
    r = call(client, method, path, body, {"X-Test-User": "user_other"})
    assert (r.status_code, code_of(r)) == (404, "not_found")
    assert r.headers["cache-control"] == "no-store"
    r = call(client, method, path, body, {"X-Test-User": OWNER})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    assert call(client, method, path, body, ADMIN).status_code == 200
    for raw in ("töken".encode(), b"\xff\xfe", TOKEN.encode() + b"\xe9"):
        r = call(client, method, path, body, {"X-Admin-Token": raw})
        assert (r.status_code, code_of(r)) == (401, "auth_required")

    monkeypatch.delenv("CLEO_ADMIN_TOKEN")
    assert call(client, method, path, body,
                {"X-Test-User": OWNER}).status_code == 200
    r = call(client, method, path, body, ADMIN)
    assert (r.status_code, code_of(r)) == (401, "auth_required")


def test_a_clerk_session(client, monkeypatch, auth_on, bearer):
    """The owner's Clerk session token opens the routes; another
    account's is a 404, a bad token a 401."""
    monkeypatch.setattr(access, "is_owner", lambda user: user.id == OWNER)
    assert client.get("/admin/overview",
                      headers=bearer(OWNER)).status_code == 200
    r = client.get("/admin/overview", headers=bearer("user_someone"))
    assert (r.status_code, code_of(r)) == (404, "not_found")
    r = client.get("/admin/overview",
                   headers={"Authorization": "Bearer not-a-token"})
    assert (r.status_code, code_of(r)) == (401, "auth_required")


def test_the_owner_check_runs_off_the_loop_and_never_for_the_token(
        client, monkeypatch, test_auth):
    """access.is_owner may ask Clerk (blocking): it runs in the
    threadpool, with the signed-in user; the token's service user never
    gets there."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    asked: list = []

    def is_owner(user):
        try:
            asyncio.get_running_loop()
            on_loop = True
        except RuntimeError:
            on_loop = False
        asked.append((user.id, user.is_service, on_loop))
        return True
    monkeypatch.setattr(access, "is_owner", is_owner)
    assert client.get("/admin/beta", headers=ADMIN).status_code == 200
    assert asked == []
    assert client.get("/admin/beta",
                      headers={"X-Test-User": "user_b"}).status_code == 200
    assert asked == [("user_b", False, False)]


@pytest.mark.parametrize("path,field", [
    ("/admin/users?limit=abc", "limit"), ("/admin/users?limit=0", "limit"),
    ("/admin/users?limit=501", "limit"), ("/admin/users?offset=-1", "offset"),
    ("/admin/users?sort=email", "sort"),
    ("/admin/users?access=vip", "access"),
    ("/admin/overview?tz_offset_min=841", "tz_offset_min"),
    ("/admin/overview?tz_offset_min=-841", "tz_offset_min"),
    ("/admin/overview?tz_offset_min=1.5", "tz_offset_min"),
    ("/admin/jobs?view=everything", "view"),
    ("/admin/jobs?limit=501", "limit"),
])
def test_bad_parameters_are_400(client, monkeypatch, path, field):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    r = client.get(path, headers=ADMIN)
    assert (r.status_code, code_of(r)) == (400, "invalid_payload")
    assert r.json()["params"]["field"] == field
    assert r.headers["cache-control"] == "no-store"


def test_the_limits_of_the_parameters_are_allowed(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    for path in ("/admin/overview?tz_offset_min=840",
                 "/admin/overview?tz_offset_min=-840",
                 "/admin/users?limit=500&offset=0&sort=minutes&access=none",
                 "/admin/users?sort=LAST_SEEN&access=Beta",
                 "/admin/jobs?view=failed&limit=500", "/admin/jobs?limit=1"):
        assert client.get(path, headers=ADMIN).status_code == 200, path


# ── the beta list ────────────────────────────────────────────────────


def _beta(client, emails, headers=ADMIN, **extra):
    return client.post("/admin/beta", headers=headers,
                       json={"emails": emails, **extra})


def _remove(client, emails, headers=ADMIN, **extra):
    return client.post("/admin/beta/remove", headers=headers,
                       json={"emails": emails, **extra})


def _rows(client, headers=ADMIN):
    r = client.get("/admin/beta", headers=headers)
    assert r.status_code == 200
    return r.json()


def test_add_dedupes_by_the_matching_key_and_names_the_invalid(
        client, monkeypatch):
    # (Gmail placeholders with "_" in the local part: Gmail never gives
    # those out, so no real mailbox.)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    r = _beta(client, ["Person@Example.com", "not an address",
                       " person@EXAMPLE.com ", 42, None,
                       "Cleo_Test+news@googlemail.com",
                       "c.l.e.o_t.e.s.t@gmail.com"])
    assert r.status_code == 200
    body = r.json()
    assert (body["added"], body["reactivated"], body["already"]) == (2, 0, 2)
    assert body["invalid"] == [{"index": 1}, {"index": 3}, {"index": 4}]
    assert [o["result"] for o in body["results"]] == [
        "added", "invalid", "already", "invalid", "invalid", "added",
        "already"]
    assert [o["index"] for o in body["results"]] == list(range(7))
    listed = _rows(client)
    # As first typed; the matching key and the grant id never leave.
    assert sorted(e["email"] for e in listed["emails"]) == [
        "Cleo_Test+news@googlemail.com", "Person@Example.com"]
    row = next(e for e in listed["emails"]
               if e["email"] == "Person@Example.com")
    assert row == {
        "email": "Person@Example.com", "status": "pending",
        "added_at": row["added_at"], "activated_at": None,
        "removed_at": None, "until": None, "note": None,
        "signed_in": False, "first_seen_at": None, "last_seen_at": None,
        "month": None}
    assert listed["counts"] == {"active": 0, "pending": 2, "expired": 0,
                                "removed": 0}
    assert listed["minutes_per_month"] == 300.0
    assert listed["months"] == 12


@pytest.mark.parametrize("body,field", [
    ({"emails": []}, "emails"),
    ({"emails": [f"p{i}@example.com" for i in range(51)]}, "emails"),
    ({"emails": "person@example.com"}, "emails"),
    ({}, "emails"),
    ({"emails": ["person@example.com"], "note": "x" * 201}, "note"),
    ({"emails": ["person@example.com"], "note": 7}, "note"),
])
def test_add_refuses_what_is_out_of_bounds(client, monkeypatch, body, field):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    r = client.post("/admin/beta", headers=ADMIN, json=body)
    assert (r.status_code, code_of(r)) == (400, "invalid_payload")
    assert r.json()["params"]["field"] == field
    assert r.headers["cache-control"] == "no-store"
    assert accounts.beta_list() == []


def test_fifty_addresses_and_a_note_of_200_characters_are_fine(
        client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    r = _beta(client, [f"p{i}@example.com" for i in range(50)],
              note="n" * 200)
    assert (r.status_code, r.json()["added"]) == (200, 50)
    assert {e["note"] for e in _rows(client)["emails"]} == {"n" * 200}


def test_bodies_that_are_no_json_object(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    for path in ("/admin/beta", "/admin/beta/remove"):
        r = client.post(path, headers={**ADMIN,
                                       "Content-Type": "application/json"},
                        content=b"{not json")
        assert (r.status_code, code_of(r)) == (400, "invalid_json")
        assert r.headers["cache-control"] == "no-store"
        r = client.post(path, headers=ADMIN, json=["person@example.com"])
        assert (r.status_code, code_of(r)) == (400, "invalid_payload")
    r = _remove(client, ["person@example.com"], forget="yes")
    assert (r.status_code, r.json()["params"]["field"]) == (400, "forget")


def test_remove_readd_and_forget(client, monkeypatch, beta_add):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    _beta(client, ["a@example.com", "b@example.com"], note="friends")
    r = _remove(client, ["A@example.com", "nobody@example.com", "nope"])
    assert r.json() == {"removed": 1, "forgotten": 0, "not_found": 2,
                        "results": [{"index": 0, "result": "removed"},
                                    {"index": 1, "result": "not_found"},
                                    {"index": 2, "result": "not_found"}]}
    rows = {e["email"]: e for e in _rows(client)["emails"]}
    assert rows["a@example.com"]["status"] == "removed"
    assert rows["a@example.com"]["removed_at"]
    assert rows["b@example.com"]["status"] == "pending"
    # Removed twice: still removed (the first time is kept).
    first = rows["a@example.com"]["removed_at"]
    assert _remove(client, ["a@example.com"]).json()["removed"] == 1
    assert {e["email"]: e for e in _rows(client)["emails"]}[
        "a@example.com"]["removed_at"] == first
    # Added again: reactivated (a new window from the next sign-in),
    # the pending one is already on the list.
    r = _beta(client, ["a@example.com", "b@example.com"])
    assert (r.json()["reactivated"], r.json()["already"]) == (1, 1)
    rows = {e["email"]: e for e in _rows(client)["emails"]}
    assert rows["a@example.com"]["status"] == "pending"
    assert rows["a@example.com"]["note"] == "friends"
    # Forgotten: the row is gone, whatever its state.
    r = _remove(client, ["b@example.com", "a@example.com"], forget=True)
    assert (r.json()["forgotten"], r.json()["removed"]) == (2, 0)
    assert _rows(client)["emails"] == []


def test_the_grant_months_run_from_the_first_sign_in(beta_add):
    """Activated Jan 31: the grant month of Mar 15 runs Feb 28 → Mar 31
    (both counted from the activation), the beta seconds of that grant
    since its start count (refunds, earlier months and other grants
    don't), and the grant ends 12 months after the activation."""
    act = 1769860800.0                       # 2026-01-31T12:00:00Z
    now = 1773576000.0                       # 2026-03-15T12:00:00Z
    beta_add("active@example.com", now=act - DAY, activated_at=act,
             user_id="user_act")
    other_act = act + 10 * DAY               # 2026-02-10T12:00:00Z
    beta_add("other@example.com", now=act - DAY, activated_at=other_act,
             user_id="user_other")
    grant = accounts.beta_get("active@example.com")["grant_id"]
    other = accounts.beta_get("other@example.com")["grant_id"]
    feb28 = 1772280000.0                     # 2026-02-28T12:00:00Z
    _usage("job1", "user_act", 600, feb28 - 60, grant=grant, beta=600)
    _usage("job2", "user_act", 900, feb28 + 60, grant=grant, beta=500)
    _usage("job3", "user_act2", 120, now - 60, grant=grant, beta=120)
    _usage("job4", "user_act", 300, now - 30, grant=grant, beta=300,
           refunded=True)
    _usage("job5", "user_other", 999, now - 30, grant=other, beta=999)
    # other's month began Mar 10: its row of Mar 5 is last month's.
    _usage("job6", "user_other", 77, now - 10 * DAY, grant=other, beta=77)
    body = admin_api.beta_report(now)
    row = next(e for e in body["emails"]
               if e["email"] == "active@example.com")
    assert row["status"] == "active"
    assert row["signed_in"] is True
    assert row["activated_at"] == "2026-01-31T12:00:00Z"
    assert row["until"] == "2027-01-31T12:00:00Z"
    assert row["month"] == {"start": "2026-02-28T12:00:00Z",
                            "end": "2026-03-31T12:00:00Z",
                            "used_seconds": 620.0, "limit_seconds": 18000.0,
                            "remaining_seconds": 17380.0}
    row = next(e for e in body["emails"]
               if e["email"] == "other@example.com")
    assert (row["month"]["start"], row["month"]["end"],
            row["month"]["used_seconds"]) == (
        "2026-03-10T12:00:00Z", "2026-04-10T12:00:00Z", 999.0)
    assert admin_api.grant_month(act, None, act + 1) == (
        act, accounts.add_months(act, 1))


def test_a_readded_address_waits_for_its_next_sign_in(beta_add):
    beta_add("back@example.com", now=NOW - 30 * DAY,
             activated_at=NOW - 20 * DAY)
    accounts.beta_remove(["back@example.com"], now=NOW - 10 * DAY)
    accounts.beta_upsert(["back@example.com"], now=NOW - DAY)
    row = admin_api.beta_report(NOW)["emails"][0]
    assert (row["status"], row["signed_in"], row["until"], row["month"],
            row["activated_at"]) == ("pending", False, None, None, None)
    assert row["first_seen_at"] == accounts.iso(NOW - 20 * DAY)
    assert admin_api.beta_counts(NOW)["signed_in"] == 0


def test_expired_and_removed_rows(beta_add):
    act = NOW - 400 * DAY
    beta_add("old@example.com", now=act - DAY, activated_at=act)
    beta_add("gone@example.com", now=NOW - DAY, activated_at=NOW - 3600)
    accounts.beta_remove(["gone@example.com"], now=NOW - 60)
    rows = {e["email"]: e for e in admin_api.beta_report(NOW)["emails"]}
    assert rows["old@example.com"]["status"] == "expired"
    assert rows["old@example.com"]["month"] is None
    assert rows["old@example.com"]["until"] == accounts.iso(
        accounts.add_months(act, 12))
    assert rows["gone@example.com"]["status"] == "removed"
    assert rows["gone@example.com"]["month"] is None
    assert rows["gone@example.com"]["removed_at"] == accounts.iso(NOW - 60)
    assert admin_api.beta_counts(NOW) == {
        "active": 0, "pending": 0, "expired": 1, "removed": 1,
        "signed_in": 1, "minutes_per_month": 300.0, "months": 12}


def test_who_changed_the_list_and_the_log(client, monkeypatch, owner,
                                          capsys):
    """added_by is the owner's account or the token's service user; the
    log and the admin_beta_change events carry counts, never an
    address."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    capsys.readouterr()
    _beta(client, ["a@example.com", "bad", "a@example.com"], headers=owner)
    _beta(client, ["b@example.com"])
    _remove(client, ["a@example.com", "c@example.com"], headers=owner)
    _remove(client, ["b@example.com"], forget=True)
    out = capsys.readouterr()
    assert "[admin] beta: 1 added, 0 reactivated, 1 already, 1 invalid" \
        in out.out
    assert "[admin] beta: 1 removed, 0 forgotten, 1 not found" in out.out
    assert "@" not in out.out + out.err
    assert accounts.beta_get("a@example.com")["added_by"] == OWNER
    events = [e["data"] for e in store.events(0, kinds=["admin_beta_change"])]
    assert events == [
        {"added": 1, "reactivated": 0, "already": 1, "invalid": 1,
         "by": "owner"},
        {"added": 1, "reactivated": 0, "already": 0, "invalid": 0,
         "by": "token"},
        {"removed": 1, "forgotten": 0, "not_found": 1, "by": "owner"},
        {"removed": 0, "forgotten": 1, "not_found": 0, "by": "token"}]
    assert "@" not in json.dumps(events)


def test_a_failed_write_says_nothing_of_the_address(client, monkeypatch,
                                                     capsys):
    """A database error can quote the address it refused: the answer is
    a plain 500, the log names the exception's class only."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)

    def boom(*a, **k):
        raise RuntimeError("duplicate key (email_norm)=(a@example.com)")
    monkeypatch.setattr(accounts, "beta_upsert", boom)
    monkeypatch.setattr(accounts, "beta_remove", boom)
    capsys.readouterr()
    for r in (_beta(client, ["a@example.com"]),
              _remove(client, ["a@example.com"])):
        assert (r.status_code, code_of(r)) == (500, "server_error")
        assert "@" not in r.text
        assert r.headers["cache-control"] == "no-store"
    out = capsys.readouterr()
    assert "RuntimeError" in out.out
    assert "@" not in out.out + out.err


# ── the accounts ─────────────────────────────────────────────────────


def _user(uid, email=None, *, created=None, seen=None, checked=None,
          verified=True):
    """An account row: created at `created`, e-mail looked up at
    `checked` (with `email`), last seen at `seen`."""
    accounts.ensure_user(uid, email)
    if created is not None:
        accounts._tx(lambda conn: conn.execute(
            "UPDATE users SET created_at = ? WHERE id = ?",
            (ts(created), uid)))
    if checked is not None:
        accounts.set_identity(uid, email, verified, now=checked)
    if seen is not None:
        accounts.touch_last_seen(uid, now=seen)


def test_users_spend_windows_budgets_and_videos(client, monkeypatch):
    """One account's row: its e-mail as stored, provider USD of the local
    day / 24 h / 7 / 30 days (cost tests and other accounts left out),
    the guard's budgets, the minutes of its plan, its stored, running
    and failed videos (a deleted one's failure found by its spend)."""
    now = time.time()
    _user("user_a", "a@example.com", created=now - 50 * DAY)
    _user("user_b", "b@example.com", created=now - 40 * DAY)
    add_sub("sub_a", user_id="user_a", plan="pro")
    accounts.charge("job_charged", "user_a", 600, enforce=False)
    _spend("user_a", 1.0, now - 60)
    _spend("user_a", 2.0, now - 3 * DAY)
    _spend("user_a", 4.0, now - 20 * DAY)
    _spend("user_a", 8.0, now - 40 * DAY)
    _spend("user_a", 16.0, now - 60, test=True)
    _spend("user_b", 32.0, now - 60)
    stored = _job("user_a", status="awaiting_review")
    running = _job("user_a", status="processing", stage="analyze.cuts")
    deleted = _job("user_a")
    _spend("user_a", 0.0, now - 120, job_id=deleted.id)
    store.delete(deleted.id)
    for job_id, test in ((stored.id, False), (deleted.id, False),
                         (running.id, True)):
        store.record_event("analysis_failed", job_id,
                           {"code": "no_speech", "infra": False,
                            "test": test}, at=now - 3600)
    store.record_event("analysis_failed", stored.id, {"code": "x"},
                       at=now - 8 * DAY)
    monkeypatch.setattr(guard_mod, "user_spend", lambda uid, at: {
        "usd_24h": 1.0, "usd_7d": 3.0, "usd_30d": 7.0,
        "day_budget_usd": 22.5, "month_budget_usd": 45.0,
        "day_pct": 4.4, "month_pct": 15.6,
        "limited_until": 1766425200.0} if uid == "user_a" else {})
    monkeypatch.setenv("CLEO_COST_GUARD", "on")
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    body = client.get("/admin/users", headers=ADMIN).json()
    assert body["total"] == 2
    row = next(u for u in body["users"] if u["id"] == "user_a")
    assert row["email"] == "a@example.com"
    assert row["access"] == {"sources": ["plan"], "beta_until": None}
    assert row["usd"]["last_24h"] == 1.0
    assert row["usd"]["last_7d"] == 3.0
    assert row["usd"]["last_30d"] == 7.0
    assert row["budget"] == {"day_usd": 22.5, "month_usd": 45.0,
                             "day_pct": 4.4, "month_pct": 15.6,
                             "limited_until": accounts.iso(1766425200.0)}
    m = row["minutes"]
    assert (m["used_seconds"], m["limit_seconds"]) == (600.0, 14400.0)
    assert (m["remaining_seconds"], m["unlimited"]) == (13800.0, False)
    assert m["period_end"] and m["period_start"]
    assert row["jobs"] == {"total": 2, "running": 1, "failed_7d": 2}
    other = next(u for u in body["users"] if u["id"] == "user_b")
    assert other["minutes"] is None
    assert other["access"]["sources"] == []
    assert other["budget"] == {"day_usd": None, "month_usd": None,
                               "day_pct": None, "month_pct": None,
                               "limited_until": None}
    # The guard counts along only: nobody is stopped.
    monkeypatch.setenv("CLEO_COST_GUARD", "shadow")
    body = client.get("/admin/users", headers=ADMIN).json()
    assert {u["budget"]["limited_until"] for u in body["users"]} == {None}
    assert other["jobs"] == {"total": 0, "running": 0, "failed_7d": 0}


def test_users_today_is_the_dashboards_local_day():
    """10:00 UTC, the dashboard at UTC+1: 23:30 UTC yesterday is today
    there (00:30 local), not at UTC."""
    _user("user_a", "a@example.com")
    _spend("user_a", 1.0, NOW - 10.5 * 3600)      # 2026-12-18T23:30Z
    _spend("user_a", 2.0, NOW - 9.5 * 3600)       # 2026-12-19T00:30Z
    at_utc = admin_api.spend_by_owner(NOW)["user_a"]
    at_berlin = admin_api.spend_by_owner(NOW, CET)["user_a"]
    assert (at_utc["today"], at_berlin["today"]) == (2.0, 3.0)
    assert at_utc["last_24h"] == at_berlin["last_24h"] == 3.0


def test_users_paging_sorting_and_the_access_filter(client, monkeypatch,
                                                    owner):
    now = time.time()
    for i, (spent, seen) in enumerate([(5.0, 10), (1.0, 50), (9.0, None),
                                       (0.0, 30), (3.0, 20)]):
        uid = f"user_{i}"
        _user(uid, f"p{i}@example.com", created=now - (10 - i) * DAY,
              seen=None if seen is None else now - seen * 60)
        if spent:
            _spend(uid, spent, now - 600)
    sources = {"user_0": ["beta"], "user_1": ["plan", "beta"],
               "user_2": [], "user_3": [], "user_4": ["plan"]}
    monkeypatch.setattr(access, "describe", lambda uid: {
        "sources": sources[uid] + ["bogus"],
        "beta_until": "2027-12-01T00:00:00Z" if "beta" in sources[uid]
        else None})

    def ids(query):
        r = client.get(f"/admin/users?{query}", headers=owner)
        assert r.status_code == 200
        return [u["id"] for u in r.json()["users"]], r.json()
    assert ids("")[0] == ["user_2", "user_0", "user_4", "user_1", "user_3"]
    assert ids("limit=2&offset=1")[0] == ["user_0", "user_4"]
    got, body = ids("limit=2&offset=4")
    assert (got, body["total"], body["limit"], body["offset"]) == (
        ["user_3"], 5, 2, 4)
    assert ids("sort=last_seen")[0] == ["user_0", "user_4", "user_3",
                                        "user_1", "user_2"]
    assert ids("sort=created")[0] == ["user_4", "user_3", "user_2",
                                      "user_1", "user_0"]
    got, body = ids("access=beta")
    assert (got, body["total"]) == (["user_0", "user_1"], 2)
    assert ids("access=none")[0] == ["user_2", "user_3"]
    assert ids("access=plan&sort=created")[0] == ["user_4", "user_1"]
    assert body["counts"] == {"all": 5, "owner": 0, "plan": 2, "beta": 2,
                              "none": 2}
    row = ids("access=beta")[1]["users"][0]
    assert row["access"] == {"sources": ["beta"],
                             "beta_until": "2027-12-01T00:00:00Z"}


def test_users_sorted_by_the_minutes_they_used(client, monkeypatch):
    for uid, seconds in (("user_a", 120), ("user_b", 900), ("user_c", 0)):
        _user(uid)
        add_sub(f"sub_{uid}", user_id=uid, plan="starter")
        if seconds:
            accounts.charge(f"job_{uid}", uid, seconds, enforce=False)
    _user("user_d")                                   # no minutes at all
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    body = client.get("/admin/users?sort=minutes", headers=ADMIN).json()
    assert [u["id"] for u in body["users"]] == ["user_b", "user_a",
                                                "user_c", "user_d"]
    assert [u["minutes"] and u["minutes"]["used_seconds"]
            for u in body["users"]] == [900.0, 120.0, 0.0, None]


@pytest.fixture
def search(client, owner):
    """search(q, query=""): the accounts it finds, and the whole answer."""
    def _search(q, query=""):
        r = client.post(f"/admin/users/search{query}", headers=owner,
                        json={"q": q})
        assert r.status_code == 200, r.text
        return [u["id"] for u in r.json()["users"]], r.json()
    return _search


@pytest.mark.parametrize("q,found", [
    ("lena.beispiel@example.com", ["user_lena"]),
    ("LENA", ["user_lena"]),                            # a part of it
    ("beispiel@exam", ["user_lena"]),
    ("example.com", ["user_jane", "user_lena"]),
    ("jane example.com", ["user_jane"]),                # every word
    ("jane lena", []),
    # As a contacts app, a letter or a phone's keyboard writes it.
    ("\u202alena.beispiel@example.com\u202c", ["user_lena"]),
    ("\u200bLena.\u200bBeispiel@example.com\ufeff", ["user_lena"]),
    ("Jane.O\u2019Neil@example.com", ["user_jane"]),
    ("Lena B. <lena.beispiel@example.com>", ["user_lena"]),
    # The same mailbox, written another way.
    ("lena.beispiel+kurs@example.com", ["user_lena"]),
    ("Mia.Muster@googlemail.com", ["user_mia"]),
    ("user_nobody", ["user_nobody"]),                   # an account's id
    ("nobody@example.com", []),
    ("beispiel.lena", []),
])
def test_search_finds_an_account_by_its_address(search, q, found):
    now = time.time()
    for i, (uid, email) in enumerate((
            ("user_nobody", None), ("user_mia", "miamuster@gmail.com"),
            ("user_lena", "Lena.Beispiel@example.com"),
            ("user_jane", "jane.o'neil@example.com"))):
        _user(uid, email, created=now - (9 - i) * DAY)
    got, body = search(q, "?sort=created")
    assert got == found
    # All of the answer is about what was found, the filters' numbers too.
    assert body["total"] == body["counts"]["all"] == len(found)
    assert body["counts"]["none"] == len(found)


def test_search_with_a_filter_and_in_pages(search, monkeypatch):
    now = time.time()
    for i, name in enumerate(("lena", "lea", "mia", "leo")):
        _user(f"user_{name}", f"{name}@example.com", created=now - i * DAY)
    monkeypatch.setattr(access, "describe", lambda uid: {
        "sources": [] if uid == "user_leo" else ["beta"], "beta_until": None})
    got, body = search("user_le",
                       "?access=beta&sort=created&limit=1&offset=1")
    assert (got, body["total"]) == (["user_lea"], 2)
    assert (body["limit"], body["offset"], body["access"]) == (1, 1, "beta")
    assert body["counts"] == {"all": 3, "owner": 0, "plan": 0, "beta": 2,
                              "none": 1}
    assert set(body) == set(admin_api.users_report(now))


@pytest.mark.parametrize("body,query,field", [
    ({}, "", "q"), ({"q": ""}, "", "q"), ({"q": " \u200b "}, "", "q"),
    ({"q": 7}, "", "q"), ({"q": ["a"]}, "", "q"), ({"q": "a" * 201}, "", "q"),
    ({"q": "a"}, "?limit=0", "limit"), ({"q": "a"}, "?access=vip", "access"),
    ([], "", "body"),
])
def test_what_is_no_search_is_a_400(client, owner, body, query, field):
    r = client.post(f"/admin/users/search{query}", headers=owner, json=body)
    assert (r.status_code, code_of(r)) == (400, "invalid_payload")
    assert r.json()["params"]["field"] == field
    assert r.headers["cache-control"] == "no-store"


def test_one_broken_row_part_doesnt_blank_the_list(client, monkeypatch,
                                                   capsys):
    _user("user_a", "a@example.com")
    monkeypatch.setattr(guard_mod, "user_spend",
                        lambda uid, at: 1 / 0)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    r = client.get("/admin/users", headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["users"][0]["budget"]["day_usd"] is None
    assert "ZeroDivisionError" in capsys.readouterr().out


# ── the overview ─────────────────────────────────────────────────────


def _ledger():
    """Spend around NOW (2026-12-19T10:00Z): see the costs test."""
    _spend("user_a", 1.0, NOW - 10.5 * 3600)                # 12-18 23:30Z
    _spend(OWNER, 2.0, NOW - 9.5 * 3600)                    # 12-19 00:30Z
    _spend(OWNER, 4.0, NOW - 3 * DAY, test=True)            # the owner's test
    _spend(None, 8.0, NOW - 20 * DAY, stage="render", railway=0.5)
    _spend("user_a", 16.0, NOW - 40 * DAY)                  # the first


def test_costs_windows_series_and_the_ledgers_start(monkeypatch):
    monkeypatch.setattr(access, "owner_ids", lambda: {OWNER})
    _ledger()
    c = admin_api.costs_block(NOW, CET)
    assert c["today"] == {"providers": 3.0, "railway_est": 0.0,
                          "owner": 2.0, "tests": 0.0}
    assert c["last_24h"] == c["today"]
    assert c["last_7d"] == {"providers": 7.0, "railway_est": 0.0,
                            "owner": 2.0, "tests": 4.0}
    assert c["last_30d"] == {"providers": 15.0, "railway_est": 0.5,
                             "owner": 2.0, "tests": 4.0}
    assert c["by_stage_30d"] == [{"stage": "render", "providers": 8.0},
                                 {"stage": "analyze", "providers": 7.0}]
    assert len(c["daily"]) == 30
    assert c["daily"][0]["date"] == "2026-11-20"
    assert c["daily"][-1] == {"date": "2026-12-19", "providers": 3.0}
    by_date = {d["date"]: d["providers"] for d in c["daily"]}
    assert (by_date["2026-12-16"], by_date["2026-11-29"]) == (4.0, 8.0)
    assert sum(by_date.values()) == 15.0
    assert c["ledger_since"] == "2026-11-09T10:00:00Z"
    # At UTC the 23:30 booking is yesterday's.
    c = admin_api.costs_block(NOW)
    assert c["today"]["providers"] == 2.0
    assert c["daily"][-2:] == [{"date": "2026-12-18", "providers": 1.0},
                               {"date": "2026-12-19", "providers": 2.0}]
    # West of UTC (UTC-8: 02:00 local): only today's two hours.
    c = admin_api.costs_block(NOW, timezone(timedelta(hours=-8)))
    assert c["today"]["providers"] == 0.0
    assert c["daily"][-1]["date"] == "2026-12-19"


def test_an_empty_ledger(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    c = client.get("/admin/overview", headers=ADMIN).json()["costs"]
    assert c["ledger_since"] is None
    assert c["last_30d"]["providers"] == 0.0
    assert c["by_stage_30d"] == []
    assert {d["providers"] for d in c["daily"]} == {0.0}


def test_the_overview_as_the_dashboard_reads_it(client, monkeypatch,
                                                owner, beta_add):
    """Every block of the first screen, with the switches as production
    has them (every phase 2 switch off) and the owner listed: the owner's
    account holds access by its verified address (access.describe)."""
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@example.com")
    now = time.time()
    _user(OWNER, "owner@example.com", seen=now - 60, checked=now - 60)
    _user("user_a", "a@example.com", seen=now - 8 * DAY)
    _spend("user_a", 1.5, now - 60)
    beta_add("pending@example.com")
    beta_add("active@example.com", activated_at=now - DAY)
    _job("user_a", status="processing", stage="analyze.transcribe")
    _job("user_a", status="processing", **errors.stage("queued"),
         queue_position=1)
    failed = _job("user_a", status="error")
    store.record_event("analysis_failed", failed.id,
                       {"code": "transcription_unavailable", "infra": True})
    store.record_event("access_shadow", None,
                       {"action": "upload", "code": "no_access"})
    r = client.get("/admin/overview?tz_offset_min=60", headers=owner)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"as_of", "tz_offset_min", "today_start",
                         "switches", "identity", "costs", "guard", "access",
                         "jobs", "beta", "users", "warnings", "revenue",
                         "unavailable"}
    assert body["tz_offset_min"] == 60
    assert body["switches"] == {"auth": "test", "access_gate": "off",
                                "cost_guard": "off", "billing": "off"}
    assert body["identity"] == {"source": "test", "owner_configured": True,
                                "lookup_failures_1h": 0}
    assert body["costs"]["last_24h"]["providers"] == 1.5
    # The guard measures while it is off too (nobody is refused): the
    # breaker's sum and level, user_a's 1.5 USD far below half of the
    # 22.50 USD a day an account without access is budgeted at while
    # the gate is not on.
    assert body["guard"] == {
        "mode": "off", "breaker": {"state": "open", "usd_24h": 1.5,
                                   "level_usd": 100.0},
        "users_over_half": 0, "users_at_limit": 0,
        "shadow_refusals_24h": 0}
    assert body["access"] == {"gate": "off", "shadow_refusals_24h": 1,
                              "shadow_by_code_24h": [{"code": "no_access",
                                                      "count": 1}]}
    assert body["jobs"] == {"running": 1, "queued": 1, "failed_24h": 1,
                            "failed_7d": 1, "ours_24h": 1, "ours_7d": 1}
    assert body["beta"] == {"active": 1, "pending": 1, "expired": 0,
                            "removed": 0, "signed_in": 1,
                            "minutes_per_month": 300.0, "months": 12}
    assert body["users"] == {"total": 2, "seen_7d": 1, "with_access": 1}
    assert body["revenue"] == {"enabled": False, "reason": "billing_off"}
    assert body["unavailable"] == []
    assert all(set(w) <= {"code", "level", "count", "detail"}
               and w["level"] in ("danger", "warn")
               for w in body["warnings"])
    assert {"code": "shadow_refusals", "level": "warn", "count": 1} \
        in body["warnings"]


def test_ops_inspect_says_whether_signing_in_works(client, monkeypatch,
                                                   owner, beta_add):
    """What .github/workflows/ops-inspect.yml prints of the overview:
    does anybody hold access, is something wrong, can the sale start —
    switches, codes and counts (exact up to nine), never an address or
    an account: its log is public."""
    import importlib.util
    from pathlib import Path
    path = (Path(__file__).resolve().parents[2] / ".github" / "scripts"
            / "ops_inspect.py")
    spec = importlib.util.spec_from_file_location("ops_inspect", path)
    oi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oi)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@example.com")
    now = time.time()
    _user(OWNER, "owner@example.com", seen=now - 60, checked=now - 60)
    _user("user_a", "a@example.com", seen=now - 8 * DAY)
    beta_add("pending@example.com")
    monkeypatch.setattr(M, "status_report", lambda: {
        "status": "ALERT", "alerts": ["spend_high", "a@example.com"]})
    body = client.get("/admin/overview", headers=ADMIN).json()
    assert oi.access(body) == [
        "== sign-in, access and sale ==",
        "  sign-in test, access gate off, cost guard off, billing off",
        "  addresses looked up at: test, owner set: yes, failed lookups in "
        "the last hour: 0",
        "  accounts: 2, seen in 7 days 1, with access 1",
        "  beta list: 1 not signed in yet, 0 active, 0 over, 0 removed",
        "  warnings on the dashboard: ?, spend_high",
        "  sale: not set up (no Stripe key)"]
    # a sandbox key: what is still missing, as codes
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    body = client.get("/admin/overview", headers=ADMIN).json()
    sale = oi.access(body)[-1]
    assert sale.startswith("  sale: missing (test), missing: ")
    assert "stripe_" in sale and "?" not in sale and "sk_test" not in sale
    assert [oi.few(n) for n in (0, 9, 10, 1234, None, True)] == [
        "0", "9", "10 or more", "10 or more", "-", "yes"]
    assert oi.access(None) == ["== sign-in, access and sale ==",
                               "  not available"]


def test_the_revenue_placeholder_with_billing_on(client, monkeypatch,
                                                 billing_on):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    body = client.get("/admin/overview", headers=ADMIN).json()
    assert body["revenue"] == {"enabled": False,
                               "reason": "not_available_yet"}
    assert body["switches"]["billing"] == "on"
    assert body["switches"]["auth"] == "clerk"


def test_warnings(client, monkeypatch, owner):
    """GET /status's codes and the dashboard's own, each with its level
    and numbers, the danger ones first; access_config with its detail
    code."""
    monkeypatch.setattr(M, "status_report", lambda: {
        "status": "ALERT", "alerts": ["spend_high", "backup_stale",
                                      "access_config"]})
    monkeypatch.setattr(access, "config_problem", lambda: "no_clerk_secret")
    monkeypatch.setattr(access, "gate", lambda: "on")
    monkeypatch.setattr(guard_mod, "snapshot", lambda now: {
        "mode": "off", "breaker": {"state": "open", "usd_24h": 4.1,
                                   "level_usd": 100.0},
        "users_over_half": 2, "users_at_limit": 1,
        "shadow_refusals_24h": 3})
    store.record_event("access_shadow", None, {"code": "no_access"})
    store.record_event("access_shadow", None, {"code": "auth_required"})
    monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
    now = time.time()
    _user("user_stale", "s@example.com", checked=now - 7 * 3600,
          seen=now - 60)
    _user("user_fresh", "f@example.com", checked=now - 60, seen=now - 60)
    body = client.get("/admin/overview", headers=owner).json()
    assert body["warnings"] == [
        {"code": "access_config", "level": "danger",
         "detail": "no_clerk_secret"},
        {"code": "backup_stale", "level": "danger"},
        {"code": "spend_high", "level": "warn"},
        {"code": "user_at_limit", "level": "warn", "count": 1},
        {"code": "user_near_limit", "level": "warn", "count": 2},
        {"code": "identity_lookup_failing", "level": "warn", "count": 1},
        {"code": "shadow_refusals", "level": "warn", "count": 5},
        {"code": "guard_off", "level": "warn"}]
    assert body["guard"]["breaker"] == {"state": "open", "usd_24h": 4.1,
                                        "level_usd": 100.0}
    # The guard on, nothing wrong: no warnings.
    monkeypatch.setattr(M, "status_report", lambda: {"alerts": []})
    monkeypatch.setattr(access, "config_problem", lambda: None)
    monkeypatch.setattr(guard_mod, "mode", lambda: "on")
    monkeypatch.setattr(guard_mod, "snapshot", lambda now: {})
    monkeypatch.delenv("CLERK_SECRET_KEY")
    store._truncate_events_for_tests()
    assert client.get("/admin/overview",
                      headers=owner).json()["warnings"] == []


def test_a_status_code_without_a_level_is_danger(client, monkeypatch):
    monkeypatch.setattr(M, "status_report", lambda: {
        "alerts": ["spend_high", "some_future_code", "spend_cap"]})
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    assert client.get("/admin/overview", headers=ADMIN).json()[
        "warnings"] == [{"code": "spend_cap", "level": "danger"},
                        {"code": "some_future_code", "level": "danger"},
                        {"code": "spend_high", "level": "warn"}]


def test_the_status_codes_come_from_get_status(client, monkeypatch):
    """The real GET /status checks: without provider keys anthropic_key
    (warn) and groq_key (danger); a status check that can't run at all
    is status_error."""
    monkeypatch.setattr(pg_backup, "stale", lambda now=None: False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    body = client.get("/admin/overview", headers=ADMIN).json()
    assert body["warnings"] == [{"code": "groq_key", "level": "danger"},
                                {"code": "anthropic_key", "level": "warn"}]

    def broken():
        raise TimeoutError("status")
    monkeypatch.setattr(M, "status_report", broken)
    body = client.get("/admin/overview", headers=ADMIN).json()
    assert body["warnings"] == [{"code": "status_error", "level": "danger"}]


def test_a_broken_source_blanks_only_its_block(client, monkeypatch, capsys):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)

    def broken(now):
        raise ConnectionError("guard store down")
    monkeypatch.setattr(guard_mod, "snapshot", broken)
    capsys.readouterr()
    r = client.get("/admin/overview", headers=ADMIN)
    assert r.status_code == 200
    body = r.json()
    assert (body["guard"], body["unavailable"]) == (None, ["guard"])
    assert body["costs"] is not None and body["jobs"] is not None
    assert "[admin] guard: ConnectionError" in capsys.readouterr().out


def test_identity_lookups_that_fail(monkeypatch):
    """Accounts seen in the last hour whose cached address was due (older
    than CLEO_IDENTITY_TTL_S) at that sign-in and never refreshed — or
    never looked up; counted only where GET /me looks addresses up."""
    monkeypatch.setenv("CLERK_SECRET_KEY", "clerk-test-key")
    _user("u_fresh", "f@example.com", checked=NOW - 600, seen=NOW - 600)
    _user("u_due", "d@example.com", checked=NOW - 7 * 3600, seen=NOW - 600)
    _user("u_never", seen=NOW - 600)
    _user("u_away", seen=NOW - 2 * 3600)
    _user("u_ttl", "t@example.com", checked=NOW - 2 * 3600, seen=NOW - 60)
    assert admin_api.identity_block(NOW)["lookup_failures_1h"] == 0  # gate off
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@example.com")
    block = admin_api.identity_block(NOW)
    assert block == {"source": "clerk", "owner_configured": True,
                     "lookup_failures_1h": 2}
    monkeypatch.setenv("CLEO_IDENTITY_TTL_S", "3600")
    assert admin_api.identity_block(NOW)["lookup_failures_1h"] == 3
    monkeypatch.delenv("CLERK_SECRET_KEY")
    assert admin_api.identity_block(NOW) == {
        "source": "none", "owner_configured": True,
        "lookup_failures_1h": 0}
    monkeypatch.setenv("CLEO_OWNER_EMAILS", " , not-an-address")
    assert admin_api.owner_configured() is False


# ── the videos ───────────────────────────────────────────────────────


def test_running_videos(client, monkeypatch):
    now = time.time()
    _user("user_a", "a@example.com")
    analysis = _job("user_a", status="processing", stage="analyze.transcribe",
                    progress=35.04, analysis_started_at=now - 120,
                    duration=600.0, title="PLANTED-TITLE")
    waiting = _job("user_a", status="processing", **errors.stage("queued"),
                   queue_position=2, duration=60.0)
    export = _job(None, status="processing", stage="render.encode",
                  progress=50.0, segments=[(0.0, 42.0)], duration=90.0,
                  render_started_at=now - 30,
                  render_times=[now - 45], settings={"_cost_test": True})
    queued_export = _job("user_a", status="processing",
                         **errors.stage("queued"), segments=[(0.0, 5.0)],
                         render_times=[now - 50, now - 400])
    _job("user_a", status="awaiting_review")
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    body = client.get("/admin/jobs?view=running", headers=ADMIN).json()
    assert (body["view"], body["total"]) == ("running", 4)
    assert body["counts"] == {"analysis": 2, "render": 2, "waiting": 2}
    rows = {r["id"]: r for r in body["jobs"]}
    assert [r["id"] for r in body["jobs"]] == [analysis.id, export.id,
                                               queued_export.id, waiting.id]
    q = rows[queued_export.id]
    assert (q["kind"], q["waiting"], q["queue_position"]) == (
        "render", True, None)
    assert 49 <= q["age_s"] <= 55
    a = rows[analysis.id]
    assert a == {"id": analysis.id,
                 "owner": {"id": "user_a", "email": "a@example.com"},
                 "status": "processing", "kind": "analysis",
                 "waiting": False, "stage": "analyze.transcribe",
                 "progress": 35.0, "queue_position": None,
                 "since": a["since"], "age_s": a["age_s"],
                 "video_minutes": 10.0, "output_minutes": None,
                 "test": False}
    assert 119 <= a["age_s"] <= 125
    e = rows[export.id]
    assert (e["kind"], e["owner"], e["test"], e["output_minutes"]) == (
        "render", None, True, 0.7)
    assert 29 <= e["age_s"] <= 35
    w = rows[waiting.id]
    assert (w["kind"], w["waiting"], w["stage"], w["queue_position"]) == (
        "analysis", True, "queued", 2)
    assert client.get("/admin/jobs?view=running&limit=1",
                      headers=ADMIN).json()["jobs"][0]["id"] == analysis.id


def test_failed_videos_ours_the_files_and_the_accounts(client, monkeypatch):
    """Seven days of failures from the job_events log, deleted videos
    included (their owner from the spend they booked), newest first; the
    cost tests' listed but not counted."""
    now = time.time()
    _user("user_a", "a@example.com")
    _user("user_b", "b@example.com")
    ours = _job("user_a", status="error")
    no_speech = _job("user_b", status="error")
    gone = _job("user_a", status="awaiting_review")
    refused = _job("user_b", status="error")
    long_one = _job("user_b", status="error")
    tested = _job(None, status="error")
    unknown = _job("user_a", status="error")
    _spend("user_a", 0.1, now - 3 * 3600, stage="render", job_id=gone.id)
    store.delete(gone.id)

    def ev(kind, job, ago, **data):
        store.record_event(kind, job.id if hasattr(job, "id") else job,
                           data, at=now - ago)
    ev("analysis_failed", ours, 3600, code="transcription_unavailable",
       infra=True, refunded=True, test=False)
    ev("analysis_failed", no_speech, 2 * 3600, code="no_speech",
       infra=False, refunded=False, test=False)
    ev("render_failed", gone.id, 3 * 3600, code="render_timeout", gen=2,
       test=False)
    ev("analysis_refused", refused, 4 * 3600, code="no_access")
    ev("analysis_refused", long_one, 2 * DAY, code="video_too_long")
    ev("analysis_failed", tested, 600, code="no_speech", infra=False,
       test=True)
    ev("analysis_failed", unknown, 5 * 3600, code="unknown", infra=False,
       test=False)
    ev("analysis_failed", ours, 8 * DAY, code="no_speech", test=False)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    body = client.get("/admin/jobs?view=failed", headers=ADMIN).json()
    assert body["view"] == "failed"
    assert body["total"] == 7
    f = body["failures"]
    assert [x["job_id"] for x in f] == [tested.id, ours.id, no_speech.id,
                                        gone.id, refused.id, unknown.id,
                                        long_one.id]
    assert f[1] == {"at": f[1]["at"], "job_id": ours.id, "kind": "analysis",
                    "code": "transcription_unavailable", "infra": True,
                    "fault": "ours", "refused": False, "refunded": True,
                    "owner": {"id": "user_a", "email": "a@example.com"},
                    "test": False, "deleted": False}
    assert (f[2]["fault"], f[2]["owner"]["email"]) == ("file",
                                                       "b@example.com")
    assert (f[3]["kind"], f[3]["fault"], f[3]["deleted"], f[3]["infra"],
            f[3]["owner"]) == ("render", "ours", True, None,
                               {"id": "user_a", "email": "a@example.com"})
    assert (f[4]["fault"], f[4]["refused"]) == ("account", True)
    assert f[5]["fault"] == "ours"
    assert f[6]["fault"] == "file"
    assert (f[0]["test"], f[0]["owner"]) == (True, None)
    assert body["counts"] == {
        "24h": {"total": 5, "ours": 3, "file": 1, "account": 1},
        "7d": {"total": 6, "ours": 3, "file": 2, "account": 1}}
    assert body["failure_codes_7d"][0] == {"code": "no_access", "count": 1}
    assert {c["code"] for c in body["failure_codes_7d"]} == {
        "transcription_unavailable", "no_speech", "render_timeout",
        "no_access", "video_too_long", "unknown"}
    assert {c["code"] for c in body["failure_codes_24h"]} == {
        "transcription_unavailable", "no_speech", "render_timeout",
        "no_access", "unknown"}
    groups = {(g["kind"], g["code"]): g for g in body["groups_24h"]}
    assert groups[("render", "render_timeout")] == {
        "code": "render_timeout", "kind": "render", "fault": "ours",
        "count": 1, "last_at": f[3]["at"],
        "last_owner": {"id": "user_a", "email": "a@example.com"}}
    assert len(groups) == 5
    assert len(client.get("/admin/jobs?view=failed&limit=2",
                          headers=ADMIN).json()["failures"]) == 2


def test_two_failures_of_one_code_are_one_group(monkeypatch):
    now = time.time()
    _user("user_a", "a@example.com")
    _user("user_b", "b@example.com")
    first, second = _job("user_a"), _job("user_b")
    store.record_event("analysis_failed", first.id,
                       {"code": "no_speech", "infra": False}, at=now - 7200)
    store.record_event("analysis_failed", second.id,
                       {"code": "no_speech", "infra": False}, at=now - 60)
    groups = admin_api.failed_report(now)["groups_24h"]
    assert groups == [{"code": "no_speech", "kind": "analysis",
                       "fault": "file", "count": 2,
                       "last_at": accounts.iso(now - 60),
                       "last_owner": {"id": "user_b",
                                      "email": "b@example.com"}}]


def test_whose_fault_follows_get_status():
    """The file's codes are those /status leaves out of analyses_failing
    (main._CONTENT_FAILURES); the worker's infra flag makes any code
    ours; refusals for access, minutes or the guard are the account's."""
    for code in M._CONTENT_FAILURES:
        assert admin_api._fault(code, False) == "file"
        assert admin_api._fault(code, True) == "ours"
    for code in ("transcription_unavailable", "render_failed", "unknown"):
        assert admin_api._fault(code, False) == "ours"
    for code in ("no_access", "quota_exceeded", "usage_limit",
                 "subscription_required"):
        assert admin_api._fault(code, False) == "account"


# ── what never leaves ────────────────────────────────────────────────

# Keys no answer may carry, and what they carry (backend plan §5.9).
FORBIDDEN_KEYS = {"doc", "segments", "words", "subtitles", "social_caption",
                  "filename", "title", "error", "input_path", "url",
                  "media_token", "ticket", "settings", "grant_id",
                  "email_norm"}
FORBIDDEN_TEXT = ("PLANTED", "sk_live_", "rk_live_", "whsec_", "sk_test_",
                  "boss@example.com", "second-owner@example.com",
                  "secret-media", "AKIA")


def _walk(value, path="$"):
    """Every (path, key, value) of a JSON value."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield path, k, v
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")


def _assert_clean(body):
    for path, key, value in _walk(body):
        assert key not in FORBIDDEN_KEYS, f"{path}.{key}"
        assert not key.endswith("_key"), f"{path}.{key}"
        if isinstance(value, str):
            assert not value.startswith(("sk_", "rk_", "whsec_")), path
            assert TOKEN not in value, path
    text = json.dumps(body)
    for planted in FORBIDDEN_TEXT:
        assert planted not in text, planted
    assert TOKEN not in text


def test_no_answer_carries_content_secrets_or_the_owner_list(
        client, monkeypatch, owner, beta_add):
    """Every route over data that holds all of it — transcripts, titles,
    file names, raw errors, storage keys, settings with a secret, the
    owner list, the server's keys: none of it in any answer (keys,
    values, text)."""
    now = time.time()
    for k, v in {"CLEO_ADMIN_TOKEN": TOKEN,
                 "STRIPE_SECRET_KEY": "sk_live_PLANTEDstripe0001",
                 "STRIPE_WEBHOOK_SECRET": "whsec_PLANTEDwebhook01",
                 "CLERK_SECRET_KEY": "sk_test_PLANTEDclerk0001",
                 "CLEO_MEDIA_SECRET": "secret-media-PLANTED",
                 "R2_SECRET_ACCESS_KEY": "PLANTED-r2-secret",
                 "CLEO_OWNER_EMAILS":
                     "boss@example.com, second-owner@example.com"}.items():
        monkeypatch.setenv(k, v)
    _user(OWNER, "owner@example.com", seen=now - 60, checked=now - 60)
    _user("user_a", "a@example.com", seen=now - 60)
    beta_add("a@example.com", activated_at=now - DAY, user_id="user_a",
             note="met at the meetup")
    planted = dict(
        title="PLANTED-TITLE", filename="PLANTED-file.mov",
        error="PLANTED-ERROR at /srv/PLANTED/path", error_code="no_speech",
        social_caption="PLANTED-CAPTION", social_hashtags=["#PLANTED"],
        segments=[(0.0, 1.0)], input_path="/tmp/PLANTED-upload.mov",
        source_key="uploads/user_a/PLANTED.mov",
        mezz_key="jobs/x/PLANTED-mezz.mp4",
        subtitles=[{"start": 0, "end": 1, "text": "PLANTED words"}],
        doc={"words": [{"text": "PLANTED"}]},
        settings={"_cost_test": False, "api_key": "sk_live_PLANTED0000001"})
    running = _job("user_a", status="processing", stage="render.encode",
                   **planted)
    failed = _job("user_a", status="error", **planted)
    store.record_event("analysis_failed", failed.id,
                       {"code": "no_speech", "infra": False,
                        "error": "PLANTED-ERROR"})
    store.record_event("render_failed", running.id,
                       {"code": "render_failed", "url": "PLANTED"})
    _spend("user_a", 1.0, now - 60, job_id=running.id)
    add_sub("sub_PLANTED", user_id="user_a", plan="pro",
            portal_url="https://billing.example.com/PLANTED")
    accounts.charge(running.id, "user_a", 60, enforce=False)
    answers = []
    for method, path, body in ROUTES + [
            ("GET", "/admin/users?sort=minutes", None),
            ("POST", "/admin/beta", {"emails": ["a@example.com", "x"],
                                     "note": "again"})]:
        for headers in (owner, ADMIN):
            r = call(client, method, path, body, headers)
            assert r.status_code == 200, (path, r.text)
            assert r.headers["cache-control"] == "no-store"
            answers.append(r.json())
            _assert_clean(r.json())
    # The rows that matter really were in the answers.
    text = json.dumps(answers)
    assert running.id in text and failed.id in text
    assert "a@example.com" in text and "met at the meetup" in text


def test_a_serializer_bug_is_refused_not_sent(client, monkeypatch, capsys):
    """The deny-list on the way out: a forbidden key makes the answer a
    500 (the key in the log, nothing of its value); a value that looks
    like a secret is filtered."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    monkeypatch.setattr(admin_api, "beta_report", lambda now: {
        "emails": [{"email": "a@example.com",
                    "doc": {"words": ["PLANTED"]}}]})
    capsys.readouterr()
    r = client.get("/admin/beta", headers=ADMIN)
    assert (r.status_code, code_of(r)) == (500, "server_error")
    assert "PLANTED" not in r.text and "@" not in r.text
    assert r.headers["cache-control"] == "no-store"
    out = capsys.readouterr().out
    assert "deny-list" in out and "'doc'" in out and "PLANTED" not in out
    for key in ("mezz_key", "portal_url", "input_path", "media_token"):
        with pytest.raises(admin_api._Leak):
            admin_api._clean({"rows": [{key: "x"}]})
    assert admin_api._clean({"note": "sk_live_abcdefgh12345678",
                             "jwt": "eyJhbGciOi.eyJzdWIiOi.sig",
                             "email": "sk_live_person@example.com",
                             "plain": "a note"}) == {
        "note": admin_api.FILTERED, "jwt": admin_api.FILTERED,
        "email": "sk_live_person@example.com", "plain": "a note"}
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "plain-looking-secret")
    assert admin_api._clean(["plain-looking-secret"]) == [admin_api.FILTERED]


def test_a_secret_in_a_note_is_never_shown(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    _beta(client, ["a@example.com"], note="sk_live_0123456789abcdef")
    assert accounts.beta_get("a@example.com")["note"] == \
        "sk_live_0123456789abcdef"
    row = _rows(client)["emails"][0]
    assert (row["email"], row["note"]) == ("a@example.com",
                                           admin_api.FILTERED)


def test_no_address_in_the_log(client, monkeypatch, owner, beta_add,
                               capsys):
    """Every route, with addresses in the data and failing parts: the
    log says counts and exception classes, never an address."""
    now = time.time()
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    _user("user_a", "a@example.com", seen=now - 60)
    beta_add("a@example.com", activated_at=now - DAY, user_id="user_a")
    job = _job("user_a", status="error")
    store.record_event("analysis_failed", job.id, {"code": "no_speech"})

    def broken(*a, **k):
        raise ValueError("a@example.com is broken")
    monkeypatch.setattr(guard_mod, "snapshot", broken)
    monkeypatch.setattr(guard_mod, "user_spend", broken)
    capsys.readouterr()
    for method, path, body in ROUTES:
        assert call(client, method, path, body, owner).status_code == 200
    out = capsys.readouterr()
    assert "ValueError" in out.out
    assert "@" not in out.out + out.err


def test_the_no_store_route_class_covers_validation_errors():
    """A route declared with typed parameters (none is, today) still
    answers its 422 with Cache-Control: no-store."""
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient
    router = APIRouter(route_class=admin_api._NoStore)

    @router.get("/typed")
    def typed(n: int):
        return {"n": n}
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.get("/typed?n=3")
    assert (r.status_code, r.json()) == (200, {"n": 3})
    assert r.headers["cache-control"] == "no-store"
    r = c.get("/typed?n=three")
    assert r.status_code == 422
    assert r.headers["cache-control"] == "no-store"


def test_e_mails_travel_in_bodies_only():
    """No route takes an address in its path or query string (Railway's
    access log prints URLs): the routes and their parameters."""
    routes = {(m, r.path) for r in admin_api.router.routes
              for m in r.methods}
    assert routes == {("GET", "/admin/overview"), ("GET", "/admin/beta"),
                      ("POST", "/admin/beta"), ("POST", "/admin/beta/remove"),
                      ("GET", "/admin/users"),
                      ("POST", "/admin/users/search"),
                      ("GET", "/admin/jobs")}
    for r in admin_api.router.routes:
        assert "{" not in r.path
        assert not r.dependant.query_params
        assert not r.dependant.body_params


def test_the_switches_stay_as_production_has_them():
    """Shipping the admin API changes nothing for anonymous production:
    no switch is read differently, the gate and the guard stay off."""
    assert access.gate() == "off" and guard_mod.mode() == "off"
    assert admin_api.switches() == {"auth": "off", "access_gate": "off",
                                    "cost_guard": "off", "billing": "off"}
    assert math.isclose(admin_api._local_midnight(NOW, timezone.utc),
                        NOW - 10 * 3600)
    assert identity.normalize_email("Owner@Example.com") == \
        "owner@example.com"


# ── the dashboard's reads don't grow with the accounts ──────────────


@pytest.fixture
def statements(monkeypatch):
    """Counts the SQL statements sent to the suite's database (the jobs
    store's and the accounts'): {"n": count}."""
    from backend import db
    box = {"n": 0}
    if db.active() == "postgres":
        import psycopg
        for cls in (psycopg.Connection, psycopg.Cursor):
            def counted(self, *a, _orig=cls.execute, **k):
                box["n"] += 1
                return _orig(self, *a, **k)
            monkeypatch.setattr(cls, "execute", counted)
        yield box
        return
    conns = [accounts._db(), store._conn]

    def trace(_sql):
        box["n"] += 1
    for conn in conns:
        conn.set_trace_callback(trace)
    try:
        yield box
    finally:
        for conn in conns:
            conn.set_trace_callback(None)


def _population(first: int, n: int, now: float) -> None:
    """n accounts, as the closed beta has them: verified addresses, every
    third on an activated beta grant, every third with a plan, spend
    and a charged upload each; one more account on each grant (a Gmail
    variant's, say)."""
    for i in range(first, first + n):
        uid, addr = f"user_{i:03d}", f"p{i}@example.com"
        _user(uid, addr, created=now - (40 - i % 30) * DAY,
              seen=now - i * 60, checked=now - 60)
        if i % 3 == 0:
            accounts.beta_upsert([addr], added_by="svc:admin",
                                 now=now - 9 * DAY)
            accounts.beta_touch(identity.normalize_email(addr), uid,
                                now=now - 8 * DAY)
            _user(f"user_{i:03d}_b", addr, checked=now - 60)
        elif i % 3 == 1:
            add_sub(f"sub_{i}", user_id=uid, plan="starter")
        _spend(uid, 0.5 + i % 4, now - 3600 * (1 + i % 20))
        accounts.charge(f"job_{i}", uid, 60 * (1 + i % 5), enforce=False,
                        now=now - 7200)


@pytest.mark.parametrize("path", [
    "/admin/overview", "/admin/users?limit=2",
    "/admin/users?limit=2&sort=minutes", "/admin/users?limit=2&access=beta",
    "/admin/jobs?view=failed", "/admin/jobs?view=running"])
def test_the_dashboards_reads_dont_grow_with_the_accounts(
        client, monkeypatch, statements, path):
    """GET /admin/overview, /admin/users (a page) and /admin/jobs read
    every table once, not once per account: with 4 times as many
    accounts they send the same number of statements (a page of the
    users list reads per row of the page only)."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    monkeypatch.setenv("CLEO_ACCESS_GATE", "on")
    monkeypatch.setenv("CLEO_COST_GUARD", "on")
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@example.com")
    now = time.time()
    _user(OWNER, "owner@example.com", checked=now - 60)
    _population(0, 6, now)

    def measured() -> int:
        assert client.get(path, headers=ADMIN).status_code == 200  # warm
        statements["n"] = 0
        assert client.get(path, headers=ADMIN).status_code == 200
        return statements["n"]
    few = measured()
    _population(6, 18, now)
    many = measured()
    assert many == few, (few, many)


def test_customers_dont_make_the_dashboard_read_more(
        client, monkeypatch, billing_on, add_contract, statements):
    """The same with contracts: running ones with minutes given back, and
    ended ones whose videos may still be finished."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", TOKEN)
    monkeypatch.setenv("CLEO_ACCESS_GATE", "on")
    monkeypatch.setenv("CLEO_COST_GUARD", "on")
    now = time.time()

    def customers(start: int, n: int) -> None:
        for i in range(start, start + n):
            uid = f"user_{i:03d}"
            sub = add_contract(uid, "pro")["subscription_id"]
            _spend(uid, 5.0, now - 60)
            if i % 2:
                contracts.credit_add(uid, 600, period="now", reason="x",
                                     created_by="o")
            else:
                accounts._tx(lambda c, sub=sub: contracts.end_tx(
                    c, sub, at=now, reason="stripe"))

    def measured() -> int:
        for _ in range(2):                 # the first round warms up
            statements["n"] = 0
            for path in ("/admin/users?limit=2&sort=minutes",
                         "/admin/overview"):
                assert client.get(path, headers=ADMIN).status_code == 200
        return statements["n"]
    customers(0, 4)
    few = measured()
    customers(4, 12)
    many = measured()
    assert many == few, (few, many)
    users = [f"user_{i:03d}" for i in range(16)]
    bulk = {u: guard_mod.user_spend(u)["day_budget_usd"] for u in users}
    with accounts.preloaded():
        assert bulk == {u: guard_mod.user_spend(u)["day_budget_usd"]
                        for u in users}
    assert set(bulk.values()) == {26.4}


def test_the_bulk_read_changes_no_answer(monkeypatch):
    """The dashboard's answers are the same whether every account is
    read on its own or all at once (accounts.preloaded): the overview,
    every page and sort of the users list, the running and failed
    videos — usage at a grant month's start included."""
    import contextlib
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    monkeypatch.setenv("CLEO_ACCESS_GATE", "on")
    monkeypatch.setenv("CLEO_COST_GUARD", "on")
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@example.com")
    now = time.time()
    _user(OWNER, "owner@example.com", checked=now - 60)
    accounts.charge("job_owner", OWNER, 120, enforce=False, now=now - 60)
    _population(0, 9, now)
    grant = accounts.beta_get("p0@example.com")
    start = accounts.BetaGrant.from_row(grant).month(now)[0]
    accounts.charge("job_edge", "user_000", 30, enforce=False, now=start)
    accounts.refund("job_3")
    _job("user_001", status="error")
    # Before each period's start (and inside what the bulk read reads):
    # not this period's minutes.
    _usage("old_grant", "user_000", 600, now - 20 * DAY,
           grant=grant["grant_id"], beta=600)
    _usage("old_plan", "user_001", 900, now - 15 * DAY)
    _usage("owner_before", OWNER, 300, now - 40 * DAY)
    # Two subscriptions of one plan: the newer one's period counts.
    add_sub("sub_1b", user_id="user_001", plan="starter",
            created_at=now - 3 * DAY, ls_updated_at=now - 3 * DAY)
    _usage("between", "user_001", 120, now - 5 * DAY)
    # Drew on the grant, then changed its address: in the grant's budget
    # by its usage rows only.
    _user("user_moved", "elsewhere@example.com", checked=now - 60)
    _usage("moved_away", "user_moved", 60, now - 3600,
           grant=grant["grant_id"], beta=60)
    _spend("user_moved", 9.0, now - 1800)

    def answers() -> str:
        out = {"overview": admin_api.overview(now, CET),
               "running": admin_api.running_report(now),
               "failed": admin_api.failed_report(now)}
        for sort in admin_api.USER_SORTS:
            for which in admin_api.ACCESS_FILTERS:
                out[f"{sort}/{which}"] = admin_api.users_report(
                    now, limit=4, offset=1, sort=sort, access_filter=which,
                    tz=CET)
        for key in ("overview", "running", "failed"):
            out[key].pop("as_of", None)
        return json.dumps(out, sort_keys=True, default=str)
    bulk = answers()
    monkeypatch.setattr(accounts, "preloaded",
                        lambda *a, **k: contextlib.nullcontext())
    assert answers() == bulk


def test_a_sign_in_while_the_bulk_read_runs_is_seen_at_once(monkeypatch,
                                                           beta_add):
    """What the guard keeps for the whole process is read from the
    database, never from a dashboard request's bulk read: the accounts
    verified with one address (access.key_accounts, rebuilt at once
    when a cached identity changes) and the owner's accounts
    (access.owner_ids). A re-created account signs in with the approved
    address while GET /admin/overview runs — another request, after the
    overview's bulk read, before its guard numbers: right after it, both
    accounts are in the grant's budget (22.50 USD the new one booked
    for projects it took over refuses the old one too), and the owner's
    new account is the owner's."""
    import threading
    monkeypatch.setenv("CLEO_COST_GUARD", "on")
    monkeypatch.setenv("CLEO_OWNER_EMAILS", "owner@example.com")
    now = time.time()
    addr = "beta_person@example.com"
    key = identity.normalize_email(addr)
    _user(OWNER, "owner@example.com", checked=now - DAY)
    _user("user_a", addr, checked=now - DAY)
    beta_add(addr, now=now - 2 * DAY, activated_at=now - DAY,
             user_id="user_a")
    accounts.charge("j_a", "user_a", 60, enforce=True, now=now - 7200)
    _spend("user_a", 1.0, now - 3600)
    assert access.key_accounts(key) == ("user_a",)
    real = admin_api.switches

    def switches_while_others_sign_in():
        def sign_ins():                     # GET /me of other requests
            accounts.set_identity("user_b", addr, True)
            accounts.set_identity("user_owner2", "owner@example.com", True)
        t = threading.Thread(target=sign_ins)
        t.start()
        t.join()
        return real()
    monkeypatch.setattr(admin_api, "switches", switches_while_others_sign_in)
    assert admin_api.overview(time.time())["unavailable"] == []
    monkeypatch.setattr(admin_api, "switches", real)
    assert access.key_accounts(key) == ("user_a", "user_b")
    assert access.budget_scope("user_a").accounts == (
        "user_a", accounts.stand_in(accounts.beta_get(key)["grant_id"]),
        "user_b")
    assert access.owner_ids() == {OWNER, "user_owner2"}
    _spend("user_b", 22.5, time.time() - 600, stage="render")
    with pytest.raises(guard_mod.UsageLimit) as refused:
        guard_mod.check(User(id="user_a"), action="upload", export=False)
    assert refused.value.scope == "day"
