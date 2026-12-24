"""Changing the plan inside the same subscription (CHANGE; design 7).

A change is an order of its own: its page, its ticks, its click, its mail
with the withdrawal notice, its own 14 days.

    bigger   from now on: a new paid month begins today, the days left of
             the old one are taken off the price. The old plan goes on
             until the payment has succeeded and the customer has the mail
    smaller  from the next month on: Stripe has the new price at once but
             charges nothing now; the contract keeps the plan that was
             paid until the renewal is (contracts.paid_month_tx)

It stays in the subscription Stripe has: a means of payment kept by Link
may only be charged for that one (Stripe's terms, 3.7(b)), and Managed
Payments makes new subscriptions only on its own page.

    upgrade    open ──Stripe has the money──▶ paid ──notice──▶ done
    downgrade  open ──Stripe has the price──▶ booked ──renewal──▶ done

A bigger plan that is paid and hasn't started after a week is undone by
itself, for the whole amount (give_up).

Stripe is asked to change a subscription once per click. When its answer
doesn't come we never ask again on our own but look what became of it
(settle): a charge minutes after "that didn't work" would be a surprise.

What Stripe says this rests on:
    docs.stripe.com/billing/subscriptions/pending-updates
        a change applies only once its invoice is paid; at most 23 hours;
        voiding the invoice drops it; which parameters go with it
    docs.stripe.com/billing/subscriptions/prorations
        the same proration_date in the preview and in the change gives the
        same amount; credits come from the last price that was billed
    docs.stripe.com/billing/subscriptions/billing-cycle
        billing_cycle_anchor[type]=now starts a new month today
    docs.stripe.com/api/subscriptions/update (trial_end: "will always
        overwrite any trials", moves the billing cycle to that moment)
Not tried against a real account yet: design 20, numbers 3, 4 and 7.
"""
from __future__ import annotations

import logging
import time
import urllib.parse
from dataclasses import dataclass, replace
from typing import Any

from fastapi import HTTPException

from backend import (accounts, billing, contract_deps, contract_math,
                     contract_texts, contracts, gone_accounts, identity,
                     mail_texts, mailer, orders, refunds)
from backend.accounts import PLAN_ORDER
from backend.auth import User
from backend.billing import BillingProviderError

# Orders this module moves (contracts.orders_due).
KINDS = ("upgrade", "downgrade")
# Why no change is possible right now (409 change_blocked, `reason`).
BLOCKED = ("ending",      # cancelled: take that back first
           "unpaid",      # a payment is open
           "pending",     # another order isn't settled
           "waiting",     # paid, not unlocked yet
           "credited")    # a change was withdrawn: the days that were
                          # credited for it run first (a bigger plan only)

# How long a change can wait for the bank (Stripe's own limit).
PAY_WINDOW_S = 23 * 3600.0
# A change Stripe knows nothing of by then never got there: our two
# attempts take a minute at most.
LOST_S = 180.0
# A double tap waits this long for the first one's answer.
TWIN_WAIT_S = 8.0
# When the loop looks again: after so many seconds, by the row's `tries`.
_AGAIN_S = (60.0, 120.0, 300.0, 600.0, 1800.0, 3600.0)
# Paid and not started: from then on the owner's business too.
_STUCK_S = 3600.0
# A closed change whose old plan Stripe doesn't take back by then: its
# refund goes without waiting any longer.
_LET_GO_TRIES = 3
# How often all contracts are compared with the prices Stripe has.
_COMPARE_EVERY_S = 3600.0
_COMPARED = "plan_change_compared"


# ── the page ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Offer:
    """A change as it would be ordered now."""
    kind: str
    contract: dict[str, Any]
    item_id: str
    page: dict[str, Any]
    amount: int                 # the new plan's month
    due: int                    # charged at the click
    starts_at: float | None = None                      # smaller
    quote: contract_math.ChangeQuote | None = None      # bigger
    carry: int = 0


def page(user: User, plan: str) -> dict[str, Any]:
    """GET /billing/change: the change page of `plan` for this account
    (contract_texts.upgrade_page / downgrade_page) with the amounts of
    today. For a bigger plan the amount is the one Stripe names for
    exactly this change (_checked): what the page says is what is
    charged."""
    return _offer(user, plan).page


def _blocked(reason: str) -> Exception:
    return contract_deps.refuse(409, "change_blocked", reason=reason)


def _offer(user: User, plan: Any) -> _Offer:
    """What the page and the click ask. The refusals first, those that need
    nobody else before the ones that ask Stripe."""
    if plan not in contract_texts.PLAN_NAMES:
        raise contract_deps.refuse(400, "unknown_plan")
    now = time.time()
    contract = contracts.contract_of(user.id)
    if contract is None:
        raise contract_deps.refuse(409, "no_contract")
    _refuse_blocked(contract)
    booked = contracts.order_booked(user.id)
    if plan in (contract["plan"], (booked or {}).get("plan")):
        raise contract_deps.refuse(409, "same_plan")
    orders.refuse_pause(user.id)
    orders.refuse_sale(plan)
    try:
        sub = _read(contract["subscription_id"], contract["user_id"])
        contract = billing.heard_all(contracts.contract_get(
            contract["subscription_id"]))
        if contract is None or contract["ended_at"] is not None:
            raise contract_deps.refuse(409, "no_contract")
        _refuse_blocked(contract)
        _refuse_out_of_step(contract, sub, booked, now)
        return _priced(user, plan, contract, sub, now)
    except BillingProviderError as e:
        _error(f"the change page: Stripe {e.status}")
        raise contract_deps.refuse(502, "change_failed") from None


def _refuse_blocked(contract: dict[str, Any]) -> None:
    pending = contracts.order_pending(contract["user_id"])
    if contract["plan"] is None or (pending or {}).get("state") == "paid":
        raise _blocked("waiting")
    if contract["ends_at"] is not None:
        raise _blocked("ending")
    if pending is not None:
        raise _blocked("pending")


def _refuse_out_of_step(contract: dict[str, Any], sub: dict[str, Any],
                        booked: dict[str, Any] | None, now: float) -> None:
    """Only a subscription that is paid, and that is where we think it is,
    can be changed for an amount we can name."""
    if sub.get("status") not in ("active", "trialing"):
        raise _blocked("unpaid")
    end = _period_end(sub)
    if (now >= contract["period_end"]
            or end is None or abs(end - contract["period_end"]) > 60):
        # The month is over and its renewal isn't paid yet (Stripe takes
        # about an hour), or it is and we haven't heard.
        raise _blocked("unpaid")
    if (billing.plan_for_price(billing._sub_price_id(sub))
            != (booked or contract)["plan"] or sub.get("pending_update")):
        raise _blocked("pending")       # changed elsewhere, just now


