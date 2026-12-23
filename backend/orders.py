"""Ordering a plan: the click, the payment, the unlocking, the end of what
nobody paid.

The customer orders on our page ("Zahlungspflichtig bestellen"): that click
makes the contract, and the row in `orders` is its record. Stripe's page
after it only takes the payment. So:

    open    ordered; can be paid until pay_until (24 hours)
    paid    Stripe has the money; the contract mail is on its way
    done    the customer has the contract with the withdrawal notice (the
            mail service took the mail, or they saved the whole PDF): only
            then is the plan unlocked
    closed  over: unpaid, replaced, cancelled, withdrawn, failed, …

    open ──paid──▶ paid ──notice──▶ done ──▶ closed

Who moves what, and what happens when two do it at once: design 4 and 6.
Every step reads Stripe itself and moves the order by compare-and-set
(contracts.order_move); an event, the return page and the minute loop may
all start the same step.

    place → create the checkout session → mail "order received"
    sync → mark_paid → contract mail → unlock
    close (after 24 hours, or for a newer order) / shut (closed by a
    declaration)

The parts of a change of plan are in backend/plan_change.py; it shares the
helpers at the top of this file.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any

from backend import (accounts, billing, contract_deps, contract_texts,
                     contracts, identity, mailer, operator_data)
from backend.auth import User

# Why an order was closed (orders.end_reason).
END_REASONS = (
    "unpaid",          # 24 hours without a payment
    "replaced",        # the customer ordered anew
    "cancelled",       # cancelled before the payment
    "withdrawn",       # withdrawn, before the payment or after it
    "failed",          # Stripe made no payment page: nothing was ordered
    "contract_over",   # the contract it belongs to ended first
    "refunded", "dispute_lost")      # the money went back (contracts.UNDONE)


# ── shared with changing the plan (done) ─────────────────────────────


def sale_problem(plan: str | None = None) -> str | None:
    """Why nothing may be sold now (or not `plan`), else None. Asked for the
    page and again at the click; the sentences we show must be true for
    whoever orders:

        paused      CLEO_SALE_PAUSED=1. Only this stops selling; billing
                    itself stays on as long as anybody has a contract
        operator    our name, address or phone is still a placeholder (a
                    sandbox key may sell with placeholders)
        mail        no mail service: no plan could ever start
        rules       a setting gives less than the page promises
                    (contract_texts.rules_broken)
        price_…     the price at Stripe (billing.price_problem)
    """
    if os.environ.get("CLEO_SALE_PAUSED", "").strip().lower() in (
            "1", "true", "yes", "on"):
        return "paused"
    if not accounts.test_mode() and operator_data.missing():
        return "operator"
    if not mailer.configured():
        return "mail"
    from backend import main  # main imports the routers
    if contract_texts.rules_broken(main._web_upload_cap_gb()):
        return "rules"
    return billing.price_problem(plan) if plan else None


def refuse_sale(plan: str) -> None:
    """503 sale_closed with the reason, when `plan` can't be sold now."""
    problem = sale_problem(plan)
    if problem is not None:
        raise contract_deps.refuse(503, "sale_closed", reason=problem)


def pause_days() -> float:
    """CLEO_REORDER_PAUSE_DAYS: how long an account can't order again after
    it withdrew something that had started. 0, the default, is no pause:
    the owner hasn't decided it (decisions.md L5; proposed are 30). A
    value that is no number reads as 0."""
    try:
        days = float(os.environ.get("CLEO_REORDER_PAUSE_DAYS") or 0)
    except ValueError:
        return 0.0
    return days if 0 < days < 3660 else 0.0


def refuse_pause(user_id: str) -> None:
    """409 order_pause with `until` while that pause runs. Without it one
    could use up a big plan's minutes every day and withdraw for
    nothing."""
    days = pause_days()
    undone = contracts.last_undone(user_id) if days else None
    if undone is None:
        return
    until = undone + days * 86400
    if time.time() < until:
        raise contract_deps.refuse(409, "order_pause",
                                   until=accounts.iso(until))


_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")


def page_token(body: dict[str, Any]) -> str:
    """The page's one-time token (made anew for every view of it): a double
    tap or a repeated request sends the same one and gets the same
    order."""
    token = body.get("token")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise contract_deps.bad_field("token")
    return token


