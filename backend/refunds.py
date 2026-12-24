"""Money back: written down in the transaction that decides it, sent to
Stripe after it, and repeated until Stripe says where it is.

    waiting    the subscription still has to end first: a part of the
               price back ends nothing at Stripe, the plan would run on
    planned    may go (next_at: when to try next)
    sending    claimed (contracts.refund_claim)
    pending    Stripe has it and waits, e.g. for our balance to cover it
               (up to 45 days, docs.stripe.com/refunds)
    done       on its way to the customer
    covered    not needed: Link gave the money back first
    failed     Stripe refused, or the bank sent it back: a case for the
               owner

Never more goes back than was paid and hasn't come back yet, whoever sent
that. A refund carries our id in its metadata, so a repeat finds the one
that exists instead of making a second; keys alone don't do that, Stripe
forgets them after a day.

Design 8.4; docs.stripe.com/refunds, /api/refunds/create, /list, /object.
Logs name a refund by our id and say a code, nothing else.
"""
from __future__ import annotations

import logging
import time
import urllib.parse
from typing import Any

from backend import accounts, billing, contracts

# Why money goes back (refunds.reason).
REASONS = ("withdrawal",        # a contract withdrawn in time
           "change_withdrawn",  # a change to a bigger plan withdrawn
           "late_payment",      # paid after the order had ended
           "double_order",      # paid although another contract runs
           "after_end",         # charged after a declared end
           "not_started",       # paid, and over before it started
           "owner")             # decided on the dashboard


def plan_tx(conn: Any, *, order: dict[str, Any], amount: int, reason: str,
            declaration_id: str | None = None,
            invoice_id: str | None = None, wait: bool = False
            ) -> dict[str, Any] | None:
    """Write down that `amount` cents of an invoice go back: the order's own
    invoice, or `invoice_id` (a renewal). With `wait` it stays put until
    release(), which whoever ends the subscription calls; else the loop
    sends it, or run() at once.

    Planning the same thing again (same order, invoice, reason and
    declaration: an event that came twice, a step that is repeated) gives
    the refund that exists. None for an amount of 0: nothing goes back."""
    if reason not in REASONS:
        raise ValueError(f"no reason {reason!r}")
    invoice = invoice_id or order["invoice_id"]
    if not invoice:
        raise ValueError("a refund needs the invoice that was paid")
    if invoice == order["invoice_id"] and order["paid_amount"] is not None:
        amount = min(amount, order["paid_amount"])
    if amount <= 0:
        return None
    # After the caller's own locks (contracts.lock_tx).
    accounts._xact_lock(conn, f"refund:{invoice}")
    twin = next((r for r in contracts.refunds_of(order["id"], conn)
                 if (r["invoice_id"], r["reason"], r["declaration_id"])
                 == (invoice, reason, declaration_id)), None)
    if twin is not None:
        return twin
    return contracts.refund_add_tx(conn, {
        "order_id": order["id"], "declaration_id": declaration_id,
        "user_id": order["user_id"], "test_mode": order["test_mode"],
        "reason": reason, "invoice_id": invoice, "amount": int(amount),
        "currency": order["paid_currency"] or order["currency"],
        "state": "waiting" if wait else "planned",
        **({"next_at": None} if wait else {})})


def rest_tx(conn: Any, order: dict[str, Any], invoice_id: str, paid: int
            ) -> None:
    """Write down that a whole payment goes back, of an order nobody got
    anything for: `paid` cents, less what was planned before (the owner's
    button, a withdrawal). It waits for release()."""
    accounts._xact_lock(conn, f"refund:{invoice_id}")
    before = sum(r["amount"] for r in contracts.refunds_of(order["id"], conn)
                 if r["invoice_id"] == invoice_id)
    if paid > before:
        plan_tx(conn, order=order, amount=paid - before, reason="not_started",
                invoice_id=invoice_id, wait=True)


def release(refund_id: str) -> str:
    """The subscription has ended: a refund that waited for that may go, now.
    Its state afterwards. For one that isn't waiting: run() as it is."""
    if contracts.refund_move(refund_id, "waiting", "planned",
                             next_at=time.time()) is not None:
        contracts.case_settled("refund_failed", f"{refund_id}:waiting")
    return run(refund_id)


def run(refund_id: str) -> str:
    """Send a planned refund now, or ask how one is that Stripe has; its
    state afterwards. Safe to call at any time and by several at once: one
    claims it, the others read. What fails for now the minute loop
    repeats."""
    try:
        return _run(refund_id)
    except billing.BillingProviderError:
        return _state(refund_id)


