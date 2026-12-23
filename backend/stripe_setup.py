"""What has to be set at Stripe for the contracts to be true, set and kept
that way through the API instead of by hand (CHANGE; design 7.6).

install: with nothing but STRIPE_SECRET_KEY the server makes the rest
itself, once for each key: three products with their monthly prices
(accounts.PLAN_CENTS, VAT included), the webhook with all events, the
customer portal. Then it asks for one payment page and throws it away
again: what only a person can switch on in the Dashboard (Managed
Payments, the address of the terms, the account itself) shows there and
nowhere else. Until all of it works nothing is sold (orders.sale_problem,
"stripe"), and the owner's dashboard says in plain words what is missing.
Everything is looked up before it is made, and made with a key that two
processes (a deploy) or a second try share, so it may run again at any
time. STRIPE_PRICE_… and STRIPE_WEBHOOK_SECRET in the environment win:
what they name isn't made.

run_due: the customer portal once an hour. Customers see their invoices,
change their card and can cancel there; they can't change the plan (that
is an order, on our page) nor the billing address (countries where Link
takes no tax over are only kept out at the purchase).

Relied on: docs.stripe.com/api/products/create (an id of our own),
api/prices/list (only active ones unless asked), api/webhook_endpoints/
create (the secret is in that answer only; its API version can't be
changed later), api/customer_portal/configurations: GET with is_default
and active finds the configuration sessions use without naming one;
POST …/{id} changes only the features it names; allowed_updates is the
whole list, and an empty one means that nothing can be changed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
import urllib.parse
from typing import Any

from backend import accounts, auth, billing, contracts, orders, stripe_store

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

# ── a new key ────────────────────────────────────────────────────────

# "AI as a service, cloud based, personal use": Managed Payments sells
# only what has one of its tax codes.
TAX_CODE = "txcd_10105001"
_MADE_BY = "cleocuts-server"
# After a no of Stripe's it takes a person, who shouldn't wait long
# afterwards; one try is a handful of calls.
_AGAIN_S = 300.0
# A payment page can be paid for 30 minutes at least; the one that only
# tries is closed at once.
_TRY_S = 45 * 60.0


def wanted() -> bool:
    """Does the server set up Stripe itself? With a secret key, sign-in and
    a database that stays, where the environment doesn't name both prices
    and webhook. In production only, or where CLEO_API_URL says who we
    are: another machine with the same key would take the webhook away from
    the real one."""
    return (billing._env("STRIPE_SECRET_KEY").startswith(("sk_", "rk_"))
            and auth.auth_enabled() and accounts.db_is_persistent()
            and bool(auth.production() or billing._env("CLEO_API_URL"))
            and (_makes_prices() or _makes_webhook()))


def _makes_prices() -> bool:
    return not any(billing._env(f"STRIPE_PRICE_{plan.upper()}")
                   for plan in accounts.PLAN_ORDER)


def _makes_webhook() -> bool:
    return not billing._env("STRIPE_WEBHOOK_SECRET")


def problem() -> str | None:
    """Why the payment page can't work yet, None once it was seen to with
    this key: setting_up (being done), key (401), rights (403), managed
    (Managed Payments isn't on), terms (the address of our terms is
    missing), account (Stripe hasn't activated it), page (Stripe refuses
    the page for another reason), else the step that failed: prices,
    webhook. What a later deploy wants changed doesn't stop a sale that
    runs."""
    row = stripe_store.read()
    if row.get("works") or not wanted():
        return None
    return row.get("problem") or "setting_up"


def _goal() -> str:
    """A digest of all that has to be there: after a deploy that changes any
    of it, install runs again."""
    return hashlib.sha256(json.dumps(
        [accounts.PLAN_CENTS, TAX_CODE, sorted(billing.EVENTS),
         billing.STRIPE_API_VERSION, billing.webhook_url(),
         _makes_prices(), _makes_webhook()],
        sort_keys=True).encode()).hexdigest()[:16]


def install_due(now: float) -> bool:
    """The minute loop, first of all: what the key still lacks at Stripe.
    True when that is done now. A no is kept as the row's `problem` and
    asked again a few minutes later; while Stripe is out, next minute."""
    if not wanted():
        return False
    goal, row = _goal(), stripe_store.read(fresh=True)
    if row.get("goal") == goal or (
            row.get("problem") and 0 <= now - row.get("tried", 0) < _AGAIN_S):
        return False
    step = "prices"
    try:
        if _makes_prices():
            stripe_store.write(prices={
                plan: _price_ids(plan, accounts.PLAN_CENTS[plan])
                for plan in accounts.PLAN_ORDER})
        step = "webhook"
        if _makes_webhook():
            _webhook()
        step = "page"
        _try_payment_page(now)
    except billing.BillingProviderError as e:
        if e.outage:
            print(f"[billing] setting up Stripe: no answer ({e.status}), "
                  "again in a minute", flush=True)
            return False
        why = _why(step, e)
        if why != row.get("problem"):
            _error(f"Stripe isn't set up yet: {why} (Stripe {e.status})")
        stripe_store.write(problem=why, tried=now,
                           attempt=row.get("attempt", 0) + 1)
        return False
    stripe_store.write(goal=goal, works=True, problem=None, tried=None)
    print("[billing] Stripe is set up: "
          f"{len(billing.prices())} plans, the webhook, a payment page "
          f"(test_mode={accounts.test_mode()})", flush=True)
    return True


def _make(path: str, params: dict[str, Any], *what: Any) -> dict[str, Any]:
    """Make something at Stripe. The Idempotency-Key names what is made and
    what was there before: whoever makes the same now, or again because the
    answer got lost, gets the same object, a webhook's secret included. An
    answer that was a no counts up (Stripe repeats those, too)."""
    digest = hashlib.sha256(json.dumps(
        [path, params, *what], sort_keys=True).encode()).hexdigest()[:24]
    attempt = stripe_store.read().get("attempt", 0) + 1
    return billing._stripe_request("POST", path, params,
                                   key=billing.request_key("setup", digest,
                                                           attempt))


def _why(step: str, e: billing.BillingProviderError) -> str:
    """One word for the owner's dashboard (problem). Stripe's sentence stays
    here: it can quote what we sent."""
    if e.status in (401, 403):
        return "key" if e.status == 401 else "rights"
    said = e.detail.lower()
    if step == "page":
        if "terms_of_service" in said or "terms of service" in said:
            return "terms"
        if "managed_payments" in said or "managed payments" in said:
            return "managed"
        if "activate" in said:
            return "account"
    return step


def _price_ids(plan: str, cents: int) -> list[str]:
    """All prices of our product for `plan`, first the one that costs
    `cents` a month, VAT included: made when there is none."""
    product = _product(plan)
    has = [p for active in (True, False) for p in _list(
        "/v1/prices", product=product, active=active)]
    sold = next((p for p in has if _fits(p, cents)), None)
    if sold is None:
        sold = _make("/v1/prices", {
            "product": product, "currency": "eur", "unit_amount": cents,
            "recurring": {"interval": "month"}, "tax_behavior": "inclusive",
            "metadata": {"plan": plan, "made_by": _MADE_BY}},
            sorted(str(p["id"]) for p in has))
    return [str(sold["id"])] + [str(p["id"]) for p in has
                                if p["id"] != sold["id"]]


def _fits(price: dict[str, Any], cents: int) -> bool:
    every = price.get("recurring") or {}
    return (bool(price.get("active")) and price.get("unit_amount") == cents
            and price.get("currency") == "eur"
            and price.get("tax_behavior") == "inclusive"
            and (every.get("interval"), every.get("interval_count") or 1)
            == ("month", 1))


def _product(plan: str) -> str:
    """The product of `plan`, by an id of ours; made when it isn't there."""
    product = f"cleocuts_{plan}"
    path = f"/v1/products/{product}"
    try:
        has = billing._stripe_request("GET", path)
    except billing.BillingProviderError as e:
        if e.status != 404:
            raise
        _make("/v1/products", {
            "id": product, "name": f"CleoCuts {billing.PLAN_NAMES[plan]}",
            "tax_code": TAX_CODE,
            "metadata": {"plan": plan, "made_by": _MADE_BY}})
        return product
    change = {k: v for k, v in (("active", True), ("tax_code", TAX_CODE))
              if _id(has.get(k)) != v}
    if change:
        billing._stripe_request("POST", path, change)
    return product


