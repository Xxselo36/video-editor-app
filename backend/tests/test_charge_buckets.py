"""Phase 2 two-bucket minutes (backend/accounts.py charge, true_up,
refund, minutes_summary; decision D5): one usage row per job, the beta
grant's month charged first, then the plan's period; refused only when
both together are short; the refund gives both parts back; the true-up
lands in the row's bucket; parallel charges never overspend, also two
accounts on one grant (lock order user → grant). Runs on the suite's
database (SQLite, or Postgres with CLEO_TEST_DB=postgres: parallel
threads on separate pooled connections)."""
from __future__ import annotations

import threading
from datetime import datetime, timezone

import pytest

from backend import accounts

ADDR = "person@example.com"
MIN = 60.0


def _ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


# Activated mid-month: the grant month (the 10th → the 10th) and the plan
# period (a test plan: the calendar month) end at different times.
A = _ts("2026-03-10T08:00:00")
T = A + 3600


@pytest.fixture
def both(beta_add):
    """user_a: test plan starter (90 min a calendar month) and an active
    beta grant (300 min a grant month)."""
    accounts.set_identity("user_a", ADDR, True, now=A)
    row = beta_add(ADDR, now=A, activated_at=A, user_id="user_a")
    accounts.set_test_plan("user_a", "starter")
    return row


def _row(job_id):
    u = accounts.get_usage(job_id)
    return u["seconds_billed"], u["beta_seconds"], u["grant_id"]


def test_the_grant_pays_first_then_the_plan(both):
    gid = both["grant_id"]
    ent = accounts.charge("j1", "user_a", 200 * MIN, enforce=True, now=T)
    assert (ent.plan, ent.source, ent.beta.id) == ("starter", "test", gid)
    assert _row("j1") == (12000, 12000.0, gid)
    # 150 min: the grant's last 100, then 50 of the plan's
    accounts.charge("j2", "user_a", 150 * MIN, enforce=True, now=T)
    assert _row("j2") == (9000, 6000.0, gid)
    plan_start = accounts.period_for(ent, T)[0]
    assert plan_start == _ts("2026-03-01T00:00:00")
    assert accounts.used_seconds("user_a", plan_start) == 50 * MIN
    assert accounts.beta_used_seconds(gid, A) == 300 * MIN
    # the plan alone pays once the grant's month is used up
    accounts.charge("j3", "user_a", 10 * MIN, enforce=True, now=T)
    assert _row("j3") == (600, 0.0, None)


def test_a_refusal_counts_both_buckets_and_says_when_minutes_come(both):
    accounts.charge("j1", "user_a", 300 * MIN, enforce=True, now=T)
    accounts.charge("j2", "user_a", 50 * MIN, enforce=True, now=T)
    with pytest.raises(accounts.QuotaExceeded) as e:
        accounts.charge("j3", "user_a", 41 * MIN, enforce=True, now=T)
    # 40 plan minutes left; new ones come first with the plan's April
    assert (e.value.remaining_seconds, e.value.needed_seconds) == (
        40 * MIN, 41 * MIN)
    assert e.value.resets_at == _ts("2026-04-01T00:00:00")
    assert accounts.get_usage("j3") is None
    # beta-only: the next grant month
    accounts.set_test_plan("user_a", "none")
    with pytest.raises(accounts.QuotaExceeded) as e:
        accounts.charge("j4", "user_a", 1, enforce=True, now=T)
    assert e.value.resets_at == _ts("2026-04-10T08:00:00")


def test_a_refund_gives_both_parts_back(both):
    accounts.charge("j1", "user_a", 250 * MIN, enforce=True, now=T)
    accounts.charge("j2", "user_a", 100 * MIN, enforce=True, now=T)  # 50+50
    assert accounts.refund("j2", "infra") is True
    gid = both["grant_id"]
    assert accounts.beta_used_seconds(gid, A) == 250 * MIN
    assert accounts.used_seconds("user_a", _ts("2026-03-01T00:00:00")) == 0
    # both parts free again
    accounts.charge("j3", "user_a", 140 * MIN, enforce=True, now=T)
    assert accounts.refund("j2", "again") is False


def test_the_true_up_lands_in_the_rows_bucket(both):
    gid = both["grant_id"]
    accounts.charge("beta", "user_a", 100, enforce=True, now=T)
    assert accounts.true_up("beta", 130.4) == 31
    assert _row("beta") == (131, 131.0, gid)
    accounts.charge("fill", "user_a", 300 * MIN - 131, enforce=True, now=T)
    accounts.charge("split", "user_a", 100, enforce=False, now=T)
    accounts.set_test_plan("user_a", "starter")
    # a row the plan paid (part of): the rest of the video is the plan's
    accounts.charge("plan", "user_a", 100, enforce=True, now=T)
    assert accounts.true_up("plan", 200) == 100
    assert _row("plan") == (200, 0.0, None)
    assert accounts.true_up("split", 150) == 50
    assert _row("split")[1] == 0.0        # the grant was already used up
    # within the tolerance nothing moves; a refunded row is never charged
    assert accounts.true_up("beta", 133) == 0
    accounts.refund("plan")
    assert accounts.true_up("plan", 400) == 0


