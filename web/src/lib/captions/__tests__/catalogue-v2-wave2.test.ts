/**
 * Catalogue v2, wave 2: the engine additions, on synthetic styles (an
 * existing preset plus the new data), so they're pinned before any preset
 * uses them: box modes ("band" full width with an accent strip, "word"
 * pills), the box's hard shadow and speech-bubble tail, boxes sized from
 * the real ink (boxFit "ink"), the spoken word's own outline
 * (highlight.stroke) and the hand-drawn ring (highlight "circle"). The 18
 * existing presets don't use any of it and keep their pixels (the wave's
 * pixel proof); here the rules each addition follows.
 */
import { createHash } from "node:crypto";
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";
import { beforeAll, describe, expect, it } from "vitest";
import { CaptionRenderer } from "../cache";
import { INK_PAD, pageBounds, textBand } from "../draw";
import { ANIM_STEPS, drawCaptions } from "../engine";
import { cssFont, ensureFonts } from "../fonts";
import { buildPages, layoutPage } from "../layout";
import { nodeFontLoader } from "../node/fonts";
import { getFont, measureText } from "../metrics";
import { resolveStyle } from "../presets";
import type { CaptionBox, CaptionStyle, CaptionWord, Ctx2D, PageLayout } from "../types";
import { FONTS_DIR, loadRealFonts, timed } from "./helpers";

const W = 540;
const H = 960;
type Ctx = Ctx2D & { getImageData(x: number, y: number, w: number, h: number): { data: Uint8ClampedArray } };
const canvas = createCanvas(W, H);
const ctx = canvas.getContext("2d") as unknown as Ctx;
const loader = nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR });

const TEXTS: Record<string, string> = {
  de: "Ärger über İstanbul heute",
  ru: "Ёлка Йога Щука дом",
  hi: "किताब पढ़ना ज़रूरी है",
  en: "eins zwei drei vier",
};

/** A shipped preset with wave-2 data on top, without the effects that would blur the pixel checks. */
function synth(base: string, patch: (s: CaptionStyle) => void): CaptionStyle {
  const s = resolveStyle(base, {}, { W, H })!;
  s.shadow = undefined;
  s.glow = undefined;
  s.shadows = undefined;
  s.animation = { pageIn: "none", pageInSec: 0, wordIn: "none", wordInSec: 0 };
  patch(s);
  return s;
}

const box = (b: Partial<CaptionBox> & Pick<CaptionBox, "mode">): CaptionBox => ({
  color: "#00FF00",
  opacity: 1,
  radius: 0,
  padX: 0.2,
  padY: 0.1,
  ...b,
});

beforeAll(async () => {
  loadRealFonts();
  for (const base of ["power", "boxed", "karaoke"]) {
    for (const [lang, text] of Object.entries(TEXTS)) {
      const st = await ensureFonts(resolveStyle(base, {}, { W, H })!, { lang, text: text.split(" "), loader });
      expect(st.ok, `${base} ${lang}`).toBe(true);
    }
  }
}, 60_000);

function draw(style: CaptionStyle, words: CaptionWord[], t: number, lang = "de") {
  const pages = buildPages(words, style, { W, H, lang });
  ctx.clearRect(0, 0, W, H);
  const res = drawCaptions(ctx, pages, t, style, { W, H, lang })!;
  return { res, data: ctx.getImageData(0, 0, W, H).data };
}

const at = (d: Uint8ClampedArray, x: number, y: number) => {
  const i = (Math.round(y) * W + Math.round(x)) * 4;
  return [d[i], d[i + 1], d[i + 2], d[i + 3]];
};
const isGreen = (p: number[]) => p[3] > 200 && p[1] > 200 && p[0] < 60 && p[2] < 60;

/** Ink bounds (alpha > 0), or null. */
function inkBounds(d: Uint8ClampedArray) {
  let x0 = W, y0 = H, x1 = -1, y1 = -1;
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      if (d[(y * W + x) * 4 + 3] === 0) continue;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
  }
  return x1 < 0 ? null : { x0, y0, x1, y1 };
}

