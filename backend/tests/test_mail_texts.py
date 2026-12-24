"""What our mails say (backend/mail_texts.py): every sentence of the drafts
(texts-order.md 6 and 7.2, ui-plan.md, decisions.md 2.1), the official
texts letter by letter, and nothing that doesn't belong in them."""
from __future__ import annotations

import html
import re
from datetime import date

import pytest

from backend import (contract_math, contract_texts, contracts, declarations,
                     mail_texts, mailer)
from fakes import pdf_text
from test_declarations import (BUY, JAN_15, at, order_of,  # noqa: F401
                               world)

BYE = "Viele Grüße\nVera Muster, CleoCuts\n"


@pytest.fixture
def sold(world, add_contract):  # noqa: F811
    """An order and its contract: Pro, 15 December 2026, 10:12."""
    contract = add_contract()
    return order_of(contract), contract


def upgrade(order, **changes):
    now = at(22, 13)
    quote = contract_math.change_quote(
        old_price=2999, new_price=6999, now=now, period_start=BUY,
        period_end=JAN_15)
    return {**order, "kind": "upgrade", "plan": "studio", "from_plan": "pro",
            "amount": 6999, "due": quote.due, "paid_amount": quote.due,
            "credit": quote.credit, "credit_days": quote.days_left,
            "carry_minutes": 10, "effective_at": now, "ordered_at": now,
            "pay_until": now + 23 * 3600,
            "pay_url": "https://invoice.stripe.com/i/1",
            "texts": contract_texts.upgrade_page("studio", 6999, "pro",
                                                 quote, 10), **changes}


def downgrade(order):
    ticks = {k: v for k, v in order["ticks"].items() if k != "start_now"}
    return {**order, "kind": "downgrade", "plan": "starter",
            "from_plan": "pro", "amount": 1199, "due": 0, "paid_amount": None,
            "ordered_at": at(20, 13), "effective_at": JAN_15, "ticks": ticks,
            "texts": contract_texts.downgrade_page("starter", 1199, JAN_15,
                                                   False)}


def decl(kind="cancel", effect="ends", **fields):
    return {"id": "d_1", "kind": kind, "via": "account", "effect": effect,
            "needs": None, "received_at": at(22, 13), "ends_at": JAN_15,
            "name": "Lena Beispiel", "email": "lena@example.com",
            "lang": "de", "cancel_type": "ordinary", "reason": None,
            "wish_day": None, "label": None, "numbers": {}, **fields}


def holds(mail, *sentences):
    for s in sentences:
        assert s in mail.text, s


def same_words(mail):
    """Plain text and HTML say the same."""
    body = re.sub(r"<head>.*?</head>", "", mail.html)
    shown = html.unescape(re.sub(r"<[^>]+>", " ", body))
    words = re.sub(r"https?://\S+", " ", mail.text)
    shown = re.sub(r"https?://\S+", " ", shown)

    def bare(text):
        return re.sub(r"[\s•:-]+", "", text)
    assert bare(shown) == bare(words)


# ── the order ────────────────────────────────────────────────────────


def test_the_order_is_there(world, sold):  # noqa: F811
    order = {**sold[0], "pay_url": "https://checkout.stripe.com/c/x"}
    mail = mail_texts.order_received(order)
    assert mail.subject == "Bestellt: CleoCuts Pro, 29,99 € im Monat"
    holds(mail,
          "deine Bestellung vom 15. Dezember 2026, 10:12 Uhr (deutsche "
          "Zeit) ist da: "
          "CleoCuts Pro, 29,99 € im Monat, inkl. MwSt. Damit besteht dein "
          "Vertrag mit Vera Muster.",
          "Schon bezahlt?\n\nDann musst du nichts tun. Der ganze Vertrag "
          "kommt gleich in einer zweiten E-Mail.",
          "Noch nicht bezahlt?", "https://checkout.stripe.com/c/x",
          "Bezahlst du bis 16. Dezember 2026, 10:12 Uhr (deutsche Zeit) "
          "nicht, endet der "
          "Vertrag von selbst und du schuldest nichts.",
          "Fragen? Schreib an hallo@example.com oder ruf an: ", BYE)
    assert 'href="https://checkout.stripe.com/c/x"' in mail.html
    assert mail.attachments == ()
    same_words(mail)


