/**
 * The spoken word in another face (highlight mode "font", catalogue v2
 * wave 3a: light to bold, italic serif to a condensed sans, caps to an
 * italic serif). Every word's slot is its own width plus at most
 * FONT_SLOT_ALLOW of a space; the spoken word is centred in its slot and
 * may overflow it by FONT_OVERFLOW of a space per side before it is
 * compressed. So the page never reflows when the spoken word changes, the
 * gaps stay even, and both faces are loaded before anything is laid out.
 * A spoken face so much wider that the word would keep less than
 * highlight.keep of its width widens the slot instead (FONT_KEEP).
 */
import fs from "node:fs";
import path from "node:path";
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { CaptionRenderer } from "../cache";
import { FONT_OVERFLOW, drawPage, pageBounds, slotBox } from "../draw";
import { drawCaptions, hitTest } from "../engine";
import { FACE_METRICS } from "../face-metrics/index";
import fontsJson from "../fonts.json";
import { cssFont, ensureFonts, faceChain, highlightFontId, registerCaptionFont, stripUndrawable, type FontLoader } from "../fonts";
import { FONT_KEEP, FONT_SLOT_ALLOW, buildPages, layoutJSON, layoutPage } from "../layout";
import { hasFontMetrics, measureText, setFontTables, type Face, type FontJson, type FontTables } from "../metrics";
import { nodeFontLoader } from "../node/fonts";
import { resolveStyle } from "../presets";
import samplesJson from "../samples.json";
import type { CaptionStyle, Ctx2D, Page, PageLayout } from "../types";
import { AUDIT_WORDS, FONTS_DIR, loadRealFonts, timed } from "./helpers";

const W = 540;
const H = 960;
const SAMPLES = samplesJson.samples as Record<string, string>;
const MANIFEST = fontsJson as unknown as FontTables;

/** The three presets that draw the spoken word in another face. */
const FIXTURES = {
  // light to bold
  lightbold: resolveStyle("lightbold", {}, { W, H }) as CaptionStyle,
  // italic serif to a condensed sans
  serifmix: resolveStyle("serifmix", {}, { W, H }) as CaptionStyle,
  // capitals on black bars, the spoken word an italic serif
  magazine: resolveStyle("magazine", {}, { W, H }) as CaptionStyle,
};
type FixtureId = keyof typeof FIXTURES;

/**
 * How much of its own width the spoken word keeps at least: the catalogue's
 * numbers (v2 §1 #5), held by the slot floor (highlight.keep, layout.ts
 * FONT_KEEP) on every Latin UI sample, Russian where the style draws it,
 * and a line of hard words (digits and percent signs, which the condensed
 * sans draws wide; guillemets; one very long word).
 */
const KEPT: Record<FixtureId, number> = { lightbold: 0.95, serifmix: 0.9, magazine: 1 };
const LATIN = ["en", "de", "es", "fr", "pt", "it", "tr", "pl", "nl", "id"];
const STRESS = "Ärger İstanbul ÜBUNG Ångström Żółć Donaudampfschifffahrtsgesellschaftskapitänsmütze 100 % — 2026: 99,9 $ «Test» geïnteresseerd. Perché";
const LANGS: Record<FixtureId, string[]> = {
  lightbold: [...LATIN, "ru", "stress"],
  serifmix: [...LATIN, "stress"],
  magazine: [...LATIN, "ru", "stress"],
};
/** The transcript language of a LANGS entry ("stress": a German transcript of the hard words). */
const langOf = (lang: string) => (lang === "stress" ? "de" : lang);
const wordsOf = (lang: string) => (lang === "en" ? AUDIT_WORDS : lang === "stress" ? timed(STRESS) : timed(SAMPLES[lang]));

