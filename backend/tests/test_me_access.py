"""Phase 2 GET /me (backend/main.py me, backend/access.py sign_in /
me_fields; plan §5.8 and the web plan's §4): `access` {gate, can_process,
sources, owner, beta}, `admin`, `minutes` with billing off — for the gate
off / shadow / on and an account with nothing, a beta grant, a plan and
a grant, the owner. The fields of before keep their meaning; with every
switch off nothing is looked up. Placeholder addresses only."""
from __future__ import annotations

import time

import pytest

from backend import access, accounts, identity
from backend.auth import User

NOBODY, BETA, BOTH = ("nobody@example.com", "beta@example.com",
                      "both@example.com")


@pytest.fixture
def people(fake_clerk, auth_on, beta_add, owner_email, monkeypatch):
    """user_n: nothing; user_b: an approved address; user_pb: a test plan
    (pro) and an approved address; user_o: the owner (CLEO_OWNER_EMAILS
    is set by each test that wants it)."""
    fake_clerk.set("user_n", NOBODY)
    fake_clerk.set("user_b", BETA)
    fake_clerk.set("user_pb", BOTH)
    fake_clerk.set("user_o", owner_email)
    beta_add(BETA)
    beta_add(BOTH)
    accounts.set_test_plan("user_pb", "pro")
    monkeypatch.delenv("CLEO_OWNER_EMAILS", raising=False)
    return fake_clerk


def _me(client, bearer, uid):
    r = client.get("/me", headers=bearer(uid))
    assert r.status_code == 200
    return r.json()


def _beta_month(address):
    row = accounts.beta_get(address)
    start = float(row["activated_at"])
    return row, start, accounts.add_months(start, 1)


def test_the_fields_of_before_keep_their_meaning(client, people, bearer):
    me = _me(client, bearer, "user_x")          # no address anywhere
    assert me["auth_enabled"] is True
    assert me["user"] == {"id": "user_x", "email": None}
    assert me["billing"]["enabled"] is False
    assert (me["plan"], me["subscription"], me["minutes"]) == (None, None,
                                                                None)
    assert isinstance(me["media_token"], str)


def test_a_sandbox_key_sells_to_its_testers_only(client, people, bearer,
                                                 billing_on, monkeypatch):
    """The trial on the live server (DEPLOY.md 7.9): a tester sees plans,
    everybody else what is there without billing."""
    monkeypatch.setenv("CLEO_ACCESS_GATE", "on")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    monkeypatch.setenv("CLEO_BILLING_TESTERS", BETA)
    assert client.get("/billing/config").json()["enabled"] is True
    tester = _me(client, bearer, "user_b")
    assert tester["billing"] == {"enabled": True, "enforce": False,
                                 "test_mode": True}
    assert tester["order"] is None and tester["legal_buttons"] is False
    for uid in ("user_n", "user_pb"):
        other = _me(client, bearer, uid)
        assert other["billing"] == {"enabled": False, "enforce": False,
                                    "test_mode": True,
                                    "reason": "testers_only"}
        assert (other["plan"], other["subscription"]) == (None, None)
        assert not {"order", "contract", "legal_buttons"} & set(other)
    # What grants minutes grants them still.
    assert _me(client, bearer, "user_pb")["minutes"]["limit"] > 300
    # And nobody is sent to plans that aren't there for them.
    assert access.no_access_code("user_n") == "no_access"
    assert access.no_access_code("user_b") == "subscription_required"
    e = access.no_access_error(User("user_n"))
    assert (e.status_code, e.detail) == (403, "no_access")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_dummy")
    assert _me(client, bearer, "user_n")["billing"]["enabled"] is True
    assert access.no_access_code("user_n") == "subscription_required"


def test_gate_off_without_an_owner_is_today(client, people, bearer):
    """Today's accounts-on deployment: the address shown as before
    (billing.user_email: the stored one, else Clerk's once, then stored —
    never cached as verified), no identity for access, no grant started;
    everyone can process, nothing is metered."""
    for _ in range(2):
        for uid in ("user_n", "user_b", "user_pb"):
            me = _me(client, bearer, uid)
            assert me["access"] == {"gate": "off", "can_process": True,
                                    "sources": ["plan"] if uid == "user_pb"
                                    else [], "owner": False, "beta": None}
            assert me["admin"] is False and me["minutes"] is None
            assert "email_verified" not in me["user"]
    assert people.calls == ["user_n", "user_b", "user_pb"]
    row = accounts.get_user("user_b")
    assert row["email"] == BETA and row["email_verified"] is None
    assert row["email_checked_at"] is None
    assert accounts.beta_get(BETA)["activated_at"] is None


