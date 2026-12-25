/**
 * Everything the imprint, the privacy policy and the terms need to know
 * about the operator — THE one place to fill in.
 *
 * TODO(owner) before the public launch:
 *   1. OPERATOR: replace every value in [square brackets] (postal
 *      address; for a company also the representative and the register
 *      entry) and switch `email` to the support mailbox (e.g.
 *      support@cleocuts.com — not a personal address; then add its mail
 *      provider to PROCESSORS). A second fast contact route (phone or
 *      contact form) is needed too (§ 5 DDG).
 *   2. PROCESSORS: confirm each provider's data processing agreement
 *      (DPA / AVV) and file a dated copy; re-check each `transfer` on the
 *      DPF list (dataprivacyframework.gov) whenever a provider changes.
 *      Vercel's DPA covers Pro and Enterprise teams only, and DEPLOY.md
 *      runs the website on the free Hobby tier.
 * TODO(owner/lawyer): after the lawyer's review, set LEGAL_DRAFT.privacy /
 *   .terms to false (removes the "Entwurf" banner).
 * Every change to what a legal text says also sets its LEGAL_UPDATED
 * date (the page's "Stand").
 * A value still in [brackets] is shown as it is, so nothing missing
 * goes unnoticed on the page.
 */


export const OPERATOR = {
  /** Natural person, or the company with its legal form ("… UG (haftungsbeschränkt)"). */
  name: "Selim Alcibuga",
  /** Company only: who represents it (Geschäftsführer); "" for a sole trader. */
  representative: "",
  street: "[Straße und Hausnummer]",
  postcode: "[PLZ]",
  city: "[Ort]",
  country: { de: "Deutschland", en: "Germany" },
  /** Contact e-mail shown everywhere. TODO(owner): the support mailbox. */
  email: "selimalcibuga@gmail.com",
  /** Optional second contact route: phone number ("" hides it). */
  phone: "",
  /** USt-IdNr. under § 27a UStG, if there is one ("" hides it). */
  vatId: "",
  /** Company only: register court and number ("" hides it). */
  register: "",
};

/** Still a placeholder? (for checks; the pages show the value as is) */
export function isPlaceholder(value: string): boolean {
  return /^\[.*\]$/.test(value.trim());
}

export type LegalDoc = "imprint" | "privacy" | "terms" | "data";

/** The legal texts are drafts until a lawyer has reviewed them. (terms: the
 *  beta's. The ones that count for paid plans are the server's, and part of
 *  a contract: no drafts.) */
export const LEGAL_DRAFT: Readonly<Record<LegalDoc, boolean>> = {
  imprint: false,
  privacy: true,
  terms: true,
  data: false,
};

/** "Stand" / "Last updated" of each legal text: the day what it says last
 *  changed. (With accounts on the privacy policy and the terms are texts
 *  of their own, the closed beta's: a change to only one of them sets its
 *  day alone, by lib/auth's AUTH_ENABLED. What the privacy policy says of paid plans
 *  is there only with them: BILLING_COPY.) */
const NOV_30 = { de: "30. November 2026", en: "30 November 2026" };
const DEC_22 = { de: "22. Dezember 2026", en: "22 December 2026" };
const DEC_25 = { de: "25. Dezember 2026", en: "25 December 2026" };
export const LEGAL_UPDATED: Readonly<Record<LegalDoc, { de: string; en: string }>> = {
  imprint: NOV_30,
  privacy: DEC_25,
  terms: DEC_22,
  data: DEC_25,
};

/** The page about the data's places by name (app/data, and the links to it). */
export const DATA_TITLE: Localized = { de: "Wo deine Daten liegen", en: "Where your data is" };

export const COPYRIGHT = "© 2026 CleoCuts";

/**
 * The storage rule as the terms and the privacy policy state it: days a
 * project can be edited after its upload, and days its finished video
 * stays after the last export. Those pages are built without asking the
 * server, for the rule being on (CLEO_STORAGE_RULE=on). Must match
 * CLEO_EDIT_DAYS and CLEO_KEEP_DAYS (their defaults: backend/jobs.py).
 * The app itself names what GET /config says (lib/storageRule).
 */
export const STORAGE_DAYS = { edit: 30, keep: 90 } as const;

/** While the storage rule is off (GET /config storage null): days a
 *  project stays after its last change. Must match the default of
 *  PLAN_RETENTION_DAYS in backend/jobs.py. */
