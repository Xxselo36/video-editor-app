/**
 * Metric tables per font (face-metrics/<id>.json): ensureFonts loads the
 * tables of every font a style's face chains can reach before anything is
 * laid out, layout never runs with a font of the chain missing, and the
 * pages come out exactly as with every table loaded at once.
 */
import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { FACE_METRICS } from "../face-metrics/index";
import fontsJson from "../fonts.json";
import { chainFontIds, ensureFonts, faceChain, type FontLoader } from "../fonts";
import { buildPages, layoutJSON, layoutPage } from "../layout";
import { getFont, hasFontMetrics, loadFontMetrics, setFontTables, type Face, type FontTables } from "../metrics";
import { LAUNCH_PRESETS, resolveStyle } from "../presets";
import samplesJson from "../samples.json";
import { FONT_SCRIPTS, SUPPORT, presetSupport } from "../scripts";
import type { CaptionStyle } from "../types";
import { AUDIT_WORDS, FONTS_DIR, loadRealFonts, timed } from "./helpers";

const W = 540;
const H = 960;
const SAMPLES = samplesJson.samples as Record<string, string>;
const MANIFEST = fontsJson as unknown as FontTables;

/** A fresh copy of the manifest: no font's tables are registered yet. */
function manifestOnly(): FontTables {
  const copy = { ...MANIFEST };
  setFontTables(copy);
  return copy;
}

const loader: FontLoader = {
  async load() {},
  async bytes(face: Face) {
    return fs.readFileSync(path.join(FONTS_DIR, face.file));
  },
};

const style = (id: string) => resolveStyle(id, {}, { W, H }) as CaptionStyle;
const wordsOf = (lang: string) => (lang === "en" ? AUDIT_WORDS : timed(SAMPLES[lang]));

function pagesJSON(s: CaptionStyle, lang: string) {
  const pages = buildPages(wordsOf(lang), s, { W, H, lang });
  return pages.map((p) => layoutJSON(p, layoutPage(p, s, { W, H, lang })));
}

describe("the manifest", () => {
  it("lists a metric file for every font, and the import map has every one of them", () => {
    for (const [id, f] of Object.entries(MANIFEST.fonts)) {
      expect(f.metrics, id).toBe(`${id}.json`);
      expect(f.advances, id).toBeUndefined();
      expect(f.kerning, id).toBeUndefined();
      expect(typeof FACE_METRICS[id], id).toBe("function");
    }
    expect(Object.keys(FACE_METRICS).sort()).toEqual(Object.keys(MANIFEST.fonts).sort());
  });
});

describe("chainFontIds", () => {
  it("names the font and the fallback of each script it lacks", () => {
    manifestOnly();
    expect(chainFontIds("montserrat-900")).toEqual(["montserrat-900", "poppins-800"]);
    expect(chainFontIds("poppins-800")).toEqual(["poppins-800", "montserrat-800"]);
    expect(chainFontIds("inter-display-700")).toEqual(["inter-display-700", "poppins-800"]);
    expect(chainFontIds("luckiest-guy-400")).toEqual(["luckiest-guy-400", "inter-display-700", "poppins-800"]);
  });

  it("covers every font a face chain of any launch preset reaches, in every script and language", () => {
    loadRealFonts();
    for (const id of LAUNCH_PRESETS) {
      const font = style(id).font.id;
      const ids = chainFontIds(font);
      for (const lang of ["en", "ru", "hi", "ja"]) {
        for (const s of [...FONT_SCRIPTS, "cjk" as const]) {
          for (const f of faceChain(font, lang, s)) {
            if (SUPPORT.cjk[lang] === f.fontId) continue; // the job's CJK font: registered at runtime
            if (f.fontId === SUPPORT.lastFont) continue; // comes with the first text that needs it
            expect(ids, `${id} ${lang} ${s}`).toContain(f.fontId);
          }
        }
      }
    }
  });
});

describe("layout never runs without the tables", () => {
  it("faceChain throws while a font of the chain has no tables, and works once they're loaded", async () => {
    manifestOnly();
    expect(() => faceChain("montserrat-900", "en", "latin")).toThrow(/metric tables of caption font "montserrat-900"/);
    await loadFontMetrics(["montserrat-900"]);
    // the Devanagari fallback (Poppins) is in the chain too: still not usable
    expect(() => faceChain("montserrat-900", "en", "latin")).toThrow(/"poppins-800"/);
    await loadFontMetrics(chainFontIds("montserrat-900"));
    const keys = faceChain("montserrat-900", "en", "latin").map((f) => f.key);
    expect(hasFontMetrics("bangers-400")).toBe(false);
    loadRealFonts();
    // every font's tables in: the same, and the last resort behind them
    expect(faceChain("montserrat-900", "en", "latin").map((f) => f.key)).toEqual([
      ...keys,
      "last-resort-700:signs",
      "last-resort-700:letters",
    ]);
  });

  it("ensureFonts loads exactly the chain's tables", async () => {
    manifestOnly();
    const status = await ensureFonts(style("karaoke"), { lang: "en", text: "Hallo Welt", loader });
    expect(status.ok).toBe(true);
    const loaded = Object.keys(MANIFEST.fonts).filter(hasFontMetrics).sort();
    expect(loaded).toEqual(["montserrat-800", "poppins-800"]);
  });
});

describe("a failed table load", () => {
  const original = FACE_METRICS["anton-400"];
  afterEach(() => {
    FACE_METRICS["anton-400"] = original;
  });

  it("is reported as metrics:<font> before any layout, and a later call loads it", async () => {
    manifestOnly();
    let calls = 0;
    FACE_METRICS["anton-400"] = () => {
      calls++;
      return calls === 1 ? Promise.reject(new Error("network")) : original();
    };
    const punch = style("punch");
    const first = await ensureFonts(punch, { lang: "en", text: "Nobody waits", loader });
    expect(first.ok).toBe(false);
    expect(first.failed).toEqual([{ face: "metrics:anton-400", error: "network" }]);
    expect(first.loaded).toEqual([]);
    expect(hasFontMetrics("anton-400")).toBe(false);
    const second = await ensureFonts(punch, { lang: "en", text: "Nobody waits", loader });
    expect(second.ok).toBe(true);
    expect(second.loaded).toEqual(["anton-400:latin"]);
    expect(calls).toBe(2);
    expect(getFont("anton-400")!.advance(0x41)).toBeGreaterThan(0);
  });
});

describe("pages laid out with tables loaded per font", () => {
  it("are identical to the ones with every table loaded (every launch preset, en de ru hi)", async () => {
    const cells: [string, string][] = [];
    for (const id of LAUNCH_PRESETS) {
      for (const lang of ["en", "de", "ru", "hi"]) {
        if (presetSupport(id, lang).level !== "unavailable") cells.push([id, lang]);
      }
    }
    const perFont: string[] = [];
    for (const [id, lang] of cells) {
      manifestOnly();
      const s = style(id);
      const status = await ensureFonts(s, { lang, text: wordsOf(lang).map((w) => w.text), loader });
      expect(status.ok, `${id} ${lang}`).toBe(true);
      perFont.push(JSON.stringify(pagesJSON(s, lang)));
    }
    loadRealFonts();
    const all = cells.map(([id, lang]) => JSON.stringify(pagesJSON(style(id), lang)));
    expect(perFont).toEqual(all);
  });
});
