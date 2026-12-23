import type { SiteKey } from "../en";

export const deSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: sprachgesteuerter Video-Editor für Kurzvideos",
  "site.meta.description":
    "Filme mit dem Handy und sprich mit Cleo: Sag „Cleo cut“ nach einem verpatzten Take. CleoCuts entfernt verpatzte Takes, Pausen und Füllwörter und liefert ein 9:16-Video mit Untertiteln.",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "CleoCuts Startseite",
  "site.header.openEditor": "Editor öffnen",

  "site.footer.editor": "Editor",
  "site.footer.library": "Bibliothek",
  "site.footer.imprint": "Impressum",
  "site.footer.privacy": "Datenschutz",
  "site.footer.terms": "AGB",
  "site.footer.pricing": "Preise",

  /* ── Pricing page ── */
  "site.pricing.title": "Alles drin.\nDu wählst die Minuten.",
  "site.pricing.subtitle": "Gezählt wird die Länge der Videos, die du hochlädst, mindestens 1\u00a0Minute pro Video.",
  "site.pricing.recommended": "Empfohlen",
  "site.pricing.current": "Dein aktueller Tarif",
  "site.pricing.unavailable": "Noch nicht verfügbar",
  "site.pricing.minutes": "{minutes} Minuten",
  "site.pricing.perMonth": "im Monat",
  "site.pricing.videos": "etwa {short} kurze oder {long} lange Videos",
  "site.pricing.videosKey": "Kurz: 3 Minuten gefilmt. Lang: 30 Minuten gefilmt.",
  "site.pricing.continue": "Weiter mit {plan}",
  "site.pricing.note": "Monatlich kündbar. Preise mit MwSt.",
  "site.pricing.every": "In jedem Tarif",
  "site.pricing.exports": "3 Exporte pro Video",
  "site.pricing.exportsText": "Danach kannst du das fertige Video weiter herunterladen, aber nicht neu exportieren.",
  "site.pricing.edit": "30 Tage bearbeiten",
  "site.pricing.editText": "Das fertige Video bleibt 90 Tage nach dem letzten Export.",
  "site.pricing.length": "Bis 60 Minuten pro Video",
  "site.pricing.lengthText": "In 1080p mit 30\u00a0fps. Alles andere bis 30\u00a0Minuten. Höchstens 10\u00a0GB.",
  "site.pricing.all": "Alle Untertitel-Stile und Sprachbefehle",
  "site.pricing.allText": "Exportiert wird in 720p oder 1080p.",
  "site.pricing.loadFailed": "Die Tarife konnten nicht geladen werden. Bitte versuch's gleich noch mal.",
  "site.pricing.testMode": "Testmodus — keine echten Zahlungen",
  "site.pricing.notStarted": "Noch nicht öffentlich: Der Verkauf hat noch nicht begonnen.",
  "site.pricing.betaTitle": "Geschlossene Beta",
  "site.pricing.betaBody": "Tarife zum Kaufen gibt es noch nicht.",

  "library.header.homeAria": "CleoCuts Editor",
  "library.header.title": "Bibliothek",
  "library.header.newProject": "Neues Projekt",

  "library.count.one": "{count} Projekt",
  "library.count.other": "{count} Projekte",
  "library.confirmDelete": "Dieses Projekt endgültig löschen? Das Video und alle Änderungen werden von unseren Servern entfernt.",
  "library.deleteFailed": "Löschen hat gerade nicht geklappt. Versuch es gleich noch einmal.",

  "library.empty.title": "Deine Bibliothek ist leer",
  "library.empty.body":
    "Jedes fertige Video erscheint hier. Du kannst es jederzeit erneut herunterladen, deine Untertitel holen und Hook-Clips teilen.",
  "library.empty.cta": "Starte dein erstes Projekt",

  "library.card.playAria": "Vorschau von {name} abspielen",
  "library.card.noPreview": "keine Vorschau",
  "library.card.customPreset": "Benutzerdefiniert",
  "library.card.deleteAria": "Projekt löschen",
  "library.card.expiresDays": "Wird in {n} Tagen automatisch gelöscht",
  "library.card.expiresSoon": "Wird innerhalb von 24 Stunden gelöscht",
  "library.card.expired": "Abgelaufen – Dateien wurden gelöscht",
  "library.card.hooks.one": "{count} Hook",
  "library.card.hooks.other": "{count} Hooks",
  "library.card.hookSeconds": "{seconds}s",
  "library.card.caption": "Beschreibung",
  "library.card.copy": "kopieren",
  "library.card.copied": "kopiert",

  "library.format.primary": "Hauptschnitt",
  "library.format.hook": "Hook-Clip {n}",

  "library.time.justNow": "gerade jetzt",
  "library.time.minutesAgo": "vor {n} Min.",
  "library.time.hoursAgo": "vor {n} Std.",
  "library.time.daysAgo": "vor {n} Tg.",

  "common.videoModal.closeAria": "Vorschau schließen",
  "common.videoModal.close": "Schließen",
  "common.videoModal.dialogLabel": "Videovorschau",

  /* ── Accounts (header, all pages) ── */
  "common.auth.signIn": "Anmelden",
  "common.auth.account": "Konto",
  "common.auth.pricing": "Preise",
  "common.language": "Sprache",
  "common.footer.legalAria": "Rechtliches",
  "legal.onlyDeEn":
    "Diese Seite gibt es nur auf Deutsch und Englisch. Du liest die englische Fassung.",
  "legal.termsKeyPoints":
    "Wichtig: Mit dem Hochladen bestätigst du, dass du mindestens 16 bist und die Rechte an deinem Video hast (Abschnitte 3 und 5).",
  "common.backHome": "Zur Startseite",
  "common.notFound.title": "Seite nicht gefunden",
  "common.notFound.body": "Diese Seite gibt es nicht oder sie ist umgezogen.",
  "common.accountDeleted.title": "Dein Konto ist gelöscht",
  "common.accountDeleted.body": "Deine Projekte und Videos auch. Sind es viele, dauert das noch ein paar Minuten. Es geht von selbst.",
  "common.accountDeleted.plan": "Dein Tarif ist beendet, es wird nichts mehr abgebucht. Dazu bekommst du eine E-Mail.",
  "common.error.title": "Etwas ist schiefgelaufen",
  "common.error.body": "Diese Seite konnte nicht angezeigt werden. Bitte versuch es noch einmal.",
  "common.error.retry": "Erneut versuchen",
  "common.error.ref": "Fehlerkennung: {id}",
};
