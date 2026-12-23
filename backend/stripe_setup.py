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

While customers have contracts a new key is first asked for one of them
(_ours). Until it knows one, Stripe counts as silent for everything else
(strange): another account would answer 404 to every contract, which reads
as "over already". Cancelling and withdrawing go on all the time
(billing.status): what they need of Stripe waits.

run_due: once an hour what can go wrong later without a sound. The
webhook: gone, switched off by Stripe after days of errors, or taken over;
what it may have missed is asked for (billing.catch_up). The customer
portal: customers see their invoices, change their card and can cancel
there; they can't change the plan (that is an order, on our page) nor the
billing address (countries where Link takes no tax over are only kept out
at the purchase). And when Stripe refuses the payment page of an order
(look_again), install looks at all of it again. The owner hears of
whatever stays wrong while the sale is on (the case stripe_broken).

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
    the real one. A copy of Railway's production environment has all its
    settings, CLEO_ENV too, so there Railway's own name for it decides."""
    return (billing._env("STRIPE_SECRET_KEY").startswith(("sk_", "rk_"))
            and auth.auth_enabled() and accounts.db_is_persistent()
            and bool(auth.production() or billing._env("CLEO_API_URL"))
            and billing._env("RAILWAY_ENVIRONMENT_NAME").lower() in (
                "", "production")
            and (_makes_prices() or _makes_webhook()))


def _makes_prices() -> bool:
    return not any(billing._env(f"STRIPE_PRICE_{plan.upper()}")
                   for plan in accounts.PLAN_ORDER)


def _makes_webhook() -> bool:
    return not billing._env("STRIPE_WEBHOOK_SECRET")


def problem() -> str | None:
    """Why nobody can pay now, None once the payment page was seen to with
    this key: setting_up (being done), key (401), other (none of our
    contracts is in its account), rights (403), managed (Managed Payments
    isn't on), terms (the address of our terms is missing), account (Stripe
    hasn't activated it), page (Stripe refuses the page for another
    reason), else the step that failed: prices, webhook. A sale that runs
    is only stopped by what keeps customers from paying (`stops`); the rest
    is the owner's to see (stripe_broken)."""
    if not wanted():
        return None
    row = stripe_store.read()
    if row.get("works") and not row.get("stops"):
        return None
    return row.get("problem") or "setting_up"


def strange() -> bool:
    """A key that nobody has seen to be our account's yet (_ours), or that
    Stripe refuses, while there are contracts: only this module asks Stripe
    with it (billing._stripe_request)."""
    if not wanted():
        return False
    row = stripe_store.read()
    return ((not row.get("ours") or row.get("problem") == "key")
            and billing.owed())


def look_again() -> None:
    """Something that worked was refused (the payment page of an order, the
    webhook, the key): the next minute goes through all of it again and says
    what is wrong, instead of one customer after the other finding out."""
    if wanted():
        stripe_store.write(goal=None)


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
    if row.get("problem"):
        if 0 <= now - row.get("tried", 0) < _AGAIN_S:
            return False
    elif row.get("goal") == goal:
        return False
    step = "account"
    try:
        if not row.get("ours"):
            _ours()
            stripe_store.write(ours=True)
        step = "prices"
        if _makes_prices():
            stripe_store.put_prices({
                plan: _price_ids(plan, accounts.PLAN_CENTS[plan])
                for plan in accounts.PLAN_ORDER})
        step = "webhook"
        if _makes_webhook():
            _webhook()
        step = "rights"
        _try_rights()
        step = "page"
        _try_payment_page(now)
    except billing.BillingProviderError as e:
        # 409: the same call of another process is still on its way.
        if e.outage or e.status == 409:
            print(f"[billing] setting up Stripe: no answer ({e.status}), "
                  "again in a minute", flush=True)
            if e.status >= 500:
                # Stripe keeps this answer with the Idempotency-Key, too.
                stripe_store.write(attempt=row.get("attempt", 0) + 1)
            return False
        _not_yet(_why(step, e), step, e.status, now)
        return False
    stripe_store.write(goal=goal, works=True, problem=None, stops=None,
                       tried=None, case=None)
    contracts.cases_settled("stripe_broken")
    print("[billing] Stripe is set up: "
          f"{len(billing.prices())} plans, the webhook, a payment page "
          f"(test_mode={accounts.test_mode()})", flush=True)
    return True


def _not_yet(why: str, step: str, status: int, now: float) -> None:
    """Stripe said no: kept for the dashboard. While the sale is on, or when
    a wrong key keeps our contracts from Stripe, the owner gets a case, and
    with it a mail; it settles itself."""
    row = stripe_store.read()
    # Without these nobody can pay, or not to us.
    stops = step in ("account", "page") or why == "key"
    case = row.get("case")
    if why != row.get("problem"):
        _error(f"Stripe isn't set up yet: {why} (Stripe {status})")
        contracts.cases_settled("stripe_broken")
        case = None
    case = case or f"{int(now)}:{why}"
    stripe_store.write(problem=why, stops=stops or None, tried=now, case=case,
                       attempt=row.get("attempt", 0) + 1)
    if why == "other" or not billing.testers_only():
        contracts.case_add("stripe_broken", key=case, now=now, numbers={
            "why": why, "stopped": problem() is not None})


