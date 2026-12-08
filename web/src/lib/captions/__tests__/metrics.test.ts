/**
 * The metric tables reproduce what a shaper computes: widths from
 * fonts.json equal HarfBuzz (same font files as the browser) for words
 * without ligatures, in every shipped face; Devanagari is shaped.
 */
import fs from "node:fs";
import path from "node:path";
import * as hb from "harfbuzzjs";
import { beforeAll, describe, expect, it } from "vitest";
import { faceChain } from "../fonts";
import { getFont, inkClass, inkOf, measureText, registerFont, type Face, type FontJson } from "../metrics";
import { hasShapingFont, loadShaper, registerShapingFont, shapeExtents } from "../shape-hb";
import vectors from "./ink-class-vectors.json";
import { FONTS_DIR, loadRealFonts } from "./helpers";

const NO_LIGATURES = ["liga", "clig", "calt", "dlig", "rlig"].map((f) => new hb.Feature(f, 0));
const hbFonts = new Map<string, InstanceType<typeof hb.Font>>();

function hbWidth(face: Face, text: string, features = NO_LIGATURES): number {
  let font = hbFonts.get(face.key);
  if (!font) {
    const bytes = fs.readFileSync(path.join(FONTS_DIR, face.file));
    // woff2 is not readable by HarfBuzz: use the source TTF for those faces
    const data = face.format === "woff2" ? fs.readFileSync(path.join(FONTS_DIR, "../../../../assets/caption-fonts", ttfOf(face))) : bytes;
    font = new hb.Font(new hb.Face(new hb.Blob(new Uint8Array(data))));
    hbFonts.set(face.key, font);
  }
  const buf = new hb.Buffer();
  buf.addText(text);
  buf.guessSegmentProperties();
  hb.shape(font, buf, features);
  return buf.getGlyphPositions().reduce((s, p) => s + p.xAdvance, 0);
}

let ttfNames: Record<string, string> = {};
const ttfOf = (face: Face) => ttfNames[face.fontId];

beforeAll(() => {
  const tables = loadRealFonts();
  ttfNames = Object.fromEntries(Object.entries(tables.fonts).map(([id, f]) => [id, f.ttf!]));
});

const LATIN = ["Nobody", "WAITS", "Tomorrow", "AVATAR", "Yesterday", "PRÄSIDENT", "Straße", "façon", "Gdańsk", "ZAŻÓŁĆ", "İSTANBUL", "Ağaç", "10%", "$5,000", "“quotes”", "it's", "L'année"];
const CYRILLIC = ["Привет,", "дела?", "ТЕЛЕВИЗОР", "съешь", "ещё", "«Да»", "Юля:"];

describe("metric tables vs HarfBuzz (kerning, no ligatures)", () => {
  const tables = () => Object.keys(loadRealFonts().fonts);

  it.each(["latin", "cyrillic"] as const)("%s faces", (subset) => {
    let checked = 0;
    for (const id of tables()) {
      const face = getFont(id)!.face(subset);
      // a shaped face (Pacifico) is laid out with HarfBuzz widths: "shaped faces" below
      if (!face || face.shaped) continue;
      for (const word of subset === "latin" ? LATIN : CYRILLIC) {
        if (![...word].every((c) => face.cps.has(c.codePointAt(0)!))) continue;
        const ours = measureText(word, [face]);
        expect(ours.approximate).toBe(false);
        expect(Math.round(ours.em * face.metrics.upm), `${id} ${word}`).toBe(hbWidth(face, word));
        checked++;
      }
    }
    expect(checked).toBeGreaterThan(subset === "latin" ? 120 : 30);
  });

  it("kerning is applied (AV is narrower than A + V)", () => {
    const face = getFont("montserrat-900")!.face("latin")!;
    const av = measureText("AV", [face]).em;
    const a = measureText("A", [face]).em;
    const v = measureText("V", [face]).em;
    expect(av).toBeLessThan(a + v);
  });

  it("a word is measured in the face of its script, punctuation included", () => {
    // "дела?" in Montserrat: the cyrillic face (which carries "?") comes first,
    // so the а–? pair is kerned like in the full font
    const chain = faceChain("montserrat-900", "ru", "cyrillic");
    expect(chain[0].key).toBe("montserrat-900:cyrillic");
    const ours = measureText("дела?", chain);
    expect(Math.round(ours.em * 1000)).toBe(hbWidth(chain[0], "дела?"));
  });

  it("falls back per character and flags what no face covers", () => {
    const chain = faceChain("bangers-400", "de", "latin");
    const m = measureText("Hi 😀", chain);
    expect(m.approximate).toBe(true);
    const plain = measureText("Hi", chain);
    expect(plain.approximate).toBe(false);
  });
});

