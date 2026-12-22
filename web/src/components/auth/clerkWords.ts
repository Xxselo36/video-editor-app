/**
 * Clerk's words, where its own don't fit ours (./ClerkShell):
 *
 * - The sign-in form that also makes an account (its "combined" form,
 *   ./ClerkAuthForm). Where a language has no title for that form Clerk
 *   shows an English one: the plain form's title instead. And no subtitle,
 *   as in Clerk's English: some languages say "welcome back" there, to
 *   somebody who may be here for the first time.
 * - German says "du", "anmelden" and "Konto" everywhere on the site;
 *   Clerk's German "Sie", "einloggen" and "Account". Here is what signing
 *   in with a code by e-mail shows, its errors too.
 */
import type { LocalizationResource } from "@clerk/nextjs/types";

const CODE_STEP = {
  title: "Schau in dein E-Mail-Postfach",
  subtitle: "Der Code ist unterwegs an:", // (the address stands under it)
  formTitle: "Code aus der E-Mail",
  resendButton: "Code noch einmal senden",
};

export const GERMAN: LocalizationResource = {
  footerActionLink__useAnotherMethod: "Anders anmelden",
  formButtonPrimary: "Weiter",
  signIn: {
    start: { title: "Bei {{applicationName}} anmelden", actionText: "Noch kein Konto?" },
    emailCode: CODE_STEP,
    alternativeMethods: {
      title: "Anders anmelden",
      subtitle: "Klappt etwas nicht? Dann geht auch das:",
      actionText: "Nichts dabei?",
      getHelp: { content: "Kommst du nicht in dein Konto? Schreib uns eine E-Mail, wir helfen dir." },
    },
    accountSwitcher: { title: "Konto auswählen", subtitle: "Mit welchem Konto möchtest du weitermachen?" },
  },
  signUp: {
    start: { title: "Konto anlegen", titleCombined: "Konto anlegen", actionText: "Schon ein Konto?", actionLink: "Anmelden" },
    emailCode: { ...CODE_STEP, formSubtitle: "Gib den Code ein, den wir dir geschickt haben." },
    continue: { title: "Es fehlt noch etwas", actionText: "Schon ein Konto?", actionLink: "Anmelden" },
  },
  unstable__errors: {
    captcha_invalid: "Die Sicherheitsprüfung hat nicht geklappt. Lade die Seite neu und versuch es noch einmal.",
    captcha_unavailable: "Die Sicherheitsprüfung hat nicht geklappt. Lade die Seite neu und versuch es noch einmal.",
    form_code_incorrect: "Der Code stimmt nicht. Schau noch einmal in die E-Mail.",
    form_email_address_blocked: "Mit einer Wegwerf-Adresse geht das nicht. Nimm deine normale E-Mail-Adresse.",
    form_identifier_exists__email_address: "Zu dieser E-Mail-Adresse gibt es schon ein Konto. Melde dich damit an.",
    form_param_format_invalid__email_address: "Das ist keine gültige E-Mail-Adresse.",
    form_param_nil: "Hier fehlt noch etwas.",
    form_param_type_invalid__email_address: "Das ist keine gültige E-Mail-Adresse.",
    session_exists: "Du bist schon angemeldet.",
  },
};

type Words = Record<string, unknown>;

/** `over` on top of `base`, group by group. */
function merged(base: Words, over: Words): Words {
  const out = { ...base };
  for (const [key, value] of Object.entries(over)) {
    out[key] = value && typeof value === "object" ? merged((base[key] ?? {}) as Words, value as Words) : value;
  }
  return out;
}

export function clerkWords(lang: string, res: LocalizationResource): LocalizationResource {
  const ours = (lang === "de" ? merged(res as Words, GERMAN as Words) : res) as LocalizationResource;
  const start = ours.signIn?.start;
  return {
    ...ours,
    signIn: { ...ours.signIn, start: { ...start, titleCombined: start?.titleCombined ?? start?.title, subtitleCombined: "" } },
  };
}
