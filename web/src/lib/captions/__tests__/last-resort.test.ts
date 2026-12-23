/**
 * The last resort: the face behind every chain (script-support.json
 * "lastFont"), so that no caption fails to export because of a character
 * the style's font hasn't got ("CO₂" did, in all 37 styles). It is loaded
 * only for a text that needs it, changes nothing about what the style's own
 * faces draw, and what even it lacks is named.
 */
import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { caseText, upperText } from "../case";
import fontsJson from "../fonts.json";
import { cssFont, ensureFonts, faceChain, lastFontReady, setScript, stripUndrawable, type FontLoader } from "../fonts";
import { buildPages, pagesMemo } from "../layout";
import { getFont, measureText, setFontTables, type Face, type FontTables } from "../metrics";
import { LAUNCH_PRESETS, resolveStyle } from "../presets";
import { hasCaptions, presetSupport, SUPPORT } from "../scripts";
import type { CaptionStyle } from "../types";
import { FONTS_DIR, loadRealFonts, timed } from "./helpers";

const W = 1080;
const H = 1920;
const style = (id: string) => resolveStyle(id, {}, { W, H }, { docVersion: 3 }) as CaptionStyle;

const loader: FontLoader = {
  async load() {},
  async bytes(face: Face) {
    return fs.readFileSync(path.join(FONTS_DIR, face.file));
  },
};

// A fresh manifest: no font's tables are in.
beforeEach(() => setFontTables({ ...(fontsJson as unknown as FontTables) }));

/** What the tester typed into captions (3.2), and one word each of what else people say. */
const SIGNS = "CO₂ ≥5 ≤3 ≈ ≠ √2 ∞ ⅓ 10⁻³ → ↑ ½ € ₿ № ′ ″ − ×";
const LETTERS = "π µm Ω 50Ω ẞ Δ Αθήνα λόγος Əliyev ɛlɔngɔ ọ̀rọ̀ Nguyễn Қазақстан";

describe("no style is stopped by a character", () => {
  it.each([...LAUNCH_PRESETS])("%s", async (id) => {
    for (const lang of ["en", "de", "ru", "hi", "ja"]) {
      const st = await ensureFonts(style(id), { lang, text: `${SIGNS} ${LETTERS}`.split(" "), loader });
      expect([st.ok, st.uncovered, st.missing], `${id} ${lang}`).toEqual([true, [], []]);
      expect(st.loaded).toContain("last-resort-700:signs");
      expect(st.loaded).toContain("last-resort-700:letters");
    }
  });
});

describe("it is loaded only for a text that needs it", () => {
  it("an ordinary caption downloads nothing of it, not even its tables", async () => {
    const st = await ensureFonts(style("power"), { lang: "de", text: "Größe: 10 % für 5 € – „fertig“ → 2 × 3 m² 🔥", loader });
    expect(st.loaded).toEqual(["montserrat-900:latin"]);
    expect(lastFontReady()).toBe(false);
    expect(faceChain("montserrat-900", "de", "latin").some((f) => f.fontId === SUPPORT.lastFont)).toBe(false);
  });

  it("a sign its small file, a letter the other one", async () => {
    const sign = await ensureFonts(style("power"), { lang: "de", text: ["CO₂", "Ausstoß"], loader });
    expect(sign.loaded).toEqual(["last-resort-700:signs", "montserrat-900:latin"]);
    const letter = await ensureFonts(style("power"), { lang: "de", text: ["50", "Ω"], loader });
    expect(letter.loaded).toEqual(["last-resort-700:letters", "montserrat-900:latin"]);
  });

  it("tables that don't load are reported, and the next call asks again", async () => {
    const { FACE_METRICS } = await import("../face-metrics/index");
    const original = FACE_METRICS[SUPPORT.lastFont];
    FACE_METRICS[SUPPORT.lastFont] = () => Promise.reject(new Error("network"));
    try {
      const st = await ensureFonts(style("power"), { lang: "de", text: "CO₂", loader });
      expect([st.ok, st.failed]).toEqual([false, [{ face: "metrics:last-resort-700", error: "network" }]]);
      // the preview keeps drawing meanwhile: the layout has an estimate for ₂
      const [page] = buildPages(timed("Ωmega CO₂"), style("power"), { W, H, lang: "de" });
      expect(page.words.map((w) => [w.text, w.approximate])).toEqual([["ΩMEGA", true], ["CO₂", true]]);
    } finally {
      FACE_METRICS[SUPPORT.lastFont] = original;
    }
    expect((await ensureFonts(style("power"), { lang: "de", text: "CO₂", loader })).ok).toBe(true);
  });
});

