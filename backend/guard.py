"""The per-account cost guard and the global breaker (phase 2, backend
plan §5.7, decisions D6-D8): instead of the old daily spend cap
(backend/main.py _check_spend_cap) for signed-in callers.

backend/main.py asks this module where paid work starts (_cost_gate:
multipart init, presign, POST /jobs, POST /render, transcribe-span; the
speculative render quietly, _spec_allowed) and for GET /status; the
owner's admin API (backend/admin_api.py) for its numbers:

  mode()                            "off" | "shadow" | "on"
  check(user, *, action, export)    raises UsageLimit / BreakerOpen
  shadow(user, *, action, export)   records guard_shadow events only
  allows(owner_id, action)          the quiet check (speculative render)
  breaker_state()                   "open" | "uploads" | "all"
  status_usd()                      GET /status spend_high's sum
  user_spend(user_id, now)          an account's spend and budgets
  snapshot(now)                     the admin overview's guard block
  budgets(minutes)                  the two budgets of an allowance
  ceilings(minutes)                 and their two ceilings
  UsageLimit, BreakerOpen

`action` as in backend/access.py ("upload", "render", "span",
"spec_render"); `export`: an export or a span re-transcription, which
the breaker holds back only from twice its level.

What is counted: the spend ledger by account (backend/jobs.py, table
spend: costs.tracking books each paid stage's provider USD — Groq,
Claude, Modal, the data that leaves Modal too — when the stage ends,
under the job's owner at its start). Railway's estimate never counts
towards a limit; the cost tests' own bookings (jobs tagged _cost_test)
never count at all. The ledger lags one stage: what already runs is
never stopped, so an account passes a budget by at most the work it has
in flight.

The per-account budgets (D6, invisible fair use): an account's
allowance is M minutes a month (access.allowance_minutes: its plan's,
plus a running beta grant's; while the access gate is not on, an
account without either is budgeted like a beta user). Within any 24 h it
may cause at most B1 = CLEO_GUARD_DAY_FACTOR (0.75) × M ×
CLEO_GUARD_USD_PER_MIN (0.10) USD of provider spend, within any 30 days
B30 = CLEO_GUARD_MONTH_FACTOR (1.5) × M × 0.10 — a beta account 22.50
and 45 USD. What counts is the spend of the account's budget scope
(access.budget_scope): with a beta grant, every account on that grant,
also one that was deleted since — one approved address's Gmail variants
share the grant's minutes, and so one budget, not one each. A grant's
months bound the windows (access.BudgetScope): new minutes, a new budget
— the 24 h never reach back before the current grant month once the grant
has renewed, the 30 days never before the month before it (B1 is sized
for one grant month's minutes, B30 for two; without the bound a heavy
honest account that used a month's minutes on its last day met B1
after 144 of the next month's 300). The bounds alone would let one
address cause 2 × B1 within 24 h around each renewal and about 1.5 ×
B30 within 30 days across a 28-day grant month, so two ceilings hold
the plain rolling windows, which nothing bounds: at most
CLEO_GUARD_DAY_CEILING (1.4) × B1 in any 24 h and
CLEO_GUARD_MONTH_CEILING (1.15) × B30 in any 30 days — 31.50 and 51.75
USD for a beta account (0 or below: that ceiling off; between 0 and 1:
1). At the heavy-but-honest rate (1.52 USD per 30 minutes; what such a
video really costs, Modal's data included, is less: test_cost_guard) a
grant month's 300 minutes on its last day and the next one's on its
first are 30.40 USD, three grant months within 30 days 45.60 USD: under
the ceilings. Three addresses at their day ceiling on a shared renewal day
cause 94.50 USD (and what they have in flight), under the breaker; four
could reach it. Without a grant nothing bounds the windows, so the
budgets come first and the ceilings never bind. At a budget or a
ceiling new paid work is refused (429 usage_limit) until every window's
sum is under its limit again: `resets_at` is when the last of them is —
each when enough of its oldest bookings have left it or, a budget's, at
the next grant month, whichever is first. An honest account meets its
visible minutes long before either (backend plan D6).

Minutes that are paid for (access.paid_minutes: a subscription's) have
factors of their own: CLEO_GUARD_DAY_FACTOR_PAID (1.1) and
CLEO_GUARD_MONTH_FACTOR_PAID (2.2). A customer may use all minutes of a
month, with three exports a video, in one day, and the next month's right
after it: whoever sells that must not stop it. The dearest honest footage
costs 0.110 USD a minute (0.104 by what this ledger counts, 0.015 of it
Modal's data), so one paid month is 1.1 × M × 0.10 (Starter 9.90, Pro
26.40, Studio 69.30 USD) and any 30 days hold two of them at most (the
price of both was paid). From the first renewal on the paid
months bound the windows as a grant's do, and the ceilings of these
minutes are wider: two paid months in 24 h (the last day of one, the first
of the next) and three in 30 days across a February. An account with a
grant beside its plan has the sum of both. A customer with a plan who is
stopped all the same is a case for the owner (guard_stopped): the terms
promise an answer at once, and the time counts as an outage.

The breaker (D7, the last resort for everyone): the provider spend of
the last 24 h — anonymous jobs' included, the owner's and the cost
tests' left out — from CLEO_BREAKER_USD_PER_DAY (100; 0 or below: off)
on refuses new uploads, from twice it also exports and span
re-transcriptions (503 beta_full_today). Read at most once a minute per
process; a read that fails keeps the last sum (none yet: nothing held
back) — never a refusal from a failed read, like the daily cap. One
ERROR line (Sentry) when the state this process sees changes, with the
guard on; numbers only.

The owner is never refused (D8: the budgets and the breaker; their spend
is still booked); the service user (the admin token, the cost tests)
meets the breaker only. A check that can't read what it needs refuses
nobody (the line it prints names the exception's class, never an id).

Modes (CLEO_COST_GUARD): "off" (the default, and any other value) — the
old daily spend cap for everyone, nothing here is asked; "shadow" — the
cap still, and what this guard would refuse is recorded as a
guard_shadow job event (action, scope, the sums, the caller as
backend/main.py's keyed hash `who`: never an id or an address); "on" —
this guard for signed-in callers, anonymous ones keep the cap
(backend/main.py _cost_gate decides who is asked).
"""
from __future__ import annotations

