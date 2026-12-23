"""What has to be set at Stripe for the contracts to be true, kept that way
through the API instead of by hand (CHANGE; design 7.6).

The customer portal: customers see their invoices, change their card and
can cancel there; they can't change the plan (that is an order, on our
page) nor the billing address (countries where Link takes no tax over are
only kept out at the purchase).

Relied on (docs.stripe.com/api/customer_portal/configurations): GET with
is_default and active finds the configuration sessions use without naming
one; POST …/{id} changes only the features it names; allowed_updates is
the whole list, and an empty one means that nothing can be changed.
The key needs "Customer portal configuration: write".
"""
from __future__ import annotations

import logging
import time
import urllib.parse
from typing import Any

from backend import accounts, billing, contracts, orders

EVERY_S = 3600.0
_PATH = "/v1/billing_portal/configurations"
# When this process last looked (0: not since it started).
_looked = 0.0

# What the portal has to be, feature by feature. "cancel" stays on: a
# cancellation there counts as one made with us (contracts.follow_tx).
_FEATURES: dict[str, dict[str, Any]] = {
    "subscription_update": {"enabled": False},
    "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
    "payment_method_update": {"enabled": True},
    "invoice_history": {"enabled": True},
}


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py), once an hour and after a start:
    is the portal's configuration (STRIPE_PORTAL_CONFIGURATION, else the
    default one) as it must be? Written only when it differs. A key
    without the right to: one ERROR line and the case portal_open. And is
    every price that is on sale still one we may sell
    (billing.price_problem)? How many things were put right or listed."""
    global _looked
    if 0 <= now - _looked < EVERY_S or time.monotonic() >= until:
        return 0
    done = 0
    try:
        done += _portal()
    except billing.BillingProviderError as e:
        if e.outage:
            raise              # next minute again
        _error(f"the customer portal couldn't be set: Stripe {e.status}")
        done += contracts.case_add("portal_open", key=_day(now), now=now)
    _looked = now
    return done + _prices(now)


def _portal() -> int:
    conf = _configuration()
    if conf is None:
        # Nobody has opened the portal's settings in the Dashboard yet:
        # then there is no default one, and no portal works at all.
        _error("the customer portal has no configuration: save it once in "
               "the Stripe Dashboard")
        return int(contracts.case_add("portal_open", key="none"))
    change = _differences(conf.get("features") or {})
    if not change:
        return 0
    billing._stripe_request(
        "POST", f"{_PATH}/{urllib.parse.quote(str(conf['id']), safe='')}",
        {"features": change})
    print(f"[contracts] customer portal set: {', '.join(sorted(change))}",
          flush=True)
    return 1


def _configuration() -> dict[str, Any] | None:
    named = billing._env("STRIPE_PORTAL_CONFIGURATION")
    if named:
        return billing._stripe_request(
            "GET", f"{_PATH}/{urllib.parse.quote(named, safe='')}")
    got = billing._stripe_request("GET", _PATH, {
        "is_default": True, "active": True, "limit": 1})
    return next((c for c in got.get("data") or [] if isinstance(c, dict)),
                None)


def _differences(has: dict[str, Any]) -> dict[str, Any]:
    """The features to write: those that aren't as they must be."""
    out: dict[str, Any] = {}
    for name, wanted in _FEATURES.items():
        is_ = has.get(name) or {}
        if any(is_.get(k) != v for k, v in wanted.items()):
            out[name] = wanted
    customer = has.get("customer_update") or {}
    allowed = [str(v) for v in customer.get("allowed_updates") or []]
    if customer.get("enabled") and "address" in allowed:
        rest = [v for v in allowed if v != "address"]
        out["customer_update"] = ({"enabled": True, "allowed_updates": rest}
                                  if rest else {"enabled": False})
    return out


def _prices(now: float) -> int:
    """A price that turned wrong while plans are on sale (changed in the
    settings, or its tax_behavior was never "inclusive"): selling it has
    stopped by itself (orders.refuse_sale); the owner has to know."""
    if orders.sale_problem() is not None:
        return 0
    done = 0
    for plan, price_id in billing.prices().items():
        problem = billing.price_problem(plan)
        if problem is None or problem == "price_unknown":
            continue           # Stripe just didn't say
        _error(f"{plan} can't be sold: {problem}")
        done += contracts.case_add("price_wrong", key=f"{price_id}:{problem}",
                                   numbers={"plan": plan, "problem": problem},
                                   now=now)
    return done


def _day(now: float) -> str:
    """One case a day while it stays wrong, however often we look."""
    return accounts.iso(now)[:10]


def _error(line: str) -> None:
    print(f"[contracts] {line}", flush=True)
    logging.getLogger("backend.contracts").error(f"[contracts] {line}")


def _reset_for_tests() -> None:
    global _looked
    _looked = 0.0