def test_gate_off_with_an_owner_listed(client, people, bearer, owner_email,
                                       monkeypatch):
    """The owner list alone turns the identity on: the owner is admin,
    an approved address's first sign-in starts its grant — and nothing is
    metered yet (no minutes)."""
    monkeypatch.setenv("CLEO_OWNER_EMAILS", owner_email)
    me = _me(client, bearer, "user_o")
    assert me["user"] == {"id": "user_o", "email": owner_email,
                          "email_verified": True}
    assert me["access"] == {"gate": "off", "can_process": True,
                            "sources": ["owner"], "owner": True,
                            "beta": None}
    assert me["admin"] is True and me["minutes"] is None
    me = _me(client, bearer, "user_b")
    assert me["access"]["sources"] == ["beta"]
    assert me["access"]["beta"]["active"] is True and me["minutes"] is None


@pytest.mark.parametrize("mode", ["shadow", "on"])
def test_an_account_with_nothing(client, people, bearer, gate, mode):
    gate(mode)
    me = _me(client, bearer, "user_n")
    assert me["access"] == {"gate": mode, "can_process": mode == "shadow",
                            "sources": [], "owner": False, "beta": None}
    assert me["admin"] is False and me["minutes"] is None
    assert me["user"] == {"id": "user_n", "email": NOBODY,
                          "email_verified": True}


@pytest.mark.parametrize("mode", ["shadow", "on"])
def test_a_beta_account(client, people, bearer, gate, mode):
    gate(mode)
    me = _me(client, bearer, "user_b")              # the first sign-in
    row, start, end = _beta_month(BETA)
    assert abs(start - time.time()) < 60
    until = accounts.add_months(start, 12)
    assert me["access"] == {
        "gate": mode, "can_process": True, "sources": ["beta"],
        "owner": False,
        "beta": {"active": True, "activated_at": accounts.iso(start),
                 "until": accounts.iso(until), "minutes_per_month": 300.0}}
    assert me["admin"] is False
    assert me["minutes"] == {
        "limit": 300.0, "used": 0.0, "remaining": 300.0,
        "limit_seconds": 18000.0, "used_seconds": 0.0,
        "remaining_seconds": 18000.0, "period_start": accounts.iso(start),
        "period_end": accounts.iso(end), "unlimited": False,
        "buckets": [{"kind": "beta", "limit_seconds": 18000.0,
                     "used_seconds": 0.0, "remaining_seconds": 18000.0,
                     "period_start": accounts.iso(start),
                     "period_end": accounts.iso(end)}]}
    accounts.charge("j1", "user_b", 750, enforce=True)
    m = _me(client, bearer, "user_b")["minutes"]
    assert (m["used"], m["remaining"], m["used_seconds"]) == (12.5, 287.5,
                                                              750.0)


def test_a_plan_and_a_grant(client, people, bearer, gate):
    gate("on")
    me = _me(client, bearer, "user_pb")
    assert me["access"]["sources"] == ["plan", "beta"]
    m = me["minutes"]
    assert [b["kind"] for b in m["buckets"]] == ["beta", "plan"]
    assert (m["limit"], m["limit_seconds"]) == (540.0, 32400.0)
    # the period of the bucket that ends first
    ends = sorted(b["period_end"] for b in m["buckets"])
    assert m["period_end"] == ends[0]


@pytest.mark.parametrize("mode", ["shadow", "on"])
def test_the_owner(client, people, bearer, gate, mode, owner_email,
                   monkeypatch):
    gate(mode)
    monkeypatch.setenv("CLEO_OWNER_EMAILS", owner_email.upper())
    me = _me(client, bearer, "user_o")
    assert me["access"] == {"gate": mode, "can_process": True,
                            "sources": ["owner"], "owner": True,
                            "beta": None}
    assert me["admin"] is True
    m = me["minutes"]
    assert m["unlimited"] is True and m["buckets"] == []
    assert m["limit"] is None and m["remaining_seconds"] is None


def test_an_expired_grant_shows_inactive_a_removed_one_nothing(
        client, people, bearer, gate, beta_add):
    gate("on")
    long_ago = time.time() - 400 * 86400
    beta_add("old@example.com", now=long_ago, activated_at=long_ago,
             user_id="user_old")
    people.set("user_old", "old@example.com")
    me = _me(client, bearer, "user_old")
    assert me["access"]["can_process"] is False and me["minutes"] is None
    beta = me["access"]["beta"]
    assert beta["active"] is False
    assert beta["until"] == accounts.iso(accounts.add_months(long_ago, 12))
    accounts.beta_remove(["old@example.com"])
    assert _me(client, bearer, "user_old")["access"]["beta"] is None


