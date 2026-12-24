"""The per-account cost guard (backend/guard.py; backend plan §5.7,
decisions D6 and D8): with CLEO_COST_GUARD=on a signed-in account whose
provider spend reached its fair-use budget — 0.75 × M × 0.10 USD in any
24 h, 1.5 × M × 0.10 USD in any 30 days, M its allowance in minutes a
month (a beta account: 22.50 and 45 USD) — gets 429 usage_limit (scope,
resets_at, Retry-After) wherever paid work starts; another account goes
on. Off (the default) the old daily cap holds for everyone as before;
in shadow nobody is refused and what the guard would refuse is recorded
(guard_shadow, codes and numbers only). The owner is never refused, the
service user meets only the breaker (test_breaker.py), anonymous callers
keep the old cap. The cost tests' bookings never count, nor Railway's
estimate.

Signed in with test auth (X-Test-User, plans by `;plan=`). The owner is
the access module's (WP1): until it lands, the fixture `owner` says who
it is where the guard asks (access.is_owner / is_owner_id / owner_ids).
Renders are faked at pipeline.render_to_keys, Groq at the span's call
(the fixtures of test_ux11_exports and test_span_transcribe)."""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timezone

import pytest

import backend.main as M
from backend import (access, accounts, billing, contracts, costs, errors,
                     exports)
from backend import doc as D
from backend import guard as G
from backend import storage
from backend.auth import SERVICE_USER, User
from backend.jobs import store
from test_span_transcribe import _span, groq  # noqa: F401  (fixture)
from test_ux11_exports import (  # noqa: F401  (fixtures)
    _env, _settled, _spec_done, render, spec_on)

DAY = 86400.0
OWNER = "user_owner"

UNITS = [{"start": 0.2, "end": 0.6, "text": "Hello"},
         {"start": 0.6, "end": 1.0, "text": "world."}]
WORDS = [{"text": t, "start": s, "end": e} for t, s, e in [
    ("we", 0.0, 0.4), ("are", 0.5, 0.9), ("back", 5.0, 5.4),
    ("again", 5.5, 5.9)]]


@pytest.fixture
def signed_in(monkeypatch):
    """Test auth on: signed_in(user_id, plan=None) → that account's
    X-Test-User header."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")

    def _h(user_id: str, plan: str | None = None) -> dict[str, str]:
        return {"X-Test-User": user_id + (f";plan={plan}" if plan else "")}
    return _h


@pytest.fixture
def owner(monkeypatch):
    """OWNER is the owner (what backend/access.py answers once WP1 reads
    CLEO_OWNER_EMAILS and the verified identity)."""
    monkeypatch.setattr(access, "is_owner", lambda user: (
        user is not None and not user.is_service and user.id == OWNER))
    monkeypatch.setattr(access, "is_owner_id", lambda uid: uid == OWNER)
    monkeypatch.setattr(access, "owner_ids", lambda: {OWNER})
    return OWNER


def _review_job(owner_id, **fields):
    """A job in review: exportable, with an edit doc (span) and what a
    speculative render reads."""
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


def _presign(client, headers):
    return client.post("/uploads/presign", headers=headers,
                       json={"filename": "a.mp4", "size": 1234})


def _init(client, headers):
    return client.post("/uploads/multipart/init", headers=headers,
                       json={"filename": "a.mp4", "content_type": "video/mp4",
                             "size": 1234})


def _form_upload(client, headers):
    return client.post("/jobs", headers=headers, data={"settings": "{}"},
                       files={"file": ("a.mp4", b"data", "video/mp4")})


def _render(client, job_id, headers):
    return client.post(f"/jobs/{job_id}/render", headers=headers,
                       json={"subtitles": UNITS, "client": "v2"})


def _answer(r):
    body = r.json()
    return r.status_code, body["code"], body["params"]


def _usage_limit(scope, resets_at):
    return (429, "usage_limit",
            {"scope": scope, **errors.resets_at_param(resets_at)})


def _leaves(at, span):
    """When a booking at `at` has left a window of `span` seconds: the
    first whole second after at + span (a window includes its start)."""
    return math.floor(at + span) + 1


def _check(user_id, export=False):
    """guard.check for `user_id`: None, or the refusal it raised."""
    try:
        G.check(User(id=user_id), action="render" if export else "upload",
                export=export)
    except (G.UsageLimit, G.BreakerOpen) as e:
        return e
    return None


def _guard_lines(text):
    return [line for line in text.splitlines() if line.startswith("[guard]")]


# ── the switch and the budgets ───────────────────────────────────────


@pytest.mark.parametrize("raw,mode", [
    (None, "off"), ("", "off"), ("off", "off"), ("shadow", "shadow"),
    ("on", "on"), (" ON ", "on"), ("Shadow", "shadow"), ("1", "off"),
    ("true", "off"), ("yes", "off"), ("enforce", "off")])
def test_the_switch_is_off_unless_it_says_shadow_or_on(monkeypatch, raw, mode):
    """CLEO_COST_GUARD: unset — production today — and anything that is
    not one of its three words is off, never a half-understood on."""
    if raw is None:
        monkeypatch.delenv("CLEO_COST_GUARD", raising=False)
    else:
        monkeypatch.setenv("CLEO_COST_GUARD", raw)
    assert G.mode() == mode


def test_the_budgets_of_an_allowance(monkeypatch):
    """B1 = 0.75 × M × 0.10 USD, B30 = 1.5 × M × 0.10 USD (D6): a beta
    account's 300 minutes give 22.50 and 45 USD. No limit for an
    unlimited allowance (None) or none at all (0: the access gate's
    answer); the factors and the rate from the environment — a value
    that is no finite number keeps the default, 0 or below switches the
    budget off."""
    def approx(pair):
        return tuple(None if v is None else pytest.approx(v) for v in pair)
    assert G.budgets(300) == approx((22.5, 45.0))
    assert G.budgets(90) == approx((6.75, 13.5))
    assert G.budgets(None) == (None, None) and G.budgets(0) == (None, None)
    assert G.budgets(-5) == (None, None)
    monkeypatch.setenv("CLEO_GUARD_USD_PER_MIN", "0.2")
    assert G.budgets(300) == approx((45.0, 90.0))
    monkeypatch.setenv("CLEO_GUARD_DAY_FACTOR", "1")
    monkeypatch.setenv("CLEO_GUARD_MONTH_FACTOR", "2")
    assert G.budgets(300) == approx((60.0, 120.0))
    for junk in ("lots", "nan", "inf", " "):
        monkeypatch.setenv("CLEO_GUARD_USD_PER_MIN", junk)
        monkeypatch.setenv("CLEO_GUARD_DAY_FACTOR", junk)
        monkeypatch.setenv("CLEO_GUARD_MONTH_FACTOR", junk)
        assert G.budgets(300) == approx((22.5, 45.0))
    monkeypatch.setenv("CLEO_GUARD_DAY_FACTOR", "0")
    assert G.budgets(300) == approx((None, 45.0))
    monkeypatch.setenv("CLEO_GUARD_MONTH_FACTOR", "-1")
    assert G.budgets(300) == (None, None)
    monkeypatch.delenv("CLEO_GUARD_DAY_FACTOR")
    monkeypatch.delenv("CLEO_GUARD_MONTH_FACTOR")
    monkeypatch.setenv("CLEO_GUARD_USD_PER_MIN", "0")
    assert G.budgets(300) == (None, None)


def test_a_budget_is_never_reached_without_spend(monkeypatch):
    """However small the budgets are set, an account that has spent
    nothing in the window is not at them (and the check doesn't break)."""
    monkeypatch.setenv("CLEO_GUARD_USD_PER_MIN", "1e-15")
    assert 0 < G.budgets(300)[0] < 1e-9
    assert _check("user_a") is None
    assert G.user_spend("user_a")["limited_until"] is None


# ── off: today ───────────────────────────────────────────────────────


def test_off_the_daily_cap_holds_as_before(client, r2, signed_in, spent,
                                           monkeypatch):
    """CLEO_COST_GUARD unset: an account far over any budget uploads, as
    today; the daily spend cap (job_events' spend rows) refuses everyone
    alike; nothing is recorded as a guard_shadow."""
    a = signed_in("user_a")
    spent("user_a", 500.0, ago=60)
    assert G.mode() == "off"
    assert _presign(client, a).status_code == 200
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "5")
    store.record_event("spend", "0123456789ab",
                       {"usd": 6.0, "stage": "analyze"})
    M._SPEND["at"] = float("-inf")
    r = _presign(client, a)
    assert (r.status_code, r.json()["code"], r.headers["Retry-After"]) == (
        503, "beta_full_today", "3600")
    assert store.events(0, kinds=("guard_shadow",)) == []