def test_the_bank_wants_an_approval(world, sold):  # noqa: F811
    mail = mail_texts.order_received(upgrade(sold[0]))
    assert mail.subject == "Bestellt: CleoCuts Studio, 69,99 € im Monat"
    holds(mail, "Wechsel zu CleoCuts Studio, 69,99 € im Monat, inkl. MwSt. "
                "Heute zahlst du 46,77 €.",
          "Passiert das bis 23. Dezember 2026, 13:12 Uhr (deutsche Zeit) "
          "nicht, bleibt dein "
          "Tarif Pro und du schuldest für den Wechsel nichts.",
          "Zur Freigabe: https://invoice.stripe.com/i/1")


# ── the contract ─────────────────────────────────────────────────────


def test_the_mail_is_the_contract(world, sold):  # noqa: F811
    order, contract = sold
    mail = mail_texts.contract(order, contract)
    assert mail.subject == "Dein CleoCuts-Vertrag: Pro, 29,99 € im Monat"
    holds(mail, "Hallo Lena,",
          "deine Zahlung ist da, dein Tarif wird jetzt freigeschaltet. Diese "
          "E-Mail ist deine Vertragsbestätigung. Heb sie bitte auf.",
          "Bestellt am: 15. Dezember 2026, 10:12 Uhr (deutsche Zeit). "
          "Seitdem besteht der "
          "Vertrag.", "Tarif: CleoCuts Pro, Monatsabo",
          "Preis: 29,99 € im Monat, inkl. MwSt.",
          "Minuten: 240 Minuten hochgeladenes Video in jedem bezahlten "
          "Monat.", "Laufzeit: 1 Monat, danach unbefristet, bis du kündigst.",
          "Nächste Abbuchung am 15. Januar 2027.", "„LINK.COM*“",
          "https://cleocuts.com/cancel", "Start: Ab sofort.",
          "Vera Muster, Musterstraße 1, 12345 Musterstadt",
          "Das hast du bei der Bestellung angekreuzt, am 15. Dezember 2026, "
          "10:12 Uhr", "Unsere AGB, Stand ",
          "Widerrufsbelehrung mit Formular (PDF)", BYE)
    for text in order["ticks"].values():
        assert f"„{text}“" in mail.text
    # The law's texts whole, in the mail itself and in the file.
    official = [b[1] for b in [*contract_texts.withdrawal_notice(),
                               *contract_texts.model_form()]]
    files = dict(mail.attachments)
    assert list(files) == ["AGB.pdf", "Widerrufsbelehrung.pdf"]
    printed = pdf_text(files["Widerrufsbelehrung.pdf"]).replace("\n", " ")
    for text in official:
        assert text in mail.text and html.escape(text) in mail.html
        assert text in printed
    joined = "\n\n".join(official)
    assert joined in mail.text                  # nothing between them
    same_words(mail)


def test_a_customer_without_a_name(world, sold):  # noqa: F811
    order, contract = sold
    for name in (None, "", "  "):
        mail = mail_texts.contract(order, {**contract, "buyer_name": name})
        assert "Hallo,\n" in mail.text
    mail = mail_texts.contract(order, {
        **contract, "buyer_name": "https://evil.example <b>x</b>"})
    assert "https://evil" not in mail.text and "<b>x" not in mail.html


def test_a_bigger_plan(world, sold):  # noqa: F811
    mail = mail_texts.plan_change(upgrade(sold[0]), sold[1])
    assert mail.subject == "Dein Tarifwechsel: Studio, 69,99 € im Monat"
    holds(mail, "deine Bestellung vom 22. Dezember 2026, 14:12 Uhr (deutsche "
          "Zeit) ist da. "
                "Seit heute hast du CleoCuts Studio. Diese E-Mail ist deine "
                "Vertragsbestätigung.",
          "Heute bezahlt: 46,77 € (69,99 € minus 23,22 € für 24 nicht "
          "genutzte Tage Pro).", "Du startest mit 620 Minuten.",
          "Nächste Abbuchung am 22. Januar 2027.",
          "Beispiel nach 7 Tagen: Wir behalten 15,80 € und erstatten "
          "30,97 €.", "Muster-Widerrufsformular")
    assert len(mail.attachments) == 2
    same_words(mail)


