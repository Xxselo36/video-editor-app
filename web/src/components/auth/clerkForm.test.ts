// The sign-in form makes the account of an approved address that has none
// yet (Clerk's sign-in-or-up flow: `withSignUp`; without it the address
// ends in "no account found"), and that form's words in each language.
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { LANGS } from "@/i18n/langs";
import type { Dict, MessageKey } from "@/i18n/messages/en";
import { clerkWords, GERMAN } from "./clerkWords";

vi.mock("@clerk/nextjs", () => ({ SignIn: "clerk-sign-in", SignUp: "clerk-sign-up" }));

const spanish = async () => (await import("@clerk/localizations/es-ES")).esES;
const german = async () => (await import("@clerk/localizations/de-DE")).deDE;
const polish = async () => (await import("@clerk/localizations/pl-PL")).plPL;

/** The app's own words in a language. */
async function ours(lang: string): Promise<(key: MessageKey) => string> {
  const dict = ((await import(`../../i18n/messages/${lang}/index.ts`)) as Record<string, Dict>)[lang];
  return (key) => dict[key] ?? `(no ${key})`;
}

/** Every text in a tree of them, by its path. */
function texts(words: object, path = ""): [string, string][] {
  return Object.entries(words).flatMap(([key, value]): [string, string][] =>
    value && typeof value === "object" ? texts(value, `${path}${key}.`) : [[path + key, String(value)]],
  );
}

describe("the sign-in form", () => {
  it("takes an address without an account on to making one", async () => {
    const { default: ClerkAuthForm } = await import("./ClerkAuthForm");
    const form = ClerkAuthForm({ mode: "sign-in" }) as ReactElement<{ withSignUp?: boolean }>;
    expect(form.type).toBe("clerk-sign-in");
    expect(form.props.withSignUp).toBe(true);
    expect((ClerkAuthForm({ mode: "sign-up" }) as ReactElement).type).toBe("clerk-sign-up");
  });

  it("speaks the app's language where Clerk has no title for it, and welcomes nobody 'back'", async () => {
    expect(clerkWords("es", await spanish(), await ours("es")).signIn?.start).toMatchObject({ titleCombined: "Entrar", subtitleCombined: "" });
    expect(clerkWords("de", await german(), await ours("de")).signIn?.start).toMatchObject({
      titleCombined: "Weiter zu {{applicationName}}",
      subtitleCombined: "",
      actionLink: "Registrieren", // (Clerk's own, where ours says nothing)
    });
  });

  it("says 'du' in German, and nothing in German to anybody else", async () => {
    for (const [key, text] of texts(GERMAN)) expect(text, key).not.toMatch(/\b(Sie|Ihnen|Ihr|Ihre[mnrs]?|[Ee]inloggen|Account)\b/);
    const words = clerkWords("de", await german(), await ours("de"));
    const theirs = new Map(texts(await german()));
    // Each of our texts has a place in Clerk's German: a key it renamed
    // would leave its own words there.
    for (const [key] of texts(GERMAN)) expect(theirs.has(key), key).toBe(true);
    expect(words.signUp?.emailCode).toMatchObject({ title: "Schau in dein E-Mail-Postfach" });
    expect(clerkWords("es", await spanish(), await ours("es")).signUp).toEqual((await spanish()).signUp);
  });

  // A code that ran out, too many wrong ones, too many tries, a lock: Clerk
  // has words for none of them in any language but English, and none for a
  // wrong code in five of ours.
  it("says what went wrong with the code in the reader's language", async () => {
    const CODES = ["form_code_incorrect", "verification_expired", "verification_failed", "too_many_requests", "user_locked"];
    const said = async (lang: string, theirs?: Parameters<typeof clerkWords>[1]) => {
      const errors = clerkWords(lang, theirs, await ours(lang)).unstable__errors as Record<string, string> | undefined;
      return CODES.map((code) => errors?.[code]);
    };
    const english = await said("en");
    expect(new Set(english).size).toBe(CODES.length);
    for (const lang of Object.keys(LANGS)) {
      const words = await said(lang);
      for (const [i, text] of words.entries()) {
        expect(text, `${lang} ${CODES[i]}`).toMatch(/\S.*[.。।]$/);
        if (lang !== "en") expect(text, `${lang} ${CODES[i]}`).not.toBe(english[i]);
      }
    }
    // Beside Clerk's own, and before them.
    expect(await said("pl", await polish())).toEqual(await said("pl"));
    expect(await said("de", await german())).toEqual([
      "Der Code stimmt nicht. Schau noch einmal in die E\u2011Mail.",
      "Der Code ist abgelaufen. Lass dir einen neuen schicken.",
      "Das waren zu viele falsche Codes. Lass dir einen neuen schicken.",
      "Zu viele Versuche. Warte kurz und probier es noch einmal.",
      "Zu viele falsche Codes. Die Anmeldung ist für eine Stunde gesperrt.",
    ]);
    expect(clerkWords("de", await german(), await ours("de")).unstable__errors).toMatchObject({
      form_param_nil: "Hier fehlt noch etwas.",
      form_identifier_not_found: (await german()).unstable__errors?.form_identifier_not_found,
    });
  });
});