/** Rows (px) of the page box: the first line's band top to the last line's band bottom, with padY. */
function boxRows(style: CaptionStyle, layout: PageLayout) {
  const padY = style.box!.padY * layout.px;
  const band = textBand(style, layout, layout.px, padY);
  return {
    top: layout.lines[0].baseline - band.above - padY,
    bottom: layout.lines[layout.lines.length - 1].baseline + band.below + padY,
  };
}

describe("textBand", () => {
  it("is the cap band for a style without boxFit, whatever the page's ink", () => {
    const s = resolveStyle("boxed", {}, { W, H })!;
    const layout = { px: 100, capH: 70, ink: { top: 1.2, bottom: 0.5 } } as PageLayout;
    expect(textBand(s, layout)).toEqual({ above: 72, below: 4 });
    expect(textBand(s, layout, 100, 30)).toEqual({ above: 72, below: 4 });
  });

  it("with boxFit ink grows only by what the padding doesn't cover", () => {
    const s = synth("boxed", (st) => (st.boxFit = "ink"));
    const layout = { px: 100, capH: 70, ink: { top: 0.95, bottom: 0.1 } } as PageLayout;
    const top = (0.95 + INK_PAD) * 100;
    expect(textBand(s, layout).above).toBeCloseTo(top, 9);
    expect(textBand(s, layout, 100, 10).above).toBeCloseTo(top - 10, 9);
    expect(textBand(s, layout, 100, 40).above).toBe(72); // the padding covers it: the cap band
    expect(textBand(s, layout).below).toBeCloseTo((0.1 + INK_PAD) * 100, 9);
    expect(textBand(s, { px: 100, capH: 70 } as PageLayout)).toEqual({ above: 72, below: 4 });
  });
});