def _priced(user: User, plan: str, contract: dict[str, Any],
            sub: dict[str, Any], now: float) -> _Offer:
    amount = billing.price_cents(plan)
    if amount is None:
        raise contract_deps.refuse(503, "sale_closed", reason="price_unknown")
    item_id = str(billing._first_item(sub).get("id") or "")
    old = contract["plan"]
    if PLAN_ORDER.index(plan) < PLAN_ORDER.index(old):
        starts_at = contract["period_end"]
        return _Offer("downgrade", contract, item_id,
                      contract_texts.downgrade_page(
                          plan, amount, starts_at,
                          contract_math.days_between(now, starts_at)
                          <= contract_math.WITHDRAW_DAYS),
                      amount, 0, starts_at=starts_at)
    if (sub.get("status") == "trialing"
            or any(o["end_reason"] == "withdrawn" and o["active_at"]
                   and o["ended_at"] == contract["period_start"]
                   for o in contracts.orders_of(user.id))):
        # Stripe has billed nothing for these days, or the bigger plan's
        # price, and would credit the wrong amount for them.
        raise _blocked("credited")
    quote = _checked(contract, item_id, plan, contract_math.change_quote(
        old_price=contract["amount"], new_price=amount, now=now,
        period_start=contract["period_start"],
        period_end=contract["period_end"]))
    carry = accounts._tx(lambda conn: _minutes_tx(
        conn, contract, quote.days_used, quote.month_days, now)[0])
    return _Offer("upgrade", contract, item_id,
                  contract_texts.upgrade_page(plan, amount, old, quote,
                                              carry),
                  amount, quote.due, quote=quote, carry=carry)


def _bigger_params(item_id: str, price_id: str, proration_at: float
                   ) -> dict[str, Any]:
    """The change, the same for the preview and for the real thing."""
    return {"items": [{"id": item_id, "price": price_id}],
            "proration_behavior": "always_invoice",
            "billing_cycle_anchor": {"type": "now"},
            "proration_date": int(proration_at)}


def _checked(contract: dict[str, Any], item_id: str, plan: str,
             quote: contract_math.ChangeQuote) -> contract_math.ChangeQuote:
    """The quote with the amount Stripe's preview names
    (docs.stripe.com/api/invoices/create_preview). It rounds a half cent
    its own way, so one cent more or less is its to say; anything else
    means that we and Stripe don't mean the same change: 502
    change_failed, nothing is offered and nothing charged."""
    inv = billing._stripe_request("POST", "/v1/invoices/create_preview", {
        "subscription": contract["subscription_id"],
        "subscription_details": _bigger_params(
            item_id, billing.prices()[plan], quote.proration_at)})
    total, charged = inv.get("total"), inv.get("amount_due")
    if (not isinstance(total, int) or not isinstance(charged, int)
            or abs(total - quote.due) > 1 or charged > total or total < 0
            or str(inv.get("currency") or "").upper() != "EUR"):
        _error(f"the preview of a change says {total} / {charged}, we say "
               f"{quote.due}: not offered")
        raise contract_deps.refuse(502, "change_failed")
    return replace(quote, due=total, credit=quote.price - total)


# ── the click ────────────────────────────────────────────────────────


def place(user: User, body: dict[str, Any]) -> dict[str, Any]:
    """POST /billing/change: the click. {order, url}: `url` only when the
    bank wants an approval (or the card was refused), on Stripe's page.

    The order is stored first, with every sentence and tick; then Stripe
    is asked, once. An order that is still "open" without an address in
    the answer: Stripe hasn't said yet, the loop finds out (settle)."""
    token = orders.page_token(body)
    known = contracts.order_by_token(user.id, token)
    if known is not None:
        return _answer(_twin(known))
    try:
        offer = _offer(user, body.get("plan"))
        ticks = orders.check_click(offer.page, body.get("version"),
                                   body.get("ticks"))
    except HTTPException:
        # The same request can arrive twice at once. What is in the way is
        # then the other one's change, and that is the answer.
        known = contracts.order_by_token(user.id, token)
        if known is None:
            raise
        return _answer(_twin(known))
    address = orders.mail_address(user)
    contract_deps.check_orders(user.id)
    order = accounts._tx(lambda conn: _add_tx(
        conn, offer, ticks, address, token), f"user:{user.id}")
    if order is None:
        known = contracts.order_by_token(user.id, token)
        if known is not None:
            return _answer(_twin(known))
        raise contract_deps.refuse(409, "order_busy")
    try:
        _ask(order, offer.item_id)
        order = settle(order["id"]) or order
    except BillingProviderError as e:
        # Refused for good: _ask has closed it. Else nobody knows yet: the
        # order stays open and the loop looks.
        _error(f"change {order['id']}: Stripe {e.status}")
        order = contracts.order_get(order["id"]) or order
    if order["state"] == "closed" and order["end_reason"] == "failed":
        raise contract_deps.refuse(502, "change_failed")
    return _answer(order)


def _answer(order: dict[str, Any]) -> dict[str, Any]:
    return {"order": orders.public(order),
            "url": order["pay_url"] if order["state"] == "open" else None}


def _twin(order: dict[str, Any]) -> dict[str, Any]:
    """The order a second tap finds, once the first one is through."""
    until = time.monotonic() + TWIN_WAIT_S
    while (order["state"] == "open" and order["pay_url"] is None
           and order["kind"] in KINDS
           and time.time() - order["ordered_at"] < 60
           and time.monotonic() < until):
        time.sleep(0.2)
        order = contracts.order_get(order["id"]) or order
    return order


def _add_tx(conn: Any, offer: _Offer, ticks: dict[str, str], address: str,
            token: str) -> dict[str, Any] | None:
    """Store the click, if the contract still is as the page said: a
    cancellation or a renewal can have come in while Stripe was asked."""
    now = time.time()
    was, quote = offer.contract, offer.quote
    contracts.lock_tx(conn, user_id=was["user_id"],
                      sub_id=was["subscription_id"])
    is_ = contracts.contract_get(was["subscription_id"], conn) or {}
    if any(is_.get(k) != was[k] for k in (
            "plan", "amount", "period_start", "period_end", "ends_at",
            "ended_at")):
        return None
    return contracts.order_add({
        "user_id": was["user_id"], "kind": offer.kind,
        "plan": offer.page["plan"], "from_plan": was["plan"],
        "price_id": billing.prices()[offer.page["plan"]],
        "amount": offer.amount, "currency": "EUR", "due": offer.due,
        "credit": quote.credit if quote else None,
        "credit_days": quote.days_left if quote else None,
        "month_days": quote.month_days if quote else None,
        "carry_minutes": offer.carry if quote else None,
        "proration_at": quote.proration_at if quote else None,
        "email": address, "email_norm": identity.normalize_email(address),
        "token": token, "texts": orders.texts_to_store(offer.page, conn),
        "texts_version": offer.page["version"], "ticks": ticks,
        "ordered_at": now, "pay_until": now + PAY_WINDOW_S,
        "subscription_id": was["subscription_id"],
        "customer_id": was["customer_id"], "effective_at": offer.starts_at,
        "next_at": now + _AGAIN_S[0]}, conn)


