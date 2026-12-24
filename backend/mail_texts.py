"""What our mails say (ENDING; texts-order.md 6 and 7.2, ui-plan.md "The
three mails" with decisions.md 2.1).

    order_received   at the click, for the payment page
    contract         after the payment, before the plan starts
    plan_change      the same for a change of plan
    not_started      paid, and none of those two got out: it is over, and
                     the money goes back
    cancellation     a cancellation arrived
    withdrawal       a withdrawal arrived ("eingegangen", never
                     "bestätigt")
    account_deleted  the account is gone, and its plan with it
    owner_notice     something is on the owner's list

Each returns a mailer.Mail: blocks (as contract_pdf.render takes them)
through mailer.as_text and as_html, so both say the same. The first three
are German only, the two receipts (decl["lang"]) and what we say after a
deletion German or English. The
sentences about a plan, the ticks, the notice and the form come from
contract_texts, for an order from what it stored. No advertising, no
invoice number, no tax amount: Link writes the invoice.

What a person typed goes in through mailer.quoted, one line per field:
anybody can type a stranger's address into the public forms.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable

from backend import contract_math, contract_pdf, contract_texts, terms_text
from backend.mailer import Mail, as_html, as_text, quoted
from backend.operator_data import (ADMIN_PATH, WITHDRAW_PATH, app_url,
                                   operator)


def _mail(subject: str, blocks: Iterable[tuple[str, ...]],
          files: tuple[tuple[str, bytes], ...] = (), lang: str = "de"
          ) -> Mail:
    blocks = list(blocks)
    return Mail(subject, as_text(blocks), as_html(blocks, lang), files)


def _plan(order: dict[str, Any]) -> str:
    return (f"{contract_texts.PLAN_NAMES[order['plan']]}, "
            f"{contract_texts.eur(order['amount'])} im Monat")


def _signed() -> list[tuple[str, ...]]:
    me = operator()
    return [("p", f"Fragen? Schreib an {me.email} oder ruf an: "
                  f"{me.phone_with_hours}."),
            ("p", f"Viele Grüße\n{me.name}, CleoCuts")]


def order_received(order: dict[str, Any]) -> Mail:
    """Mail 1 (6.1): the order is there, and where to pay it
    (order["pay_url"]). A change of plan gets it only while the bank wants
    an approval. No name yet: we know it after the payment."""
    T, me = contract_texts, operator()
    at = T.german_moment(order["ordered_at"])
    until = T.german_moment(order["pay_until"])
    name = T.PLAN_NAMES[order["plan"]]
    blocks: list[tuple[str, ...]] = [("p", "Hallo,")]
    if order["kind"] == "new":
        blocks += [
            ("p", f"deine Bestellung vom {at} ist da: CleoCuts {name}, "
                  f"{T.price_line(order['amount'])} Damit besteht dein "
                  f"Vertrag mit {me.name}."),
            ("h2", "Schon bezahlt?"),
            ("p", "Dann musst du nichts tun. Der ganze Vertrag kommt gleich "
                  "in einer zweiten E-Mail."),
            ("h2", "Noch nicht bezahlt?"),
            ("p", f"Bezahlst du bis {until} nicht, endet der Vertrag von "
                  "selbst und du schuldest nichts."),
            ("link", "Zur Zahlung", order["pay_url"])]
    else:
        old = T.PLAN_NAMES.get(order["from_plan"], "")
        blocks += [
            ("p", f"deine Bestellung vom {at} ist da: Wechsel zu CleoCuts "
                  f"{name}, {T.price_line(order['amount'])} Heute zahlst du "
                  f"{T.eur(order['due'])}."),
            ("h2", "Schon freigegeben?"),
            ("p", "Dann musst du nichts tun. Der ganze Vertrag kommt gleich "
                  "in einer zweiten E-Mail."),
            ("h2", "Noch nicht freigegeben?"),
            ("p", "Deine Bank will, dass du die Zahlung freigibst. Passiert "
                  f"das bis {until} nicht, bleibt dein Tarif {old} und du "
                  "schuldest für den Wechsel nichts."),
            ("link", "Zur Freigabe", order["pay_url"])]
    return _mail(f"Bestellt: CleoCuts {_plan(order)}", [*blocks, *_signed()])


def _confirmation(subject: str, lead: str, order: dict[str, Any],
                  contract: dict[str, Any]) -> Mail:
    """The mail that is the contract: its data, both parties and every
    ticked sentence (contract_pdf.contract_blocks, as the order stored
    them), notice and form in the mail itself, the terms and the notice as
    files: all of the day of the order, also when a text has changed since.
    A link to them would not be enough (EuGH C-49/11)."""
    first = quoted((contract.get("buyer_name") or "").split(" ")[0])
    legal = contract_pdf.legal_texts(order)
    files = (contract_pdf.terms(legal), contract_pdf.withdrawal(legal))
    me = operator()
    return _mail(subject, [
        ("p", f"Hallo {first}," if first else "Hallo,"),
        ("p", f"{lead} Diese E-Mail ist deine Vertragsbestätigung. Heb sie "
              "bitte auf."),
        *contract_pdf.contract_blocks(order, contract),
        ("p", contract_texts.NOTICE_INTRO), *legal["notice"], *legal["form"],
        # Ours, not part of the official texts above.
        ("h2", "Noch zum Widerruf"), *legal["after"],
        ("h2", "Im Anhang"),
        ("li", "Unsere AGB, Stand "
               f"{terms_text.version_day(legal['version'])} (PDF)"),
        ("li", "Widerrufsbelehrung mit Formular (PDF)"),
        ("p", f"Viele Grüße\n{me.name}, CleoCuts")], files)


def contract(order: dict[str, Any], contract: dict[str, Any]) -> Mail:
    """Mail 2 (6.2). `contract`: its row (buyer_name, period_end: the next
    payment). The plan starts once the mail service has taken this one."""
    return _confirmation(
        f"Dein CleoCuts-Vertrag: {_plan(order)}",
        "deine Zahlung ist da, dein Tarif wird jetzt freigeschaltet.",
        order, contract)


def plan_change(order: dict[str, Any], contract: dict[str, Any]) -> Mail:
    """Mail 3 (7.2): as mail 2, with what a change says instead. For a
    smaller plan order["effective_at"] is its first day."""
    T = contract_texts
    name = T.PLAN_NAMES[order["plan"]]
    lead = (f"deine Bestellung vom {T.german_moment(order['ordered_at'])} "
            "ist da. ")
    if not order["ticks"]:
        # Changed on link.com or in the Dashboard: nothing was ordered on
        # our page.
        lead = (f"dein Tarif wurde am {T.german_day(order['ordered_at'])} "
                "gewechselt. ")
    if order["kind"] == "downgrade":
        day = T.german_day(order["effective_at"])
        return _confirmation(
            f"Dein Tarifwechsel: {name} ab {day}, {T.eur(order['amount'])} "
            "im Monat",
            f"{lead}Ab dem {day} hast du CleoCuts {name}. Bis dahin bleibt "
            "alles, wie es ist.", order, contract)
    return _confirmation(
        f"Dein Tarifwechsel: {_plan(order)}",
        f"{lead}Seit heute hast du CleoCuts {name}.", order, contract)


def not_started(order: dict[str, Any], contract: dict[str, Any]) -> Mail:
    """Nothing started, because the contract didn't get out, and now it is
    over: after a week (orders.GIVE_BACK_S), or sooner by the owner's button.
    All that was paid for it comes back."""
    T = contract_texts
    first = quoted((contract.get("buyer_name") or "").split(" ")[0])
    name, new = T.PLAN_NAMES[order["plan"]], order["kind"] == "new"
    at, back = T.german_moment(order["ordered_at"]), T.eur(
        order["paid_amount"] or 0)
    what = (f"dein Tarif {name}" if new else f"dein Wechsel zu {name}")
    return _mail(
        f"{what[0].upper()}{what[1:]} konnte nicht starten, du bekommst "
        "dein Geld zurück", [
            ("p", f"Hallo {first}," if first else "Hallo,"),
            ("p", f"{what} vom {at} ist bezahlt, konnte aber nicht starten: "
                  "Die E-Mail mit deinem Vertrag ging nicht raus, und ohne "
                  "sie fangen wir nicht an."),
            ("p", "Deshalb haben wir den Vertrag beendet. Es wird nichts mehr "
                  "abgebucht." if new else
                  "Deshalb haben wir den Wechsel zurückgenommen. Dein Tarif "
                  f"{T.PLAN_NAMES.get(order['from_plan'], '')} läuft weiter "
                  "wie bisher."),
            ("p", f"Wir erstatten {back}, alles, was du dafür bezahlt hast, "
                  "auf das Zahlungsmittel, mit dem du bezahlt hast. "
                  + _SAYS["de"]["bank"]),
            ("p", "Willst du es noch einmal versuchen? Schau vorher nach, ob "
                  "die E-Mail-Adresse in deinem Konto stimmt."), *_signed()])


# ── the two receipts ─────────────────────────────────────────────────
# German and English, sentence by sentence. ui-plan.md "The three mails" and
# "Cancel and withdraw", decisions.md 2.1 and L3; what they don't cover
# (an open payment, several contracts, …) is written in the same words.

_MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December")

_SAYS: dict[str, dict[str, str]] = {
    "de": {
        "hello": "Hallo,",
        "cancel_title": "Kündigung eingegangen",
        "withdraw_title": "Widerruf eingegangen",
        "received_at": "Eingegangen",
        "moment": "{day}, {time} Uhr (deutsche Zeit)",
        "via": "Abgegeben über", "to": "Empfänger",
        "cancel_button": "„Jetzt kündigen“ auf unserer Website",
        "withdraw_button": "„Widerruf bestätigen“ auf unserer Website",
        "by_hand": "Brief, E-Mail oder Link",
        "cancel_subject": "Deine Kündigung ist eingegangen",
        "cancel_in": "deine Kündigung ist {when} eingegangen.",
        "withdraw_subject": "Dein Widerruf ist eingegangen",
        "withdraw_in": "dein Widerruf ist {when} eingegangen.",
        "when": "am {day} um {time} Uhr (deutsche Zeit)",
        "when_day": "am {day}",
        "by": "Sie kam mit der E-Mail-Adresse {email}.",
        "by_withdraw": "Er kam mit der E-Mail-Adresse {email}.",
        "contract": "Vertrag", "any": "CleoCuts-Abo, monatlich",
        "kind": "Art", "ordinary": "Ordentlich",
        "extraordinary": "Außerordentlich, aus wichtigem Grund",
        "reason": "Grund", "end": "Ende des Vertrags",
        "soon": "So bald wie möglich", "name": "Name", "email": "E-Mail",
        "declared": "Deine Erklärung",
        "i_withdraw": "„Ich widerrufe diesen Vertrag.“",
        "next": "So geht es weiter",
        "ends": "Dein Vertrag endet am {end}. Bis dahin nutzt du alles wie "
                "bisher. Es wird nichts mehr abgebucht.",
        "ends_later": "Dein Vertrag endet am {end}. Bis dahin nutzt du alles "
                      "wie bisher und zahlst wie bisher. Danach wird nichts "
                      "mehr abgebucht.",
        "ends_waiting": "Dein Vertrag endet am {end}. Es wird nichts mehr "
                        "abgebucht. Dein Tarif läuft noch nicht, weil die "
                        "E-Mail mit deinem Vertrag noch nicht raus ist. Startet "
                        "er bis zum {by} nicht, bekommst du alles zurück, was "
                        "du bezahlt hast.",
        "ends_unpaid": "Dein Vertrag ist beendet. Die letzte Zahlung hat "
                       "nicht geklappt, du musst sie nicht mehr nachholen. "
                       "Es wird nichts mehr abgebucht. Hast du sie gerade "
                       "erst nachgeholt, bekommst du dieses Geld ganz "
                       "zurück.",
        "month_over": "Dein Vertrag ist beendet. Dein bezahlter Monat war "
                      "gerade vorbei, einen neuen gibt es nicht. Es wird "
                      "nichts mehr abgebucht. Ist der neue Monat schon "
                      "bezahlt, bekommst du dieses Geld ganz zurück.",
        "ends_open": "Dein Vertrag verlängert sich nicht mehr. Er endet "
                     "spätestens am {end}.",
        "open_month": "Für den Monat, der gerade läuft, ist bei uns noch "
                      "keine Zahlung angekommen. Du warst nicht angemeldet, "
                      "deshalb prüfen wir erst, ob diese Erklärung von dir "
                      "kommt, und schreiben dir. Ist sie von dir, endet dein "
                      "Vertrag sofort. Was für diesen Monat noch abgebucht "
                      "wird, bekommst du dann ganz zurück.",
        "over": "Dein Vertrag ist schon seit dem {end} beendet. Es wird "
                "nichts mehr abgebucht.",
        "ends_latest": "Es wird nichts mehr abgebucht. Dein Vertrag endet "
                       "spätestens am {end}. Wir prüfen deinen Grund und "
                       "schreiben dir, ob er früher endet.",
        "check_reason": "Wir prüfen deinen Grund und schreiben dir.",
        "order_over": "Deine Bestellung vom {at} ist beendet. Du hast nichts "
                      "bezahlt und schuldest nichts.",
        "order_over_unsure": "Deine Bestellung vom {at} ist beendet. Du "
                             "schuldest nichts. Hast du gerade eben noch "
                             "bezahlt, bekommst du alles zurück.",
        "plan_goes_on": "Dein Tarif {plan} läuft weiter.",
        "plan_ends": "Dein Tarif {plan} endet am {end}.",
        "drops": "Dein Wechsel zu {plan} fällt damit weg.",
        "none": "Unter dieser E-Mail-Adresse finden wir keinen Vertrag. "
                "Antworte uns mit der E-Mail-Adresse, mit der du gekauft "
                "hast, oder mit der Rechnung von Link.",
        "typed": "Was du außerdem eingegeben hast, steht nicht hier, weil wir "
                 "die Adresse nicht kennen. Es steht in der Bestätigung, die "
                 "du nach dem Absenden auf unserer Website herunterladen "
                 "kannst.",
        "counts": "Es zählt trotzdem der Zeitpunkt, der oben steht.",
        "several": "Zu dieser E-Mail-Adresse gehören mehrere Verträge. Keiner "
                   "davon verlängert sich, es wird nichts mehr abgebucht. "
                   "Soll einer weiterlaufen? Dann antworte auf diese E-Mail.",
        "several_later": "Zu dieser E-Mail-Adresse gehören mehrere Verträge. "
                         "Jeder endet mit dem ersten bezahlten Monat, der am "
                         "{wish} oder danach aufhört. Bis dahin zahlst du wie "
                         "bisher, danach wird nichts mehr abgebucht. Soll "
                         "einer weiterlaufen? Dann antworte auf diese E-Mail.",
        "several_open": "Zu dieser E-Mail-Adresse gehören mehrere Verträge. "
                        "Keiner davon verlängert sich. Soll einer "
                        "weiterlaufen? Dann antworte auf diese E-Mail.",
        "refund": "Dein Tarif ist beendet. Wir erstatten {back} ({price} "
                  "minus {days}) auf das Zahlungsmittel, mit dem du bezahlt "
                  "hast.",
        "refund_full": "Dein Tarif ist beendet. Wir erstatten {back}, den "
                       "vollen Preis, auf das Zahlungsmittel, mit dem du "
                       "bezahlt hast.",
        "refund_none": "Dein Tarif ist beendet.",
        "bank": "Je nach Bank siehst du das Geld in etwa 5 bis 10 "
                "Werktagen.",
        "after": "Fertige Videos kannst du weiter herunterladen, neue "
                 "Exporte gehen nicht mehr.",
        "refund_sum": "Dein Tarif ist beendet. Wir erstatten {back} auf das "
                      "Zahlungsmittel, mit dem du bezahlt hast.",
        "second_month": "Was du danach noch bezahlt hast, bekommst du ganz "
                        "zurück.",
        "change_undone": "Dein Wechsel zu {plan} ist widerrufen.",
        "check": "Diese E-Mail bestätigt nur den Eingang. Wir prüfen deinen "
                 "Widerruf und schreiben dir.",
        "stops": "Es wird nichts mehr abgebucht. Dein Tarif endet spätestens "
                 "am {end}.",
        "undone": "Dein Wechsel zu {plan} ist widerrufen. Es gilt wieder "
                  "{old}{first}.",
        "first": ", zuerst für {days}, die wir dir angerechnet haben",
        "undone_back": "Wir erstatten {back} ({paid} minus {days} {plan}).",
        "undone_full": "Wir erstatten {back}, alles, was du für den Wechsel "
                       "gezahlt hast.",
        "ended_early": "Wir haben deinen Grund geprüft. Dein Vertrag ist "
                       "beendet, es wird nichts mehr abgebucht.",
        "undone_month": "Im laufenden Monat hast du damit wieder alle Minuten "
                        "von {old}, ohne dass du etwas nachzahlst.",
        "undone_next": "Ab dem {day} zahlst du wieder {price} im Monat.",
        "ended_open": "Dein Vertrag ist beendet, es wird nichts mehr "
                      "abgebucht. Was du für den neuen Monat schon bezahlt "
                      "hast, bekommst du ganz zurück.",
        "ended_back": "Wir erstatten {back} auf das Zahlungsmittel, mit dem "
                      "du bezahlt hast.",
        "done_withdraw": "Zu deinem Widerruf",
        "done_cancel": "Zu deiner Kündigung",
        "done_withdraw_in": "wir haben deinen Widerruf vom {day} geprüft.",
        "gone_subject": "Dein Konto ist gelöscht, dein Tarif ist beendet",
        "gone": "dein Konto bei CleoCuts ist gelöscht, mit allen Projekten "
                "und Videos.",
        "gone_plan": "Dein Tarif {plan} ist damit beendet. Es wird nichts "
                     "mehr abgebucht.",
        "gone_unused": "Er hatte noch nicht angefangen: Wir erstatten "
                       "{back}, alles, was du dafür bezahlt hast, auf das "
                       "Zahlungsmittel, mit dem du bezahlt hast.",
        "gone_unused_change": "Dein Wechsel zu {plan} hatte noch nicht "
                              "angefangen: Wir erstatten {back}, alles, was "
                              "du dafür bezahlt hast, auf das "
                              "Zahlungsmittel, mit dem du bezahlt hast.",
        "gone_kept": "Deinen Vertrag und die E-Mails dazu behalten wir, "
                     "solange das Gesetz es verlangt.",
        "gone_title": "Doch noch widerrufen?",
        "gone_until": "Deinen Vertrag kannst du noch bis zum {day} "
                      "widerrufen.",
        "gone_open": "Deinen Vertrag kannst du noch widerrufen.",
        "gone_back": "Dann behalten wir nur den Anteil für die Tage, an "
                     "denen dein Tarif lief, und erstatten dir den Rest.",
        "gone_how": "Das geht auf unserer Website, ohne Anmeldung. Gib dort "
                    "die E-Mail-Adresse an, mit der du gekauft hast: "
                    "{email}",
        "gone_link": "Vertrag widerrufen",
        "not_you": "Warst du das nicht? Dann antworte auf diese E-Mail.",
        "questions": "Fragen? Antworte auf diese E-Mail oder ruf an: "
                     "{phone}.",
        "bye": "Viele Grüße", "day": "1 Tag", "days": "{n} Tage",
        "for_day": "den einen Tag", "for_days": "die {n} Tage",
    },
    "en": {
        "hello": "Hello,",
        "cancel_title": "Cancellation received",
        "withdraw_title": "Withdrawal received",
        "received_at": "Received", "moment": "{day}, {time} (German time)",
        "via": "Sent with", "to": "Recipient",
        "cancel_button": "“Cancel now” on our website",
        "withdraw_button": "“Confirm withdrawal” on our website",
        "by_hand": "Letter, email or Link",
        "cancel_subject": "We received your cancellation",
        "cancel_in": "we received your cancellation {when}.",
        "withdraw_subject": "We received your withdrawal",
        "withdraw_in": "we received your withdrawal {when}.",
        "when": "on {day} at {time} (German time)", "when_day": "on {day}",
        "by": "It came with the email address {email}.",
        "by_withdraw": "It came with the email address {email}.",
        "contract": "Contract", "any": "CleoCuts subscription, monthly",
        "of": "CleoCuts {plan}, ordered on {day}",
        "kind": "Type", "ordinary": "Ordinary",
        "extraordinary": "Extraordinary, for good cause",
        "reason": "Reason", "end": "End of contract",
        "soon": "As soon as possible", "name": "Name", "email": "Email",
        "declared": "Your declaration",
        "i_withdraw": "“I withdraw from this contract.”",
        "next": "What happens next",
        "ends": "Your contract ends on {end}. Until then everything works as "
                "before. Nothing more is charged.",
        "ends_later": "Your contract ends on {end}. Until then everything "
                      "works as before and you pay as before. After that "
                      "nothing more is charged.",
        "ends_waiting": "Your contract ends on {end}. Nothing more is "
                        "charged. Your plan isn't running yet because the "
                        "email with your contract isn't out. If it doesn't "
                        "start by {by}, you get back everything you paid.",
        "ends_unpaid": "Your contract has ended. The last payment didn't go "
                       "through and you no longer have to make it. Nothing "
                       "more is charged. If you have only just made it, you "
                       "get that money back in full.",
        "month_over": "Your contract has ended. The month you paid for was "
                      "just over, and no new one begins. Nothing more is "
                      "charged. If the new month is paid already, you get "
                      "that money back in full.",
        "ends_open": "Your contract no longer renews. It ends on {end} at "
                     "the latest.",
        "open_month": "We haven't received a payment for the current month "
                      "yet. You weren't signed in, so we first check whether "
                      "this declaration comes from you, and write to you. If "
                      "it does, your contract ends at once. Whatever is "
                      "still charged for this month then comes back to you "
                      "in full.",
        "over": "Your contract ended on {end} already. Nothing more is "
                "charged.",
        "ends_latest": "Nothing more is charged. Your contract ends on {end} "
                       "at the latest. We check your reason and write to you "
                       "whether it ends earlier.",
        "check_reason": "We check your reason and write to you.",
        "order_over": "Your order of {at} has ended. You paid nothing and "
                      "owe nothing.",
        "order_over_unsure": "Your order of {at} has ended. You owe nothing. "
                             "If you paid just now, you get everything "
                             "back.",
        "plan_goes_on": "Your {plan} plan goes on.",
        "plan_ends": "Your {plan} plan ends on {end}.",
        "drops": "Your change to {plan} falls away with it.",
        "none": "We can't find a contract under this email address. Reply with "
                "the email address you used for buying, or with the invoice "
                "from Link.",
        "typed": "What else you entered isn't repeated here, because we don't "
                 "know the address. It is in the confirmation you can "
                 "download on our website after sending the form.",
        "counts": "The time above counts all the same.",
        "several": "Several contracts belong to this email address. None of "
                   "them renews, nothing more is charged. Should one go on? "
                   "Then reply to this email.",
        "several_later": "Several contracts belong to this email address. "
                         "Each ends with the first paid month that is over on "
                         "or after {wish}. Until then you pay as before, "
                         "after that nothing more is charged. Should one go "
                         "on? Then reply to this email.",
        "several_open": "Several contracts belong to this email address. None "
                        "of them renews. Should one go on? Then reply to this "
                        "email.",
        "refund": "Your plan has ended. We refund {back} ({price} minus "
                  "{days}) to the payment method you used.",
        "refund_full": "Your plan has ended. We refund {back}, the full "
                       "price, to the payment method you used.",
        "refund_none": "Your plan has ended.",
        "bank": "Depending on your bank, you will see the money in about 5 to "
                "10 business days.",
        "after": "You can still download finished videos, but new exports no "
                 "longer work.",
        "refund_sum": "Your plan has ended. We refund {back} to the payment "
                      "method you used.",
        "second_month": "What you paid after that comes back in full.",
        "change_undone": "You have withdrawn from your change to {plan}.",
        "check": "This email only confirms that we received it. We check your "
                 "withdrawal and write to you.",
        "stops": "Nothing more is charged. Your plan ends on {end} at the "
                 "latest.",
        "undone": "You have withdrawn from your change to {plan}. {old} "
                  "applies again{first}.",
        "first": ", first for {days} we credited",
        "undone_back": "We refund {back} ({paid} minus {days} of {plan}).",
        "undone_full": "We refund {back}, all you paid for the change.",
        "ended_early": "We have checked your reason. Your contract has ended, "
                       "nothing more is charged.",
        "undone_month": "For the current month you have all minutes of {old} "
                        "again, at no extra cost.",
        "undone_next": "From {day} on you pay {price} per month again.",
        "ended_open": "Your contract has ended, nothing more is charged. "
                      "What you have already paid for the new month comes "
                      "back in full.",
        "ended_back": "We refund {back} to the payment method you used.",
        "done_withdraw": "About your withdrawal",
        "done_cancel": "About your cancellation",
        "done_withdraw_in": "we have checked your withdrawal of {day}.",
        "gone_subject": "Your account is deleted, your plan has ended",
        "gone": "your CleoCuts account is deleted, with all projects and "
                "videos.",
        "gone_plan": "Your {plan} plan has ended with it. Nothing more is "
                     "charged.",
        "gone_unused": "It hadn't started yet: we refund {back}, everything "
                       "you paid for it, to the payment method you used.",
        "gone_unused_change": "Your change to {plan} hadn't started yet: we "
                              "refund {back}, everything you paid for it, to "
                              "the payment method you used.",
        "gone_kept": "We keep your contract and the emails about it for as "
                     "long as the law requires.",
        "gone_title": "Changed your mind about the contract?",
        "gone_until": "You can still withdraw from it until {day}.",
        "gone_open": "You can still withdraw from it.",
        "gone_back": "We then keep only the share for the days your plan ran, "
                     "and refund the rest.",
        "gone_how": "You do that on our website, without signing in. Enter "
                    "the email address you bought with there: {email}",
        "gone_link": "Withdraw from contract",
        "not_you": "Wasn't this you? Then reply to this email.",
        "questions": "Questions? Reply to this email or call: {phone}.",
        "bye": "Best regards", "day": "1 day", "days": "{n} days",
        "for_day": "the one day", "for_days": "the {n} days",
    },
}


class _Say:
    """One language's sentences, days and amounts."""

    def __init__(self, lang: str | None) -> None:
        self.lang = lang if lang in _SAYS else "de"

    def __call__(self, key: str, **values: Any) -> str:
        return _SAYS[self.lang][key].format(**values)

    def day(self, at: float) -> str:
        if self.lang == "de":
            return contract_texts.german_day(at)
        d = contract_math.day_of(at)
        return f"{d.day} {_MONTHS_EN[d.month - 1]} {d.year}"

    def time(self, at: float) -> str:
        return contract_math.berlin(at).strftime("%H:%M")

    def moment(self, at: float) -> str:
        """The day and the time, and whose it is. Also of an end: a plan
        stops at the hour it was ordered, not when that day is over."""
        return self("moment", day=self.day(at), time=self.time(at))

    def money(self, cents: int) -> str:
        german = contract_texts.eur(cents)
        if self.lang == "de":
            return german
        return "€" + (german.removesuffix(" €").replace(".", "")
                      .replace(",", "."))

    def days(self, n: int, key: str = "day") -> str:
        return self(key if n == 1 else f"{key}s", n=n)

    def wish(self, day: str) -> str:
        """The day the contract should end, as it was chosen: a date."""
        d = date.fromisoformat(day)
        return (contract_texts.german_day(d) if self.lang == "de"
                else f"{d.day} {_MONTHS_EN[d.month - 1]} {d.year}")

    def label(self, order: dict[str, Any] | None) -> str:
        """The contract as both forms, the receipts and the list name
        it."""
        if order is None:
            return self("any")
        if self.lang == "de":
            return contract_texts.order_label(order)
        lead = "" if order["kind"] == "new" else "Change to "
        return lead + self("of", plan=contract_texts.PLAN_NAMES[
            order["plan"]], day=self.day(order["ordered_at"]))


