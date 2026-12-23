import type { SiteKey } from "../en";

export const itSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: editor video a comando vocale per video brevi",
  "site.meta.description":
    "Registra con il telefono e parla con Cleo: di' “Cleo cut” dopo una ripresa sbagliata. CleoCuts toglie le riprese sbagliate, le pause e gli intercalari e ti restituisce un video 9:16 con i sottotitoli.",

  // ── Landing: header ── */
  "site.header.homeAria": "Home di CleoCuts",
  "site.header.openEditor": "Apri l'editor",

  "site.footer.editor": "Editor",
  "site.footer.library": "Libreria",
  "site.footer.imprint": "Note legali",
  "site.footer.privacy": "Privacy",
  "site.footer.terms": "Termini",
  "site.footer.pricing": "Prezzi",

  // ── Pricing page ── */
  "site.pricing.title": "Tutto incluso.\nTu scegli i minuti.",
  "site.pricing.subtitle": "Conta la durata dei video che carichi, almeno 1\u00a0minuto per video.",
  "site.pricing.recommended": "Consigliato",
  "site.pricing.current": "Il tuo piano attuale",
  "site.pricing.unavailable": "Non ancora disponibile",
  "site.pricing.minutes": "{minutes} minuti",
  "site.pricing.perMonth": "al mese",
  "site.pricing.videos": "circa {short} video brevi o {long} lunghi",
  "site.pricing.videosKey": "Breve: 3 minuti di riprese. Lungo: 30 minuti di riprese.",
  "site.pricing.continue": "Continua con {plan}",
  "site.pricing.note": "Puoi disdire ogni mese. Prezzi IVA inclusa.",
  "site.pricing.every": "In ogni piano",
  "site.pricing.exports": "3 esportazioni per video",
  "site.pricing.exportsText": "Dopo puoi ancora scaricare il video finito, ma non esportarlo di nuovo.",
  "site.pricing.edit": "30 giorni per modificare",
  "site.pricing.editText": "Il video finito resta per 90 giorni dopo l’ultima esportazione.",
  "site.pricing.length": "Fino a 60 minuti per video",
  "site.pricing.lengthText": "In 1080p a 30\u00a0fps. Tutto il resto fino a 30\u00a0minuti. Massimo 10\u00a0GB.",
  "site.pricing.all": "Tutti gli stili di sottotitoli e i comandi vocali",
  "site.pricing.allText": "L’esportazione è in 720p o 1080p.",
  "site.pricing.loadFailed": "Impossibile caricare i piani. Riprova tra un momento.",
  "site.pricing.testMode": "Modalità test — nessun pagamento reale",
  "site.pricing.notStarted": "Non ancora pubblico: la vendita non è ancora iniziata.",
  "site.pricing.betaTitle": "Beta chiusa",
  "site.pricing.betaBody": "Non ci sono ancora piani da acquistare.",

  // ── Library: header ── */
  "library.header.homeAria": "Editor di CleoCuts",
  "library.header.title": "Libreria",
  "library.header.newProject": "Nuovo progetto",

  // ── Library: list ── */
  "library.count.one": "{count} progetto",
  "library.count.other": "{count} progetti",
  "library.confirmDelete": "Eliminare definitivamente questo progetto? Il video e tutte le modifiche vengono rimossi dai nostri server.",
  "library.deleteFailed": "Impossibile eliminare ora. Riprova tra un attimo.",

  // ── Library: empty state ── */
  "library.empty.title": "La tua libreria è vuota",
  "library.empty.body":
    "Ogni video che completi appare qui. Puoi riscaricarlo, prendere i sottotitoli e condividere le clip hook in qualsiasi momento.",
  "library.empty.cta": "Inizia il tuo primo progetto",

  // ── Library: project card ── */
  "library.card.playAria": "Riproduci anteprima di {name}",
  "library.card.noPreview": "nessuna anteprima",
  "library.card.customPreset": "Personalizzato",
  "library.card.deleteAria": "Elimina progetto",
  "library.card.expiresDays": "Eliminazione automatica tra {n} giorni",
  "library.card.expiresSoon": "Eliminazione entro 24 ore",
  "library.card.expired": "Scaduto — i file sono stati eliminati",
  "library.card.hooks.one": "{count} hook",
  "library.card.hooks.other": "{count} hook",
  "library.card.hookSeconds": "{seconds}s",
  "library.card.caption": "Caption",
  "library.card.copy": "copia",
  "library.card.copied": "copiato",

  // ── Library: download labels ── */
  "library.format.primary": "Montaggio principale",
  "library.format.hook": "Clip hook {n}",

  // ── Library: relative time ── */
  "library.time.justNow": "proprio ora",
  "library.time.minutesAgo": "{n}m fa",
  "library.time.hoursAgo": "{n}h fa",
  "library.time.daysAgo": "{n}g fa",

  // ── Shared components ── */
  "common.videoModal.closeAria": "Chiudi anteprima",
  "common.videoModal.close": "Chiudi",
  "common.videoModal.dialogLabel": "Anteprima del video",

  // ── Accounts (header, all pages) ── */
  "common.auth.signIn": "Accedi",
  "common.auth.account": "Account",
  "common.auth.pricing": "Prezzi",
  "common.language": "Lingua",
  "common.footer.legalAria": "Note legali",
  "legal.onlyDeEn":
    "Questa pagina è disponibile solo in tedesco e in inglese. Stai leggendo la versione inglese.",
  "legal.termsKeyPoints":
    "Importante: caricando un video confermi di avere almeno 16 anni e i diritti sul tuo video (sezioni 3 e 5).",
  "common.backHome": "Torna alla home",
  "common.notFound.title": "Pagina non trovata",
  "common.notFound.body": "Questa pagina non esiste o è stata spostata.",
  "common.accountDeleted.title": "Il tuo account è stato eliminato",
  "common.accountDeleted.body": "Anche i tuoi progetti e video. Se sono tanti, ci vuole ancora qualche minuto. Avviene da solo.",
  "common.accountDeleted.plan": "Il tuo piano è finito e non ti verrà addebitato più nulla. Riceverai un’email a riguardo.",
  "common.error.title": "Qualcosa è andato storto",
  "common.error.body": "Impossibile mostrare questa pagina. Riprova.",
  "common.error.retry": "Riprova",
  "common.error.ref": "Riferimento errore: {id}",
};