describe("Devanagari shaping (harfbuzzjs)", () => {
  beforeAll(async () => {
    await loadShaper();
    const face = getFont("poppins-800")!.face("devanagari")!;
    if (!hasShapingFont(face.key)) registerShapingFont(face.key, fs.readFileSync(path.join(FONTS_DIR, face.file)));
  });

  it("widths come from the shaper, equal to shaping the full font", () => {
    const face = getFont("poppins-800")!.face("devanagari")!;
    for (const word of ["नमस्ते", "क्षत्रिय", "हिन्दी", "प्रधानमंत्री", "श्री", "दुनिया,", "१२३"]) {
      const ours = measureText(word, [face]);
      expect(ours.approximate, word).toBe(false);
      const full = fs.readFileSync(path.join(FONTS_DIR, "../../../../assets/caption-fonts/Poppins-ExtraBold.ttf"));
      const font = new hb.Font(new hb.Face(new hb.Blob(new Uint8Array(full))));
      const buf = new hb.Buffer();
      buf.addText(word);
      buf.guessSegmentProperties();
      hb.shape(font, buf);
      const expected = buf.getGlyphPositions().reduce((s, p) => s + p.xAdvance, 0);
      expect(Math.round(ours.em * face.metrics.upm), word).toBe(expected);
    }
  });

  it("shaping differs from summing advances for conjuncts", () => {
    const face = getFont("poppins-800")!.face("devanagari")!;
    const shaped = measureText("क्षत्रिय", [face]).em;
    const summed = [..."क्षत्रिय"].reduce((s, c) => s + (face.metrics.advance(c.codePointAt(0)!) ?? 0), 0) / face.metrics.upm;
    expect(Math.abs(shaped - summed)).toBeGreaterThan(0.05);
  });
});