describe("box modes", () => {
  it('"word" draws one pill per word with clear space between them', () => {
    const s = synth("karaoke", (st) => {
      st.box = box({ mode: "word", padX: 0.08, radius: 0.5 });
      st.layout.wordSpacing = 1.9;
    });
    const words = timed(TEXTS.en);
    const { res, data } = draw(s, words, words[0].start + 0.1, "en");
    const L = res.layout;
    const line = L.lines[0];
    const px = L.px;
    const y = line.baseline - 0.35 * px;
    // the pill's top padding, above the letters
    const padTop = line.baseline - textBand(s, L, px, 0.1 * px).above - 0.05 * px;
    for (let i = 0; i + 1 < line.words.length; i++) {
      const a = line.words[i];
      const b = line.words[i + 1];
      const gapMid = (a.x + a.width + b.x) / 2;
      expect(at(data, gapMid, y)[3], `gap after ${a.text}`).toBe(0);
      expect(isGreen(at(data, a.x + a.width / 2, padTop)), `pill of ${a.text}`).toBe(true);
    }
  });

  it('"band" runs the frame\'s full width in every page-in step, and its accent strip sits on top', () => {
    for (const pageIn of ["bounce", "stomp", "pop"] as const) {
      const s = synth("power", (st) => {
        st.box = box({ mode: "band", color: "#0B1A4A", padX: 0, padY: 0.32, accent: { color: "#E5262D", height: 0.12 } });
        st.animation = { pageIn, pageInSec: 0.24, wordIn: "none", wordInSec: 0 };
      });
      const words = timed(TEXTS.en);
      for (let k = 0; k <= ANIM_STEPS; k++) {
        const t = words[0].start + (k < ANIM_STEPS ? ((k + 0.5) / ANIM_STEPS) * 0.24 : 0.25);
        const { res, data } = draw(s, words, t, "en");
        const rows = boxRows(s, res.layout);
        const mid = (rows.top + rows.bottom) / 2;
        expect(at(data, 0, mid)[3], `${pageIn} step ${k} left edge`).toBeGreaterThan(0);
        expect(at(data, W - 1, mid)[3], `${pageIn} step ${k} right edge`).toBeGreaterThan(0);
        if (k === ANIM_STEPS) {
          const accent = at(data, 4, rows.top + 0.06 * res.layout.px);
          expect(accent[0]).toBeGreaterThan(200);
          expect(accent[1]).toBeLessThan(80);
          const navy = at(data, 4, rows.top + 0.3 * res.layout.px);
          expect(navy[2]).toBeGreaterThan(navy[0]);
        }
      }
    }
  });

  it('"band" with boxFit ink keeps its accent strip off the letters (Ä under a thin top padding)', () => {
    const s = synth("power", (st) => {
      st.box = box({ mode: "band", color: "#0B1A4A", padX: 0, padY: 0.2, accent: { color: "#FF0000", height: 0.15 } });
      st.boxFit = "ink";
      st.fill = { color: "#FFFFFF" };
      st.stroke = undefined;
      st.highlight = { mode: "none" };
    });
    const words = timed("ÄÖÜ ÅÄÖ");
    const { res, data } = draw(s, words, words[0].start + 0.1, "de");
    const L = res.layout;
    const r = L.lines[0].words[0];
    // the accent's bottom row lies above the highest ink of the line
    let accentBottom = -1;
    for (let y = 0; y < H; y++) {
      const p = at(data, 2, y);
      if (p[0] > 200 && p[1] < 60) accentBottom = y;
    }
    let inkTop = H;
    for (let y = 0; y < H && inkTop === H; y++) {
      for (let x = Math.floor(r.x); x < r.x + r.width; x++) {
        const p = at(data, x, y);
        if (p[3] > 0 && p[0] > 150 && p[1] > 150 && p[2] > 150) {
          inkTop = y;
          break;
        }
      }
    }
    expect(accentBottom).toBeGreaterThan(0);
    expect(inkTop).toBeGreaterThan(accentBottom);
  });

  it('"band" rises with the page while it fades in', () => {
    const s = synth("power", (st) => {
      st.box = box({ mode: "band", color: "#0B1A4A", padX: 0, padY: 0.32 });
      st.animation = { pageIn: "rise", pageInSec: 0.24, wordIn: "none", wordInSec: 0 };
    });
    const words = timed(TEXTS.en);
    const early = inkBounds(draw(s, words, words[0].start + 0.02, "en").data)!;
    const settled = inkBounds(draw(s, words, words[0].start + 0.3, "en").data)!;
    expect(early.y0).toBeGreaterThan(settled.y0 + 5);
    expect(early.x0).toBe(0);
    expect(early.x1).toBe(W - 1);
  });

  it("a page box casts its hard shadow down and right", () => {
    const words = timed(TEXTS.en);
    const s = synth("power", (st) => {
      st.box = box({ mode: "page", color: "#FFD60A", radius: 0.04, padX: 0.32, padY: 0.2, shadow: { color: "#111111", dx: 0.1, dy: 0.12 } });
    });
    const { res, data } = draw(s, words, words[0].start + 0.1, "en");
    const L = res.layout;
    const rows = boxRows(s, L);
    const right = Math.max(...L.lines.map((l) => l.words[l.words.length - 1].x + l.words[l.words.length - 1].width)) + 0.32 * L.px;
    const shadow = at(data, right + 0.05 * L.px, rows.bottom + 0.06 * L.px);
    expect(shadow[3]).toBe(255);
    expect(Math.max(shadow[0], shadow[1], shadow[2])).toBeLessThan(40);
    const left = Math.min(...L.lines.map((l) => l.words[0].x)) - 0.32 * L.px;
    expect(at(data, left - 0.05 * L.px, rows.bottom + 0.06 * L.px)[3]).toBe(0); // nothing to the left
  });

  it("a speech-bubble tail hangs under the box's bottom-left corner", () => {
    const words = timed(TEXTS.en);
    const tailed = (tail?: "left" | "right") =>
      synth("power", (st) => (st.box = box({ mode: "page", color: "#1F7AFF", radius: 0.6, padX: 0.5, padY: 0.3, tail })));
    const probe = (style: CaptionStyle, side: "left" | "right") => {
      const { res, data } = draw(style, words, words[0].start + 0.1, "en");
      const L = res.layout;
      const rows = boxRows(style, L);
      const left = Math.min(...L.lines.map((l) => l.words[0].x)) - 0.5 * L.px;
      const right = Math.max(...L.lines.map((l) => l.words[l.words.length - 1].x + l.words[l.words.length - 1].width)) + 0.5 * L.px;
      const rr = Math.min(0.6 * L.px, (rows.bottom - rows.top) / 2);
      const s = 0.42 * L.px;
      const x = side === "left" ? left + rr * 0.9 + 0.1 * s : right - rr * 0.9 - 0.1 * s;
      return at(data, x, rows.bottom + 0.2 * s);
    };
    const blue = (p: number[]) => p[3] > 200 && p[2] > 200 && p[0] < 80;
    expect(blue(probe(tailed("left"), "left"))).toBe(true);
    expect(probe(tailed(), "left")[3]).toBe(0);
    expect(blue(probe(tailed("right"), "right"))).toBe(true);
    expect(probe(tailed("left"), "right")[3]).toBe(0);
  });
});

