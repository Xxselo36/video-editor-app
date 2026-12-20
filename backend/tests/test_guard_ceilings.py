"""The cost guard's ceilings (backend/guard.py, D6). A grant's months
bound the budgets' windows — a new grant month brings a new budget — and
two ceilings hold the plain rolling windows, which nothing bounds: at
most CLEO_GUARD_DAY_CEILING (1.4) × B1 in any 24 h and
CLEO_GUARD_MONTH_CEILING (1.15) × B30 in any 30 days, for a beta account
31.50 and 51.75 USD. Without them one approved address could cause two
day budgets (45 USD) within 24 h around each renewal — three addresses
renewing together trip the breaker for everyone — and about 1.5 month
budgets within 30 days across a 28-day grant month. The honest heavy
cases stay under them; an account without a grant (nothing bounds its
windows) meets its budgets first, as before.

Spend is booked as the paid stages book it (costs.tracking): many small
bookings, each when its stage ends, while the guard is asked when a
stage starts — an account passes a limit by at most the work it has in
flight, here one stage at a time."""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from itertools import repeat

import pytest

from backend import access, accounts
from backend import guard as G
from backend.auth import User
from backend.jobs import store
from test_cost_guard import (
    PER_MIN, _answer, _as, _grant_month_starting_at, _presign, _usage_limit)

DAY = 86400.0
HOUR = 3600.0
MINUTE = 60.0
B1, B30 = 22.5, 45.0          # a beta account's budgets (300 minutes)
C1, C30 = 31.5, 51.75         # and their ceilings
# The heavy-but-honest 30-minute video (D6: 1.52 USD) as its stages book
# it: the analysis, three full exports, the span re-transcriptions.
VIDEO = (("analyze", 0.62), ("render", 0.25), ("render", 0.25),
         ("render", 0.25), ("span", 0.15))
# Paid work that costs no minutes: one more export of a video it has.
EXPORT = ("render", 0.4)
# The most one stage in flight adds to what the guard saw.
STAGE_MAX = 0.62


def _approved(uid, addr, act, beta_add):
    """`addr` approved and first signed in at `act` (its grant months
    start there); `uid` its account, verified with it."""
    accounts.set_identity(uid, addr, True, now=act - 120)
    beta_add(addr, now=act - 60, activated_at=act, user_id=uid)


def _ask(uid, t):
    """The guard's answer for `uid` at time `t`, its budgets and
    ceilings (the breaker reads the clock: asked of it separately):
    None or the UsageLimit."""
    return G._budget_refusal(uid, access.allowance_minutes(uid), t)


def _book(uid, stage, usd, at):
    store.record_spend({"at": at, "owner_id": uid, "stage": stage,
                        "usd_providers": usd})


def _work(uid, t, stages, *, every=6 * MINUTE, until=None):
    """Paid work of `uid` from `t`, one stage every `every` seconds: the
    guard is asked when a stage starts, the stage booked when it ends
    (half way to the next; off the whole second, like the clock's
    times). Stops at the first refusal or at `until`: (the refusal or
    None, when it stopped, the USD booked)."""
    booked = 0.0
    for stage, usd in stages:
        if until is not None and t >= until:
            break
        refusal = _ask(uid, t)
        if refusal is not None:
            return refusal, t, booked
        _book(uid, stage, usd, t + every / 2 + 0.25)
        booked += usd
        t += every
    return None, t, booked


def _sum(uid, t, span, since=None):
    """`uid`'s bookings in the `span` seconds up to `t` — from `since`
    on when that is later: a bounded window."""
    start = t - span if since is None else max(t - span, since)
    return sum(float(r["usd_providers"]) for r in store.spend_rows(
        start, owner_id=uid) if float(r["at"]) <= t)


def _greedy(uid, t, until, *, stage=EXPORT, every=6 * MINUTE):
    """Exports whenever the guard lets `uid`, from `t` to `until`; when
    refused, again at resets_at — free then, still refused a second
    before. Each export it lets start is under both ceilings. Returns
    the refusals as (time, UsageLimit)."""
    refusals = []
    while t < until:
        e = _ask(uid, t)
        if e is None:
            assert _sum(uid, t, DAY) < C1 and _sum(uid, t, 30 * DAY) < C30
            _book(uid, *stage, t + every / 2 + 0.25)
            t += every
            continue
        refusals.append((t, e))
        assert e.resets_at == math.ceil(e.resets_at) and e.resets_at >= t
        if e.resets_at - 1 >= t:
            assert _ask(uid, e.resets_at - 1) is not None
        assert _ask(uid, e.resets_at) is None
        t = max(e.resets_at, t + 1)
    return refusals