describe("ink tables (boxFit ink)", () => {
  beforeAll(async () => {
    await loadShaper();
    for (const id of ["poppins-800", "baloo-2-800"]) {
      const face = getFont(id)!.face("devanagari")!;
      if (!hasShapingFont(face.key)) registerShapingFont(face.key, fs.readFileSync(path.join(FONTS_DIR, face.file)));
    }
  });

  it("classes letters like the font build (shared vectors)", () => {
    for (const [ch, k] of Object.entries(vectors.classes)) expect(inkClass(ch), ch).toBe(k);
  });

  it("every font has its table; marks above and below reach further than plain letters", () => {
    for (const id of Object.keys(loadRealFonts().fonts)) {
      const m = getFont(id)!;
      const u0 = m.ink.get("U0")!;
      expect(u0, id).toBeDefined();
      expect(u0[0], id).toBeCloseTo(m.capHeight / m.upm, 1);
      expect(m.ink.get("U1")![0], id).toBeGreaterThan(u0[0]);
      expect(m.ink.get("U0b")![1], id).toBeGreaterThan(u0[1] + 0.05); // Ç, Ą: a mark below
    }
  });

  it("measures a word's ink by its letters", () => {
    const chain = faceChain("montserrat-800", "de", "latin");
    const plain = inkOf("ARGER", chain)!;
    const umlaut = inkOf("ÄRGER", chain)!;
    expect(umlaut[0]).toBeGreaterThan(plain[0] + 0.1);
    expect(inkOf("Ąg", chain)![1]).toBeGreaterThan(plain[1] + 0.1);
    expect(inkOf("100 %", chain)).toBeNull(); // digits and punctuation: the cap band covers them
    // a letter beyond its class is counted with its own extent
    const m = getFont("montserrat-800")!;
    const aring = m.inkX.get("Å".codePointAt(0)!);
    if (aring) expect(inkOf("Å", chain)![0]).toBe(aring[0]);
    const ru = inkOf("Щука", faceChain("montserrat-800", "ru", "cyrillic"))!;
    expect(ru[1]).toBeGreaterThan(0.1); // Щ's tail
  });

  it("asks HarfBuzz for Devanagari: a matra above reaches higher than the bare letter", () => {
    const chain = faceChain("poppins-800", "hi", "devanagari");
    const bare = inkOf("क", chain)!;
    const ki = inkOf("कि", chain)!;
    expect(ki[0]).toBeGreaterThan(bare[0]);
    const face = chain[0];
    const e = shapeExtents(face.key, "कि")!;
    expect(ki[0]).toBeCloseTo(e[0] / face.metrics.upm, 9);
    expect(inkOf("कु", chain)![1]).toBeGreaterThan(bare[1]); // u-matra below
  });

  it("uses a CJK job font's ink.cjk, else the em box", () => {
    const base = getFont("poppins-800")!;
    const json = (ink?: FontJson["ink"]): FontJson => ({
      name: "test cjk",
      weight: 800,
      italic: false,
      unitsPerEm: 1000,
      ascender: 1160,
      descender: -288,
      capHeight: 733,
      xHeight: 543,
      subsets: { job: { family: "cc-test-cjk", file: "x.woff2", bytes: 1, sha256: "", unicodeRange: "U+65E5,U+672C" } },
      advances: [[0x65e5, 1000], [0x672c, 1000]],
      kerning: { left: [], right: [], nRight: 0, values: [] },
      ...(ink ? { ink } : {}),
    });
    const withInk = registerFont("test-cjk-ink", json({ cjk: [0.86, 0.095] }));
    expect(inkOf("日本", withInk.faces)).toEqual([0.86, 0.095]);
    const without = registerFont("test-cjk-plain", json());
    expect(inkOf("日本", without.faces)).toEqual([0.88, 0.12]);
    expect(base.ink.get("cjk")).toBeUndefined();
  });
});

describe("shaped faces: laid out with HarfBuzz widths (Script's Pacifico)", () => {
  // words whose drawn width the tables miss by up to 12 % (calt word-final forms, liga)
  const WORDS = ["così?", "où,", "il", "el", "Nobody", "office", "fifty", "Привет,", "ещё"];

  it("only Pacifico is shaped, every one of its faces served as TrueType", () => {
    const shaped = Object.keys(loadRealFonts().fonts).filter((id) => getFont(id)!.faces.some((f) => f.shaped));
    expect(shaped).toEqual(["pacifico-400"]);
    for (const f of getFont("pacifico-400")!.faces) expect([f.shaped, f.format, f.file.endsWith(".ttf")], f.key).toEqual([true, "truetype", true]);
  });

  it("without the shaper the tables give an estimate, flagged approximate", () => {
    const face = getFont("pacifico-400")!.face("latin")!;
    expect(measureText("così?", [face]).approximate).toBe(hasShapingFont(face.key) ? false : true);
  });

  it("with it, widths are HarfBuzz's on the served file with its default features (calt, liga)", async () => {
    await loadShaper();
    let differs = 0;
    for (const subset of ["latin", "cyrillic"]) {
      const face = getFont("pacifico-400")!.face(subset)!;
      if (!hasShapingFont(face.key)) registerShapingFont(face.key, fs.readFileSync(path.join(FONTS_DIR, face.file)));
      for (const word of WORDS) {
        if (![...word].every((c) => face.cps.has(c.codePointAt(0)!))) continue;
        const ours = measureText(word, [face]);
        expect(ours.approximate, word).toBe(false);
        expect(Math.round(ours.em * face.metrics.upm), word).toBe(hbWidth(face, word, []));
        const table = [...word].reduce((a, ch, i, all) => a + face.metrics.advance(ch.codePointAt(0)!)! + (i ? face.metrics.kern(all[i - 1].codePointAt(0)!, ch.codePointAt(0)!) : 0), 0);
        if (Math.abs(table - ours.em * face.metrics.upm) > 0.01 * table) differs++;
      }
    }
    // the reason for shaping: "così?", "où,", "il", "el" are drawn more than 1 % off the tables' widths
    expect(differs).toBeGreaterThanOrEqual(4);
  });
});