describe("a word is never set in two typefaces", () => {
  beforeEach(() => void loadRealFonts());
  const last = () => faceChain("bangers-400", "en", "wide").filter((f) => f.fontId === SUPPORT.lastFont);

  it("a letter the style lacks takes its whole word along, a sign only itself", () => {
    expect(setScript("Əliyev", "bangers-400", "en")).toBe("wide");
    expect(setScript("50Ω", "bangers-400", "en")).toBe("wide");
    expect(setScript("Nguyễn", "poppins-800", "en")).toBe("wide"); // Poppins has no Vietnamese
    expect(setScript("Nguyễn", "montserrat-900", "en")).toBe("latin"); // Montserrat has
    expect(setScript("CO₂", "bangers-400", "en")).toBe("latin");
    expect(setScript("Nobody", "bangers-400", "en")).toBe("latin");
    expect(setScript("Привет", "bangers-400", "en")).toBe("cyrillic");
    // a "font" highlight: any word may be spoken, so both faces need the letters (Oswald has ơ, the serif hasn't)
    expect(setScript("cơm", "oswald-700", "en")).toBe("latin");
    expect(setScript("cơm", "oswald-700", "en", "instrument-serif-400i")).toBe("wide");

    const pages = buildPages(timed("Mister Əliyev misst CO₂"), style("clipper"), { W, H, lang: "de" });
    const words = pages.flatMap((p) => p.words);
    expect(words.map((w) => w.script)).toEqual(["latin", "wide", "latin", "latin"]);
    expect(words.some((w) => w.approximate)).toBe(false);
    // measured in the faces it is drawn with
    expect(words[1].em).toBeCloseTo(measureText(words[1].text, last()).em, 9);
    const own = faceChain("bangers-400", "de", "latin").filter((f) => f.fontId === "bangers-400");
    expect(words[3].em).toBeCloseTo(measureText("CO", own).em + measureText("₂", last()).em, 9);
    expect(cssFont(faceChain("bangers-400", "de", "wide"), 80)).toMatch(/^80px "cc-last-resort-700-letters", "cc-bangers-400-latin"/);
  });

  it("a language whose alphabet no style has is set in it throughout", () => {
    for (const [lang, text] of [["el", "Καλημέρα κόσμε, 5 € hello"], ["az", "Salam dünya, mən gəlirəm"], ["kk", "Сәлем әлем да"]]) {
      const words = buildPages(timed(text), style("power"), { W, H, lang }).flatMap((p) => p.words);
      expect(new Set(words.map((w) => w.script)), lang).toEqual(new Set(["wide"]));
    }
  });

  it("combining marks take no room of their own", () => {
    const [face] = last();
    expect(face.subset).toBe("letters");
    expect(measureText("ọ̀", [face]).em).toBe(measureText("ọ", [face]).em);
    expect(getFont(SUPPORT.lastFont)!.advance(0x0323)).toBe(0);
  });
});

describe("what the style's own faces draw stays as it was", () => {
  it("every character they have comes before the last resort in the chain", () => {
    loadRealFonts();
    for (const id of LAUNCH_PRESETS) {
      for (const script of ["latin", "cyrillic", "devanagari", "cjk"] as const) {
        const keys = faceChain(style(id).font.id, "en", script).map((f) => f.fontId === SUPPORT.lastFont);
        expect(keys.indexOf(true), `${id} ${script}`).toBe(keys.length - 2);
      }
    }
  });

  it("an emoji or a dingbat the style lacks is still left out", async () => {
    loadRealFonts();
    // the last resort's font has ✓ and ★, a caption exported without them keeps its look
    for (const text of ["Fertig ✓", "★ Tipp", "Hot 🔥", "Achtung‼"]) {
      const { text: left } = stripUndrawable(text, "bangers-400", "de");
      expect(left).toBe(text.replace(/[✓★🔥‼]/gu, ""));
      const st = await ensureFonts(style("clipper"), { lang: "de", text, loader });
      expect(st.loaded).toEqual(["bangers-400:latin"]);
    }
  });
});

