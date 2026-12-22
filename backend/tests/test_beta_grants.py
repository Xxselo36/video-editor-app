"""Phase 2 beta grants (backend/accounts.py, backend/access.py; decision
D1 as changed by the owner): a grant's months start at its activation —
the first sign-in with the approved, verified address — not on the day
it was added; before that it counts nothing. CLEO_BETA_MINUTES (300)
minutes per grant month k = [add_months(activated_at, k),
add_months(activated_at, k + 1)), ending at add_months(activated_at,
12); removal stops it at once; re-adding starts a new window at the next
sign-in; keyed by the address (a re-created account shares the grant).
Placeholder addresses only."""
from __future__ import annotations

import threading
from datetime import datetime, timezone

import pytest

from backend import access, accounts, identity
from backend.auth import User
from backend.jobs import store

ADDR = "person@example.com"
MIN = 60.0


def _ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


# Activated on a 31st: the grant months are clamped, never drifting.
A = _ts("2026-01-31T10:00:00")


def _verified(user_id: str, address: str = ADDR, now: float = A) -> None:
    """The user's verified primary address, as a Clerk lookup caches it."""
    accounts.set_identity(user_id, address, True, now=now)


def _approved_and_signed_in(beta_add, user_id="user_a", address=ADDR,
                            at=A) -> dict:
    _verified(user_id, address, now=at)
    return beta_add(address, now=at - 5 * 86400, activated_at=at,
                    user_id=user_id)


# ── activation: the first sign-in ────────────────────────────────────


def test_the_grant_starts_at_the_first_sign_in_not_the_add_date(
        fake_clerk, auth_on, gate, beta_add):
    gate("on")
    added = A - 10 * 86400
    beta_add(ADDR, now=added)
    fake_clerk.set("user_a", ADDR)
    # approved, not signed in yet: nothing counts
    assert accounts.beta_grant(ADDR, now=A) is None
    _verified("user_a")
    assert accounts.entitlement("user_a", now=A) is None
    assert accounts.beta_status(accounts.beta_get(ADDR), A) == "pending"
    # the first sign-in activates it, once
    access.sign_in(User(id="user_a"), now=A)
    row = accounts.beta_get(ADDR)
    assert row["activated_at"] == pytest.approx(A)
    assert row["added_at"] == pytest.approx(added)
    grant = accounts.beta_grant(ADDR, now=A)
    assert grant.until == accounts.add_months(A, 12) == _ts(
        "2027-01-31T10:00:00")
    assert grant.minutes == 300.0
    access.sign_in(User(id="user_a"), now=A + 40 * 86400)
    assert accounts.beta_get(ADDR)["activated_at"] == pytest.approx(A)
    ent = accounts.entitlement("user_a", now=A)
    assert (ent.plan, ent.source, ent.beta.id) == (None, "beta", row["grant_id"])


def test_a_request_that_starts_paid_work_is_a_sign_in_too(fake_clerk,
                                                          auth_on, gate,
                                                          beta_add):
    """A client that never asked GET /me: its first upload start
    activates the grant (and is let through)."""
    gate("on")
    beta_add(ADDR)
    fake_clerk.set("user_a", ADDR)
    access.check(User(id="user_a"), "upload")
    assert accounts.beta_get(ADDR)["activated_at"] is not None


