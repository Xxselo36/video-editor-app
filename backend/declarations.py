"""Cancelling and withdrawing: what a customer declares, what follows from
it, and the list of what needs the owner's hand (ENDING; design 8).

A declaration counts the moment it arrives. So it is stored with everything
that can be decided here in one transaction, before Stripe or the mail
service is asked for anything (declare); what they have to do follows
after the answer (apply) and is repeated by the minute loop until it is
done. A crash, an outage or a wrong setting can delay the rest, never lose
the declaration.

Both forms work without signing in (§ 312k, § 356a BGB). Signed out the
answer is the same whether or not we found a contract, and says so little
that nobody learns who is a customer.
"""
from __future__ import annotations

from typing import Any

from backend import contract_deps
from backend.auth import User
from backend.billing import InvoiceFacts

KINDS = ("cancel", "withdraw")
LANGS = ("de", "en")
CANCEL_TYPES = ("ordinary", "extraordinary")

# What the answer says will happen (`effect.code`); the texts are the web's
# and mail_texts'.
EFFECTS = (
    "order_over",     # an order nobody had paid: over, nothing is owed
    "ends",           # ends at ends_at, nothing more is charged
    "ends_latest",    # the same at the latest; the reason is looked at
    "refund",         # withdrawn: over now, `back` goes back
    "change_undone",  # a booked smaller plan withdrawn: the plan stays
    "check",          # we look at it and write
    "none",           # signed in, no contract
    "in_mail")        # signed out: always this one
# Why something is on the owner's list (declarations.needs; design 16).
NEEDS = (
    "signed_out", "late", "after_change", "several", "no_contract",
    "extraordinary", "change_withdrawn", "refund_failed", "stripe_failed",
    "mail_failed", "mail_held", "not_unlocked", "order_lost",
    "foreign_refund", "outside_change", "charged_after_end", "portal_open",
    "price_wrong")


def read_form(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    """A form as it was sent, checked and cleaned; 400 invalid_payload names
    the field. {name, email, lang, token, order, cancel_type, reason,
    wish}: `wish` a date from today on (German time) or None for "as soon
    as possible".

    TODO (ENDING, design 8.1): contract_deps.text_field,
    mailer.address."""
    raise contract_deps.not_built()


def declare(kind: str, form: dict[str, Any], user: User | None, *,
            via: str = "web", received_at: float | None = None
            ) -> dict[str, Any]:
    """Store a declaration and decide it. `via`: "account" (signed in),
    "web" (signed out), "owner" (came by letter, e-mail or through Link's
    support and is entered on the dashboard: with the day it arrived).
    The answer of design 11.1, with `id` for the caller to apply(). A
    typed address that has had too many receipts today
    (contract_deps.receipt_allowed) gets none, and the owner sees it
    (mail_held); the declaration counts all the same.

    TODO (ENDING, design 8.1 to 8.3)."""
    raise contract_deps.not_built()


def apply(decl_id: str) -> bool:
    """Do at Stripe what a declaration decided, then let its refund go; its
    receipt is sent as well. True when nothing is left to do. Called right
    after the answer and by the loop; every step may be repeated.

    TODO (ENDING): billing.end_now / end_at, orders.shut,
    plan_change.undo_booked, billing.void_invoice, refunds.release,
    mailer.deliver; after an hour without success the case
    stripe_failed."""
    return False


def receipt(token: Any) -> dict[str, Any]:
    """GET /contract/receipt: {filename, content} of the PDF about one
    declaration: what was typed, date and time, nothing we know beyond
    that. `token`: from declare()'s answer (the declaration's id and an
    HMAC). 404 not_found for any other.

    TODO (ENDING): contract_pdf.render."""
    raise contract_deps.refuse(404, "not_found")


# ── the owner's list ─────────────────────────────────────────────────


def cases(view: str) -> dict[str, Any]:
    """GET /admin/contracts: what needs a hand ("open"), or everything of
    the last 90 days ("recent"); the rows of design 16.

    TODO (ENDING): contracts.cases."""
    raise contract_deps.not_built()


def act(case_id: str, action: str, body: dict[str, Any], by: str
        ) -> dict[str, Any]:
    """POST /admin/contracts/act: withdraw_now, end_now, undo_change,
    retry, dismiss (design 16). `by`: the owner's account. The row
    afterwards; 409 conflict when it was dealt with already.

    TODO (ENDING)."""
    raise contract_deps.not_built()


# ── hooks ────────────────────────────────────────────────────────────


def after_end(facts: InvoiceFacts) -> None:
    """An invoice was paid for a month after a declared end
    (contracts.paid_month_tx "after_end"): end the subscription now, plan
    the whole invoice back (refunds.plan_tx, reason after_end) and list
    the case charged_after_end. Comes again with every event about that
    invoice.

    TODO (ENDING)."""


def run_due(now: float, until: float) -> int:
    """The minute loop (contract_loop.py).

    TODO (ENDING): contracts.declarations_due → apply; new cases
    (contracts.cases without noticed_at) → one mail to the owner, at most
    every ten minutes."""
    return 0