def test_a_charge_of_unknown_length_on_the_grant_is_trued_up_there(both):
    """An upload whose length nobody could read: the least an upload is
    charged goes on the grant, what the analysis finds beyond it too."""
    accounts.set_test_plan("user_a", "none")
    gid = both["grant_id"]
    accounts.charge("j0", "user_a", 0, enforce=False, now=T)
    assert _row("j0") == (60, 60.0, gid)
    assert accounts.true_up("j0", 125.0) == 65
    assert _row("j0") == (125, 125.0, gid)


def test_not_enforced_overflow_goes_to_the_plan_or_the_grant(both):
    """enforce=False never refuses: what doesn't fit goes on the plan
    (over its limit), or — without a plan — on the grant."""
    accounts.charge("j1", "user_a", 400 * MIN, enforce=False, now=T)
    assert _row("j1") == (24000, 18000.0, both["grant_id"])
    plan_start = _ts("2026-03-01T00:00:00")
    assert accounts.used_seconds("user_a", plan_start) == 100 * MIN
    accounts.set_test_plan("user_a", "none")
    accounts.charge("j2", "user_a", 50 * MIN, enforce=False, now=T)
    assert _row("j2") == (3000, 3000.0, both["grant_id"])
    # nothing grants access: recorded, no grant
    assert accounts.charge("j3", "user_x", 60, enforce=False, now=T) is None
    assert _row("j3") == (60, 0.0, None)
    with pytest.raises(accounts.SubscriptionRequired):
        accounts.charge("j4", "user_x", 60, enforce=True, now=T)


def test_old_rows_count_for_the_plan(both):
    """A row from before the beta (beta_seconds and grant_id NULL) is the
    plan's, whole."""
    accounts._tx(lambda conn: conn.execute(
        "INSERT INTO usage (job_id, user_id, seconds_billed, created_at) "
        "VALUES (?, ?, ?, ?)", ("old", "user_a", 600.0, accounts.ts(T))))
    assert accounts.used_seconds("user_a", _ts("2026-03-01T00:00:00")) == 600
    assert accounts.beta_used_seconds(both["grant_id"], A) == 0


# ── the summary ──────────────────────────────────────────────────────


def test_the_summary_shows_both_buckets(both):
    accounts.charge("j1", "user_a", 310 * MIN, enforce=True, now=T)
    ent = accounts.entitlement("user_a", now=T)
    s = accounts.minutes_summary("user_a", ent, now=T)
    assert s["buckets"] == [
        {"kind": "beta", "limit_seconds": 18000.0, "used_seconds": 18000.0,
         "remaining_seconds": 0.0, "period_start": "2026-03-10T08:00:00Z",
         "period_end": "2026-04-10T08:00:00Z"},
        {"kind": "plan", "limit_seconds": 5400.0, "used_seconds": 600.0,
         "remaining_seconds": 4800.0, "period_start": "2026-03-01T00:00:00Z",
         "period_end": "2026-04-01T00:00:00Z"}]
    assert (s["limit"], s["used"], s["remaining"]) == (390.0, 310.0, 80.0)
    assert (s["limit_seconds"], s["used_seconds"],
            s["remaining_seconds"]) == (23400.0, 18600.0, 4800.0)
    # the period of the bucket that renews first
    assert (s["period_start"], s["period_end"]) == (
        "2026-03-01T00:00:00Z", "2026-04-01T00:00:00Z")
    assert s["unlimited"] is False
    assert accounts.renews_at(ent, T) == _ts("2026-04-01T00:00:00")


def test_in_the_grants_last_month_the_summary_points_at_the_renewal(both):
    """The grant's last month renews nothing (the grant ends): the period
    shown is the plan's, whose minutes do come back; without a plan the
    last month, which ends with the grant (GET /me: access.beta.until)."""
    last = _ts("2027-02-20T00:00:00")       # in month 11: Feb 10 → Mar 10
    ent = accounts.entitlement("user_a", now=last)
    s = accounts.minutes_summary("user_a", ent, now=last)
    assert [b["period_end"] for b in s["buckets"]] == [
        "2027-03-10T08:00:00Z", "2027-03-01T00:00:00Z"]
    assert s["period_end"] == "2027-03-01T00:00:00Z"
    later = _ts("2027-03-02T00:00:00")      # the plan renewed meanwhile
    s = accounts.minutes_summary("user_a", ent, now=later)
    assert (s["period_start"], s["period_end"]) == (
        "2027-03-01T00:00:00Z", "2027-04-01T00:00:00Z")
    assert accounts.renews_at(ent, later) == _ts("2027-04-01T00:00:00")
    accounts.set_test_plan("user_a", "none")
    ent = accounts.entitlement("user_a", now=later)
    s = accounts.minutes_summary("user_a", ent, now=later)
    assert (s["period_start"], s["period_end"]) == (
        "2027-02-10T08:00:00Z", "2027-03-10T08:00:00Z")
    assert ent.beta.until == _ts("2027-03-10T08:00:00")
    assert accounts.renews_at(ent, later) is None