def label(order: dict[str, Any] | None, lang: str = "de") -> str:
    """"CleoCuts Pro, bestellt am 15. Dezember 2026"; without an order
    "CleoCuts-Abo, monatlich"."""
    return _Say(lang).label(order)


def declared_rows(decl: dict[str, Any], of: str, typed: bool = True
                  ) -> list[tuple[str, ...]]:
    """What was declared, line by line, as it was typed: in the mail and in
    the receipt to download (declarations.receipt). `of`: the contract.
    `typed` False: without what somebody wrote in their own words."""
    say = _Say(decl["lang"])
    rows: list[tuple[str, ...]] = []
    if decl["kind"] == "withdraw":
        rows.append(("row", say("declared"), say("i_withdraw")))
    rows.append(("row", say("contract"), of))
    if decl["kind"] == "cancel":
        rows.append(("row", say("kind"), say(decl["cancel_type"])))
        if decl["reason"] and typed:
            rows.append(("row", say("reason"), quoted(decl["reason"])))
        rows.append(("row", say("end"), say.wish(decl["wish_day"])
                     if decl["wish_day"] else say("soon")))
    if decl["name"] and typed:
        rows.append(("row", say("name"), quoted(decl["name"])))
    return rows


def received(decl: dict[str, Any]) -> str:
    """"am 22. Dezember 2026 um 14:32 Uhr"; of a letter only the day."""
    say = _Say(decl["lang"])
    return say("when_day" if decl["via"] == "owner" else "when",
               day=say.day(decl["received_at"]),
               time=say.time(decl["received_at"]))