/**
 * The widest gap between two words not spoken, in spaces, and the share of
 * them wider than 1 + FONT_SLOT_ALLOW: the price of the keep floor, paid
 * only next to a word whose spoken face is far wider (measured Dec 2026 on
 * LANGS: Light & Bold 1.252, 3 of 389; Serif Mix 2.61 next to French
 * "100 % —", whose Oswald digits are 1.44× as wide, 28 of 379; Magazine
 * none, its serif is narrower).
 */
const QUIET_MAX: Record<FixtureId, number> = { lightbold: 1.26, serifmix: 2.65, magazine: 1 + FONT_SLOT_ALLOW + 1e-9 };
const WIDE_SHARE: Record<FixtureId, number> = { lightbold: 0.01, serifmix: 0.08, magazine: 0 };

/** Every page of a fixture × language, each with its layout. */
function pagesOf(id: FixtureId, lang: string) {
  const s = FIXTURES[id];
  const L = langOf(lang);
  return buildPages(wordsOf(lang), s, { W, H, lang: L }).map((p) => ({ p, l: layoutPage(p, s, { W, H, lang: L }) }));
}

const nullLoader: FontLoader = {
  async load() {},
  async bytes(face: Face) {
    return fs.readFileSync(path.join(FONTS_DIR, face.file));
  },
};

/** A fresh copy of the manifest: no font's tables are registered yet. */
function manifestOnly(): void {
  setFontTables({ ...MANIFEST });
}