export const BETA_RETENTION_DAYS = 14;

/** What the terms say of every video, with accounts on (the closed beta's
 *  and the paid plans'): how often it can be
 *  exported, and the least it counts of the month's minutes. Must match
 *  CLEO_EXPORTS_PER_VIDEO (backend/exports.py) and CLEO_MIN_CHARGE_SECONDS
 *  (backend/accounts.py; their defaults). The app names the server's. */
export const VIDEO_RULES = { exports: 3, minMinutes: 1 } as const;

/** What an approved address gets in the closed beta: minutes every month,
 *  for so many months from its first sign-in. Must match CLEO_BETA_MINUTES
 *  and CLEO_BETA_MONTHS (their defaults: backend/accounts.py). The app
 *  itself shows what GET /me says. */
export const BETA_GRANT = { minutes: 300, months: 12 } as const;

/** Days the backend keeps its processing statistics and what each account's
 *  processing cost (backend/jobs.py EVENTS_KEEP_DAYS, prune_events). */
export const EVENTS_KEEP_DAYS = 90;

/**
 * Days a row deleted from the database can stay in its nightly backups.
 * backend/pg_backup.py writes one dump per night and, after each run,
 * deletes the dumps dated more than CLEO_PG_BACKUP_KEEP_DAYS (14) days
 * back, so each dump lives about 15 days (ops-inspect: 15 dumps in R2).
 */
export const BACKUP_KEEP_DAYS = 15;

/**
 * Days at most until the hosting providers delete their server logs —
 * the longest of them, as they document it (checked 2026-11-30):
 *   Railway: every log (runtime, HTTP, deploy, build) is stored 90 days
 *     on every plan, then deleted; the dashboard shows 7 (Hobby) or 30
 *     (Pro) of them (Railway staff on station.railway.com, Oct/Nov 2026;
 *     docs.railway.com/observability/logs).
 *   Vercel: runtime logs 1 hour (Hobby), 1 day (Pro), 30 days with
 *     Observability Plus (vercel.com/docs/logs/runtime).
 *   Modal: app and container logs 1 day (Starter), 30 days (Team)
 *     (modal.com/docs/guide/security).
 */
export const SERVER_LOG_KEEP_DAYS = 90;

/**
 * Days at most that Modal keeps what goes into a call of ours there and what
 * comes back (modal.com/docs/guide/security, read 2026-12-25): the words of
 * every analysis, and the sound while our own speech recognition runs there
 * (backend/ears.py). The video goes by way of R2 and isn't among it.
 */
export const MODAL_KEEP_DAYS = 7;

export type Localized = { de: string; en: string };

/** When a provider is used: always, or only with a feature switched on. */
export type ProcessorWhen = "always" | "accounts" | "plans" | "errorReports" | "analytics";

/**
 * What a transfer to the USA rests on (Art. 13(1)(f) GDPR), per provider:
 *   dpf  the provider is certified under the EU-US Data Privacy Framework
 *        (adequacy decision, Art. 45 GDPR);
 *   scc  it is not: the EU Standard Contractual Clauses (Art. 46(2)(c)
 *        GDPR) of its data processing agreement.
 * From the DPF list (dataprivacyframework.gov), queried 2026-11-30 and
 * again 2026-12-01 (Clerk and Sentry.io first then): Vercel Inc., Railway
 * Corporation, Cloudflare, Inc., Clerk and Sentry.io active; Modal Labs,
 * Groq and Anthropic not listed. Resend calls itself certified, but its
 * entry (Plus Five Five, Inc.) hasn't been looked up: the clauses, which its
 * agreement has in any case (resend.com/legal/dpa § 6.2, read 2026-12-23).
 */
export type TransferBasis = "dpf" | "scc";

/** How the privacy policy names each basis next to a provider (the
 *  article kept on one line: it repeats in every entry). */
export const TRANSFER_BASIS: Readonly<Record<TransferBasis, Localized>> = {
  dpf: {
    de: "EU-US Data Privacy Framework (Art.\u00a045\u00a0DSGVO)",
    en: "EU-US Data Privacy Framework (Art.\u00a045\u00a0GDPR)",
  },
  scc: {
    de: "EU-Standardvertragsklauseln (Art.\u00a046\u00a0Abs.\u00a02\u00a0lit.\u00a0c\u00a0DSGVO)",
    en: "EU Standard Contractual Clauses (Art.\u00a046(2)(c)\u00a0GDPR)",
  },
};

