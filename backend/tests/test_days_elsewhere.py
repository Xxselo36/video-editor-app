"""A day that is named holds on that day, wherever it is read, and also on
the two Sundays the clocks change.

Contracts name German days and moments, projects the viewer's own days, the
dashboard its reader's. What leaked was at the edges: the evening of the
last day west of Germany, the hour a plan stops, 30 days with a night of 25
hours in them, "tomorrow" for a limit that counts the last 24 hours."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, available_timezones

import pytest

from backend import (accounts, admin_api, contract_math, contracts,
                     declarations, errors, guard, jobs, mail_texts)
from backend import main as M
from backend.auth import User
from backend.jobs import store
from fakes import pdf_text
from storage_project import analysed
from test_selling_flow import ADMIN, MAIL, Customer

BERLIN = "Europe/Berlin"
DAY = 86400.0


def ts(text: str, zone: str = BERLIN) -> float:
    """"2026-12-29T23:30" on the clocks of a place."""
    return datetime.fromisoformat(text).replace(
        tzinfo=ZoneInfo(zone)).timestamp()


def local(at: float, zone: str) -> datetime:
    return datetime.fromtimestamp(at, ZoneInfo(zone))


@pytest.fixture
def lena(client, shop, clock, bearer, fake_clerk, monkeypatch):
    fake_clerk.set("user_a", MAIL)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    clock.set(ts("2026-12-15T10:12"))
    return Customer(client, shop, clock, bearer, "in_order")


# ── the last day to withdraw ─────────────────────────────────────────


@pytest.mark.parametrize("bought,when,zone", [
    # Bought on Tuesday 15 December: the account says "bis 29. Dezember".
    ("2026-12-15T10:12", "2026-12-29T23:59:59", BERLIN),
    ("2026-12-15T10:12", "2026-12-29T23:05", "Europe/Lisbon"),
    ("2026-12-15T10:12", "2026-12-29T23:59", "Atlantic/Canary"),
    ("2026-12-15T10:12", "2026-12-29T23:59", "Atlantic/Azores"),
    ("2026-12-15T10:12", "2026-12-29T15:05", "America/Los_Angeles"),
    ("2026-12-15T10:12", "2026-12-29T23:59", "America/Los_Angeles"),
    ("2026-12-15T10:12", "2026-12-29T23:59", "Pacific/Honolulu"),
    # In summer Hawaii is twelve hours behind.
    ("2027-06-01T10:12", "2027-06-15T23:59", "Pacific/Honolulu"),
    # New Year's Eve, and the night the clocks change (the 11th of April is
    # a Sunday).
    ("2026-12-31T23:30", "2027-01-14T23:59", "America/Los_Angeles"),
    ("2027-03-28T01:30", "2027-04-12T23:59", "America/Los_Angeles")])
def test_withdrawing_on_the_day_the_account_names(lena, clock, bought, when,
                                                  zone):
    clock.set(ts(bought))
    lena.buy()
    [offered] = lena.me()["contract"]["withdraw"]
    assert offered["until"] == local(ts(when, zone), zone).date().isoformat()
    clock.set(ts(when, zone))
    assert lena.me()["contract"]["withdraw"] == [offered]
    effect = lena.say("withdraw")
    assert effect["code"] == "refund" and effect["back"] > 0
    lena.loops(1)
    assert lena.cases() == []
    paid, back = lena.money()
    assert (paid, back) == (2999, effect["back"])


@pytest.mark.parametrize("when,zone", [
    ("2026-12-30T12:01", BERLIN), ("2026-12-30T04:01", "America/Los_Angeles"),
    ("2026-12-31T01:00", "Pacific/Auckland")])
def test_the_day_after_is_late(lena, clock, when, zone):
    lena.buy()
    clock.set(ts(when, zone))
    assert lena.me()["contract"]["withdraw"] == []
    assert lena.say("withdraw")["code"] == "check"
    assert [c["needs"] for c in lena.cases()] == ["late"]


def test_the_last_day_is_over_everywhere_before_it_is_late():
    """Every zone up to twelve hours west of Germany, every day of a year."""
    west = [z for z in sorted(available_timezones())
            if z.startswith(("America/", "Atlantic/", "Europe/", "Africa/"))
            or z in ("Pacific/Honolulu", "Pacific/Tahiti")]
    assert len(west) > 200
    day = date(2027, 1, 1)
    while day < date(2028, 1, 1):
        midnight = datetime.combine(day + timedelta(days=1),
                                    datetime.min.time())
        for zone in west:
            last = midnight.replace(tzinfo=ZoneInfo(zone)).timestamp() - 1
            assert contract_math.in_time(last, day), (zone, day)
        # And never longer than until noon in Germany (an hour more or less
        # when the clocks change that night).
        noon = ts(f"{day + timedelta(days=1)}T12:00")
        assert contract_math.in_time(noon - 3601, day)
        assert not contract_math.in_time(noon + 3600, day)
        day += timedelta(days=1)


@pytest.mark.parametrize("today", ["2026-12-31T09:00", "2027-07-01T09:00"])
def test_a_letter_keeps_the_day_it_came(clock, today):
    """It is stored with its day's noon: a day late stays a day late."""
    clock.set(ts(today))
    came = local(ts(today), BERLIN).date() - timedelta(days=2)
    received = declarations.received_on(came.isoformat())
    assert contract_math.in_time(received, came)
    assert not contract_math.in_time(received, came - timedelta(days=1))