def _ask(order: dict[str, Any], item_id: str) -> None:
    """Change the subscription at Stripe. No answer, or an outage: once
    more with the same key, so it is done once at most; then the error
    gets out and the order stays open. A clear no: closed (failed),
    nothing was charged."""
    params: dict[str, Any] = (
        {**_bigger_params(item_id, order["price_id"], order["proration_at"]),
         "payment_behavior": "pending_if_incomplete"}
        if order["kind"] == "upgrade" else
        {"items": [{"id": item_id, "price": order["price_id"]}],
         "proration_behavior": "none"})
    params["metadata"] = {"change": order["id"]}
    path = _sub_path(order["subscription_id"])
    key = billing.request_key("change", order["id"])
    for last in (False, True):
        started = time.time()
        try:
            sub = billing._stripe_request("POST", path, params, timeout=25.0,
                                          key=key)
            break
        except BillingProviderError as e:
            if e.outage or e.status == 409:
                if last:
                    raise
                continue
            contracts.order_move(order["id"], "open", "closed",
                                 end_reason="failed", session_over=True)
            raise
    billing.store_subscription(sub, order["user_id"], started)
    if order["kind"] == "upgrade":
        # Which invoice it was: settle reads it, and shut has to void it if
        # a declaration closed the order in this moment.
        inv = billing._obj_id(sub.get("latest_invoice"))
        if inv and _is_change_of(billing.fetch_invoice(inv), order):
            contracts.order_note(order["id"], where={"invoice_id": None},
                                 invoice_id=inv)


# ── what became of it ────────────────────────────────────────────────


def settle(order_id: str) -> dict[str, Any] | None:
    """Read at Stripe what became of an open change and move it: paid,
    booked, still waiting for the bank, or closed because it wasn't
    approved in time. The order as it is then. Called by the click, the
    events, the loop and by a declaration before it decides. Raises
    BillingProviderError while Stripe doesn't answer."""
    order = contracts.order_get(order_id)
    if order is None or order["kind"] not in KINDS:
        return order
    if order["state"] == "open":
        sub = _read(order["subscription_id"], order["user_id"])
        if order["kind"] == "upgrade":
            orders.heard(order_id, _settle_bigger(order, sub))
        else:
            _settle_smaller(order, sub)
            orders.heard(order_id, False)
        order = contracts.order_get(order_id)
    if (order is not None and order["state"] == "closed"
            and order["session_over"] is None):
        # A declaration closed it while Stripe was at it.
        shut(order)
        order = contracts.order_get(order_id)
    return order


def _settle_bigger(order: dict[str, Any], sub: dict[str, Any]) -> bool:
    """True when nobody has paid it, and somebody still can."""
    inv = _change_invoice(order)
    if inv is None:
        if time.time() - order["ordered_at"] >= LOST_S:
            _close(order, "failed")
        return False
    status = str(inv.get("status") or "")
    if status == "open":
        gone = (not sub.get("pending_update")
                and billing._sub_price_id(sub) != order["price_id"])
        if gone or time.time() >= (order["pay_until"] or 0) + 60:
            # Nobody approved it in time (Stripe voids it by itself then),
            # or a later change threw it out.
            inv = _void(order, inv)
            status = str(inv.get("status") or "")
        else:
            _waits(order, sub, inv)
            return True
    if status == "paid":
        _paid(order, billing.invoice_facts(inv))
    elif status in ("void", "uncollectible"):
        _close(order, "unpaid")
    return False


def _waits(order: dict[str, Any], sub: dict[str, Any], inv: dict[str, Any]
           ) -> None:
    """The bank wants an approval, or the card was refused: the old plan
    goes on, the customer gets the address of Stripe's page (mail 1),
    once."""
    url = str(inv.get("hosted_invoice_url") or "")
    if order["pay_url"] or not url.startswith("https://"):
        return
    ends = accounts.parse_ts((sub.get("pending_update") or {})
                             .get("expires_at"))
    until = min(ends or order["pay_until"], order["pay_until"])
    mail = mail_texts.order_received({**order, "pay_url": url,
                                      "pay_until": until})

    def _do(conn: Any) -> None:
        got = contracts.order_note(
            order["id"], conn=conn, where={"state": "open", "pay_url": None},
            pay_url=url, pay_until=until, invoice_id=billing._obj_id(inv))
        if got is None:
            return
        try:
            mailer.enqueue_tx(
                conn, "order_received", got["email"] or "", mail,
                key=f"received:{got['id']}", user_id=got["user_id"],
                order_id=got["id"])
        except mailer.MailRefused as e:
            # The page itself has the address of the approval.
            _error(f"change {got['id']}: the mail order_received can't be "
                   f"sent ({e})")
    accounts._tx(_do)
    billing._guarded("mail", lambda: orders.send_received(order["id"]))


def _paid(order: dict[str, Any], facts: billing.InvoiceFacts) -> None:
    """Stripe has the money: `open` → `paid`, and mail 3 out of the same
    transaction. The new plan starts when the mail service has taken it
    (mailer.unlock → unlock)."""
    now = time.time()
    if order["ticks"] and facts.amount_paid > order["due"]:
        _error(f"change {order['id']} cost {facts.amount_paid} cents, the "
               f"page said {order['due']}")
    contract = contracts.contract_get(order["subscription_id"]) or {}
    fields: dict[str, Any] = {
        "invoice_id": facts.id, "paid_at": now,
        "paid_amount": facts.amount_paid,
        "paid_currency": facts.currency or order["currency"],
        "effective_at": facts.start, "session_over": True}
    if facts.start is not None and contract.get("period_start"):
        fields["carry_minutes"] = accounts._tx(lambda conn: _minutes_tx(
            conn, contract, *_days(order), facts.start)[0])
    made = orders.papers({**order, **fields, "state": "paid"}, contract)

    def _do(conn: Any) -> None:
        contracts.lock_tx(conn, user_id=order["user_id"],
                          sub_id=order["subscription_id"])
        got = contracts.order_move(
            order["id"], "open", "paid", conn=conn, tries=0,
            next_at=now + _AGAIN_S[0], **fields)
        if got is not None:
            _drop_booked_tx(conn, got)
            orders.papers_tx(conn, got, made)
    accounts._tx(_do)
    billing._guarded("mail", lambda: orders.send_contract(order["id"]))


def _settle_smaller(order: dict[str, Any], sub: dict[str, Any]) -> None:
    """Stripe has the smaller price: `open` → `booked`, and mail 3. It
    starts with the renewal Stripe names, not with the one the page
    named: a month can have ended in between."""
    if (billing._sub_price_id(sub) != order["price_id"]
            or (sub.get("metadata") or {}).get("change") != order["id"]):
        if time.time() - order["ordered_at"] >= LOST_S:
            _close(order, "failed")
        return
    starts_at = _period_end(sub) or order["effective_at"]
    contract = contracts.contract_get(order["subscription_id"]) or {}
    made = orders.papers({**order, "effective_at": starts_at,
                          "state": "booked"}, contract)

    def _do(conn: Any) -> None:
        contracts.lock_tx(conn, user_id=order["user_id"],
                          sub_id=order["subscription_id"])
        if contracts.order_get(order["id"], conn)["state"] != "open":
            return
        _drop_booked_tx(conn, order)
        got = contracts.order_move(
            order["id"], "open", "booked", conn=conn, tries=0,
            # The loop looks once more: at a mail that couldn't be made.
            next_at=time.time() + _AGAIN_S[0],
            effective_at=starts_at, session_over=True)
        orders.papers_tx(conn, got, made)
        is_ = contracts.contract_get(order["subscription_id"], conn) or {}
        if is_.get("plan") == order["plan"]:
            # The renewal was faster than we were.
            contracts.order_move(order["id"], "booked", "done", conn=conn,
                                 active_at=time.time())
    accounts._tx(_do)
    billing._guarded("mail", lambda: orders.send_contract(order["id"]))


