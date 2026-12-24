"""Every German sentence of ordering, changing and withdrawing: once, here.

The order page and the change page show what order_page / change_page
return, the order stores exactly that (orders.texts), the mails and the
PDFs use the same functions, and so does what Stripe shows. So the page,
the contract mail and Stripe can't say different things, and what a
customer agreed to can be shown letter by letter years later.

Three texts are the law's and are never reworded, not even a comma
(BGH I ZR 28/22: a changed model loses its protection): the withdrawal
notice (withdrawal_notice), the model form (model_form) and the label of
the button (ORDER_BUTTON). backend/tests/test_contract_texts.py holds them
by their hash.

Every other sentence comes from the reviewed drafts and changes only on
purpose: then VERSION changes too. The terms are in terms_text.py, the
mails around these sentences in mail_texts.py.

A page is JSON:
    kind new / upgrade / downgrade, plan, lang, title
    steps    {lead, text}
    facts    [{key, label, parts}]   parts: strings and {text, href}
    ticks    [{key, title, text, note?}]     never ticked in advance
    box      {title, lines, prices}          directly above the button
    button, under, tick_missing
    version  fingerprint of all of it: the click sends it back, and an
             order is only taken for the page that is current
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any

from backend import contract_math, exports, jobs, length_cap
from backend.accounts import PLAN_MINUTES, min_charge_seconds
from backend.operator_data import (CANCEL_PATH, PRIVACY_PATH, TERMS_PATH,
                                   WITHDRAW_PATH, app_url, operator)

# The day the sentences below last changed.
VERSION = "2026-12-23"

PLAN_NAMES = {"starter": "Starter", "pro": "Pro", "studio": "Studio"}

# The law's own words (§ 312j Abs. 3 BGB): nothing else on the button.
ORDER_BUTTON = "Zahlungspflichtig bestellen"
UNDER_BUTTON = "Mit dem Klick bestellst du verbindlich."
TICK_MISSING = "Setz dieses Häkchen, dann geht es weiter."
TICKS = ("start_now", "exports", "deletion")

# What the sentences promise. rules_broken() says where the server's
# settings give less.
EXPORTS, EDIT_DAYS, KEEP_DAYS = 3, 30, 90
LIGHT_MINUTES, OTHER_MINUTES, MAX_GB, MIN_SECONDS = 60, 30, 10, 60


# ── numbers and dates in German ──────────────────────────────────────

_MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
           "August", "September", "Oktober", "November", "Dezember")


def eur(cents: int) -> str:
    """2999 → "29,99 €"; 0 → "0 €"."""
    if cents == 0:
        return "0 €"
    whole, rest = divmod(abs(int(cents)), 100)
    grouped = f"{whole:,}".replace(",", ".")
    return f"{'-' if cents < 0 else ''}{grouped},{rest:02d} €"


def german_day(day: date | float) -> str:
    """"15. Dezember 2026", of a day or of a moment in Germany."""
    d = day if isinstance(day, date) else contract_math.day_of(day)
    return f"{d.day}. {_MONTHS[d.month - 1]} {d.year}"


def german_moment(at: float) -> str:
    """"15. Dezember 2026, 10:12 Uhr (deutsche Zeit)", by German clocks. It
    says so: a customer reads it wherever they are."""
    d = contract_math.berlin(at)
    return (f"{german_day(d.date())}, {d.hour:02d}:{d.minute:02d} Uhr "
            "(deutsche Zeit)")


def plan_minutes(plan: str) -> int:
    return int(PLAN_MINUTES[plan])


def order_label(order: dict[str, Any]) -> str:
    """An order by its name: "CleoCuts Pro, bestellt am 15. Dezember 2026",
    a change "Wechsel zu CleoCuts Studio, bestellt am …"."""
    lead = "" if order["kind"] == "new" else "Wechsel zu "
    return (f"{lead}CleoCuts {PLAN_NAMES[order['plan']]}, bestellt am "
            f"{german_day(order['ordered_at'])}")


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# ── the sentences about a plan ───────────────────────────────────────


def plan_lines(plan: str) -> dict[str, str]:
    """What a plan contains, in five sentences or so: the box, the mail and
    Stripe's product description all take them from here."""
    return {
        "minutes": f"{plan_minutes(plan)} Minuten hochgeladenes Video in "
                   "jedem bezahlten Monat. Jedes Video zählt mindestens "
                   "1 Minute. Nicht genutzte Minuten werden nicht "
                   "übernommen.",
        "included": f"Alle Funktionen, Export bis 1080p. {EXPORTS} Exporte "
                    "pro Video, danach nur noch herunterladen.",
        "limits": f"Pro Video bis {LIGHT_MINUTES} Minuten in 1080p mit "
                  f"30 fps, sonst bis {OTHER_MINUTES}. Höchstens {MAX_GB} GB.",
        "storage": f"Projekte werden {EDIT_DAYS} Tage nach dem Hochladen "
                   f"gelöscht, fertige Videos {KEEP_DAYS} Tage nach dem "
                   "letzten Export.",
        "term": "Laufzeit 1 Monat, danach unbefristet. Jederzeit online "
                "kündbar zum Ende des bezahlten Monats.",
    }


