"""The terms (AGB) for paid plans, once, for the page, the PDF and the mail
(the reviewed text is texts-rules.md 3; 4, 5, 6 and 15 are what
web/src/app/terms/page.tsx says for the beta).

Terms count as used as soon as they can be read on the website, even if
nobody has bought anything yet. So they are public only while billing is on
with a live key, nothing in them is open and something can be ordered or
was (orders_api._readable).
Section 10 is contract_texts' withdrawal notice, form and the two
paragraphs after it, not a copy of them; minutes and days come from where
the server takes them.

The reviewed text left three things open (texts-rules.md 7, no. 8 and 9).
Two are answered below from what the code keeps (DATA_FORMAT,
INTERNAL_DATA). The third, the page "Wo deine Daten liegen", has to exist
first: while DATA_PAGE is empty the terms show a [placeholder] and nothing
is sold with a live key (orders.sale_problem, "terms").
"""
from __future__ import annotations

from datetime import date
from typing import Any

from backend import contract_texts
from backend.contract_texts import (EDIT_DAYS, EXPORTS, KEEP_DAYS,
                                    LIGHT_MINUTES, MAX_GB, ORDER_BUTTON,
                                    OTHER_MINUTES, PLAN_NAMES, plan_minutes)
from backend.operator_data import (PRIVACY_PATH, app_url, has_placeholder,
                                   operator)

# The day the terms last changed: "Stand" on the page, in the PDF's and
# the mail's text, and what an order stores with its own texts.
VERSION = "2026-12-22"

# The path of the page "Wo deine Daten liegen" (texts-rules.md 4.2: where
# the servers are, how the data is protected, which formats there are). To
# be set by whoever builds that page.
DATA_PAGE = ""
# What a project is stored as (jobs.data, backend/pg.py).
DATA_FORMAT = "JSON"
# What is stored about an account's work and says nothing of its content
# (tables job_events, tasks and spend; the server's log).
INTERNAL_DATA = ("Protokolle der Verarbeitung, Einträge der Warteschlange und "
                 "unsere Kostenrechnung")

IMPRINT_PATH = "/imprint"
LINK_TERMS = "https://link.com/de/terms"

Block = tuple[str, ...]


def version_day(version: str | None = None) -> str:
    """"22. Dezember 2026": of these terms, or of an older `version`."""
    return contract_texts.german_day(date.fromisoformat(version or VERSION))


def _section(number: int, key: str, title: str, *blocks: Block
             ) -> dict[str, Any]:
    return {"key": key, "title": f"{number}. {title}",
            "blocks": [("h2", f"{number}. {title}"), *blocks]}


