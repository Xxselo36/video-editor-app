import type { SiteKey } from "../en";

export const nlSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: spraakgestuurde video-editor voor korte video's",
  "site.meta.description":
    "Film met je telefoon en praat met Cleo: zeg „Cleo cut” na een mislukte take. CleoCuts haalt mislukte takes, pauzes en stopwoordjes weg en geeft je een 9:16-video met ondertitels terug.",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "CleoCuts home",
  "site.header.openEditor": "Editor openen",

  "site.footer.editor": "Editor",
  "site.footer.library": "Bibliotheek",
  "site.footer.imprint": "Colofon",
  "site.footer.privacy": "Privacy",
  "site.footer.terms": "Voorwaarden",
  "site.footer.pricing": "Prijzen",

  // ── Prijzenpagina ───────────────────────────────────────────────────
  "site.pricing.title": "Alles inbegrepen.\nJij kiest de minuten.",
  "site.pricing.subtitle": "De lengte van de video’s die je uploadt telt, minstens 1\u00a0minuut per video.",
  "site.pricing.recommended": "Aanbevolen",
  "site.pricing.current": "Je huidige abonnement",
  "site.pricing.unavailable": "Nog niet beschikbaar",
  "site.pricing.minutes": "{minutes} minuten",
  "site.pricing.perMonth": "per maand",
  "site.pricing.videos": "ongeveer {short} korte of {long} lange video’s",
  "site.pricing.videosKey": "Kort: 3 minuten gefilmd. Lang: 30 minuten gefilmd.",
  "site.pricing.continue": "Verder met {plan}",
  "site.pricing.note": "Maandelijks opzegbaar. Prijzen inclusief btw.",
  "site.pricing.every": "In elk abonnement",
  "site.pricing.exports": "3 exports per video",
  "site.pricing.exportsText": "Daarna kun je de voltooide video nog downloaden, maar niet opnieuw exporteren.",
  "site.pricing.edit": "30 dagen bewerken",
  "site.pricing.editText": "De voltooide video blijft 90 dagen na de laatste export staan.",
  "site.pricing.length": "Tot 60 minuten per video",
  "site.pricing.lengthText": "In 1080p met 30\u00a0fps. Al het andere tot 30\u00a0minuten. Maximaal 10\u00a0GB.",
  "site.pricing.all": "Alle ondertitelstijlen en spraakcommando’s",
  "site.pricing.allText": "Exporteren gaat in 720p of 1080p.",
  "site.pricing.loadFailed": "De abonnementen konden niet worden geladen. Probeer het straks nog eens.",
  "site.pricing.testMode": "Testmodus — geen echte betalingen",
  "site.pricing.notStarted": "Nog niet openbaar: de verkoop is nog niet begonnen.",
  "site.pricing.betaTitle": "Gesloten bèta",
  "site.pricing.betaBody": "Er zijn nog geen abonnementen te koop.",

  "library.header.homeAria": "CleoCuts editor",
  "library.header.title": "Bibliotheek",
  "library.header.newProject": "Nieuw project",

  "library.count.one": "{count} project",
  "library.count.other": "{count} projecten",
  "library.confirmDelete": "Dit project definitief verwijderen? De video en alle bewerkingen worden van onze servers verwijderd.",
  "library.deleteFailed": "Verwijderen lukt nu niet. Probeer het zo opnieuw.",

  "library.empty.title": "Je bibliotheek is leeg",
  "library.empty.body":
    "Elke video die je afrondt, verschijnt hier. Je kunt hem altijd opnieuw downloaden, je ondertitels ophalen en hook-clips delen.",
  "library.empty.cta": "Start je eerste project",

  "library.card.playAria": "Voorbeeld van {name} afspelen",
  "library.card.noPreview": "geen voorbeeld",
  "library.card.customPreset": "Aangepast",
  "library.card.deleteAria": "Project verwijderen",
  "library.card.expiresDays": "Wordt over {n} dagen automatisch verwijderd",
  "library.card.expiresSoon": "Wordt binnen 24 uur verwijderd",
  "library.card.expired": "Verlopen — bestanden zijn verwijderd",
  "library.card.hooks.one": "{count} hook",
  "library.card.hooks.other": "{count} hooks",
  "library.card.hookSeconds": "{seconds}s",
  "library.card.caption": "Bijschrift",
  "library.card.copy": "kopiëren",
  "library.card.copied": "gekopieerd",

  "library.format.primary": "Hoofdmontage",
  "library.format.hook": "Hook-clip {n}",

  "library.time.justNow": "net nu",
  "library.time.minutesAgo": "{n} min. geleden",
  "library.time.hoursAgo": "{n} u. geleden",
  "library.time.daysAgo": "{n} d. geleden",

  "common.videoModal.closeAria": "Voorbeeld sluiten",
  "common.videoModal.close": "Sluiten",
  "common.videoModal.dialogLabel": "Voorbeeld van de video",

  "common.auth.signIn": "Inloggen",
  "common.auth.account": "Account",
  "common.auth.pricing": "Prijzen",
  "common.language": "Taal",
  "common.footer.legalAria": "Juridisch",
  "legal.onlyDeEn":
    "Deze pagina is alleen beschikbaar in het Duits en het Engels. Je leest de Engelse versie.",
  "legal.termsKeyPoints":
    "Belangrijk: door te uploaden bevestig je dat je minstens 16 bent en de rechten op je video hebt (artikelen 3 en 5).",
  "common.backHome": "Terug naar de startpagina",
  "common.notFound.title": "Pagina niet gevonden",
  "common.notFound.body": "Deze pagina bestaat niet of is verplaatst.",
  "common.accountDeleted.title": "Je account is verwijderd",
  "common.accountDeleted.body": "Je projecten en video’s ook. Zijn het er veel, dan duurt dat nog een paar minuten. Het gaat vanzelf.",
  "common.accountDeleted.plan": "Je abonnement is gestopt en er wordt niets meer afgeschreven. Je krijgt er een e\u2011mail over.",
  "common.error.title": "Er ging iets mis",
  "common.error.body": "Deze pagina kon niet worden weergegeven. Probeer het opnieuw.",
  "common.error.retry": "Opnieuw proberen",
  "common.error.ref": "Foutreferentie: {id}",
};
