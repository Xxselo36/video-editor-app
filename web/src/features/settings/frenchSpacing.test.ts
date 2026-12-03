import { describe, expect, it } from "vitest";
import { frApp } from "@/i18n/messages/fr/app";

/**
 * Einstellungen in French (review UI-4): the space before ? ! : ; » and
 * after « is one that doesn't break (U+00A0 or U+202F), so no line starts
 * with the punctuation or ends with an opening guillemet. The page's own
 * strings and the voice commands' descriptions it lists.
 */
describe("French on Einstellungen", () => {
  const shown = Object.entries(frApp).filter(([key]) => key.startsWith("app.settings") || key.startsWith("app.voice.cmd."));

  it("covers the page's strings", () => {
    expect(shown.length).toBeGreaterThan(40);
  });

  it("never a breaking space before ? ! : ; » or after «", () => {
    const breaks = shown.filter(([, text]) => / [?!:;»]/.test(text ?? "") || /« /.test(text ?? "")).map(([key]) => key);
    expect(breaks).toEqual([]);
  });
});
