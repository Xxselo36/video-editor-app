"""Stripe and the mail service for tests, without a network: what they
document, as far as our code relies on it.

FakeStripe replaces billing._send, FakeMail replaces mailer._send, so
everything above the network runs for real: form encoding, headers, the
URL guard, what a refusal means. Both check on every call what must never
be missing (a User-Agent of our own, a timeout, an Idempotency-Key) and
keep every request in `calls`.

A purchase, from the click on:

    shop.stripe.pay()                   the customer pays on Stripe's page
    deliver(client, shop.stripe)        Stripe's events arrive, signed
    shop.mail.sent[-1].text             the mail that went out
    shop.mail.became("bounced")         its mailbox sent it back

and what goes wrong:

    api.down = True                     every call: 503
    api.offline = True                  every call: no connection
    api.fail("/v1/refunds", 500)        the next call there
    api.lose("/v1/checkout/sessions")   done, but its answer gets lost
    api.before("/expire", fn)           fn() runs first: the other tab
    api.needs_approval = True           the bank wants to be asked

Fixtures around them are in conftest.py: shop, mail_api, add_order,
add_contract.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import io
import json
import re
import time
import urllib.error
import urllib.parse
import zlib
from typing import Any, Callable, NamedTuple

from backend import accounts, billing, contracts, identity

# Stripe price per plan (the event fixtures' subscription is on the Pro one).
PRICES = {"starter": "price_starter_1", "pro": "price_pro_1",
          "studio": "price_studio_1"}
# What they cost when everything is set up right (fixture shop).
AMOUNTS = {"starter": 1199, "pro": 2999, "studio": 6999}
WEBHOOK_SECRET = "whsec_test"
# Who sells, in the tests (a number that is kept free for films).
OPERATOR = {"NAME": "Vera Muster", "STREET": "Musterstraße 1",
            "CITY": "12345 Musterstadt", "PHONE": "030 23125 000",
            "EMAIL": "hallo@example.com"}


class StripeCall(NamedTuple):
    method: str
    path: str
    params: dict      # form-decoded body (POST) or query (GET)
    headers: dict     # lower-case names


class Refusal(Exception):
    """How Stripe refuses a call."""

    def __init__(self, status: int, message: str, *,
                 etype: str = "invalid_request_error",
                 code: str | None = None, param: str | None = None) -> None:
        super().__init__(message)
        self.status, self.etype = status, etype
        self.message, self.code, self.param = message, code, param


def nested(params: dict[str, str]) -> dict[str, Any]:
    """{"a[b][0][c]": "1"} → {"a": {"b": {"0": {"c": "1"}}}}."""
    out: dict[str, Any] = {}
    for name, value in params.items():
        keys = [k for k in re.split(r"[\[\]]+", name) if k]
        at = out
        for k in keys[:-1]:
            at = at.setdefault(k, {})
        at[keys[-1]] = value
    return out


# What Managed Payments refuses in a checkout session
# (docs.stripe.com/payments/managed-payments/update-checkout).
_NOT_WITH_MANAGED = (
    "adaptive_pricing", "automatic_tax", "tax_id_collection",
    "payment_method_types", "payment_method_configuration",
    "shipping_options", "shipping_address_collection", "invoice_creation",
    "custom_text[submit]", "customer_update[name]",
    "customer_update[address]", "customer_update[shipping]",
    "subscription_data[default_tax_rates]",
    "subscription_data[invoice_settings]")


class FakeStripe:
    """Stands in for the network under billing._stripe_request (it
    replaces billing._send), so the request building — form encoding,
    headers, the URL guard — runs for real. Serves subscriptions,
    invoices (also by id and through their invoice payments), prices,
    checkout and portal sessions, changes of subscriptions, refunds and
    cancels from dicts and records every request in `calls`
    (form-decoded). `down` makes every call fail with 503, `offline` with
    a network error; customers in `deleted_customers` make a checkout that
    names them fail like Stripe (resource_missing).

    An Idempotency-Key works as documented
    (docs.stripe.com/api/idempotent_requests): the first answer is saved
    with it, a 500 and a declined card too, and given again; the same key
    with other parameters is refused."""

    def __init__(self):
        self.subs: dict[str, dict] = {}
        self.invoices: dict[str, list[dict]] = {}
        self.payments: dict[str, str] = {}  # payment intent → invoice id
        self.deleted_customers: set[str] = set()
        self.prices: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.refunds: dict[str, dict] = {}
        self.configurations: dict[str, dict] = {}
        # What the server makes itself (backend/stripe_setup.py install).
        self.products: dict[str, dict] = {}
        self.webhooks: dict[str, dict] = {}
        # Has somebody been in the Dashboard: Managed Payments switched on,
        # the terms' address given, the portal's settings saved?
        self.managed = True
        self.terms_url: str | None = "https://cleocuts.com/terms"
        self.portal_saved = True
        self.calls: list[StripeCall] = []
        self.down = False
        self.offline = False
        self.portal_down = False
        self.page_size = 100  # subscriptions per list page
        self.checkout_url = "https://checkout.stripe.com/c/pay/cs_live_test"
        # A change of plan whose payment the bank wants to have approved
        # (approve(), expire_update()); a card that is refused.
        self.needs_approval = False
        self.card_declined = False
        # What it tells gets lost on the way (whoever delivers looks).
        self.unheard = False
        # What a new refund's status is ("pending": our balance is too
        # low, "failed", "requires_action", …).
        self.refund_status = "succeeded"
        # Cents the invoice preview is off from the invoice.
        self.preview_off = 0
        # Paths the key has no right to (403).
        self.forbidden: set[str] = set()
        # What Stripe would have told the webhook, in order: (type, object
        # as it was then). deliver() posts them.
        self.events: list[tuple[str, dict]] = []
        # The same, all of them, whoever has heard: GET /v1/events.
        self.told: list[dict] = []
        self._billed: dict[str, dict] = {}     # sub → what its month cost
        self._answers: dict[str, tuple] = {}   # Idempotency-Key → answer
        self._before: list[tuple[str, Callable[[], Any]]] = []
        self._fail: list[tuple[str, int]] = []
        self._lose: list[str] = []
        self._refuse: dict[str, int] = {}
        self._n = 0

    # ── objects ──

    def sub(self, sid, status="active", price=None, *, user=None,
            signed=True, period_end=None, customer="cus_1", livemode=True,
            **fields):
        """A Subscription object as GET /v1/subscriptions/{id} returns it
        (API version 2026-11-18.endive). user: our signed metadata."""
        price = price or PRICES["pro"]
        created = fields.pop("created", 1788256800)  # 2026-09-01 10:00 UTC
        metadata = {}
        if user is not None:
            metadata["user_id"] = user
            if signed:
                metadata["sig"] = billing.checkout_signature(user)
        amount = (self.prices.get(price) or {}).get("unit_amount") or 1900
        sub = {
            "id": sid, "object": "subscription", "livemode": livemode,
            "status": status, "customer": customer, "created": created,
            "start_date": created, "billing_cycle_anchor": created,
            "cancel_at": None,
            "cancel_at_period_end": False, "canceled_at": None,
            "ended_at": None, "trial_end": None, "metadata": metadata,
            "pending_update": None, "latest_invoice": None,
            "managed_payments": {"enabled": True},
            "items": {"object": "list", "has_more": False, "data": [{
                "id": f"si_{sid}", "object": "subscription_item",
                "price": {"id": price, "object": "price",
                          "currency": "eur", "unit_amount": amount,
                          "recurring": {"interval": "month"}},
                "quantity": 1, "current_period_start": created,
                "current_period_end": (4070908800 if period_end is None
                                       else period_end),  # 2099-01-01
            }]},
        }
        sub.update(fields)
        self.subs[sid] = sub
        return sub

    def invoice(self, sid, reason="subscription_cycle", status="paid",
                period_start=None, created=None, proration_start=None,
                proration_end=None, payment_intent=None):
        """A paid invoice of subscription sid (newest first in lists).
        payment_intent: the PaymentIntent that paid it (GET
        /v1/invoice_payments finds the invoice by it)."""
        lines = []
        if proration_start is not None:
            lines.append({"id": "il_p", "period": {
                              "start": proration_start,
                              "end": (period_start if proration_end is None
                                      else proration_end)},
                          "parent": {"subscription_item_details": {
                              "proration": True, "subscription": sid}}})
        if period_start is not None:
            lines.append({"id": "il_s", "period": {
                              "start": period_start,
                              "end": _next_month(period_start)},
                          "parent": {"subscription_item_details": {
                              "proration": False, "subscription": sid}}})
        inv = {"id": f"in_{len(self.invoices.get(sid, []))}_{sid}",
               "object": "invoice", "billing_reason": reason,
               "status": status, "livemode": True,
               "created": created or period_start or 1788256800,
               "lines": {"object": "list", "data": lines},
               "parent": {"type": "subscription_details",
                          "subscription_details": {"subscription": sid}}}
        self.invoices.setdefault(sid, []).insert(0, inv)
        if payment_intent:
            self.payments[payment_intent] = inv["id"]
        return inv

    def sell(self, **changes: Any) -> None:
        """The three prices as they have to be: EUR, monthly, tax included.
        `changes` go into each of them (tax_behavior="exclusive")."""
        for plan, pid in PRICES.items():
            self.prices[pid] = {
                "unit_amount": AMOUNTS[plan], "currency": "eur",
                "recurring": {"interval": "month", "interval_count": 1},
                "tax_behavior": "inclusive", "active": True, **changes}

    # ── what a customer, a bank, time and Link do ──

    def session(self, session_id: str | None = None) -> dict:
        """A checkout session (the newest one), as it is now."""
        sid = session_id or list(self.sessions)[-1]
        s = self.sessions[sid]
        if s["status"] == "open" and time.time() >= s["expires_at"]:
            s["status"] = "expired"
            self._note("checkout.session.expired", s)
        return s

    def pay(self, session_id: str | None = None, *,
            name: str | None = "Lena Beispiel",
            email: str = "lena@example.com") -> dict:
        """The customer pays on Stripe's page: the session is complete, with
        its subscription, the first month's paid invoice and the events.
        AssertionError when it can't be paid any more."""
        s = self.session(session_id)
        assert s["status"] == "open", f"nobody can pay it: {s['status']}"
        now = int(time.time())
        customer = s["customer"] or self._id("cus")
        sub = self.sub(self._id("sub"), price=s["_price"], customer=customer,
                       created=now, period_end=_next_month(now),
                       livemode=s["livemode"], metadata=dict(s["_metadata"]))
        self._note("customer.subscription.created", sub)
        inv = self._bill(sub, "subscription_create")
        s.update(status="complete", payment_status="paid",
                 subscription=sub["id"], invoice=inv["id"], customer=customer,
                 amount_total=inv["total"],
                 customer_details={"name": name, "email": email})
        self._note("checkout.session.completed", s)
        return s

    def approve(self, sub_id: str) -> dict:
        """The bank's approval for a change of plan came: its invoice is
        paid and the change applies. The invoice."""
        sub = self.subs[sub_id]
        assert sub["pending_update"], "nothing waits for the bank"
        inv = self._invoice_by_id(sub["latest_invoice"])
        self._apply_change(sub, sub["pending_update"]["_price"], inv)
        self._settle_invoice(inv)
        self._note("customer.subscription.pending_update_applied", sub)
        return inv

    def expire_update(self, sub_id: str) -> None:
        """Nobody approved it in time: the change is gone, its invoice
        void, the old plan goes on
        (docs.stripe.com/billing/subscriptions/pending-updates)."""
        sub = self.subs[sub_id]
        inv = self._invoice_by_id(sub["latest_invoice"])
        inv["status"] = "void"
        sub["pending_update"] = None
        self._note("customer.subscription.pending_update_expired", sub)

    def renew(self, sub_id: str, *, paid: bool = True, draft: bool = False
              ) -> dict | None:
        """The paid month is over: the next one is charged (its invoice), or
        the subscription ends because that was set (None). `draft`: its
        first hour, in which nobody has been charged yet
        (docs.stripe.com/billing/invoices/subscription); collect() comes
        after it."""
        sub = self.subs[sub_id]
        item = sub["items"]["data"][0]
        end = item["current_period_end"]
        if sub["cancel_at_period_end"] or (sub["cancel_at"]
                                           and sub["cancel_at"] <= end):
            self._cancel(sub, at=end)
            return None
        item.update(current_period_start=end,
                    current_period_end=_next_month(
                        end, sub["billing_cycle_anchor"]))
        if sub["status"] == "trialing":      # it ended with this period
            sub["status"] = "active"
        if draft:
            inv = self._bill(sub, "subscription_cycle", paid=None)
            self._note("customer.subscription.updated", sub)
            return inv
        if not paid:
            sub["status"] = "past_due"
        return self._bill(sub, "subscription_cycle", paid=paid)

    def collect(self, invoice_id: str) -> bool:
        """The hour is over: Stripe charges a renewal's draft, unless it
        stopped collecting because the subscription was cancelled
        (docs.stripe.com/billing/subscriptions/cancel)."""
        inv = self._invoice_by_id(invoice_id)
        if inv["status"] != "draft" or not inv["auto_advance"]:
            return False
        self._settle_invoice(inv)
        return True

    def pay_invoice(self, invoice_id: str) -> dict:
        """The customer pays an invoice on its own page (the link in Stripe's
        mail, the portal): an open one, and also one Stripe has given up on
        or whose subscription is over: only a void one has nothing to pay
        any more (docs.stripe.com/invoicing/overview, /billing/
        subscriptions/cancel). AssertionError when nobody can pay it."""
        inv = self._invoice_by_id(invoice_id)
        assert inv["status"] in ("open", "uncollectible"), (
            f"nobody can pay it: {inv['status']}")
        self._settle_invoice(inv)
        sub = self.subs[inv["parent"]["subscription_details"]["subscription"]]
        if sub["status"] in ("past_due", "unpaid"):
            sub["status"] = "active"
            self._note("customer.subscription.updated", sub)
        return inv

    def give_up(self, sub_id: str) -> None:
        """All tries to charge a renewal are over and Stripe ends the
        subscription. Its invoice stays as it is: open, only not collected
        by itself any more."""
        self._cancel(self.subs[sub_id])

    def dispute_lost(self, invoice_id: str) -> None:
        """The customer's bank took a payment back for good."""
        pi = self._intent_of(invoice_id)
        self._note("charge.dispute.closed", {
            "id": f"du_{pi}", "object": "dispute", "livemode": True,
            "status": "lost", "charge": f"ch_{pi}", "payment_intent": pi,
            "amount": self._paid(pi)[0]})

    def link_refunds(self, invoice_id: str, amount: int | None = None
                     ) -> dict:
        """Link's support gives money back by itself (all of it without an
        amount): a refund without our metadata. The charge as in the
        event."""
        pi = self._intent_of(invoice_id)
        paid, back = self._paid(pi)
        refund = self._refund({"payment_intent": pi,
                               "amount": str(amount or paid - back)})
        paid, back = self._paid(pi)
        charge = {"id": f"ch_{pi}", "object": "charge", "livemode": True,
                  "amount": paid, "amount_refunded": back,
                  "refunded": back >= paid, "payment_intent": pi}
        self._note("charge.refunded", charge)
        return refund

    # ── what goes wrong ──
    # `call`: a part of "POST /v1/refunds" ("/expire", "POST /v1/refunds").

    def fail(self, call: str, status: int = 500) -> None:
        """The next such call is answered with this error (a 402: the card
        was declined)."""
        self._fail.append((call, status))

    def refuse(self, call: str, status: int = 400) -> None:
        """Every such call is answered with this error from now on; status
        0: no more."""
        self._refuse = {k: v for k, v in {**self._refuse, call: status
                                          }.items() if v}

    def lose(self, call: str) -> None:
        """The next such call is done, but its answer never arrives."""
        self._lose.append(call)

    def before(self, call: str, fn: Callable[[], Any]) -> None:
        """fn() runs right before the next such call is looked at: what
        another tab, the customer at Stripe or a second worker does in the
        same moment."""
        self._before.append((call, fn))

    # ── transport ──

    def paths(self, method=None):
        return [c.path for c in self.calls
                if method is None or c.method == method]

    def last(self, path):
        """The last request to `path`."""
        return [c for c in self.calls if c.path == path][-1]

    def posts(self, path: str) -> list[StripeCall]:
        """The POSTs whose path ends with `path`."""
        return [c for c in self.calls
                if c.method == "POST" and c.path.endswith(path)]

    def __call__(self, req, timeout):
        url = urllib.parse.urlsplit(req.full_url)
        method = req.get_method()
        body = req.data.decode() if req.data else url.query
        params = dict(urllib.parse.parse_qsl(body, keep_blank_values=True))
        headers = {k.lower(): v for k, v in req.header_items()}
        call = StripeCall(method, url.path, params, headers)
        self.calls.append(call)
        assert headers.get("user-agent") == identity.USER_AGENT, headers
        assert 0 < timeout <= 30, "a call to Stripe without a timeout"
        if self.offline:
            raise urllib.error.URLError("connection refused")
        if self.down:
            raise self._error(req, 503, "api_error", "down")
        asked = f"{method} {url.path}"
        for entry in [b for b in self._before if b[0] in asked][:1]:
            self._before.remove(entry)
            entry[1]()
        key = headers.get("idempotency-key")
        if method == "POST":
            assert key and len(key) <= 255, "a POST without a key"
            known = self._answers.get(key)
            if known is not None:
                if known[0] != (url.path, params):
                    raise self._error(
                        req, 400, "idempotency_error", "Keys for idempotent "
                        "requests can only be used with the same parameters")
                return self._again(req, known[1])
        status, out = self._work(call)
        if method == "POST" and (status == 200 or status == 402
                                 or status >= 500):
            self._answers[key] = ((url.path, dict(params)), (status, out))
        for wanted in [w for w in self._lose if w in asked][:1]:
            self._lose.remove(wanted)
            raise urllib.error.URLError("timed out")
        return self._again(req, (status, out))

    def _work(self, call: StripeCall) -> tuple[int, dict]:
        failing = next((f for f in self._fail
                        if f[0] in f"{call.method} {call.path}"), None)
        if failing is not None:
            self._fail.remove(failing)
            return failing[1], {"type": ("card_error" if failing[1] == 402
                                         else "api_error"),
                                "message": "it didn't work"}
        for part, status in self._refuse.items():
            if part in f"{call.method} {call.path}":
                return status, {"type": "invalid_request_error",
                                "message": "not like this"}
        try:
            if any(call.path.startswith(p) for p in self.forbidden):
                raise Refusal(403, "The provided key does not have the "
                                   "required permissions for this endpoint")
            return 200, copy.deepcopy(self._answer(call))
        except Refusal as r:
            err = {"type": r.etype, "message": r.message}
            if r.code:
                err["code"] = r.code
            if r.param:
                err["param"] = r.param
            return r.status, err

    def _again(self, req, answer: tuple[int, dict]) -> bytes:
        status, out = answer
        if status == 200:
            return self._json(out)
        raise self._error(req, status, out["type"], out["message"],
                          out.get("code"), out.get("param"))

    @staticmethod
    def _json(obj) -> bytes:
        return json.dumps(_public(obj)).encode()

    @staticmethod
    def _error(req, status, etype, message, code=None, param=None):
        err = {"type": etype, "message": message}
        if code:
            err["code"] = code
        if param:
            err["param"] = param
        body = json.dumps({"error": err})
        return urllib.error.HTTPError(req.full_url, status, message, {},
                                      io.BytesIO(body.encode()))

    # ── the endpoints ──

    def _answer(self, call: StripeCall) -> dict:
        method, path, params, _ = call
        parts = [urllib.parse.unquote(p) for p in path.split("/")[2:]]
        name = (method, *(["{}" if i == 1 else p
                           for i, p in enumerate(parts)]
                          if parts[0] in ("subscriptions", "invoices",
                                          "prices", "refunds")
                          and parts[1:2] != ["create_preview"] else parts))
        if name == ("GET", "subscriptions", "{}"):
            return self._sub_or_404(parts[1])
        if name == ("POST", "subscriptions", "{}"):
            return self._change(self._sub_or_404(parts[1]), nested(params))
        if name == ("DELETE", "subscriptions", "{}"):
            sub = self._sub_or_404(parts[1])
            if sub["status"] in ("canceled", "incomplete_expired"):
                raise Refusal(400, "This subscription is already canceled.")
            return self._cancel(sub)
        if name == ("GET", "subscriptions"):
            subs = list(self.subs.values())
            after = params.get("starting_after")
            if after:
                ids = [s["id"] for s in subs]
                subs = subs[ids.index(after) + 1:]
            limit = min(int(params.get("limit", 10)), self.page_size)
            return {"object": "list", "data": subs[:limit],
                    "has_more": len(subs) > limit, "url": "/v1/subscriptions"}
        if name == ("GET", "events"):
            asked = nested(params)
            types = set((asked.get("types") or {}).values())
            assert len(types) <= 20
            since = int((asked.get("created") or {}).get("gte", 0))
            return self._list(
                [e for e in reversed(self.told)
                 if (e["type"] in types or not types)
                 and e["created"] >= since], params)
        if name == ("GET", "invoices"):
            return self._list(
                [i for i in self.invoices.get(params.get("subscription"), [])
                 if i["status"] == params.get("status", i["status"])], params)
        if name == ("GET", "invoices", "{}"):
            return self._invoice_or_404(parts[1])
        if name == ("POST", "invoices", "create_preview"):
            return self._preview(nested(params))
        if name == ("POST", "invoices", "{}", "void"):
            return self._void(self._invoice_or_404(parts[1]))
        if name == ("GET", "invoice_payments"):
            return self._invoice_payments(params)
        if name == ("GET", "payment_intents", *parts[1:]):
            paid, back = self._paid(parts[1])
            return {"id": parts[1], "object": "payment_intent",
                    "amount": paid, "amount_received": paid,
                    "currency": "eur", "status": "succeeded",
                    "latest_charge": f"ch_{parts[1]}"}
        if name == ("GET", "prices", "{}"):
            if parts[1] not in self.prices:
                raise Refusal(404, f"No such price: '{parts[1]}'")
            return {"id": parts[1], "object": "price",
                    **self.prices[parts[1]]}
        if parts[0] in ("products", "prices", "webhook_endpoints"):
            return self._catalogue(method, parts, params)
        if name == ("POST", "checkout", "sessions"):
            return self._open_session(params)
        if parts[:2] == ["checkout", "sessions"] and len(parts) > 2:
            if parts[2] not in self.sessions:
                raise Refusal(404, "No such checkout session",
                              code="resource_missing", param="session")
            s = self.session(parts[2])
            if method == "GET":
                return self._expanded(s, params)
            if parts[3:] == ["expire"]:
                if s["status"] != "open":
                    raise Refusal(400, "Only Checkout Sessions with a status "
                                       "in [\"open\"] can be expired. This "
                                       "Checkout Session has a status of "
                                       f"`{s['status']}`.")
                s["status"] = "expired"
                self._note("checkout.session.expired", s)
                return s
        if name == ("POST", "refunds"):
            return self._refund(params)
        if name == ("GET", "refunds"):
            return self._list(
                [r for r in reversed(self.refunds.values())
                 if r["payment_intent"] == params.get("payment_intent",
                                                      r["payment_intent"])],
                params)
        if name == ("GET", "refunds", "{}"):
            if parts[1] not in self.refunds:
                raise Refusal(404, f"No such refund: '{parts[1]}'")
            return self.refunds[parts[1]]
        if name == ("POST", "billing_portal", "sessions"):
            if self.portal_down:
                raise Refusal(500, "portal down", etype="api_error")
            return {"id": "bps_test", "object": "billing_portal.session",
                    "url": f"https://billing.stripe.com/p/session/"
                           f"{params['customer']}"}
        if parts[:2] == ["billing_portal", "configurations"]:
            return self._portal(method, parts[2:], params)
        raise Refusal(404, f"Unrecognized request URL ({method}: {path})")

    @staticmethod
    def _list(data: list, params: dict) -> dict:
        limit = int(params.get("limit", 10))
        if params.get("starting_after"):
            ids = [x["id"] for x in data]
            data = data[ids.index(params["starting_after"]) + 1:]
        return {"object": "list", "data": data[:limit],
                "has_more": len(data) > limit}

    def _sub_or_404(self, sid: str) -> dict:
        if sid not in self.subs:
            raise Refusal(404, f"No such subscription: '{sid}'",
                          code="resource_missing", param="id")
        return self.subs[sid]

    def _invoice_by_id(self, inv_id):
        for invs in self.invoices.values():
            for inv in invs:
                if inv["id"] == inv_id:
                    return inv
        return None

    def _invoice_or_404(self, inv_id: str) -> dict:
        inv = self._invoice_by_id(inv_id)
        if inv is None:
            raise Refusal(404, "No such invoice", code="resource_missing",
                          param="id")
        return inv

    def _id(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}_new_{self._n}"

    def _note(self, etype: str, obj: dict) -> None:
        self.events.append((etype, _public(obj)))
        self.told.append(event_object(etype, _public(obj)))

    # ── checkout sessions ──

    def _open_session(self, params: dict[str, str]) -> dict:
        if params.get("customer") in self.deleted_customers:
            raise Refusal(400, f"No such customer: '{params['customer']}'",
                          code="resource_missing", param="customer")
        if params.get("managed_payments[enabled]") == "true":
            if not self.managed:
                raise Refusal(400, "Managed Payments is not enabled for "
                                   "your account.",
                              param="managed_payments[enabled]")
            for name in params:
                for bad in _NOT_WITH_MANAGED:
                    if name == bad or name.startswith(bad + "["):
                        raise Refusal(400, f"You may not specify `{bad}` "
                                           "with Managed Payments", param=bad)
        if (params.get("consent_collection[terms_of_service]") == "required"
                and not self.terms_url):
            raise Refusal(400, "You cannot collect consent to your terms of "
                               "service unless a URL is set in the Stripe "
                               "Dashboard.",
                          param="consent_collection[terms_of_service]")
        if "customer" in params and "customer_email" in params:
            raise Refusal(400, "You may only specify one of these "
                               "parameters: customer, customer_email.")
        now = int(time.time())
        ends = int(params.get("expires_at") or now + 86400)
        if not now + 1800 <= ends <= now + 86400:
            raise Refusal(400, "The `expires_at` timestamp must be between 30 "
                               "minutes and 24 hours from Checkout Session "
                               "creation.", param="expires_at")
        for name, text in params.items():
            if name.startswith("custom_text[") and len(text) > 1200:
                raise Refusal(400, "too long", param=name)
        price = params.get("line_items[0][price]")
        n = len(self.sessions)
        s = {"id": "cs_live_test" + (f"_{n + 1}" if n else ""),
             "object": "checkout.session", "status": "open",
             "payment_status": "unpaid", "mode": params.get("mode"),
             "url": self.checkout_url + (f"_{n + 1}" if n else ""),
             "livemode": not accounts.test_mode(), "created": now,
             "expires_at": ends, "customer": params.get("customer"),
             "customer_email": params.get("customer_email"),
             "customer_details": None, "subscription": None, "invoice": None,
             "client_reference_id": params.get("client_reference_id"),
             "success_url": params.get("success_url"),
             "cancel_url": params.get("cancel_url"),
             "metadata": nested(params).get("metadata") or {},
             "currency": "eur", "_price": price,
             "_metadata": (nested(params).get("subscription_data") or {}
                           ).get("metadata") or {}}
        self.sessions[s["id"]] = s
        return s

    def _expanded(self, s: dict, params: dict[str, str]) -> dict:
        wanted = {v for k, v in params.items() if k.startswith("expand")}
        out = dict(s)
        if "subscription" in wanted and s["subscription"]:
            out["subscription"] = self.subs[s["subscription"]]
        if "invoice" in wanted and s["invoice"]:
            out["invoice"] = self._invoice_by_id(s["invoice"])
        return out

    # ── subscriptions and their invoices ──

    def _cancel(self, sub: dict, at: int | None = None) -> dict:
        now = int(time.time()) if at is None else at
        sub.update(status="canceled", canceled_at=now, ended_at=now,
                   cancel_at=None, cancel_at_period_end=False)
        for inv in self.invoices.get(sub["id"], []):
            if inv["status"] in ("draft", "open"):
                inv["auto_advance"] = False
        self._note("customer.subscription.deleted", sub)
        return sub

    def _change(self, sub: dict, params: dict[str, Any]) -> dict:
        """POST /v1/subscriptions/{id}: an end, a price, metadata."""
        if sub["status"] in ("canceled", "incomplete_expired"):
            raise Refusal(400, "A canceled subscription can only update its "
                               "cancellation_details and metadata.")
        item = sub["items"]["data"][0]
        sub["metadata"] = {**sub["metadata"], **(params.get("metadata")
                                                 or {})}
        if "cancel_at_period_end" in params:
            on = params["cancel_at_period_end"] == "true"
            sub.update(cancel_at_period_end=on, cancel_at=(
                item["current_period_end"] if on else None))
        if "cancel_at" in params:
            at = int(params["cancel_at"]) if params["cancel_at"] else None
            sub.update(cancel_at=at, cancel_at_period_end=False)
        if "trial_end" in params:
            end = int(params["trial_end"])
            sub.update(trial_end=end, billing_cycle_anchor=end,
                       status="trialing" if end > time.time() else "active")
            if sub["cancel_at_period_end"]:
                sub["cancel_at"] = end
            item.update(current_period_start=int(time.time()),
                        current_period_end=end)
        price = ((params.get("items") or {}).get("0") or {}).get("price")
        if price:
            if params["items"]["0"].get("id") != item["id"]:
                raise Refusal(400, "a second item would be added")
            inv = self._priced(sub, price, params)
            if inv is None:
                self._set_price(sub, price)
            elif self.card_declined or self.needs_approval:
                if params.get("payment_behavior") != "pending_if_incomplete":
                    raise Refusal(402, "Your card was declined.",
                                  etype="card_error", code="card_declined")
                inv["status"] = "open"
                self._add_invoice(sub, inv)
                sub["pending_update"] = {
                    "expires_at": int(time.time()) + 23 * 3600,
                    "subscription_items": [{"id": item["id"],
                                            "price": {"id": price}}],
                    "_price": price}
                self._note("invoice.payment_action_required"
                           if self.needs_approval
                           else "invoice.payment_failed", inv)
            else:
                self._add_invoice(sub, inv)
                self._apply_change(sub, price, inv)
                self._settle_invoice(inv)
        self._note("customer.subscription.updated", sub)
        return sub

    def _priced(self, sub: dict, price: str, params: dict[str, Any]
                ) -> dict | None:
        """The invoice a change of price makes now, or None (nothing is
        charged before the next month). A new month from today: its price,
        less what the old month's rest is worth, counted in seconds from
        proration_date (docs.stripe.com/billing/subscriptions/
        prorations)."""
        if price not in self.prices:
            raise Refusal(400, f"No such price: '{price}'",
                          code="resource_missing", param="items[0][price]")
        anchor = params.get("billing_cycle_anchor")
        if anchor is not None and not isinstance(anchor, dict):
            raise Refusal(400, "Invalid object", param="billing_cycle_anchor")
        if params.get("proration_behavior") == "none":
            return None
        assert params.get("proration_behavior") == "always_invoice", params
        assert (anchor or {}).get("type") == "now", params
        now = int(time.time())
        item = sub["items"]["data"][0]
        start, end = item["current_period_start"], item["current_period_end"]
        counted = int(params.get("proration_date") or now)
        if not start <= counted <= end:
            raise Refusal(400, "proration_date must be within the current "
                               "period", param="proration_date")
        billed = self._billed.get(sub["id"]) or item["price"]
        credit = round(billed["unit_amount"] * (end - counted) / (end - start))
        new = self.prices[price]["unit_amount"]
        lines = [_line(sub, -credit, counted, end, billed["id"], True),
                 _line(sub, new, now, _next_month(now), price, False)]
        return self._invoice(sub, "subscription_update", lines)

    def _preview(self, params: dict[str, Any]) -> dict:
        sub = self._sub_or_404(params["subscription"])
        details = params["subscription_details"]
        price = details["items"]["0"]["price"]
        inv = self._priced(sub, price, details)
        assert inv is not None, "nothing to preview"
        for field in ("total", "amount_due"):
            inv[field] += self.preview_off
        return {**inv, "id": "upcoming_in_1", "status": "draft"}

    def _apply_change(self, sub: dict, price: str, inv: dict) -> None:
        self._set_price(sub, price)
        month = inv["lines"]["data"][-1]["period"]
        sub["items"]["data"][0].update(current_period_start=month["start"],
                                       current_period_end=month["end"])
        sub.update(pending_update=None, billing_cycle_anchor=month["start"])

    def _set_price(self, sub: dict, price: str) -> None:
        sub["items"]["data"][0]["price"] = {
            "id": price, "object": "price", "currency": "eur",
            "unit_amount": self.prices[price]["unit_amount"],
            "recurring": {"interval": "month"}}

    def _bill(self, sub: dict, reason: str, paid: bool | None = True
              ) -> dict:
        """The invoice of a whole month; `paid` None: still a draft."""
        item = sub["items"]["data"][0]
        inv = self._invoice(sub, reason, [_line(
            sub, item["price"]["unit_amount"], item["current_period_start"],
            item["current_period_end"], item["price"]["id"], False)])
        self._add_invoice(sub, inv)
        if paid:
            self._settle_invoice(inv)
        elif paid is not None:
            inv["status"] = "open"
            self._note("invoice.payment_failed", inv)
        return inv

    def _invoice(self, sub: dict, reason: str, lines: list[dict]) -> dict:
        total = sum(line["amount"] for line in lines)
        return {"id": self._id("in"), "object": "invoice",
                "billing_reason": reason, "status": "draft",
                "auto_advance": True, "livemode": sub["livemode"], "created": int(time.time()),
                "currency": "eur", "total": total, "amount_due": total,
                "amount_paid": 0, "customer": sub["customer"],
                "hosted_invoice_url":
                    f"https://invoice.stripe.com/i/{self._n}",
                "lines": {"object": "list", "data": lines},
                "parent": {"type": "subscription_details",
                           "subscription_details": {
                               "subscription": sub["id"],
                               "metadata": dict(sub["metadata"])}}}

    def _add_invoice(self, sub: dict, inv: dict) -> None:
        self.invoices.setdefault(sub["id"], []).insert(0, inv)
        sub["latest_invoice"] = inv["id"]

    def _settle_invoice(self, inv: dict) -> None:
        """Paid: by a payment intent of its own."""
        inv.update(status="paid", amount_paid=inv["total"],
                   status_transitions={"paid_at": int(time.time())})
        self.payments[f"pi_{inv['id']}"] = inv["id"]
        sub_id = inv["parent"]["subscription_details"]["subscription"]
        line = inv["lines"]["data"][-1]
        self._billed[sub_id] = {
            "id": line["pricing"]["price_details"]["price"],
            "unit_amount": line["amount"]}
        self._note("invoice.paid", inv)

    def _void(self, inv: dict) -> dict:
        # docs.stripe.com/api/invoices/void, /invoicing/overview
        if inv["status"] not in ("open", "uncollectible"):
            raise Refusal(400, "You can only pass in open or uncollectible "
                               f"invoices. This one is {inv['status']}.")
        inv["status"] = "void"
        sub = self.subs[inv["parent"]["subscription_details"]["subscription"]]
        if sub["pending_update"] and sub["latest_invoice"] == inv["id"]:
            sub["pending_update"] = None
        return inv

    # ── payments and refunds ──

    def _invoice_payments(self, params: dict[str, str]) -> dict:
        if "invoice" in params:
            pairs = [(pi, inv) for pi, inv in self.payments.items()
                     if inv == params["invoice"]]
        else:
            assert params.get("payment[type]") == "payment_intent", params
            pi = params.get("payment[payment_intent]")
            pairs = [(pi, self.payments[pi])] if pi in self.payments else []
        return self._list([{
            "id": f"inpay_{inv}", "object": "invoice_payment",
            "invoice": inv, "is_default": True, "currency": "eur",
            "amount_paid": (self._invoice_by_id(inv) or {}).get(
                "amount_paid", 0),
            "payment": {"type": "payment_intent", "payment_intent": pi},
            "status": "paid"} for pi, inv in pairs], params)

    def _intent_of(self, invoice_id: str) -> str:
        return next(pi for pi, inv in self.payments.items()
                    if inv == invoice_id)

    def _paid(self, pi: str) -> tuple[int, int]:
        """What a payment brought, and how much of it went back (a refund
        that failed didn't)."""
        inv = self._invoice_by_id(self.payments.get(pi)) or {}
        back = sum(r["amount"] for r in self.refunds.values()
                   if r["payment_intent"] == pi
                   and r["status"] not in ("failed", "canceled"))
        return inv.get("amount_paid", 0), back

    def _refund(self, params: dict[str, str]) -> dict:
        pi = params.get("payment_intent", "")
        if pi not in self.payments:
            raise Refusal(404, f"No such payment_intent: '{pi}'",
                          code="resource_missing", param="payment_intent")
        paid, back = self._paid(pi)
        amount = int(params.get("amount") or paid - back)
        if paid - back <= 0:
            raise Refusal(400, "Charge has already been refunded.",
                          code="charge_already_refunded")
        if not 0 < amount <= paid - back:
            raise Refusal(400, f"Refund amount ({amount}) is greater than "
                               f"unrefunded amount on charge ({paid - back})",
                          param="amount")
        refund = {"id": self._id("re"), "object": "refund",
                  "amount": amount, "currency": "eur",
                  "charge": f"ch_{pi}", "payment_intent": pi,
                  "created": int(time.time()),
                  "metadata": nested(params).get("metadata") or {},
                  "reason": params.get("reason"),
                  "status": self.refund_status, "failure_reason": None}
        if self.refund_status == "failed":
            refund["failure_reason"] = "expired_or_canceled_card"
        self.refunds[refund["id"]] = refund
        self._note("refund.created", refund)
        return refund

    def move_refund(self, refund_id: str, status: str) -> dict:
        """Days later the bank has decided: "succeeded" or "failed"."""
        refund = self.refunds[refund_id]
        refund["status"] = status
        if status == "failed":
            refund["failure_reason"] = "expired_or_canceled_card"
        self._note("refund.failed" if status == "failed"
                   else "refund.updated", refund)
        return refund

    # ── what the server makes itself ──

    def _catalogue(self, method: str, parts: list[str],
                   params: dict[str, str]) -> dict:
        """Products, prices and webhooks: made, listed, changed, deleted."""
        kind, new = parts[0], nested(params)
        if kind == "prices":
            if method == "GET":         # only active ones unless asked
                return self._list([
                    {"id": pid, "object": "price", **p}
                    for pid, p in self.prices.items()
                    if p.get("product") == params.get("product")
                    and p.get("active", True) == (
                        params.get("active", "true") == "true")], params)
            if new["product"] not in self.products:
                raise Refusal(400, "No such product")
            pid = self._id("price")
            self.prices[pid] = {
                "product": new["product"], "active": True,
                "currency": new["currency"],
                "unit_amount": int(new["unit_amount"]),
                "recurring": {"interval": "month", "interval_count": 1,
                              **new["recurring"]},
                "tax_behavior": new.get("tax_behavior", "unspecified"),
                "metadata": new.get("metadata") or {}}
            return {"id": pid, "object": "price", **self.prices[pid]}
        objects = self.products if kind == "products" else self.webhooks
        if method == "GET" and not parts[1:]:
            return self._list([{k: v for k, v in o.items() if k != "secret"}
                               for o in objects.values()], params)
        if parts[1:]:
            if parts[1] not in objects:
                raise Refusal(404, f"No such {kind}: '{parts[1]}'",
                              code="resource_missing", param="id")
            if method == "DELETE":
                del objects[parts[1]]
                return {"id": parts[1], "deleted": True}
            if method == "GET":
                return objects[parts[1]]
        if kind == "products":
            old = objects.get(parts[1]) if parts[1:] else None
            if old is None and new.get("id") in objects:
                raise Refusal(400, "Product already exists.",
                              code="resource_already_exists")
            got = old or {"id": new.get("id") or self._id("prod"),
                          "object": "product", "active": True}
            got.update({k: {"true": True, "false": False}.get(v, v)
                        if isinstance(v, str) else v for k, v in new.items()})
        else:
            got = objects.get(parts[1]) if parts[1:] else None
            if got is None:
                got = {"id": self._id("we"), "object": "webhook_endpoint",
                       "url": new["url"], "status": "enabled",
                       "api_version": new.get("api_version"),
                       "metadata": new.get("metadata") or {}}
                got["secret"] = f"whsec_{got['id']}"
            if "enabled_events" in new:
                got["enabled_events"] = list(new["enabled_events"].values())
            if "disabled" in new:
                got["status"] = ("disabled" if new["disabled"] == "true"
                                 else "enabled")
        objects[got["id"]] = got
        return got

    # ── the customer portal's configuration ──

    def _portal(self, method: str, rest: list[str], params: dict[str, str]
                ) -> dict:
        if not self.configurations and self.portal_saved:
            self.configurations["bpc_default"] = {
                "id": "bpc_default", "object": "billing_portal.configuration",
                "active": True, "is_default": True, "features": {
                    "customer_update": {
                        "enabled": True,
                        "allowed_updates": ["address", "email", "phone",
                                            "tax_id"]},
                    "invoice_history": {"enabled": True},
                    "payment_method_update": {"enabled": True},
                    "subscription_cancel": {"enabled": True,
                                            "mode": "at_period_end"},
                    "subscription_update": {
                        "enabled": True,
                        "default_allowed_updates": ["price"]}}}
        if method == "GET" and not rest:
            return self._list(
                [c for c in self.configurations.values() if all(
                    c[f] == (params[f] == "true")
                    for f in ("active", "is_default") if f in params)],
                params)
        if rest and rest[0] not in self.configurations:
            raise Refusal(404, "No such configuration")
        if method == "GET":
            return self.configurations[rest[0]]
        conf = (self.configurations[rest[0]] if rest
                else self.configurations.setdefault(self._id("bpc"), {
                    "id": f"bpc_new_{self._n}", "active": True,
                    "object": "billing_portal.configuration",
                    "is_default": False, "features": {}}))
        for name, new in (nested(params).get("features") or {}).items():
            feature = conf["features"].setdefault(name, {})
            for k, v in new.items():
                feature[k] = (list(v.values()) if isinstance(v, dict)
                              else {"true": True, "false": False}.get(v, v))
        return conf


