"""The sentences of ordering, changing and withdrawing
(backend/contract_texts.py).

The withdrawal notice and the model form are the law's (Anlage 1 and 2 zu
Art. 246a § 1 EGBGB, notice in the version of 19 June 2026). One changed
comma can cost their protection, so they are held by the hash of the
reviewed document's wording: if one of these two tests fails, the text is
wrong, not the test.
"""
from __future__ import annotations

import hashlib
import json
import re

import pytest

from backend import contract_math, contract_texts as T, operator_data
from backend.operator_data import has_placeholder

# The reviewed wording with its placeholders, paragraphs joined by "\n".
NOTICE = "9e4070d7251a73cca184d1f312bc2a166c1bd982471533542301902d7a06be71"
FORM = "3f724312d14141530baf9409888535210d95351d2b94587ae370b56cf407cdf5"


@pytest.fixture
def placeholders(monkeypatch):
    """Our data as the document writes it."""
    for name, value in {"NAME": "[Vorname Nachname]", "STREET": "[Straße",
                        "CITY": "PLZ Ort]", "PHONE": "[Telefonnummer]",
                        "EMAIL": "[E-Mail-Adresse]"}.items():
        monkeypatch.setenv(f"CLEO_OPERATOR_{name}", value)


def official(blocks) -> str:
    text = "\n".join(t for _, t in blocks).replace(
        T.withdraw_address(),
        "[Internetadresse der Seite „Vertrag widerrufen“]")
    return hashlib.sha256(text.encode()).hexdigest()


def test_the_withdrawal_notice_is_the_official_one(placeholders):
    assert official(T.withdrawal_notice()) == NOTICE


def test_the_model_form_is_the_official_one(placeholders):
    assert official(T.model_form()) == FORM


def test_we_are_the_only_recipient(operator_set, monkeypatch):
    monkeypatch.setenv("CLEO_APP_URL", "https://app.example.com/")
    text = " ".join(t for _, t in T.withdrawal_notice())
    assert ("(Vera Muster, Musterstraße 1, 12345 Musterstadt, 030 23125 000, "
            "hallo@example.com)") in text
    assert "unter https://app.example.com/withdraw ausüben" in text
    for blocks in (T.withdrawal_notice(), T.model_form()):
        assert not any("Link" in t for _, t in blocks)
        assert not has_placeholder(" ".join(t for _, t in blocks).replace(
            "(*)", ""))


# ── the order page ───────────────────────────────────────────────────


def test_the_order_page_of_pro(operator_set):
    page = T.order_page("pro", 2999)
    assert page["title"] == "CleoCuts Pro, 29,99 € im Monat"
    assert page["steps"]["text"].startswith(
        "Mit „Zahlungspflichtig bestellen“ bestellst du hier verbindlich, und "
        "der Vertrag kommt zustande.")
    assert [f["key"] for f in page["facts"]] == [
        "provider", "seller", "pay", "begin", "withdraw", "defects",
        "updates", "tech", "record", "language", "countries", "edit",
        "legal"]
    assert T.plain(page["facts"][0]["parts"]) == (
        "Vera Muster, Musterstraße 1, 12345 Musterstadt, Telefon 030 23125 "
        "000 (Mo bis Fr 10 bis 12 Uhr), hallo@example.com. Dahin gehen auch "
        "Fragen und Beschwerden.")
    assert page["box"] == {
        "title": "CleoCuts Pro, Monatsabo",
        "lines": [
            "240 Minuten hochgeladenes Video in jedem bezahlten Monat. Jedes "
            "Video zählt mindestens 1 Minute. Nicht genutzte Minuten werden "
            "nicht übernommen.",
            "Alle Funktionen, Export bis 1080p. 3 Exporte pro Video, danach "
            "nur noch herunterladen.",
            "Pro Video bis 60 Minuten in 1080p mit 30 fps, sonst bis 30. "
            "Höchstens 10 GB.",
            "Projekte werden 30 Tage nach dem Hochladen gelöscht, fertige "
            "Videos 90 Tage nach dem letzten Export.",
            "Laufzeit 1 Monat, danach unbefristet. Jederzeit online kündbar "
            "zum Ende des bezahlten Monats."],
        "prices": ["29,99 € im Monat, inkl. MwSt."]}
    # Nothing but the law's words on the button.
    assert page["button"] == "Zahlungspflichtig bestellen"
    assert page["under"] == "Mit dem Klick bestellst du verbindlich."
    json.dumps(page)


@pytest.mark.parametrize("plan,amount,minutes,price", [
    ("starter", 1199, "90 Minuten", "11,99 €"),
    ("pro", 2999, "240 Minuten", "29,99 €"),
    ("studio", 6999, "630 Minuten", "69,99 €")])
