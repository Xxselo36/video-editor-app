"""Blocks to PDFs (backend/contract_pdf.py): what goes in is what can be
read in the file, whatever somebody typed; the same text gives the same
bytes."""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys

import pytest

from backend import (contract_deps, contract_math, contract_pdf,
                     contract_texts, mailer, orders, terms_text)
from conftest import REPO
from fakes import open_order, pdf_text


def flat(text: str) -> str:
    return " ".join(text.split())


def test_every_word_can_be_read(operator_set):
    name, data = contract_pdf.withdrawal()
    assert name == "Widerrufsbelehrung.pdf" and data.startswith(b"%PDF-")
    notice, form = pdf_text(data).split("\n")
    assert notice.endswith("Widerrufsbelehrung Seite 1 von 2")
    for kind, text in contract_texts.withdrawal_notice():
        assert flat(text) in notice, text
    # The form stands alone on its page, to be printed and sent.
    for kind, text in contract_texts.model_form():
        assert flat(text) in form, text
    assert "Vera Muster, Musterstraße 1, 12345 Musterstadt" in form


def test_blocks_and_mail_say_the_same():
    blocks = [("h1", "Titel"), ("h2", "Abschnitt"), ("p", "Absatz §§ 1 ff."),
              ("li", "Punkt"), ("row", "Preis", "29,99 €"),
              ("row", "Tarif", "Pro"), ("link", "Seite", "https://a.example"),
              ("break",), ("p", "Zweite Seite")]
    data = contract_pdf.render("Probe", blocks)
    first, second = pdf_text(data).split("\n")
    for word in ("Titel", "Abschnitt", "Absatz §§ 1 ff.", "Punkt", "Preis",
                 "29,99 €", "Seite: https://a.example"):
        assert word in first
    assert "Zweite Seite" in second and "Seite 2 von 2" in second
    assert b"/URI (https://a.example)" in data
    assert mailer.as_text(blocks) == (
        "Titel\n\nAbschnitt\n\nAbsatz §§ 1 ff.\n\n- Punkt\n\n"
        "Preis: 29,99 €\nTarif: Pro\n\nSeite: https://a.example\n\n"
        "Zweite Seite\n")


@pytest.mark.parametrize("typed", [
    "<b>&amp;</b> </para> <font color=red>", "Zoë Łukasiewicz-O'Neil",
    "Αλέξανδρος", "Анна Иванова", "李小龙", "김민준", "田中さくら",
    'a" onclick="x', "100 % \\ (1) [2] {3}",
])
def test_whatever_was_typed_stands_there(typed):
    data = contract_pdf.render("Probe", [
        ("row", "Name", typed), ("p", typed), ("li", typed),
        ("h2", typed), ("link", typed, "https://a.example/?q=" + "x")])
    assert pdf_text(data).count(flat(typed)) == 5


def test_what_no_font_has_is_not_silently_missing():
    text = pdf_text(contract_pdf.render("Probe", [("p", "a\U000102a7b")]))
    assert "a[U+102A7]b" in text


def test_right_to_left_names_are_drawn_as_they_are_read():
    """Arabic letters joined, and both scripts from the right: the page is
    drawn from the left, so the last letter comes first in it."""
    data = contract_pdf.render("Probe", [
        ("row", "Kunde", "محمد علي"), ("row", "Kunde", "רחל (Lena) כהן"),
        ("p", "Name: محمد"), ("h2", "רחל")])
    text = pdf_text(data)
    assert "Kunde \ufef2\ufee0\ufecb \ufeaa\ufee4\ufea4\ufee3 " in text
    assert "Kunde ןהכ (Lena) לחר Name: \ufeaa\ufee4\ufea4\ufee3 לחר" in text


def test_a_long_reason_in_hebrew_keeps_its_lines_in_order():
    words = [f"{'אבגדהוזחט'[i % 9]}{i}מילה" for i in range(60)]
    text = pdf_text(contract_pdf.render(
        "Probe", [("row", "Grund", " ".join(words))]))
    at = [text.index(f"הלימ{i}{'אבגדהוזחט'[i % 9]}") for i in (0, 20, 40, 59)]
    assert at == sorted(at)


def test_an_emoji_beside_a_name_is_left_out():
    text = pdf_text(contract_pdf.render("Probe", [
        ("row", "Kunde", "Lena \U0001f389 M\u00fcller \U0001f469\U0001f3fd"
                         "\u200d\U0001f3a4\ufe0f"),
        ("row", "Kunde", "\U0001f389")]))
    assert "Kunde Lena Müller" in text.replace("  ", " ")
    # Nothing but one: then its number is better than an empty line.
    assert text.count("[U+") == 1 and "Kunde [U+1F389]" in text


def test_long_words_and_many_lines_break():
    data = contract_pdf.render("Probe", [
        ("row", "Grund", "x" * 5000), ("p", "y" * 3000),
        ("row", "Zeilen", "\n".join(f"Zeile {i}" for i in range(200)))])
    text = pdf_text(data).replace(" ", "").replace("\n", "")
    assert text.count("x") >= 5000 and text.count("y") >= 3000
    assert "Zeile199" in text
    assert int(re.search(rb"/Count (\d+)", data)[1]) >= 4