import logging
import math
import os
import sys
import threading
import time
from collections import defaultdict
from typing import Any, Callable, Iterable

from backend import access, accounts, billing, contract_math, contracts
from backend.auth import SERVICE_USER, User
from backend.jobs import store
from backend.uploads import RateLimit

MODES = ("off", "shadow", "on")

DAY_S = 86400.0
WEEK_S = 7 * DAY_S
MONTH_S = 30 * DAY_S

# The defaults of the budgets (D6), of their ceilings (multiples of B1
# and B30) and of the breaker (D7).
USD_PER_MIN = 0.10
DAY_FACTOR = 0.75
MONTH_FACTOR = 1.5
DAY_FACTOR_PAID = 1.1
MONTH_FACTOR_PAID = 2.2
DAY_CEILING = 1.4
MONTH_CEILING = 1.15
# The same for minutes that are paid for, at least: a whole month's on its
# last day and the next one's right after it; three months' in 30 days. A
# little more than the dearest honest footage comes to, or it would meet
# the ceiling with the last minute.
DAY_CEILING_PAID = 2.1
MONTH_CEILING_PAID = 1.6
BREAKER_USD_PER_DAY = 100.0

# What the breaker holds back only from twice its level (with `export`):
# allows() asks for these as exports, everything else (the speculative
# render) as an upload.
_EXPORT_ACTIONS = frozenset({"render", "span"})

# A sum this close below a budget has reached it: adding up bookings in
# floating point must not let a cent's ten-millionth decide.
_EPS = 1e-9


class UsageLimit(Exception):
    """An account's fair-use budget, or one of its ceilings, is used up
    (D6). backend/main.py answers 429 usage_limit with `scope`,
    `resets_at` and Retry-After.

    scope: "day" (the rolling 24 h) or "month" (the rolling 30 days) of
    the window that frees last; resets_at: Unix seconds (whole), when
    every window's sum is under its limit again; retry_after_s: the
    seconds until then. usd / budget_usd: that window's sum and its
    limit, a budget or a ceiling (guard_shadow events, never the
    caller's answer)."""

    def __init__(self, scope: str, resets_at: float, retry_after_s: float,
                 *, usd: float | None = None,
                 budget_usd: float | None = None) -> None:
        super().__init__("usage_limit")
        self.scope = scope
        self.resets_at = resets_at
        self.retry_after_s = retry_after_s
        self.usd = usd
        self.budget_usd = budget_usd


class BreakerOpen(Exception):
    """The global breaker holds this work back (D7): new uploads from its
    level, exports and span re-transcriptions from twice it.
    backend/main.py answers 503 beta_full_today with `resets_at` (when it
    lets this work through again, as far as is booked now; None: not
    known) and Retry-After 3600. `state`: "uploads" or "all"
    (breaker_state); usd / level_usd: the breaker's sum and the level it
    reached (guard_shadow events)."""

    def __init__(self, state: str = "uploads", *, usd: float | None = None,
                 level_usd: float | None = None,
                 resets_at: float | None = None) -> None:
        super().__init__("beta_full_today")
        self.state = state
        self.resets_at = resets_at
        self.usd = usd
        self.level_usd = level_usd


class LedgerUnreadable(RuntimeError):
    """status_usd(): the breaker's last read of the spend ledger failed
    (GET /status answers status_error)."""