def test_every_plan(plan, amount, minutes, price):
    page = T.order_page(plan, amount)
    assert page["box"]["lines"][0].startswith(minutes)
    assert page["box"]["prices"] == [f"{price} im Monat, inkl. MwSt."]


def test_the_three_ticks():
    ticks = {t["key"]: t for t in T.order_page("pro", 2999)["ticks"]}
    assert list(ticks) == list(T.TICKS) == ["start_now", "exports",
                                            "deletion"]
    # The first one asks for nothing but what the law asks for; what we keep
    # stands beside it (BGH III ZR 368/13).
    assert ticks["start_now"]["text"] == (
        "Ich verlange ausdrücklich, dass CleoCuts schon vor Ablauf der "
        "14-tägigen Widerrufsfrist mit der Dienstleistung beginnt. Ich weiß, "
        "dass mein Widerrufsrecht erlischt, wenn CleoCuts den Vertrag "
        "vollständig erfüllt hat.")
    assert "Anteil" in ticks["start_now"]["note"]
    assert "Anteil" not in ticks["start_now"]["text"]
    assert "note" not in ticks["exports"]
    assert "höchstens 3-mal pro Video" in ticks["exports"]["text"]
    assert "30 Tage nach dem Hochladen" in ticks["deletion"]["text"]


def test_words_we_must_not_use(operator_set):
    """decisions.md L1, L8, 2.1: each of these made somebody's terms void or
    would make Link the seller."""
    q = contract_math.change_quote(
        old_price=2999, new_price=6999, now=1_797_300_000.0,
        period_start=1_797_300_000.0, period_end=1_797_300_000.0 + 31 * 86400)
    texts = json.dumps([
        T.order_page("pro", 2999), T.upgrade_page("studio", 6999, "pro", q, 9),
        T.downgrade_page("starter", 1199, 1_797_300_000.0, True),
        T.open_order("pro", 0.0, 86400.0), T.price_page_notes(),
        T.stripe_terms_box("pro", 2999), T.after_the_form()],
        ensure_ascii=False)
    for word in ("verfallen", "Guthaben", "Credits", "etwa ",
                 "verlängert sich", "in der Regel", "im eigenen Namen",
                 "wickelt", "Weiter zur Kasse"):
        assert word not in texts, word
    assert not re.search(r"[Bb]is zu \d", texts)     # "up to 240 minutes"


def test_the_version_is_a_fingerprint_of_all_of_it(operator_set,
                                                   monkeypatch):
    page = T.order_page("pro", 2999)
    assert page["version"] == T.fingerprint(page) == T.order_page(
        "pro", 2999)["version"]
    others = {T.order_page("pro", 2998)["version"],
              T.order_page("studio", 2999)["version"]}
    monkeypatch.setenv("CLEO_OPERATOR_PHONE", "030 23125 001")
    others.add(T.order_page("pro", 2999)["version"])
    assert len(others | {page["version"]}) == 4


def test_ordered_not_paid_yet():
    texts = T.open_order("pro", 1_797_325_920.0, 1_797_325_920.0 + 86400)
    assert texts["text"] == (
        "Deine Bestellung über CleoCuts Pro vom 15. Dezember 2026 wartet auf "
        "die Zahlung. Bezahlst du bis 16. Dezember 2026, 10:12 Uhr (deutsche "
        "Zeit) nicht, endet der Vertrag von selbst und du schuldest nichts.")


# ── at Stripe ────────────────────────────────────────────────────────


@pytest.mark.parametrize("plan", ["starter", "pro", "studio"])
def test_what_stripe_shows_is_the_same_order(plan):
    box = T.stripe_terms_box(plan, 6999)
    assert len(box) <= 1200     # docs.stripe.com/payments/checkout/
    for line in T.order_page(plan, 6999)["box"]["lines"]:      # custom-…
        assert line in box and line in T.stripe_description(plan)
    assert box.endswith("Ich bin mit den [AGB](https://cleocuts.com/terms) "
                        "einverstanden.")


# ── changing the plan ────────────────────────────────────────────────


def quote(days: int) -> contract_math.ChangeQuote:
    start = 1_797_300_000.0
    return contract_math.change_quote(
        old_price=2999, new_price=6999, now=start + days * 86400,
        period_start=start, period_end=start + 31 * 86400)


def test_a_bigger_plan():
    page = T.upgrade_page("studio", 6999, "pro", quote(7), 10)
    assert page["box"]["title"] == "Wechsel zu CleoCuts Studio, Monatsabo"
    assert page["box"]["lines"][-2:] == [
        "Dein neuer Monat beginnt heute. Übrige Minuten aus Pro werden nicht "
        "übernommen.",
        "Du hast 10 Minuten mehr genutzt, als auf deine bezahlten Tage "
        "entfallen. Sie zählen im neuen Monat mit: Du startest mit 620 "
        "Minuten."]
    assert page["box"]["prices"] == [
        "Heute 46,77 € (69,99 € minus 23,22 € für 24 nicht genutzte Tage "
        "Pro)", "Danach 69,99 € im Monat, inkl. MwSt."]
    assert [t["key"] for t in page["ticks"]] == list(T.TICKS)