export type Processor = {
  name: string;
  company: Localized;
  purpose: Localized;
  data: Localized;
  when: ProcessorWhen;
  transfer: TransferBasis;
};

/** Service providers that process data on our behalf (Art. 28 GDPR). */
export const PROCESSORS: Processor[] = [
  {
    name: "Vercel",
    company: { de: "Vercel Inc., USA", en: "Vercel Inc., USA" },
    purpose: { de: "Hosting der Website", en: "Hosting of the website" },
    data: {
      de: "Seitenaufrufe mit IP-Adresse, Browser- und Geräteangaben, Zeitpunkt",
      en: "Page requests with IP address, browser and device data, time",
    },
    when: "always",
    transfer: "dpf",
  },
  {
    name: "Railway",
    company: { de: "Railway Corporation, USA", en: "Railway Corporation, USA" },
    purpose: {
      de: "Verarbeitungsserver und Datenbank (Projekte, Bearbeitungen, Konten)",
      en: "Processing server and database (projects, edits, accounts)",
    },
    data: {
      de: "Videos während der Verarbeitung, Transkripte, Projekt- und Kontodaten, Server-Logs",
      en: "Videos while they are processed, transcripts, project and account data, server logs",
    },
    when: "always",
    transfer: "dpf",
  },
  {
    name: "Cloudflare R2",
    company: { de: "Cloudflare, Inc., USA", en: "Cloudflare, Inc., USA" },
    purpose: {
      de: "Speicherung von Uploads, Ergebnissen und Sicherungskopien der Datenbank",
      en: "Storage of uploads, results and database backups",
    },
    data: {
      de: "Hochgeladene Videos, Vorschauen, fertige Videos; nächtliche Sicherungskopien der Datenbank (Projekt- und Kontodaten, ohne Videos)",
      en: "Uploaded videos, previews, finished videos; nightly backups of the database (project and account data, no videos)",
    },
    when: "always",
    transfer: "dpf",
  },
  {
    // Every upload is analysed there (CLEO_EXECUTOR_INGEST=modal,
    // backend/modal_analyze.py: pipeline.analyze_only — normalize,
    // SmartCam, loudness, the speech, the Claude calls, poster, filmstrip),
    // and every export is rendered there. The speech is written down there,
    // too, or by Groq (CLEO_EARS, backend/ears.py: one of the two, Groq also
    // in the other's place): both entries are true either way. The purpose's closing dash keeps
    // to the word before it (a no-break space): no phone line starts with it.
    name: "Modal",
    company: { de: "Modal Labs, Inc., USA", en: "Modal Labs, Inc., USA" },
    purpose: {
      de: "Rechenleistung für die Analyse jedes Uploads – Aufbereitung des Videos, automatische Erkennung der Gesichtsposition für den Bildausschnitt (SmartCam), Lautstärkemessung, Spracherkennung (auf Rechnern von Modal selbst oder durch Aufruf von Groq; auch für Stellen, die du im Editor zurückholst), Aufruf der Text-KI, Vorschaubilder\u00a0– und für das Rendern des fertigen Videos",
      en: "Compute for the analysis of every upload — preparing the video, automatic face detection for the crop (SmartCam), loudness measurement, speech recognition (on Modal's own computers or by calling Groq; also for passages you bring back in the editor), calls to the text AI, preview images\u00a0— and for rendering the finished video",
    },
    data: {
      de: "Hochgeladenes Video (Bild und Ton), Transkript, Untertiteltext, Vorschaubilder",
      en: "The uploaded video (picture and sound), transcript, caption text, preview images",
    },
    when: "always",
    transfer: "scc",
  },
  {
    name: "Groq",
    company: { de: "Groq, Inc., USA", en: "Groq, Inc., USA" },
    purpose: {
      de: "Spracherkennung (Transkript), wenn sie nicht auf Rechnern von Modal läuft, etwa als Reserve",
      en: "Speech recognition (transcript) whenever it doesn't run on Modal's computers, for example as the reserve",
    },
    data: { de: "Tonspur des Videos", en: "The video's audio track" },
    when: "always",
    transfer: "scc",
  },
  {
    name: "Anthropic",
    company: { de: "Anthropic PBC, USA", en: "Anthropic PBC, USA" },
    purpose: {
      de: "Text-KI: Transkript bereinigen, Sprachbefehle erkennen, Highlights und Beschreibungsvorschläge",
      en: "Text AI: cleaning up the transcript, recognising voice commands, highlights and post caption suggestions",
    },
    data: { de: "Nur der Transkripttext (kein Bild, kein Ton)", en: "Only the transcript text (no picture, no sound)" },
    when: "always",
    transfer: "scc",
  },
  {
    name: "Clerk",
    company: { de: "Clerk, Inc., USA", en: "Clerk, Inc., USA" },
    purpose: { de: "Benutzerkonten und Anmeldung", en: "User accounts and sign-in" },
    data: {
      de: "E-Mail-Adresse, Anmeldemethode, Sitzungsdaten",
      en: "E-mail address, sign-in method, session data",
    },
    when: "accounts",
    transfer: "dpf",
  },
  {
    // Sends the mails about a contract (backend/mailer.py).
    name: "Resend",
    company: { de: "Plus Five Five, Inc. (Resend), USA", en: "Plus Five Five, Inc. (Resend), USA" },
    purpose: {
      de: "Versand der E-Mails zu Bestellung, Vertrag, Kündigung und Widerruf",
      en: "Sending the e-mails about orders, contracts, cancellations and withdrawals",
    },
    data: {
      de: "E-Mail-Adresse, Inhalt der E-Mail und ihre Anhänge (etwa dein Vertrag als PDF), Zustellstatus",
      en: "E-mail address, the e-mail's content and attachments (such as your contract as a PDF), delivery status",
    },
    when: "plans",
    transfer: "scc",
  },
  {
    name: "Sentry",
    company: { de: "Functional Software, Inc. (Sentry), USA", en: "Functional Software, Inc. (Sentry), USA" },
    purpose: { de: "Fehlerberichte", en: "Error reports" },
    data: {
      de: "Technische Fehlerdaten ohne Videoinhalte und ohne Kontodaten",
      en: "Technical error data without video content and without account data",
    },
    when: "errorReports",
    transfer: "dpf",
  },
  {
    name: "Vercel Web Analytics",
    company: { de: "Vercel Inc., USA", en: "Vercel Inc., USA" },
    purpose: { de: "Cookielose Reichweitenmessung", en: "Cookieless usage statistics" },
    data: {
      de: "Seitenaufrufe und einzelne Aktionen, ohne Cookies und ohne gespeicherte Kennung",
      en: "Page views and single actions, without cookies and without a stored identifier",
    },
    when: "analytics",
    transfer: "dpf",
  },
];

