"""Blocks to PDFs (backend/contract_pdf.py): what goes in is what can be
read in the file, whatever somebody typed; the same text gives the same
bytes."""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys

import pytest

from backend import contract_deps, contract_pdf, contract_texts, mailer
from conftest import REPO
from fakes import pdf_text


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
    assert r.headers["x-content-sha256"] == hashlib.sha256(
        b"%PDF-1").hexdigest()


def test_reportlab_is_only_loaded_for_a_pdf():
    """The API's start doesn't pay for it."""
    code = ("import sys, backend.contract_pdf, backend.orders_api; "
            "print('reportlab' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO,
                         capture_output=True, text=True, check=True)
    assert out.stdout.split()[-1] == "False"