# ── ending on one's own today ────────────────────────────────────────


@pytest.mark.parametrize("when,zone", [
    ("2026-12-31T15:05", "America/Los_Angeles"),
    ("2026-12-31T23:59", "America/Los_Angeles"),
    ("2026-12-31T23:30", "Europe/Lisbon"),
    ("2026-12-31T23:59", BERLIN), ("2027-01-01T00:01", BERLIN)])
def test_cancelling_to_ones_own_today(lena, clock, when, zone):
    """It is tomorrow in Germany already; that today is as soon as
    possible: the paid month's end."""
    lena.buy()
    clock.set(ts(when, zone))
    today = local(clock.now, zone).date().isoformat()
    effect = lena.say("cancel", end=today)
    assert effect["code"] == "ends"
    assert local(accounts.parse_ts(effect["ends_at"]), BERLIN
                 ).date() == date(2027, 1, 15)


def test_a_day_that_is_over_everywhere_is_no_day_to_end(lena, clock):
    clock.set(ts("2026-12-31T12:01"))
    form = {"name": "Lena", "email": MAIL}
    for day in ("2026-12-31", "2027-01-01"):
        assert declarations.read_form("cancel", {**form, "end": day})
    with pytest.raises(M.HTTPException) as e:
        declarations.read_form("cancel", {**form, "end": "2026-12-30"})
    assert e.value.detail["min"] == "2026-12-31"


# ── the hour a plan stops ────────────────────────────────────────────


def test_the_mail_names_the_hour_a_plan_stops(lena, clock, monkeypatch):
    """Ordered five minutes past midnight, cancelled: on 1 February only
    five minutes are left of it. A bare "1. Februar" promises the day."""
    monkeypatch.setenv("CLEO_BILLING_ENFORCE", "1")
    clock.set(ts("2027-01-01T00:05"))
    lena.buy()
    clock.forward(days=3)
    ends = accounts.parse_ts(lena.say("cancel")["ends_at"])
    hour = "1. Februar 2027, 00:05 Uhr (deutsche Zeit)"
    text = lena.mail.sent[-1].text
    assert f"Dein Vertrag endet am {hour}. Bis dahin" in text
    assert mail_texts._Say("de").moment(ends) == hour
    assert mail_texts._Say("en").moment(ends) == (
        "1 February 2027, 00:05 (German time)")
    # The mail is right about it: until then she has it, and not after.
    clock.set(ends - 60)
    assert lena.plan() == "pro"
    clock.set(ends + 60)
    lena.events()
    assert lena.plan() is None