def test_a_smaller_plan(world, sold):  # noqa: F811
    mail = mail_texts.plan_change(downgrade(sold[0]), sold[1])
    assert mail.subject == ("Dein Tarifwechsel: Starter ab 15. Januar 2027, "
                            "11,99 € im Monat")
    holds(mail, "Ab dem 15. Januar 2027 hast du CleoCuts Starter. Bis dahin "
                "bleibt alles, wie es ist.",
          "Widerrufst du ihn, bleibt dein Tarif Pro.")
    assert "Heute bezahlt" not in mail.text
    assert "Sofort starten:" not in mail.text


def test_a_change_made_elsewhere(world, sold):  # noqa: F811
    """On link.com: nobody ordered or ticked anything on our page."""
    mail = mail_texts.plan_change(upgrade(sold[0], ticks={}), sold[1])
    holds(mail, "dein Tarif wurde am 22. Dezember 2026 gewechselt.",
          "Was du für den Wechsel gezahlt hast, bekommst du zurück.")
    assert "angekreuzt" not in mail.text and "Wir behalten 15" not in (
        mail.text)


def test_no_order_mail_says_what_link_says(world, sold):  # noqa: F811
    """No advertising, no invoice number, no tax amount (decisions L7)."""
    order, contract = sold
    for mail in (mail_texts.contract(order, contract),
                 mail_texts.plan_change(upgrade(order), contract),
                 mail_texts.order_received({**order, "pay_url": "x"})):
        for word in ("Rechnungsnummer", "19 %", "Umsatzsteuer", "Angebot:",
                     "in_new"):
            assert word not in mail.text


# ── the receipts ─────────────────────────────────────────────────────


def test_both_languages_have_every_sentence():
    german, english = mail_texts._SAYS["de"], mail_texts._SAYS["en"]
    assert set(german) - set(english) == set()
    assert set(english) - set(german) == {"of"}   # de: contract_texts
    for key in german:
        fields = re.compile(r"\{(\w+)\}")
        assert sorted(fields.findall(german[key])) == sorted(
            fields.findall(english[key])), key


def test_every_effect_has_a_mail_in_both_languages(world, sold):  # noqa: F811
    order, contract = sold
    numbers = {"paid": 2999, "price": 2999, "kept": 677, "back": 2322,
               "days": 7, "month_days": 31}
    for lang in ("de", "en"):
        for effect in declarations.EFFECTS:
            for write, kind in ((mail_texts.cancellation, "cancel"),
                                (mail_texts.withdrawal, "withdraw")):
                about = (downgrade(order) if effect == "change_undone"
                         else order)
                for more in ({}, {"several": True}, {"over": True}):
                    mail = write(decl(kind, effect, lang=lang, numbers={
                        **numbers, **more}), about, contract)
                    assert mail.subject and "{" not in mail.text
                    assert ("Hello," if lang == "en" else "Hallo,") in (
                        mail.text)
                    same_words(mail)
                    # Received, never confirmed.
                    assert "Widerruf ist bestätigt" not in mail.text


def test_the_draft_of_a_cancellation(world, sold):  # noqa: F811
    mail = mail_texts.cancellation(decl(), *sold)
    holds(mail, "deine Kündigung ist am 22. Dezember 2026 um 14:12 Uhr "
          "(deutsche Zeit) "
                "eingegangen.",
          "Vertrag: CleoCuts Pro, bestellt am 15. Dezember 2026",
          "Art: Ordentlich", "Ende des Vertrags: So bald wie möglich",
          "Dein Vertrag endet am 15. Januar 2027, 10:12 Uhr (deutsche "
          "Zeit). Bis dahin nutzt du alles "
          "wie bisher.", "Warst du das nicht? Dann antworte auf diese "
          "E-Mail.", BYE)
    # Nobody is addressed by a name anybody could have typed.
    assert "Hallo Lena" not in mail.text


def test_in_english(world, sold):  # noqa: F811
    mail = mail_texts.withdrawal(decl("withdraw", "refund", lang="en",
                                      numbers={"price": 2999, "kept": 97,
                                               "back": 2902, "days": 1}),
                                 *sold)
    assert mail.subject == "We received your withdrawal"
    holds(mail, "on 22 December 2026 at 14:12 (German time)",
          "Contract: CleoCuts Pro, ordered on 15 December 2026",
          "We refund €29.02 (€29.99 minus 1 day)")
    assert mail_texts.label(upgrade(sold[0]), "en") == (
        "Change to CleoCuts Studio, ordered on 22 December 2026")
    assert mail_texts._Say("en").money(123456) == "€1234.56"