def _state(refund_id: str) -> str:
    refund = contracts.refund_get(refund_id)
    return refund["state"] if refund else "failed"


def _run(refund_id: str) -> str:
    """run(); lets a silent Stripe through (BillingProviderError.outage)
    after writing down when to try again."""
    refund = contracts.refund_get(refund_id)
    if refund is None:
        return "failed"
    now = time.time()
    if refund["state"] == "pending":
        contracts.refund_move(refund_id, "pending", "pending",
                              next_at=now + _PENDING_S)
        return _settle(refund, _read(refund["stripe_refund"]))
    if refund["state"] not in ("planned", "sending"):
        return refund["state"]
    claimed = contracts.refund_claim(refund_id, now)
    if claimed is None:
        return _state(refund_id)
    try:
        return _send(claimed)
    except billing.BillingProviderError as e:
        later = time.time() + _wait(claimed)
        # No answer, or not looked at: the next try carries the same key
        # and Stripe knows it again. After any other answer that key only
        # gives the same answer, so the next try has the next one.
        same_key = e.status in (0, 409, 429)
        if e.outage or e.status == 409:
            contracts.refund_move(
                refund_id, "sending", "planned", next_at=later,
                locked_until=None, failure=str(e.status),
                tries=claimed["tries"] - (1 if same_key else 0))
            if e.outage:
                raise
            return _state(refund_id)
        return _failed(claimed, f"stripe_{e.status}")
    except Exception:
        # A bug of ours, not an answer: the claim must not hang.
        contracts.refund_move(refund_id, "sending", "planned",
                              next_at=time.time() + _wait(claimed),
                              locked_until=None, failure="error")
        raise


def _wait(refund: dict[str, Any]) -> float:
    """Until the next try: every minute at first, then ever more slowly. At
    least a minute, so that a call whose answer got lost is through and
    shows up in Stripe's list by then."""
    age = time.time() - refund["created_at"]
    return 60.0 if age < 600 else 300.0 if age < 7200 else 3600.0


# How often a refund that waits at Stripe is read again; refund.updated
# usually says it first.
_PENDING_S = 6 * 3600.0
# What gives no money back (docs.stripe.com/api/refunds/object: status).
_DEAD = ("failed", "canceled")


def _read(stripe_refund: str) -> dict[str, Any]:
    return billing._stripe_request(
        "GET", f"/v1/refunds/{urllib.parse.quote(stripe_refund, safe='')}")


def _refunds_at_stripe(payment_intent: str) -> list[dict[str, Any]]:
    """What went back of a payment, whoever sent it, newest first
    (docs.stripe.com/api/refunds/list)."""
    resp = billing._stripe_request("GET", "/v1/refunds", {
        "payment_intent": payment_intent, "limit": 100})
    return [r for r in resp.get("data") or [] if isinstance(r, dict)]


def _left(payment: billing.Payment, listed: list[dict[str, Any]]) -> int:
    """Cents of a payment that haven't gone back yet."""
    back = sum(int(r.get("amount") or 0) for r in listed
               if r.get("status") not in _DEAD)
    return max(0, payment.amount - back)


def _still_due(refund: dict[str, Any], payment: billing.Payment,
               listed: list[dict[str, Any]]) -> int:
    """How much of a planned refund still has to go. What somebody else
    (Link's support, the Dashboard) gave back of the payment counts
    towards what a withdrawal owes: the customer gets the sum they are
    due, once. Other reasons name an amount of their own. Never more than
    is left."""
    amount = refund["amount"]
    if refund["reason"] in ("withdrawal", "change_withdrawn"):
        amount -= sum(int(r.get("amount") or 0) for r in listed
                      if r.get("status") not in _DEAD
                      and not (r.get("metadata") or {}).get("refund"))
    return min(amount, _left(payment, listed))