def price_line(amount: int) -> str:
    return f"{eur(amount)} im Monat, inkl. MwSt."


def rules_broken(upload_gb: float | None = None) -> list[str]:
    """The settings under which the server gives less than these sentences
    promise (nothing may be sold then: orders.sale_problem, "rules").
    `upload_gb`: how big an upload may be (backend/main.py)."""
    def capped(value: float, promised: float) -> bool:
        return 0 < value < promised          # 0: no limit at all
    out = []
    if capped(exports.exports_per_video(), EXPORTS):
        out.append("CLEO_EXPORTS_PER_VIDEO")
    # (Not "report" either: the days stand on every page then, but nothing is
    # deleted.)
    if jobs.storage_rule() != "on" or jobs.edit_days() < EDIT_DAYS:
        out.append("CLEO_STORAGE_RULE / CLEO_EDIT_DAYS")
    if jobs.keep_days() < KEEP_DAYS:
        out.append("CLEO_KEEP_DAYS")
    if capped(length_cap.light_minutes(), LIGHT_MINUTES):
        out.append("CLEO_MAX_MINUTES_LIGHT")
    if capped(length_cap.heavy_minutes(), OTHER_MINUTES):
        out.append("CLEO_MAX_MINUTES")
    if min_charge_seconds() > MIN_SECONDS:
        out.append("CLEO_MIN_CHARGE_SECONDS")
    if upload_gb is not None and capped(upload_gb, MAX_GB):
        out.append("CLEO_UPLOAD_MODE / CLEO_MAX_UPLOAD_GB")
    return out


# ── the page's parts ─────────────────────────────────────────────────


def tick_text(key: str) -> str:
    """The sentence behind a tick. The first holds only what the law itself
    asks for (§ 356 Abs. 5 Nr. 2, § 357a Abs. 2 BGB; BGH III ZR 368/13);
    the others say what is usual elsewhere and where we stay below it
    (§ 327h BGB)."""
    return {
        "start_now": "Ich verlange ausdrücklich, dass CleoCuts schon vor "
                     "Ablauf der 14-tägigen Widerrufsfrist mit der "
                     "Dienstleistung beginnt. Ich weiß, dass mein "
                     "Widerrufsrecht erlischt, wenn CleoCuts den Vertrag "
                     "vollständig erfüllt hat.",
        "exports": "Bei vielen anderen Videoprogrammen kann ich beliebig "
                   f"oft exportieren. Hier geht das höchstens {EXPORTS}-mal "
                   "pro Video, danach nicht mehr. Damit bin ich "
                   "einverstanden.",
        "deletion": "Bei vielen anderen Videoprogrammen bleiben Projekte, "
                    "solange das Abo läuft. Hier werden meine Projekte "
                    f"{EDIT_DAYS} Tage nach dem Hochladen gelöscht und "
                    f"fertige Videos {KEEP_DAYS} Tage nach dem letzten "
                    "Export. Damit bin ich einverstanden.",
    }[key]


TICK_TITLES = {"start_now": "Sofort starten",
               "exports": f"Höchstens {EXPORTS} Exporte",
               "deletion": "Projekte werden gelöscht"}
# Beside the first tick, not part of it: nobody has to confirm more than
# the law asks for.
START_NOW_NOTE = (
    "Widerrufen kannst du trotzdem 14 Tage lang, auch wenn du schon Videos "
    "hochgeladen hast. Dann behalten wir den Anteil des Preises für die "
    "Tage bis zu deinem Widerruf und erstatten dir den Rest.")