def test_control_characters_do_no_harm():
    text = pdf_text(contract_pdf.render("Probe", [
        ("p", "a\x00b\x1b[31mc\u202ed\u200be")]))
    assert "ab[31mcde" in text


def test_the_same_text_is_the_same_file(operator_set):
    """Also in another process: a document is known by its hash, and one
    that differed in nothing but a date would be kept again and again."""
    _, data = contract_pdf.withdrawal()
    assert contract_pdf.withdrawal()[1] == data
    code = ("import hashlib; from backend import contract_pdf as p; "
            "print(hashlib.sha256(p.withdrawal()[1]).hexdigest())")
    other = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True,
        text=True, check=True)
    assert other.stdout.split()[-1] == hashlib.sha256(data).hexdigest()


def test_as_an_answer():
    r = contract_deps.pdf("AGB.pdf", b"%PDF-1", inline=True)
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'inline; filename="AGB.pdf"'
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["etag"] == f'"{hashlib.sha256(b"%PDF-1").hexdigest()}"'


def test_reportlab_is_only_loaded_for_a_pdf():
    """The API's start doesn't pay for it."""
    code = ("import sys, backend.contract_pdf, backend.orders_api; "
            "print('reportlab' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO,
                         capture_output=True, text=True, check=True)
    assert out.stdout.split()[-1] == "False"


# ── a whole contract ─────────────────────────────────────────────────

AT = 1_797_325_920.0            # 15 December 2026, 10:12 in Germany
MONTH_END = 1_800_004_320.0     # 15 January 2027, 10:12
WEEK = 7 * 86400.0


def an_order(kind: str, plan: str, page: dict, at: float, **fields) -> dict:
    row = open_order("user_a", plan, at=at, kind=kind,
                     texts=orders.texts_to_store(page),
                     ticks={t["key"]: t["text"] for t in page["ticks"]},
                     **fields)
    return {**row, "paid_at": at}


def pages(order: dict, contract: dict) -> list[str]:
    return pdf_text(contract_pdf.contract(order, contract)[1]).split("\n")


def whole(found: list[str]) -> str:
    return re.sub(r" \S+ Seite \d+ von \d+", "", " ".join(found))


def test_a_new_contract(operator_set):
    page = contract_texts.order_page("pro", 2999)
    order = an_order("new", "pro", page, AT, due=2999)
    found = pages(order, {"buyer_name": "Zoë Łukasiewicz",
                          "period_end": MONTH_END})
    text = whole(found)
    # What texts-order.md 6.2 asks of the mail it stands in for.
    for sentence in (
            "CleoCuts-Vertrag: Pro, 29,99 € im Monat",
            "Kunde Zoë Łukasiewicz", "E-Mail user.a@example.com",
            "Bestellt am 15. Dezember 2026, 10:12 Uhr (deutsche Zeit). "
            "Seitdem besteht der "
            "Vertrag.",
            "Tarif CleoCuts Pro, Monatsabo",
            "Preis 29,99 € im Monat, inkl. MwSt.",
            "Minuten 240 Minuten hochgeladenes Video in jedem bezahlten "
            "Monat.",
            "Pro Video Bis 60 Minuten in 1080p mit 30 fps, sonst bis 30. "
            "Höchstens 10 GB.",
            "Laufzeit 1 Monat, danach unbefristet, bis du kündigst.",
            "Kündigen Jederzeit zum Ende des bezahlten Monats, online unter "
            "https://cleocuts.com/cancel oder per E-Mail an "
            "hallo@example.com.",
            "Nächste Abbuchung am 15. Januar 2027. Auf deinem Kontoauszug "
            "beginnt sie mit „LINK.COM*“.",
            "Start Ab sofort.",
            "Vera Muster, Musterstraße 1, 12345 Musterstadt, Telefon 030 "
            "23125 000 (Mo bis Fr 10 bis 12 Uhr), hallo@example.com. Dahin "
            "gehen auch Fragen und Beschwerden.",
            "Verkauf und Zahlung laufen über Sold through Link, LLC, kurz "
            "Link, ein Unternehmen von Stripe (USA).",
            "Das hast du bei der Bestellung angekreuzt, am 15. Dezember "
            "2026, 10:12 Uhr"):
        assert sentence in text, sentence
    for line in page["box"]["lines"][:2] + page["box"]["lines"][3:4]:
        assert line in text
    for tick in page["ticks"]:
        assert flat(f"{tick['title']}: „{tick['text']}“") in text
    # With what the mail has attached, word for word.
    for blocks in (contract_texts.withdrawal_notice(),
                   contract_texts.model_form(),
                   contract_texts.after_the_form(), terms_text.blocks()):
        for _, *parts in blocks:
            for part in parts:
                assert flat(part) in text, part
    # The first form is on a page of its own, to be printed and sent.
    form = found[2]
    assert form.startswith("Muster-Widerrufsformular (Wenn Sie den Vertrag")
    assert flat(form).endswith("(*) Unzutreffendes streichen. CleoCuts-"
                               f"Vertrag Seite 3 von {len(found)}")
    assert "Für diesen Wechsel" not in text and "Heute bezahlt" not in text