def test_every_time_of_day_says_whose_it_is(lena, clock):
    """In Los Angeles "00:05 Uhr" is nine hours earlier than it reads."""
    clock.set(ts("2027-01-01T00:05"))
    order = lena.order()["order"]
    lena.stripe.pay(email=MAIL)
    lena.events()
    got = lena.post("/contract/cancel", {
        "name": "Lena Beispiel", "email": MAIL, "lang": "de",
        "token": contracts.new_id("t")})
    receipt = pdf_text(lena.client.get(
        f"/contract/receipt?t={got['receipt']}").content)
    contract = pdf_text(lena.get(
        f"/billing/orders/{order['id']}/contract.pdf").content)
    said = [order["texts"]["text"], receipt, contract,
            *(m.text for m in lena.mail.sent)]
    assert len(said) == 6
    for text in said:
        flat = " ".join(text.replace("\u00a0", " ").split())
        assert "00:05 Uhr (deutsche Zeit)" in flat, flat[:300]
        assert not re.search(r"\d:\d\d Uhr(?! \(deutsche Zeit\))", flat), flat


# ── ordering again after a pause ─────────────────────────────────────


@pytest.mark.parametrize("zone", [BERLIN, "America/Los_Angeles",
                                  "Asia/Kolkata", "Pacific/Auckland"])
def test_ordering_again_from_the_day_the_page_names(lena, clock, monkeypatch,
                                                    zone):
    monkeypatch.setenv("CLEO_REORDER_PAUSE_DAYS", "30")
    lena.buy()
    clock.set(ts("2026-12-20T18:00"))
    lena.say("withdraw")
    no = lena.get("/billing/order?plan=pro", status=409)
    assert no["code"] == "order_pause"
    until = accounts.parse_ts(no["params"]["until"])
    assert contract_math.day_of(until) == date(2027, 1, 19)
    # The page says "Neu bestellen geht ab 19. Januar".
    clock.set(ts("2027-01-19T00:01", zone))
    assert lena.get("/billing/order?plan=pro")["button"]
    clock.set(ts("2027-01-18T10:00"))
    assert lena.get("/billing/order?plan=pro", status=409)["params"] == (
        no["params"])


# ── thirty and ninety days ───────────────────────────────────────────


@pytest.mark.parametrize("zone", [BERLIN, "America/Los_Angeles",
                                  "Pacific/Auckland", "Asia/Kolkata"])
def test_thirty_days_are_never_twenty_nine(monkeypatch, zone):
    """The day a screen names, for an upload in every half hour of a year
    and 90 days for an export then: never a day less than promised, also
    over the night with 25 hours, and at most one more."""
    monkeypatch.setenv("CLEO_STORAGE_RULE", "on")
    at = ts("2027-01-01T00:00", "UTC")
    while at < ts("2028-01-01T00:00", "UTC"):
        dates = jobs.storage_dates(plan="pro", created_at=at, updated_at=at,
                                   promised_until=0.0, exported_at=at)
        made = local(at, zone).date()
        for until, days in ((dates.edit_until, 30), (dates.keep_until, 90)):
            shown = (local(until, zone).date() - made).days
            assert days <= shown <= days + 1, (local(at, zone), shown)
        at += 1800


def test_the_named_day_is_over_everywhere_before_anything_goes():
    """The hour on top is within the hours the server waits: 26 for editing,
    36 for the sweep."""
    worst = 0.0
    for zone in sorted(available_timezones()):
        for hours in range(0, 370 * 24, 11):
            at = ts("2026-12-01T00:00:01", "UTC") + hours * 3600
            day = local(at, zone).date() + timedelta(days=1)
            over = datetime(day.year, day.month, day.day,
                            tzinfo=ZoneInfo(zone)).timestamp()
            worst = max(worst, over - at)
    assert worst < jobs.EDIT_GRACE_S < jobs.STORAGE_GRACE_S