def _ticks(start_now: bool = True) -> list[dict[str, str]]:
    out = []
    for key in TICKS:
        if key == "start_now" and not start_now:
            continue
        tick = {"key": key, "title": TICK_TITLES[key], "text": tick_text(key)}
        if key == "start_now":
            tick["note"] = START_NOW_NOTE
        out.append(tick)
    return out


SELLER = ("Link verkauft dir das Abo in unserem Auftrag, bucht den Preis in "
          "eigenem Namen ab und stellt dir die Rechnung aus.")
SELLER_NAME = ("Sold through Link, LLC, kurz Link, ein Unternehmen von "
               "Stripe (USA).")
# How the charge begins on a bank statement.
STATEMENT = "LINK.COM*"
DEFECTS = ("Für CleoCuts gilt das gesetzliche Gewährleistungsrecht für "
           "digitale Dienstleistungen.")
UPDATES = "Auch für die Sicherheit, solange dein Vertrag läuft."
TECH = ("Läuft im Browser auf Handy und Computer, mit Internetverbindung. "
        "Videos als MP4 oder MOV.")
START_AFTER_PAYMENT = ("Gleich nach der Zahlung, sobald wir dir den Vertrag "
                       "per E-Mail geschickt haben.")


def _link(text: str, href: str) -> dict[str, str]:
    return {"text": text, "href": href}


def _facts(begin: str = START_AFTER_PAYMENT) -> list[dict[str, Any]]:
    """The details above the ticks. With the box and the ticks they cover
    Art. 246a § 1 and Art. 246c EGBGB. What the box says isn't here."""
    me = operator()
    rows: list[tuple[str, str, list[Any]]] = [
        ("provider", "Dein Vertragspartner",
         [f"{me.name}, {me.address}, Telefon {me.phone_with_hours}, "
          f"{me.email}. Dahin gehen auch Fragen und Beschwerden."]),
        ("seller", "Verkauf und Zahlung", [f"{SELLER_NAME} {SELLER}"]),
        ("pay", "Bezahlen", ["Karte, Apple Pay, Google Pay oder Link, jeden "
                             "Monat im Voraus."]),
        ("begin", "Start", [begin]),
        ("withdraw", "Widerrufen",
         ["14 Tage lang. ", _link("Widerrufsbelehrung und Formular",
                                  f"{TERMS_PATH}#widerruf")]),
        ("defects", "Mängel", [DEFECTS]),
        ("updates", "Updates", [UPDATES]),
        ("tech", "Technik", [TECH]),
        ("record", "Vertragstext",
         ["Wir speichern ihn und schicken ihn dir mit unseren AGB per "
          "E-Mail. In deinem Konto kannst du ihn jederzeit ansehen und "
          "herunterladen."]),
        ("language", "Vertragssprache", ["Deutsch."]),
        ("countries", "Länder",
         ["Unser Angebot richtet sich an Kunden in Deutschland. Kunden aus "
          "anderen EU-Ländern bestellen zu denselben Preisen in Euro und "
          "denselben Bedingungen."]),
        ("edit", "Ändern",
         [f"Bis du auf „{ORDER_BUTTON}“ klickst, kannst du mit „Zurück“ "
          "alles ändern."]),
        ("legal", "",
         ["Es gelten unsere ", _link("AGB", TERMS_PATH), " (auch ",
          _link("als PDF", "/billing/documents/terms.pdf"), "). ",
          _link("Datenschutz", PRIVACY_PATH)]),
    ]
    return [{"key": key, "label": label, "parts": parts}
            for key, label, parts in rows]


def plain(parts: list[Any]) -> str:
    """A fact's parts as one text, without the links."""
    return "".join(p["text"] if isinstance(p, dict) else p for p in parts)


