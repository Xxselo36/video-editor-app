/**
 * Emoji and symbols no caption font has are left out of the drawn text —
 * the same in the editor preview and the render worker (UT4), never tofu
 * or a system emoji only one side has. So are control characters, which
 * nobody sees: one that came along with pasted text stopped every export.
 */
import { beforeAll, describe, expect, it } from "vitest";
import { ensureFonts, stripUndrawable, type FontLoader } from "../fonts";
import { buildPages } from "../layout";
import { LAUNCH_PRESETS, resolveStyle } from "../presets";
import type { CaptionStyle } from "../types";
import { loadRealFonts, timed } from "./helpers";

const style = resolveStyle("power", {}, { W: 1080, H: 1920 }) as CaptionStyle;
const F = style.font.id;
const noop: FontLoader = { async load() {} };

beforeAll(() => {
  loadRealFonts();
});

describe("stripUndrawable", () => {
  it.each([
    ["fire🔥", "fire", 1],
    ["👍🏽", "", 2], // with its skin tone
    ["👨‍👩‍👧", "", 5], // ZWJ family
    ["1️⃣", "1", 2], // keycap: the digit stays
    ["🇩🇪", "", 2],
    ["ok❤️", "ok", 2],
    ["x", "x", 1], // private use
    ["plain", "plain", 0],
    ["100%", "100%", 0],
    ["©2026", "©2026", 0], // a symbol the font has stays
    ["€5", "€5", 0],
  ])("%s → %s", (input, text, removed) => {
    expect(stripUndrawable(input, F, "en")).toEqual({ text, removed });
  });

  it("reads control characters as an old Windows file meant them, and drops the others", () => {
    for (const [input, text] of [
      ["it\x92s", "it’s"],
      ["\x93Ja\x94, \x91so\x92", "“Ja”, ‘so’"],
      ["\x95 a\x96b \x97 c", "• a–b — c"],
      ["das\x85", "das"],
      ["\0a\x07b\x1b\x7fc\x80\x9f", "abc"],
      ["\x92\u{1f525}s", "’s"],
      ["\x85", ""],
      ["a\tb\nc", "a\tb\nc"], // white space stays what it is
    ]) {
      expect(stripUndrawable(input, F, "en").text, text).toBe(text);
    }
  });

  it("keeps the ZWJ that shapes Indic text", () => {
    const hi = "क्‍ष";
    expect(stripUndrawable(hi, "poppins-800", "hi")).toEqual({ text: hi, removed: 0 });
  });

  it("never strips letters, even without a font (a font problem, reported)", () => {
    expect(stripUndrawable("成果", F, "ja").text).toBe("成果");
  });
});

describe("layout and font status leave them out", () => {
  it("pages hold the words without emoji; an emoji-only word is gone", () => {
    const words = timed("Big 🔥 news 🎉🎉 today👍");
    const pages = buildPages(words, style, { W: 1080, H: 1920, lang: "en" });
    const texts = pages.flatMap((p) => p.words.map((w) => w.source));
    expect(texts).toEqual(["Big", "news", "today"]);
    expect(pages.every((p) => p.words.every((w) => !w.approximate))).toBe(true);
  });

  it("no control character stops an export, in any style", async () => {
    const all = Array.from({ length: 0xa0 }, (_, cp) => cp).filter((cp) => /\p{Cc}/u.test(String.fromCodePoint(cp)));
    expect(all).toHaveLength(65);
    const text = [...all.map((cp) => `a${String.fromCodePoint(cp)}b`), "\x85", "das"];
    for (const id of LAUNCH_PRESETS) {
      const it = resolveStyle(id, {}, { W: 1080, H: 1920 }, { docVersion: 3 }) as CaptionStyle;
      const st = await ensureFonts(it, { lang: "de", text, loader: noop });
      expect([st.ok, st.uncovered, st.missing], id).toEqual([true, [], []]);
      const pages = (text: string) => buildPages(timed(text), it, { W: 1080, H: 1920, lang: "de" });
      expect(pages("Ja it\x92s gut\x85"), id).toEqual(pages("Ja it’s gut"));
      expect(pages("Ja \x85 gut").flatMap((p) => p.words.map((w) => w.source)), id).toEqual(["Ja", "gut"]);
    }
  });

  it("ensureFonts doesn't report them as uncovered", async () => {
    const st = await ensureFonts(style, { lang: "en", text: ["Big", "🔥", "today👍"], loader: noop });
    expect(st.uncovered).toEqual([]);
    expect(st.ok).toBe(true);
  });
});