describe("what no font has is named", () => {
  it("by text and character, as it is written", async () => {
    const text = ["Das", "heißt", "«שלום»", "auf", "Deutsch", "東京", "กข"];
    for (const id of ["power", "clipper", "serifmix"]) {
      const st = await ensureFonts(style(id), { lang: "de", text, loader });
      expect(st.missing, id).toEqual([
        { index: 2, chars: ["ש", "ל", "ו", "ם"] },
        { index: 5, chars: ["東", "京"] },
        { index: 6, chars: ["ก", "ข"] },
      ]);
      expect(st.ok).toBe(true);
    }
    // a style in capitals draws the Georgian letter's capital; the person typed the small one
    const ka = await ensureFonts(style("power"), { lang: "de", text: ["თბილისი"], loader });
    expect(ka.missing).toEqual([{ index: 0, chars: ["თ", "ბ", "ი", "ლ", "ს"] }]);
  });

  it("not the characters the job's own CJK font will have", async () => {
    const st = await ensureFonts(style("power"), { lang: "ja", text: ["東京で", "שלום"], loader });
    expect(st.missing).toEqual([{ index: 1, chars: ["ש", "ל", "ו", "ם"] }]);
    expect(st.deferred).toEqual(["noto-sans-jp-800"]);
  });
});

describe("the preview's kept pages", () => {
  it("are measured anew once the last resort is in", async () => {
    const words = timed("CO₂ zuerst");
    const power = style("power");
    await ensureFonts(power, { lang: "de", text: "ohne", loader });
    const memo = pagesMemo();
    const before = buildPages(words, power, { W, H, lang: "de" }, memo);
    expect(before[0].words[0].approximate).toBe(true);
    await ensureFonts(power, { lang: "de", text: words.map((w) => w.text), loader });
    const after = buildPages(words, power, { W, H, lang: "de" }, memo);
    expect(after[0].words[0].approximate).toBeUndefined();
    expect(after).toEqual(buildPages(words, power, { W, H, lang: "de" }));
  });
});

describe("capitals", () => {
  it("keep the micro sign: 5 µm is not 5 MM", () => {
    for (const mu of ["\u00b5", "\u03bc"]) {
      expect(upperText(`5 ${mu}m`, "de")).toBe(`5 ${mu}M`);
      expect(caseText(`${mu}`, "upper", "en")).toBe(mu);
    }
    // the letter of a Greek word is a letter like any other
    expect(upperText("μέλι", "el")).toBe("ΜΕΛΙ");
    expect(upperText("Straße i", "tr")).toBe("STRASSE İ");
  });
});

describe("every offered language", () => {
  // Its months and weekdays, and words with the letters an alphabet is known for.
  const KNOWN: Record<string, string> = {
    az: "Azərbaycan gələcək Əli", ba: "Башҡортостан ҙур һүҙ", el: "Ελλάδα ΐ ΰ ώς Ἀθῆναι", ha: "ɓarna ɗaya ƙasa ʼya", kk: "Қазақстан әрі өңір ұйқы һәм",
    ln: "ɛlɔngɔ́ mokɔlɔ", mn: "Өнөөдөр үйлдвэр", tg: "Тоҷикистон ғӯза ҳавои қӯрғон", tt: "Татарстан җыр һәм көн", yo: "ọjọ́ Ẹ̀kọ́ ṣe gbogbo",
    la: "Mārtiī ērudītiō sōlis", ht: "Jodi a mèsi pòt", mt: "Għawdex ħobż ċar ġenn", mi: "Māori kōrero", tk: "ýyl ňäçe žurnal", uz: "oʻzbek gʻalaba", sr: "ђак љубав њива ћирилица џеп", uk: "ґанок їжак єдність",
  };
  const words = (lang: string) => {
    const has = Intl.DateTimeFormat.supportedLocalesOf(lang).length > 0;
    const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(lang, { ...o, timeZone: "UTC" });
    const names = has
      ? Array.from({ length: 12 }, (_, m) => f({ month: "long" }).format(Date.UTC(2026, m, 5)) + " " + f({ weekday: "long" }).format(Date.UTC(2026, 0, 5 + m)))
      : [];
    return `${KNOWN[lang] ?? ""} ${names.join(" ")}`.trim();
  };

  it.each(Object.keys(SUPPORT.languages))("%s: its captions can be drawn, or it has none", async (lang) => {
    const offered = LAUNCH_PRESETS.filter((id) => presetSupport(id, lang, 3).level !== "unavailable");
    if (!hasCaptions(lang)) {
      expect(offered).toEqual([]);
      return;
    }
    expect(offered.length).toBeGreaterThanOrEqual(8);
    const text = words(lang).split(/\s+/).filter(Boolean);
    expect(text.length).toBeGreaterThan(1);
    for (const id of offered) {
      const st = await ensureFonts(style(id), { lang, text, loader });
      expect([st.ok, st.missing], `${id} ${lang}`).toEqual([true, []]);
    }
  });
});