def fingerprint(page: dict[str, Any]) -> str:
    """A page's version: everything on it, to the last comma."""
    body = {k: v for k, v in page.items() if k != "version"}
    text = json.dumps(body, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _page(kind: str, plan: str, title: str, steps: str,
          facts: list[dict[str, Any]], ticks: list[dict[str, str]],
          box_title: str, lines: list[str], prices: list[str]
          ) -> dict[str, Any]:
    page = {
        "kind": kind, "plan": plan, "lang": "de", "title": title,
        "steps": {"lead": "So läuft es:", "text": steps},
        "facts": facts, "ticks": ticks, "tick_missing": TICK_MISSING,
        "box": {"title": box_title, "lines": lines, "prices": prices},
        "button": ORDER_BUTTON, "under": UNDER_BUTTON,
    }
    return {**page, "version": fingerprint(page)}


# ── ordering ─────────────────────────────────────────────────────────


def order_page(plan: str, amount: int) -> dict[str, Any]:
    """The order page of a plan at `amount` cents a month
    (texts-order.md 1.2 to 1.6)."""
    name = PLAN_NAMES[plan]
    return _page(
        "new", plan, f"CleoCuts {name}, {eur(amount)} im Monat",
        f"Mit „{ORDER_BUTTON}“ bestellst du hier verbindlich, und der "
        "Vertrag kommt zustande. Danach gibst du bei Stripe nur noch deine "
        "Zahlungsdaten ein. Der Knopf dort heißt „Zahlungspflichtig "
        "abonnieren“, es bleibt bei einer Bestellung. Bezahlst du nicht "
        "innerhalb von 24 Stunden, endet der Vertrag von selbst und du "
        "schuldest nichts.",
        _facts(), _ticks(), f"CleoCuts {name}, Monatsabo",
        list(plan_lines(plan).values()), [price_line(amount)])


def open_order(plan: str, ordered_at: float, pay_until: float
               ) -> dict[str, str]:
    """"Ordered, not paid yet": after "back" at Stripe, and in the account
    (texts-order.md 1.7)."""
    return {
        "title": "Bestellt, noch nicht bezahlt",
        "text": f"Deine Bestellung über CleoCuts {PLAN_NAMES[plan]} vom "
                f"{german_day(ordered_at)} wartet auf die Zahlung. "
                f"Bezahlst du bis {german_moment(pay_until)} nicht, endet "
                "der Vertrag von selbst und du schuldest nichts.",
        "pay": "Jetzt bezahlen",
        "other": "Anderen Tarif bestellen",
        "note": "Bestellst du neu, gilt nur die neue Bestellung.",
    }


def price_page_notes() -> dict[str, str]:
    """What the price page must say already: the order begins there
    (§ 312j Abs. 1 BGB; texts-order.md 1.1)."""
    return {
        "pay": "Bezahlen mit Karte, Apple Pay, Google Pay oder Link.",
        "countries": "Unser Angebot richtet sich an Kunden in Deutschland. "
                     "Kunden aus anderen EU-Ländern können zu denselben "
                     "Preisen in Euro und denselben Bedingungen bestellen.",
        "minutes": "Nicht genutzte Minuten werden nicht in den nächsten "
                   "Monat übernommen.",
    }


# ── at Stripe ────────────────────────────────────────────────────────


def stripe_description(plan: str) -> str:
    """The product description at Stripe (texts-order.md 1.8)."""
    return " ".join(plan_lines(plan).values())


def stripe_terms_box(plan: str, amount: int) -> str:
    """The text beside Stripe's own tick box, directly above its button:
    the order once more, and the terms. At most 1200 characters
    (docs.stripe.com/payments/checkout/custom-components)."""
    return (f"Deine Bestellung bei CleoCuts: {PLAN_NAMES[plan]}, "
            f"{price_line(amount)} {stripe_description(plan)} Ich bin mit "
            f"den [AGB]({app_url(TERMS_PATH)}) einverstanden.")


# ── changing the plan ────────────────────────────────────────────────


def credit_line(old_plan: str, quote: contract_math.ChangeQuote) -> str:
    """"69,99 € minus 23,22 € für 24 nicht genutzte Tage Pro"."""
    days = _count(quote.days_left, "nicht genutzten Tag",
                  "nicht genutzte Tage")
    return (f"{eur(quote.price)} minus {eur(quote.credit)} für {days} "
            f"{PLAN_NAMES[old_plan]}")


def carry_line(plan: str, carry: int) -> str:
    """The sentence about minutes used beyond the days paid for; "" when
    there are none."""
    if carry <= 0:
        return ""
    left = max(0, plan_minutes(plan) - carry)
    return (f"Du hast {_count(carry, 'Minute', 'Minuten')} mehr genutzt, als "
            "auf deine bezahlten Tage entfallen. "
            f"{'Sie zählt' if carry == 1 else 'Sie zählen'} im neuen Monat "
            f"mit: Du startest mit {_count(left, 'Minute', 'Minuten')}.")


def upgrade_page(plan: str, amount: int, old_plan: str,
                 quote: contract_math.ChangeQuote, carry: int
                 ) -> dict[str, Any]:
    """A bigger plan, today (texts-order.md 7.1). `quote.due` is what is
    charged now: to the cent, never "about"."""
    name, old = PLAN_NAMES[plan], PLAN_NAMES[old_plan]
    lines = [*plan_lines(plan).values(),
             "Dein neuer Monat beginnt heute. Übrige Minuten aus "
             f"{old} werden nicht übernommen."]
    if carry > 0:
        lines.append(carry_line(plan, carry))
    return _page(
        "upgrade", plan, f"Wechsel zu CleoCuts {name}, {eur(amount)} im "
                         "Monat",
        f"Mit „{ORDER_BUTTON}“ bestellst du verbindlich. Wir buchen den "
        "Betrag über Link von deinem Zahlungsmittel ab. Will deine Bank "
        "eine Freigabe, öffnet sich dafür eine Seite von Stripe. Klappt "
        "die Zahlung nicht, bleibt dein alter Tarif.",
        _facts(), _ticks(), f"Wechsel zu CleoCuts {name}, Monatsabo", lines,
        [f"Heute {eur(quote.due)} ({credit_line(old_plan, quote)})",
         f"Danach {price_line(amount)}"])


def downgrade_page(plan: str, amount: int, starts_at: float,
                   start_now: bool) -> dict[str, Any]:
    """A smaller plan, from the next month on. `start_now`: whether that is
    within the 14 days, so that the tick is needed."""
    name, day = PLAN_NAMES[plan], german_day(starts_at)
    return _page(
        "downgrade", plan, f"Wechsel zu CleoCuts {name}, {eur(amount)} im "
                           "Monat",
        f"Mit „{ORDER_BUTTON}“ bestellst du verbindlich. Dein neuer Tarif "
        f"beginnt am {day}, dann buchen wir den Preis über Link ab. Bis "
        "dahin bleibt alles, wie es ist.",
        _facts(f"Am {day}, mit deinem nächsten Monat."), _ticks(start_now),
        f"Wechsel zu CleoCuts {name}, Monatsabo",
        list(plan_lines(plan).values()),
        [f"Heute {eur(0)}", f"Ab dem {day}: {price_line(amount)}"])


# ── withdrawing: the official texts ──────────────────────────────────
# Blocks: ("h1" | "h2" | "p" | "li", text), as contract_pdf.render and the
# mails take them.

Block = tuple[str, ...]
NOTICE_INTRO = "Verbraucher haben das folgende Widerrufsrecht:"


def withdrawal_notice() -> list[Block]:
    """The official withdrawal notice (Anlage 1 zu Art. 246a § 1 Abs. 2
    Satz 2 EGBGB, in the version of 19 June 2026), filled in with us as
    the only recipient. Never reworded; the delivery costs stay although
    there are none."""
    me = operator()
    return [
        ("h1", "Widerrufsbelehrung"),
        ("h2", "Widerrufsrecht"),
        ("p", "Sie haben das Recht, binnen vierzehn Tagen ohne Angabe von "
              "Gründen diesen Vertrag zu widerrufen."),
        ("p", "Die Widerrufsfrist beträgt vierzehn Tage ab dem Tag des "
              "Vertragsabschlusses."),
        ("p", "Um Ihr Widerrufsrecht auszuüben, müssen Sie uns "
              f"({me.name}, {me.address}, {me.phone}, {me.email}) mittels "
              "einer eindeutigen Erklärung (z.B. ein mit der Post versandter "
              "Brief oder eine E-Mail) über Ihren Entschluss, diesen Vertrag "
              "zu widerrufen, informieren. Sie können dafür das beigefügte "
              "Muster-Widerrufsformular verwenden, das jedoch nicht "
              "vorgeschrieben ist. Sie können Ihr Widerrufsrecht auch online "
              f"unter {app_url(WITHDRAW_PATH)} ausüben. Wenn Sie diese "
              "Online-Funktion nutzen, übermitteln wir Ihnen auf einem "
              "dauerhaften Datenträger (z. B. durch eine E-Mail) "
              "unverzüglich eine Eingangsbestätigung mit Informationen zum "
              "Inhalt der Widerrufserklärung sowie dem Datum und der Uhrzeit "
              "ihres Eingangs."),
        ("p", "Zur Wahrung der Widerrufsfrist reicht es aus, dass Sie die "
              "Mitteilung über die Ausübung des Widerrufsrechts vor Ablauf "
              "der Widerrufsfrist absenden."),
        ("h2", "Folgen des Widerrufs"),
        ("p", "Wenn Sie diesen Vertrag widerrufen, haben wir Ihnen alle "
              "Zahlungen, die wir von Ihnen erhalten haben, einschließlich "
              "der Lieferkosten (mit Ausnahme der zusätzlichen Kosten, die "
              "sich daraus ergeben, dass Sie eine andere Art der Lieferung "
              "als die von uns angebotene, günstigste Standardlieferung "
              "gewählt haben), unverzüglich und spätestens binnen vierzehn "
              "Tagen ab dem Tag zurückzuzahlen, an dem die Mitteilung über "
              "Ihren Widerruf dieses Vertrags bei uns eingegangen ist. Für "
              "diese Rückzahlung verwenden wir dasselbe Zahlungsmittel, das "
              "Sie bei der ursprünglichen Transaktion eingesetzt haben, es "
              "sei denn, mit Ihnen wurde ausdrücklich etwas anderes "
              "vereinbart; in keinem Fall werden Ihnen wegen dieser "
              "Rückzahlung Entgelte berechnet."),
        ("p", "Haben Sie verlangt, dass die Dienstleistungen während der "
              "Widerrufsfrist beginnen soll, so haben Sie uns einen "
              "angemessenen Betrag zu zahlen, der dem Anteil der bis zu dem "
              "Zeitpunkt, zu dem Sie uns von der Ausübung des "
              "Widerrufsrechts hinsichtlich dieses Vertrags unterrichten, "
              "bereits erbrachten Dienstleistungen im Vergleich zum "
              "Gesamtumfang der im Vertrag vorgesehenen Dienstleistungen "
              "entspricht."),
    ]


def model_form() -> list[Block]:
    """The official model withdrawal form (Anlage 2 zu Art. 246a § 1 Abs. 2
    Satz 1 Nr. 1 EGBGB). Never reworded."""
    me = operator()
    return [
        ("h1", "Muster-Widerrufsformular"),
        ("p", "(Wenn Sie den Vertrag widerrufen wollen, dann füllen Sie bitte "
              "dieses Formular aus und senden Sie es zurück.)"),
        ("p", f"– An {me.name}, {me.address}, {me.email}:"),
        ("p", "– Hiermit widerrufe(n) ich/wir (*) den von mir/uns (*) "
              "abgeschlossenen Vertrag über den Kauf der folgenden Waren "
              "(*)/die Erbringung der folgenden Dienstleistung (*)"),
        ("p", "– Bestellt am (*)/erhalten am (*)"),
        ("p", "– Name des/der Verbraucher(s)"),
        ("p", "– Anschrift des/der Verbraucher(s)"),
        ("p", "– Unterschrift des/der Verbraucher(s) (nur bei Mitteilung auf "
              "Papier)"),
        ("p", "– Datum"),
        ("p", "(*) Unzutreffendes streichen."),
    ]


def after_the_form() -> list[Block]:
    """The two paragraphs after the form, in ordinary type: not part of the
    official notice (texts-order.md 5). The example is always Pro at the
    price the terms name."""
    return [
        ("p", "Wann das Widerrufsrecht früher endet. Dein Widerrufsrecht "
              "erlischt, wenn wir die Dienstleistung vollständig erbracht "
              "haben. Das gilt nur, wenn du vorher ausdrücklich zugestimmt "
              "hast, dass wir vor Ablauf der Widerrufsfrist beginnen, und "
              "bestätigt hast, dass du dieses Erlöschen kennst. Bei einem "
              "Monatsabo kommt das in den ersten 14 Tagen nicht vor."),
        ("p", "Was du bei einem Widerruf zahlst. Hast du den sofortigen Start "
              "verlangt, behalten wir den Anteil des Preises für die Tage "
              "bis zu deinem Widerruf. Der Tag, an dem dein Tarif startet, "
              "zählt nicht mit. Beispiel Pro, Widerruf nach 7 von 31 Tagen: "
              "Wir behalten 6,77 € und erstatten 23,22 €. Widerrufst du noch "
              "am ersten Tag, erstatten wir alles."),
    ]


def cancel_address() -> str:
    return app_url(CANCEL_PATH)


def withdraw_address() -> str:
    return app_url(WITHDRAW_PATH)