def test_billing_on_keeps_its_fields_and_adds_the_buckets(client, people,
                                                          billing_on,
                                                          bearer):
    accounts.set_test_plan("user_p", "studio")
    me = _me(client, bearer, "user_p")
    assert me["plan"] == "studio" and me["billing"]["enabled"] is True
    assert me["minutes"]["limit"] == 630.0
    assert [b["kind"] for b in me["minutes"]["buckets"]] == ["plan"]
    assert me["access"]["sources"] == ["plan"]


def test_the_service_user_gets_no_access_block(client, people, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    me = client.get("/me", headers={"X-Admin-Token": "s3cret"}).json()
    assert me["user"]["id"] == "svc:admin"
    assert "access" not in me and "admin" not in me


# ── seen times ───────────────────────────────────────────────────────


def test_last_seen_is_written_at_most_hourly(client, people, bearer, gate):
    gate("on")
    t0 = float(int(time.time()))      # whole seconds: Postgres keeps µs
    access.sign_in(User(id="user_b"), now=t0)
    assert accounts.get_user("user_b")["last_seen_at"] == pytest.approx(t0)
    row = accounts.beta_get(BETA)
    assert (row["first_seen_at"], row["last_seen_at"]) == (
        pytest.approx(t0), pytest.approx(t0))
    access.sign_in(User(id="user_b"), now=t0 + 1800)
    assert accounts.get_user("user_b")["last_seen_at"] == pytest.approx(t0)
    assert accounts.beta_get(BETA)["last_seen_at"] == pytest.approx(t0)
    access.sign_in(User(id="user_b"), now=t0 + 3600)
    assert accounts.get_user("user_b")["last_seen_at"] == pytest.approx(
        t0 + 3600)
    row = accounts.beta_get(BETA)
    assert (row["first_seen_at"], row["last_seen_at"]) == (
        pytest.approx(t0), pytest.approx(t0 + 3600))
    # GET /me writes it too (every signed-in account, the gate off too)
    _me(client, bearer, "user_n")
    assert accounts.get_user("user_n")["last_seen_at"] is not None


# ── the address is put right at the sign-in service ──────────────────


def test_another_main_address_counts_within_half_a_minute(
        client, people, bearer, gate, clock):
    """Signed up with a hidden address, approved with the real one: whoever
    makes that one the main address in the profile read "not in the beta"
    for up to six hours more."""
    gate("on")
    assert _me(client, bearer, "user_n")["access"]["can_process"] is False
    people.set("user_n", BETA)
    clock.forward(29)
    assert _me(client, bearer, "user_n")["access"]["can_process"] is False
    assert people.calls == ["user_n"]
    clock.forward(1)
    me = _me(client, bearer, "user_n")
    assert me["user"]["email"] == BETA
    assert me["access"]["sources"] == ["beta"]
    assert me["access"]["beta"]["active"] is True   # its months run from now
    assert people.calls == ["user_n"] * 2
    # And whoever is in is asked about as rarely as before.
    clock.forward(6 * 3600 - 1)
    _me(client, bearer, "user_n")
    assert people.calls == ["user_n"] * 2


def test_paid_work_starts_with_the_new_address_too(people, gate, clock):
    gate("on")
    user = User(id="user_n")
    assert not access.entitled(user)
    people.set("user_n", BETA)
    clock.forward(30)
    access.check(user, "upload")


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_nobody_is_looked_up_again_where_nobody_is_refused(
        client, people, bearer, gate, clock, owner_email, monkeypatch, mode):
    monkeypatch.setenv("CLEO_OWNER_EMAILS", owner_email)
    gate(mode)
    for _ in range(3):
        _me(client, bearer, "user_n")
        clock.forward(600)
    assert people.calls == ["user_n"]


def test_a_crowd_that_waits_costs_nobody_the_first_look(people, gate, clock):
    """Thousands may sign up who aren't in the beta. Looking again is a
    favour: so many a minute, and none while the service fails."""
    gate("on")
    crowd = [User(id=f"user_{n}") for n in range(100)]
    for user in crowd:
        access.entitled(user)
    clock.forward(60)
    people.calls.clear()
    for user in crowd:
        access.entitled(user)
    assert len(people.calls) == identity.SOONER_A_MINUTE == 60
    clock.forward(61)
    people.down = True
    people.calls.clear()
    for user in crowd:
        access.entitled(user)
    assert len(people.calls) == 1
    people.down = False
    clock.forward(61)
    people.set("user_99", BETA)
    assert access.entitled(crowd[99])