def _drop_booked_tx(conn: Any, order: dict[str, Any]) -> None:
    """A later change takes the place of a smaller plan that was booked
    (one per account: the index orders_one_booked)."""
    booked = contracts.order_booked(order["user_id"], conn)
    if booked is not None and booked["id"] != order["id"]:
        contracts.order_move(booked["id"], "booked", "closed", conn=conn,
                             end_reason="replaced")


def _close(order: dict[str, Any], reason: str) -> None:
    contracts.order_move(order["id"], "open", "closed", end_reason=reason,
                         session_over=True)


# ── the new plan starts ──────────────────────────────────────────────


def unlock(order_id: str) -> bool:
    """A paid upgrade starts once the customer has its mail (or the PDF):
    `paid` → `done`, contracts.grant_tx with the new plan and its month,
    and the minutes used beyond the days paid for (contract_math.
    carried_minutes), all in one transaction. True when it is done (now or
    before). For a booked smaller plan there is nothing to start: True."""
    def _do(conn: Any) -> bool:
        order = contracts.order_get(order_id, conn)
        if order is None or order["kind"] not in KINDS:
            return False
        contracts.lock_tx(conn, user_id=order["user_id"],
                          sub_id=order["subscription_id"])
        order = contracts.order_get(order_id, conn)
        if order["state"] in ("booked", "done"):
            return True
        contract = contracts.contract_get(order["subscription_id"], conn)
        if (order["state"] != "paid" or order["notice_at"] is None
                or contract is None or contract["ended_at"] is not None
                or gone_accounts.in_tx(conn, order["user_id"])):
            return False                    # (as orders.unlock)
        now = time.time()
        carried = _start_minutes_tx(conn, order, contract)
        contracts.grant_tx(conn, order["subscription_id"], order, at=now,
                           start=order["effective_at"])
        contracts.case_settled("not_unlocked", order_id, conn=conn)
        return contracts.order_move(order_id, "paid", "done", conn=conn,
                                    active_at=now, **carried) is not None
    order = contracts.order_get(order_id)
    if order is None:
        return False
    return accounts._tx(_do, f"user:{order['user_id']}")


def _days(order: dict[str, Any]) -> tuple[int, int]:
    """(days used of the old month, its days), as they were priced."""
    return (order["month_days"] - order["credit_days"], order["month_days"])


def _minutes_tx(conn: Any, contract: dict[str, Any], days_used: int,
                month_days: int, new_start: float) -> tuple[int, float]:
    """What a new month from `new_start` takes over of the old one:
    (whole minutes used beyond the days that are paid for, seconds the
    owner gave back that weren't needed). Minutes given back are used
    before any are carried: they made up for an outage, a change of plan
    must not take them away again."""
    old = contract["period_start"]
    user = contract["user_id"]
    used = (accounts._used_tx(conn, user, old)
            - accounts._used_tx(conn, user, new_start))
    given = (contracts.credit_seconds_tx(conn, user, old)
             - contracts.credit_seconds_tx(conn, user, new_start))
    quota = accounts.PLAN_MINUTES[contract["plan"]]
    carry = contract_math.carried_minutes(max(0.0, used - given), quota,
                                          days_used, month_days)
    fair = contract_math.fair_minutes(quota, days_used, month_days)
    return carry, max(0.0, given - max(0.0, used - fair * 60))


def _start_minutes_tx(conn: Any, order: dict[str, Any],
                      contract: dict[str, Any]) -> dict[str, Any]:
    """The minutes rule at the start of the new plan (design 7.5), as rows
    that count in its month; what the order notes of it.

    A new month from today: the minutes used beyond the paid days are
    carried. Uploads made since it began count in it by their own date.
    The old month goes on (only a change made at Stripe or Link does
    that): the limit for it is mixed, the old quota for the days that are
    over and the new one for the rest."""
    user = order["user_id"]
    start = order["effective_at"]
    if start is not None:
        carry, given = _minutes_tx(conn, contract, *_days(order), start)
        _usage_tx(conn, f"carry:{order['id']}", user, carry * 60.0, start)
        if given >= 1:
            _credit_tx(conn, user, given, start, order["id"])
        return {"carry_minutes": carry}
    used, of = _days(order)
    more = (accounts.PLAN_MINUTES[order["plan"]]
            - accounts.PLAN_MINUTES[contract["plan"]])
    _usage_tx(conn, f"carry:{order['id']}", user,
              round(more * used / of) * 60.0, contract["period_start"])
    return {"carry_minutes": 0}


def _usage_tx(conn: Any, row_id: str, user_id: str, seconds: float,
              at: float) -> None:
    """Minutes that count without a video. In `usage`, so that they are in
    every sum there is (accounts._used_tx)."""
    if seconds > 0:
        conn.execute(
            "INSERT INTO usage (job_id, user_id, seconds_billed, created_at, "
            "period_start, note) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (job_id) DO NOTHING",
            (row_id, user_id, seconds, accounts.ts(at), accounts.ts(at),
             "plan change"))


def _credit_tx(conn: Any, user_id: str, seconds: float, at: float,
               order_id: str) -> None:
    """Minutes the owner gave back go along into the new month."""
    contracts._insert(conn, "minute_credits", {
        "id": contracts.new_id("c"), "user_id": user_id, "seconds": seconds,
        "period": "now", "reason": "plan change", "created_by": order_id,
        "created_at": time.time(), "applied_at": at})


# ── what isn't wanted any more ───────────────────────────────────────


def shut(order: dict[str, Any]) -> bool:
    """A change that waited for the bank was closed by a declaration
    (orders.shut): void its invoice, so that nobody can approve it any
    more. If somebody did in the same moment, everything goes back: the
    money and the old plan at Stripe. True when that is settled."""
    order = contracts.order_get(order["id"]) or order
    if order["session_over"]:
        return True
    if order["state"] != "closed":
        return False
    if order["paid_at"] is None and order["kind"] == "upgrade":
        inv = _change_invoice(order)
        if inv is not None and inv.get("status") in ("open", "draft"):
            inv = _void(order, inv)
        if inv is None and time.time() - order["ordered_at"] < LOST_S:
            _later(order)
            return False
        if inv is None or inv.get("status") != "paid":
            if inv is not None and inv.get("status") in ("open", "draft"):
                _later(order)
                return False
            _over(order["id"])
            return True
        order = _paid_too_late(order, billing.invoice_facts(inv))
    elif (order["kind"] == "downgrade"
          and time.time() - order["ordered_at"] < LOST_S
          and not _has_change(order)):
        _later(order)
        return False
    elif (order["end_reason"] == contracts.NEVER_STARTED
          and order["invoice_id"]):
        # Its contract ended first, whatever ended it (contracts.end_tx).
        accounts._tx(lambda conn: refunds.rest_tx(
            conn, order, order["invoice_id"], order["paid_amount"] or 0))
    return _bring_back(order)


