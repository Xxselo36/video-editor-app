// The words our captions can't show, as the editor and the Vorschau name them (missing).
import { beforeAll, describe, expect, it } from "vitest";
import { LANGS, loadLang, translate, type Lang, type TFn } from "@/i18n";
import { missingText, missingWords, NOTHING_MISSING, sameMissing, type MissingWord } from "./missing";

const UI = Object.keys(LANGS) as Lang[];
const tDe: TFn = (key, vars) => translate("de", key, vars);
const word = (text: string, chars: string): MissingWord => ({ id: "w1", text, chars: [...chars] });

beforeAll(async () => {
  for (const l of UI) expect(await loadLang(l)).toBe(true);
});

describe("missingWords", () => {
  const words = [
    { id: "a", text: "Er" },
    { id: "b", text: "sagt" },
    { id: "c", text: "שלום" },
  ];

  it("the words behind the fonts' answer, by id", () => {
    expect(missingWords(words, [{ index: 2, chars: ["ש", "ל"] }])).toEqual([{ id: "c", text: "שלום", chars: ["ש", "ל"] }]);
  });

  it("nothing missing is always the same nothing: a caption without a gap re-renders no editor", () => {
    expect(missingWords(words, [])).toBe(NOTHING_MISSING);
    expect(sameMissing(NOTHING_MISSING, [])).toBe(true);
  });

  it("looked at again after an edit elsewhere: the same words, nothing new to tell", () => {
    const a = missingWords(words, [{ index: 2, chars: ["ש"] }]);
    const b = missingWords([...words], [{ index: 2, chars: ["ש"] }]);
    expect(a).not.toBe(b);
    expect(sameMissing(a, b)).toBe(true);
    // the word was changed, or another one came first
    expect(sameMissing(a, [{ ...a[0], text: "שלומ" }])).toBe(false);
    expect(sameMissing(a, [...a, word("ก", "ก")])).toBe(false);
  });
});

describe("missingText", () => {
  it("a word none of whose letters can be shown: the word", () => {
    expect(missingText(word("שלום", "שלום"), tDe)).toBe("Unsere Untertitel können „\u2068שלום\u2069“ nicht zeigen.");
    // (its marks and figures aren't what is missing)
    expect(missingText(word("«שלום»,", "שלום"), tDe)).toBe("Unsere Untertitel können „\u2068«שלום»,\u2069“ nicht zeigen.");
  });

  it("one character of a word: which, and where", () => {
    expect(missingText(word("Kลffee", "ล"), tDe)).toBe("Unsere Untertitel können „\u2068ล\u2069“ in „\u2068Kลffee\u2069“ nicht zeigen.");
    // several, one by one: Hebrew letters side by side would read as a word
    expect(missingText(word("Hiאב", "אב"), tDe)).toContain("„\u2068א ב\u2069“ in „\u2068Hiאב\u2069“");
    // a sign alone has no letters: it is named as it stands
    expect(missingText(word("⏣", "⏣"), tDe)).toBe("Unsere Untertitel können „\u2068⏣\u2069“ in „\u2068⏣\u2069“ nicht zeigen.");
  });

  it("in every language with both, and nothing left to fill in", () => {
    for (const l of UI) {
      const t: TFn = (key, vars) => translate(l, key, vars);
      const whole = missingText(word("שלום", "שלום"), t);
      const part = missingText(word("Kลffee", "ล"), t);
      expect(whole, l).toContain("\u2068שלום\u2069");
      expect(part, l).toContain("\u2068ล\u2069");
      expect(part, l).toContain("\u2068Kลffee\u2069");
      expect(whole + part, l).not.toMatch(/[{}]/);
    }
  });
});