# ── on: the budgets ──────────────────────────────────────────────────


def test_at_its_day_budget_an_account_meets_usage_limit_everywhere(
        client, r2, signed_in, guard, spent, render, groq, monkeypatch):
    """On: an account whose provider spend of the last 24 h reached B1 (a
    beta account's 22.50 USD) gets 429 usage_limit — scope day, resets_at
    when that booking leaves the 24 h, Retry-After the seconds to it —
    at multipart init, presign, POST /jobs (the upload is kept for a
    retry), an export and a span re-transcription; nothing paid starts.
    An account a cent under its budget uploads and exports."""
    guard("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    a, b = signed_in("user_a"), signed_in("user_b")
    row = spent("user_a", 22.5, ago=3600)
    spent("user_b", 22.49, ago=3600)
    resets = _leaves(row["at"], DAY)
    want = _usage_limit("day", resets)
    for r in (_presign(client, a), _init(client, a)):
        assert _answer(r) == want
        assert abs(int(r.headers["Retry-After"]) - (resets - time.time())) <= 2
    key = "uploads/user_a/" + "ef" * 16 + ".mp4"
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"x" * 100)
    r = client.post("/jobs", headers=a,
                    data={"settings": "{}", "storage_key": key})
    assert _answer(r) == want
    assert r2.list_objects_v2(Bucket=storage.bucket(),
                              Prefix=key)["KeyCount"] == 1
    assert store.list_all() == []
    assert [e["data"]["code"] for e in store.events(
        0, kinds=("upload_refused",))] == ["usage_limit"] * 3
    job_a, job_b = _review_job("user_a"), _review_job("user_b")
    assert _answer(_render(client, job_a.id, a)) == want
    assert _answer(_span(client, job_a.id, headers=a)) == want
    assert store.get(job_a.id).status == "awaiting_review"
    assert render.calls == [] and groq.calls == []
    # the other account goes on
    assert _presign(client, b).status_code == 200
    assert _init(client, b).status_code == 200
    assert _form_upload(client, b).status_code == 200
    assert _span(client, job_b.id, headers=b).status_code == 200
    assert _render(client, job_b.id, b).status_code == 200
    assert _settled(job_b.id, "done")
    assert len(render.calls) == 1 and len(groq.calls) == 1


def test_the_30_day_budget_answers_month(client, r2, signed_in, guard,
                                         spent):
    """Under the day's budget but at the 30 days' (45 USD): scope month,
    resets_at when the oldest booking has left the 30 days; Retry-After
    a day at most."""
    guard("on")
    a = signed_in("user_a")
    rows = [spent("user_a", 15.0, ago=20 * DAY),
            spent("user_a", 15.0, ago=10 * DAY),
            spent("user_a", 14.99, ago=2 * DAY)]
    assert _presign(client, a).status_code == 200          # 44.99
    spent("user_a", 0.01, ago=1.5 * DAY)
    r = _presign(client, a)
    assert _answer(r) == _usage_limit("month",
                                      _leaves(rows[0]["at"], 30 * DAY))
    assert r.headers["Retry-After"] == "86400"