describe("slots and gaps (no canvas: the widths the tables give)", () => {
  beforeAll(() => {
    loadRealFonts();
  });

  it("measures every word in both faces: the slot is its own width plus at most FONT_SLOT_ALLOW of a space, or what keeps the spoken word's share", () => {
    let floored = 0;
    for (const id of Object.keys(FIXTURES) as FixtureId[]) {
      const s = FIXTURES[id];
      const keep = s.highlight.keep ?? FONT_KEEP;
      for (const lang of LANGS[id]) {
        for (const { p } of pagesOf(id, lang)) {
          for (const w of p.words) {
            const own = measureText(w.text, faceChain(s.font.id, langOf(lang), w.script)).em;
            const alt = measureText(w.text, faceChain(s.highlight.fontId!, langOf(lang), w.script)).em;
            expect([w.emOwn, w.emAlt]).toEqual([own, alt]);
            const room = Math.min(Math.max(0, alt - own), FONT_SLOT_ALLOW * w.spaceAfterEm);
            const floor = keep * alt - 2 * FONT_OVERFLOW * w.spaceAfterEm;
            expect(w.em).toBeCloseTo(Math.max(own + room, floor), 12);
            if (floor > own + room) floored++;
          }
        }
      }
    }
    // the floor is real on these words (digits in the condensed sans, long bold words), not dead code
    expect(floored).toBeGreaterThan(0);
  });

  it("the keep floor is opt-in data: highlight.keep 0.95 on Light & Bold, the default elsewhere", () => {
    expect(FONT_KEEP).toBe(0.9);
    expect(FIXTURES.lightbold.highlight.keep).toBe(0.95);
    expect(FIXTURES.serifmix.highlight.keep).toBeUndefined();
    expect(FIXTURES.magazine.highlight.keep).toBeUndefined();
    // a lower keep never narrows a slot below its own width plus the allowance
    const s = { ...FIXTURES.serifmix, highlight: { ...FIXTURES.serifmix.highlight, keep: 0 } };
    for (const w of buildPages(wordsOf("de"), s, { W, H, lang: "de" }).flatMap((p) => p.words)) {
      expect(w.em).toBeCloseTo(w.emOwn! + Math.min(Math.max(0, w.emAlt! - w.emOwn!), FONT_SLOT_ALLOW * w.spaceAfterEm), 12);
    }
  });

  it("keeps the gaps even: between words not spoken from 1 space (most at most 1 + FONT_SLOT_ALLOW), next to the spoken word ≥ 0.6, overflow ≤ FONT_OVERFLOW", () => {
    const summary: Record<string, { quiet: [number, number]; near: number; kept: number; over: number }> = {};
    for (const id of Object.keys(FIXTURES) as FixtureId[]) {
      let quietMin = Infinity;
      let quietMax = 0;
      let near = Infinity;
      let kept = Infinity;
      let over = 0;
      const quietAll: number[] = [];
      for (const lang of LANGS[id]) {
        for (const { p, l } of pagesOf(id, lang)) {
          // the gap between two words that are not spoken, per pair: the same whichever word is spoken
          const quiet = new Map<string, number>();
          for (let active = 0; active < p.words.length; active++) {
            for (const line of l.lines) {
              const ink = line.words.map((r) => ({ r, b: slotBox(r, r.k === active) }));
              for (const { r, b } of ink) {
                if (r.k !== active) continue;
                const alt = r.slot!.alt;
                kept = Math.min(kept, b.w / alt);
                over = Math.max(over, (r.x - b.x) / r.slot!.space);
              }
              for (let i = 0; i + 1 < ink.length; i++) {
                const a = ink[i];
                const b = ink[i + 1];
                const gap = (b.b.x - (a.b.x + a.b.w)) / a.r.slot!.space;
                if (a.r.k === active || b.r.k === active) {
                  near = Math.min(near, gap);
                  continue;
                }
                const key = `${a.r.k}`;
                const seen = quiet.get(key);
                if (seen === undefined) quiet.set(key, gap);
                else expect(gap, `${id} ${lang} no reflow`).toBeCloseTo(seen, 9);
                quietMin = Math.min(quietMin, gap);
                quietMax = Math.max(quietMax, gap);
                quietAll.push(gap);
              }
            }
          }
        }
      }
      summary[id] = { quiet: [quietMin, quietMax], near, kept, over };
      expect(quietMin, id).toBeGreaterThanOrEqual(1 - 1e-9);
      // only next to a word whose slot the keep floor widened is a quiet gap wider than 1 + FONT_SLOT_ALLOW
      expect(quietMax, id).toBeLessThanOrEqual(QUIET_MAX[id]);
      const wide = quietAll.filter((g) => g > 1 + FONT_SLOT_ALLOW + 1e-9).length;
      expect(wide / quietAll.length, `${id} share of widened quiet gaps`).toBeLessThanOrEqual(WIDE_SHARE[id]);
      expect(near, id).toBeGreaterThanOrEqual(1 - FONT_OVERFLOW - 1e-9);
      expect(kept, id).toBeGreaterThanOrEqual(KEPT[id] - 1e-9);
      expect(over, id).toBeLessThanOrEqual(FONT_OVERFLOW + 1e-9);
    }
    console.log("font highlight gaps", JSON.stringify(summary));
    // light to bold: nearly every word's bold face is wider by more than the allowance, so the quiet
    // gaps are nearly all the same (short words and punctuation a little less)
    expect(summary.lightbold.quiet[0]).toBeGreaterThan(1.2);
    // capitals to the italic serif: the serif is narrower, so it is never compressed nor overflows
    expect(summary.magazine.kept).toBe(1);
  });

  it("lays out the same pages whatever colour the spoken word has (the slot doesn't depend on it)", () => {
    const s = FIXTURES.lightbold;
    const coloured: CaptionStyle = { ...s, highlight: { ...s.highlight, color: "#FFE600" } };
    for (const lang of LANGS.lightbold) {
      const L = langOf(lang);
      const a = buildPages(wordsOf(lang), s, { W, H, lang: L });
      const b = buildPages(wordsOf(lang), coloured, { W, H, lang: L });
      expect(b.map((p) => layoutJSON(p, layoutPage(p, coloured, { W, H, lang: L })))).toEqual(
        a.map((p) => layoutJSON(p, layoutPage(p, s, { W, H, lang: L }))),
      );
    }
  });

  it("boxFit ink takes the farther ink of both faces", () => {
    const s = FIXTURES.magazine;
    const [page] = buildPages(timed("Égalité"), s, { W, H, lang: "fr" });
    const w = page.words[0];
    const base = buildPages(timed("Égalité"), { ...s, highlight: { mode: "none" } }, { W, H, lang: "fr" })[0].words[0];
    expect(w.ink![0]).toBeGreaterThanOrEqual(base.ink![0]);
    expect(w.ink![1]).toBeGreaterThanOrEqual(base.ink![1]);
    // the italic serif's capitals and accents reach higher than the sans
    expect(w.ink![0] + w.ink![1]).toBeGreaterThan(base.ink![0] + base.ink![1]);
  });

  it("a style without a font highlight has no slot data, and draws its words at their layout box", () => {
    const s = resolveStyle("karaoke", {}, { W, H }) as CaptionStyle;
    const [page] = buildPages(AUDIT_WORDS, s, { W, H, lang: "en" });
    expect(page.words.every((w) => w.emOwn === undefined && w.emAlt === undefined)).toBe(true);
    for (const r of layoutPage(page, s, { W, H, lang: "en" }).lines.flatMap((x) => x.words)) {
      expect(r.slot).toBeUndefined();
      expect(slotBox(r, true)).toEqual({ x: r.x, w: r.width });
    }
    expect(highlightFontId(s)).toBeUndefined();
    expect(highlightFontId(FIXTURES.serifmix)).toBe("oswald-700");
    expect(highlightFontId({ font: { id: "oswald-700" }, highlight: { mode: "font", fontId: "oswald-700" } })).toBeUndefined();
  });

  it("the hit test finds the spoken word anywhere it is drawn, overflow included", () => {
    const s = FIXTURES.lightbold;
    for (const { p, l } of pagesOf("lightbold", "de")) {
      for (const r of l.lines.flatMap((x) => x.words)) {
        const b = slotBox(r, true);
        for (const x of [b.x + 0.5, b.x + b.w / 2, b.x + b.w - 0.5]) {
          expect(hitTest(p, l, s, x, r.baseline - r.px * 0.3)?.k).toBe(r.k);
        }
      }
    }
  });
});