def receipt(decl: dict[str, Any]) -> tuple[str, list[tuple[str, ...]]]:
    """The receipt to download, (title, blocks): what was typed and when it
    arrived, nothing else. It can be opened by whoever sent the form, so
    it must not say what we found (declarations.receipt)."""
    say = _Say(decl["lang"])
    title = say(f"{decl['kind']}_title")
    rows = declared_rows(decl, decl["label"] or say("any"))
    return title, [
        ("h1", title),
        ("row", say("received_at"), say.moment(decl["received_at"])
            if decl["via"] != "owner" else say.day(decl["received_at"])),
        ("row", say("via"), say("by_hand" if decl["via"] == "owner"
                                else f"{decl['kind']}_button")),
        *rows, ("row", say("email"), decl["email"]),
        ("row", say("to"), f"{operator().name}, {operator().address}")]


def _receipt(decl: dict[str, Any], order: dict[str, Any] | None,
             what_next: list[str], copy: bool, stranger: bool) -> Mail:
    """`copy`: to the account's own address, because another one was typed:
    it says which. `stranger`: the typed address fits nobody we know.
    Whoever typed it could put anything into the name and the reason and
    let us send it to anybody, so that mail leaves them out and says where
    they are."""
    say, kind = _Say(decl["lang"]), decl["kind"]
    blocks: list[tuple[str, ...]] = [
        ("p", say("hello")), ("p", say(f"{kind}_in", when=received(decl)))]
    if copy:
        blocks.append(("p", say("by" if kind == "cancel" else "by_withdraw",
                                email=quoted(decl["email"]))))
    blocks += declared_rows(decl, say.label(order), typed=not stranger)
    if stranger and (decl["name"] or decl["reason"]):
        blocks.append(("p", say("typed")))
    blocks.append(("h2", say("next")))
    blocks += [("p", text) for text in what_next]
    blocks.append(("p", say("not_you")))
    return _mail(say(f"{kind}_subject"), [*blocks, *_bye(say)],
                 lang=say.lang)