def test_resets_at_is_when_enough_of_the_oldest_bookings_left(spent):
    """The window's bookings leave it oldest first: the account is free
    again once the sum is under the budget — here not when the oldest
    (2 USD: 23 left, still at 22.50) but the next one has left."""
    rows = [spent("user_a", 2.0, ago=20 * 3600),
            spent("user_a", 15.0, ago=10 * 3600),
            spent("user_a", 8.0, ago=3600)]
    e = _check("user_a")
    assert isinstance(e, G.UsageLimit) and e.scope == "day"
    assert e.resets_at == _leaves(rows[1]["at"], DAY)
    assert e.retry_after_s == pytest.approx(e.resets_at - time.time(), abs=2)
    assert (e.usd, e.budget_usd) == (pytest.approx(25.0), pytest.approx(22.5))


def test_a_booking_on_a_whole_second_leaves_the_second_after():
    """A window includes its start: a booking at `at` counts up to and
    including at + 24 h. Booked on a whole second (the clock's times
    rarely are), it still holds the account at its budget at that
    second, so resets_at is the second after: a check at resets_at
    passes, one a second earlier gets the same answer."""
    at = float(math.floor(time.time())) - 3600
    store.record_spend({"at": at, "owner_id": "user_a", "stage": "render",
                        "usd_providers": 22.5})

    def ask(t):
        return G._refusal(User(id="user_a"), export=False, now=t)
    e = ask(at + 3600)
    assert (e.scope, e.resets_at) == ("day", at + DAY + 1)
    assert ask(e.resets_at - 1).resets_at == e.resets_at
    assert ask(e.resets_at) is None


def test_over_both_budgets_the_later_reset_is_answered(spent):
    """At the 24 h's budget (free again in 23 h) and the 30 days' (free
    in 20 days): nothing may start before both are under, so the answer
    is the month's."""
    old = spent("user_a", 20.0, ago=10 * DAY)
    spent("user_a", 25.0, ago=3600)
    e = _check("user_a")
    assert (e.scope, e.resets_at) == ("month", _leaves(old["at"], 30 * DAY))


@pytest.mark.parametrize("plan", [None, "starter", "pro", "studio"])
def test_the_budgets_follow_the_plan(spent, plan):
    """M is the account's allowance: a plan's minutes (starter 90, pro
    240, studio 630 by default), and without a plan — while the access
    gate is not on — a beta grant month's 300 minutes."""
    accounts.set_test_plan("user_a", plan)
    minutes = accounts.PLAN_MINUTES[plan] if plan else 300.0
    day = 0.075 * minutes
    assert access.allowance_minutes("user_a") == minutes
    spent("user_a", day - 0.01, ago=60)
    assert _check("user_a") is None
    spent("user_a", 0.01, ago=30)
    assert _check("user_a").scope == "day"


def test_a_beta_grant_on_top_of_a_plan_adds_its_minutes(spent,
                                                        monkeypatch):
    """Plan and beta grant add up (D6: M = plan minutes + 300 while the
    grant runs; access.allowance_minutes, WP1): a pro account with a
    grant may cause 45 USD a day and 90 USD in 30 days."""
    allowance = access.allowance_minutes
    monkeypatch.setattr(access, "allowance_minutes", lambda uid: (
        600.0 if uid == "user_a" else allowance(uid)))
    accounts.set_test_plan("user_a", "pro")
    spent("user_a", 44.99, ago=3600)
    assert _check("user_a") is None
    spent("user_a", 0.01, ago=60)
    assert _check("user_a").scope == "day"
    store._truncate_spend_for_tests()
    spent("user_a", 89.99, ago=3 * DAY)
    assert _check("user_a") is None
    spent("user_a", 0.01, ago=2 * DAY)
    assert _check("user_a").scope == "month"


# The dearest honest footage, three exports of every video included, in
# USD per uploaded minute (texts-rules.md 7, no. 4).
_DEAREST = 0.110


@pytest.mark.parametrize("plan,day", [
    ("starter", 9.90), ("pro", 26.40), ("studio", 69.30)])
def test_a_customer_can_use_a_whole_month_in_one_day(
        spent, billing_on, add_contract, plan, day):
    """What we sell must not be stopped: all minutes with 3 exports each
    in one day, and the next month's within the same 30 days."""
    add_contract("user_a", plan)
    minutes = accounts.PLAN_MINUTES[plan]
    assert G.budgets(minutes, access.paid_minutes("user_a")) == (
        pytest.approx(day), pytest.approx(2 * day))
    spent("user_a", minutes * _DEAREST - 0.01, ago=3600)
    assert _check("user_a") is None
    spent("user_a", 0.02, ago=60)
    assert _check("user_a").scope == "day"
    store._truncate_spend_for_tests()
    for days in (20, 2):
        spent("user_a", minutes * _DEAREST - 0.01, ago=days * DAY)
    assert _check("user_a") is None
    spent("user_a", 0.02, ago=60)
    assert _check("user_a").scope == "month"


def test_what_modal_bills_for_data_stops_no_honest_account():
    """What leaves Modal counts towards the budgets
    (costs.record_modal_egress), so an honest account must still fit in.
    A minute of a 1080p phone video stores 131 MB as the working copy, 83
    as each finished video, some 20 as the editor's files and the clips:
    1.5 cents with three exports. (The working copy of 4K footage is 1080p
    too.)"""
    r = costs.RATES
    data = (131 + 20 + 3 * 83) * 1e6 / 2**30 * r["modal_egress_gib"]
    assert data == pytest.approx(0.0149, abs=1e-4)
    # The dearest honest footage costs 0.0890 without it: speech, text,
    # analysis and exports at their ceilings. (_DEAREST held 0.0095 for
    # the data already, and 0.0118 for our server and storage, which this
    # guard doesn't count.)
    assert 0.0890 + data < _DEAREST
    # A tester's minute, by what the live tests took: the container's
    # seconds, two passes of speech, the text steps of an hour's video.
    analysis = 17.2 * (r["modal_analyze_cores"] * r["modal_core_s"]
                       + r["modal_analyze_gib"] * r["modal_gib_s"])
    export = 8.1 * (r["modal_cores"] * r["modal_core_s"]
                    + r["modal_gib"] * r["modal_gib_s"])
    rest = 3 * export + 120 * r["groq_whisper_s"] + 0.0083 + data
    assert analysis + rest == pytest.approx(0.0323, abs=2e-4)
    # All of a month in a day, two months' around a renewal, three in 30
    # days — of 4K at 60 frames too, whose analysis costs up to 1.94 cents.
    (day, _), (day_top, month_top) = G.budgets(300), G.ceilings(300)
    for minute in (analysis + rest, 0.0194 + rest):
        assert 300 * minute < day
        assert 600 * minute < day_top and 900 * minute < month_top