# ── the dashboard's days ─────────────────────────────────────────────

SPRING, AUTUMN = date(2027, 3, 28), date(2027, 10, 31)


def spend(at: float, usd: float = 1.0, owner: str = "u") -> None:
    store.record_spend({"at": at, "owner_id": owner, "job_id": "j",
                        "stage": "analyze", "usd_providers": usd,
                        "usd_railway": 0.0, "test": False})


@pytest.mark.parametrize("day", [SPRING, AUTUMN, date(2027, 1, 15),
                                 date(2026, 12, 31)])
@pytest.mark.parametrize("zone", [BERLIN, "America/Los_Angeles",
                                  "Pacific/Auckland", "Asia/Kolkata"])
def test_today_starts_at_midnight(client, clock, monkeypatch, zone, day):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    accounts.ensure_user("u", "u@example.com")
    clock.set(ts(f"{day}T12:00", zone))
    midnight = ts(f"{day}T00:00", zone)
    spend(midnight - 1800, 2.0)
    spend(midnight + 1800, 1.0)
    offset = int(local(clock.now, zone).utcoffset().total_seconds() // 60)
    ask = f"tz={zone}&tz_offset_min={offset}"
    got = client.get(f"/admin/overview?{ask}", headers=ADMIN).json()
    assert accounts.parse_ts(got["today_start"]) == midnight
    assert got["costs"]["today"]["providers"] == 1.0
    assert {d["date"]: d["providers"] for d in got["costs"]["daily"]
            if d["providers"]} == {
        str(day): 1.0, str(day - timedelta(days=1)): 2.0}
    [row] = client.get(f"/admin/users?{ask}", headers=ADMIN).json()["users"]
    assert row["usd"]["today"] == 1.0


@pytest.mark.parametrize("change", [SPRING, AUTUMN])
def test_every_day_of_the_month_has_its_own_money(clock, change):
    """A dollar in the first and the last minute of each of the 30 days: the
    bars of the days before the change stay on their days, too."""
    today = change + timedelta(days=12)
    clock.set(ts(f"{today}T23:59:59"))
    days = [today - timedelta(days=n) for n in range(29, -1, -1)]
    for day in days:
        spend(ts(f"{day}T00:00:30"))
        spend(ts(f"{day}T23:59:00"))
    got = admin_api.costs_block(clock.now, ZoneInfo(BERLIN))
    assert [(d["date"], d["providers"]) for d in got["daily"]] == [
        (str(day), 2.0) for day in days]


@pytest.mark.parametrize("ask,is_", [
    ("tz=Europe/Berlin", "Europe/Berlin"),
    # The page of before the name was sent, and a browser that knows none.
    ("tz_offset_min=60", 60), ("tz=&tz_offset_min=60", 60),
    # A name we don't know (or no name at all): the offset beside it.
    ("tz=Mars/Olympus&tz_offset_min=-480", -480),
    ("tz=../../etc/passwd&tz_offset_min=0", 0), ("tz=Europe", 0),
    ("tz=" + "x" * 500, 0), ("", 0)])
def test_whose_clock_the_dashboard_goes_by(client, clock, monkeypatch, ask,
                                           is_):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    clock.set(ts("2027-03-28T12:00"))
    r = client.get(f"/admin/overview?{ask}", headers=ADMIN)
    assert r.status_code == 200, r.text
    now = datetime.fromtimestamp(clock.now, ZoneInfo(is_) if isinstance(
        is_, str) else timezone(timedelta(minutes=is_)))
    assert accounts.parse_ts(r.json()["today_start"]) == now.replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()


# ── "full", and until when ───────────────────────────────────────────


def refused(call, *args, **kw) -> tuple[int, str, dict] | None:
    """What somebody hears, None: nothing in the way."""
    try:
        call(*args, **kw)
    except M.ApiRefusal as e:
        return e.status, e.detail, e.extra
    return None


@pytest.fixture
def every_read(monkeypatch):
    """Each check reads the ledger again (in production: once a minute)."""
    monkeypatch.setattr(M, "_SPEND_TTL_S", 0.0)
    monkeypatch.setattr(guard, "_BREAKER_TTL_S", 0.0)


@pytest.mark.parametrize("mode,who", [("off", None), ("off", "user_a"),
                                      ("on", "user_a")])
def test_the_beta_is_full_until_a_moment_not_until_tomorrow(
        clock, monkeypatch, every_read, mode, who):
    """Thirty dollars from 21:00 to 21:25, the limit is 25: it counts the
    last 24 hours, so midnight changes nothing, and at five past nine the
    next evening it is good again. The refusal says so, whether the daily
    cap refuses or the breaker."""
    monkeypatch.setenv("CLEO_COST_GUARD", mode)
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "25")
    monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", "25")
    began = ts("2026-12-23T21:00")
    for n in range(6):
        at = began + n * 300
        spend(at, 5.0, "somebody")
        store.record_event("spend", None, {
            "usd": 5.0, "usd_providers": 5.0, "stage": "analyze",
            "owner_id": "somebody"}, at=at)
    user = User(id=who) if who else None
    # Two of the six have to be a day old for the sum to be under 25.
    free = ts("2026-12-24T21:05") + 1
    for when in ("2026-12-23T22:00", "2026-12-24T00:05", "2026-12-24T09:00",
                 "2026-12-24T20:55"):
        clock.set(ts(when))
        assert refused(M._cost_gate, user) == (
            503, "beta_full_today", errors.resets_at_param(free)), when
        assert refused(M._cost_gate, user, export=True) is None
    clock.set(free)
    assert refused(M._cost_gate, user) is None