def _bye(say: _Say) -> list[tuple[str, ...]]:
    me = operator()
    return [("p", say("questions", phone=me.phone_with_hours
                      if say.lang == "de" else me.phone)),
            ("p", f"{say('bye')}\n{me.name}, CleoCuts")]


def _old_plan(say: _Say, order: dict[str, Any], ends_at: float | None
              ) -> str:
    """What a change that came to nothing leaves behind: the plan there was,
    for as long as its contract runs."""
    plan = contract_texts.PLAN_NAMES[order["from_plan"]]
    return (say("plan_ends", plan=plan, end=say.moment(ends_at)) if ends_at
            else say("plan_goes_on", plan=plan))


def _change_undone(say: _Say, order: dict[str, Any], ends_at: float | None
                   ) -> str:
    plan = contract_texts.PLAN_NAMES[order["plan"]]
    return f"{say('change_undone', plan=plan)} " + _old_plan(say, order,
                                                             ends_at)


def _order_over(say: _Say, order: dict[str, Any], numbers: dict[str, Any],
                ends_at: float | None = None) -> list[str]:
    out = [say("order_over_unsure" if numbers.get("unsure")
               else "order_over", at=say.moment(order["ordered_at"]))]
    if order["from_plan"]:
        out.append(_old_plan(say, order, ends_at))
    return out