def _later(order: dict[str, Any]) -> None:
    contracts.order_note(order["id"], where={"next_at": None},
                         next_at=time.time() + _AGAIN_S[0])


def _over(order_id: str) -> None:
    contracts.case_settled("stripe_failed", order_id)
    contracts.order_note(order_id, where={"state": "closed"},
                         session_over=True, next_at=None)


def _has_change(order: dict[str, Any]) -> bool:
    sub = _read(order["subscription_id"], order["user_id"])
    return (sub.get("metadata") or {}).get("change") == order["id"]


def _paid_too_late(order: dict[str, Any], facts: billing.InvoiceFacts
                   ) -> dict[str, Any]:
    """Paid in the moment it was closed: note that and plan the whole
    amount to go back, in one transaction. It leaves once Stripe has the
    old plan again (_bring_back)."""
    now = time.time()

    def _do(conn: Any) -> dict[str, Any]:
        contracts.lock_tx(conn, user_id=order["user_id"],
                          sub_id=order["subscription_id"])
        got = contracts.order_note(
            order["id"], conn=conn, where={"paid_at": None}, paid_at=now,
            invoice_id=facts.id, paid_amount=facts.amount_paid,
            paid_currency=facts.currency or order["currency"], next_at=now
        ) or contracts.order_get(order["id"], conn)
        refunds.plan_tx(conn, order=got, amount=got["paid_amount"],
                        reason="late_payment", wait=True)
        return got
    return accounts._tx(_do)


def _bring_back(order: dict[str, Any]) -> bool:
    """A closed change Stripe has carried out: the plan the contract grants
    again at Stripe, without a charge, up to the end of the contract's
    month; then the money that waited for that goes, also when Stripe
    refuses the old plan. True when Stripe has it. Every step may be
    repeated."""
    contract = contracts.contract_get(order["subscription_id"])
    if contract is not None and contract["ended_at"] is None:
        try:
            _restore(order, contract, time.time())
        except BillingProviderError as e:
            if not e.outage or order["tries"] >= _LET_GO_TRIES:
                _let_go(order)
            raise
    _over(order["id"])
    _let_go(order)
    return True


def _let_go(order: dict[str, Any]) -> None:
    """The money of a change that is undone goes back. It is owed whether or
    not Stripe takes the old plan back; that is for the loop and, after an
    hour, the owner (_step)."""
    for refund in contracts.refunds_of(order["id"]):
        if refund["state"] == "waiting":
            refunds.release(refund["id"])


def _restore(order: dict[str, Any], contract: dict[str, Any], now: float
             ) -> None:
    """The subscription as the contract is. The end of its month is set as
    the end of a trial: that is Stripe's way to charge nothing until then
    and the month's price from then on, without a proration
    (docs.stripe.com/api/subscriptions/update, trial_end)."""
    sub = _read(order["subscription_id"], order["user_id"])
    if sub.get("status") in billing._OVER:
        return
    booked = contracts.order_booked(order["user_id"])
    price = (booked or contract)["price_id"] or billing.prices()[
        (booked or contract)["plan"]]
    params: dict[str, Any] = {}
    if billing._sub_price_id(sub) != price:
        params["items"] = [{"id": billing._first_item(sub).get("id"),
                            "price": price}]
    end = contract["period_end"]
    if (order["kind"] == "upgrade" and end
            and abs((_period_end(sub) or 0) - end) > 60):
        params["trial_end"] = int(max(end, now + 3600))
        if contract["ends_at"] is not None:
            # Cancelled: the end stays where the customer put it.
            params["cancel_at_period_end"] = True
    if not params:
        return
    started = time.time()
    sub = billing._stripe_request(
        "POST", _sub_path(order["subscription_id"]),
        {**params, "proration_behavior": "none", "metadata": {"change": ""}},
        key=billing.request_key("change-back", order["id"],
                                order["tries"] + 1))
    billing.store_subscription(sub, order["user_id"], started)


def undo_booked(order_id: str) -> bool:
    """A booked smaller plan was withdrawn: the old price back at Stripe
    (nothing is charged), `booked` → `closed` (withdrawn). True when it is
    done; it may be called again until then."""
    order = contracts.order_get(order_id)
    if order is None or order["state"] == "closed":
        return True
    if order["state"] == "done":
        # It began before we got to it (Stripe was down over the renewal):
        # that needs a hand.
        contracts.case_add("change_withdrawn", key=order_id,
                           user_id=order["user_id"], order_id=order_id,
                           subscription_id=order["subscription_id"])
        return True
    if order["state"] != "booked":
        return False
    contract = contracts.contract_get(order["subscription_id"])
    if contract is not None and contract["ended_at"] is None:
        sub = _read(order["subscription_id"], order["user_id"])
        if billing._sub_price_id(sub) == order["price_id"]:
            started = time.time()
            try:
                sub = billing._stripe_request(
                    "POST", _sub_path(order["subscription_id"]),
                    {"items": [{"id": billing._first_item(sub).get("id"),
                                "price": contract["price_id"]
                                or billing.prices()[contract["plan"]]}],
                     "proration_behavior": "none",
                     "metadata": {"change": ""}},
                    key=billing.request_key("change-back", order_id,
                                            order["tries"] + 1))
            except BillingProviderError as e:
                if e.status not in (0, 409, 429):
                    # That answer stays with the key for a day, a 500 too
                    # (docs.stripe.com/api/idempotent_requests).
                    contracts.order_note(order_id, tries=order["tries"] + 1)
                raise
            billing.store_subscription(sub, order["user_id"], started)
    return contracts.order_move(order_id, "booked", "closed",
                                end_reason="withdrawn") is not None


def undo_quote(order_id: str, received_at: float) -> dict[str, Any] | None:
    """What withdrawing a bigger plan on `received_at` comes to, for the
    owner's list: {paid, price, kept, back, days, month_days, plan (the
    one that holds again), credit_days}. The share is counted at the new
    plan's price, kept only with the stored tick and the notice. A smaller
    plan that has started costs nobody anything (_numbers). None for
    anything the button can't undo: a change that isn't in force, one that
    kept the old month (made at Stripe or Link)."""
    order = contracts.order_get(order_id)
    if order is None or order["state"] not in ("paid", "done"):
        return None
    return _numbers(order, received_at)