def _public(obj: Any) -> Any:
    """A copy without what only the fake knows (keys that begin with "_")."""
    if isinstance(obj, dict):
        return {k: _public(v) for k, v in obj.items()
                if not k.startswith("_")}
    return [_public(v) for v in obj] if isinstance(obj, list) else obj


def _next_month(start: float, anchor: float | None = None) -> int:
    """Where a month from `start` ends: the same day and time next month,
    or that month's last day; back on the anchor's day after a short
    month (docs.stripe.com/billing/subscriptions/billing-cycle)."""
    if anchor:
        for n in range(1, 1200):
            end = accounts.add_months(anchor, n)
            if end > start + 1:
                return int(end)
    return int(accounts.add_months(start, 1))


def _line(sub: dict, amount: int, start: int, end: int, price: str,
          proration: bool) -> dict:
    return {"id": f"il_{price}_{start}", "object": "line_item",
            "amount": amount, "currency": "eur",
            "period": {"start": start, "end": end},
            "pricing": {"type": "price_details", "price_details": {
                "price": price, "product": f"prod_{price}"}},
            "parent": {"type": "subscription_item_details",
                       "subscription_item_details": {
                           "proration": proration, "subscription": sub["id"],
                           "subscription_item":
                               sub["items"]["data"][0]["id"]}}}


