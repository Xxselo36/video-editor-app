"""The per-account cost guard and the global breaker (phase 2, backend
plan §5.7, decisions D6-D8): instead of the old daily spend cap
(backend/main.py _check_spend_cap) for signed-in callers.

backend/main.py asks this module where paid work starts (_cost_gate:
multipart init, presign, POST /jobs, POST /render, transcribe-span; the
speculative render quietly, _spec_allowed) and for GET /status. This
version is the seam (WP0b): the guard is off (mode() is always "off";
CLEO_COST_GUARD is not read yet), so the old cap holds for every caller
as before. The budgets, the breaker and the shadow events (WP2) fill in
the bodies behind the same interface:

  mode()                            "off" | "shadow" | "on"
  check(user, *, action, export)    raises UsageLimit / BreakerOpen
  shadow(user, *, action, export)   records guard_shadow events only
  allows(owner_id, action)          the quiet check (speculative render)
  breaker_state()                   "open" | "uploads" | "all"
  status_usd()                      GET /status spend_high's sum
  user_spend(user_id, now)          an account's spend and budgets
  snapshot(now)                     the admin overview's guard block
  UsageLimit, BreakerOpen

`action` as in backend/access.py ("upload", "render", "span",
"spec_render"); `export`: an export or a span re-transcription, which
the breaker holds back only from twice its level. The owner is never
refused; the service user meets the breaker only — by id in allows()
(auth.SERVICE_USER.id).
"""
from __future__ import annotations

from typing import Any


class UsageLimit(Exception):
    """An account's fair-use budget is used up (D6). backend/main.py
    answers 429 usage_limit with `scope`, `resets_at` and Retry-After.

    scope: "day" (the rolling 24 h) or "month" (the rolling 30 days);
    resets_at: Unix seconds, when the window's sum drops below the
    budget again; retry_after_s: the seconds until then."""

    def __init__(self, scope: str, resets_at: float,
                 retry_after_s: float) -> None:
        super().__init__("usage_limit")
        self.scope = scope
        self.resets_at = resets_at
        self.retry_after_s = retry_after_s


class BreakerOpen(Exception):
    """The global breaker holds this work back (D7): new uploads from its
    level, exports and span re-transcriptions from twice it.
    backend/main.py answers 503 beta_full_today, Retry-After 3600.
    `state`: "uploads" or "all" (breaker_state)."""

    def __init__(self, state: str = "uploads") -> None:
        super().__init__("beta_full_today")
        self.state = state


def mode() -> str:
    """The cost guard (CLEO_COST_GUARD): "off" (the old daily spend cap
    for everyone: today), "shadow" (the old cap, and what the guard
    would refuse recorded as guard_shadow events) or "on" (the guard and
    the breaker for signed-in callers; anonymous ones keep the old cap).
    Always "off" here: WP2 reads the switch."""
    return "off"


def check(user: Any, *, action: str, export: bool) -> None:
    """Raises UsageLimit when the account is over a budget (the rolling
    24 h or 30 days), BreakerOpen when the breaker holds `action` back.
    Off here: nothing to check."""
    return None


def shadow(user: Any, *, action: str, export: bool) -> None:
    """check() without refusing: what it would refuse is recorded (a
    guard_shadow event, numbers and codes only). Never raises. Off here."""
    return None


def allows(owner_id: str, action: str) -> bool:
    """The quiet check of paid work nobody asked for (the speculative
    render): False when check() would refuse it now. Never raises,
    records nothing. Off here: always True."""
    return True


def breaker_state() -> str:
    """The breaker as this process sees it: "open" (nothing held back),
    "uploads" (new uploads refused) or "all" (exports and span too).
    GET /status spend_cap with the guard on. Off here: "open"."""
    return "open"


def status_usd() -> float | None:
    """GET /status spend_high's sum with the guard on: the provider spend
    of the last 24 h, the owner's included, the cost tests' not. None:
    not known (off here)."""
    return None


def user_spend(user_id: str, now: float) -> dict[str, Any]:
    """One account's spend for the admin rows (§5.9 users[].usd and
    .budget): the provider USD of the rolling 24 h, 7 and 30 days, its
    budgets and how much of them is used. Nothing measured here (None)."""
    return {"usd_24h": None, "usd_7d": None, "usd_30d": None,
            "day_budget_usd": None, "month_budget_usd": None,
            "day_pct": None, "month_pct": None}


def snapshot(now: float) -> dict[str, Any]:
    """The admin overview's guard block (§5.9): the breaker {state,
    usd_24h, level_usd}, the accounts over half / at a budget, the
    shadow refusals of the last 24 h. Nothing measured here (None)."""
    return {"mode": mode(),
            "breaker": {"state": breaker_state(), "usd_24h": None,
                        "level_usd": None},
            "users_over_half": None, "users_at_limit": None,
            "shadow_refusals_24h": None}