describe("loading both faces", () => {
  const original = FACE_METRICS["montserrat-800"];
  afterEach(() => {
    FACE_METRICS["montserrat-800"] = original;
    loadRealFonts();
  });

  it("ensureFonts loads both faces' tables and faces in one pass", async () => {
    manifestOnly();
    const calls: string[] = [];
    const loader: FontLoader = { ...nullLoader, async load(face) { calls.push(face.key); } };
    const st = await ensureFonts(FIXTURES.lightbold, { lang: "ru", text: ["Привет", "hello"], loader });
    expect(st.ok).toBe(true);
    expect(st.loaded).toEqual(["montserrat-300:cyrillic", "montserrat-300:latin", "montserrat-800:cyrillic", "montserrat-800:latin"]);
    expect(calls.sort()).toEqual(st.loaded);
    expect(hasFontMetrics("montserrat-300") && hasFontMetrics("montserrat-800")).toBe(true);
    // without text: the script's face and Latin, of both fonts
    const bare = await ensureFonts(FIXTURES.serifmix, { lang: "de", loader });
    expect(bare.loaded).toEqual(["instrument-serif-400i:latin", "oswald-700:latin"]);
  });

  it("draws a word with a letter either face lacks from one that has it", async () => {
    loadRealFonts();
    // Oswald has Cyrillic, the italic serif doesn't: Inter Display (lastResort) draws it, so all is covered
    const ru = await ensureFonts(FIXTURES.serifmix, { lang: "ru", text: "Привет", loader: nullLoader });
    expect(ru.uncovered).toEqual([]);
    expect(ru.loaded).toEqual(["inter-display-700:cyrillic", "oswald-700:cyrillic"]);
    // Vietnamese ơ: both Montserrats draw it from their Vietnamese subsets (wave 3b) ...
    const vi = await ensureFonts(FIXTURES.lightbold, { lang: "vi", text: "cơm", loader: nullLoader });
    expect(vi.uncovered).toEqual([]);
    expect(vi.loaded).toEqual(["montserrat-300:latin", "montserrat-300:vietnamese", "montserrat-800:latin", "montserrat-800:vietnamese"]);
    // ... the italic serif has no ơ at all (Vietnamese is a gap there): the last resort draws the word, spoken or not
    const viSerif = await ensureFonts(FIXTURES.serifmix, { lang: "vi", text: "cơm", loader: nullLoader });
    expect([viSerif.uncovered, viSerif.loaded]).toEqual([[], ["last-resort-700:letters"]]);
  });

  it("a failed table of the spoken face is reported before any layout, and the next call loads it", async () => {
    manifestOnly();
    let calls = 0;
    FACE_METRICS["montserrat-800"] = () => {
      calls++;
      return calls === 1 ? Promise.reject(new Error("network")) : original();
    };
    const first = await ensureFonts(FIXTURES.lightbold, { lang: "en", text: "Nobody waits", loader: nullLoader });
    expect(first.ok).toBe(false);
    expect(first.failed).toEqual([{ face: "metrics:montserrat-800", error: "network" }]);
    expect(first.loaded).toEqual([]);
    // the chain is strict: laying the style out now throws instead of measuring with wrong widths
    expect(() => buildPages(AUDIT_WORDS, FIXTURES.lightbold, { W, H, lang: "en" })).toThrow(/"montserrat-800"/);
    const second = await ensureFonts(FIXTURES.lightbold, { lang: "en", text: "Nobody waits", loader: nullLoader });
    expect(second.ok).toBe(true);
    expect(second.loaded).toEqual(["montserrat-300:latin", "montserrat-800:latin"]);
    expect(calls).toBe(2);
    expect(buildPages(AUDIT_WORDS, FIXTURES.lightbold, { W, H, lang: "en" }).length).toBeGreaterThan(0);
  });

  it("a style without a font highlight loads exactly what it did before", async () => {
    manifestOnly();
    const calls: string[] = [];
    const loader: FontLoader = { ...nullLoader, async load(face) { calls.push(face.key); } };
    const plain = { ...FIXTURES.lightbold, highlight: { mode: "color" as const, color: "#FFE600" } };
    const st = await ensureFonts(plain, { lang: "ru", text: ["Привет", "hello"], loader });
    expect(st.loaded).toEqual(["montserrat-300:cyrillic", "montserrat-300:latin"]);
    expect(hasFontMetrics("montserrat-800")).toBe(false);
  });
});