def test_after_two_changes_in_a_day_it_is_the_biggest_plans(
        spent, billing_on, add_contract):
    """90, 150 more and 390 more minutes are 630: one Studio month."""
    add_contract("user_a", "studio")
    spent("user_a", 630 * _DEAREST - 0.01, ago=3600)
    assert _check("user_a") is None


def test_only_what_is_paid_for_has_the_higher_factors(monkeypatch,
                                                      billing_on,
                                                      add_contract):
    """Testers, comp and test plans keep theirs; a grant beside a plan
    adds its own; the settings reach one kind only."""
    accounts.set_test_plan("user_b", "studio")
    monkeypatch.setenv("CLEO_COMP_USERS", "user_c")
    for user in ("user_b", "user_c", "nobody"):
        assert access.paid_minutes(user) == 0
    add_contract("user_a", "pro")
    assert access.paid_minutes("user_a") == 240
    assert G.budgets(540, 240) == (pytest.approx(22.5 + 26.4),
                                   pytest.approx(45 + 52.8))
    monkeypatch.setenv("CLEO_GUARD_DAY_FACTOR_PAID", "2")
    monkeypatch.setenv("CLEO_GUARD_MONTH_FACTOR_PAID", "0")
    assert G.budgets(240, 240) == (pytest.approx(48), None)
    assert G.budgets(240) == (pytest.approx(18), pytest.approx(36))
    assert G.user_spend("user_a")["day_budget_usd"] == 48


@pytest.mark.parametrize("reason,minutes", [
    ("stripe", 240), ("withdrawn", 0), ("refunded", 0)])
def test_a_contract_that_ended_can_finish_its_videos(
        monkeypatch, billing_on, add_contract, clock, reason, minutes):
    """The exports were paid with the upload; not after a withdrawal."""
    monkeypatch.setattr(access, "gate", lambda: "on")
    sub = add_contract("user_a", "pro")["subscription_id"]
    billing_on.subs[sub]["status"] = "canceled"
    billing.store_subscription(billing_on.subs[sub], "user_a", clock.now + 1)
    contracts_end(sub, reason, clock.now)
    assert accounts.entitlement("user_a") is None
    assert access.allowance_minutes("user_a") == minutes
    assert access.paid_minutes("user_a") == minutes
    clock.forward(days=61)
    assert access.allowance_minutes("user_a") == 0
    monkeypatch.delenv("STRIPE_SECRET_KEY")
    clock.forward(days=-61)
    assert access.allowance_minutes("user_a") == 0


def contracts_end(sub, reason, now):
    """The end with `reason`, whatever the stored copy already said."""
    accounts._tx(lambda c: c.execute(
        "UPDATE contracts SET end_reason = ? WHERE subscription_id = ?",
        (reason, sub)))
    if reason != "stripe":
        for order in contracts.orders_of("user_a"):
            contracts.order_move(order["id"], "done", "closed",
                                 end_reason=reason)


def test_what_never_counts(spent):
    """The cost tests' bookings, Railway's estimate (a share of the
    process's CPU) and another account's spend are not this account's."""
    spent("user_a", 500.0, ago=60, test=True)
    spent("user_a", 0.0, ago=60, railway=500.0)
    spent("user_b", 30.0, ago=60)            # over its day budget
    spent("user_a", 22.49, ago=60)
    assert _check("user_a") is None
    assert _check("user_b").scope == "day"
    assert G.user_spend("user_a")["usd_24h"] == pytest.approx(22.49)


def test_no_allowance_is_the_access_gates_answer(spent, monkeypatch):
    """With the access gate on, an account nothing grants paid work has
    an allowance of 0: the gate refuses it (403 no_access), not a budget
    of 0 USD. No guess is paid for it (allows)."""
    monkeypatch.setattr(access, "gate", lambda: "on")
    assert access.allowance_minutes("user_a") == 0
    spent("user_a", 30.0, ago=60)
    assert _check("user_a") is None
    assert G.allows("user_a", "spec_render") is False


def test_a_check_that_cant_read_refuses_nobody(spent, monkeypatch,
                                               capsys):
    """The ledger or the accounts database can't be read: nobody is
    refused for it (one line: the exception's class, never the account);
    the quiet check of a speculative render says no."""
    spent("user_a", 30.0, ago=60)
    real = store.spend_rows

    def broken(*a, **k):
        raise RuntimeError("database gone")
    monkeypatch.setattr(store, "spend_rows", broken)
    assert _check("user_a") is None
    assert G.allows("user_a", "spec_render") is False
    monkeypatch.setattr(store, "spend_rows", real)
    monkeypatch.setattr(access, "allowance_minutes", broken)
    assert _check("user_a") is None
    lines = _guard_lines(capsys.readouterr().out)
    assert len(lines) == 2 and all("RuntimeError" in line for line in lines)
    assert not any("user_a" in line or "database gone" in line
                   for line in lines)


# ── what is never refused ────────────────────────────────────────────


@pytest.fixture
def no_paid_work(monkeypatch):
    """Renders must not start: each records what got that far."""
    from backend import pipeline
    calls: list[str] = []
    monkeypatch.setattr(pipeline, "render_to_keys",
                        lambda **kw: calls.append("render") or {})
    return calls