def check_click(page: dict[str, Any], version: Any, ticks: Any
                ) -> dict[str, str]:
    """May this click count? `page`: the page as it is now, `version` and
    `ticks` ({key: true}) as sent. What the order stores of the ticks: key
    → the sentence that was ticked.

    409 texts_changed: another page was shown (a price, a text or our
    address changed meanwhile, or a day's amount): the web loads the page
    again, with empty boxes. 400 tick_missing names the first box that
    isn't ticked."""
    if version != page["version"]:
        raise contract_deps.refuse(409, "texts_changed")
    ticked = ticks if isinstance(ticks, dict) else {}
    for tick in page["ticks"]:
        if ticked.get(tick["key"]) is not True:
            raise contract_deps.refuse(400, "tick_missing", tick=tick["key"])
    return {tick["key"]: tick["text"] for tick in page["ticks"]}


def mail_address(user: User) -> str:
    """Where our mails to this account go: its verified address at Clerk,
    else the one we know. 409 email_missing without one: a contract we
    can't confirm must not come about."""
    ident = identity.resolve(user)
    known = ident.email if ident.verified else billing.user_email(user)
    address = mailer.address(known or "")
    if address is None:
        raise contract_deps.refuse(409, "email_missing")
    return address


# The mail that carries the contract of an order.
CONTRACT_MAIL = {"new": "contract", "upgrade": "plan_change",
                 "downgrade": "plan_change"}


def public(order: dict[str, Any] | None) -> dict[str, Any] | None:
    """An order as the browser gets it: nothing of Stripe's, no address, not
    the stored page. `notice`: how the customer got the contract ("mail" /
    "pdf"); `mail`: where the mail with it is ("queued" / "accepted" /
    "failed", None before there is one); `texts`: the sentences of
    "Bestellt, noch nicht bezahlt" while that is so."""
    if order is None:
        return None
    mail = contracts.mail_for(CONTRACT_MAIL[order["kind"]],
                              order_id=order["id"])
    state = (mail or {}).get("state")
    return {
        "id": order["id"], "kind": order["kind"], "state": order["state"],
        "plan": order["plan"],
        "plan_name": contract_texts.PLAN_NAMES[order["plan"]],
        "amount": order["amount"], "currency": order["currency"],
        "due": order["due"],
        "ordered_at": accounts.iso(order["ordered_at"]),
        "pay_until": accounts.iso(order["pay_until"]),
        "effective_at": accounts.iso(order["effective_at"]),
        "notice": order["notice_how"],
        "mail": {"accepted": "accepted", "failed": "failed",
                 "dropped": "failed"}.get(state, "queued") if state else None,
        "texts": (contract_texts.open_order(
                      order["plan"], order["ordered_at"], order["pay_until"])
                  if order["state"] == "open" and order["kind"] == "new"
                  and order["pay_until"] else None),
    }


# ── ordering (ORDERS) ────────────────────────────────────────────────


def page(user: User, plan: str) -> dict[str, Any]:
    """GET /billing/order: the order page of `plan`
    (contract_texts.order_page at Stripe's price).

    TODO (ORDERS): 400 unknown_plan, 403 test_mode_testers_only, 409
    already_subscribed with `portal_url` (accounts.open_subscription),
    refuse_pause, refuse_sale."""
    raise contract_deps.not_built()


def place(user: User, body: dict[str, Any]) -> dict[str, Any]:
    """POST /billing/orders: the click. {order, url}: the order (public) and
    Stripe's page to pay it.

    TODO (ORDERS, design 6.2), in this order: the refusals of page(); the
    same token again → its order; another open order → close(…,
    "replaced"), and stop when that says anything but "closed";
    contracts.order_add with the page as shown, the ticks, mail_address
    and next_at soon (an order whose process died before Stripe answered
    is closed by the loop); the checkout session (billing.
    create_checkout's parameters, moved here); then in one transaction
    session and pay address (only if still open and without one) and the
    mail "order_received". Lost that race: expire the new session, 409
    order_ended."""
    raise contract_deps.not_built()


def current(user_id: str) -> dict[str, Any] | None:
    """GET /billing/orders/current: the account's order that isn't settled,
    read from Stripe first (at most every 5 seconds); else the one settled
    in the last minutes, so that the page after Stripe sees it become
    "done". public()."""
    raise contract_deps.not_built()


def pay_again(user_id: str) -> str:
    """POST /billing/orders/pay: the address of the same Stripe page. 404
    no_order; 409 order_ended when it can't be paid any more."""
    raise contract_deps.not_built()