# ── events ───────────────────────────────────────────────────────────


def stripe_signature(raw: bytes, secret: str = WEBHOOK_SECRET,
                     t: int | None = None, extra: str = "") -> str:
    """A valid Stripe-Signature header for raw (signed at t, default
    now). `extra` is appended as is (more v1 / v0 entries)."""
    t = int(time.time()) if t is None else t
    v1 = hmac.new(secret.encode(), f"{t}.".encode() + raw,
                  hashlib.sha256).hexdigest()
    return f"t={t},v1={v1}" + (f",{extra}" if extra else "")


def event_object(etype: str, obj: dict, event_id: str | None = None) -> dict:
    """An Event as the webhook and GET /v1/events have it."""
    return {
        "id": event_id or "evt_" + hashlib.sha256(json.dumps(
            [etype, obj], sort_keys=True).encode()).hexdigest()[:24],
        "object": "event", "type": etype, "created": int(time.time()),
        "livemode": not accounts.test_mode(),
        "data": {"object": obj}}


def post_event(client: Any, etype: str, obj: dict,
               event_id: str | None = None,
               secret: str = WEBHOOK_SECRET) -> Any:
    """One event to POST /billing/webhook, signed. The same event_id is the
    same event sent again."""
    raw = json.dumps(event_object(etype, obj, event_id)).encode()
    return client.post("/billing/webhook", content=raw,
                       headers={"Stripe-Signature": stripe_signature(
                           raw, secret)})


