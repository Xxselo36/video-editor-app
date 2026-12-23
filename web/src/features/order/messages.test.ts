import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { checkDicts, checkGlossary, parseGlossary, unusedKeys } from "../../../scripts/i18n-check.mjs";
import { BLOCKED } from "@/lib/selling/types";
import { de, en, SAY } from "./messages";

const at = (path: string) => fileURLToPath(new URL(path, import.meta.url));
/** Who says these words: this folder and the two components of the billing
 *  one that share them. */
const sources = [
  ...readdirSync(at("."))
    .filter((f) => /\.tsx?$/.test(f) && !/\.test\.|^messages\.ts$/.test(f))
    .map((f) => at(f)),
  at("../../components/billing/OrderCard.tsx"),
  at("../../components/billing/PlanPicker.tsx"),
].map((f) => readFileSync(f, "utf8"));

describe("the words around an order", () => {
  it("are the same messages in both languages, with the same placeholders, in the same order", () => {
    expect(checkDicts({ en, de })).toEqual([]);
    expect(Object.keys(de)).toEqual(Object.keys(en));
  });

  it("use the glossary's words, as the app does", () => {
    const glossary = parseGlossary(readFileSync(at("../../../../docs/i18n-glossary.md"), "utf8"));
    expect(checkGlossary({ en, de }, glossary)).toEqual([]);
  });

  it("are all used, and there is a sentence for every reason a change can be refused with", () => {
    // Found by the reason's name, and by the notice's.
    const byName = /^blocked\.|^(changed|late)\.(title|text)$/;
    expect(unusedKeys(Object.keys(en).filter((k) => !byName.test(k)), sources)).toEqual([]);
    const reasons = Object.keys(en).filter((k) => /^blocked\.(?!title|closed)/.test(k));
    expect(reasons).toEqual(BLOCKED.map((reason) => `blocked.${reason}`));
  });

  it("name no address and no amount of their own", () => {
    for (const text of [...Object.values(en), ...Object.values(de)]) expect(text).not.toMatch(/@|€|\d/);
  });
});

it("a message takes its values as they are", () => {
  expect(SAY.de("done.title", { plan: "Pro" })).toBe("Dein Tarif Pro läuft");
  expect(SAY.en("closed.button")).toBe("To the prices");
  expect(SAY.en("over.text", { plan: "$& {plan}" })).toContain("your $& {plan} plan");
});