def _webhook() -> None:
    """The webhook of ours whose secret we have, with all events. Without
    one a new one, and the ones we made before go: only the answer that
    makes a webhook has its secret."""
    row, url = stripe_store.read(), billing.webhook_url()
    has = [e for e in _list("/v1/webhook_endpoints") if e.get("url") == url]
    ours = next((e for e in has if e["id"] == row.get("webhook")
                 and stripe_store.webhook_secret()
                 and e.get("api_version") == billing.STRIPE_API_VERSION),
                None)
    if ours is not None:
        change: dict[str, Any] = {}
        if set(ours.get("enabled_events") or []) != billing.EVENTS:
            change["enabled_events"] = sorted(billing.EVENTS)
        if ours.get("status") == "disabled":
            change["disabled"] = False
        if change:
            billing._stripe_request("POST", _endpoint(ours["id"]), change)
        return
    new = _make("/v1/webhook_endpoints", {
        "url": url, "enabled_events": sorted(billing.EVENTS),
        "api_version": billing.STRIPE_API_VERSION,
        "metadata": {"made_by": _MADE_BY}}, stripe_store._name(),
        row.get("webhook"))
    stripe_store.write(webhook=str(new["id"]),
                       webhook_secret=stripe_store.seal(str(new["secret"])))
    for old in has:
        if (old["id"] != new["id"]
                and (old.get("metadata") or {}).get("made_by") == _MADE_BY):
            billing._stripe_request("DELETE", _endpoint(old["id"]))