# ── settings ─────────────────────────────────────────────────────────


def mode() -> str:
    """The cost guard (CLEO_COST_GUARD): "off" (the old daily spend cap
    for everyone: today), "shadow" (the old cap, and what the guard
    would refuse recorded as guard_shadow events) or "on" (the guard and
    the breaker for signed-in callers; anonymous ones keep the old cap).
    Case and spaces don't matter; any other value is "off"."""
    raw = os.environ.get("CLEO_COST_GUARD", "").strip().lower()
    return raw if raw in MODES else "off"


def _env_number(name: str, default: float) -> float:
    """A number from the environment; unset, blank, not a number or not
    finite: `default`."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def usd_per_minute() -> float:
    """USD of provider spend an allowance minute stands for
    (CLEO_GUARD_USD_PER_MIN, default 0.10; 0 or below: no budgets)."""
    return _env_number("CLEO_GUARD_USD_PER_MIN", USD_PER_MIN)


def day_factor() -> float:
    """B1 = this × M × usd_per_minute() (CLEO_GUARD_DAY_FACTOR, default
    0.75; 0 or below: no budget for the 24 h)."""
    return _env_number("CLEO_GUARD_DAY_FACTOR", DAY_FACTOR)


def day_factor_paid() -> float:
    """day_factor() for the minutes that are paid for
    (CLEO_GUARD_DAY_FACTOR_PAID, default 1.1; 0 or below: no budget for
    the 24 h of an account that has some)."""
    return _env_number("CLEO_GUARD_DAY_FACTOR_PAID", DAY_FACTOR_PAID)


def month_factor_paid() -> float:
    """month_factor() for the minutes that are paid for
    (CLEO_GUARD_MONTH_FACTOR_PAID, default 2.2; as day_factor_paid)."""
    return _env_number("CLEO_GUARD_MONTH_FACTOR_PAID", MONTH_FACTOR_PAID)


def month_factor() -> float:
    """B30 = this × M × usd_per_minute() (CLEO_GUARD_MONTH_FACTOR,
    default 1.5; 0 or below: no budget for the 30 days)."""
    return _env_number("CLEO_GUARD_MONTH_FACTOR", MONTH_FACTOR)


def _multiple(name: str, default: float) -> float:
    """A ceiling's multiple of its budget (_env_number): 0 or below
    switches the ceiling off (0.0); between 0 and 1 it counts as 1 — a
    ceiling never undercuts its budget."""
    value = _env_number(name, default)
    return 0.0 if value <= 0 else max(1.0, value)


def day_ceiling() -> float:
    """The plain rolling 24 h — no grant month bounds them — may hold at
    most this × B1 (CLEO_GUARD_DAY_CEILING, default 1.4; 0 or below: no
    ceiling; between 0 and 1: 1)."""
    return _multiple("CLEO_GUARD_DAY_CEILING", DAY_CEILING)


def month_ceiling() -> float:
    """The plain rolling 30 days may hold at most this × B30
    (CLEO_GUARD_MONTH_CEILING, default 1.15; 0 or below: no ceiling;
    between 0 and 1: 1)."""
    return _multiple("CLEO_GUARD_MONTH_CEILING", MONTH_CEILING)


def breaker_level_usd() -> float:
    """The breaker's level in USD per 24 h (CLEO_BREAKER_USD_PER_DAY,
    default 100); 0 or below switches it off."""
    return _env_number("CLEO_BREAKER_USD_PER_DAY", BREAKER_USD_PER_DAY)


def _shares(minutes: float | None, paid: float
            ) -> list[tuple[float, float] | None]:
    """For the 24 h and the 30 days: (USD of the minutes nobody paid for,
    USD of the paid ones), None where there is no such budget (budgets)."""
    if minutes is None:
        return [None, None]
    try:
        m = float(minutes)
    except (TypeError, ValueError):
        return [None, None]
    rate = usd_per_minute()
    if not math.isfinite(m) or m <= 0 or rate <= 0:
        return [None, None]
    paid = min(max(0.0, paid), m)

    def one(factor: float, factor_paid: float) -> tuple[float, float] | None:
        if (paid < m and factor <= 0) or (paid and factor_paid <= 0):
            return None
        return factor * (m - paid) * rate, factor_paid * paid * rate
    return [one(day_factor(), day_factor_paid()),
            one(month_factor(), month_factor_paid())]


def budgets(minutes: float | None, paid: float = 0.0
            ) -> tuple[float | None, float | None]:
    """(B1, B30): the USD an allowance of `minutes` a month may cause in
    any 24 h and in any 30 days (D6). None where there is no such limit:
    an unlimited allowance (None: the owner, the service user), none at
    all (0: nothing grants paid work — the access gate answers for that,
    not this guard), or that budget switched off (its factor, or the
    rate, at 0 or below). `paid`: how many of the minutes are paid for
    (access.paid_minutes), with the factors of their own."""
    day, month = (sum(part) if part else None
                  for part in _shares(minutes, paid))
    return day, month


def ceilings(minutes: float | None, paid: float = 0.0
             ) -> tuple[float | None, float | None]:
    """(C1, C30): the USD an allowance of `minutes` may cause in any
    plain rolling 24 h and 30 days, whatever the grant months —
    day_ceiling() × B1 and month_ceiling() × B30 (a beta account 31.50
    and 51.75 USD); for what is paid for at least DAY_CEILING_PAID and
    MONTH_CEILING_PAID. None where there is no such budget (budgets()) or
    the ceiling is off."""
    def one(part: tuple[float, float] | None, multiple: float,
            multiple_paid: float) -> float | None:
        if part is None or multiple <= 0:
            return None
        return multiple * part[0] + max(multiple, multiple_paid) * part[1]
    day, month = _shares(minutes, paid)
    return (one(day, day_ceiling(), DAY_CEILING_PAID),
            one(month, month_ceiling(), MONTH_CEILING_PAID))


# One limit of a budget scope's spend: (scope, span, usd, bounded) —
# "day" or "month", its window in seconds, the limit, and whether the
# window starts no earlier than the grant months' bound (a budget) or is
# the plain rolling one (a ceiling).
_Limit = tuple[str, float, float, bool]


def _limits(minutes: float | None, paid: float = 0.0) -> list[_Limit]:
    """What the spend of an allowance of `minutes` is held to: the
    budgets B1 and B30 in their bounded windows, then the ceilings in
    the plain rolling ones (of a budget and a ceiling that free at the
    same time, the budget is answered). Empty: no limit at all."""
    day, month = budgets(minutes, paid)
    day_c, month_c = ceilings(minutes, paid)
    return [(scope, span, usd, bounded) for scope, span, usd, bounded in (
        ("day", DAY_S, day, True), ("month", MONTH_S, month, True),
        ("day", DAY_S, day_c, False), ("month", MONTH_S, month_c, False))
        if usd is not None]


def _reached(usd: float, limit: float) -> bool:
    return usd >= limit - _EPS


# ── the per-account budgets ──────────────────────────────────────────


def _total(rows: Iterable[dict[str, Any]], since: float) -> float:
    """The providers' USD of the bookings at or after `since`."""
    return sum(float(r.get("usd_providers") or 0.0) for r in rows
               if float(r["at"]) >= since)