def _numbers(order: dict[str, Any], received_at: float
             ) -> dict[str, Any] | None:
    if order["kind"] == "downgrade":
        # The month was paid at the smaller price and stays paid: the
        # customer has the bigger plan again and pays its price from the
        # next month on. Charging the difference now would be a payment
        # nobody ordered, and paying back and charging anew only moves
        # money about.
        price = _founding_price(order)[1]
        return {"paid": 0, "price": price, "kept": 0, "back": 0, "days": 0,
                "month_days": None, "plan": order["from_plan"],
                "credit_days": 0, "currency": order["currency"]}
    if order["kind"] != "upgrade" or order["effective_at"] is None:
        return None
    start = order["effective_at"]
    end = accounts.add_months(start, 1)
    got = contract_math.withdrawal(
        paid=order["paid_amount"] or 0, price=order["amount"],
        active_at=order["active_at"], received_at=received_at,
        period_start=start, period_end=end,
        may_keep=("start_now" in order["ticks"]
                  and order["notice_at"] is not None))
    return {"paid": got.paid, "price": got.price, "kept": got.kept,
            "back": got.back, "days": got.days, "month_days": got.month_days,
            "plan": order["from_plan"], "credit_days": order["credit_days"],
            "currency": order["paid_currency"] or order["currency"]}


def _founding_price(order: dict[str, Any], conn: Any = None
                    ) -> tuple[str | None, int | None]:
    """(price id, cents) of the plan a change left, as that plan was
    ordered; else what it costs now."""
    was = next((o for o in contracts.orders_of(order["user_id"], conn)
                if o["subscription_id"] == order["subscription_id"]
                and o["active_at"] and o["plan"] == order["from_plan"]
                and o["id"] != order["id"]), None)
    return ((was["price_id"], was["amount"]) if was else
            (billing.prices().get(order["from_plan"]),
             billing.price_cents(order["from_plan"])))


def undo_upgrade(order_id: str, received_at: float,
                 declaration_id: str | None = None, *,
                 why: str = "withdrawn") -> dict[str, Any]:
    """The owner's button for a withdrawn change of plan: the old plan and
    price again. A bigger plan: first for the days that were credited; the
    change's payment back but for the days used (refunds.plan_tx, reason
    change_withdrawn). A smaller one that has started: at once, the paid
    month goes on. The numbers of undo_quote, with `refund` (its id) and
    `next_payment_at` (when the old price is charged next) or, when the
    contract ends before, `plan_ends`.
    By hand at first (decisions.md 2.1): contracts of customers aren't
    changed back on their own. But for a paid change that never started
    (`why` contracts.NEVER_STARTED, give_up): it changed nothing yet.

    Everything of ours is written in one transaction; Stripe follows at
    once or, if it doesn't answer, by the minute loop (shut). Called again
    it changes nothing and gives the same numbers. 409 conflict when the
    contract has moved on since (another change, a renewal, its end): that
    is for the Dashboard."""
    quote = undo_quote(order_id, received_at)
    if quote is None:
        done = _undone(order_id, received_at)
        if done is None:
            raise contract_deps.refuse(409, "conflict")
        return done
    now = time.time()

    def _do(conn: Any) -> dict[str, Any] | None:
        order = contracts.order_get(order_id, conn)
        sub_id = order["subscription_id"]
        contracts.lock_tx(conn, user_id=order["user_id"], sub_id=sub_id)
        order = contracts.order_get(order_id, conn)
        contract = contracts.contract_get(sub_id, conn)
        started = order["state"] == "done"
        if (contract is None or contract["ended_at"] is not None
                or order["state"] not in ("paid", "done")
                or why == contracts.NEVER_STARTED and (
                    started or order["notice_at"] is not None)
                or started and (contract["plan"] != order["plan"]
                                or order["kind"] == "upgrade"
                                and contract["period_start"]
                                != order["effective_at"])):
            return None
        pending = contracts.order_pending(order["user_id"], conn)
        if pending is not None and pending["id"] != order_id:
            return None
        if started:
            _old_plan_tx(conn, order, contract, now)
        closed = contracts.order_move(
            order_id, ("paid", "done"), "closed", conn=conn, ended_at=now,
            end_reason=why, session_over=False, tries=0, next_at=now)
        contracts.case_settled("not_unlocked", order_id, conn=conn)
        contracts.mails_settled(order_id, conn)
        if why == contracts.NEVER_STARTED:
            orders.tell_back_tx(conn, closed, contract)
        refund = refunds.plan_tx(
            conn, order=closed, amount=quote["back"],
            reason=("change_withdrawn" if why == "withdrawn"
                    else "not_started"), declaration_id=declaration_id,
            wait=True) if quote["back"] else None
        return {**quote, "refund": refund and refund["id"],
                **_goes_on(sub_id, conn)}
    out = accounts._tx(_do)
    if out is None:
        out = _undone(order_id, received_at)     # two taps at once
        if out is None:
            raise contract_deps.refuse(409, "conflict")
        return out
    order = contracts.order_get(order_id)
    billing._guarded("plan_change", lambda: shut(order))
    return out


def _undone(order_id: str, received_at: float) -> dict[str, Any] | None:
    """The answer once more, when the button was pressed twice or somebody
    crashed after the first time."""
    order = contracts.order_get(order_id)
    if (order is None or order["end_reason"] != "withdrawn"
            or (order["paid_at"] or order["active_at"]) is None):
        return None
    back = {r["reason"]: r["id"] for r in contracts.refunds_of(order_id)}
    if "late_payment" in back:
        return None                # closed before it was paid: no change
    numbers = _numbers(order, received_at)
    return numbers and {**numbers, "refund": back.get("change_withdrawn"),
                        **_goes_on(order["subscription_id"])}


def _goes_on(sub_id: str, conn: Any = None) -> dict[str, float | None]:
    """How the contract goes on: when its price is charged next, or when it
    ends instead."""
    contract = contracts.contract_get(sub_id, conn)
    ends = contract and (contract["ended_at"] or contract["ends_at"])
    return {"next_payment_at": contract["period_end"]
            if contract is not None and ends is None else None,
            "plan_ends": ends}


def _old_plan_tx(conn: Any, order: dict[str, Any], contract: dict[str, Any],
                 now: float) -> None:
    """The old plan again, for the days that were credited (one at least).
    Its month goes on where it stopped: what had been used in it when the
    bigger plan began counts on; what was used in the bigger plan is paid
    for with that plan's days."""
    sub_id, user = order["subscription_id"], order["user_id"]
    price_id, amount = _founding_price(order, conn)
    plan = {"plan": order["from_plan"], "price_id": price_id,
            "amount": amount, "currency": contract["currency"]}
    if order["kind"] == "downgrade":
        # The bigger plan again, in the month that runs.
        contracts.grant_tx(conn, sub_id, plan, at=now)
        return
    used, of = _days(order)
    old_start = order["proration_at"] - used * contract_math.DAY_S
    before = (accounts._used_tx(conn, user, old_start)
              - accounts._used_tx(conn, user, order["effective_at"]))
    contracts.grant_tx(
        conn, sub_id, plan, at=now, start=now,
        end=now + max(1, order["credit_days"]) * contract_math.DAY_S)
    _usage_tx(conn, f"carry:{order['id']}:back", user, max(0.0, before), now)
    booked = contracts.order_booked(user, conn)
    if booked is not None:
        if (PLAN_ORDER.index(booked["plan"])
                < PLAN_ORDER.index(order["from_plan"])):
            contracts.order_note(
                booked["id"], conn=conn,
                effective_at=contracts.contract_get(sub_id, conn)[
                    "period_end"])
        else:
            contracts.order_move(booked["id"], "booked", "closed", conn=conn,
                                 end_reason="replaced")