# ── one address around its renewal ──────────────────────────────────


def test_one_address_around_a_renewal(client, r2, guard, gate, beta_add,
                                      monkeypatch):
    """Exports in the last hours of a grant month until the 24 h budget
    (22.50 USD) refuses them — until the renewal, which frees it first.
    The new grant month brings a new budget, so they go on; but the
    plain rolling 24 h still hold the evening before, and at the day
    ceiling (31.50 USD, not 45: two budgets) the guard refuses again,
    until enough of the evening's bookings have left the 24 h — not a
    second earlier. The caller hears that (429 usage_limit, scope
    day)."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    gate("on")
    guard("on")
    now = time.time()
    renewal = float(math.floor(now - 6 * HOUR))
    uid, addr = "user_r", "renewal_one@example.com"
    _approved(uid, addr, _grant_month_starting_at(renewal), beta_add)

    e, t, _ = _work(uid, renewal - 14 * HOUR, repeat(EXPORT), until=renewal)
    assert t < renewal
    assert (e.scope, e.budget_usd) == ("day", pytest.approx(B1))
    assert B1 <= e.usd < B1 + STAGE_MAX
    assert e.resets_at == renewal
    for at in (renewal - 3 * HOUR, renewal - 1):
        assert _ask(uid, at).budget_usd == pytest.approx(B1)

    e, t, after = _work(uid, renewal, repeat(EXPORT), until=now)
    assert 0 < after < B1                       # the new budget: not it
    assert (e.scope, e.budget_usd) == ("day", pytest.approx(C1))
    assert e.usd == pytest.approx(_sum(uid, t, DAY))
    assert C1 <= e.usd < C1 + STAGE_MAX
    assert _sum(uid, t, DAY, since=renewal) == pytest.approx(after)
    assert G._reached(_sum(uid, e.resets_at - 1, DAY), C1)
    assert not G._reached(_sum(uid, e.resets_at, DAY), C1)
    assert _ask(uid, e.resets_at - 1).budget_usd == pytest.approx(C1)
    assert _ask(uid, e.resets_at) is None
    assert _answer(_presign(client, _as(uid, addr))) == _usage_limit(
        "day", e.resets_at)


def test_resets_at_is_when_the_last_window_frees(beta_add):
    """10 USD the evening before a renewal, then exports of 0.50 after
    it whenever the guard lets them. The day ceiling refuses first (31.50
    in the plain 24 h, 21.50 since the renewal): free when the evening's
    first booking leaves the 24 h. Then one more export each time one of
    the evening's leaves, until the budget since the renewal is reached
    as well (22.50): the ceiling would free at the evening's next
    booking, the budget only when the first one after the renewal leaves
    — resets_at is the later, the budget's."""
    act = datetime(2026, 1, 28, 12, tzinfo=timezone.utc).timestamp()
    renewal = accounts.add_months(act, 1)
    uid = "user_both"
    _approved(uid, "both_limits@example.com", act, beta_add)
    half = ("render", 0.5)
    e, _, before = _work(uid, renewal - 16 * HOUR, repeat(half, 20))
    assert e is None and before == 10.0
    evening = [renewal - 16 * HOUR + k * 6 * MINUTE + 3 * MINUTE + 0.25
               for k in range(20)]
    first_after = renewal + 2 * MINUTE + 0.25
    refusals = _greedy(uid, renewal, renewal + DAY + HOUR, stage=half,
                       every=4 * MINUTE)
    (t1, e1), (_, e2), (t3, e3) = refusals[:3]
    assert (e1.scope, e1.usd, e1.budget_usd) == ("day", C1, pytest.approx(C1))
    assert _sum(uid, t1, DAY, since=renewal) == 21.5
    assert e1.resets_at == math.ceil(evening[0] + DAY)
    assert (e2.budget_usd, e2.resets_at) == (pytest.approx(C1),
                                             math.ceil(evening[1] + DAY))
    assert (e3.scope, e3.usd, e3.budget_usd) == ("day", B1, B1)
    assert _sum(uid, t3, DAY) == C1
    assert e3.resets_at == math.ceil(first_after + DAY)
    ceiling_frees = math.ceil(evening[2] + DAY)
    assert ceiling_frees < e3.resets_at
    assert _sum(uid, ceiling_frees, DAY) < C1
    assert _ask(uid, ceiling_frees).budget_usd == B1