def cancellation(decl: dict[str, Any], order: dict[str, Any] | None,
                 contract: dict[str, Any] | None, copy: bool = False,
                 stranger: bool = False) -> Mail:
    """Mail 4: a cancellation arrived: what was declared, when, and when the
    contract ends. `order`, `contract`: what it was found to be about, None
    when nothing matched. `copy`: the one to the account's own address
    when another one was typed ("Warst du das nicht?"). `stranger`: see
    _receipt."""
    say, numbers = _Say(decl["lang"]), decl["numbers"] or {}
    effect, ends = decl["effect"], decl["ends_at"]
    end = say.moment(ends) if ends else ""
    if effect == "order_over" and order:
        out = _order_over(say, order, numbers)
    elif effect == "none":
        out = [say("none"), say("counts")]
    elif numbers.get("several"):
        out = _several(say, decl, numbers)
    elif numbers.get("over"):
        out = [say("over", end=say.day(ends) if ends else "")]
        if numbers.get("second_month"):
            out.append(say("second_month"))
    elif numbers.get("unpaid"):
        out = [say("ends_unpaid")]
    elif numbers.get("month_over"):
        out = [say("month_over")]
    elif numbers.get("open_month"):
        out = [say("ends_open", end=end), say("open_month")]
    elif effect == "ends_latest":
        out = [say("ends_latest", end=end)]
    elif numbers.get("start_by") and not numbers.get("later"):
        out = [say("ends_waiting", end=end, by=say.day(numbers["start_by"]))]
    else:
        out = [say("ends_later" if numbers.get("later") else "ends",
                   end=end)]
    if (decl["cancel_type"] == "extraordinary"
            and decl["needs"] == "extraordinary"
            and out != [say("ends_latest", end=end)]):
        out.append(say("check_reason"))
    out += [say("drops", plan=contract_texts.PLAN_NAMES[p])
            for p in numbers.get("drops") or []]
    return _receipt(decl, order, out, copy, stranger)


