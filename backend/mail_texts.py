"""What our mails say (ENDING; texts-order.md 6 and 7.2, ui-plan.md "The
three mails" with decisions.md 2.1).

    order_received   at the click, for the payment page
    contract         after the payment, before the plan starts
    plan_change      the same for a change of plan
    cancellation     a cancellation arrived
    withdrawal       a withdrawal arrived ("eingegangen", never
                     "bestätigt")
    owner_notice     something is on the owner's list

Each returns a mailer.Mail: blocks (as contract_pdf.render takes them)
through mailer.as_text and as_html, so both say the same. The first three
are German only, the two receipts German or English (decl["lang"]). The
sentences about a plan, the ticks, the notice and the form come from
contract_texts, for an order from what it stored. No advertising, no
invoice number, no tax amount: Link writes the invoice.

What a person typed goes in through mailer.quoted, one line per field:
anybody can type a stranger's address into the public forms.

These are stand-ins with the right facts and no more, so that the parts
that send them can be built and tested; the texts are ENDING's.
"""
from __future__ import annotations

from typing import Any, Iterable

from backend import contract_pdf, contract_texts
from backend.mailer import Mail, as_html, as_text
from backend.operator_data import ADMIN_PATH, app_url


def _mail(subject: str, blocks: Iterable[tuple[str, ...]],
          files: tuple[tuple[str, bytes], ...] = (), lang: str = "de"
          ) -> Mail:
    blocks = list(blocks)
    return Mail(subject, as_text(blocks), as_html(blocks, lang), files)


def _plan(order: dict[str, Any]) -> str:
    return (f"{contract_texts.PLAN_NAMES[order['plan']]}, "
            f"{contract_texts.eur(order['amount'])} im Monat")


def order_received(order: dict[str, Any]) -> Mail:
    """Mail 1 (6.1): the order is there, and where to pay it
    (order["pay_url"]). A change of plan gets it only while the bank wants
    an approval."""
    return _mail(f"Bestellt: CleoCuts {_plan(order)}", [
        ("p", "Deine Bestellung vom "
              f"{contract_texts.german_moment(order['ordered_at'])} ist da."),
        ("link", "Zur Zahlung", order["pay_url"])])


def contract(order: dict[str, Any], contract: dict[str, Any]) -> Mail:
    """Mail 2 (6.2): the whole contract with every ticked sentence, the
    notice and the form in the mail itself; terms and notice attached.
    `contract`: its row (buyer_name, period_end: the next payment). The
    plan starts once the mail service has taken this one."""
    return _mail(f"Dein CleoCuts-Vertrag: {_plan(order)}", [
        ("p", "Diese E-Mail ist deine Vertragsbestätigung."),
        *contract_texts.withdrawal_notice(), *contract_texts.model_form()],
        (contract_pdf.terms(), contract_pdf.withdrawal()))


def plan_change(order: dict[str, Any], contract: dict[str, Any]) -> Mail:
    """Mail 3 (7.2): as mail 2, with what a change says instead. For a
    smaller plan order["effective_at"] is its first day."""
    return _mail(f"Dein Tarifwechsel: {_plan(order)}", [
        ("p", "Diese E-Mail ist deine Vertragsbestätigung."),
        *contract_texts.withdrawal_notice(), *contract_texts.model_form()],
        (contract_pdf.terms(), contract_pdf.withdrawal()))


def cancellation(decl: dict[str, Any], order: dict[str, Any] | None,
                 contract: dict[str, Any] | None, copy: bool = False) -> Mail:
    """Mail 4: a cancellation arrived: what was declared, when, and when the
    contract ends. `order`, `contract`: what it was found to be about, None
    when nothing matched. `copy`: the one to the account's own address
    when another one was typed ("Warst du das nicht?")."""
    return _mail("Deine Kündigung ist eingegangen", [
        ("row", "Eingegangen",
         contract_texts.german_moment(decl["received_at"]))])


def withdrawal(decl: dict[str, Any], order: dict[str, Any] | None,
               contract: dict[str, Any] | None, copy: bool = False) -> Mail:
    """Mail 5: a withdrawal arrived, and what goes back (decl["numbers"]).
    As cancellation()."""
    return _mail("Dein Widerruf ist eingegangen", [
        ("row", "Eingegangen",
         contract_texts.german_moment(decl["received_at"]))])


def owner_notice(needs: dict[str, int]) -> Mail:
    """To the owner: which kinds of cases are new (needs → how many) and
    the link to the dashboard. Nothing about the customers."""
    return _mail("Auf deiner Liste steht etwas Neues", [
        *(("li", f"{code}: {n}") for code, n in needs.items()),
        ("link", "Zum Dashboard", app_url(ADMIN_PATH))])