def _resets_at(rows: list[dict[str, Any]], now: float, span: float,
               budget: float) -> float | None:
    """None while the window of `span` seconds up to `now` is under
    `budget`; else when it is under it again — the bookings leave the
    window oldest first, each at the first whole second after its time
    plus `span` (the window includes its start: a booking on a whole
    second still counts `span` later, at that very second). Only what
    is booked now is counted (nothing new while the account is
    refused)."""
    inside = sorted((r for r in rows if float(r["at"]) >= now - span),
                    key=lambda r: float(r["at"]))
    left = sum(float(r.get("usd_providers") or 0.0) for r in inside)
    if not inside or not _reached(left, budget):
        return None
    for r in inside:
        left -= float(r.get("usd_providers") or 0.0)
        if not _reached(left, budget):
            return float(math.floor(float(r["at"]) + span) + 1)
    return float(math.floor(float(inside[-1]["at"]) + span) + 1)


def full_until(bookings: Iterable[tuple[float, float]], now: float,
               limit: float) -> tuple[float | None, float | None]:
    """When a limit on everybody's last 24 hours lets work through again:
    (new uploads, held back from `limit`; exports, from twice it), None
    for what isn't held back. `bookings`: (time, USD) of those hours. The
    limit counts hours, not the day: at midnight nothing is better."""
    rows = [{"at": at, "usd_providers": usd} for at, usd in bookings]
    return (_resets_at(rows, now, DAY_S, limit),
            _resets_at(rows, now, DAY_S, 2 * limit))


# A budget's window bound: when, at a time, its window starts at the
# earliest (access.BudgetScope.day_from / month_from), or None.
_Bound = Callable[[float], "float | None"]


def _bounds(counted: access.BudgetScope | None
            ) -> dict[str, _Bound | None]:
    """Each window's bound: the grant's months keep earlier grant
    months' spend out (access.BudgetScope)."""
    if counted is None:
        return {"day": None, "month": None}
    return {"day": counted.day_from, "month": counted.month_from}


def _window_start(t: float, span: float, bound: _Bound | None) -> float:
    """Where a window of `span` seconds up to `t` starts: `span` back,
    or later where its bound says so."""
    start = t - span
    at = bound(t) if bound is not None else None
    return start if at is None else max(start, at)


