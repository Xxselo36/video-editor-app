// The sign-in form makes the account of an approved address that has none
// yet (Clerk's sign-in-or-up flow: `withSignUp`; without it the address
// ends in "no account found"), and that form's words in each language.
import type { LocalizationResource } from "@clerk/nextjs/types";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { combinedWords } from "./clerkWords";

vi.mock("@clerk/nextjs", () => ({ SignIn: "clerk-sign-in", SignUp: "clerk-sign-up" }));

describe("the sign-in form", () => {
  it("takes an address without an account on to making one", async () => {
    const { default: ClerkAuthForm } = await import("./ClerkAuthForm");
    const form = ClerkAuthForm({ mode: "sign-in" }) as ReactElement<{ withSignUp?: boolean }>;
    expect(form.type).toBe("clerk-sign-in");
    expect(form.props.withSignUp).toBe(true);
    expect((ClerkAuthForm({ mode: "sign-up" }) as ReactElement).type).toBe("clerk-sign-up");
  });

  it("speaks the app's language where Clerk has no title for it, and welcomes nobody 'back'", async () => {
    const start = async (load: Promise<object>) => {
      const [res] = Object.values(await load) as LocalizationResource[];
      return combinedWords(res).signIn?.start;
    };
    expect(await start(import("@clerk/localizations/es-ES"))).toMatchObject({ titleCombined: "Entrar", subtitleCombined: "" });
    expect(await start(import("@clerk/localizations/de-DE"))).toMatchObject({
      titleCombined: "Weiter zu {{applicationName}}",
      subtitleCombined: "",
      actionText: "Kein Account?",
    });
  });
});