describe("symbols", () => {
  beforeAll(() => {
    loadRealFonts();
    // a font that has the star, and one that hasn't (synthetic: no shipped face has ★)
    const json = (family: string, extra: number[]): FontJson => {
      const cps = [...Array.from({ length: 0x7f - 0x20 }, (_, i) => 0x20 + i), ...extra];
      return {
        name: family,
        weight: 400,
        italic: false,
        unitsPerEm: 1000,
        ascender: 900,
        descender: -200,
        capHeight: 700,
        xHeight: 500,
        subsets: {
          latin: {
            family,
            file: `${family}.woff2`,
            bytes: 0,
            sha256: "",
            unicodeRange: cps.map((c) => `U+${c.toString(16).toUpperCase()}`).join(","),
          },
        },
        advances: cps.map((c) => [c, 500]),
        kerning: { left: [], right: [], nRight: 0, values: [] },
      } as unknown as FontJson;
    };
    registerCaptionFont("test-star", json("cc-test-star", [0x2605]));
    registerCaptionFont("test-plain", json("cc-test-plain", []));
  });

  it("keeps a symbol only if both faces draw it", () => {
    expect(stripUndrawable("go★", "test-star", "en")).toEqual({ text: "go★", removed: 0 });
    expect(stripUndrawable("go★", "test-star", "en", "test-plain")).toEqual({ text: "go", removed: 1 });
    expect(stripUndrawable("go★", "test-star", "en", "test-star")).toEqual({ text: "go★", removed: 0 });
    const s = { ...FIXTURES.lightbold, font: { ...FIXTURES.lightbold.font, id: "test-star" }, highlight: { mode: "font" as const, fontId: "test-plain" } };
    const [page] = buildPages(timed("go★ now"), s, { W, H, lang: "en" });
    expect(page.words.map((w) => w.text)).toEqual(["go", "now"]);
  });
});

