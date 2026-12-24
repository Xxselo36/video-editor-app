"""Days and money of the contracts: pure functions, no database, no Stripe,
no clock of their own.

Everything counts calendar days in Germany, the first day 0, and whole
cents (decisions.md L5, L6; texts-order.md 8, no. 7 and 8):

    share    price × days used / days of the paid month
    kept     the share, never more than was paid
    back     what was paid minus what is kept
    credit   price minus share: what a change to a bigger plan takes off

A half cent goes to the customer. The documents' examples are the tests
(backend/tests/test_contract_math.py).
"""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAY_S = 86400.0
WITHDRAW_DAYS = 14
# Contracts name German days. Somebody in Lisbon, on the Canary Islands or
# on Hawaii has such a day for up to this much longer, somebody in Auckland
# that much earlier. So a last day is over, and a first one begins, when it
# does for all of them. Not more: a letter is stored with its day's noon
# (declarations.received_on), 13:00 or 14:00 in Germany, and must stay on
# its own day.
ELSEWHERE_S = 12 * 3600.0
# How long an order can be paid.
PAY_WINDOW_S = 24 * 3600.0


# ── days ─────────────────────────────────────────────────────────────


@lru_cache(maxsize=1)
def _zone() -> ZoneInfo | None:
    try:
        return ZoneInfo("Europe/Berlin")
    except ZoneInfoNotFoundError:    # no time zone data on this machine
        return None


def _last_sunday(year: int, month: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() + 1) % 7)


def _eu_offset(utc: datetime) -> timedelta:
    """Germany's offset by the EU's rule: summer time from the last Sunday
    of March to the last of October, both at 01:00 UTC."""
    def switch(month: int) -> datetime:
        return datetime.combine(_last_sunday(utc.year, month),
                                datetime.min.time(), timezone.utc
                                ) + timedelta(hours=1)
    summer = switch(3) <= utc < switch(10)
    return timedelta(hours=2 if summer else 1)


def berlin(at: float) -> datetime:
    """A moment as clocks in Germany show it."""
    utc = datetime.fromtimestamp(at, tz=timezone.utc)
    zone = _zone()
    if zone is not None:
        return utc.astimezone(zone)
    offset = _eu_offset(utc)
    return utc.astimezone(timezone(offset))


def day_of(at: float) -> date:
    """The calendar day in Germany."""
    return berlin(at).date()


def days_between(start: float, end: float) -> int:
    """How many days `end` is after `start`, by the calendar: the same day
    is 0, five minutes past the next midnight is 1. Never below 0."""
    return max(0, (day_of(end) - day_of(start)).days)


def month_days(period_start: float, period_end: float) -> int:
    """The days of a paid month: 28 to 31. (Stripe's months end at the same
    time of day as they begin, in UTC.)"""
    return max(1, round((period_end - period_start) / DAY_S))


# ── the last day to withdraw ─────────────────────────────────────────


def _easter(year: int) -> date:
    """Easter Sunday (Gregorian, the anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    j, k = c // 4, c % 4
    m = (a + 11 * h) // 319
    r = (2 * e + 2 * j - k - h + m + 32) % 7
    month = (h - m + r + 90) // 25
    return date(year, month, (h - m + r + month + 19) % 32)


@lru_cache(maxsize=32)
def holidays(year: int) -> frozenset[date]:
    """Every public holiday of any federal state, Augsburg's own included:
    we don't know where a customer lives, and a later last day is never
    wrong. Those that always fall on a Sunday are left out."""
    easter = _easter(year)
    nov_23 = date(year, 11, 23)
    days = {
        date(year, 1, 1),                    # Neujahr
        date(year, 1, 6),                    # Heilige Drei Könige: BW BY ST
        date(year, 3, 8),                    # Frauentag: BE MV
        easter - timedelta(days=2),          # Karfreitag
        easter + timedelta(days=1),          # Ostermontag
        date(year, 5, 1),                    # Tag der Arbeit
        easter + timedelta(days=39),         # Christi Himmelfahrt
        easter + timedelta(days=50),         # Pfingstmontag
        easter + timedelta(days=60),         # Fronleichnam: BW BY HE NW RP …
        date(year, 8, 8),                    # Friedensfest: Augsburg
        date(year, 8, 15),                   # Mariä Himmelfahrt: BY SL
        date(year, 9, 20),                   # Weltkindertag: TH
        date(year, 10, 3),                   # Tag der Deutschen Einheit
        date(year, 10, 31),                  # Reformationstag: BB HB HH …
        date(year, 11, 1),                   # Allerheiligen: BW BY NW RP SL
        # Buß- und Bettag: SN, the Wednesday before 23 November.
        nov_23 - timedelta(days=(nov_23.weekday() - 2) % 7 or 7),
        date(year, 12, 25), date(year, 12, 26),
    }
    return frozenset(days)


def last_withdraw_day(*moments: float | None) -> date | None:
    """The last day to withdraw: 14 days after the latest of the moments
    that count (an order: click, notice, unlocking; a smaller plan: click
    and notice). A Saturday, a Sunday or a public holiday moves it to the
    next working day (§ 193 BGB). None while one of them hasn't happened:
    without the notice the 14 days haven't begun."""
    if not moments or any(m is None for m in moments):
        return None
    day = day_of(max(m for m in moments if m is not None)
                 ) + timedelta(days=WITHDRAW_DAYS)
    while day.weekday() >= 5 or day in holidays(day.year):
        day += timedelta(days=1)
    return day


