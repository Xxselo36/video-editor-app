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
"""
from __future__ import annotations

from typing import Any

from backend import contract_deps
from backend.auth import User

# Orders this module moves (contracts.orders_due).
KINDS = ("upgrade", "downgrade")
# Why no change is possible right now (409 change_blocked, `reason`).
BLOCKED = ("ending",      # cancelled: take that back first
           "unpaid",      # a payment is open
           "pending",     # another order isn't settled
           "waiting")     # paid, not unlocked yet


def page(user: User, plan: str) -> dict[str, Any]:
    """GET /billing/change: the change page of `plan` for this account
    (contract_texts.upgrade_page / downgrade_page) with the amounts of
    today.

    TODO (CHANGE, design 7.1): 400 unknown_plan, 409 no_contract /
    same_plan / change_blocked, orders.refuse_pause and refuse_sale; for a
    bigger plan contract_math.change_quote, checked against Stripe's
    invoice preview: a cent more than ours at most, else 502
    change_failed and an ERROR line, never a surprise charge."""
    raise contract_deps.not_built()


def place(user: User, body: dict[str, Any]) -> dict[str, Any]:
    """POST /billing/change: the click. {order, url}: `url` only when the
    bank wants an approval, on Stripe's page.

    TODO (CHANGE, design 7.2 and 7.3): the refusals of page();
    orders.page_token, orders.check_click; contracts.order_add; then the
    subscription is changed at Stripe, once (billing.request_key), and
    settle()."""
    raise contract_deps.not_built()


def settle(order_id: str) -> dict[str, Any] | None:
    """Read at Stripe what became of an open change and move it: paid,
    booked, still waiting for the bank, or closed because it wasn't
    approved in time. The order as it is then. Called by the click, the
    events, the loop and by a declaration before it decides. Raises
    BillingProviderError while Stripe doesn't answer.

    TODO (CHANGE)."""
    from backend import contracts
    return contracts.order_get(order_id)


def unlock(order_id: str) -> bool:
    """A paid upgrade starts once the customer has its mail (or the PDF):
    `paid` → `done`, contracts.grant_tx with the new plan and its month,
    and the minutes used beyond the days paid for (contract_math.
    carried_minutes), all in one transaction. True when it is done (now or
    before). For a booked smaller plan there is nothing to start: True.

    TODO (CHANGE, design 7.5)."""
    return False


def shut(order: dict[str, Any]) -> bool:
    """A change that waited for the bank was closed by a declaration
    (orders.shut): void its invoice, so that nobody can approve it any
    more. True when that is settled.

    TODO (CHANGE)."""
    return False


def undo_booked(order_id: str) -> bool:
    """A booked smaller plan was withdrawn: the old price back at Stripe
    (nothing is charged), `booked` → `closed` (withdrawn). True when it is
    done; it may be called again until then.

    TODO (CHANGE, design 7.4)."""
    return False


def undo_quote(order_id: str, received_at: float) -> dict[str, Any] | None:
    """What withdrawing a bigger plan on `received_at` comes to, for the
    owner's list: contract_math.withdrawal of what was paid for the change
    at the new plan's price, and the days the old plan then goes on.

    TODO (CHANGE)."""
    return None


def undo_upgrade(order_id: str, received_at: float,
                 declaration_id: str | None = None) -> dict[str, Any]:
    """The owner's button for a withdrawn upgrade: the old plan and price
    again, first for the days that were credited; the change's payment
    back but for the days used (refunds.plan_tx, reason
    change_withdrawn). The numbers of undo_quote. By hand at first
    (decisions.md 2.1): contracts of customers aren't changed back on
    their own.

    TODO (CHANGE, design 7.4)."""
    raise contract_deps.not_built()


# ── hooks ────────────────────────────────────────────────────────────


def on_event(etype: str, obj: dict[str, Any], sub_id: str) -> None:
    """An event of Stripe's (billing._wake): invoice.paid with
    billing_reason subscription_update, invoice.payment_action_required,
    customer.subscription.pending_update_applied / _expired → settle the
    account's open change. A paid change nobody ordered here (made on
    link.com or in the Dashboard) gets an order without ticks, its mail,
    and the case outside_change (design 7.6).

    TODO (CHANGE)."""


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py).

    TODO (CHANGE): contracts.orders_due(now, KINDS): open → settle, paid
    with a notice → unlock, closed and still payable → shut. Now and then
    also whether a contract's plan is still that of the price Stripe has
    (accounts.get_subscription, "plan") with no change of ours open or
    booked: the event about a change made elsewhere can get lost, and the
    customer would pay for a plan they don't have."""
    return 0