def test_a_booking_on_a_whole_second_frees_a_ceiling_the_second_after(
        beta_add):
    """1.00 USD booked on a whole second 5 h before a renewal, 21.50
    more before it and 9.00 after it: the plain 24 h hold the day
    ceiling (31.50), the bounded windows are under their budgets. The
    24 h include their start, so the 1.00 still counts 24 h after its
    time: the account is free one second later, and resets_at says
    so."""
    now = time.time()
    renewal = float(math.floor(now - 2 * HOUR))
    uid = "user_ws"
    _approved(uid, "whole_second@example.com",
              _grant_month_starting_at(renewal), beta_add)
    first = renewal - 5 * HOUR                      # a whole second
    _book(uid, "render", 1.0, first)
    for k in range(43):
        _book(uid, "render", 0.5, first + MINUTE + k * 5 * MINUTE + 0.5)
    for k in range(18):
        _book(uid, "render", 0.5, renewal + MINUTE + k * 5 * MINUTE + 0.5)
    e = _ask(uid, now)
    assert (e.scope, e.usd, e.budget_usd) == ("day", C1, pytest.approx(C1))
    assert e.resets_at == first + DAY + 1
    assert _ask(uid, e.resets_at - 1).resets_at == e.resets_at
    assert _ask(uid, e.resets_at) is None


