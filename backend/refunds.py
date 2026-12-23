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

plan_tx is done (every part uses it); the rest is ENDING's (design 8.4).
"""
from __future__ import annotations

import time
from typing import Any

from backend import accounts, contracts

# Why money goes back (refunds.reason).
REASONS = ("withdrawal",        # a contract withdrawn in time
           "change_withdrawn",  # a change to a bigger plan withdrawn
           "late_payment",      # paid after the order had ended
           "double_order",      # paid although another contract runs
           "after_end",         # charged after a declared end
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


def release(refund_id: str) -> str:
    """The subscription has ended: a refund that waited for that may go, now.
    Its state afterwards. For one that isn't waiting: run() as it is."""
    contracts.refund_move(refund_id, "waiting", "planned",
                          next_at=time.time())
    return run(refund_id)


def run(refund_id: str) -> str:
    """Send a planned refund now; its state afterwards. Safe to call at any
    time and by several at once: one claims it, the others read.

    TODO (ENDING, design 8.4): claim; look at what Stripe has already given
    back for the payment (billing.invoice_payment, GET /v1/refunds) and
    take over one of ours; amount = min(planned, the rest), 0 → covered;
    POST /v1/refunds with our id in the metadata and
    billing.request_key("refund", id, tries); then done / pending /
    failed with the case refund_failed."""
    refund = contracts.refund_get(refund_id)
    return refund["state"] if refund else "failed"


def on_event(etype: str, obj: dict[str, Any], sub_id: str) -> None:
    """An event of Stripe's (billing._wake).

    TODO (ENDING): refund.created / updated / failed of one of ours
    (contracts.refund_by_stripe, or its metadata) → read it again and move
    it, also from done to failed weeks later; one we didn't make and that
    isn't a full refund of a paid month (that one ends the contract,
    billing._risk_revokes) → the case foreign_refund. Raise when Stripe
    can't be read: nobody else knows of it, so Stripe has to send the
    event again."""


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py): refunds whose next_at has come.

    TODO (ENDING): contracts.refunds_due → run; a "pending" one is read
    again now and then."""
    return 0