# ── changed elsewhere (link.com, the Dashboard) ──────────────────────


def _look_outside(sub_id: str, thorough: bool = False) -> bool:
    """Has somebody changed the plan at Stripe or Link, past our page? Then
    it is a change all the same: an order without ticks (withdrawing it
    returns everything), its mail with the notice, and the case
    outside_change. A bigger plan needs its paid invoice; a smaller one
    starts with the next month, as ours do. True when something was done.

    `thorough` (the hourly comparison): what can't be carried out, a price
    we don't know or a bigger plan nobody has paid for yet, is a case as
    well. An event may just be ahead of its invoice."""
    contract = contracts.contract_get(sub_id)
    if not _differs(contract):
        return False
    sub = _read(sub_id, contract["user_id"])
    contract = contracts.contract_get(sub_id)
    if not _differs(contract) or sub.get("status") in billing._OVER:
        return False
    price_id = billing._sub_price_id(sub)
    plan = billing.plan_for_price(price_id)
    price = billing._price_info(price_id).get("price")
    known = plan in PLAN_ORDER and price is not None
    if known and (PLAN_ORDER.index(plan)
                  < PLAN_ORDER.index(contract["plan"])):
        return _outside_smaller(contract, sub, plan, price_id, price)
    inv = _outside_invoice(contract, price_id) if known else None
    if inv is not None:
        return _outside_bigger(contract, plan, price_id, price, inv)
    return thorough and contracts.case_add(
        "outside_change", key=f"{sub_id}:{price_id}",
        user_id=contract["user_id"], order_id=contract["order_id"],
        subscription_id=sub_id, numbers={"plan": plan, "why": "not_paid" if known
                                     else "price_unknown"})


def _differs(contract: dict[str, Any] | None) -> bool:
    """Does our copy of the subscription have another plan than the
    contract grants, with no change of ours that explains it?"""
    if (contract is None or contract["ended_at"] is not None
            or contract["plan"] is None):
        return False
    sub = accounts.get_subscription(contract["subscription_id"])
    if sub is None or sub["plan"] == contract["plan"]:
        return False
    return not any(
        o["state"] in contracts.PENDING or o["next_at"] is not None
        or (o["state"] == "booked" and o["plan"] == sub["plan"])
        for o in contracts.orders_of(contract["user_id"])
        if o["subscription_id"] == contract["subscription_id"])


def _outside_invoice(contract: dict[str, Any], price_id: str
                     ) -> dict[str, Any] | None:
    ours = {o["invoice_id"] for o in contracts.orders_of(contract["user_id"])}
    return next((i for i in _invoices(contract["subscription_id"])
                 if i.get("status") == "paid" and i.get("id") not in ours
                 and _bills(i, price_id)), None)


def _outside_order(contract: dict[str, Any], kind: str, plan: str,
                   price_id: str, amount: int, page: dict[str, Any],
                   **fields: Any) -> dict[str, Any] | None:
    founding = contracts.order_get(contract["order_id"]) or {}
    email = founding.get("email") or contract["buyer_email"]
    now = time.time()

    def _do(conn: Any) -> dict[str, Any] | None:
        contracts.lock_tx(conn, user_id=contract["user_id"],
                          sub_id=contract["subscription_id"])
        order = contracts.order_add({
            "user_id": contract["user_id"], "kind": kind, "plan": plan,
            "from_plan": contract["plan"], "price_id": price_id,
            "amount": amount, "currency": "EUR", "email": email,
            "email_norm": identity.normalize_email(email or ""),
            "token": contracts.new_id("t"),
            "texts": orders.texts_to_store(page, conn),
            "texts_version": page["version"], "ticks": {},
            "ordered_at": now, "pay_until": now + PAY_WINDOW_S,
            "subscription_id": contract["subscription_id"],
            "customer_id": contract["customer_id"],
            "next_at": now + _AGAIN_S[0], **fields}, conn)
        if order is not None:
            contracts.case_add(
                "outside_change", key=order["id"], user_id=order["user_id"],
                order_id=order["id"], conn=conn,
                subscription_id=order["subscription_id"],
                numbers={"plan": plan, "from_plan": contract["plan"]})
        return order
    return accounts._tx(_do, f"user:{contract['user_id']}")


def _outside_bigger(contract: dict[str, Any], plan: str, price_id: str,
                    amount: int, inv: dict[str, Any]) -> bool:
    facts = billing.invoice_facts(inv)
    at = facts.start or accounts.parse_ts(inv.get("created")) or time.time()
    quote = contract_math.change_quote(
        old_price=contract["amount"], new_price=amount, now=at,
        period_start=contract["period_start"],
        period_end=contract["period_end"])
    quote = replace(quote, due=facts.amount_paid,
                    credit=max(0, amount - facts.amount_paid))
    order = _outside_order(
        contract, "upgrade", plan, price_id, amount,
        contract_texts.upgrade_page(plan, amount, contract["plan"], quote, 0),
        due=quote.due, credit=quote.credit, credit_days=quote.days_left,
        month_days=quote.month_days, proration_at=quote.proration_at,
        invoice_id=facts.id)
    if order is None:
        return False
    _paid(order, facts)
    return True


def _outside_smaller(contract: dict[str, Any], sub: dict[str, Any],
                     plan: str, price_id: str, amount: int) -> bool:
    starts_at = _period_end(sub) or contract["period_end"]
    order = _outside_order(
        contract, "downgrade", plan, price_id, amount,
        contract_texts.downgrade_page(plan, amount, starts_at, True),
        due=0, effective_at=starts_at)
    if order is None:
        return False
    # Stripe's metadata doesn't name it, and doesn't have to.
    _settle_smaller(order, {**sub, "metadata": {"change": order["id"]}})
    return True


def _compare(now: float, until: float) -> int:
    """Once an hour: every running contract whose plan isn't the one of the
    price Stripe has. The event about a change made elsewhere can get
    lost, and the customer would pay for a plan they don't have."""
    last = float(accounts.meta_get(_COMPARED) or 0)
    if 0 <= now - last < _COMPARE_EVERY_S:
        return 0
    accounts.meta_set(_COMPARED, str(int(now)))
    rows = accounts._read(
        "SELECT c.subscription_id FROM contracts c JOIN subscriptions s "
        "ON s.id = c.subscription_id WHERE c.ended_at IS NULL AND "
        "c.test_mode = ? AND c.plan IS NOT NULL AND "
        "(s.plan IS NULL OR s.plan <> c.plan)", (accounts.test_mode(),))
    done = 0
    for row in rows:
        if time.monotonic() >= until:
            break
        done += bool(_one(lambda row=row: _look_outside(
            row["subscription_id"], thorough=True)))
    return done


# ── hooks ────────────────────────────────────────────────────────────