def test_three_addresses_renewing_together_stay_under_the_breaker(
        client, r2, guard, gate, beta_add, monkeypatch):
    """Three addresses first signed in on one day renew on one day. Each
    exports until its 24 h budget before the renewal and until its day
    ceiling after it: about 3 × 31.50 USD in 24 h, under the breaker's
    100 — nobody is refused 503, another approved account uploads; the
    three meet 429 usage_limit."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    monkeypatch.setattr(G, "_BREAKER_TTL_S", 0.0)     # read at each ask
    gate("on")
    guard("on")
    now = time.time()
    first = float(math.floor(now - 5 * HOUR))
    people = [(f"user_l{i}", f"launch_{i}@example.com",
               first + i * 20 * MINUTE) for i in range(3)]
    for uid, addr, renewal in people:
        _approved(uid, addr, _grant_month_starting_at(renewal), beta_add)
    for uid, _, renewal in people:
        e, _, _ = _work(uid, renewal - 12 * HOUR, repeat(EXPORT),
                        until=renewal)
        assert e.budget_usd == pytest.approx(B1), uid
        e, _, _ = _work(uid, renewal, repeat(EXPORT), until=now)
        assert (e.scope, e.budget_usd) == ("day", pytest.approx(C1)), uid
        assert C1 <= _sum(uid, now, DAY) < C1 + STAGE_MAX
    total = store.spend_sum(time.time() - DAY)
    assert 3 * C1 <= total < G.breaker_level_usd() == 100.0
    assert G.breaker_state() == "open"
    _approved("user_fourth", "fourth@example.com",
              _grant_month_starting_at(first), beta_add)
    assert _presign(client, _as("user_fourth",
                                "fourth@example.com")).status_code == 200
    for uid, addr, _ in people:
        assert _answer(_presign(client, _as(uid, addr)))[:2] == (
            429, "usage_limit")


def test_an_honest_heavy_renewal_day_is_never_refused(beta_add):
    """The heavy-but-honest account (D6: 1.52 USD a 30-minute video):
    a grant month's 300 minutes on its last day, the next one's 300 on
    its first — 30.40 USD in 24 h, no stage refused. Its margin to the
    day ceiling: five more exports of 0.25 start (the fifth at 31.40
    USD), the sixth not."""
    now = time.time()
    renewal = float(math.floor(now - 8 * HOUR))
    uid = "user_honest"
    _approved(uid, "honest_day@example.com",
              _grant_month_starting_at(renewal), beta_add)
    e, _, before = _work(uid, renewal - 7 * HOUR, VIDEO * 10)
    assert e is None and before == pytest.approx(300 * PER_MIN)
    e, t, after = _work(uid, renewal, VIDEO * 10)
    assert e is None and after == pytest.approx(300 * PER_MIN)
    assert _sum(uid, t, DAY) == pytest.approx(600 * PER_MIN) == 30.40
    e, _, more = _work(uid, t, repeat(("render", 0.25)), until=now)
    assert (e.scope, e.budget_usd) == ("day", pytest.approx(C1))
    assert more == pytest.approx(1.25)


# ── a 28-day grant month ─────────────────────────────────────────────


def test_a_28_day_grant_month(beta_add):
    """A grant activated on Jan 28: its second month runs Feb 28 → Mar 28
    (28 days), so 30 days can hold parts of three grant months. The
    heavy honest account's 300 minutes at the end of the first, all of
    the short one's and 300 at the start of the third — 45.60 USD in 30
    days — pass at every stage (so does dc51473's 45.09 USD,
    test_cost_guard). An account exporting whenever the guard lets it
    is held to the day budget, then the 30 days' budget until the third
    month; there the bound drops the first month's spend, but the 30-day
    ceiling (51.75 USD in the plain 30 days) refuses it, not the bounded
    budgets — and never lets the plain windows go past a ceiling by more
    than one export. Each resets_at is the second it is free again."""
    act = datetime(2026, 1, 28, 12, tzinfo=timezone.utc).timestamp()
    m1, m2 = accounts.add_months(act, 1), accounts.add_months(act, 2)
    assert m2 - m1 == 28 * DAY
    honest = "user_months"
    _approved(honest, "honest_months@example.com", act, beta_add)
    for start in (m1 - 6 * HOUR, m1 + 10 * DAY, m2):
        e, t, _ = _work(honest, start, VIDEO * 10)
        assert e is None, start
    assert _sum(honest, t, 30 * DAY) == pytest.approx(900 * PER_MIN) == 45.60

    uid = "user_greedy"
    _approved(uid, "greedy_months@example.com", act, beta_add)
    refusals = _greedy(uid, m1 - DAY, m2 + 2 * DAY)
    assert [(e.scope, round(e.budget_usd, 2)) for _, e in refusals[:3]] == [
        ("day", B1), ("month", B30), ("month", C30)]
    assert [e.resets_at for _, e in refusals[:2]] == [m1, m2]
    t, e = refusals[2]
    assert m2 < t < m2 + 2 * HOUR and C30 <= e.usd < C30 + EXPORT[1]
    scope = access.budget_scope(uid, t)
    assert _sum(uid, t, 30 * DAY, since=scope.month_from(t)) < B30
    assert _sum(uid, t, DAY, since=scope.day_from(t)) < B1
    assert _sum(uid, m2 + 2 * DAY, 30 * DAY) < C30 + EXPORT[1]


# ── the settings ─────────────────────────────────────────────────────


def test_the_ceilings_of_an_allowance(monkeypatch):
    """C1 = CLEO_GUARD_DAY_CEILING (1.4) × B1, C30 =
    CLEO_GUARD_MONTH_CEILING (1.15) × B30: a beta account's 31.50 and
    51.75 USD. 0 or below: that ceiling off; between 0 and 1 it counts
    as 1 (never under its budget); a value that is no finite number
    keeps the default. No budget, no ceiling."""
    def approx(pair):
        return tuple(None if v is None else pytest.approx(v) for v in pair)
    assert G.ceilings(300) == approx((C1, C30))
    assert G.ceilings(90) == approx((9.45, 15.525))
    assert G.ceilings(None) == (None, None) and G.ceilings(0) == (None, None)
    for raw, want in (("0", None), ("-1", None), ("0.5", B1), ("1", B1),
                      ("1.2", 27.0), ("lots", C1), ("nan", C1), ("inf", C1),
                      (" ", C1)):
        monkeypatch.setenv("CLEO_GUARD_DAY_CEILING", raw)
        monkeypatch.setenv("CLEO_GUARD_MONTH_CEILING", raw)
        month = {None: None, B1: B30, 27.0: 54.0, C1: C30}[want]
        assert G.ceilings(300) == approx((want, month)), raw
    monkeypatch.delenv("CLEO_GUARD_DAY_CEILING")
    monkeypatch.delenv("CLEO_GUARD_MONTH_CEILING")
    monkeypatch.setenv("CLEO_GUARD_DAY_FACTOR", "0")
    assert G.ceilings(300) == approx((None, C30))
    monkeypatch.setenv("CLEO_GUARD_MONTH_FACTOR", "1")
    assert G.ceilings(300) == approx((None, 34.5))


@pytest.mark.parametrize("raw,limit", [
    (None, C1), ("1.2", 27.0), ("0", None), ("0.5", B1), ("lots", C1)])
def test_the_day_ceiling_setting(beta_add, monkeypatch, raw, limit):
    """22.50 USD of exports before a renewal, then exports after it until
    refused. The default holds the plain 24 h at 31.50, another value at
    its multiple of B1; 0 switches the ceiling off — only the budgets
    hold them, the 24 h reach two day budgets (132211b); 0.5 counts as
    1 — the plain rolling budget, nothing more after the renewal; a bad
    value keeps the default."""
    if raw is not None:
        monkeypatch.setenv("CLEO_GUARD_DAY_CEILING", raw)
    now = time.time()
    renewal = float(math.floor(now - 8 * HOUR))
    uid = "user_d"
    _approved(uid, "day_setting@example.com",
              _grant_month_starting_at(renewal), beta_add)
    e, _, _ = _work(uid, renewal - 10 * HOUR, repeat(EXPORT), until=renewal)
    assert e.budget_usd == pytest.approx(B1)
    e, t, after = _work(uid, renewal, repeat(EXPORT), until=now)
    plain = _sum(uid, t, DAY)
    if limit is None:           # the budgets alone: B1 since the renewal,
        assert round(e.budget_usd, 2) in (B1, B30)     # B30 = 2 × B1
        assert plain >= 2 * B1
    else:
        assert (e.scope, e.budget_usd) == ("day", pytest.approx(limit))
        assert limit <= plain < limit + STAGE_MAX
    if limit == B1:
        assert after == 0


@pytest.mark.parametrize("raw,limit", [
    (None, C30), ("0", None), ("0.5", B30), ("lots", C30)])
def test_the_month_ceiling_setting(beta_add, monkeypatch, raw, limit):
    """The 28-day grant month: exports until refused on the first
    month's last day, from the second month's start, and from the
    third's. The default holds the plain 30 days at 51.75; 0 switches
    the ceiling off — the third month's day budget holds the exports,
    the 30 days reach about 1.5 month budgets (132211b); 0.5 counts as
    1 — the plain rolling budget, nothing more in the third month; a
    bad value keeps the default."""
    if raw is not None:
        monkeypatch.setenv("CLEO_GUARD_MONTH_CEILING", raw)
    act = datetime(2026, 1, 28, 12, tzinfo=timezone.utc).timestamp()
    m1, m2 = accounts.add_months(act, 1), accounts.add_months(act, 2)
    uid = "user_m"
    _approved(uid, "month_setting@example.com", act, beta_add)
    e, _, _ = _work(uid, m1 - DAY, repeat(EXPORT), until=m1)
    assert (e.scope, e.budget_usd) == ("day", pytest.approx(B1))
    e, _, _ = _work(uid, m1, repeat(EXPORT), until=m2)
    assert (e.scope, e.budget_usd) == ("month", pytest.approx(B30))
    e, t, after = _work(uid, m2, repeat(EXPORT), until=m2 + DAY)
    plain = _sum(uid, t, 30 * DAY)
    if limit is None:                   # the budgets: B1 since m2, B30
        assert round(e.budget_usd, 2) in (B1, B30)      # since m1
        assert B1 <= after < B1 + STAGE_MAX and plain >= 1.5 * B30
    else:
        assert (e.scope, e.budget_usd) == ("month", pytest.approx(limit))
        assert limit <= plain < limit + STAGE_MAX
    if limit == B30:
        assert after == 0


# ── without a grant: as before ───────────────────────────────────────


@pytest.mark.parametrize("plan", [None, "starter", "studio"])
def test_without_a_grant_the_ceilings_never_bind(plan, monkeypatch):
    """An account with a plan and no beta grant — or, while the access
    gate is not on, neither (budgeted like a beta user) — has no grant
    months: nothing bounds its windows, so its budgets meet the spend
    the ceilings see, and first. It has ceilings, and the same use —
    analyses over the month, a day of exports until the 24 h budget,
    exports again when it frees until the 30 days' — gets the same
    answers with them at their defaults, at 1 (0.5) and off; the admin
    numbers too."""
    uid = "user_plan"
    accounts.set_test_plan(uid, plan)
    minutes = access.allowance_minutes(uid)
    b1, b30 = G.budgets(minutes)
    assert G.ceilings(minutes) == (pytest.approx(1.4 * b1),
                                   pytest.approx(1.15 * b30))
    assert access.budget_scope(uid).grant is None
    now = time.time()

    def use():
        store._truncate_spend_for_tests()
        e, _, _ = _work(uid, now - 29 * DAY,
                        repeat(("analyze", 0.9), int(b1 / 2 / 0.9)),
                        every=8 * HOUR)
        assert e is None
        answers, t = [], now - 2 * DAY
        for _ in range(2):
            e, t, booked = _work(uid, t, repeat(("render", 0.9)), until=now)
            answers.append((t, round(booked, 6), e.scope, e.resets_at,
                            round(e.usd, 6), e.budget_usd))
            t = e.resets_at
        snap = G.snapshot(now)
        return (answers, G.user_spend(uid, now),
                snap["users_over_half"], snap["users_at_limit"])

    before = use()
    assert [(a[2], a[5]) for a in before[0]] == [
        ("day", pytest.approx(b1)), ("month", pytest.approx(b30))]
    for raw in ("0.5", "0"):
        monkeypatch.setenv("CLEO_GUARD_DAY_CEILING", raw)
        monkeypatch.setenv("CLEO_GUARD_MONTH_CEILING", raw)
        assert use() == before, raw


# ── what the guard's readers see ─────────────────────────────────────


def test_a_ceiling_refusal_reaches_every_reader(client, r2, guard, gate,
                                                beta_add, monkeypatch):
    """At the day ceiling after its renewal, an account is refused
    everywhere the guard is asked: the upload (429 usage_limit, scope
    day), no speculative render, a guard_shadow event with the ceiling
    as its limit. The admin row says until when (limited_until) while
    its percentages stay those of the budgets in their bounded windows;
    the overview counts it at a limit. An account at half its day
    ceiling — not at half a budget — counts as near one."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    gate("on")
    guard("on")
    now = time.time()
    renewal = float(math.floor(now - 4 * HOUR))
    uid, addr = "user_g", "readers@example.com"
    act = _grant_month_starting_at(renewal)
    _approved(uid, addr, act, beta_add)
    _work(uid, renewal - 12 * HOUR, repeat(EXPORT), until=renewal)
    e, _, after = _work(uid, renewal, repeat(EXPORT), until=now)
    assert e.budget_usd == pytest.approx(C1)
    near, near_addr = "user_g2", "readers_two@example.com"
    _approved(near, near_addr, act, beta_add)
    quarter = ("render", 0.25)
    _work(near, renewal - 12 * HOUR, repeat(quarter, 60))       # 15.00
    _work(near, renewal, repeat(quarter, 4))                    # 1.00 after
    assert _ask(near, now) is None

    e = _ask(uid, now)
    assert (e.scope, e.budget_usd) == ("day", pytest.approx(C1))
    r = _presign(client, _as(uid, addr))
    assert _answer(r) == _usage_limit("day", e.resets_at)
    assert G.allows(uid, "spec_render") is False
    assert G.allows(near, "spec_render") is True

    spend = G.user_spend(uid, now)
    assert spend["limited_until"] == e.resets_at
    assert spend["day_pct"] == round(100 * after / B1, 1) < 100
    assert spend["month_pct"] == round(100 * _sum(uid, now, DAY) / B30, 1)
    assert G.user_spend(near, now)["limited_until"] is None
    snap = G.snapshot(now)
    assert (snap["users_at_limit"], snap["users_over_half"]) == (1, 2)

    guard("shadow")
    G.shadow(User(id=uid), action="upload", export=False, now=now)
    [event] = store.events(0, kinds=("guard_shadow",))
    assert {k: event["data"][k] for k in ("scope", "limit_usd")} == {
        "scope": "day", "limit_usd": C1}
    assert event["data"]["usd"] == pytest.approx(e.usd, abs=1e-4)