describe("boxFit ink", () => {
  const cases: [string, string][] = [
    ["boxed", "de"],
    ["boxed", "ru"],
    ["karaoke", "hi"],
    ["karaoke", "de"],
  ];

  /** Text in black on a green page box: every pixel that isn't box must lie inside the box rows. */
  function outsideBox(base: string, lang: string, ink: boolean) {
    const s = synth(base, (st) => {
      st.box = box({ mode: "page", padY: 0.04 });
      st.fill = { color: "#000000" };
      st.stroke = undefined;
      st.highlight = { mode: "none" };
      st.font.case = "none";
      if (ink) st.boxFit = "ink";
    });
    const words = timed(TEXTS[lang]);
    const { res, data } = draw(s, words, words[0].start + 0.1, lang);
    const rows = boxRows(s, res.layout);
    let n = 0;
    for (let y = 0; y < H; y++) {
      if (y >= Math.floor(rows.top) && y <= Math.ceil(rows.bottom)) continue;
      for (let x = 0; x < W; x++) if (data[(y * W + x) * 4 + 3] > 0) n++;
    }
    return { n, layout: res.layout };
  }

  it.each(cases)("%s · %s: the box holds every ink pixel (accents, descenders, matras)", (base, lang) => {
    expect(outsideBox(base, lang, true).n).toBe(0);
  });

  it("without it the same box cuts accents (the test can fail)", () => {
    expect(outsideBox("boxed", "de", false).n).toBeGreaterThan(0);
  });

  it("only the styles that ask for it get ink on their pages", () => {
    expect(outsideBox("boxed", "de", false).layout.ink).toBeUndefined();
    const ink = outsideBox("boxed", "de", true).layout.ink!;
    expect(ink.top).toBeGreaterThan(0.85); // Ä, İ
  });

  it("a page without accents keeps the cap band", () => {
    const s = synth("boxed", (st) => {
      st.box = box({ mode: "page", padY: 0.1 });
      st.font.case = "upper";
      st.boxFit = "ink";
    });
    const plain = { ...s, boxFit: undefined };
    const words = timed("ARGER UBER HEUTE");
    const page = buildPages(words, s, { W, H, lang: "de" })[0];
    const L = layoutPage(page, s, { W, H, lang: "de" });
    const padY = 0.1 * L.px;
    expect(textBand(s, L, L.px, padY)).toEqual(textBand(plain, L, L.px, padY));
  });
});