def _free_at(rows: list[dict[str, Any]], now: float, span: float,
             budget: float, bound: _Bound | None,
             jumps: list[float]) -> float | None:
    """None while the window of `span` up to `now` (from its bound on)
    is under `budget`; else when it is under again: its bookings leave
    it `span` after their time, oldest first (_resets_at), and all that
    is before its bound when the bound moves (`jumps`: the times it
    does, a new grant month) — whichever frees it first."""
    times = [now, *sorted(j for j in jumps if now < j <= now + span)]
    for i, t in enumerate(times):
        start = _window_start(t, span, bound)
        inside = [r for r in rows if float(r["at"]) >= start]
        at = _resets_at(inside, t, span, budget)
        if at is None:
            return None if i == 0 else float(math.ceil(t))
        if i + 1 == len(times) or at <= times[i + 1]:
            return at
    return None


def _budget_refusal(user_id: str, minutes: float | None, now: float,
                    rows: list[dict[str, Any]] | None = None,
                    counted: access.BudgetScope | None = None
                    ) -> UsageLimit | None:
    """UsageLimit when the provider spend that counts against the
    account's budgets (an allowance of `minutes`) has reached one of
    them or one of their ceilings (_limits), else None. What counts: the
    spend of every account in its budget scope (access.budget_scope —
    the accounts of one beta grant share one budget) within each window:
    a budget's never reaches back into an earlier grant month than its
    bound allows (new minutes, a new budget: BudgetScope.day_from /
    month_from), a ceiling's is the plain rolling 24 h or 30 days. Over
    several: the one that frees last — the answer is when every window
    is under again (until then nothing may start anyway); its scope,
    its sum and its limit (`budget_usd`). Reads the scope and the ledger
    unless given (`counted`; `rows`: the scope's bookings of the last
    30 days); a read that fails raises."""
    limits = _limits(minutes, access.paid_minutes(user_id)
                     if minutes else 0.0)
    if not limits:
        return None
    if counted is None:
        counted = access.budget_scope(user_id, now)
    if rows is None:
        rows = store.spend_rows(now - max(lim[1] for lim in limits),
                                owner_ids=counted.accounts)
    bounds = _bounds(counted)
    jumps = counted.renewals(now, now + MONTH_S)
    over: list[tuple[float, str, float, float]] = []
    for scope, span, limit, bounded in limits:
        bound = bounds[scope] if bounded else None
        at = _free_at(rows, now, span, limit, bound,
                      jumps if bounded else [])
        if at is not None:
            over.append((at, scope, _total(rows, _window_start(
                now, span, bound)), limit))
    if not over:
        return None
    at, scope, usd, limit = max(over, key=lambda o: o[0])
    return UsageLimit(scope, at, max(0.0, at - now), usd=usd,
                      budget_usd=limit)


def _is_owner(user: User) -> bool:
    """access.is_owner (the identity may be looked up), or — when that
    fails — the cached identity's answer: the owner must not meet a
    budget or the breaker because a lookup broke."""
    try:
        return bool(access.is_owner(user))
    except Exception as e:
        print(f"[guard] the owner check failed ({type(e).__name__}): the "
              "cached identity decides", flush=True)
    try:
        return bool(access.is_owner_id(user.id))
    except Exception:
        return False


def _refusal(user: User | None, *, export: bool,
             now: float | None = None) -> UsageLimit | BreakerOpen | None:
    """What check() raises for `user`, or None. Never raises."""
    if user is None:
        return None                 # anonymous: backend/main.py's daily cap
    now = time.time() if now is None else float(now)
    if not user.is_service:
        if _is_owner(user):
            return None
        try:
            limit = _budget_refusal(user.id,
                                    access.allowance_minutes(user.id), now)
        except Exception as e:
            print(f"[guard] an account's budget could not be checked "
                  f"({type(e).__name__}): not refused", flush=True)
            limit = None
        if limit is not None:
            return limit
    return _breaker_refusal(export)


def check(user: User | None, *, action: str, export: bool,
          now: float | None = None) -> None:
    """Raises UsageLimit when the account is at a budget or a ceiling
    (the rolling 24 h or 30 days), BreakerOpen when the breaker holds
    this work back (`export`: an export or a span re-transcription, from
    twice its level). The owner passes; the service user meets the
    breaker only; nobody without a sign-in (`user` None) is asked here.
    A failed read refuses nobody. Blocking (the ledger, the accounts
    database). `action` names the work ("upload", "render", "span") for
    shadow()."""
    refusal = _refusal(user, export=export, now=now)
    if refusal is not None:
        if user is not None:
            _tell_owner(user.id, refusal.scope if isinstance(
                refusal, UsageLimit) else "breaker")
        raise refusal


