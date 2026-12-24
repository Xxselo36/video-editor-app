"""Days and money of the contracts (backend/contract_math.py): the examples
of the legal texts and of the plan's tests, to the cent and to the day."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from backend import contract_math as cm

CEST, CET = timezone(timedelta(hours=2)), timezone(timedelta(hours=1))


def at(text: str, tz=CET) -> float:
    """"2026-12-15 10:12" on a clock in Germany (winter time)."""
    return datetime.fromisoformat(text).replace(tzinfo=tz).timestamp()


def utc(text: str) -> float:
    return at(text, timezone.utc)


# ── days ─────────────────────────────────────────────────────────────


def test_a_day_is_a_calendar_day_in_germany():
    # 23:30 UTC on the 15th is half past midnight on the 16th in winter, half
    # past one in summer.
    assert cm.day_of(utc("2026-12-15 23:30")) == date(2026, 12, 16)
    assert cm.day_of(utc("2026-12-15 22:30")) == date(2026, 12, 15)
    assert cm.day_of(utc("2026-07-15 22:30")) == date(2026, 7, 16)


@pytest.mark.parametrize("start,end,days", [
    ("2026-12-15 10:12", "2026-12-15 23:59", 0),   # the first day is day 0
    ("2026-12-15 23:59", "2026-12-16 00:01", 1),   # two minutes later
    ("2026-12-15 10:12", "2026-12-22 14:36", 7),
    ("2026-12-29 09:00", "2027-01-05 08:00", 7),   # over the new year
    ("2026-12-15 10:12", "2026-12-14 10:12", 0),   # never below 0
])
def test_days_between(start, end, days):
    assert cm.days_between(at(start), at(end)) == days


def test_days_across_the_change_of_the_clock():
    # The night to 28 March 2027 has 23 hours, the one to 31 October 25.
    assert cm.days_between(at("2027-03-27 23:30"),
                           at("2027-03-28 23:30", CEST)) == 1
    assert cm.days_between(at("2027-10-30 23:30", CEST),
                           at("2027-10-31 23:30")) == 1
    assert cm.days_between(at("2027-03-01 12:00"),
                           at("2027-04-01 12:00", CEST)) == 31


@pytest.mark.parametrize("start,end,days", [
    ("2026-12-15 09:12", "2027-01-15 09:12", 31),
    ("2027-02-10 09:12", "2027-03-10 09:12", 28),
    ("2028-02-10 09:12", "2028-03-10 09:12", 29),
    ("2027-03-15 09:12", "2027-04-15 09:12", 31),  # Stripe's hours are UTC
])
def test_month_days(start, end, days):
    assert cm.month_days(utc(start), utc(end)) == days


def test_german_time_without_time_zone_data(monkeypatch):
    """A machine without zoneinfo's data counts by the EU's rule: the same
    hour for hour, over the next ten years."""
    from zoneinfo import ZoneInfo
    berlin = ZoneInfo("Europe/Berlin")
    monkeypatch.setattr(cm, "_zone", lambda: None)
    t = utc("2026-01-01 00:30")
    while t < utc("2036-12-31 00:00"):
        want = datetime.fromtimestamp(t, berlin)
        got = cm.berlin(t)
        assert (got.date(), got.hour) == (want.date(), want.hour), want
        t += 6 * 3600 + 1800


# ── the last day to withdraw ─────────────────────────────────────────


@pytest.mark.parametrize("ordered,last", [
    ("2026-12-15 10:12", date(2026, 12, 29)),
    ("2026-12-11 10:12", date(2026, 12, 28)),  # Christmas and a weekend
    ("2026-12-12 10:12", date(2026, 12, 28)),
    ("2026-12-18 10:12", date(2027, 1, 4)),    # New Year and a weekend
    ("2026-12-23 10:12", date(2027, 1, 7)),    # Epiphany, in some states
])
def test_last_day_of_the_plans_examples(ordered, last):
    assert cm.last_withdraw_day(at(ordered), at(ordered), at(ordered)) == last


def test_last_day_counts_from_the_latest_of_the_moments():
    click, mail, start = (at("2026-12-15 23:50"), at("2026-12-16 00:05"),
                          at("2026-12-17 08:00"))
    assert cm.last_withdraw_day(click, click, click) == date(2026, 12, 29)
    assert cm.last_withdraw_day(click, mail, click) == date(2026, 12, 30)
    assert cm.last_withdraw_day(click, mail, start) == date(2026, 12, 31)


def test_no_notice_no_last_day():
    """Without the notice the 14 days haven't begun: no date, and every
    withdrawal is in time."""
    click = at("2026-12-15 10:12")
    assert cm.last_withdraw_day(click, None, None) is None
    assert cm.last_withdraw_day() is None
    assert cm.in_time(at("2027-11-30 10:00"), None)


def test_in_time_until_the_day_is_over_west_of_germany_too():
    """The account names the 29th without an hour, and somebody on Hawaii
    has it eleven hours longer (backend/tests/test_days_elsewhere.py)."""
    last = date(2026, 12, 29)
    assert cm.in_time(at("2026-12-30 00:00"), last)
    assert cm.in_time(at("2026-12-30 11:59"), last)
    assert not cm.in_time(at("2026-12-30 12:00"), last)
    assert cm.earliest_today(at("2026-12-30 11:59")) == last


def test_a_first_day_begins_east_of_germany():
    first = date(2027, 1, 19)
    assert not cm.has_begun(at("2027-01-18 11:59"), first)
    assert cm.has_begun(at("2027-01-18 12:00"), first)
    assert cm.has_begun(at("2027-02-01 12:00"), first)


@pytest.mark.parametrize("year,easter", [
    (2024, date(2024, 3, 31)), (2026, date(2026, 4, 5)),
    (2027, date(2027, 3, 28)), (2028, date(2028, 4, 16)),
    (2038, date(2038, 4, 25))])
def test_the_holidays_that_move(year, easter):
    days = cm.holidays(year)
    for offset in (-2, 1, 39, 50, 60):   # Good Friday … Corpus Christi
        assert easter + timedelta(days=offset) in days
    # Buß- und Bettag: the Wednesday before 23 November.
    bettag = [d for d in days if d.month == 11 and d.day > 1]
    assert len(bettag) == 1 and bettag[0].weekday() == 2
    assert 16 <= bettag[0].day <= 22


def test_the_holidays_with_a_date():
    days = {(d.month, d.day) for d in cm.holidays(2027)}
    assert {(1, 1), (1, 6), (3, 8), (5, 1), (8, 8), (8, 15), (9, 20),
            (10, 3), (10, 31), (11, 1), (12, 25), (12, 26)} <= days
    assert len(cm.holidays(2027)) == 18


def test_the_last_day_is_always_a_working_day_and_never_early():
    day = date(2026, 1, 1)
    while day < date(2030, 1, 1):
        noon = datetime(day.year, day.month, day.day, 12,
                        tzinfo=timezone.utc).timestamp()
        last = cm.last_withdraw_day(noon)
        assert last >= day + timedelta(days=14)
        assert last <= day + timedelta(days=14 + 6)
        assert last.weekday() < 5 and last not in cm.holidays(last.year)
        day += timedelta(days=1)


# ── money ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("price,days,of,share", [
    (2999, 7, 31, 677),      # texts-order.md 5: 6,77 € of 29,99 €
    (6999, 7, 31, 1580),     # decisions.md L9: 15,80 €
    (1199, 17, 28, 728), (2999, 17, 28, 1821), (6999, 17, 28, 4249),
    (2999, 0, 31, 0), (2999, 31, 31, 2999),
    (2999, 40, 31, 2999),    # never more than the month
    (2999, 14, 28, 1499),    # 1499.5: the half cent is the customer's
    (0, 7, 31, 0),
])
def test_share(price, days, of, share):
    assert cm.share_cents(price, days, of) == share


def test_share_refuses_nonsense():
    for bad in ((-1, 7, 31), (2999, 7, 0)):
        with pytest.raises(ValueError):
            cm.share_cents(*bad)


MONTH = dict(period_start=at("2026-12-15 10:14"),
             period_end=at("2027-01-15 10:14"))


def withdrawn(on: str, **changes):
    return cm.withdrawal(**{
        "paid": 2999, "price": 2999, "active_at": at("2026-12-15 10:14"),
        "received_at": at(on), "may_keep": True, **MONTH, **changes})


def test_withdrawing_after_seven_days():
    s = withdrawn("2026-12-22 14:36")
    assert (s.kept, s.back, s.days, s.month_days) == (677, 2322, 7, 31)


@pytest.mark.parametrize("on,changes", [
    ("2026-12-15 23:59", {}),                          # on the first day
    ("2026-12-22 14:36", {"may_keep": False}),         # no tick, no notice
    ("2026-12-22 14:36", {"active_at": None}),         # never unlocked
])
def test_everything_goes_back(on, changes):
    s = withdrawn(on, **changes)
    assert (s.kept, s.back) == (0, 2999)


def test_the_share_counts_from_the_unlocking_not_from_the_click():
    s = withdrawn("2026-12-22 14:36", active_at=at("2026-12-17 08:00"))
    assert s.days == 5 and s.kept == cm.share_cents(2999, 5, 31)


def test_never_more_than_was_paid():
    """A change to a bigger plan, withdrawn after 7 days: the share is that of
    the bigger plan, but taken from what the change cost."""
    s = withdrawn("2026-12-22 14:36", paid=4677, price=6999)
    assert (s.kept, s.back) == (1580, 3097)            # decisions.md L9
    s = withdrawn("2026-12-29 10:00", paid=900, price=6999)
    assert (s.kept, s.back) == (900, 0)
    for paid in range(0, 7000, 37):
        for day in range(0, 40):
            s = cm.withdrawal(
                paid=paid, price=6999, active_at=MONTH["period_start"],
                received_at=MONTH["period_start"] + day * 86400,
                may_keep=True, **MONTH)
            assert 0 <= s.kept <= paid and s.kept + s.back == paid


def test_a_change_to_a_bigger_plan():
    """Lena: Pro, seven days of 31 used, wants Studio."""
    q = cm.change_quote(old_price=2999, new_price=6999,
                        now=at("2026-12-22 14:32"), **MONTH)
    assert (q.days_used, q.days_left, q.month_days) == (7, 24, 31)
    assert (q.credit, q.due) == (2322, 4677)
    # Stripe counts seconds: told to count from here it takes off the same.
    left = MONTH["period_end"] - q.proration_at
    whole = MONTH["period_end"] - MONTH["period_start"]
    assert round(2999 * left / whole) == q.credit


@pytest.mark.parametrize("on,credit", [
    ("2026-12-15 18:00", 2999),       # the same day: everything
    ("2027-01-14 09:00", 97)])        # the last day but one
def test_credit_at_the_ends_of_the_month(on, credit):
    q = cm.change_quote(old_price=2999, new_price=6999, now=at(on), **MONTH)
    assert q.credit == credit and q.due == 6999 - credit


def test_stripes_seconds_and_our_days_agree_to_the_cent():
    """Whatever the day and the price: what Stripe takes off from
    proration_at on is ours, but for a half cent."""
    for old in (1199, 2999):
        for month in range(1, 13):
            start = utc(f"2027-{month:02d}-10 07:30")
            end = utc(f"{2027 + month // 12}-{month % 12 + 1:02d}-10 07:30")
            for day in range(0, cm.month_days(start, end)):
                q = cm.change_quote(old_price=old, new_price=6999,
                                    now=start + day * 86400 + 3600,
                                    period_start=start, period_end=end)
                stripes = old * (end - q.proration_at) / (end - start)
                assert abs(stripes - q.credit) <= 0.5 + 1e-9


# ── minutes after a change ───────────────────────────────────────────


@pytest.mark.parametrize("used_min,old,days,of,carried", [
    (64, 240, 7, 31, 10),       # texts-rules.md 8: 64 used, 54 are paid for
    (54, 240, 7, 31, 0), (20, 240, 7, 31, 0),
    (90, 90, 0, 31, 90),        # all of Starter on the first day
    (240, 240, 0, 31, 240),
    (64.9, 240, 7, 31, 10),     # whole minutes, for the customer
])
def test_carried_minutes(used_min, old, days, of, carried):
    assert cm.carried_minutes(used_min * 60, old, days, of) == carried


def test_three_plans_in_a_day_are_worth_the_biggest():
    """Starter, Pro and Studio on one day, every minute used each time: 630
    minutes altogether."""
    total = carried = 0
    for minutes, following in ((90, 240), (240, 630), (630, None)):
        total += minutes - carried
        carried = cm.carried_minutes(minutes * 60, minutes, 0, 31)
    assert total == 630


# ── ends of months ───────────────────────────────────────────────────


@pytest.mark.parametrize("wish,end", [
    (None, "2027-01-15 09:14"),
    (date(2026, 12, 24), "2027-01-15 09:14"),   # in the paid month
    (date(2027, 1, 15), "2027-01-15 09:14"),    # its last day
    (date(2027, 1, 16), "2027-02-15 09:14"),
    (date(2027, 1, 31), "2027-02-15 09:14"),
    (date(2027, 12, 1), "2027-12-15 09:14"),
])
def test_when_a_cancelled_contract_ends(wish, end):
    assert cm.month_end(utc("2026-12-15 09:14"), utc("2027-01-15 09:14"),
                        wish) == utc(end)


def test_a_contract_from_the_31st():
    """After a short month Stripe goes back to the 31st: the end must be
    exactly a month's end, or a broken month would be charged."""
    anchor = utc("2027-01-31 09:00")
    start, end = utc("2027-02-28 09:00"), utc("2027-03-31 09:00")
    assert cm.month_end(start, end, date(2027, 4, 1), anchor) == utc(
        "2027-04-30 09:00")
    assert cm.month_end(start, end, date(2027, 5, 31), anchor) == utc(
        "2027-05-31 09:00")