def deliver(client: Any, api: FakeStripe, *, reverse: bool = False,
            twice: bool = False, only: str | None = None) -> list[str]:
    """Send what Stripe has to tell since the last time, in order, in
    `reverse`, `twice` each, or `only` the events of one kind (the rest
    gets lost). Their types. Every one must be taken (200)."""
    events, api.events = api.events, []
    if reverse:
        events.reverse()
    sent = []
    for etype, obj in events:
        if only is not None and not etype.startswith(only):
            continue
        for _ in range(2 if twice else 1):
            r = post_event(client, etype, obj)
            assert r.status_code == 200, (etype, r.text)
        sent.append(etype)
    return sent


# ── the mail service ─────────────────────────────────────────────────


class SentMail(NamedTuple):
    id: str
    to: str
    subject: str
    text: str
    html: str
    attachments: dict     # file name → content
    reply_to: str | None
    sender: str
    key: str              # its Idempotency-Key


class FakeMail:
    """Stands in for the mail service under mailer._post (it replaces
    mailer._send). `sent`: every mail it took, once; `calls`: every
    request, refused ones too.

    `down`: 500s; `offline`: no connection; `refuse = (422,
    "invalid_attachment")` or (429, "rate_limit_exceeded", {"retry-after":
    "30"}): that answer; `lose_next`: taken, but its answer gets lost.
    Keys as documented (resend.com/docs/dashboard/emails/
    idempotency-keys): kept for 24 hours; a repeat gives the first answer
    without a second mail, another content under the same key is
    refused. Also when that answer was a refusal: whether it is, isn't said
    there, so nothing of ours may count on the opposite. `keys`: the one of
    every request.

    Asked what became of a mail (GET /emails/{id}, `last_event`) it says
    "delivered", or what became() said. An address whose mailbox sent one
    back or whose owner called one spam is on its list then (`held`): it
    takes further mails to it and doesn't send them, until the address is
    taken off (DELETE /suppressions/{address}). `asked`: every such
    request, (method, path). `only_sends`: the key has "Sending access"."""

    def __init__(self) -> None:
        self.sent: list[SentMail] = []
        self.calls: list[dict] = []
        self.asked: list[tuple[str, str]] = []
        self.only_sends = False
        self.held: set[str] = set()
        self._events: dict[str, str] = {}
        self.down = False
        self.offline = False
        self.lose_next = False
        self.refuse: tuple | None = None
        self.keys: list[str] = []
        self._keys: dict[str, tuple[bytes, str, float]] = {}
        self._refused: dict[str, tuple[tuple, float]] = {}

    def to(self, address: str) -> list[SentMail]:
        return [m for m in self.sent if m.to == address]

    def last(self) -> SentMail:
        return self.sent[-1]

    def became(self, event: str, mail: SentMail | None = None) -> None:
        """What became of a mail (the last one that was sent)."""
        mail = mail or self.sent[-1]
        self._events[mail.id] = event
        if event in ("bounced", "complained"):
            self.held.add(mail.to)

    def _ask(self, req: Any) -> bytes:
        method = req.get_method()
        path = urllib.parse.unquote(urllib.parse.urlsplit(req.full_url).path)
        self.asked.append((method, path))
        assert req.full_url.startswith("https://api.resend.com/")
        if self.offline:
            raise urllib.error.URLError("connection refused")
        if self.down:
            raise self._error(req, 500, "internal_server_error")
        if self.only_sends:
            raise self._error(req, 401, "restricted_api_key")
        what, _, name = path.strip("/").partition("/")
        if (method, what, name) == ("GET", "domains", ""):
            return b'{"object": "list", "has_more": false, "data": []}'
        if (method, what) == ("DELETE", "suppressions") and (
                name in self.held):
            self.held.discard(name)
            return b'{"object": "suppression", "deleted": true}'
        mail = next((m for m in self.sent if m.id == name), None)
        if (method, what) == ("GET", "emails") and mail is not None:
            return json.dumps({
                "object": "email", "id": name, "to": [mail.to],
                "subject": mail.subject, "text": mail.text,
                "last_event": self._events.get(name, "delivered")}).encode()
        raise self._error(req, 404, "not_found")

    def __call__(self, req: Any, timeout: float) -> bytes:
        headers = {k.lower(): v for k, v in req.header_items()}
        # Without one: 403, error code 1010 (resend.com/docs/api-reference/
        # introduction), like Cloudflare for Python's default.
        assert headers.get("user-agent") == identity.USER_AGENT, headers
        assert headers.get("authorization", "").startswith("Bearer re_")
        assert 0 < timeout <= 30
        if req.get_method() != "POST":
            return self._ask(req)
        body = json.loads(req.data)
        self.calls.append(body)
        assert req.full_url == "https://api.resend.com/emails"
        key = headers.get("idempotency-key") or ""
        assert 1 <= len(key) <= 256
        self.keys.append(key)
        if self.offline:
            raise urllib.error.URLError("connection refused")
        if self.down:
            raise self._error(req, 500, "internal_server_error")
        refusal, at = self._refused.get(key, (None, 0.0))
        if refusal is None or time.time() - at >= 86400:
            refusal, at = self.refuse, time.time()
        if refusal is not None:
            self._refused[key] = refusal, at
            raise self._error(req, *refusal)
        assert set(body) <= {"from", "to", "subject", "text", "html",
                             "reply_to", "attachments"}, set(body)
        assert body["from"] and body["subject"] and body["text"]
        assert "\n" not in body["subject"] and "\r" not in body["subject"]
        assert isinstance(body["to"], list) and len(body["to"]) == 1
        known = self._keys.get(key)
        if known is not None and time.time() - known[2] < 86400:
            if known[0] != req.data:
                raise self._error(req, 409, "invalid_idempotent_request")
            return json.dumps({"id": known[1]}).encode()
        mail_id = f"mail-{len(self.sent) + 1}"
        self._keys[key] = (req.data, mail_id, time.time())
        self.sent.append(SentMail(
            mail_id, body["to"][0], body["subject"], body["text"],
            body.get("html", ""),
            {a["filename"]: base64.b64decode(a["content"], validate=True)
             for a in body.get("attachments", [])},
            body.get("reply_to"), body["from"], key))
        if body["to"][0] in self.held:
            self._events[mail_id] = "suppressed"
        if self.lose_next:
            self.lose_next = False
            raise urllib.error.URLError("timed out")
        return json.dumps({"id": mail_id}).encode()

    @staticmethod
    def _error(req: Any, status: int, name: str,
               headers: dict | None = None) -> urllib.error.HTTPError:
        body = json.dumps({"statusCode": status, "name": name,
                           "message": "about lena@example.com"})
        return urllib.error.HTTPError(req.full_url, status, name,
                                      headers or {},
                                      io.BytesIO(body.encode()))