def _tell_owner(user_id: str, why: str) -> None:
    """A customer with a plan was stopped: on the owner's list, once a day.
    Never in the way of the answer."""
    try:
        if (user_id == SERVICE_USER.id or not billing.enabled()
                or not access.paid_minutes(user_id)):
            return
        contract = contracts.contract_of(user_id)
        contracts.case_add(
            "guard_stopped",
            key=f"{user_id}:{contract_math.day_of(time.time())}",
            user_id=user_id, numbers={"why": why},
            order_id=(contract or {}).get("order_id"),
            subscription_id=(contract or {}).get("subscription_id"))
    except Exception as e:
        print(f"[guard] a stopped customer could not be listed "
              f"({type(e).__name__})", flush=True)


# ── shadow ───────────────────────────────────────────────────────────

# At most this many guard_shadow events a minute per process: a client
# retrying in a loop must not flood job_events.
_SHADOW_EVENTS = RateLimit(120, 60.0)


def _who(user: User | None) -> str:
    """The caller as GET /admin/capacity's upload_refused rows name it
    (backend/main.py _who: a keyed hash, never the id) — main is loaded
    whenever it asks this module; "?" otherwise."""
    who = getattr(sys.modules.get("backend.main"), "_who", None)
    if not callable(who):
        return "?"
    try:
        return str(who(user))
    except Exception:
        return "?"


def _usd(value: float | None) -> float | None:
    return None if value is None else round(float(value), 4)


def shadow(user: User | None, *, action: str, export: bool,
           now: float | None = None) -> None:
    """check() without refusing: what it would refuse is recorded as one
    guard_shadow job event — action, export, scope ("day", "month" or
    "breaker"), the sum and the limit it reached, the caller's `who`
    hash: codes and numbers only. Never raises."""
    try:
        refusal = _refusal(user, export=export, now=now)
        if refusal is None or not _SHADOW_EVENTS.allow("all"):
            return
        data: dict[str, Any] = {"action": str(action)[:32],
                                "export": bool(export), "who": _who(user),
                                "test": False}
        if isinstance(refusal, UsageLimit):
            data.update(scope=refusal.scope, usd=_usd(refusal.usd),
                        limit_usd=_usd(refusal.budget_usd),
                        resets_in_s=round(refusal.retry_after_s))
        else:
            data.update(scope="breaker", state=refusal.state,
                        usd=_usd(refusal.usd),
                        limit_usd=_usd(refusal.level_usd))
        store.record_event("guard_shadow", None, data)
    except Exception as e:
        print(f"[guard] shadow check failed: {type(e).__name__}", flush=True)


# ── the quiet check ──────────────────────────────────────────────────


def allows(owner_id: str | None, action: str,
           now: float | None = None) -> bool:
    """The quiet check of paid work nobody asked for (the speculative
    render of a job of `owner_id`): False when check() would refuse it
    now — the owner's job always passes, the service user's meets the
    breaker only — and for an account nothing grants paid work (no
    allowance); also False when a read fails (a guess is not worth the
    risk). From the cached identity only (a background path: no
    network). Never raises, records nothing."""
    try:
        export = action in _EXPORT_ACTIONS
        if owner_id is not None and owner_id != SERVICE_USER.id:
            if access.is_owner_id(owner_id):
                return True
            minutes = access.allowance_minutes(owner_id)
            if minutes is not None and minutes <= 0:
                return False
            moment = time.time() if now is None else float(now)
            if _budget_refusal(owner_id, minutes, moment) is not None:
                return False
        return _breaker_refusal(export) is None
    except Exception:
        return False


# ── the breaker ──────────────────────────────────────────────────────

_BREAKER_TTL_S = 60.0
_BREAKER_LOCK = threading.Lock()
# at: when it was last read (monotonic); usd: the sum then (None: never
# read); error: that read failed; state: what this process last saw,
# for the one log line per change; until: full_until while something is
# held back.
_BREAKER: dict[str, Any] = {"at": float("-inf"), "usd": None,
                            "error": False, "state": "open",
                            "until": (None, None)}

_FLIPS = {
    "uploads": "BREAKER: new uploads refused (503 beta_full_today), "
               "exports go on up to twice its level",
    "all": "BREAKER AT TWICE ITS LEVEL: new uploads and exports refused "
           "(503 beta_full_today)",
    "open": "breaker: nothing held back any more, uploads and exports "
            "accepted",
}


def _breaker_state_for(usd: float | None) -> str:
    level = breaker_level_usd()
    if usd is None or level <= 0 or not _reached(usd, level):
        return "open"
    return "all" if _reached(usd, 2 * level) else "uploads"


