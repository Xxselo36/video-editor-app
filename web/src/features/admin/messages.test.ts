import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { checkDicts, checkGlossary, parseGlossary, unusedKeys } from "../../../scripts/i18n-check.mjs";
import { OWNER_ROW, dashLang } from "./entry";
import { de, en, SAY } from "./messages";

const HERE = fileURLToPath(new URL(".", import.meta.url));
/** The dashboard's own sources (without its words and tests). */
const sources = readdirSync(HERE, { recursive: true, encoding: "utf8" })
  .filter((f) => /\.tsx?$/.test(f) && !/\.test\.|^messages\.ts$/.test(f))
  .map((f) => readFileSync(`${HERE}/${f}`, "utf8"));

describe("the dashboard's German and English", () => {
  it("have the same messages, with the same placeholders, none empty", () => {
    expect(checkDicts({ en, de })).toEqual([]);
    expect(checkDicts({ en: { row: OWNER_ROW.en }, de: { row: OWNER_ROW.de } })).toEqual([]);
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
    // The warnings' words are found by their codes (warnings.test.ts reads
    // those from the server's source), a problem's and a block's by its name.
    const keys = Object.keys(en).filter((k) => !/^(w|refusal|block)\./.test(k));
    expect(unusedKeys(keys, sources)).toEqual([]);
  });

  it("carry no address but the placeholder's", () => {
    for (const text of [...Object.values(en), ...Object.values(de)]) expect(text.replaceAll("name@example.com", "")).not.toContain("@");
  });
});

describe("a message with values", () => {
  it("puts each one in, wherever it stands", () => {
    expect(SAY.de("beta.approved.other", { count: 3 })).toBe("3 Adressen freigeschaltet.");
    expect(SAY.en("refusal.times", { count: 2, what: "no access" })).toBe("2 × no access");
    expect(SAY.en("retry")).toBe("Try again");
  });

  it("takes a value as it is (a dollar sign means nothing here)", () => {
    expect(SAY.en("costs.server", { amount: "$& $1" })).toContain("$& $1");
  });
});

describe("the dashboard's language", () => {
  it("is German for the German app, else English", () => {
    expect((["de", "en", "fr", "ja"] as const).map(dashLang)).toEqual(["de", "en", "en", "en"]);
  });
});