def _send(refund: dict[str, Any]) -> str:
    """A claimed refund ("sending") to Stripe. Looks first, always: our own
    from a try whose answer got lost is taken over, and never more than
    is still due (_still_due) is sent."""
    payment = billing.invoice_payment(refund["invoice_id"])
    if payment is None:
        return _failed(refund, "no_payment")
    contracts.refund_move(refund["id"], "sending", "sending",
                          payment_intent=payment.payment_intent)
    amount = None
    while True:
        listed = _refunds_at_stripe(payment.payment_intent)
        ours = next((r for r in listed if r.get("status") not in _DEAD
                     and (r.get("metadata") or {}).get("refund")
                     == refund["id"]), None)
        if ours is not None:
            return _settle(refund, ours)
        before, amount = amount, _still_due(refund, payment, listed)
        if amount <= 0:
            return _moved(refund, "covered", next_at=None,
                          settled_at=time.time())
        try:
            # docs.stripe.com/api/refunds/create
            sent = billing._stripe_request("POST", "/v1/refunds", {
                "payment_intent": payment.payment_intent, "amount": amount,
                "reason": "requested_by_customer",
                "metadata": {"refund": refund["id"],
                             "order": refund["order_id"]}},
                key=billing.request_key(
                    "refund", f"{refund['id']}-{amount}", refund["tries"]))
        except billing.BillingProviderError as e:
            if e.outage or e.status == 409 or amount == before:
                raise
            # Refused: Link may have been faster by a moment. Look once
            # more; only another rest is worth another try.
            listed = _refunds_at_stripe(payment.payment_intent)
            if _still_due(refund, payment, listed) == amount:
                raise
            continue
        # The key of a try whose answer got lost gives that answer once more
        # (docs.stripe.com/api/idempotent_requests), also when the refund it
        # made has failed since.
        known = next((r for r in listed
                      if billing._obj_id(r) == billing._obj_id(sent)), None)
        return _settle(refund, known or sent)


def _settle(refund: dict[str, Any], at_stripe: dict[str, Any]) -> str:
    """Our row as Stripe has the refund now."""
    status = str(at_stripe.get("status") or "")
    fields: dict[str, Any] = {
        "stripe_refund": billing._obj_id(at_stripe),
        "sent_amount": int(at_stripe.get("amount") or 0)}
    if status == "succeeded":
        return _moved(refund, "done", next_at=None, settled_at=time.time(),
                      failure=None, **fields)
    if status == "pending":
        return _moved(refund, "pending", next_at=time.time() + _PENDING_S,
                      **fields)
    # failed, canceled, requires_action (the customer would have to name a
    # bank account): somebody has to look.
    why = at_stripe.get("failure_reason") or status or "unknown"
    return _failed(refund, str(why)[:60], **fields)


def _moved(refund: dict[str, Any], to: str, **fields: Any) -> str:
    """Move a refund that Stripe has decided. An event can have said the
    same in the meantime, so it may come from any state in which money was
    still expected. Once the money is through, nothing of it is left for
    the owner, however often it had failed before."""
    def _do(conn: Any) -> None:
        if contracts.refund_move(
                refund["id"], ("planned", "sending", "pending", "failed",
                               "done"), to, conn=conn, locked_until=None,
                **fields) is not None and to in ("done", "covered"):
            contracts.cases_settled(
                "refund_failed", order_id=refund["order_id"], conn=conn,
                refund_id=refund["id"])
    accounts._tx(_do)
    return _state(refund["id"])


def _failed(refund: dict[str, Any], why: str, **fields: Any) -> str:
    """It won't get there by itself: for the owner's list, in the same
    transaction. Also weeks after it was done. Only while the row still
    names the refund at Stripe that was looked at (`refund`): "again" can
    have come in between, and its new try must not be stopped by what
    became of the last one."""
    def _do(conn: Any) -> bool:
        if contracts.refund_move(
                refund["id"], ("planned", "sending", "pending", "done"),
                "failed", conn=conn,
                where={"stripe_refund": refund["stripe_refund"]},
                failure=why, next_at=None, locked_until=None,
                settled_at=None, **fields) is None:
            return False
        return contracts.case_add(
            "refund_failed", key=f"{refund['id']}:{refund['tries']}",
            user_id=refund["user_id"], order_id=refund["order_id"],
            numbers={"refund_id": refund["id"], "amount": refund["amount"],
                     "currency": refund["currency"], "why": why}, conn=conn)
    if accounts._tx(_do):
        line = f"[contracts] refund {refund['id']} failed: {why}"
        print(line, flush=True)
        logging.getLogger("backend.contracts").error(line)
    return _state(refund["id"])


def _stuck(now: float) -> None:
    """The net under release(): a refund nobody let go for hours, whatever
    the reason, is on the owner's list. The customer was told that the
    money comes; "retry" lets it go."""
    for refund in contracts.refunds_waiting(now - _WAITING_S):
        if contracts.case_add(
                "refund_failed", key=f"{refund['id']}:waiting",
                user_id=refund["user_id"], order_id=refund["order_id"],
                numbers={"refund_id": refund["id"],
                         "amount": refund["amount"],
                         "currency": refund["currency"], "why": "waiting"},
                now=now):
            line = f"[contracts] refund {refund['id']} still waits"
            print(line, flush=True)
            logging.getLogger("backend.contracts").error(line)