def test_the_instant_export_is_never_refused(client, signed_in, guard, spent,
                                             monkeypatch, no_paid_work):
    """Taking a finished speculative render costs nothing: an account far
    over its budget still gets it (POST /render answers before the cost
    gate); a new export of the same job is refused."""
    guard("on")
    a = signed_in("user_a")
    spent("user_a", 1000.0, ago=60)
    monkeypatch.setattr(M, "_promote_spec",
                        lambda *a: True)
    monkeypatch.setattr(exports, "out_short_side", lambda job, quality: None)
    job = _review_job("user_a", spec={"gen": 1, "status": "done",
                                      "at": time.time()})
    r = _render(client, job.id, a)
    assert r.status_code == 200 and r.json()["instant"] is True
    other = _review_job("user_a")
    assert _answer(_render(client, other.id, a))[:2] == (429, "usage_limit")
    assert no_paid_work == []


def test_the_owner_is_never_refused(client, r2, signed_in, guard, spent,
                                    owner, render, monkeypatch):
    """D8: no budget for the owner and no breaker either — spend far over
    a beta account's budgets and others' spend at twice the breaker's
    level — while its spend is still booked and shown."""
    guard("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    o = signed_in(OWNER)
    spent(OWNER, 1000.0, ago=60)
    spent("user_x", 250.0, ago=60)
    assert G.breaker_state() == "all"
    assert _presign(client, o).status_code == 200
    assert _init(client, o).status_code == 200
    job = _review_job(OWNER)
    assert _render(client, job.id, o).status_code == 200
    assert _settled(job.id, "done")
    assert G.allows(OWNER, "spec_render") is True
    got = G.user_spend(OWNER)
    assert got["usd_24h"] == 1000.0 and got["unlimited"] is True
    assert got["day_budget_usd"] is None and got["day_pct"] is None


def test_the_owner_passes_when_the_identity_lookup_breaks(spent,
                                                          owner, monkeypatch,
                                                          capsys):
    """A lookup of the owner's identity that fails mid-check: the cached
    identity decides (access.is_owner_id) — the owner is not refused for
    a broken lookup."""
    def broken(user):
        raise RuntimeError("clerk down")
    monkeypatch.setattr(access, "is_owner", broken)
    spent(OWNER, 1000.0, ago=60)
    spent("user_x", 250.0, ago=60)            # the breaker at twice its level
    assert _check(OWNER) is None
    assert _check(OWNER, export=True) is None
    assert "RuntimeError" in capsys.readouterr().out


def test_the_service_user_has_no_budget(spent, monkeypatch):
    """The admin token's caller (scripts, the cost tests) meets the
    breaker only (test_breaker.py), never a budget — whatever an
    allowance would say for its id."""
    monkeypatch.setattr(access, "allowance_minutes", lambda uid: 300.0)
    spent(SERVICE_USER.id, 50.0, ago=60)          # over a beta budget
    assert _check("user_b") is None
    G.check(SERVICE_USER, action="upload", export=False)
    assert G.allows(SERVICE_USER.id, "spec_render") is True
    spent("user_b", 50.0, ago=60)                 # the same for an account
    assert isinstance(_check("user_b"), G.UsageLimit)
    assert G.allows("user_b", "spec_render") is False


def test_anonymous_callers_keep_the_daily_cap(client, r2, guard, spent,
                                              monkeypatch):
    """Accounts off: nobody to budget, and the breaker is not theirs —
    anonymous spend in the ledger far over both, the upload goes on; the
    old daily cap (CLEO_SPEND_CAP_USD_PER_DAY) refuses them as today."""
    guard("on")
    spent(None, 10_000.0, ago=60)
    assert _presign(client, {}).status_code == 200
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "5")
    store.record_event("spend", "0123456789ab",
                       {"usd": 6.0, "stage": "analyze"})
    M._SPEND["at"] = float("-inf")
    r = _presign(client, {})
    assert (r.status_code, r.json()["code"]) == (503, "beta_full_today")


# ── the speculative render: the quiet check ──────────────────────────


def test_no_speculative_render_for_an_account_at_its_budget(guard, spent,
                                                            spec_on, render,
                                                            capsys):
    """A render on a guess is paid work nobody asked for: none for an
    account at its budget — skipped quietly (nothing refused, recorded
    or printed) — while another account's job gets one."""
    guard("on")
    spent("user_a", 22.5, ago=60)
    job_a, job_b = _review_job("user_a"), _review_job("user_b")
    assert M._maybe_speculate(job_a.id) is False
    assert store.get(job_a.id).spec is None
    assert M._maybe_speculate(job_b.id) is True and _spec_done(job_b.id)
    assert store.events(0, kinds=("guard_shadow",)) == []
    assert _guard_lines(capsys.readouterr().out) == []
    assert G.allows("user_a", "spec_render") is False
    assert G.allows("user_b", "spec_render") is True


# ── shadow ───────────────────────────────────────────────────────────


def test_shadow_refuses_nobody_and_records_what_on_would(
        client, r2, signed_in, guard, spent, render, monkeypatch):
    """Shadow: an account over its budget uploads and exports; each start
    the guard would have refused is one guard_shadow event — the action,
    whether an export, the scope, the sum and the budget, the caller as
    the keyed hash of upload_refused (never the id); one under its budget
    leaves none. The daily spend cap still holds."""
    guard("shadow")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    a, b = signed_in("user_a"), signed_in("user_b")
    spent("user_a", 30.0, ago=3600)
    assert _presign(client, a).status_code == 200
    assert _init(client, a).status_code == 200
    job = _review_job("user_a")
    assert _render(client, job.id, a).status_code == 200
    assert _settled(job.id, "done")
    assert _presign(client, b).status_code == 200
    events = store.events(0, kinds=("guard_shadow",))
    who = M._who(User(id="user_a"))
    assert [e["data"] for e in events] == [
        {"action": action, "export": export, "scope": "day", "usd": 30.0,
         "limit_usd": 22.5, "resets_in_s": pytest.approx(82800, abs=5),
         "who": who, "test": False}
        for action, export in (("upload", False), ("upload", False),
                               ("render", True))]
    assert all(e["job_id"] is None for e in events)
    assert "user_a" not in json.dumps([e["data"] for e in events])
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "5")
    store.record_event("spend", "0123456789ab",
                       {"usd": 6.0, "stage": "analyze"})
    M._SPEND["at"] = float("-inf")
    assert _answer(_presign(client, b))[:2] == (503, "beta_full_today")


