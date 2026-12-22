// The sign-in form makes the account of an approved address that has none
// yet (Clerk's sign-in-or-up flow: `withSignUp`; without it the address
// ends in "no account found"), and that form's words in each language.
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { clerkWords, GERMAN } from "./clerkWords";

vi.mock("@clerk/nextjs", () => ({ SignIn: "clerk-sign-in", SignUp: "clerk-sign-up" }));

const spanish = async () => (await import("@clerk/localizations/es-ES")).esES;
const german = async () => (await import("@clerk/localizations/de-DE")).deDE;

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
    expect(clerkWords("es", await spanish()).signIn?.start).toMatchObject({ titleCombined: "Entrar", subtitleCombined: "" });
    expect(clerkWords("de", await german()).signIn?.start).toMatchObject({
      titleCombined: "Weiter zu {{applicationName}}",
      subtitleCombined: "",
      actionLink: "Registrieren", // (Clerk's own, where ours says nothing)
    });
  });

  it("says 'du' in German, and nothing in German to anybody else", async () => {
    for (const [key, text] of texts(GERMAN)) expect(text, key).not.toMatch(/\b(Sie|Ihnen|Ihr|Ihre[mnrs]?|[Ee]inloggen|Account)\b/);
    const words = clerkWords("de", await german());
    const theirs = new Map(texts(await german()));
    // Each of our texts has a place in Clerk's German: a key it renamed
    // would leave its own words there.
    for (const [key] of texts(GERMAN)) expect(theirs.has(key), key).toBe(true);
    expect(words.signUp?.emailCode).toMatchObject({ title: "Schau in dein E-Mail-Postfach" });
    expect(clerkWords("es", await spanish()).signUp).toEqual((await spanish()).signUp);
  });
});