def sections() -> list[dict[str, Any]]:
    """[{key, title, blocks}] in the order they are read (blocks as
    contract_pdf.render takes them; the first one is the title). Our name,
    address and mail come from operator_data; [placeholders] stay visible
    while they aren't set."""
    me = operator()
    minutes = ", ".join(f"{PLAN_NAMES[p]} {plan_minutes(p)} Minuten"
                        for p in PLAN_NAMES)
    where = (app_url(DATA_PAGE) if DATA_PAGE
             else "[Link zur Seite „Wo deine Daten liegen“]")
    return [
        _section(
            1, "partner", "Vertragspartner und Geltung",
            ("p", "Diese Bedingungen gelten für die Nutzung von CleoCuts. "
                  "Abweichende Bedingungen von Nutzern gelten nicht."),
            ("p", "Den Vertrag über CleoCuts schließt du mit uns: "
                  f"{me.name}, {me.address}. Wir erbringen den Dienst und "
                  "sind für ihn verantwortlich. Deine Rechte aus dem "
                  "Vertrag, zum Beispiel bei Mängeln, Kündigung und "
                  "Widerruf, hast du gegenüber uns."),
            ("p", "Verkauf und Zahlung laufen über Sold through Link, LLC "
                  "(Link), ein Unternehmen von Stripe in den USA. "
                  f"{contract_texts.SELLER} Auf deinem Kontoauszug beginnt "
                  f"die Abbuchung mit „{contract_texts.STATEMENT}“. Hast du "
                  "an Link gezahlt, hast du auch uns bezahlt."),
            ("p", "Für die Zahlung zeigt dir Stripe an der Kasse zusätzlich "
                  f"die Bedingungen von Link ({LINK_TERMS}). Für deinen "
                  "Vertrag mit uns gelten nur unsere AGB und unsere "
                  "Widerrufsbelehrung."),
            ("p", "Nutzt du CleoCuts ohne bezahlten Tarif, kommt der Vertrag "
                  "zustande, wenn du dein erstes Video hochlädst. Für "
                  "bezahlte Tarife gilt Abschnitt 8.")),
        _section(
            2, "service", "Der Dienst",
            ("p", "CleoCuts bearbeitet Videos, die du hochlädst: Es erkennt "
                  "die Sprache, entfernt Pausen, Füllwörter und verpatzte "
                  "Takes, fügt Untertitel hinzu und rendert das Ergebnis. "
                  "Die Ergebnisse entstehen automatisch mit KI und können "
                  "Fehler enthalten — bitte prüfe sie vor dem "
                  "Veröffentlichen."),
            ("p", "Für Wartung und Updates kann CleoCuts kurz nicht "
                  "erreichbar sein. Planbare Unterbrechungen kündigen wir "
                  "an. Deine gesetzlichen Rechte bei Ausfällen bleiben "
                  "davon unberührt, und verlorene Minuten bekommst du "
                  "zurück (Abschnitt 8).")),
        _section(
            3, "account", "Mindestalter und Konto",
            ("p", "Du musst mindestens 16 Jahre alt sein; mit dem Hochladen "
                  "bestätigst du das. Einen bezahlten Tarif kannst du nur "
                  "bestellen, wenn du mindestens 18 bist oder deine Eltern "
                  "vorher zugestimmt haben."),
            ("p", "Wenn du ein Konto anlegst, halte deine Zugangsdaten "
                  "geheim; du bist für die Nutzung unter deinem Konto "
                  "verantwortlich. Ein Konto ist persönlich und darf nicht "
                  "geteilt werden. Du kannst es jederzeit löschen.")),
        _section(
            4, "content", "Deine Inhalte und unser Recht, sie zu verarbeiten",
            ("p", "Alle Rechte an deinen Videos bleiben bei dir. Du räumst "
                  "uns das einfache, auf die Dauer der Speicherung "
                  "beschränkte Recht ein, deine Inhalte zu speichern, zu "
                  "vervielfältigen, zu bearbeiten (schneiden, "
                  "transkribieren, untertiteln, umwandeln) und dir "
                  "bereitzustellen — ausschließlich, um den Dienst für dich "
                  "zu erbringen, auch durch unsere Dienstleister (siehe "
                  f"Datenschutzerklärung, {app_url(PRIVACY_PATH)}). Wir "
                  "veröffentlichen deine Inhalte nicht und nutzen sie nicht "
                  "zu Werbezwecken.")),
        _section(
            5, "assurances", "Deine Zusicherungen",
            ("p", "Du lädst nur Inhalte hoch, an denen du die nötigen Rechte "
                  "hast. Insbesondere sicherst du zu, dass alle Personen, "
                  "die in deinen Videos zu sehen oder zu hören sind "
                  "(Gesicht, Stimme), mit der Aufnahme und ihrer "
                  "Bearbeitung einverstanden sind, und dass du die Rechte "
                  "an verwendeter Musik und an sonstigem Material Dritter "
                  "besitzt. Verletzt du diese Zusicherungen schuldhaft, "
                  "stellst du uns von daraus folgenden Ansprüchen Dritter "
                  "frei.")),
        _section(
            6, "forbidden", "Verbotene Inhalte und Nutzung",
            ("p", "Nicht erlaubt sind insbesondere Inhalte, die"),
            ("li", "gegen geltendes Recht verstoßen oder Rechte Dritter "
                   "verletzen (etwa Urheber-, Marken- oder "
                   "Persönlichkeitsrechte);"),
            ("li", "sexuelle Darstellungen von Minderjährigen, nicht "
                   "einvernehmliche intime Aufnahmen oder pornografische "
                   "Inhalte enthalten;"),
            ("li", "Gewalt verherrlichen, zu Hass oder Gewalt aufrufen oder "
                   "Menschen wegen geschützter Merkmale herabwürdigen;"),
            ("li", "Terrorismus unterstützen oder verfassungswidrige "
                   "Kennzeichen verbreiten;"),
            ("li", "andere belästigen, bedrohen oder private Daten Dritter "
                   "offenlegen;"),
            ("li", "echte Personen ohne deren Einwilligung täuschend echt "
                   "nachahmen (Deepfakes)."),
            ("p", "Ebenso verboten ist es, den Dienst zu stören oder zu "
                  "überlasten, Limits zu umgehen, Schadsoftware hochzuladen "
                  "oder den Dienst ohne unsere Erlaubnis automatisiert zu "
                  "nutzen."),
            ("p", "Wir durchsuchen hochgeladene Inhalte nicht automatisch "
                  "nach Verstößen. Rechtswidrige Inhalte kann uns jeder per "
                  "E-Mail melden (siehe Impressum, „Rechtswidrige Inhalte "
                  f"melden“, {app_url(IMPRINT_PATH)}); jede Meldung prüft "
                  "ein Mensch. Verstößt ein Inhalt gegen geltendes Recht "
                  "oder gegen diese Bedingungen, können wir das Projekt "
                  "löschen und weitere Uploads sperren."),
            ("p", "Bist du mit unserer Entscheidung nicht einverstanden – ob "
                  "du gemeldet hast oder betroffen bist –, schreib uns an "
                  f"{me.email}; wir prüfen sie dann erneut. Der Weg zu den "
                  "Gerichten bleibt dir offen. Löschen oder sperren wir "
                  "deine Inhalte, nennen wir dir die Gründe per E-Mail "
                  "(Art. 17 DSA).")),
        _section(
            7, "storage", "Speichern und Löschen",
            ("li", "Zu jedem Projekt zeigen wir dir von Anfang an, bis wann "
                   "du es bearbeiten kannst. Sobald du exportiert hast, "
                   "steht dort auch, wie lange das fertige Video bleibt."),
            ("li", "Projekt: Deine Aufnahme und das Projekt löschen wir "
                   f"{EDIT_DAYS} Tage nach dem Hochladen."),
            ("li", f"Fertiges Video: Das löschen wir {KEEP_DAYS} Tage nach "
                   "dem letzten Export, zusammen mit Titel, Text zum Posten "
                   "und Untertitel-Datei."),
            ("li", "Hast du ein Projekt nie exportiert, ist nach den "
                   f"{EDIT_DAYS} Tagen alles weg."),
            ("li", "Wir löschen erst, wenn der angezeigte Tag vorbei ist. "
                   "Gelöschtes können wir nicht wiederherstellen. Lade "
                   "fertige Videos deshalb rechtzeitig herunter."),
            ("li", "Das gilt in jedem Tarif gleich. Endet dein Vertrag, "
                   "löschen wir nichts davon früher als 30 Tage nach dem "
                   "Ende. Möchtest du, dass wir alles sofort löschen, sag "
                   "es uns.")),
        _section(
            8, "plans", "Tarife",
            ("h3", "Bestellung"),
            ("li", "Auf der Bestellseite siehst du alle Angaben zu deinem "
                   f"Tarif. Bis du auf „{ORDER_BUTTON}“ klickst, kannst du "
                   "mit „Zurück“ alles ändern oder abbrechen."),
            ("li", "Die Angaben auf der Bestellseite sind unser Angebot. Mit "
                   f"dem Klick auf „{ORDER_BUTTON}“ nimmst du es an. Damit "
                   "besteht der Vertrag, und du musst den ersten Monat "
                   "bezahlen. Den Eingang bestätigen wir dir sofort per "
                   "E-Mail."),
            ("li", "Bezahlen kannst du gleich danach auf der Seite von "
                   "Stripe. Der Knopf dort heißt „Zahlungspflichtig "
                   "abonnieren“. Du bestellst damit nicht noch einmal."),
            ("li", "Bezahlst du nicht innerhalb von 24 Stunden, endet der "
                   "Vertrag von selbst und du schuldest nichts. Bestellst "
                   "du vorher neu, gilt nur die neue Bestellung."),
            ("li", "Sobald du bezahlt hast, schicken wir dir den ganzen "
                   "Vertrag per E-Mail und schalten deinen Tarif frei."),
            ("li", "Wir speichern den Vertragstext. Du findest ihn jederzeit "
                   "in deinem Konto. Vertragssprache ist Deutsch."),
            ("h3", "Preis"),
            ("li", "Unsere Preise gelten in Euro und enthalten die "
                   "Umsatzsteuer. Du zahlst jeden Monat im Voraus."),
            ("li", "Wählst du bei Stripe deine eigene Währung, steckt darin "
                   "ein Aufschlag für die Umrechnung. Deine Kartenfirma "
                   "kann zusätzlich Gebühren für Zahlungen ins Ausland "
                   "verlangen. Du kannst dort stattdessen in Euro zahlen."),
            ("h3", "Minuten"),
            ("li", "Dein Tarif enthält in jedem bezahlten Monat eine feste "
                   f"Menge hochgeladenes Video: {minutes}."),
            ("li", "Der bezahlte Monat beginnt mit deiner ersten Zahlung und "
                   "danach jeden Monat am selben Tag. Gibt es den Tag in "
                   "einem Monat nicht, ist es der letzte Tag des Monats. "
                   "Neue Minuten bekommst du, sobald die Zahlung für den "
                   "neuen Monat da ist. Das Datum steht in deinem Konto."),
            ("li", "Die Menge gilt nur für diesen bezahlten Monat. Was du "
                   "nicht nutzt, wird nicht in den nächsten Monat "
                   "übernommen und nicht ausgezahlt."),
            ("li", "Gezählt wird die Länge der Videos, die du hochlädst, "
                   "aufgerundet auf volle Sekunden. Jedes Video zählt "
                   "mindestens 1 Minute. Beispiele: 40 Sekunden zählen als "
                   "1 Minute. 3 Minuten und 20 Sekunden zählen als 3 Minuten "
                   "und 20 Sekunden."),
            ("li", "Bearbeiten, Exportieren und Herunterladen kosten keine "
                   "Minuten."),
            ("li", "Ein Video, das länger ist als deine restlichen Minuten, "
                   "kannst du in diesem Monat nicht hochladen. Du kannst "
                   "bis zum nächsten Monat warten oder in einen größeren "
                   "Tarif wechseln."),
            ("li", "Die Minuten bekommst du automatisch zurück, wenn die "
                   "Verarbeitung aus einem Grund scheitert, der bei uns "
                   "liegt, oder wenn das Video weniger als 10 Sekunden "
                   "Sprache enthält."),
            ("li", "Konntest du Minuten nicht nutzen, weil CleoCuts "
                   "ausgefallen ist, schreiben wir sie dir im nächsten "
                   "bezahlten Monat gut. Endet dein Vertrag vorher, "
                   "erstatten wir dir den Anteil am Preis. Schreib uns, "
                   "wenn wir das nicht von selbst tun."),
            ("h3", "Exporte"),
            ("li", f"Jedes Video kannst du höchstens {EXPORTS}-mal "
                   "exportieren. „Video“ heißt hier: eine Aufnahme, die du "
                   "hochgeladen hast, mit ihrem Projekt."),
            ("li", "Unter dem Knopf „Exportieren“ steht, wie viele Exporte "
                   "übrig sind. Vor dem letzten weisen wir dich darauf "
                   "hin."),
            ("li", "Nach dem dritten Export kannst du dieses Video nicht "
                   "mehr bearbeiten und nicht mehr neu exportieren, auch "
                   "nicht gegen Bezahlung. Die letzte Version kannst du "
                   "weiter ansehen, teilen und herunterladen, bis wir sie "
                   "löschen (Abschnitt 7)."),
            ("li", "Für eine neue Version lädst du die Aufnahme noch einmal "
                   "hoch. Das zählt wieder als hochgeladenes Video."),
            ("li", "Ein Export zählt nur, wenn danach ein fertiges Video da "
                   "ist. Abgebrochene und gescheiterte Exporte zählen "
                   "nicht. Hat das fertige Video einen Fehler, der bei uns "
                   "liegt, zum Beispiel keinen Ton oder ein kaputtes Bild, "
                   "bekommst du den Export zurück."),
            ("li", "Die Exporte sind mit dem Hochladen bezahlt. Du kannst "
                   "sie bis zum Ende der Bearbeitungszeit nutzen, auch wenn "
                   "dein Vertrag vorher endet. Nach einem Widerruf geht das "
                   "nicht mehr."),
            ("h3", "Grenzen"),
            ("li", f"Länge: bis {LIGHT_MINUTES} Minuten, wenn die Aufnahme "
                   "höchstens 1080p und 30 Bilder pro Sekunde hat. Sonst "
                   f"bis {OTHER_MINUTES} Minuten."),
            ("li", f"Größe: höchstens {MAX_GB} GB."),
            ("li", "Export: in 720p oder 1080p, auch wenn deine Aufnahme "
                   "größer ist. Das fertige Video darf höchstens doppelt so "
                   "lang laufen wie deine Aufnahme, plus 1 Minute."),
            ("li", "Gleichzeitig: Pro Konto verarbeiten wir bis zu 2 Videos "
                   "auf einmal und exportieren eins nach dem anderen."),
            ("li", "Passt ein Video nicht, nehmen wir es nicht an. Das "
                   "kostet keine Minuten."),
            ("h3", "Schutz vor Missbrauch"),
            ("p", "Deine Minuten und Exporte kannst du im bezahlten Monat "
                  "nutzen, wann du willst, auch alle an einem Tag. Nur wenn "
                  "du CleoCuts automatisiert nutzt (zum Beispiel mit "
                  "Skripten oder Bots) oder unsere Grenzen technisch "
                  "umgehst, können wir neue Uploads und Exporte anhalten, "
                  "bis das geklärt ist. Wir schreiben dir dann sofort per "
                  "E-Mail, was uns aufgefallen ist. Stimmt es nicht, "
                  "antworte uns, dann geben wir alles sofort wieder frei."),
            ("h3", "Tarif wechseln"),
            ("li", "Einen anderen Tarif bestellst du in deinem Konto unter "
                   "„Tarif wechseln“. Das ist eine neue Bestellung: Du "
                   "bekommst eine neue Bestätigung und hast wieder 14 Tage "
                   "Widerrufsrecht."),
            ("li", "Größerer Tarif: Er gilt, sobald die Zahlung geklappt "
                   "hat. An diesem Tag beginnt ein neuer bezahlter Monat. "
                   "Den Preis für die nicht genutzten Tage im alten Tarif "
                   "ziehen wir ab. Übrige Minuten des alten Tarifs werden "
                   "nicht übernommen. Klappt die Zahlung nicht, bleibt dein "
                   "alter Tarif."),
            ("li", "Hast du schon mehr Minuten genutzt, als auf die "
                   "vergangenen Tage entfallen, zählt der Unterschied im "
                   "neuen Monat mit. Beispiel: Pro hat 240 Minuten. Auf 7 "
                   "von 31 Tagen entfallen davon 54. Hast du 64 genutzt, "
                   "startet dein neuer Monat mit 10 genutzten Minuten."),
            ("li", "Kleinerer Tarif: Er gilt ab dem nächsten bezahlten "
                   "Monat. Bis dahin ändert sich nichts."),
            ("li", "Widerruf eines Wechsels zu einem größeren Tarif: Dann "
                   "gilt wieder dein alter Tarif, zuerst für die Tage, die "
                   "wir dir angerechnet haben. Was du für den Wechsel "
                   "gezahlt hast, bekommst du zurück. Hast du den "
                   "sofortigen Start verlangt, behalten wir davon den "
                   "Anteil für die Tage im neuen Tarif.")),
        _section(
            9, "end", "Laufzeit und Kündigung",
            ("li", "Der Vertrag läuft 1 Monat und danach auf unbestimmte "
                   "Zeit."),
            ("li", "Du kannst jederzeit zum Ende des bezahlten Monats "
                   "kündigen: über „Verträge hier kündigen“ auf unserer "
                   "Website, in deinem Konto, in deinem Link-Konto oder per "
                   "E-Mail. Bis dahin nutzt du alles wie bisher."),
            ("li", "Wir können mit einer Frist von einem Monat zum Ende "
                   "eines bezahlten Monats kündigen."),
            ("li", "Aus wichtigem Grund können beide Seiten sofort kündigen. "
                   "Ein wichtiger Grund für uns ist zum Beispiel, wenn du "
                   "trotz eines Hinweises weiter gegen Abschnitt 5 oder 6 "
                   "verstößt. Bei besonders schweren Verstößen geht das "
                   "auch ohne Hinweis."),
            ("li", "Beenden wir den Vertrag, ohne dass du dafür einen Grund "
                   "gegeben hast, erstatten wir dir den Preis für die "
                   "bezahlte Zeit, die du nicht mehr nutzen kannst.")),
        _section(
            10, "widerruf", "Widerruf",
            *withdrawal_blocks(contract_texts.withdrawal_notice(),
                               contract_texts.model_form(),
                               contract_texts.after_the_form())),
        _section(
            11, "defects", "Wenn etwas nicht funktioniert",
            ("p", "Für CleoCuts gilt das gesetzliche Gewährleistungsrecht "
                  "für digitale Dienstleistungen (§§ 327 bis 327s BGB). "
                  "Funktioniert etwas nicht wie vereinbart, sag uns "
                  f"Bescheid: {me.email}. Wir bringen es kostenlos in "
                  "Ordnung. Klappt das nicht, kannst du unter den "
                  "gesetzlichen Voraussetzungen den Preis mindern oder den "
                  "Vertrag beenden und Schadensersatz oder Ersatz "
                  "vergeblicher Aufwendungen verlangen. Updates, auch für "
                  "die Sicherheit, bekommst du, solange dein Vertrag "
                  "läuft.")),
        _section(
            12, "liability", "Haftung",
            ("li", "Unbeschränkt haften wir bei Vorsatz und grober "
                   "Fahrlässigkeit, bei Verletzung von Leben, Körper oder "
                   "Gesundheit, nach dem Produkthaftungsgesetz und wenn wir "
                   "einen Mangel arglistig verschwiegen oder eine Garantie "
                   "übernommen haben."),
            ("li", "Bei einfacher Fahrlässigkeit haften wir sonst nur, wenn "
                   "wir eine wesentliche Vertragspflicht verletzen. Das "
                   "sind Pflichten, ohne die der Vertrag gar nicht "
                   "ordentlich erfüllt werden kann und auf die du dich "
                   "verlassen darfst. Dann ersetzen wir den Schaden, der "
                   "bei einem solchen Vertrag typisch und vorhersehbar "
                   "ist."),
            ("li", "Deine Rechte aus dem Abschnitt „Wenn etwas nicht "
                   "funktioniert“ bleiben davon unberührt.")),
        _section(
            13, "changes", "Änderungen",
            ("p", "Preis und Regeln. Preis, Minuten, Zahl der Exporte, "
                  "Löschfristen, Grenzen und diese Bedingungen ändern wir "
                  "für deinen laufenden Vertrag nur, wenn du ausdrücklich "
                  "zustimmst. Schweigen ist keine Zustimmung. Stimmst du "
                  "nicht zu, läuft dein Vertrag unverändert weiter. "
                  "Kündigen können beide Seiten nach Abschnitt 9."),
            ("p", "CleoCuts selbst entwickeln wir weiter. Geht eine Änderung "
                  "über die nötigen Updates hinaus, machen wir sie nur aus "
                  "einem dieser Gründe:"),
            ("li", "ein Gesetz, ein Gericht oder eine Behörde verlangt sie"),
            ("li", "die Sicherheit verlangt sie"),
            ("li", "wir müssen uns an neue Technik anpassen, zum Beispiel "
                   "weil sich ein Browser, ein Betriebssystem oder ein "
                   "Dienst, den wir nutzen, ändert oder wegfällt"),
            ("li", "die Zahl der Nutzer steigt stark und die Technik muss "
                   "mithalten"),
            ("p", "Das kostet dich nichts extra, und wir erklären dir "
                  "verständlich, was sich ändert."),
            ("p", "Kannst du CleoCuts dadurch spürbar schlechter nutzen, "
                  "schreiben wir dir mindestens 30 Tage vorher per E-Mail, "
                  "was sich wann ändert und welche Rechte du hast. Du "
                  "kannst den Vertrag dann innerhalb von 30 Tagen kostenlos "
                  "beenden. Die Frist beginnt mit unserer E-Mail, aber "
                  "nicht vor der Änderung selbst. Den Preis für die Zeit "
                  "danach bekommst du zurück. Das gilt nicht, wenn du die "
                  "bisherige Version ohne Mehrkosten behalten kannst.")),
        _section(
            14, "data", "Deine Daten mitnehmen",
            ("p", "Du kannst jederzeit zu einem anderen Dienst wechseln, "
                  "alles zu dir holen oder alles löschen lassen. Schreib "
                  f"uns dafür an {me.email}. Du musst keine Frist "
                  "einhalten, und es kostet nichts."),
            ("li", "Was du bekommst: deine Aufnahmen, solange sie "
                   "gespeichert sind, deine fertigen Videos (MP4), "
                   "Untertitel (SRT und VTT), Texte und Projektdaten "
                   f"({DATA_FORMAT}), alles in gängigen, maschinenlesbaren "
                   "Formaten. Nicht dabei sind nur interne Betriebsdaten: "
                   f"{INTERNAL_DATA}."),
            ("li", "Wie lange es dauert: höchstens 30 Tage. Brauchst du mehr "
                   "Zeit, kannst du sie einmal verlängern. Bis dahin läuft "
                   "CleoCuts für dich weiter. Wir helfen dir und jedem, den "
                   "du damit beauftragst, sagen dir, wenn wir Probleme "
                   "kennen, die den Umzug stören, und schützen deine Daten "
                   "auch unterwegs."),
            ("li", "Was danach passiert: Ist der Umzug fertig, endet dein "
                   "Vertrag, auf Wunsch erst zum Ende des bezahlten Monats. "
                   "Wir sagen dir Bescheid. Deine Daten kannst du noch "
                   "mindestens 30 Tage lang abrufen, danach löschen wir sie "
                   "vollständig. Willst du nur alles löschen lassen, endet "
                   "dein Vertrag genauso."),
            ("li", "Vertragsende ohne Umzug: Endet dein Vertrag auf andere "
                   "Weise, bekommst du auf Wunsch ebenfalls kostenlos "
                   "alles, was du hochgeladen oder erstellt hast. Wir heben "
                   "es dafür mindestens 30 Tage nach dem Ende auf."),
            ("p", "In welchem Land unsere Server stehen, wie wir deine Daten "
                  "vor Behörden außerhalb der EU schützen und welche "
                  f"Formate es gibt, steht hier: {where}.")),
        _section(
            15, "final", "Schlussbestimmungen",
            ("p", "Es gilt deutsches Recht unter Ausschluss des "
                  "UN-Kaufrechts; zwingende Verbraucherschutzvorschriften "
                  "des Staates, in dem du lebst, bleiben unberührt. "
                  f"Kontakt: {me.email}")),
    ]


def withdrawal_blocks(notice: list[Block], form: list[Block],
                      after: list[Block]) -> list[Block]:
    """The notice with the one sentence that may stand before it, the form
    on a page of its own (to be printed and sent), and what is ours after
    it: in the terms, and in the contract's PDF."""
    return [("p", contract_texts.NOTICE_INTRO), *notice, ("break",), *form,
            ("break",), *after]


def blocks() -> list[Block]:
    """All of it, as the PDF has it and an order keeps it."""
    return [("h1", "AGB"), ("p", f"Stand: {version_day()}"),
            *(tuple(b) for s in sections() for b in s["blocks"])]


def unfinished() -> bool:
    """Is one of the points the reviewed text left open still open? Our own
    name and address are the setting's business (operator_data.missing)."""
    return not DATA_PAGE or has_placeholder(DATA_FORMAT + INTERNAL_DATA)