def _several(say: _Say, decl: dict[str, Any], numbers: dict[str, Any]
             ) -> list[str]:
    """Several contracts fit: what becomes of all of them."""
    if numbers.get("open_month"):
        return [say("several_open"), say("open_month")]
    if numbers.get("later"):
        return [say("several_later", wish=say.wish(decl["wish_day"]))]
    return [say("several")]


def _refund(say: _Say, numbers: dict[str, Any]) -> list[str]:
    """What a withdrawn contract comes to."""
    back = numbers["back"]
    if back <= 0:
        out = [say("refund_none")]
    elif numbers.get("several_plans"):
        out = [say("refund_sum", back=say.money(back)), say("bank")]
    elif numbers["kept"] == 0:
        out = [say("refund_full", back=say.money(back)), say("bank")]
    else:
        out = [say("refund", back=say.money(back),
                   price=say.money(numbers["price"]),
                   days=say.days(numbers["days"])), say("bank")]
    if numbers.get("second_month"):
        out.append(say("second_month"))
    return [*out, say("after")]


def withdrawal(decl: dict[str, Any], order: dict[str, Any] | None,
               contract: dict[str, Any] | None, copy: bool = False,
               stranger: bool = False) -> Mail:
    """Mail 5: a withdrawal arrived, and what goes back (decl["numbers"]).
    As cancellation()."""
    say, numbers = _Say(decl["lang"]), decl["numbers"] or {}
    effect, ends_at = decl["effect"], (contract or {}).get("ends_at")
    if effect == "order_over" and order:
        out = _order_over(say, order, numbers, ends_at)
    elif effect == "refund":
        out = _refund(say, numbers)
    elif effect == "change_undone" and order:
        out = [_change_undone(say, order, ends_at)]
    elif effect == "none":
        out = [say("none"), say("counts")]
    else:
        out = [say("check")]
        if numbers.get("several"):
            out += _several(say, decl, numbers)
        elif numbers.get("over"):
            pass                 # over already: nothing ends or is charged
        elif numbers.get("unpaid") or numbers.get("month_over"):
            out.append(say("ends_unpaid" if numbers.get("unpaid")
                           else "month_over"))
        elif numbers.get("open_month"):
            out += [say("ends_open", end=say.moment(decl["ends_at"])),
                    say("open_month")]
        elif decl["ends_at"]:
            out.append(say("stops", end=say.moment(decl["ends_at"])))
    return _receipt(decl, order, out, copy, stranger)