def test_a_bigger_plan(operator_set):
    """Lena: Pro to Studio after 7 of 31 days (texts-order.md 7.2)."""
    now = AT + WEEK
    quote = contract_math.change_quote(
        old_price=2999, new_price=6999, now=now, period_start=AT,
        period_end=MONTH_END)
    order = an_order(
        "upgrade", "studio",
        contract_texts.upgrade_page("studio", 6999, "pro", quote, 10), now,
        from_plan="pro", due=quote.due, credit=quote.credit,
        credit_days=quote.days_left, carry_minutes=10, effective_at=now,
        paid_amount=4677)
    text = whole(pages(order, {"buyer_name": "Lena", "period_end":
                               MONTH_END}))
    for sentence in (
            "Tarif CleoCuts Studio, Monatsabo",
            "Heute bezahlt 46,77 € (69,99 € minus 23,22 € für 24 nicht "
            "genutzte Tage Pro). Du hast 10 Minuten mehr genutzt, als auf "
            "deine bezahlten Tage entfallen. Sie zählen im neuen Monat mit: "
            "Du startest mit 620 Minuten.",
            "Nächste Abbuchung am 22. Januar 2027.",
            "Für diesen Wechsel hast du ein eigenes Widerrufsrecht. "
            "Widerrufst du ihn, gilt wieder dein Tarif Pro, zuerst für die "
            "24 Tage, die wir dir angerechnet haben. Was du für den Wechsel "
            "gezahlt hast, bekommst du zurück, abzüglich des Anteils für die "
            "Tage in Studio. Beispiel nach 7 Tagen: Wir behalten 15,80 € und "
            "erstatten 30,97 €. Verbraucher haben das folgende "
            "Widerrufsrecht:"):
        assert sentence in text, sentence
    # On the last day, and when the customer ticked nothing (a change made
    # elsewhere): nothing may be kept, so nothing is said of it.
    one = contract_pdf.change_right({**order, "credit_days": 1})
    assert "zuerst für den Tag, den wir dir angerechnet haben." in one
    none = contract_pdf.change_right({**order, "credit_days": 0, "ticks": {}})
    assert none == ("Für diesen Wechsel hast du ein eigenes Widerrufsrecht. "
                    "Widerrufst du ihn, gilt wieder dein Tarif Pro. Was du "
                    "für den Wechsel gezahlt hast, bekommst du zurück.")
    assert "angekreuzt" not in whole(pages({**order, "ticks": {}}, {}))


def test_a_smaller_plan(operator_set):
    order = an_order(
        "downgrade", "starter",
        contract_texts.downgrade_page("starter", 1199, MONTH_END, False), AT,
        from_plan="pro", due=0, effective_at=MONTH_END)
    text = whole(pages(order, {"buyer_name": None, "period_end": MONTH_END}))
    for sentence in (
            "CleoCuts-Tarifwechsel: Starter, 11,99 € im Monat",
            "Nächste Abbuchung am 15. Januar 2027.",
            "Start Am 15. Januar 2027. Bis dahin bleibt alles, wie es ist.",
            "Für diesen Wechsel hast du ein eigenes Widerrufsrecht. "
            "Widerrufst du ihn, bleibt dein Tarif Pro."):
        assert sentence in text, sentence
    assert "Heute bezahlt" not in text and "Sofort starten" not in text
    assert "Kunde" not in text.split("Dein Vertrag")[0]


def test_a_contract_says_what_was_agreed_not_what_holds_today(
        operator_set, monkeypatch):
    """Our address, the terms and the boxes change; a contract from before
    keeps its own."""
    order = an_order("new", "pro", contract_texts.order_page("pro", 2999), AT)
    contract = {"buyer_name": "Lena", "period_end": MONTH_END}
    before = whole(pages(order, contract))
    monkeypatch.setenv("CLEO_OPERATOR_STREET", "Neue Gasse 9")
    monkeypatch.setattr(terms_text, "VERSION", "2028-01-01")
    monkeypatch.setattr(contract_texts, "tick_text", lambda key: "anders")
    after = whole(pages(order, contract))
    assert after == before and "Neue Gasse 9" not in after
    # An order that kept none (made by hand) gets today's.
    bare = {**order, "texts": {k: v for k, v in order["texts"].items()
                               if k != "legal"}}
    assert "Neue Gasse 9" in whole(pages(bare, contract))


def test_a_name_that_wants_to_be_more(operator_set):
    order = an_order("new", "pro", contract_texts.order_page("pro", 2999), AT)
    _, data = contract_pdf.contract(order, {
        "buyer_name": 'Lena</font> <a href="https://x.example">win</a>\n'
                      "shop.example", "period_end": MONTH_END})
    text = whole(pdf_text(data).split("\n"))
    assert "Lena</font>" in text and "shop. example" in text
    assert b"x.example" not in data