describe("the spoken word's outline", () => {
  /** Opaque pixels of `match` colour around word k of the first line. */
  function count(style: CaptionStyle, k: number, match: (p: number[]) => boolean) {
    const words = timed(TEXTS.en);
    const { res, data } = draw(style, words, words[1].start + 0.1, "en");
    const r = res.layout.lines[0].words[k];
    let n = 0;
    // the word's own row: from above its capitals to just below the baseline (not the next line's outline)
    for (let y = Math.floor(r.baseline - r.px); y < r.baseline + 0.1 * r.px; y++) {
      for (let x = Math.floor(r.x - 0.1 * r.px); x < r.x + r.width + 0.1 * r.px; x++) if (match(at(data, x, y))) n++;
    }
    return n;
  }
  const black = (p: number[]) => p[3] > 200 && p[0] < 30 && p[1] < 30 && p[2] < 30;
  const magenta = (p: number[]) => p[3] > 200 && p[0] > 200 && p[1] < 60 && p[2] > 200;

  it('"none": the spoken word has no outline, its neighbours keep theirs', () => {
    const none = synth("power", (st) => (st.highlight.stroke = "none"));
    expect(count(none, 1, black)).toBe(0);
    expect(count(none, 0, black)).toBeGreaterThan(50);
    expect(count(synth("power", () => {}), 1, black)).toBeGreaterThan(50);
  });

  it("a colour: the spoken word's outline in it, at the style's width", () => {
    const own = synth("power", (st) => (st.highlight.stroke = "#FF00FF"));
    expect(count(own, 1, magenta)).toBeGreaterThan(50);
    expect(count(own, 1, black)).toBe(0);
    expect(count(own, 0, magenta)).toBe(0);
  });
});

describe('highlight "circle"', () => {
  const ring = (wipe: boolean) =>
    synth("karaoke", (st) => {
      st.highlight = { mode: "circle", color: "#FF3B30", thickness: 0.085, padX: 0.18, padY: 0.24, rotate: -5 };
      if (wipe) st.animation = { pageIn: "none", pageInSec: 0, wordIn: "wipe", wordInSec: 0.24 };
    });
  const red = (p: number[]) => p[3] > 200 && p[0] > 200 && p[1] < 110 && p[2] < 110;

  function reds(style: CaptionStyle, t: (w: CaptionWord) => number) {
    const words = timed(TEXTS.en);
    const { res, data } = draw(style, words, t(words[1]), "en");
    const line = res.layout.lines[0];
    const r = line.words[1];
    const split = (a: number, b: number) => (a + b) / 2;
    const leftEdge = split(line.words[0].x + line.words[0].width, r.x);
    let around = 0;
    let elsewhere = 0;
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        if (!red(at(data, x, y))) continue;
        const near = x > leftEdge - 0.3 * r.px && x < r.x + r.width + 0.5 * r.px && Math.abs(y - (r.baseline - 0.35 * r.px)) < 1.2 * r.px;
        if (near) around++;
        else elsewhere++;
      }
    }
    return { around, elsewhere };
  }

  it("rings the spoken word, and only it", () => {
    const { around, elsewhere } = reds(ring(false), (w) => w.start + 0.1);
    expect(around).toBeGreaterThan(200);
    expect(elsewhere).toBe(0);
  });

  it("is drawn on with wipe, and overshoots its start once closed", () => {
    const style = ring(true);
    const steps = [0.5, 2.5, 5.5].map((k) => reds(style, (w) => w.start + (k / ANIM_STEPS) * 0.24).around);
    expect(steps[0]).toBeLessThan(steps[1]);
    expect(steps[1]).toBeLessThan(steps[2]);
    const settled = reds(style, (w) => w.start + 0.27).around;
    expect(settled).toBeGreaterThan(steps[2]);
  });
});