def on_event(etype: str, obj: dict[str, Any], sub_id: str) -> None:
    """An event of Stripe's (billing._wake): an invoice of a change, a
    subscription that changed → settle the account's open change, or see
    whether somebody changed it past our page (_look_outside)."""
    if not sub_id or not etype.startswith(("invoice.",
                                           "customer.subscription.")):
        return
    contract = contracts.contract_get(sub_id)
    if contract is None:
        return
    order = contracts.order_pending(contract["user_id"])
    if (order is not None and order["kind"] in KINDS
            and order["subscription_id"] == sub_id):
        if order["state"] == "open":
            settle(order["id"])
        return
    if etype in ("invoice.paid", "customer.subscription.updated",
                 "customer.subscription.pending_update_applied"):
        _look_outside(sub_id)


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py): open → settle, paid with a
    notice → unlock, closed and not settled at Stripe → shut; and the
    hourly comparison."""
    done = 0
    for order in contracts.orders_due(now, KINDS):
        if time.monotonic() >= until:
            return done
        tries = order["tries"]
        wait = _AGAIN_S[min(tries, len(_AGAIN_S) - 1)]
        if order["state"] == "open" and order["pay_until"] > now:
            wait = min(wait, order["pay_until"] + 61 - now)
        # The next time first: whatever happens now, it comes.
        order = contracts.order_note(
            order["id"], where={"state": order["state"], "tries": tries},
            tries=tries + 1, next_at=now + wait)
        if order is not None:
            done += bool(_one(lambda order=order: _step(order, now)))
    return done + _compare(now, until)


def _one(fn: Any) -> Any:
    """One row's work: a failure stays with it, an outage ends the round."""
    try:
        return fn()
    except BillingProviderError as e:
        if e.outage:
            raise
        _error(f"a change: Stripe {e.status}")
    except Exception as e:
        _error(f"a change failed: {type(e).__name__}")
    return False


def _step(order: dict[str, Any], now: float) -> bool:
    if order["state"] == "open":
        got = settle(order["id"])
        return got is not None and got["state"] != "open"
    if order["state"] == "closed":
        why = "waits"
        try:
            if shut(order):
                return True
        except BillingProviderError as e:
            why = f"stripe_{e.status}"
            raise
        finally:
            left = contracts.order_get(order["id"]) or order
            if (not left["session_over"]
                    and now - (left["ended_at"] or now) >= _STUCK_S):
                contracts.case_add(
                    "stripe_failed", key=order["id"], now=now,
                    user_id=order["user_id"], order_id=order["id"],
                    subscription_id=order["subscription_id"],
                    numbers={"why": why})
        return False
    if order["state"] == "booked" and not orders.make_papers(order["id"]):
        # No mail yet, so the days to withdraw haven't begun. Nothing else
        # waits for it.
        if now - order["ordered_at"] >= _STUCK_S:
            contracts.case_add(
                "mail_failed", key=order["id"], user_id=order["user_id"],
                order_id=order["id"], now=now,
                subscription_id=order["subscription_id"],
                numbers={"kind": "plan_change"})
        return False
    if order["state"] != "paid":
        contracts.order_note(order["id"], where={"state": order["state"]},
                             next_at=None)
        return False
    if order["notice_at"] is None:
        if (now - order["paid_at"] >= orders.GIVE_BACK_S
                and give_up(order)):
            return True
        orders.make_papers(order["id"])
    elif unlock(order["id"]):
        return True
    if now - order["paid_at"] >= _STUCK_S:
        orders.late_case(order, now)
    return False


def give_up(order: dict[str, Any]) -> bool:
    """Paid, and the change never started: after a week, or because the owner
    says so. The old plan goes on as if nothing had been, and all that was
    paid for the change goes back (undo_upgrade). False when it has just
    started, or can't be undone here (changed at Stripe or Link,
    undo_quote): that stays on the owner's list."""
    try:
        undo_upgrade(order["id"], time.time(), why=contracts.NEVER_STARTED)
    except HTTPException:
        return False
    print(f"[contracts] change {order['id']} never started: the old plan "
          "goes on", flush=True)
    return True


# ── reading Stripe ───────────────────────────────────────────────────


def _sub_path(sub_id: str) -> str:
    return f"/v1/subscriptions/{urllib.parse.quote(sub_id, safe='')}"


def _read(sub_id: str, user_id: str) -> dict[str, Any]:
    """The subscription as Stripe has it, stored on the way."""
    started = time.time()
    sub = billing.fetch_subscription(sub_id)
    billing.store_subscription(sub, user_id, started)
    return sub


def _period_end(sub: dict[str, Any]) -> float | None:
    return accounts.parse_ts(
        billing._first_item(sub).get("current_period_end"))


def _invoices(sub_id: str) -> list[dict[str, Any]]:
    """Its invoices for changes, the newest first."""
    got = billing._stripe_request("GET", "/v1/invoices", {
        "subscription": sub_id, "limit": 20})
    return [i for i in got.get("data") or [] if isinstance(i, dict)
            and i.get("billing_reason") == "subscription_update"]


def _bills(inv: dict[str, Any], price_id: str) -> bool:
    """Does it charge for this price (a credit for it doesn't count)?"""
    return any(
        isinstance(line, dict) and (line.get("amount") or 0) > 0
        and billing._obj_id(((line.get("pricing") or {}).get(
            "price_details") or {}).get("price")) == price_id
        for line in (inv.get("lines") or {}).get("data") or [])


def _is_change_of(inv: dict[str, Any], order: dict[str, Any]) -> bool:
    """The invoice of this very change: for its price, made since the click
    (Stripe's clock and ours may differ a little)."""
    return (inv.get("billing_reason") == "subscription_update"
            and (accounts.parse_ts(inv.get("created")) or 0)
            >= order["ordered_at"] - 120 and _bills(inv, order["price_id"]))


def _change_invoice(order: dict[str, Any]) -> dict[str, Any] | None:
    """The invoice the change made, or None: none yet, or Stripe never got
    the call. An earlier change to the same plan has its own order."""
    if order["invoice_id"]:
        return billing.fetch_invoice(order["invoice_id"])
    others = {o["invoice_id"] for o in contracts.orders_of(order["user_id"])
              if o["id"] != order["id"]}
    inv = next((i for i in _invoices(order["subscription_id"])
                if i.get("id") not in others and _is_change_of(i, order)),
               None)
    if inv is not None:
        contracts.order_note(order["id"], where={"invoice_id": None},
                             invoice_id=billing._obj_id(inv))
    return inv


def _void(order: dict[str, Any], inv: dict[str, Any]) -> dict[str, Any]:
    """Make it unpayable; the invoice afterwards. Stripe refuses one that
    isn't open any more: it was paid, or is void."""
    try:
        return billing.void_invoice(
            inv["id"], billing.request_key("change-void", order["id"],
                                           order["tries"] + 1))
    except BillingProviderError as e:
        if e.outage:
            raise
        return billing.fetch_invoice(inv["id"])


def _error(line: str) -> None:
    """Our own ids, numbers and codes only."""
    print(f"[contracts] {line}", flush=True)
    logging.getLogger("backend.contracts").error(f"[contracts] {line}")