def test_shadow_events_are_rate_limited(spent):
    """At most 120 guard_shadow events a minute per process: a client
    retrying in a loop can't flood job_events."""
    spent("user_a", 30.0, ago=60)
    for _ in range(130):
        G.shadow(User(id="user_a"), action="upload", export=False)
    assert len(store.events(0, kinds=("guard_shadow",))) == 120


def test_a_shadow_check_never_raises(spent, monkeypatch, capsys):
    """Recording must never refuse anybody: a store that can't take the
    event leaves one line with the exception's class."""
    spent("user_a", 30.0, ago=60)

    def broken(*a, **k):
        raise RuntimeError("database gone")
    monkeypatch.setattr(store, "record_event", broken)
    assert G.shadow(User(id="user_a"), action="upload", export=False) is None
    assert _guard_lines(capsys.readouterr().out) == [
        "[guard] shadow check failed: RuntimeError"]


# ── the admin rows ───────────────────────────────────────────────────


def test_user_spend_for_the_admin_rows(spent, owner):
    """An account's provider spend of the rolling 24 h, 7 and 30 days
    (cost tests and Railway's estimate left out), its budgets, how much
    of them is used and — at one — until when; the owner's spend
    without budgets. Rows the caller already read (one query for a page
    of accounts) give the same answer."""
    now = time.time()
    spent("user_a", 4.5, ago=3600)
    spent("user_a", 9.0, ago=3 * DAY)
    old = spent("user_a", 18.0, ago=20 * DAY)
    spent("user_a", 99.0, ago=31 * DAY)
    spent("user_a", 50.0, ago=60, test=True)
    spent("user_a", 0.0, ago=60, railway=7.0)
    spent("user_b", 3.0, ago=60)
    got = G.user_spend("user_a", now)
    assert got == {
        "usd_24h": 4.5, "usd_7d": 13.5, "usd_30d": 31.5,
        "day_budget_usd": 22.5, "month_budget_usd": 45.0,
        "day_pct": 20.0, "month_pct": 70.0, "limited_until": None,
        "unlimited": False, "allowance_minutes": 300.0}
    rows = store.spend_rows(now - 30 * DAY, include_tests=True)
    assert G.user_spend("user_a", now, rows=rows) == got
    spent("user_a", 18.0, ago=60)
    got = G.user_spend("user_a")
    assert (got["day_pct"], got["month_pct"]) == (100.0, 110.0)
    assert got["limited_until"] == _leaves(old["at"], 30 * DAY)
    assert G.user_spend(OWNER) == {
        "usd_24h": 0.0, "usd_7d": 0.0, "usd_30d": 0.0,
        "day_budget_usd": None, "month_budget_usd": None, "day_pct": None,
        "month_pct": None, "limited_until": None, "unlimited": True,
        "allowance_minutes": None}


# ── one approved address, several accounts: one budget ──────────────

# A Gmail placeholder ("_" is never in a real Gmail name): its "+…" and
# dot variants are other Clerk accounts, verified through one mailbox,
# and fold onto the approved address's grant (identity.normalize_email).
APPROVED = "cleo_review@gmail.com"
ALIASES = {"user_alias1": "cleo_review+1@gmail.com",
           "user_alias2": "cleo_review+2@gmail.com",
           "user_alias3": "cleo_review+3@gmail.com",
           "user_dots": "c.leo_review@gmail.com"}


def _as(user_id, address):
    """Test auth with a verified address (X-Test-User …;email=)."""
    return {"X-Test-User": f"{user_id};email={address}"}