def _endpoint(webhook_id: Any) -> str:
    return ("/v1/webhook_endpoints/"
            + urllib.parse.quote(str(webhook_id), safe=""))


def _try_payment_page(now: float) -> None:
    """Does Stripe make the page an order leads to? It names nobody, and
    what comes of it finds no order (orders.on_event)."""
    plan = next(iter(billing.prices()))
    page = billing._stripe_request(
        "POST", "/v1/checkout/sessions", billing.payment_page(
            plan, billing.prices()[plan], accounts.PLAN_CENTS[plan],
            now + _TRY_S))
    try:
        billing._stripe_request("POST", "/v1/checkout/sessions/" + (
            urllib.parse.quote(str(page["id"]), safe="") + "/expire"))
    except billing.BillingProviderError as e:
        # It ends by itself in 45 minutes, and nobody knows its address.
        print(f"[billing] a page we only tried stays open: Stripe {e.status}",
              flush=True)


def _list(path: str, **which: Any) -> list[dict[str, Any]]:
    got = billing._stripe_request("GET", path, {**which, "limit": 100})
    return [x for x in got.get("data") or [] if isinstance(x, dict)]


def _id(value: Any) -> Any:
    """A tax code comes as its id, or as the object when expanded."""
    return value.get("id") if isinstance(value, dict) else value


# ── every hour ───────────────────────────────────────────────────────


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py), once an hour and after a start:
    is the portal's configuration (_configuration) as it must be? Written
    only when it differs. A key without the right to: one ERROR line and
    the case portal_open. And is every price that is on sale still one we
    may sell (billing.price_problem)? How many things were put right or
    listed."""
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
        app = billing._app_url()
        conf = billing._stripe_request("POST", _PATH, {
            "features": {**_FEATURES, "customer_update": {"enabled": False}},
            "business_profile": {"privacy_policy_url": f"{app}/privacy",
                                 "terms_of_service_url": f"{app}/terms"},
            "default_return_url": f"{app}/app/account",
            "metadata": {"made_by": _MADE_BY}})
        stripe_store.write(portal=str(conf["id"]))
        print("[contracts] customer portal made", flush=True)
        return 1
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
    """What portal sessions use: STRIPE_PORTAL_CONFIGURATION, the one we
    made, else Stripe's default one."""
    named = billing._env("STRIPE_PORTAL_CONFIGURATION")
    ours = named or stripe_store.read().get("portal")
    if ours:
        try:
            return billing._stripe_request(
                "GET", f"{_PATH}/{urllib.parse.quote(ours, safe='')}")
        except billing.BillingProviderError as e:
            if named or e.status != 404:
                raise
            stripe_store.write(portal=None)
    return next(iter(_list(_PATH, is_default=True, active=True)), None)


def _differences(has: dict[str, Any]) -> dict[str, Any]:
    """The features to write: those that aren't as they must be."""
    out: dict[str, Any] = {}
    for name, wanted_ in _FEATURES.items():
        is_ = has.get(name) or {}
        if any(is_.get(k) != v for k, v in wanted_.items()):
            out[name] = wanted_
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
        wrong = billing.price_problem(plan)
        if wrong is None or wrong == "price_unknown":
            continue           # Stripe just didn't say
        _error(f"{plan} can't be sold: {wrong}")
        done += contracts.case_add("price_wrong", key=f"{price_id}:{wrong}",
                                   numbers={"plan": plan, "why": wrong},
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