def test_a_plan_alone_reads_as_before(monkeypatch):
    accounts.set_test_plan("user_p", "pro")
    accounts.charge("j", "user_p", 90, enforce=True, now=T)
    ent = accounts.entitlement("user_p", now=T)
    s = accounts.minutes_summary("user_p", ent, now=T)
    assert (s["limit"], s["used"], s["remaining"]) == (240.0, 1.5, 238.5)
    assert [b["kind"] for b in s["buckets"]] == ["plan"]
    assert (s["period_start"], s["period_end"]) == (
        "2026-03-01T00:00:00Z", "2026-04-01T00:00:00Z")


def test_the_owner_is_unlimited_and_still_booked(owner_email):
    accounts.set_identity("user_o", owner_email, True, now=A)
    ent = accounts.entitlement("user_o", now=T)
    assert (ent.plan, ent.source, ent.unlimited, ent.beta) == (
        None, "owner", True, None)
    accounts.charge("j1", "user_o", 10_000 * MIN, enforce=True, now=T)
    accounts.charge("j0", "user_o", 60, enforce=True,
                    now=_ts("2026-02-27T00:00:00"))   # last month
    assert _row("j1") == (600000, 0.0, None)
    s = accounts.minutes_summary("user_o", ent, now=T)
    assert s == {"limit": None, "used": 10000.0, "remaining": None,
                 "limit_seconds": None, "used_seconds": 600000.0,
                 "remaining_seconds": None,
                 "period_start": "2026-03-01T00:00:00Z",
                 "period_end": "2026-04-01T00:00:00Z", "unlimited": True,
                 "buckets": []}
    assert accounts.renews_at(ent, T) is None


# ── parallel charges ─────────────────────────────────────────────────


def _race(n, charge):
    ok, refused = [], []
    barrier = threading.Barrier(n)

    def one(i):
        barrier.wait()
        try:
            charge(i)
            ok.append(i)
        except accounts.QuotaExceeded:
            refused.append(i)
    threads = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return ok, refused


def test_twenty_parallel_charges_never_overspend_both_buckets(both,
                                                             monkeypatch):
    monkeypatch.setenv("CLEO_BETA_MINUTES", "10")                # 600 s
    monkeypatch.setitem(accounts.PLAN_MINUTES, "starter", 10)    # 600 s
    ok, refused = _race(20, lambda i: accounts.charge(
        f"p{i}", "user_a", 100, enforce=True, now=T))
    assert (len(ok), len(refused)) == (12, 8)
    assert accounts.beta_used_seconds(both["grant_id"], A) == 600
    assert accounts.used_seconds("user_a", _ts("2026-03-01T00:00:00")) == 600


def test_two_accounts_on_one_grant_serialize_on_its_lock(beta_add,
                                                        monkeypatch):
    """A re-created account (a new id, the same address) shares the grant:
    its charges serialize with the other account's on the grant's lock,
    taken after the user's (one order everywhere)."""
    for uid in ("user_1", "user_2"):
        accounts.set_identity(uid, ADDR, True, now=A)
    gid = beta_add(ADDR, now=A, activated_at=A, user_id="user_1")["grant_id"]
    monkeypatch.setenv("CLEO_BETA_MINUTES", "10")                # 600 s
    locks: list[tuple[str, str]] = []
    real_tx, real_lock = accounts._tx, accounts._xact_lock

    def tx(fn, lock_key=None):
        locks.append(("tx", lock_key))
        return real_tx(fn, lock_key=lock_key)

    def xact(conn, key):
        locks.append(("xact", key))
        return real_lock(conn, key)
    monkeypatch.setattr(accounts, "_tx", tx)
    monkeypatch.setattr(accounts, "_xact_lock", xact)
    accounts.charge("first", "user_1", 100, enforce=True, now=T)
    assert locks == [("tx", "user:user_1"), ("xact", f"grant:{gid}")]
    ok, refused = _race(10, lambda i: accounts.charge(
        f"r{i}", ("user_1", "user_2")[i % 2], 100, enforce=True, now=T))
    assert (len(ok), len(refused)) == (5, 5)
    assert accounts.beta_used_seconds(gid, A) == 600
