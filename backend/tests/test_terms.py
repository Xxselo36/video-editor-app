"""The terms (backend/terms_text.py): the reviewed sentences, complete and
in their order, on the page, in the PDF and behind the links of the order
page."""
from __future__ import annotations

import hashlib
import re

import pytest

from backend import (contract_pdf, contract_texts, exports, length_cap,
                     terms_text)
from backend.operator_data import has_placeholder
from fakes import pdf_text

# Every sentence as it was compared with the reviewed document
# (texts-rules.md 3; 2, 3, 4, 5, 6 and 15 with
# web/src/app/terms/BetaTerms.tsx) on 23 December 2026. A change here changes what customers agree to: then
# terms_text.VERSION changes, too.
WORDING = "b1752f03de411f55d42d81f9621a8db2c515ad6f3971ccf8b9e4af20b358b6b9"

KEYS = ["partner", "service", "account", "content", "assurances", "forbidden",
        "storage", "plans", "end", "widerruf", "defects", "liability",
        "changes", "data", "final"]


@pytest.fixture
def placeholders(monkeypatch):
    for name in ("NAME", "STREET", "CITY", "PHONE", "HOURS", "EMAIL"):
        monkeypatch.delenv(f"CLEO_OPERATOR_{name}", raising=False)
    monkeypatch.delenv("CLEO_APP_URL", raising=False)


def words() -> str:
    return "\n".join(b[1] for b in terms_text.blocks() if len(b) > 1)


def test_the_wording(placeholders):
    assert terms_text.VERSION == "2026-12-23"
    assert hashlib.sha256(words().encode()).hexdigest() == WORDING


def test_the_sections_and_their_order(operator_set):
    sections = terms_text.sections()
    assert [s["key"] for s in sections] == KEYS
    assert [s["title"].split(".")[0] for s in sections] == [
        str(n) for n in range(1, 16)]
    for s in sections:
        assert s["blocks"][0] == ("h2", s["title"])
        assert len(s["blocks"]) > 1
        assert {b[0] for b in s["blocks"]} <= {"h1", "h2", "h3", "p", "li",
                                               "break"}


def test_section_10_is_the_official_text(operator_set):
    """The notice, the form and our two paragraphs after it, each word from
    contract_texts, and nothing about a second way (BGH I ZR 28/22)."""
    [ten] = [s for s in terms_text.sections() if s["key"] == "widerruf"]
    texts = [b for b in ten["blocks"] if b[0] != "break"]
    assert texts == [
        ("h2", "10. Widerruf"), ("p", contract_texts.NOTICE_INTRO),
        *contract_texts.withdrawal_notice(), *contract_texts.model_form(),
        *contract_texts.after_the_form()]
    assert "Link" not in " ".join(b[1] for b in texts)


def test_words_that_void_terms(operator_set):
    """texts-rules.md 5 and 6: each of these stood in the old terms."""
    text = words()
    for bad in ("verfallen", "Guthaben", "Credits", "verlängert sich",
                "Merchant of Record", "Rechenleistung", "Geld-zurück",
                "angemessener Ankündigung", "in unserem Namen aus"):
        assert bad not in text, bad
    assert "Schweigen ist keine Zustimmung." in text
    assert "Pflichten, ohne die der Vertrag gar nicht" in text


def test_the_numbers_are_the_servers(operator_set, monkeypatch):
    """What the terms promise is what the server's defaults give."""
    text = words()
    assert "Starter 90 Minuten, Pro 240 Minuten, Studio 630 Minuten" in text
    assert f"höchstens {exports.exports_per_video():.0f}-mal" in text
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "60")
    assert (f"bis {length_cap.light_minutes():.0f} Minuten, wenn die "
            "Aufnahme") in text
    # Pro after 7 of 31 days: the two examples are the code's own numbers.
    from backend import contract_math
    assert contract_math.carried_minutes(64 * 60, 240, 7, 31) == 10
    assert "startet dein neuer Monat mit 10 genutzten Minuten" in text


@pytest.mark.parametrize("name", ["DATA_PAGE", "DATA_FORMAT",
                                  "INTERNAL_DATA"])
def test_nothing_is_open_any_more(operator_set, monkeypatch, name):
    """The page "Wo deine Daten liegen" is there (the web app's own test
    holds its address against ours, lib/paths.test.ts). A [placeholder]
    that comes back makes the terms unfinished: nothing is sold live."""
    assert "steht hier: https://cleocuts.com/data." in words()
    assert not terms_text.unfinished() and not has_placeholder(words())
    monkeypatch.setattr(terms_text, name, "[noch offen]")
    assert terms_text.unfinished() and has_placeholder(words())


def test_the_page_and_the_pdf_say_the_same(client, shop):
    page = client.get("/billing/terms").json()
    assert page["version"] == terms_text.VERSION
    pdf = client.get("/billing/documents/terms.pdf")
    assert pdf.headers["content-disposition"] == 'inline; filename="AGB.pdf"'
    text = pdf_text(pdf.content)
    # A sentence may go on on the next page, after the footer.
    flat = re.sub(r" AGB Seite \d+ von \d+", "", text).replace("\n", " ")
    assert "Stand: 23. Dezember 2026" in flat
    for section in page["sections"]:
        for block in section["blocks"]:
            for part in block[1:]:
                assert " ".join(part.split()) in flat, part
    # The form alone on its page, ours follows on the next.
    [form] = [p for p in text.split("\n") if "Muster-Widerrufsformular (" in p]
    assert form.startswith("Muster-Widerrufsformular")
    assert "Wann das Widerrufsrecht früher endet" not in form


def test_the_order_page_names_them(operator_set):
    page = contract_texts.order_page("pro", 2999)
    links = [p["href"] for f in page["facts"] for p in f["parts"]
             if isinstance(p, dict)]
    assert "/terms#widerruf" in links       # sections()["widerruf"]
    assert "/billing/documents/terms.pdf" in links
    assert contract_pdf.terms()[0] == "AGB.pdf"