def test_what_was_typed_advertises_nothing(world, sold):  # noqa: F811
    typed = "Jetzt gewinnen: https://evil.example/x\nwww.shop.example <a>"
    mail = mail_texts.cancellation(decl(
        name=typed, reason=typed, cancel_type="extraordinary",
        effect="ends_latest"), *sold, copy=True)
    for text in (mail.text, mail.html):
        assert "https://evil" not in text and "evil.example" not in text
        assert "www.shop" not in text
    assert "<a>" not in mail.html and "evil" not in mail.subject
    assert mail.html.count("<a ") == 0


# ── an account that is gone, and its plan with it ────────────────────


def test_a_plan_that_ended_with_its_account(world, sold):  # noqa: F811
    order, _ = sold
    mail = mail_texts.account_deleted(order, "de", withdraw=True,
                                      until=date(2026, 12, 29))
    assert mail.subject == "Dein Konto ist gelöscht, dein Tarif ist beendet"
    holds(mail, "dein Konto bei CleoCuts ist gelöscht, mit allen Projekten "
                "und Videos.",
          "Dein Tarif Pro ist damit beendet. Es wird nichts mehr abgebucht.",
          "Deinen Vertrag kannst du noch bis zum 29. Dezember 2026 "
          "widerrufen. Dann behalten wir nur den Anteil für die Tage, an "
          "denen dein Tarif lief, und erstatten dir den Rest.",
          "Das geht auf unserer Website, ohne Anmeldung. Gib dort die "
          f"E-Mail-Adresse an, mit der du gekauft hast: {order['email']}",
          "Vertrag widerrufen: https://cleocuts.com/withdraw",
          "Warst du das nicht? Dann antworte auf diese E-Mail.", BYE)
    assert 'href="https://cleocuts.com/withdraw"' in mail.html
    # Not much more than that: nobody is asked to stay.
    assert mail.attachments == () and "schade" not in mail.text


def test_after_a_deletion_in_every_case_and_both_languages(  # noqa: F811
        world, sold):
    order, _ = sold
    for lang, link in (("de", "ohne Anmeldung"), ("en", "without signing in")):
        for withdraw, until in ((True, date(2026, 12, 29)), (True, None),
                                (False, None)):
            mail = mail_texts.account_deleted(order, lang, withdraw=withdraw,
                                              until=until)
            assert "{" not in mail.text and "None" not in mail.text
            assert (link in mail.text) is withdraw
            assert ("/withdraw" in mail.html) is withdraw
            assert ("29" in mail.text.replace("29,99", "")) is bool(until)
            same_words(mail)


# ── to the owner ─────────────────────────────────────────────────────


def test_every_kind_of_case_has_a_name(world):  # noqa: F811
    assert set(mail_texts._NEEDS) == set(declarations.NEEDS)
    assert set(declarations._ACTIONS) <= set(declarations.NEEDS)
    mail = mail_texts.owner_notice({"late": 2, "refund_failed": 1})
    assert mail.subject == "3 Fälle warten auf dich"
    holds(mail, "- Widerruf nach der Frist (2-mal)",
          "- Erstattung hat nicht geklappt\n")


def test_the_mails_leave_as_they_are(world, sold):  # noqa: F811
    """Through the outbox and back: nothing holds a placeholder, everything
    is small enough for the service."""
    order, contract = sold
    from backend import accounts
    row = accounts._tx(lambda conn: mailer.enqueue_tx(
        conn, "contract", order["email"],
        mail_texts.contract(order, contract), key="c",
        order_id=order["id"]))
    assert mailer.deliver(row["id"]) == "accepted"
    sent = world.mail.last()
    assert set(sent.attachments) == {"AGB.pdf", "Widerrufsbelehrung.pdf"}
    size = len(sent.html) + sum(map(len, sent.attachments.values()))
    assert size < 2_000_000
    assert contracts.mail_get(row["id"])["body_text"] == sent.text