def _flip(state: str, usd: float | None) -> None:
    """One line when the breaker's state as this process sees it
    changes: ERROR (Sentry) with the guard on, a plain line otherwise
    (nobody is refused then). Numbers and the variable's name only."""
    line = (f"[guard] {_FLIPS[state]}: {usd or 0:.2f} USD of provider "
            "spend in the last 24 h (the owner's and the cost tests' left "
            f"out), level {breaker_level_usd():g} USD per day "
            "(CLEO_BREAKER_USD_PER_DAY)")
    now_mode = mode()
    if now_mode == "on":
        print(line, flush=True)
        logging.getLogger("backend.guard").error(line)
    else:
        print(f"[guard] ({now_mode}: nobody is refused) "
              f"{line[len('[guard] '):]}", flush=True)


def _breaker_usd() -> float | None:
    """The breaker's sum — the provider spend of the last 24 h without
    the owner's and the cost tests' — read at most _BREAKER_TTL_S ago
    (None: not read yet, or never readable)."""
    with _BREAKER_LOCK:
        if time.monotonic() - _BREAKER["at"] < _BREAKER_TTL_S:
            return _BREAKER["usd"]
        _BREAKER["at"] = time.monotonic()
        try:
            _BREAKER["usd"] = store.spend_sum(
                time.time() - DAY_S, exclude_owner_ids=access.owner_ids())
            _BREAKER["error"] = False
        except Exception as e:
            _BREAKER["error"] = True
            print(f"[guard] reading the spend ledger for the breaker failed "
                  f"({type(e).__name__}): the last sum stays", flush=True)
        usd = _BREAKER["usd"]
        state, before = _breaker_state_for(usd), _BREAKER["state"]
        _BREAKER["state"] = state
        _BREAKER["until"] = (_breaker_until() if state != "open"
                             else (None, None))
    if state != before:
        _flip(state, usd)
    return usd


def _breaker_until() -> tuple[float | None, float | None]:
    """full_until of the breaker's sum; only the refusal's words need it,
    so a read that fails changes nothing else."""
    now = time.time()
    try:
        owners = set(access.owner_ids())
        return full_until(
            ((float(r["at"]), float(r["usd_providers"] or 0.0))
             for r in store.spend_rows(now - DAY_S)
             if r.get("owner_id") not in owners), now, breaker_level_usd())
    except Exception as e:
        print(f"[guard] until when the breaker holds is not known "
              f"({type(e).__name__})", flush=True)
        return None, None


def _breaker_refusal(export: bool) -> BreakerOpen | None:
    usd = _breaker_usd()
    state = _breaker_state_for(usd)
    if state == "all" or (state == "uploads" and not export):
        level = breaker_level_usd()
        return BreakerOpen(state, usd=usd,
                           level_usd=2 * level if export else level,
                           resets_at=_BREAKER["until"][export])
    return None


def breaker_state() -> str:
    """The breaker as this process sees it: "open" (nothing held back),
    "uploads" (new uploads refused) or "all" (exports and span too).
    GET /status spend_cap with the guard on. What the sum says, whatever
    the mode (only with the guard on does it refuse anybody)."""
    return _breaker_state_for(_breaker_usd())


def status_usd(now: float | None = None) -> float | None:
    """GET /status spend_high's sum with the guard on: the provider spend
    of the last 24 h, the owner's included, the cost tests' not. Raises
    when the ledger can't be read — now, or at the breaker's last read
    (GET /status then answers status_error: the guard can't see)."""
    _breaker_usd()                  # the breaker's own read, when due
    if _BREAKER["error"]:
        raise LedgerUnreadable("the breaker's read of the spend ledger "
                               "failed")
    now = time.time() if now is None else float(now)
    return store.spend_sum(now - DAY_S)


# ── the owner's numbers (backend/admin_api.py) ───────────────────────


def _pct(usd: float, budget: float | None) -> float | None:
    return None if not budget else round(100.0 * usd / budget, 1)


