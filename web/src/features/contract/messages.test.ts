import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { checkDicts, checkGlossary, parseGlossary, unusedKeys } from "../../../scripts/i18n-check.mjs";
import { WAYS_OUT, formLang } from "./entry";
import { de, en, SAY } from "./messages";

const HERE = fileURLToPath(new URL(".", import.meta.url));
/** These pages' own sources (without their words and tests). */
const sources = readdirSync(HERE, { recursive: true, encoding: "utf8" })
  .filter((f) => /\.tsx?$/.test(f) && !/\.test\.|^messages\.ts$/.test(f))
  .map((f) => readFileSync(`${HERE}/${f}`, "utf8"));

describe("the forms' German and English", () => {
  it("have the same messages, with the same placeholders, none empty", () => {
    expect(checkDicts({ en, de })).toEqual([]);
    expect(checkDicts(WAYS_OUT)).toEqual([]);
  });

  it("stand in the same order (easy to read side by side)", () => {
    expect(Object.keys(de)).toEqual(Object.keys(en));
  });

  it("use the glossary's words, as the app does", () => {
    const glossary = parseGlossary(readFileSync(new URL("../../../../docs/i18n-glossary.md", import.meta.url), "utf8"));
    expect(glossary.avoid.length).toBeGreaterThan(0);
    expect(checkGlossary({ en, de }, glossary)).toEqual([]);
  });

  it("are all used", () => {
    expect(unusedKeys(Object.keys(en), sources)).toEqual([]);
  });

  it("keep the words the law prescribes", () => {
    expect(WAYS_OUT.de).toEqual({ cancel: "Verträge hier kündigen", withdraw: "Vertrag widerrufen" });
    expect(de["cancel.go"]).toBe("Jetzt kündigen");
    expect(de["withdraw.go"]).toBe("Widerruf bestätigen");
    // A withdrawal has arrived; nothing says it is accepted.
    expect(de["withdraw.done"]).toBe("Widerruf eingegangen");
  });
});

describe("a message with values", () => {
  it("puts each one in, as it is (a dollar sign means nothing here)", () => {
    expect(SAY.de("signedInAs", { email: "lena@example.com" })).toBe("Angemeldet als lena@example.com");
    expect(SAY.en("cancel.sent", { email: "$&@example.com" })).toBe("We're sending the confirmation to $&@example.com.");
    expect(SAY.de("cancel.go")).toBe("Jetzt kündigen");
  });
});

describe("the forms' language", () => {
  it("is German for the German app, else English", () => {
    expect((["de", "en", "fr", "ja"] as const).map(formLang)).toEqual(["de", "en", "en", "en"]);
  });
});