# Longer than the parts that release a refund take to put their own trouble
# on the list (an hour).
_WAITING_S = 2 * 3600.0


def retry(refund_id: str) -> str:
    """The owner's button after a failure: again, as a new refund at Stripe;
    or let one go that still waits. Its state afterwards."""
    refund = contracts.refund_get(refund_id)
    if refund is not None and refund["state"] == "waiting":
        return release(refund_id)
    contracts.refund_move(refund_id, "failed", "planned", failure=None,
                          stripe_refund=None, sent_amount=None,
                          next_at=time.time())
    return run(refund_id)


# ── what Stripe says by itself ───────────────────────────────────────


def on_event(etype: str, obj: dict[str, Any], sub_id: str) -> None:
    """An event of Stripe's (billing._wake): refund.created / updated /
    failed. The event is only a hint: the refund is read again. Raises
    when Stripe can't be read: nobody else knows of it, so Stripe has to
    send the event again.

    One of ours is moved to where Stripe has it, also from done to failed
    weeks later (docs.stripe.com/refunds#failed-refunds). One we didn't
    make (Link's support, the Dashboard) that leaves a part of a paid
    month, is about an older month or about a change of plan, ends nothing
    by itself: a case for the owner. The running month's whole money ends
    the contract elsewhere (billing._risk_revokes)."""
    stripe_refund = billing._obj_id(obj)
    if not etype.startswith("refund.") or not stripe_refund:
        return
    fresh = _read(stripe_refund)
    ours = contracts.refund_get(
        str((fresh.get("metadata") or {}).get("refund") or "")
        ) or contracts.refund_by_stripe(stripe_refund)
    dead = fresh.get("status") in _DEAD
    if ours is not None:
        # A row that names none has a try on its way: a refund that is dead
        # was the one before it (its webhook repeats for days, and
        # billing.catch_up asks for it again). How the new one goes its own
        # answer says.
        if ours["stripe_refund"] == stripe_refund or (
                ours["stripe_refund"] is None and not dead):
            _settle(ours, fresh)
        return
    if not dead:
        _foreign(fresh)


def _foreign(at_stripe: dict[str, Any]) -> None:
    """Somebody else gave money back: on the list, unless the running
    month's went whole (or the payment isn't one of our contracts')."""
    intent = billing._obj_id(at_stripe.get("payment_intent"))
    if not intent:
        return
    resp = billing._stripe_request("GET", "/v1/invoice_payments", {
        "payment": {"type": "payment_intent", "payment_intent": intent},
        "limit": 10})
    for pay in resp.get("data") or []:
        invoice = billing.fetch_invoice(billing._obj_id(pay.get("invoice")))
        contract = contracts.contract_get(
            billing._invoice_subscription(invoice))
        if contract is None:
            continue
        payment = billing.Payment(intent, int(pay.get("amount_paid") or 0),
                                  str(pay.get("currency") or "").upper())
        whole = _left(payment, _refunds_at_stripe(intent)) == 0
        older = (contract["ended_at"] is None
                 and billing.older_month(invoice, contract))
        if whole and billing._period_invoice(invoice) and not older:
            return
        order = next((o for o in contracts.orders_of(contract["user_id"])
                      if o["invoice_id"] == billing._obj_id(invoice)), None)
        contracts.case_add(
            "foreign_refund",
            # An older month's: billing.process_event may have been first.
            key=(billing._obj_id(invoice) if whole and older
                 else billing._obj_id(at_stripe)),
            user_id=contract["user_id"],
            order_id=order["id"] if order else contract["order_id"],
            subscription_id=contract["subscription_id"],
            numbers={"amount": int(at_stripe.get("amount") or 0),
                     "currency": payment.currency, "paid": payment.amount})
        return


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py): refunds whose next_at has come;
    one that waits at Stripe is read again."""
    done = 0
    _stuck(now)
    for refund in contracts.refunds_due(now):
        if time.monotonic() >= until:
            break
        try:
            if _run(refund["id"]) in ("done", "covered"):
                done += 1
        except billing.BillingProviderError as e:
            if e.outage:
                raise
            # A pending one Stripe wouldn't show: next time.
            print(f"[contracts] refund {refund['id']}: Stripe {e.status}",
                  flush=True)
    return done