def user_spend(user_id: str, now: float | None = None, *,
               rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """One account's spend for the admin rows (§5.9 users[].usd and
    .budget): its own provider USD of the rolling 24 h, 7 and 30 days
    (cost tests left out), its budgets (None: no such limit), how much
    of them is used (percent of B1 / B30 in their bounded windows, 100 =
    at the budget: what counts against them, the spend of the whole
    budget scope — the accounts of one beta grant share one budget)
    and, while the guard refuses it — at a budget or a ceiling — until
    when (`limited_until`, Unix seconds). `unlimited`: the owner or the
    service user. `rows`: bookings of the last 30 days when the caller
    has them already (one query for a page of accounts; the scope's
    are picked); else read here. Reads raise."""
    now = time.time() if now is None else float(now)
    minutes = access.allowance_minutes(user_id)
    day, month = budgets(minutes, access.paid_minutes(user_id)
                         if minutes else 0.0)
    counted = (access.budget_scope(user_id, now)
               if day is not None or month is not None
               else access.BudgetScope((user_id,)))
    if rows is None:
        rows = store.spend_rows(now - MONTH_S, owner_ids=counted.accounts)
    else:
        rows = [r for r in rows if r.get("owner_id") in counted.accounts
                and not r.get("test")]
    own = [r for r in rows if r.get("owner_id") == user_id]
    limit = _budget_refusal(user_id, minutes, now, rows=rows,
                            counted=counted)
    bounds = _bounds(counted)
    return {"usd_24h": _usd(_total(own, now - DAY_S)),
            "usd_7d": _usd(_total(own, now - WEEK_S)),
            "usd_30d": _usd(_total(own, now - MONTH_S)),
            "day_budget_usd": _usd(day), "month_budget_usd": _usd(month),
            "day_pct": _pct(_total(rows, _window_start(
                now, DAY_S, bounds["day"])), day),
            "month_pct": _pct(_total(rows, _window_start(
                now, MONTH_S, bounds["month"])), month),
            "limited_until": limit.resets_at if limit is not None else None,
            "unlimited": minutes is None, "allowance_minutes": minutes}


def snapshot(now: float | None = None) -> dict[str, Any]:
    """The admin overview's guard block (§5.9): the mode; the breaker
    {state (what its sum says now), usd_24h (its sum), level_usd (None:
    off), enforced (the guard on)}; the accounts at half a budget or of
    a ceiling or more (users_over_half, those at one included) and at
    one (users_at_limit: those the guard refuses) — the owner and the
    service user have none; the guard_shadow events of the last 24 h and
    how many callers they name.
    Read now, not from the breaker's cache. A part that can't be read is
    None (printed, never raised). The accounts' tables are read once for
    all accounts (accounts.preloaded)."""
    now = time.time() if now is None else float(now)
    with accounts.preloaded(now):
        return _snapshot(now)


def _snapshot(now: float) -> dict[str, Any]:
    level = breaker_level_usd()
    out: dict[str, Any] = {
        "mode": mode(),
        "breaker": {"state": None, "usd_24h": None,
                    "level_usd": level if level > 0 else None,
                    "enforced": mode() == "on"},
        "users_over_half": None, "users_at_limit": None,
        "shadow_refusals_24h": None, "shadow_accounts_24h": None}
    try:
        usd = store.spend_sum(now - DAY_S,
                              exclude_owner_ids=access.owner_ids())
        out["breaker"].update(state=_breaker_state_for(usd), usd_24h=_usd(usd))
    except Exception as e:
        print(f"[guard] snapshot: the breaker's sum failed "
              f"({type(e).__name__})", flush=True)
    try:
        by_owner: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in store.spend_rows(now - MONTH_S):
            if row["owner_id"] and row["owner_id"] != SERVICE_USER.id:
                by_owner[row["owner_id"]].append(row)
        # The accounts with spend, and those sharing a budget with one
        # of them (one beta grant): refused alike, spent or not.
        scopes: dict[str, access.BudgetScope] = {}
        for owner_id in list(by_owner):
            scopes[owner_id] = access.budget_scope(owner_id, now)
        accounts_ = set(by_owner).union(
            *(s.accounts for s in scopes.values()))
        half = full = 0
        for owner_id in sorted(accounts_):
            if accounts.is_stand_in(owner_id):
                continue
            limits = _limits(access.allowance_minutes(owner_id),
                             access.paid_minutes(owner_id))
            if not limits:
                continue
            counted = scopes.get(owner_id) or access.budget_scope(
                owner_id, now)
            rows = [r for a in counted.accounts for r in by_owner.get(a, ())]
            bounds = _bounds(counted)
            sums = [(_total(rows, _window_start(
                now, span, bounds[scope] if bounded else None)), limit)
                for scope, span, limit, bounded in limits]
            if any(_reached(usd, limit / 2) for usd, limit in sums):
                half += 1
            if any(_reached(usd, limit) for usd, limit in sums):
                full += 1
        out.update(users_over_half=half, users_at_limit=full)
    except Exception as e:
        print(f"[guard] snapshot: the accounts' sums failed "
              f"({type(e).__name__})", flush=True)
    try:
        events = [e for e in store.events(now - DAY_S, kinds=("guard_shadow",))
                  if not (e.get("data") or {}).get("test")]
        out.update(shadow_refusals_24h=len(events),
                   shadow_accounts_24h=len({(e.get("data") or {}).get("who")
                                            for e in events}))
    except Exception as e:
        print(f"[guard] snapshot: the shadow events failed "
              f"({type(e).__name__})", flush=True)
    return out


def _reset_for_tests() -> None:
    """What this process remembers (conftest clean_state)."""
    with _BREAKER_LOCK:
        _BREAKER.update(at=float("-inf"), usd=None, error=False,
                        state="open", until=(None, None))
    with _SHADOW_EVENTS._lock:
        _SHADOW_EVENTS._events.clear()
