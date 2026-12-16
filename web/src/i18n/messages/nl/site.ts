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
  "site.pricing.title": "Eenvoudige prijzen",
  "site.pricing.subtitle": "Betaal maandelijks voor de minuten video die je uploadt. Altijd opzegbaar.",
  "site.pricing.perMonth": "/ maand",
  "site.pricing.perYear": "/ jaar",
  "site.pricing.priceAtCheckout": "Prijs zie je bij het afrekenen",
  "site.pricing.popular": "Meest gekozen",
  "site.pricing.minutes": "{minutes} min video per maand",
  "site.pricing.retention": "Projecten worden {days} dagen bewaard",
  "site.pricing.featureWorkflows": "Alle workflows en ondertitelstijlen",
  "site.pricing.featureVoice": "Spraakcommando's en AI-opschoning",
  "site.pricing.choose": "Kies {plan}",
  "site.pricing.current": "Je huidige abonnement",
  "site.pricing.manage": "Abonnement beheren",
  "site.pricing.switch": "Overstappen naar {plan}",
  "site.pricing.unavailable": "Nog niet beschikbaar",
  "site.pricing.redirecting": "Afrekenen wordt geopend…",
  "site.pricing.checkoutFailed": "Afrekenen kon niet worden geopend. Probeer het straks nog eens.",
  "site.pricing.loadFailed": "De abonnementen konden niet worden geladen. Probeer het straks nog eens.",
  "site.pricing.minutesHint":
    "Minuten tellen de lengte van de video's die je uploadt. Ongebruikte minuten schuiven niet door naar de volgende maand.",
  "site.pricing.vatNote":
    "Prijzen zijn inclusief btw. Link (een bedrijf van Stripe) is onze Merchant of Record: Link brengt de kosten in rekening, regelt de btw en stuurt je facturen.",
  "site.pricing.testMode": "Testmodus — geen echte betalingen",
  "site.pricing.testersOnly": "Abonnementen zijn nog niet te koop — de checkout staat in testmodus, alleen voor uitgenodigde testers.",
  "site.pricing.betaTitle": "Gratis tijdens de open beta",
  "site.pricing.betaBody": "CleoCuts is gratis zolang we in beta zijn. Betaalde abonnementen met meer minuten komen binnenkort.",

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
  "common.error.title": "Er ging iets mis",
  "common.error.body": "Deze pagina kon niet worden weergegeven. Probeer het opnieuw.",
  "common.error.retry": "Opnieuw proberen",
  "common.error.ref": "Foutreferentie: {id}",
};