# ── a customer ───────────────────────────────────────────────────────


def open_order(user_id: str = "user_a", plan: str = "pro", *,
               at: float | None = None, **fields: Any) -> dict[str, Any]:
    """An order as the click stores it, not paid yet (contracts.order_add
    with every column that must not be empty)."""
    from backend import contract_texts
    at = time.time() if at is None else at
    amount = AMOUNTS[plan]
    page = contract_texts.order_page(plan, amount)
    row = contracts.order_add({
        "user_id": user_id, "kind": "new", "plan": plan,
        "price_id": PRICES[plan], "amount": amount, "currency": "EUR",
        "due": amount, "email": f"{user_id.replace('_', '.')}@example.com",
        "email_norm": f"{user_id.replace('_', '.')}@example.com",
        "token": f"token-{contracts.new_id('t')}", "texts": page,
        "texts_version": page["version"],
        "ticks": {t["key"]: t["text"] for t in page["ticks"]},
        "ordered_at": at, "pay_until": at + 86400, **fields})
    assert row is not None, "this account has another open order"
    return row


def running_contract(api: FakeStripe, user_id: str = "user_a",
                     plan: str = "pro", *, at: float | None = None,
                     notice: bool = True, unlocked: bool = True,
                     name: str | None = "Lena Beispiel", **fields: Any
                     ) -> dict[str, Any]:
    """A customer: ordered, paid, mailed and unlocked at `at` (now), with
    the subscription, its invoice and payment at the fake Stripe. The
    contract row; its order is contracts.order_get(row["order_id"]).
    `notice` / `unlocked` False: paid, but the contract mail isn't out, or
    the plan hasn't started. `fields` go into the order (ticks={})."""
    now = time.time() if at is None else at
    if not api.prices:
        api.sell()
    order = open_order(user_id, plan, at=now, **fields)
    start = int(now)
    sub = api.sub(api._id("sub"), price=PRICES[plan], user=user_id,
                  customer=api._id("cus"), created=start,
                  period_end=_next_month(start),
                  livemode=not accounts.test_mode())
    sub["metadata"]["order"] = order["id"]
    inv = api._bill(sub, "subscription_create")
    inv["created"] = start
    api.events.clear()
    accounts.ensure_user(user_id)
    billing.store_subscription(sub, user_id, now)
    facts = billing.invoice_facts(inv)

    def _do(conn: Any) -> None:
        contracts.lock_tx(conn, user_id=user_id, sub_id=sub["id"])
        contracts.order_move(
            order["id"], "open", "paid", conn=conn, paid_at=now,
            paid_amount=inv["amount_paid"], paid_currency="EUR",
            invoice_id=inv["id"], session_over=True)
        billing._month_tx(conn, sub["id"], facts)
        contracts.contract_note(
            sub["id"], conn=conn, buyer_name=name,
            buyer_email=order["email"], email_norm=order["email_norm"])
        if notice:
            contracts.notice_tx(conn, order["id"], now, "mail")
        if notice and unlocked:
            paid = contracts.order_move(order["id"], "paid", "done",
                                        conn=conn, active_at=now)
            contracts.grant_tx(conn, sub["id"], paid, at=now)
    accounts._tx(_do)
    row = contracts.contract_get(sub["id"])
    assert row is not None
    return row