def _beta_accounts(client, beta_add, monkeypatch, gate):
    """APPROVED on the beta list, the gate on; each alias signs in (its
    grant: the approved address's) and uploads a minute (a charge on the
    grant, as POST /jobs makes it)."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    gate("on")
    beta_add(APPROVED)
    for uid, addr in ALIASES.items():
        me = client.get("/me", headers=_as(uid, addr)).json()
        assert me["access"]["sources"] == ["beta"], me["access"]
        accounts.charge(f"job_{uid}", uid, 60, enforce=True)
    grant = accounts.beta_get(APPROVED)["grant_id"]
    assert accounts.get_usage("job_user_dots")["grant_id"] == grant


def test_the_accounts_of_one_approved_address_share_its_budget(
        client, r2, guard, gate, beta_add, spent, render, monkeypatch):
    """The accounts on one beta grant share its minutes, so they share
    the budget the minutes stand for: 22.50 USD a day for all of them
    together, not each. At it, every one of them meets usage_limit at an
    upload and an export — also one that spent nothing itself; another
    approved person goes on."""
    _beta_accounts(client, beta_add, monkeypatch, gate)
    guard("on")
    beta_add("someone_else@example.com")
    other = _as("user_other", "someone_else@example.com")
    client.get("/me", headers=other)
    for uid in ("user_alias1", "user_alias2"):
        spent(uid, 7.5, ago=3600)
    for uid, addr in ALIASES.items():                   # 15 USD: under
        assert _presign(client, _as(uid, addr)).status_code == 200
    first = spent("user_alias3", 7.5, ago=1800)          # 22.50 together
    for uid, addr in ALIASES.items():
        status, code, params = _answer(_presign(client, _as(uid, addr)))
        assert (status, code, params["scope"]) == (429, "usage_limit", "day")
    job = _review_job("user_dots")
    assert _answer(_render(client, job.id, _as(
        "user_dots", ALIASES["user_dots"])))[:2] == (429, "usage_limit")
    assert render.calls == []
    assert _presign(client, other).status_code == 200
    # the budget frees when the first of the shared bookings leave
    e = _check("user_dots")
    assert e.scope == "day" and e.usd == pytest.approx(22.5)
    assert e.resets_at > first["at"]


def test_five_accounts_of_one_address_cant_trip_the_breaker(
        client, r2, guard, gate, beta_add, spent, monkeypatch):
    """The breaker's margin (D7) holds per approved address: after one
    budget's worth, none of the address's accounts may start paid work,
    so they can't push the provider spend towards 100 USD for everyone
    else."""
    _beta_accounts(client, beta_add, monkeypatch, gate)
    guard("on")
    total = 0.0
    for uid, addr in ALIASES.items():
        if _presign(client, _as(uid, addr)).status_code != 200:
            continue
        spent(uid, 7.5, ago=600)
        total += 7.5
    assert total == pytest.approx(22.5)                  # three, not four


def test_a_re_created_account_meets_the_budget_its_address_used(
        spent, beta_add):
    """Deleted in Clerk and made again with the same address (a new id):
    the grant is the same, so is its budget — a new account doesn't
    bring a fresh one."""
    now = time.time()
    accounts.set_identity("user_old", APPROVED, True, now=now - DAY)
    beta_add(APPROVED, now=now - 2 * DAY, activated_at=now - DAY,
             user_id="user_old")
    accounts.charge("j_old", "user_old", 60, enforce=True, now=now - 7200)
    spent("user_old", 22.5, ago=3600)
    accounts.set_identity("user_new", APPROVED, True, now=now)
    assert _check("user_new").scope == "day"
    assert G.allows("user_new", "spec_render") is False
    assert G.user_spend("user_new")["day_pct"] == 100.0
    assert G.user_spend("user_new")["usd_24h"] == 0.0     # its own spend
    # an account without the grant keeps its own budget
    assert _check("user_b") is None


def test_the_overview_counts_the_accounts_a_shared_budget_holds(
        spent, beta_add):
    """users_at_limit: every account the guard would refuse — the
    address's accounts at its shared budget, also one that spent
    nothing itself."""
    now = time.time()
    beta_add(APPROVED, now=now - 2 * DAY, activated_at=now - DAY,
             user_id="user_a")
    for uid in ("user_a", "user_b"):
        accounts.set_identity(uid, APPROVED, True, now=now - DAY)
        accounts.charge(f"j_{uid}", uid, 60, enforce=True, now=now - 7200)
    spent("user_a", 22.5, ago=3600)
    snap = G.snapshot(now)
    assert (snap["users_at_limit"], snap["users_over_half"]) == (2, 2)


def test_accounts_of_the_address_share_it_before_drawing_on_the_grant(
        client, r2, guard, gate, beta_add, spent, monkeypatch):
    """Accounts verified with the approved address's key count together
    even before they drew minutes on the grant (spend from projects they
    took over from the open beta, say): the reviewer's case — five
    accounts, 22.50 USD booked on one — leaves none of them a fresh
    budget, and their spend together trips no breaker for others."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    gate("on")
    guard("on")
    beta_add(APPROVED)
    for uid, addr in ALIASES.items():
        assert client.get("/me", headers=_as(uid, addr)).json()[
            "access"]["sources"] == ["beta"]
    spent("user_alias1", 22.5, ago=3600)
    for uid, addr in ALIASES.items():
        status, code, _ = _answer(_presign(client, _as(uid, addr)))
        assert (status, code) == (429, "usage_limit"), uid
    left = accounts.stand_in(accounts.beta_get(APPROVED)["grant_id"])
    assert sorted(access.budget_scope("user_alias2").accounts) == sorted(
        [*ALIASES, left])
    # an account whose verified address changed away from the key is
    # out of it (until it drew on the grant: then it stays in)
    accounts.set_identity("user_dots", "elsewhere@example.com", True)
    assert "user_dots" not in access.budget_scope("user_alias2").accounts


# ── grant months: new minutes, a new budget ─────────────────────────

# The heavy-but-honest profile the budgets were sized for (D6): a
# 30-minute video with three full exports and its whole span budget,
# 1.52 USD — per source minute:
PER_MIN = 1.52 / 30
HOUR = 3600.0
HEAVY = "heavy@example.com"


def _grant_month_starting_at(boundary: float) -> float:
    """An activation time from which a grant month starts exactly at
    `boundary` (one or two months back: a month start on the 29th-31st
    may need a longer month to count from)."""
    for k in (1, 2):
        act = accounts.add_months(boundary, -k)
        if accounts.add_months(act, k) == boundary:
            return act
    raise AssertionError("no activation found")


def _heavy_account(beta_add, act, uid="user_heavy"):
    accounts.set_identity(uid, HEAVY, True, now=act)
    beta_add(HEAVY, now=act - 60, activated_at=act, user_id=uid)