/** A mailto: URL; subject and body percent-encoded, the body's lines
 *  joined by CRLF (RFC 6068). */
export function mailto(address: string, mail?: { subject: string; body: string[] }): string {
  if (!mail) return `mailto:${address}`;
  const q = (s: string) => encodeURIComponent(s);
  return `mailto:${address}?subject=${q(mail.subject)}&body=${q(mail.body.join("\r\n"))}`;
}

/**
 * The notice of illegal content (Art. 16 DSA) the imprint offers as a
 * prefilled e-mail, with what Art. 16(2) asks for: where the content is,
 * why it is illegal, the notifier's name and e-mail (optional for child
 * sexual abuse material, Art. 16(2)(c)), a good-faith statement.
 */
export const NOTICE_MAIL: Readonly<Record<"de" | "en", { subject: string; body: string[] }>> = {
  de: {
    subject: "Meldung rechtswidriger Inhalte (Art. 16 DSA)",
    body: [
      "Link zum Projekt oder Video:",
      "",
      "",
      "Warum ist der Inhalt rechtswidrig?",
      "",
      "",
      "Name und E-Mail-Adresse (bei Darstellungen sexuellen Missbrauchs von Kindern freiwillig):",
      "",
      "",
      "Ich erkläre in gutem Glauben, dass die Angaben in dieser Meldung richtig und vollständig sind.",
    ],
  },
  en: {
    subject: "Notice of illegal content (Art. 16 DSA)",
    body: [
      "Link to the project or video:",
      "",
      "",
      "Why is the content illegal?",
      "",
      "",
      "Name and e-mail address (optional for child sexual abuse material):",
      "",
      "",
      "I declare in good faith that the information in this notice is accurate and complete.",
    ],
  },
};