def outcome(decl: dict[str, Any], order: dict[str, Any], *,
            undone: bool = False) -> Mail:
    """What the owner's button did about a declaration we had promised to
    check: a contract withdrawn after all ("refund"), a change of plan
    undone (`undone`), a contract ended early. Its numbers are in
    decl["numbers"]."""
    say, n = _Say(decl["lang"]), decl["numbers"] or {}
    names, kind = contract_texts.PLAN_NAMES, decl["kind"]
    if undone and order["kind"] == "downgrade":
        out = [_change_undone(say, order, n.get("plan_ends")),
               say("undone_month", old=names[order["from_plan"]])]
        if n.get("next_payment_at"):
            out.append(say("undone_next", day=say.day(n["next_payment_at"]),
                           price=say.money(n["price"])))
    elif undone:
        plan, old = names[order["plan"]], names[order["from_plan"]]
        credited = order["credit_days"] or 0
        out = [say("undone", plan=plan, old=old,
                   first=say("first", days=say.days(credited, "for_day"))
                   if credited else "")]
        if n["back"] > 0:
            out.append(say("undone_back", back=say.money(n["back"]),
                           paid=say.money(n["paid"]), plan=plan,
                           days=say.days(n["days"])) if n["kept"] else
                       say("undone_full", back=say.money(n["back"])))
            out.append(say("bank"))
    elif n.get("open_month") and decl["effect"] != "refund":
        out = [say("ended_open")]
    elif kind == "withdraw":
        out = _refund(say, n)
    else:
        out = [say("ended_early")]
        if n.get("back"):
            out += [say("ended_back", back=say.money(n["back"])),
                    say("bank")]
    blocks: list[tuple[str, ...]] = [("p", say("hello"))]
    if kind == "withdraw":
        blocks.append(("p", say("done_withdraw_in",
                                day=say.day(decl["received_at"]))))
    blocks += [("p", text) for text in out]
    return _mail(f"{say(f'done_{kind}')}: {say.label(order)}",
                 [*blocks, *_bye(say)], lang=say.lang)