def contract_file(user_id: str, order_id: str) -> dict[str, Any]:
    """GET /billing/orders/{id}/contract.pdf: the contract as one PDF, as it
    was made when the order was paid or booked (contracts.document_get of
    orders.pdf_sha256; made and noted now if it isn't there), for as long
    as we have the order: also after the contract has ended. {filename,
    content, sha256}. 404 no_order for somebody else's or one that was
    never paid."""
    raise contract_deps.not_built()


def saved(user_id: str, order_id: str, sha256: Any) -> dict[str, Any]:
    """POST /billing/orders/{id}/saved: the browser has the whole file and
    says its hash. The same as orders.pdf_sha256 → the customer has the
    contract (contracts.notice_tx "pdf"), then mailer.unlock: also for a
    change of plan. 409 file_mismatch otherwise: a download that broke off
    unlocks nothing."""
    raise contract_deps.not_built()


def sync(order_id: str) -> dict[str, Any] | None:
    """Read the order's checkout session at Stripe and do what follows:
    paid → mark_paid; over → closed (unpaid). The order as it is then.
    Called by the event, the return page, the loop, and by a declaration
    before it decides (a payment made a second ago counts). Raises
    BillingProviderError while Stripe doesn't answer.

    TODO (ORDERS, design 6.3 and 6.5)."""
    return contracts.order_get(order_id)


def unlock(order_id: str) -> bool:
    """Start the plan: `paid` → `done` with contracts.grant_tx in one
    transaction (contracts.lock_tx first), only when notice_at is set.
    True when the order is done (now or before). Called after the
    contract mail was taken (mailer.unlock), after the PDF was saved, and
    by the loop.

    TODO (ORDERS)."""
    return False


def close(order_id: str, reason: str) -> str:
    """End an unpaid order: make Stripe's session unpayable first, then
    `open` → `closed`. "closed"; "paid" when it was paid in time (it goes
    on as paid); "retry" when Stripe didn't answer (the order stays
    open): nobody is told "not paid" about something they just paid.

    TODO (ORDERS, design 6.4)."""
    return "retry"


def shut(order_id: str) -> bool:
    """An order was closed by somebody else before it was paid as far as we
    knew (a declaration, contracts.end_tx): make sure nobody can pay it any
    more, and if somebody did in the same moment, end the subscription and
    give everything back (design 6.5). True when that is settled
    (orders.session_over); else the loop goes on with it. For a change of
    plan: plan_change.shut. Never for an order with paid_at: its money is
    dealt with by whatever closed it.

    TODO (ORDERS)."""
    return False


# ── hooks ────────────────────────────────────────────────────────────


def on_event(etype: str, obj: dict[str, Any], sub_id: str) -> None:
    """An event of Stripe's (billing._wake), after what it says of the
    subscription is stored. checkout.session.completed / expired carry
    our order's id in metadata["order"]: sync() it. Anything else is not
    ours. May take a few seconds (the contract mail goes out in here);
    Stripe sends the event again if it gives up waiting, and then nothing
    is left to do.

    TODO (ORDERS)."""


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py).

    TODO (ORDERS): contracts.orders_due(now, ("new",)): open → sync, and
    past pay_until close(…, "unpaid"); paid with a notice → unlock, paid
    for an hour without one → the case not_unlocked; closed and still
    payable → shut. And contracts.contracts_ended(): no project of the
    account goes earlier than 30 days after the end (design 18)."""
    return 0


def me_fields(user: User, ent: Any) -> dict[str, Any]:
    """What GET /me says of orders and contracts while billing is on
    (design 13): legal_buttons, order, contract. `ent`: the account's
    entitlement (accounts.Entitlement or None).

    TODO (ORDERS)."""
    return {}


def config_fields() -> dict[str, Any]:
    """What GET /billing/config says while billing is on (design 13): sale,
    notes, operator, order_hours.

    TODO (ORDERS)."""
    return {}


# ── deleting an account ──────────────────────────────────────────────


def delete_account(user_id: str) -> dict[str, Any]:
    """Delete an account (the owner, for somebody who asked): first nobody
    may be charged any more, then the data goes. Counts of what went.

    TODO (ORDERS, design 18): the open order closed, every subscription of
    the account ended (billing.end_now; Stripe down → 502 and nothing is
    deleted yet), its videos (main.delete_user_media), then usage, prefs,
    minute credits, the beta row's link and the users row. Orders,
    contracts, declarations, refunds, mails and documents stay: they prove
    the contract and the tax office wants them. The webhook about the end
    we just made comes after all this: it must not make the account
    anew."""
    raise contract_deps.not_built()
