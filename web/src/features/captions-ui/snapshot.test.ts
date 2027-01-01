import { createCanvas, GlobalFonts, type Canvas } from "@napi-rs/canvas";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { CaptionRenderer } from "@/lib/captions/cache";
import { ringBounds, slotBox } from "@/lib/captions/draw";
import { ensureFonts, setDefaultFontLoader } from "@/lib/captions/fonts";
import { hasShapingFont, shapeWidth } from "@/lib/captions/shape-hb";
import { nodeFontLoader } from "@/lib/captions/node/fonts";
import { resolveStyle } from "@/lib/captions/presets";
import { FONTS_DIR, loadRealFonts } from "@/lib/captions/__tests__/helpers";
import { coverRect, drawCaptionSnapshot, oneWordPerPage, sampleWords, type SnapshotEngine } from "./snapshot";

describe("sampleWords: the sample of the tiles and the large preview", () => {
  it("the first two words, spoken half a second apart", () => {
    expect(sampleWords(["Hallo", "zusammen", "heute"])).toEqual([
      { id: "s0", text: "Hallo", start: 0, end: 0.45 },
      { id: "s1", text: "zusammen", start: 0.5, end: 0.95 },
    ]);
  });

  it("two words, not a sentence: a comma or a full stop after one is left out", () => {
    const texts = (...words: string[]) => sampleWords(words).map((w) => w.text);
    expect(texts("Hey,", "so.")).toEqual(["Hey", "so"]);
    expect(texts("Also…", "los;")).toEqual(["Also", "los"]);
    expect(texts("今日は、", "三つの。")).toEqual(["今日は", "三つの"]);
    // what belongs to the word stays: a question, an apostrophe, a number's point
    expect(texts("Was?", "los!")).toEqual(["Was?", "los!"]);
    expect(texts("geht's", "3.5")).toEqual(["geht's", "3.5"]);
    // nothing but marks: shown as it is
    expect(texts("…", "ja")).toEqual(["…", "ja"]);
  });

  it("Aa without words", () => {
    expect(sampleWords([])).toEqual([{ id: "s0", text: "Aa", start: 0, end: 0.45 }]);
  });
});

describe("oneWordPerPage: a style flag, not a preset id", () => {
  it("One Word, and any style set to one word per caption", () => {
    expect(oneWordPerPage(resolveStyle("punch")!)).toBe(true);
    expect(oneWordPerPage(resolveStyle("power")!)).toBe(false);
    expect(oneWordPerPage(resolveStyle("power", { wordsPerPage: 1 })!)).toBe(true);
    expect(oneWordPerPage(resolveStyle("karaoke", { wordsPerPage: 2 })!)).toBe(false);
  });
});

describe("coverRect: the picture under the caption", () => {
  it("a picture of the frame's own shape fills it exactly, whatever the rounding", () => {
    expect(coverRect(1080, 1920, 540, 960)).toEqual({ x: 0, y: 0, w: 540, h: 960 });
    expect(coverRect(886, 1920, 540, 1170)).toEqual({ x: 0, y: 0, w: 540, h: 1170 }); // 1170.2 rounded
    expect(coverRect(1349, 1080, 675, 540)).toEqual({ x: 0, y: 0, w: 675, h: 540 });
  });

  it("a wide picture in an upright frame shows its middle", () => {
    const r = coverRect(1920, 1080, 540, 960);
    expect(r.w).toBeCloseTo(1706.67);
    expect(r.h).toBeCloseTo(960);
    expect(r.x).toBeCloseTo(-583.33);
    expect(r.y).toBeCloseTo(0);
  });

  it("an upright picture in a wide frame shows its middle", () => {
    const r = coverRect(1080, 1920, 960, 540);
    expect(r.w).toBeCloseTo(960);
    expect(r.h).toBeCloseTo(1706.67);
    expect(r.x).toBeCloseTo(0);
    expect(r.y).toBeCloseTo(-583.33);
  });
});