def account_deleted(order: dict[str, Any], lang: str, *, withdraw: bool,
                    until: date | None, unused: dict[str, Any] | None = None
                    ) -> Mail:
    """An account went and ended its plan with it (backend/
    account_deletion.py). `order`: the contract's. `withdraw`: it still can
    be withdrawn, `until` that day (None: the 14 days haven't begun). Nobody
    can sign in for it any more, so the way there is the form that works
    without. `unused`: what was paid and hadn't started, `order` itself or a
    change of it: all of that goes back (orders.shut, plan_change.shut)."""
    say = _Say(lang)
    blocks: list[tuple[str, ...]] = [
        ("p", say("hello")), ("p", say("gone")),
        ("p", say("gone_plan", plan=contract_texts.PLAN_NAMES[
            order["plan"]])),
        ("p", say("gone_kept"))]
    if unused:
        blocks.insert(3, ("p", say(
            "gone_unused" if unused["id"] == order["id"]
            else "gone_unused_change",
            plan=contract_texts.PLAN_NAMES[unused["plan"]],
            back=say.money(unused["paid_amount"] or 0))
            + " " + say("bank")))
    if withdraw:
        blocks += [
            ("h2", say("gone_title")),
            ("p", (say("gone_until", day=say.wish(until.isoformat()))
                   if until else say("gone_open"))
             + " " + say("gone_back")),
            ("p", say("gone_how", email=order["email"])),
            ("link", say("gone_link"), app_url(WITHDRAW_PATH))]
    return _mail(say("gone_subject"), [*blocks, ("p", say("not_you")),
                                       *_bye(say)], lang=say.lang)


# ── to the owner ─────────────────────────────────────────────────────

_NEEDS = {
    "signed_out": "Kündigung oder Widerruf ohne Anmeldung",
    "late": "Widerruf nach der Frist",
    "after_change": "Widerruf des Vertrags nach einem Tarifwechsel",
    "several": "Erklärung, die zu mehreren Verträgen passt",
    "similar": "Erklärung mit einer anderen E-Mail als beim Kauf",
    "no_contract": "Erklärung, zu der wir keinen Vertrag finden",
    "extraordinary": "Kündigung aus wichtigem Grund",
    "change_withdrawn": "Widerruf eines Tarifwechsels",
    "refund_failed": "Erstattung hat nicht geklappt",
    "stripe_failed": "Stripe nimmt eine Kündigung oder einen Widerruf nicht "
                     "an",
    "mail_failed": "E-Mail kommt bei jemandem nicht an",
    "mail_held": "Zu viele Eingangsbestätigungen an eine Adresse",
    "not_unlocked": "Bezahlt, aber nicht freigeschaltet",
    "order_lost": "Abo ohne Bestellung in unserer Datenbank",
    "foreign_refund": "Link hat Geld erstattet",
    "dispute_lost": "Die Bank hat eine Zahlung zurückgeholt",
    "guard_stopped": "Kunde mit Tarif wurde von der Kostenbremse angehalten",
    "sign_in_gone": "Kunde mit Tarif, dessen Anmeldung es nicht mehr gibt",
    "outside_change": "Tarifwechsel, der nicht über unsere Seite lief",
    "charged_after_end": "Abgebucht, obwohl gekündigt war",
    "invoice_open": "Rechnung eines beendeten Vertrags ist noch offen",
    "portal_open": "Einstellungen im Stripe-Portal stimmen nicht",
    "price_wrong": "Preis bei Stripe stimmt nicht",
    "stripe_broken": "Bei Stripe klappt etwas nicht mehr",
}


def owner_notice(needs: dict[str, int]) -> Mail:
    """To the owner: which kinds of cases are new (needs → how many) and
    the link to the dashboard. Nothing about the customers."""
    n = sum(needs.values())
    return _mail(
        "Ein Fall wartet auf dich" if n == 1
        else f"{n} Fälle warten auf dich", [
            ("p", "Bitte sieh dir das heute noch an:"),
            *(("li", _NEEDS.get(code, code)
               + (f" ({k}-mal)" if k > 1 else ""))
              for code, k in needs.items()),
            ("link", "Zum Dashboard", app_url(ADMIN_PATH))])