describe("pageBounds and the bitmap cache", () => {
  const STYLES: Record<string, CaptionStyle> = {
    band: synth("power", (st) => {
      st.box = box({ mode: "band", color: "#0B1A4A", padX: 0, padY: 0.32, accent: { color: "#E5262D", height: 0.12 } });
      st.boxFit = "ink";
      st.animation = { pageIn: "rise", pageInSec: 0.2, wordIn: "none", wordInSec: 0 };
    }),
    pills: synth("karaoke", (st) => {
      st.box = box({ mode: "word", color: "#FFFFFF", radius: 0.5, padX: 0.2, padY: 0.08 });
      st.boxFit = "ink";
      st.highlight = { mode: "box", boxColor: "#FF3EA5", textColor: "#FFFFFF", radius: 0.5, padX: 0.2, padY: 0.08, stroke: "none" };
      st.layout.wordSpacing = 1.9;
      st.animation = { pageIn: "pop", pageInSec: 0.12, wordIn: "pop", wordInSec: 0.12 };
    }),
    comic: synth("clipper", (st) => {
      st.box = box({ mode: "page", color: "#FFD60A", radius: 0.04, padX: 0.32, padY: 0.2, shadow: { color: "#111111", dx: 0.1, dy: 0.12 } });
      st.boxFit = "ink";
      st.transform = { skewDeg: -6 };
      st.animation = { pageIn: "pop", pageInSec: 0.12, wordIn: "none", wordInSec: 0 };
    }),
    chat: synth("karaoke", (st) => {
      st.box = box({ mode: "page", color: "#1F7AFF", radius: 0.6, padX: 0.5, padY: 0.3, tail: "left" });
      st.boxFit = "ink";
      st.animation = { pageIn: "bounce", pageInSec: 0.24, wordIn: "none", wordInSec: 0 };
    }),
    ring: synth("power", (st) => {
      st.highlight = { mode: "circle", color: "#FF3B30", thickness: 0.085, padX: 0.18, padY: 0.24, rotate: -5 };
      st.animation = { pageIn: "fade", pageInSec: 0.1, wordIn: "wipe", wordInSec: 0.24 };
    }),
  };

  it.each(Object.keys(STYLES))("%s: every state inside pageBounds, cached drawing as the direct one", (name) => {
    const style = STYLES[name];
    const surface = (w: number, h: number) => {
      const cv = createCanvas(w, h);
      return { canvas: cv, ctx: cv.getContext("2d") as unknown as Ctx2D };
    };
    for (const lang of ["de", "en"]) {
      const words = timed(TEXTS[lang]);
      const pages = buildPages(words, style, { W, H, lang });
      const r = new CaptionRenderer({ words, style, W, H, lang, surface });
      const A = style.animation;
      for (const w of words) {
        for (let k = 0; k <= ANIM_STEPS; k++) {
          const t = w.start + (k < ANIM_STEPS ? ((k + 0.5) / ANIM_STEPS) * Math.max(A.pageInSec, A.wordInSec, 0.01) : 0.25);
          ctx.clearRect(0, 0, W, H);
          const res = drawCaptions(ctx, pages, t, style, { W, H, lang });
          if (!res) continue;
          // a copy: the canvas's own buffer changes with the next draw
          const direct = ctx.getImageData(0, 0, W, H).data.slice();
          const ink = inkBounds(direct)!;
          const b = pageBounds(res.layout, style);
          const msg = `${name} ${lang} t=${t} ${JSON.stringify(ink)} in ${JSON.stringify(b)}`;
          expect(ink.x0, msg).toBeGreaterThanOrEqual(b.x);
          expect(ink.y0, msg).toBeGreaterThanOrEqual(b.y);
          expect(ink.x1, msg).toBeLessThan(b.x + b.w);
          expect(ink.y1, msg).toBeLessThan(b.y + b.h);
          const hash = (d: Uint8ClampedArray) => createHash("sha1").update(d).digest("hex");
          const h1 = hash(direct);
          ctx.clearRect(0, 0, W, H);
          r.draw(ctx, t);
          const cached = ctx.getImageData(0, 0, W, H).data.slice();
          if (hash(cached) !== h1) {
            // Skia's anti-aliasing of a path is not exactly the same at every
            // offset into a surface (box and ring edges): a few edge pixels,
            // the same ink box
            let n = 0;
            for (let i = 3; i < cached.length; i += 4) if (cached[i] !== direct[i] || cached[i - 1] !== direct[i - 1]) n++;
            const area = (ink.x1 - ink.x0 + 1) * (ink.y1 - ink.y0 + 1);
            expect(n / area, msg).toBeLessThan(0.01);
            expect(inkBounds(cached), msg).toEqual(ink);
          }
        }
      }
      r.dispose();
    }
  }, 60_000);

  it("a band's bounds are the frame's width", () => {
    const style = STYLES.band;
    const page = buildPages(timed(TEXTS.en), style, { W, H, lang: "en" })[0];
    const b = pageBounds(layoutPage(page, style, { W, H, lang: "en" }), style);
    expect(b.x).toBe(0);
    expect(b.w).toBe(W);
  });
});