def test_one_is_one():
    page = T.upgrade_page("studio", 6999, "pro", quote(30), 1)
    assert "für 1 nicht genutzten Tag Pro" in page["box"]["prices"][0]
    assert ("Du hast 1 Minute mehr genutzt, als auf deine bezahlten Tage "
            "entfallen. Sie zählt im neuen Monat mit: Du startest mit 629 "
            "Minuten.") in page["box"]["lines"]
    without = T.upgrade_page("studio", 6999, "pro", quote(30), 0)
    assert not any("mehr genutzt" in line for line in without["box"]["lines"])


def test_a_smaller_plan():
    starts = 1_797_325_920.0 + 31 * 86400
    page = T.downgrade_page("starter", 1199, starts, start_now=False)
    assert page["box"]["prices"] == [
        "Heute 0 €", "Ab dem 15. Januar 2027: 11,99 € im Monat, inkl. MwSt."]
    assert "Dein neuer Tarif beginnt am 15. Januar 2027" in page["steps"][
        "text"]
    # More than 14 days ahead nothing starts within the time to withdraw.
    assert [t["key"] for t in page["ticks"]] == ["exports", "deletion"]
    assert [t["key"] for t in T.downgrade_page(
        "starter", 1199, starts, start_now=True)["ticks"]] == list(T.TICKS)


# ── numbers and dates ────────────────────────────────────────────────


@pytest.mark.parametrize("cents,text", [
    (2999, "29,99 €"), (0, "0 €"), (5, "0,05 €"), (100, "1,00 €"),
    (123456, "1.234,56 €"), (-2322, "-23,22 €")])
def test_eur(cents, text):
    assert T.eur(cents) == text


def test_moments_are_german():
    # 23:30 UTC in winter is after midnight in Germany.
    assert T.german_moment(1_797_377_400.0) == (
        "16. Dezember 2026, 00:30 Uhr (deutsche Zeit)")
    assert T.german_day(1_797_377_400.0) == "16. Dezember 2026"


# ── the sentences must be true ───────────────────────────────────────


def test_a_setting_that_gives_less_is_named(shop, monkeypatch):
    assert T.rules_broken(upload_gb=10) == []
    for name, value, found in (
            ("CLEO_EXPORTS_PER_VIDEO", "2", "CLEO_EXPORTS_PER_VIDEO"),
            ("CLEO_EDIT_DAYS", "14", "CLEO_STORAGE_RULE / CLEO_EDIT_DAYS"),
            ("CLEO_STORAGE_RULE", "off", "CLEO_STORAGE_RULE / CLEO_EDIT_DAYS"),
            # Every page would say 30 and 90 days, and nothing be deleted.
            ("CLEO_STORAGE_RULE", "report",
             "CLEO_STORAGE_RULE / CLEO_EDIT_DAYS"),
            ("CLEO_KEEP_DAYS", "60", "CLEO_KEEP_DAYS"),
            ("CLEO_MAX_MINUTES_LIGHT", "45", "CLEO_MAX_MINUTES_LIGHT"),
            ("CLEO_MIN_CHARGE_SECONDS", "120", "CLEO_MIN_CHARGE_SECONDS")):
        with monkeypatch.context() as m:
            m.setenv(name, value)
            assert found in T.rules_broken(upload_gb=10), name
    assert T.rules_broken(upload_gb=5) == [
        "CLEO_UPLOAD_MODE / CLEO_MAX_UPLOAD_GB"]
    # More than promised, or no limit at all, breaks nothing.
    for name, value in (("CLEO_EXPORTS_PER_VIDEO", "0"),
                        ("CLEO_KEEP_DAYS", "120"),
                        ("CLEO_MIN_CHARGE_SECONDS", "0")):
        with monkeypatch.context() as m:
            m.setenv(name, value)
            assert T.rules_broken(upload_gb=0) == [], name


def test_the_operator_is_not_filled_in_yet(monkeypatch):
    assert set(operator_data.missing()) == {
        f"CLEO_OPERATOR_{n}" for n in ("NAME", "STREET", "CITY", "PHONE",
                                       "EMAIL")}
    monkeypatch.setenv("CLEO_OPERATOR_NAME", "  Vera\n Muster ")
    assert operator_data.operator().name == "Vera Muster"
    assert "CLEO_OPERATOR_NAME" not in operator_data.missing()
    assert has_placeholder("an [Vorname Nachname], wohnhaft")
    assert not has_placeholder("list[0], [x], [ ], (*)")