/** A 2D context that records which font each word is filled in, and with which colour. */
function recording(ctx: Ctx2D) {
  const fills: { text: string; font: string; fill: unknown; x: number }[] = [];
  const fill = ctx.fillText.bind(ctx);
  Object.assign(ctx, {
    fillText(text: string, x: number, y: number) {
      fills.push({ text, font: ctx.font, fill: ctx.fillStyle, x });
      fill(text, x, y);
    },
  });
  return fills;
}

describe("drawing (real faces, @napi-rs/canvas)", () => {
  beforeAll(async () => {
    loadRealFonts();
    const loader = nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR });
    for (const id of Object.keys(FIXTURES) as FixtureId[]) {
      for (const lang of LANGS[id]) {
        const st = await ensureFonts(FIXTURES[id], { lang: langOf(lang), text: wordsOf(lang).map((w) => w.text), loader });
        expect(st.ok, `${id} ${lang}`).toBe(true);
      }
    }
  }, 60_000);

  function draw(s: CaptionStyle, page: Page, l: PageLayout, active: number) {
    const canvas = createCanvas(W, H);
    const ctx = canvas.getContext("2d") as unknown as Ctx2D;
    const fills = recording(ctx);
    drawPage(ctx, page, l, s, { active, pageP: 1, wordP: 1 }, "en");
    // the fill pass is the last one: one fill per word
    return { fills: fills.slice(-page.words.length), ctx, canvas };
  }

  it("fills the spoken word in its face and every other word in the style's", () => {
    const s = FIXTURES.lightbold;
    const [page] = buildPages(AUDIT_WORDS, s, { W, H, lang: "en" });
    const l = layoutPage(page, s, { W, H, lang: "en" });
    for (let active = 0; active < page.words.length; active++) {
      const { fills } = draw(s, page, l, active);
      for (const f of fills) {
        const spoken = f.text === page.words[active].text;
        expect(f.font, f.text).toContain(spoken ? '"cc-montserrat-800-latin"' : '"cc-montserrat-300-latin"');
        expect(f.font).not.toContain(spoken ? "cc-montserrat-300" : "cc-montserrat-800");
      }
    }
  });

  it("colours the spoken word with a highlight colour (Customize), and only it", () => {
    const s = { ...FIXTURES.lightbold, highlight: { ...FIXTURES.lightbold.highlight, color: "#FFE600" } };
    const [page] = buildPages(AUDIT_WORDS, s, { W, H, lang: "en" });
    const l = layoutPage(page, s, { W, H, lang: "en" });
    const { fills, ctx } = draw(s, page, l, 1);
    expect(fills.filter((f) => String(f.fill).toUpperCase() === "#FFE600").map((f) => f.text)).toEqual([page.words[1].text]);
    // and the pixels say so: the middle of the spoken word is yellow
    const r = l.lines.flatMap((x) => x.words).find((x) => x.k === 1)!;
    const b = slotBox(r, true);
    const ys = Array.from({ length: Math.ceil(r.px * 0.5) }, (_, i) => Math.round(r.baseline - r.px * 0.05 - i));
    const yellow = ys.some((y) => {
      const d = (ctx as unknown as { getImageData(x: number, y: number, w: number, h: number): { data: Uint8ClampedArray } }).getImageData(Math.round(b.x), y, Math.round(b.w), 1).data;
      for (let i = 0; i < d.length; i += 4) if (d[i] > 230 && d[i + 1] > 200 && d[i + 2] < 60 && d[i + 3] > 250) return true;
      return false;
    });
    expect(yellow).toBe(true);
  });

  it("the spoken word as the canvas draws it keeps the catalogue's share of its width (no visible squash)", () => {
    const ctx = createCanvas(W, H).getContext("2d");
    const worst: Record<string, [number, string]> = {};
    for (const id of Object.keys(FIXTURES) as FixtureId[]) {
      const s = FIXTURES[id];
      for (const lang of LANGS[id]) {
        for (const { p, l } of pagesOf(id, lang)) {
          for (const r of l.lines.flatMap((x) => x.words)) {
            ctx.font = cssFont(faceChain(s.highlight.fontId!, langOf(lang), p.words[r.k].script), r.px);
            const kept = Math.min(1, slotBox(r, true).w / ctx.measureText(r.text).width);
            if (!worst[id] || kept < worst[id][0]) worst[id] = [kept, `${lang} ${r.text}`];
          }
        }
      }
      // the canvas measures within 0.5 % of the tables (kerning and rounding)
      expect(worst[id][0], `${id} ${worst[id][1]}`).toBeGreaterThanOrEqual(KEPT[id] - 0.005);
    }
    console.log("font highlight kept (canvas)", JSON.stringify(worst));
  });

  it("every state stays inside the page bounds, and the cache draws what a direct draw does", () => {
    const surface = (w: number, h: number) => {
      const cv = createCanvas(w, h);
      return { canvas: cv, ctx: cv.getContext("2d") as unknown as Ctx2D };
    };
    for (const id of Object.keys(FIXTURES) as FixtureId[]) {
      const s = FIXTURES[id];
      const lang = "de";
      const words = wordsOf(lang);
      const pages = buildPages(words, s, { W, H, lang });
      // the bounds hold the spoken word's overflow explicitly
      for (const p of pages) {
        const l = layoutPage(p, s, { W, H, lang });
        const b = pageBounds(l, s);
        for (const r of l.lines.flatMap((x) => x.words)) {
          const q = slotBox(r, true);
          expect(q.x, id).toBeGreaterThanOrEqual(b.x);
          expect(q.x + q.w, id).toBeLessThanOrEqual(b.x + b.w);
        }
      }
      const renderer = new CaptionRenderer({ words, style: s, W, H, lang, surface: surface as never });
      const a = createCanvas(W, H);
      const c = createCanvas(W, H);
      const actx = a.getContext("2d");
      const cctx = c.getContext("2d");
      for (const w of words.slice(0, 9)) {
        const t = w.start + 0.05;
        actx.clearRect(0, 0, W, H);
        cctx.clearRect(0, 0, W, H);
        drawCaptions(actx as unknown as Ctx2D, pages, t, s, { W, H, lang });
        renderer.draw(cctx as unknown as Ctx2D, t);
        const da = actx.getImageData(0, 0, W, H).data;
        const dc = cctx.getImageData(0, 0, W, H).data;
        let diff = 0;
        for (let i = 0; i < da.length; i++) if (da[i] !== dc[i]) diff++;
        expect(diff, `${id} t=${t}`).toBe(0);
        // nothing drawn outside the bounds of the page shown
        const p = pages.find((x) => x.start <= t && t <= x.end) ?? pages[0];
        const bb = pageBounds(layoutPage(p, s, { W, H, lang }), s);
        for (let y = 0; y < H; y += 2) {
          for (const x of [bb.x - 2, bb.x + bb.w + 1]) {
            if (x < 0 || x >= W || y < bb.y || y >= bb.y + bb.h) continue;
            expect(da[(y * W + x) * 4 + 3], `${id} outside x=${x} y=${y}`).toBe(0);
          }
        }
      }
      renderer.dispose();
    }
  }, 60_000);
});