def earliest_today(at: float) -> date:
    """The day it still is west of Germany (ELSEWHERE_S): whoever says
    "today" means this one or a later one."""
    return day_of(at - ELSEWHERE_S)


def in_time(received_at: float, last_day: date | None) -> bool:
    """Did a withdrawal come in time? The account names the last day
    without an hour, so it lasts until it is over for whoever reads it
    (ELSEWHERE_S); without a last day the time hasn't begun to run."""
    return last_day is None or earliest_today(received_at) <= last_day


def has_begun(at: float, first_day: date) -> bool:
    """Has a day begun that was named as the first on which something works
    again, also for whoever reads it east of Germany (ELSEWHERE_S)?"""
    return day_of(at + ELSEWHERE_S) >= first_day


# ── money ────────────────────────────────────────────────────────────


def share_cents(price: int, days_used: int, days_of_month: int) -> int:
    """The part of a month's price for the days used, to the cent; a half
    cent is rounded down."""
    if price < 0 or days_of_month < 1:
        raise ValueError("a price is not below 0, a month has days")
    used = min(max(0, days_used), days_of_month)
    return (2 * price * used + days_of_month - 1) // (2 * days_of_month)


@dataclass(frozen=True)
class Settlement:
    """What a withdrawal does with the money."""
    paid: int
    price: int          # the month's price the share is taken from
    kept: int
    back: int
    days: int           # used, counted from the day of the unlocking
    month_days: int


def withdrawal(*, paid: int, price: int, active_at: float | None,
               received_at: float, period_start: float, period_end: float,
               may_keep: bool) -> Settlement:
    """A contract withdrawn at `received_at`. `price`: the month's price of
    the plan that was used (after a change to a bigger plan more than was
    `paid` for the change). `may_keep`: the customer asked us to start at
    once (the stored tick) and has the notice; else everything goes back,
    as on the first day and when nothing was unlocked yet."""
    of = month_days(period_start, period_end)
    days = (min(days_between(active_at, received_at), of)
            if active_at is not None else 0)
    kept = min(paid, share_cents(price, days, of)) if may_keep else 0
    return Settlement(paid=paid, price=price, kept=kept, back=paid - kept,
                      days=days, month_days=of)


@dataclass(frozen=True)
class ChangeQuote:
    """A change to a bigger plan today: its month begins now."""
    price: int          # the new plan's month
    credit: int         # for the days left of the old one
    due: int            # price - credit: what is charged now
    days_used: int
    days_left: int
    month_days: int
    proration_at: int   # Stripe's proration_date for exactly these days


def change_quote(*, old_price: int, new_price: int, now: float,
                 period_start: float, period_end: float) -> ChangeQuote:
    """Stripe counts seconds; told to count from `proration_at` (whole days
    before the month's end) it comes to the same cents as we do
    (docs.stripe.com/api/subscriptions/update: proration_date "can also be
    used to implement custom proration logic, such as prorating by
    day")."""
    of = month_days(period_start, period_end)
    used = min(days_between(period_start, now), of)
    left = of - used
    credit = old_price - share_cents(old_price, used, of)
    return ChangeQuote(price=new_price, credit=credit,
                       due=max(0, new_price - credit), days_used=used,
                       days_left=left, month_days=of,
                       proration_at=int(period_end - left * DAY_S))


def fair_minutes(minutes: float, days_used: int, days_of_month: int) -> int:
    """The part of a month's minutes that belongs to the days used, in
    whole minutes: Pro, 7 of 31 days: 54 of 240."""
    used = min(max(0, days_used), days_of_month)
    return math.floor(minutes * used / days_of_month + 0.5)


def carried_minutes(used_seconds: float, old_minutes: float, days_used: int,
                    days_of_month: int) -> int:
    """Whole minutes that count in the new month after a change to a bigger
    plan: what was used beyond the days that are paid for. Pro, 64 of 240
    minutes used after 7 of 31 days: 54 belong to those days, 10 are
    carried. "Used" includes what an earlier change carried over, so
    changing three times in a day gives nobody extra minutes."""
    return max(0, math.floor(used_seconds / 60 + 1e-6)
               - fair_minutes(old_minutes, days_used, days_of_month))


# ── ends of months ───────────────────────────────────────────────────


def _add_months(at: float, months: int) -> float:
    d = datetime.fromtimestamp(at, tz=timezone.utc)
    m = d.month - 1 + months
    year, month = d.year + m // 12, m % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return d.replace(year=year, month=month, day=day).timestamp()


def month_end(period_start: float, period_end: float, wish: date | None,
              anchor: float | None = None) -> float:
    """When a contract ends that is cancelled for `wish` (None: as soon as
    possible): the end of the paid month if the day lies in it, else the
    first month's end on or after it. `anchor`: Stripe's
    billing_cycle_anchor (a contract from the 31st ends on the 31st again
    after a short month); without it the month's own start."""
    if wish is None or wish <= day_of(period_end):
        return period_end
    base = anchor if anchor else period_start
    for n in range(1, 1200):
        end = _add_months(base, n)
        if end > period_end + 1 and day_of(end) >= wish:
            return end
    return period_end