def test_exports_are_held_back_until_their_own_moment(clock, monkeypatch,
                                                      every_read):
    """From twice the limit exports wait as well, but not as long."""
    monkeypatch.setenv("CLEO_COST_GUARD", "off")
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "10")
    clock.set(ts("2026-12-23T21:00"))
    for hours in (6, 4, 2):
        store.record_event("spend", None, {"usd": 8.0, "stage": "analyze"},
                           at=clock.now - hours * 3600)
    first, second = (ts("2026-12-24T15:00") + 1, ts("2026-12-24T17:00") + 1)
    assert refused(M._cost_gate, None, export=True) == (
        503, "beta_full_today", errors.resets_at_param(first))
    assert refused(M._cost_gate, None) == (
        503, "beta_full_today", errors.resets_at_param(second))


def test_a_video_was_exported_too_often_until_a_moment(clock, monkeypatch):
    """The same for one video's exports: 24 hours, not a day."""
    monkeypatch.setenv("CLEO_MAX_RENDERS_PER_JOB_DAY", "2")
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", "0")
    clock.set(ts("2026-12-23T21:00"))
    job = analysed(files=False)
    store.modify(job.id, lambda cur: {"render_times": [
        ts("2026-12-23T20:00"), ts("2026-12-23T20:30")]})
    clock.set(ts("2026-12-24T00:05"))
    free = ts("2026-12-24T20:00")
    assert refused(M._render_caps, store.get(job.id), None) == (
        429, "render_limit", {"limit": 2, **errors.resets_at_param(free)})
    clock.set(free)
    assert refused(M._render_caps, store.get(job.id), None) is None


# ── the web may read our clock ───────────────────────────────────────


def test_the_web_may_read_the_servers_clock(client):
    """web/src/lib/serverClock.ts: without this the browser hides the
    header."""
    r = client.get("/health", headers={"Origin": "http://localhost:3000"})
    exposed = r.headers["access-control-expose-headers"].lower()
    assert {"date", "etag", "retry-after"} <= {
        name.strip() for name in exposed.split(",")}