describe("drawCaptionSnapshot (the real engine on @napi-rs/canvas)", { timeout: 30_000 }, () => {
  const ENGINE: SnapshotEngine = { CaptionRenderer, resolveStyle, ensureFonts, ringBounds, slotBox };
  const WORDS = sampleWords(["Hallo", "zusammen"]);
  const yellow = ([r, g, b]: number[]) => r > 200 && g > 200 && b < 90; // Power's active word

  /** A canvas on the page: its layout box and its rounded client size. */
  const onPage = (w: number, h: number) =>
    Object.assign(createCanvas(1, 1), {
      clientWidth: Math.round(w),
      clientHeight: Math.round(h),
      getBoundingClientRect: () => ({ width: w, height: h }),
    }) as unknown as HTMLCanvasElement;

  /** A picture in vertical stripes; with `readyState`, a video showing it. */
  function picture(w: number, h: number, stripes: string[], readyState?: number): CanvasImageSource {
    const c = createCanvas(w, h);
    const ctx = c.getContext("2d");
    stripes.forEach((color, i) => {
      ctx.fillStyle = color;
      ctx.fillRect((i * w) / stripes.length, 0, w / stripes.length, h);
    });
    const video = readyState === undefined ? {} : { readyState, videoWidth: w, videoHeight: h };
    return Object.assign(c, video) as unknown as CanvasImageSource;
  }

  /** The canvas's pixels as [r, g, b]. */
  const pixels = (c: HTMLCanvasElement) => {
    const n = c as unknown as Canvas;
    const d = n.getContext("2d").getImageData(0, 0, n.width, n.height).data;
    const rgb = (i: number) => [d[i * 4], d[i * 4 + 1], d[i * 4 + 2]];
    return { at: (x: number, y: number) => rgb(y * n.width + x), all: () => Array.from({ length: d.length / 4 }, (_, i) => rgb(i)) };
  };

  beforeAll(() => {
    loadRealFonts();
    setDefaultFontLoader(nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR }));
  });

  beforeEach(() => {
    vi.stubGlobal("document", { createElement: () => createCanvas(1, 1) });
    vi.stubGlobal("window", { devicePixelRatio: 3 });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("the caption over the video's frame, at the canvas's size and at most 2× sharp", async () => {
    const canvas = onPage(90, 160);
    const video = picture(1080, 1920, ["#336699"], 4);
    expect(await drawCaptionSnapshot(canvas, { engine: ENGINE, presetId: "power", frame: video, frameW: 1080, frameH: 1920, words: WORDS, lang: "de" })).toBe(true);
    expect([canvas.width, canvas.height]).toEqual([180, 320]);
    const px = pixels(canvas);
    expect(px.at(0, 0)).toEqual([0x33, 0x66, 0x99]);
    expect(px.all().filter(yellow).length).toBeGreaterThan(100);
  });

  it("a video without a frame yet leaves the dark backdrop under the caption", async () => {
    const canvas = onPage(90, 160);
    const video = picture(1080, 1920, ["#336699"], 1);
    expect(await drawCaptionSnapshot(canvas, { engine: ENGINE, presetId: "power", frame: video, frameW: 1080, frameH: 1920, words: WORDS })).toBe(true);
    expect(pixels(canvas).at(0, 0)).toEqual([0x1b, 0x1b, 0x21]);
    expect(pixels(canvas).all().filter(yellow).length).toBeGreaterThan(100);
  });

  it("the whole frame in the canvas's shape, a wide picture covering it with its middle", async () => {
    const canvas = onPage(90, 160);
    const resolve = vi.fn(resolveStyle);
    const wide = picture(1920, 1080, ["#ff0000", "#00ff00", "#0000ff"]);
    const res = await drawCaptionSnapshot(canvas, { engine: { ...ENGINE, resolveStyle: resolve }, presetId: "power", frame: wide, frameW: 1920, frameH: 1080, words: WORDS, docVersion: 3 });
    expect(res).toBe(true);
    // the doc's version goes with it (the start screen's: a new doc's)
    expect(resolve).toHaveBeenCalledWith("power", undefined, { W: 540, H: 960 }, { docVersion: 3 });
    expect([canvas.width, canvas.height]).toEqual([180, 320]);
    const px = pixels(canvas);
    expect(px.at(0, 0)).toEqual([0, 255, 0]);
    expect(px.at(179, 319)).toEqual([0, 255, 0]);
    expect(px.all().filter(yellow).length).toBeGreaterThan(100);
  });

  it("the layout box keeps the output format exact (4:5) where the client size is rounded", async () => {
    const resolve = vi.fn(resolveStyle);
    await drawCaptionSnapshot(onPage(298, 372.5), { engine: { ...ENGINE, resolveStyle: resolve }, presetId: "karaoke", overrides: { wordsPerPage: 2 }, frame: null, frameW: 0, frameH: 0, words: WORDS });
    expect(resolve).toHaveBeenCalledWith("karaoke", { wordsPerPage: 2 }, { W: 540, H: 675 }, { docVersion: undefined });
  });

  it("onFontsLoading runs before the fonts are awaited; after an abort nothing is drawn", async () => {
    let release = () => {};
    const held = new Promise<void>((r) => (release = r));
    const engine: SnapshotEngine = { ...ENGINE, ensureFonts: (style, o) => held.then(() => ensureFonts(style, o)) };
    const canvas = onPage(90, 160);
    const ac = new AbortController();
    const onFontsLoading = vi.fn();
    const drawing = drawCaptionSnapshot(canvas, { engine, presetId: "power", frame: null, frameW: 0, frameH: 0, words: WORDS }, { onFontsLoading, signal: ac.signal });
    expect(onFontsLoading).toHaveBeenCalledTimes(1);
    ac.abort();
    release();
    expect(await drawing).toBe(false);
    expect(canvas.width).toBe(1);
  });

  it("a style of one word per caption shows the sample's first word, the others the last spoken one's page", async () => {
    const shown: string[][] = [];
    class Recording extends CaptionRenderer {
      draw(ctx: Parameters<CaptionRenderer["draw"]>[0], t: number) {
        const st = super.draw(ctx, t);
        if (st) shown.push(this.pages[st.page].words.map((w) => w.source));
        return st;
      }
    }
    const engine: SnapshotEngine = { ...ENGINE, CaptionRenderer: Recording };
    const draw = (presetId: string, overrides?: Record<string, unknown>) =>
      drawCaptionSnapshot(onPage(90, 160), { engine, presetId, overrides, frame: null, frameW: 0, frameH: 0, words: WORDS, lang: "de" });
    await draw("punch");
    await draw("power", { wordsPerPage: 1 });
    await draw("power");
    expect(shown).toEqual([["Hallo"], ["Hallo"], ["Hallo", "zusammen"]]);
  });

  it("lays Script out with HarfBuzz widths, as the editor and the export do", async () => {
    const ensure = vi.fn(ensureFonts);
    const input = { engine: { ...ENGINE, ensureFonts: ensure }, presetId: "script", frame: null, frameW: 0, frameH: 0, words: WORDS, lang: "de", docVersion: 3 };
    expect(await drawCaptionSnapshot(onPage(298, 530), input)).toBe(true);
    expect(ensure.mock.calls[0][1]?.unshaped).toBeFalsy();
    // the shaper has Pacifico's bytes: its runs are measured by HarfBuzz, not the tables
    expect(hasShapingFont("pacifico-400:latin")).toBe(true);
    expect(shapeWidth("pacifico-400:latin", "zusammen")).toBeGreaterThan(0);
  });

  it("Off (none) and fonts that fail draw nothing", async () => {
    const onFontsLoading = vi.fn();
    expect(await drawCaptionSnapshot(onPage(90, 160), { engine: ENGINE, presetId: "none", frame: null, frameW: 0, frameH: 0, words: WORDS }, { onFontsLoading })).toBe(false);
    expect(onFontsLoading).not.toHaveBeenCalled();
    const failing: SnapshotEngine = { ...ENGINE, ensureFonts: () => Promise.reject(new Error("offline")) };
    const canvas = onPage(90, 160);
    expect(await drawCaptionSnapshot(canvas, { engine: failing, presetId: "power", frame: null, frameW: 0, frameH: 0, words: WORDS })).toBe(false);
    expect(canvas.width).toBe(1);
  });
});