def _ask(method: str, path: str, params: dict[str, Any] | None = None,
         key: str | None = None) -> dict[str, Any]:
    """Stripe, also with a key that is strange() to everybody else."""
    return billing._stripe_request(method, path, params, key=key,
                                   strange=True)


def _ours() -> None:
    """Is it the account our contracts are in? Asked for the newest of them
    (Stripe keeps those that ended, too), before anything is made there. A
    sandbox has none of them: where customers have contracts, its key is
    another account's."""
    ours = accounts._read(
        "SELECT subscription_id FROM contracts WHERE test_mode = ? "
        "ORDER BY created_at DESC LIMIT 3", (False,))
    if not ours:
        return
    if not accounts.test_mode():
        for contract in ours:
            try:
                _ask("GET", "/v1/subscriptions/" + urllib.parse.quote(
                    contract["subscription_id"], safe=""))
                return
            except billing.BillingProviderError as e:
                if e.status != 404:
                    raise
    raise billing.BillingProviderError(404, "none of our contracts")


def _try_rights() -> None:
    """May a restricted key do what a contract needs later, and what no
    other step tries: end it, pay back, see what the webhook missed? Asked
    for things that don't exist: 404 is a yes, 403 a no."""
    if not billing._env("STRIPE_SECRET_KEY").startswith("rk_"):
        return
    for method, path, params in (
            ("DELETE", "/v1/subscriptions/sub_none", None),
            ("POST", "/v1/refunds", {"payment_intent": "pi_none"}),
            ("GET", "/v1/events", {"limit": 1})):
        try:
            _ask(method, path, params)
        except billing.BillingProviderError as e:
            if e.status not in (400, 404):
                raise


def _make(path: str, params: dict[str, Any], *what: Any) -> dict[str, Any]:
    """Make something at Stripe. The Idempotency-Key names what is made and
    what was there before: whoever makes the same now, or again because the
    answer got lost, gets the same object, a webhook's secret included. An
    answer that was a no counts up (Stripe repeats those, too)."""
    digest = hashlib.sha256(json.dumps(
        [path, params, *what], sort_keys=True).encode()).hexdigest()[:24]
    attempt = stripe_store.read().get("attempt", 0) + 1
    return _ask("POST", path, params,
                key=billing.request_key("setup", digest, attempt))


def _why(step: str, e: billing.BillingProviderError) -> str:
    """One word for the owner's dashboard (problem). Stripe's sentence stays
    here: it can quote what we sent."""
    if e.status in (401, 403):
        return "key" if e.status == 401 else "rights"
    if step == "account":
        return "other"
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
        has = _ask("GET", path)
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
        _ask("POST", path, change)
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
            _ask("POST", _endpoint(ours["id"]), change)
            print("[billing] the webhook was put right: "
                  f"{', '.join(sorted(change))}", flush=True)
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
            _ask("DELETE", _endpoint(old["id"]))


def _endpoint(webhook_id: Any) -> str:
    return ("/v1/webhook_endpoints/"
            + urllib.parse.quote(str(webhook_id), safe=""))


def _try_payment_page(now: float) -> None:
    """Does Stripe make the page an order leads to? It names nobody, and
    what comes of it finds no order (orders.on_event)."""
    plan = next(iter(billing.prices()))
    page = _ask("POST", "/v1/checkout/sessions", billing.payment_page(
        plan, billing.prices()[plan], accounts.PLAN_CENTS[plan],
        now + _TRY_S))
    try:
        _ask("POST", "/v1/checkout/sessions/" + (
            urllib.parse.quote(str(page["id"]), safe="") + "/expire"))
    except billing.BillingProviderError as e:
        # It ends by itself in 45 minutes, and nobody knows its address.
        print(f"[billing] a page we only tried stays open: Stripe {e.status}",
              flush=True)


def _list(path: str, **which: Any) -> list[dict[str, Any]]:
    got = _ask("GET", path, {**which, "limit": 100})
    return [x for x in got.get("data") or [] if isinstance(x, dict)]


def _id(value: Any) -> Any:
    """A tax code comes as its id, or as the object when expanded."""
    return value.get("id") if isinstance(value, dict) else value


# ── every hour ───────────────────────────────────────────────────────


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py), once an hour and after a start:
    does the webhook still reach us, and what has it missed
    (billing.catch_up)? Is the portal's configuration (_configuration) as
    it must be? Written only when it differs. A key without the right to:
    one ERROR line and the case portal_open. And is every price that is on
    sale still one we may sell (billing.price_problem)? How many things
    were put right or listed."""
    global _looked
    if (0 <= now - _looked < EVERY_S or time.monotonic() >= until
            or strange()):
        return 0
    done = 0
    try:
        if stripe_store.read().get("works") and _makes_webhook():
            # (Before that it is install's, which runs every few minutes.)
            _webhook()
        done += billing.catch_up(now)
    except billing.BillingProviderError as e:
        if e.outage:
            raise              # next minute again
        _error(f"the webhook couldn't be looked at: Stripe {e.status}")
        look_again()
    try:
        done += _portal()
    except billing.BillingProviderError as e:
        if e.outage:
            raise
        _error(f"the customer portal couldn't be set: Stripe {e.status}")
        done += contracts.case_add("portal_open", key=_day(now), now=now)
    if problem() is None and not stripe_store.read().get("problem"):
        # Also those of a key that was the wrong one.
        contracts.cases_settled("stripe_broken")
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