def test_parallel_first_sign_ins_activate_once(fake_clerk, auth_on, gate,
                                               beta_add):
    gate("on")
    beta_add(ADDR)
    for uid in ("user_a", "user_b"):            # one address, two devices
        fake_clerk.set(uid, ADDR)
    times = [A + i for i in range(8)]
    barrier = threading.Barrier(len(times))

    def sign_in(i):
        barrier.wait()
        access.sign_in(User(id=("user_a", "user_b")[i % 2]), now=times[i])
    threads = [threading.Thread(target=sign_in, args=(i,))
               for i in range(len(times))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    activated = accounts.beta_get(ADDR)["activated_at"]
    assert any(activated == pytest.approx(t) for t in times)
    access.sign_in(User(id="user_a"), now=A - 3600)   # never moves it
    assert accounts.beta_get(ADDR)["activated_at"] == pytest.approx(
        activated)


def test_an_unverified_address_neither_matches_nor_activates(
        fake_clerk, auth_on, gate, beta_add, client, bearer):
    gate("on")
    beta_add(ADDR)
    fake_clerk.set("user_a", ADDR, verified=False)
    me = client.get("/me", headers=bearer("user_a")).json()
    assert me["access"]["can_process"] is False and me["access"]["beta"] is None
    assert accounts.beta_get(ADDR)["activated_at"] is None
    with pytest.raises(Exception) as e:
        access.check(User(id="user_a"), "upload")
    assert e.value.status_code == 403


def test_a_gmail_variant_reaches_the_grant(fake_clerk, auth_on, gate,
                                           beta_add):
    """The owner approved "Cleo.Placeholder_Beta@gmail.com"; the person
    signs in as cleoplaceholder_beta+news@googlemail.com — the same
    mailbox, the same key. (An "_" can't be in a real Gmail address: a
    placeholder that is nobody's.)"""
    gate("on")
    beta_add("Cleo.Placeholder_Beta@gmail.com")
    fake_clerk.set("user_a", "cleoplaceholder_beta+news@googlemail.com")
    access.sign_in(User(id="user_a"), now=A)
    assert accounts.entitlement("user_a", now=A).source == "beta"
    assert accounts.beta_get("cleoplaceholder_beta@gmail.com")[
        "user_id"] == "user_a"


# ── minutes per grant month ──────────────────────────────────────────


def test_three_hundred_minutes_in_every_grant_month(beta_add):
    _approved_and_signed_in(beta_add)
    accounts.charge("m0", "user_a", 300 * MIN, enforce=True, now=A + 86400)
    with pytest.raises(accounts.QuotaExceeded) as e:
        accounts.charge("m0+", "user_a", 1, enforce=True, now=A + 2 * 86400)
    feb28 = _ts("2026-02-28T10:00:00")
    assert (e.value.remaining_seconds, e.value.needed_seconds,
            e.value.resets_at) == (0.0, MIN, feb28)
    # grant month 1: Feb 28 → Mar 31 (Jan 31 + 1 month, clamped; + 2)
    accounts.charge("m1", "user_a", 300 * MIN, enforce=True, now=feb28)
    mar31 = _ts("2026-03-31T10:00:00")
    with pytest.raises(accounts.QuotaExceeded):
        accounts.charge("m1+", "user_a", 1, enforce=True, now=mar31 - 1)
    accounts.charge("m2", "user_a", 300 * MIN, enforce=True, now=mar31)
    grant = accounts.beta_grant(ADDR, now=mar31)
    assert grant.month(mar31) == (mar31, _ts("2026-04-30T10:00:00"))
    assert grant.month(feb28 + 86400) == (feb28, mar31)


def test_the_grant_ends_twelve_months_after_activation(beta_add):
    _approved_and_signed_in(beta_add)
    until = _ts("2027-01-31T10:00:00")
    last = _ts("2026-12-31T10:00:00")
    grant = accounts.beta_grant(ADDR, now=until - 1)
    assert grant.month(until - 1) == (last, until)
    assert grant.renews_at(until - 1) is None          # no 13th month
    accounts.charge("late", "user_a", 300 * MIN, enforce=True, now=last)
    with pytest.raises(accounts.QuotaExceeded) as e:
        accounts.charge("late+", "user_a", 1, enforce=True, now=until - 1)
    assert e.value.resets_at is None
    assert accounts.beta_grant(ADDR, now=until) is None
    assert accounts.entitlement("user_a", now=until) is None
    with pytest.raises(accounts.SubscriptionRequired):
        accounts.charge("after", "user_a", 1, enforce=True, now=until)
    assert accounts.beta_status(accounts.beta_get(ADDR), until) == "expired"


def test_the_grant_size_and_length_follow_the_environment(beta_add,
                                                          monkeypatch):
    monkeypatch.setenv("CLEO_BETA_MINUTES", "120")
    monkeypatch.setenv("CLEO_BETA_MONTHS", "3")
    _approved_and_signed_in(beta_add)
    grant = accounts.beta_grant(ADDR, now=A)
    assert (grant.minutes, grant.until) == (120.0, _ts("2026-04-30T10:00:00"))
    with pytest.raises(accounts.QuotaExceeded):
        accounts.charge("j", "user_a", 121 * MIN, enforce=True, now=A)


# ── removal, re-adding ───────────────────────────────────────────────


def test_removal_stops_access_at_once_running_work_finishes(
        fake_clerk, auth_on, gate, beta_add, client, bearer, r2):
    gate("on")
    beta_add(ADDR)
    fake_clerk.set("user_a", ADDR)
    h = bearer("user_a")
    assert client.get("/me", headers=h).json()["access"]["can_process"]
    presign = {"filename": "a.mp4", "size": 1234}
    assert client.post("/uploads/presign", headers=h,
                       json=presign).status_code == 200
    running = store.create(None, {}, owner_id="user_a")
    store.update(running.id, status="processing", progress=0.4)
    accounts.beta_remove([ADDR])
    r = client.post("/uploads/presign", headers=h, json=presign)
    assert (r.status_code, r.json()["code"]) == (403, "no_access")
    me = client.get("/me", headers=h).json()
    assert me["access"]["can_process"] is False
    assert me["access"]["beta"] is None and me["minutes"] is None
    got = store.get(running.id)
    assert (got.status, got.progress) == ("processing", 0.4)


def test_re_adding_starts_a_new_window_at_the_next_sign_in(fake_clerk,
                                                           auth_on, gate,
                                                           beta_add):
    gate("on")
    first = _approved_and_signed_in(beta_add)
    accounts.charge("old", "user_a", 100 * MIN, enforce=True, now=A + 60)
    accounts.beta_remove([ADDR], now=A + 86400)
    assert accounts.entitlement("user_a", now=A + 86400) is None
    back = A + 2 * 86400
    accounts.beta_upsert([ADDR], now=back)
    row = accounts.beta_get(ADDR)
    assert row["activated_at"] is None and row["grant_id"] == first["grant_id"]
    assert accounts.entitlement("user_a", now=back) is None   # pending
    fake_clerk.set("user_a", ADDR)
    signed = A + 3 * 86400
    access.sign_in(User(id="user_a"), now=signed)
    grant = accounts.beta_grant(ADDR, now=signed)
    assert grant.activated_at == pytest.approx(signed)
    assert grant.until == accounts.add_months(signed, 12)
    # a fresh 300 minutes: what was used before the new window is not
    accounts.charge("new", "user_a", 300 * MIN, enforce=True, now=signed)


def test_a_re_created_account_shares_the_grant(beta_add):
    """Keyed by the address: an account deleted and made again in Clerk
    (a new id, the same address) reaches the same grant and its minutes
    used."""
    _approved_and_signed_in(beta_add, user_id="user_old")
    accounts.charge("j1", "user_old", 200 * MIN, enforce=True, now=A + 60)
    _verified("user_new", ADDR, now=A + 120)
    ent = accounts.entitlement("user_new", now=A + 120)
    assert ent.beta.id == accounts.beta_get(ADDR)["grant_id"]
    summary = accounts.minutes_summary("user_new", ent, now=A + 120)
    assert summary["used_seconds"] == 200 * MIN
    assert summary["remaining_seconds"] == 100 * MIN
    with pytest.raises(accounts.QuotaExceeded) as e:
        accounts.charge("j2", "user_new", 150 * MIN, enforce=True,
                        now=A + 180)
    assert e.value.remaining_seconds == 100 * MIN


def test_two_parallel_uploads_for_the_last_minutes(beta_add):
    """One minute left, two uploads of a minute at once: exactly one is
    refused (the grant's sum and the insert are one transaction)."""
    _approved_and_signed_in(beta_add)
    accounts.charge("most", "user_a", 299 * MIN, enforce=True, now=A + 60)
    ok, refused = [], []
    barrier = threading.Barrier(2)

    def one(i):
        barrier.wait()
        try:
            accounts.charge(f"last{i}", "user_a", MIN, enforce=True,
                            now=A + 120)
            ok.append(i)
        except accounts.QuotaExceeded:
            refused.append(i)
    threads = [threading.Thread(target=one, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert (len(ok), len(refused)) == (1, 1)
    assert accounts.beta_used_seconds(
        accounts.beta_get(ADDR)["grant_id"], A) == 300 * MIN


def test_the_admin_can_read_a_grant_month(beta_add):
    """BetaGrant.from_row + beta_used_seconds: what the beta list shows
    per row (WP3) — also for an expired grant; None before activation."""
    row = _approved_and_signed_in(beta_add)
    accounts.charge("j", "user_a", 30 * MIN, enforce=True, now=A + 60)
    grant = accounts.BetaGrant.from_row(row)
    start, end = grant.month(A + 60)
    assert accounts.beta_used_seconds(grant.id, start) == 30 * MIN
    assert accounts.BetaGrant.from_row(
        beta_add("pending@example.com")) is None
    assert identity.normalize_email(row["email"]) == row["email_norm"]


def test_the_ss_twin_of_an_approved_domain_gets_nothing(
        fake_clerk, auth_on, gate, beta_add, client, bearer):
    """Approved: friend@strasse.example. A verified address on
    straße.example (IDNA 2008: xn--strae-oqa.example, another domain)
    neither matches nor activates the grant; the approved spelling in
    punycode or Unicode does."""
    gate("on")
    beta_add("friend@strasse.example")
    fake_clerk.set("user_twin", "friend@straße.example")
    me = client.get("/me", headers=bearer("user_twin")).json()
    assert me["access"]["can_process"] is False
    assert me["access"]["sources"] == [] and me["access"]["beta"] is None
    assert accounts.beta_get("friend@strasse.example")["activated_at"] is None
    beta_add("pal@straße.example")
    fake_clerk.set("user_pal", "pal@xn--strae-oqa.example")
    me = client.get("/me", headers=bearer("user_pal")).json()
    assert me["access"]["sources"] == ["beta"]