# ── reading a PDF ────────────────────────────────────────────────────


def pdf_text(data: bytes) -> str:
    """The text of a PDF of ours, page after page, so that a test can look
    for a sentence (white space as single spaces). Good for what
    contract_pdf.render writes, no general reader."""
    objects = {int(m[1]): m[2] for m in re.finditer(
        rb"(\d+) 0 obj\s(.*?)\sendobj", data, re.S)}

    def stream(raw: bytes) -> bytes:
        body = re.search(rb"stream\r?\n(.*?)\r?\n?endstream", raw, re.S)
        if body is None:
            return b""
        out = body[1]
        if b"/ASCII85Decode" in raw:
            out = base64.a85decode(out.strip().removesuffix(b"~>"))
        return zlib.decompress(out) if b"/FlateDecode" in raw else out

    maps: dict[bytes, dict[int, str]] = {}
    for raw in objects.values():
        name = re.search(rb"/Name /(F[\d+]+)", raw)
        cmap = re.search(rb"/ToUnicode (\d+) 0 R", raw)
        if name and cmap:
            table = stream(objects[int(cmap[1])])
            chars: dict[int, str] = {}
            for block in re.findall(rb"beginbfrange(.*?)endbfrange", table,
                                    re.S):
                for lo, _, values in re.findall(
                        rb"<(\w+)> <(\w+)>\s*(<\w+>|\[[^\]]*\])", block):
                    for i, v in enumerate(re.findall(rb"<(\w+)>", values)):
                        chars[int(lo, 16) + i] = bytes.fromhex(
                            v.decode()).decode("utf-16-be")
            for block in re.findall(rb"beginbfchar(.*?)endbfchar", table,
                                    re.S):
                for code, v in re.findall(rb"<(\w+)>\s*<(\w+)>", block):
                    chars[int(code, 16)] = bytes.fromhex(
                        v.decode()).decode("utf-16-be")
            maps[name[1]] = chars
    pages = []
    for raw in objects.values():
        if not re.search(rb"/Type /Page\b(?!s)", raw):
            continue
        content = re.search(rb"/Contents (\d+) 0 R", raw)
        body = stream(objects[int(content[1])]) if content else b""
        out, font = [], b""
        for m in re.finditer(
                rb"/(F[\d+]+) [\d.]+ Tf|\(((?:\\.|[^\\()])*)\) Tj|T\*|Td|Tm",
                body, re.S):
            if m[1]:
                font = m[1]
            elif m[2] is not None:
                codes = re.sub(rb"\\([0-7]{3}|.)", lambda e: bytes([
                    int(e[1], 8) if len(e[1]) == 3
                    else {b"n": 10, b"r": 13, b"t": 9, b"b": 8,
                          b"f": 12}.get(e[1], e[1][0])]), m[2], flags=re.S)
                chars = maps.get(font, {})
                out.append("".join(chars.get(c, chr(c)) for c in codes))
            else:
                out.append(" ")
        pages.append(" ".join("".join(out).split()))
    return "\n".join(pages)