describe("the wave-2 faces", () => {
  // Their served subsets leave out the ligatures (Oswald, Instrument Serif:
  // liga, dlig, clig) and the contextual forms (CC Native Sans: calt) that
  // would draw words narrower than the metric tables.
  it.each([
    ["oswald-700", "office fifty fluffy affix"],
    ["instrument-serif-400", "office fifty fluffy affix"],
    ["native-sans-700", "1/2 -> 3:00 --- <- ..."],
    ["baloo-2-800", "Tolle Woche AVATAR"],
  ])("%s draws %s as wide as its tables say", async (id, text) => {
    const face = getFont(id)!.face("latin")!;
    await loader.load(face);
    const px = 200;
    ctx.save();
    ctx.font = cssFont([face], px);
    const drawn = ctx.measureText!(text).width;
    ctx.restore();
    const table = measureText(text, [face]);
    expect(table.approximate).toBe(false);
    expect(Math.abs(drawn - table.em * px), `${drawn} vs ${table.em * px}`).toBeLessThan(0.5);
  });
});

describe("the shipped wave-2 looks: pills apart, letters inside, the ring clear of them", () => {
  const T = "rgba(0,0,0,0)";
  const PILL_TEXTS: Record<string, string> = {
    en: "Nobody waits ten seconds for you",
    de: "Ärger über ÅNGSTRÖM Ölçü heute",
    ru: "Никто не ждёт десять секунд",
    hi: "कोई भी दस सेकंड इंतज़ार नहीं",
    ja: "誰もあなたが来るのを",
  };
  const RING_TEXTS: [string, string, number][] = [
    ["de", "Wer Sekundenzeiger zieht, gewinnt", 1],
    ["ru", "Достопримечательности это", 0],
    ["ru", "Я вижу Достопримечательности", 2],
    ["de", "Heute zeige ich dir drei", 2],
  ];
  const words = (lang: string, text: string) =>
    lang === "ja"
      ? [...text].reduce<string[]>((a, ch, i) => (i % 2 ? [...a.slice(0, -1), a[a.length - 1] + ch] : [...a, ch]), [])
      : text.split(" ");

  beforeAll(async () => {
    for (const [lang, text] of Object.entries(PILL_TEXTS)) {
      const st = await ensureFonts(resolveStyle("pills", {}, { W, H })!, { lang, text: words(lang, text), loader });
      expect(st.ok, `pills ${lang}`).toBe(true);
    }
    for (const [lang, text] of RING_TEXTS) {
      const st = await ensureFonts(resolveStyle("scribble", {}, { W, H })!, { lang, text: text.split(" "), loader });
      expect(st.ok, `scribble ${lang}`).toBe(true);
    }
  }, 60_000);

  const pillsWords = (lang: string) =>
    words(lang, PILL_TEXTS[lang]).map((text, i) => ({ id: `p${i}`, text, start: i * 0.3, end: i * 0.3 + 0.25 }));

  it.each(Object.keys(PILL_TEXTS))("Word Pills (%s): at least 1 px between two pills, CJK words too", (lang) => {
    const style = resolveStyle("pills", {}, { W, H })!;
    const padX = style.box!.padX;
    let pairs = 0;
    for (const page of buildPages(pillsWords(lang), style, { W, H, lang })) {
      const L = layoutPage(page, style, { W, H, lang });
      for (const line of L.lines) {
        for (let i = 0; i + 1 < line.words.length; i++) {
          const a = line.words[i];
          const b = line.words[i + 1];
          const gap = b.x - padX * L.px - (b.pill?.[0] ?? 0) - (a.x + a.width + padX * L.px + (a.pill?.[1] ?? 0));
          expect(gap, `${a.text} | ${b.text}`).toBeGreaterThanOrEqual(1);
          pairs++;
        }
      }
    }
    expect(pairs).toBeGreaterThan(1);
  });

  it("Word Pills (hi): the curl of ई / ी stays inside its pill (and the spoken word's)", () => {
    const base = resolveStyle("pills", {}, { W, H })!;
    const boxOnly: CaptionStyle = { ...base, fill: { color: T }, highlight: { ...base.highlight, textColor: T } };
    const textOnly: CaptionStyle = {
      ...base,
      box: { ...base.box!, opacity: 0 },
      highlight: { ...base.highlight, boxColor: T, textColor: "#FFFFFF" },
      fill: { color: "#FFFFFF" },
    };
    const ws = pillsWords("hi");
    const curls = new Set(["कोई", "नहीं"]);
    let checked = 0;
    for (const w of ws) {
      const t = w.start + 0.2; // each word spoken in turn: its pink pill over its white one
      const box = draw(boxOnly, ws, t, "hi").data.slice();
      const { res, data: text } = draw(textOnly, ws, t, "hi");
      const r = res.layout.lines.flatMap((l) => l.words).find((x) => curls.has(x.text));
      if (!r) continue;
      expect(r.pill?.[1] ?? 0, r.text).toBeGreaterThan(0);
      let out = 0;
      for (let y = 0; y < H; y++) {
        for (let x = Math.floor(r.x + r.width); x < W; x++) {
          const i = (y * W + x) * 4;
          if (text[i + 3] > 40 && box[i + 3] < 200 && Math.abs(y - r.baseline) < 1.5 * r.px && x < r.x + r.width + 0.6 * r.px) out++;
        }
      }
      expect(out, `${r.text} at t=${t}`).toBe(0);
      checked++;
    }
    expect(checked).toBeGreaterThan(1);
  });

  it.each(RING_TEXTS)("Scribble (%s) %s: the settled ring touches no letter, of its word or the line above", (lang, text, k) => {
    const base = resolveStyle("scribble", {}, { W, H })!;
    const plain = { ...base, glow: undefined, shadow: undefined };
    const ringOnly: CaptionStyle = { ...plain, fill: { color: T } };
    const textOnly: CaptionStyle = { ...plain, highlight: { mode: "none" } };
    const ws = text.split(" ").map((t, i) => ({ id: `r${i}`, text: t, start: i * 0.4, end: i * 0.4 + 0.35 }));
    const t = ws[k].start + 0.3; // wipe (0.24 s) done, the overshoot drawn
    const ring = draw(ringOnly, ws, t, lang).data.slice();
    const letters = draw(textOnly, ws, t, lang).data;
    let red = 0;
    let touch = 0;
    for (let y = 1; y < H - 1; y++) {
      for (let x = 1; x < W - 1; x++) {
        if (ring[(y * W + x) * 4 + 3] <= 60) continue;
        red++;
        // a letter pixel here or right next to it
        for (const [dx, dy] of [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1]]) {
          if (letters[((y + dy) * W + x + dx) * 4 + 3] > 60) {
            touch++;
            break;
          }
        }
      }
    }
    expect(red).toBeGreaterThan(100);
    expect(touch).toBe(0);
  });
});