def test_an_honest_account_uses_a_new_grant_month_at_once(
        client, r2, guard, gate, beta_add, monkeypatch):
    """The reviewer's case: a grant month began 2 h ago. The last one's
    300 minutes were used 20 h ago (15.20 USD at the heavy-but-honest
    rate), 150 of the new month's an hour ago (7.60 USD): 22.80 USD in
    24 h — over 22.50, but the spend of an earlier grant month is not
    this month's. GET /me shows 150 minutes left, and a 10-minute
    upload goes through (D6: an honest account meets its minutes
    first)."""
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    gate("on")
    guard("on")
    now = time.time()
    boundary = float(math.floor(now - 2 * HOUR))
    _heavy_account(beta_add, _grant_month_starting_at(boundary))
    h = _as("user_heavy", HEAVY)
    accounts.charge("job_k", "user_heavy", 300 * 60, now=now - 20 * HOUR)
    store.record_spend({"at": now - 20 * HOUR, "owner_id": "user_heavy",
                        "stage": "analyze", "usd_providers": 300 * PER_MIN})
    accounts.charge("job_k1", "user_heavy", 150 * 60, now=now - HOUR)
    store.record_spend({"at": now - HOUR, "owner_id": "user_heavy",
                        "stage": "analyze", "usd_providers": 150 * PER_MIN})
    me = client.get("/me", headers=h).json()
    assert me["minutes"]["remaining_seconds"] == 150 * 60
    r = client.post("/uploads/presign", headers=h,
                    json={"filename": "a.mp4", "size": 1234,
                          "duration": 600})
    assert r.status_code == 200, r.json()
    spend = G.user_spend("user_heavy")
    assert spend["day_pct"] == round(100 * 150 * PER_MIN / 22.5, 1)
    assert spend["usd_24h"] == pytest.approx(450 * PER_MIN, abs=1e-4)
    assert G.snapshot()["users_at_limit"] == 0


def test_within_a_grant_month_the_day_budget_holds(spent, beta_add):
    """The new month's own spend still meets the 24 h budget: 22.50 USD
    since its start is refused, and free again when the bookings leave
    the 24 h — or at the next grant month, if that comes first."""
    now = time.time()
    boundary = float(math.floor(now - 2 * HOUR))
    act = _grant_month_starting_at(boundary)
    _heavy_account(beta_add, act)
    row = spent("user_heavy", 22.5, ago=HOUR)
    e = _check("user_heavy")
    assert (e.scope, e.usd) == ("day", pytest.approx(22.5))
    assert e.resets_at == _leaves(row["at"], DAY)
    # 2 h before the next grant month: that frees it, not the 24 h
    nxt = accounts.add_months(act, 2 if accounts.add_months(
        act, 1) == boundary else 3)
    t = nxt - 2 * HOUR
    store._truncate_spend_for_tests()
    store.record_spend({"at": t - HOUR, "owner_id": "user_heavy",
                        "stage": "render", "usd_providers": 22.5})
    e = G._refusal(User(id="user_heavy"), export=False, now=t)
    assert e.scope == "day" and e.resets_at == math.ceil(nxt)


def test_three_grant_months_in_30_days_are_two(beta_add, monkeypatch):
    """A 28-day grant month lets a 30-day window hold three of them: 300
    minutes at the end of the first, all of the short one, 300 at the
    start of the third — 45.60 USD at the heavy-but-honest rate, over
    45. The 30 days never reach back before the month before the
    current one, so the honest account isn't refused; a heavy month in
    the current and the last still counts."""
    act = datetime(2026, 1, 28, 12, tzinfo=timezone.utc).timestamp()
    m1, m2 = accounts.add_months(act, 1), accounts.add_months(act, 2)
    assert m2 - m1 == 28 * DAY                   # Feb 28 → Mar 28
    _heavy_account(beta_add, act)
    month = 300 * PER_MIN
    for at in (m1 - 6 * HOUR, m1 + 10 * DAY, m2 + HOUR):
        store.record_spend({"at": at, "owner_id": "user_heavy",
                            "stage": "analyze", "usd_providers": month})
    now = m2 + 2 * HOUR                          # 30 days hold all three
    assert now - (m1 - 6 * HOUR) < 30 * DAY
    assert G._refusal(User(id="user_heavy"), export=False, now=now) is None
    store.record_spend({"at": m1 + 20 * DAY, "owner_id": "user_heavy",
                        "stage": "render", "usd_providers": 30.0})
    e = G._refusal(User(id="user_heavy"), export=False, now=now)
    assert e.scope == "month"


def test_spend_before_the_activation_counts_in_the_first_month_only(
        beta_add):
    """Spend from before the activation (the open beta, the shadow
    phase, an address removed and added again) counts in the grant's
    first month, not in the second's 30 days: after a 28-day first month
    those would reach back before the activation and hold three months'
    use. The heavy-but-honest account used 300 minutes the day before
    its activation, the first month's 300 on its last day and 290 of the
    second's: 10 minutes are left, and it isn't refused (D6) — 45.09 USD
    in 30 days, but only 29.89 since the month before the current one
    began."""
    act = datetime(2026, 1, 31, 12, tzinfo=timezone.utc).timestamp()
    m1 = accounts.add_months(act, 1)
    assert m1 - act == 28 * DAY                  # Jan 31 → Feb 28
    _heavy_account(beta_add, act)
    store.record_spend({"at": act - 18 * HOUR, "owner_id": "user_heavy",
                        "stage": "analyze", "usd_providers": 300 * PER_MIN})
    for job_id, at, minutes in (("job_m0", m1 - DAY, 300),
                                ("job_m1", m1 + 20 * HOUR, 290)):
        accounts.charge(job_id, "user_heavy", minutes * 60, now=at)
        store.record_spend({"at": at, "owner_id": "user_heavy",
                            "stage": "analyze",
                            "usd_providers": minutes * PER_MIN})
    now = m1 + 22 * HOUR                         # Mar 1, 10:00
    assert now - 30 * DAY < act - 18 * HOUR      # 30 days hold all three
    ent = accounts.entitlement("user_heavy", None, now)
    assert accounts.minutes_summary("user_heavy", ent, now)[
        "remaining_seconds"] == 10 * 60
    assert G._refusal(User(id="user_heavy"), export=False, now=now) is None
    # in the first month, the spend from before the activation counts
    store._truncate_spend_for_tests()
    for at, usd in ((act - 3 * DAY, 30.0), (act + DAY, 15.0)):
        store.record_spend({"at": at, "owner_id": "user_heavy",
                            "stage": "analyze", "usd_providers": usd})
    e = G._refusal(User(id="user_heavy"), export=False, now=act + 2 * DAY)
    assert (e.scope, e.usd) == ("month", pytest.approx(45.0))
