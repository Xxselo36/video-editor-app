import { createCanvas, GlobalFonts, type Canvas } from "@napi-rs/canvas";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { CaptionRenderer } from "@/lib/captions/cache";
import { ringBounds, slotBox } from "@/lib/captions/draw";
import { ensureFonts, setDefaultFontLoader } from "@/lib/captions/fonts";
import { hasShapingFont, shapeWidth } from "@/lib/captions/shape-hb";
import { nodeFontLoader } from "@/lib/captions/node/fonts";
import { resolveStyle } from "@/lib/captions/presets";
import { FONTS_DIR, loadRealFonts } from "@/lib/captions/__tests__/helpers";
import { buildPages, layoutPage } from "@/lib/captions/layout";
import { bandCrop, coverRect, drawCaptionSnapshot, oneWordPerPage, sampleWords, tileInkBox, type SnapshotEngine } from "./snapshot";

describe("sampleWords: the tile's sample", () => {
  it("the first two words, spoken half a second apart", () => {
    expect(sampleWords(["Hallo", "zusammen", "heute"])).toEqual([
      { id: "s0", text: "Hallo", start: 0, end: 0.45 },
      { id: "s1", text: "zusammen", start: 0.5, end: 0.95 },
    ]);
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

describe("bandCrop: the caption band of the frame", () => {
  const box = (left: number, right: number, top: number, bottom: number) => ({ left, right, top, bottom });

  it("a short caption: 55 % of the frame wide, the canvas's shape, centred on the caption", () => {
    const c = bandCrop(box(170, 370, 600, 660), 540, 960, 100, 72);
    expect(c.sw).toBeCloseTo(297);
    expect(c.sh).toBeCloseTo(213.84);
    expect(c.sx).toBeCloseTo(121.5);
    expect(c.sy).toBeCloseTo(523.08);
  });

  it("a wide caption widens the band to 1.12× its width, at most the whole frame", () => {
    expect(bandCrop(box(70, 470, 600, 660), 540, 960, 100, 72).sw).toBeCloseTo(448);
    const whole = bandCrop(box(20, 520, 600, 660), 540, 960, 100, 72);
    expect(whole.sw).toBe(540);
    expect(whole.sx).toBe(0);
  });

  it("stays inside the frame at its edges", () => {
    const low = bandCrop(box(440, 540, 900, 960), 540, 960, 100, 72);
    expect(low.sx).toBeCloseTo(540 - 297);
    expect(low.sy).toBeCloseTo(960 - 213.84);
    const high = bandCrop(box(0, 100, 0, 40), 540, 960, 100, 72);
    expect([high.sx, high.sy]).toEqual([0, 0]);
  });

  it("a band taller than the frame starts at its top", () => {
    const c = bandCrop(box(400, 560, 300, 400), 960, 540, 100, 400);
    expect(c.sw).toBeCloseTo(528); // 55 % of a wide frame
    expect(c.sh).toBeCloseTo(2112);
    expect(c.sy).toBe(0);
  });
});

describe("tileInkBox: what a tile's band must hold", () => {
  const W = 540;
  const H = 960;
  const at = (id: string) => {
    loadRealFonts();
    const style = resolveStyle(id, {}, { W, H })!;
    const words = sampleWords(["Hallo", "zusammen"]);
    const layout = layoutPage(buildPages(words, style, { W, H })[0], style, { W, H });
    return { style, layout, ink: tileInkBox(layout, style, { ringBounds, slotBox }) };
  };

  it("is the text block for a plain colour highlight", () => {
    const { layout, ink } = at("power");
    expect(ink).toEqual(layout.box);
  });

  it("holds the spoken word's growth (scale) on both sides", () => {
    const { layout, ink } = at("mega");
    expect(ink.left).toBeLessThan(layout.box.left);
    expect(layout.box.left - ink.left).toBeCloseTo(ink.right - layout.box.right, 9);
  });

  it("holds the 3D block: down and right, as far as the spoken word's (× layerScale)", () => {
    const { layout, ink } = at("extrude");
    const reach = 0.23 * 1.9 * layout.px;
    expect(ink.right).toBeGreaterThanOrEqual(layout.box.right + reach - 1e-9);
    expect(ink.bottom).toBeCloseTo(layout.box.bottom + 0.27 * 1.9 * layout.px, 9);
    expect(ink.top).toBe(layout.box.top);
  });

  it("holds Glitch's split on both sides", () => {
    const { layout, ink } = at("glitch");
    expect(layout.box.left - ink.left).toBeGreaterThan(0.045 * layout.px);
    expect(ink.right - layout.box.right).toBeGreaterThan(0.045 * layout.px);
  });

  it("holds an underline's bar below the last line and a marker's slant to the sides", () => {
    const u = at("underline");
    const last = u.layout.lines[u.layout.lines.length - 1];
    expect(u.ink.bottom).toBeGreaterThanOrEqual(last.baseline + (0.16 + 0.085) * u.layout.px - 1e-9);
    const m = at("marker");
    expect(m.layout.box.left - m.ink.left).toBeCloseTo((0.02 + 0.15 / 2) * m.layout.px, 9);
  });

  it("holds Comic's box with its hard shadow and its slant, more to the shadow's side", () => {
    const { layout, ink } = at("comic");
    const px = layout.px;
    expect(ink.right - layout.box.right).toBeGreaterThan((0.32 + 0.1) * px);
    expect(layout.box.left - ink.left).toBeGreaterThan(0.32 * px);
    expect(ink.right - layout.box.right).toBeGreaterThan(layout.box.left - ink.left);
    expect(ink.bottom - layout.box.bottom).toBeGreaterThan((0.2 + 0.12) * px - 0.22 * px);
  });

  it("holds Chat's bubble tail below its box", () => {
    const chat = at("chat");
    const card = at("card");
    // Follow Along's card: the same face, no tail
    expect(chat.ink.bottom - chat.layout.lines.at(-1)!.baseline).toBeGreaterThan(
      card.ink.bottom - card.layout.lines.at(-1)!.baseline + 0.3 * chat.layout.px,
    );
  });

  it("holds News Bar's band above and below but not across the frame", () => {
    const { layout, ink } = at("news");
    expect(ink.left).toBe(layout.box.left);
    expect(ink.right).toBe(layout.box.right);
    expect(layout.box.top - ink.top).toBeGreaterThan((0.32 + 0.12) * layout.px - 1e-9);
    expect(ink.right - ink.left).toBeLessThan(W * 0.55);
  });

  it("holds Scribble's ring around any spoken word, its overshoot and stroke (draw.ts ringBounds)", () => {
    const { layout, ink, style } = at("scribble");
    for (const r of layout.lines.flatMap((l) => l.words)) {
      const q = ringBounds(style, layout, r);
      expect(ink.left, r.text).toBeLessThanOrEqual(q.left);
      expect(ink.right, r.text).toBeGreaterThanOrEqual(q.right);
      expect(ink.top, r.text).toBeLessThanOrEqual(q.top);
      expect(ink.bottom, r.text).toBeGreaterThanOrEqual(q.bottom);
    }
    // past the padding and the stroke
    expect(layout.box.left - ink.left).toBeGreaterThan((0.18 + 0.085) * layout.px);
    expect(layout.box.top - ink.top).toBeGreaterThan((0.24 + 0.085) * layout.px);
  });

  it("holds a spoken word drawn in another face past its slot (Light & Bold's bold, Magazine's serif in its bars)", async () => {
    loadRealFonts();
    const loader = nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR });
    for (const id of ["lightbold", "magazine"]) {
      const style = resolveStyle(id, {}, { W, H })!;
      expect((await ensureFonts(style, { lang: "de", text: ["Hallo", "zusammen"], loader })).ok, id).toBe(true);
    }
    const lb = at("lightbold");
    for (const r of lb.layout.lines.flatMap((l) => l.words)) {
      const b = slotBox(r, true);
      expect(lb.ink.left, r.text).toBeLessThanOrEqual(b.x);
      expect(lb.ink.right, r.text).toBeGreaterThanOrEqual(b.x + b.w);
    }
    // "zusammen" in ExtraBold is wider than its slot: the box reaches past the text block
    expect(lb.ink.right).toBeGreaterThan(lb.layout.box.right);
    // Magazine: the serif word stays inside its black bar's padding
    const mg = at("magazine");
    for (const r of mg.layout.lines.flatMap((l) => l.words)) {
      const b = slotBox(r, true);
      expect(b.x).toBeGreaterThan(mg.ink.left + 0.2 * mg.layout.px);
      expect(b.x + b.w).toBeLessThan(mg.ink.right - 0.2 * mg.layout.px);
    }
  });

  it("holds Typewriter's paper strip and Terminal's screen strip around the ink", () => {
    for (const [id, padX, padY] of [["typewriter", 0.24, 0.12], ["terminal", 0.3, 0.1]] as const) {
      const { layout, ink } = at(id);
      expect(layout.box.left - ink.left, id).toBeGreaterThanOrEqual(padX * layout.px - 1e-9);
      expect(ink.right - layout.box.right, id).toBeGreaterThanOrEqual(padX * layout.px - 1e-9);
      const first = layout.lines[0];
      expect(ink.top, id).toBeLessThanOrEqual(first.baseline - layout.ink!.top * layout.px - padY * layout.px + 1e-9);
    }
  });

  it("leaves the shipped tiles as they were: Subtitle Bar and Highlight Box keep their text block", () => {
    for (const id of ["subtitle", "boxed", "mega", "clipper"]) {
      const { layout, ink, style } = at(id);
      if (style.highlight.mode !== "scale") expect(ink, id).toEqual(layout.box);
    }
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

  it("band: the caption over the video's frame, at the canvas's size and at most 2× sharp", async () => {
    const canvas = onPage(100, 72);
    const video = picture(1080, 1920, ["#336699"], 4);
    const res = await drawCaptionSnapshot(canvas, { engine: ENGINE, presetId: "power", frame: video, frameW: 1080, frameH: 1920, words: WORDS, lang: "de", crop: "band" });
    expect(res).toEqual({ ok: true, withFrame: true });
    expect([canvas.width, canvas.height]).toEqual([200, 144]);
    const px = pixels(canvas);
    expect(px.at(0, 0)).toEqual([0x33, 0x66, 0x99]);
    expect(px.all().filter(yellow).length).toBeGreaterThan(100);
  });

  it("band: laid out on the shape the video gets, a wide picture covering it with its middle", async () => {
    const canvas = onPage(100, 72);
    const resolve = vi.fn(resolveStyle);
    const wide = picture(1920, 1080, ["#ff0000", "#00ff00", "#0000ff"]);
    const input = { presetId: "power", frame: wide, frameW: 1920, frameH: 1080, words: WORDS, crop: "band" as const };
    const res = await drawCaptionSnapshot(canvas, { ...input, engine: { ...ENGINE, resolveStyle: resolve }, shape: { width: 9, height: 16 } });
    expect(res).toEqual({ ok: true, withFrame: true });
    expect(resolve).toHaveBeenCalledWith("power", undefined, { W: 540, H: 960 }, { docVersion: undefined });
    const px = pixels(canvas);
    expect(px.at(0, 0)).toEqual([0, 255, 0]);
    expect(px.at(199, 143)).toEqual([0, 255, 0]);
    expect(px.all().filter(yellow).length).toBeGreaterThan(100);
    // Without a shape: the picture's own.
    await drawCaptionSnapshot(onPage(100, 72), { ...input, engine: { ...ENGINE, resolveStyle: resolve } });
    expect(resolve).toHaveBeenLastCalledWith("power", undefined, { W: 960, H: 540 }, { docVersion: undefined });
  });

  it("band: a video without a frame yet leaves the backdrop, so the tile draws again later", async () => {
    const canvas = onPage(100, 72);
    const video = picture(1080, 1920, ["#336699"], 1);
    const res = await drawCaptionSnapshot(canvas, { engine: ENGINE, presetId: "power", frame: video, frameW: 1080, frameH: 1920, words: WORDS, crop: "band" });
    expect(res).toEqual({ ok: true, withFrame: false });
    expect(pixels(canvas).at(0, 0)).toEqual([0x1b, 0x1b, 0x21]);
  });

  it("frame: the whole frame in the canvas's shape, a wide picture covering it with its middle", async () => {
    const canvas = onPage(90, 160);
    const resolve = vi.fn(resolveStyle);
    const wide = picture(1920, 1080, ["#ff0000", "#00ff00", "#0000ff"]);
    const res = await drawCaptionSnapshot(canvas, { engine: { ...ENGINE, resolveStyle: resolve }, presetId: "power", frame: wide, frameW: 1920, frameH: 1080, words: WORDS, crop: "frame", docVersion: 3 });
    expect(res).toEqual({ ok: true, withFrame: true });
    // the doc's version goes with it (the start screen's: a new doc's)
    expect(resolve).toHaveBeenCalledWith("power", undefined, { W: 540, H: 960 }, { docVersion: 3 });
    expect([canvas.width, canvas.height]).toEqual([180, 320]);
    const px = pixels(canvas);
    expect(px.at(0, 0)).toEqual([0, 255, 0]);
    expect(px.at(179, 319)).toEqual([0, 255, 0]);
    expect(px.all().filter(yellow).length).toBeGreaterThan(100);
  });

  it("frame: the layout box keeps the output format exact (4:5) where the client size is rounded", async () => {
    const resolve = vi.fn(resolveStyle);
    await drawCaptionSnapshot(onPage(298, 372.5), { engine: { ...ENGINE, resolveStyle: resolve }, presetId: "karaoke", overrides: { wordsPerPage: 2 }, frame: null, frameW: 0, frameH: 0, words: WORDS, crop: "frame" });
    expect(resolve).toHaveBeenCalledWith("karaoke", { wordsPerPage: 2 }, { W: 540, H: 675 }, { docVersion: undefined });
  });

  it("onFontsLoading runs before the fonts are awaited; after an abort nothing is drawn", async () => {
    let release = () => {};
    const held = new Promise<void>((r) => (release = r));
    const engine: SnapshotEngine = { ...ENGINE, ensureFonts: (style, o) => held.then(() => ensureFonts(style, o)) };
    const canvas = onPage(100, 72);
    const ac = new AbortController();
    const onFontsLoading = vi.fn();
    const drawing = drawCaptionSnapshot(canvas, { engine, presetId: "power", frame: null, frameW: 0, frameH: 0, words: WORDS, crop: "band" }, { onFontsLoading, signal: ac.signal });
    expect(onFontsLoading).toHaveBeenCalledTimes(1);
    ac.abort();
    release();
    expect(await drawing).toEqual({ ok: false, withFrame: false });
    expect(canvas.width).toBe(1);
  });

  it("a typing wipe is drawn typed in: Typewriter and Terminal wait for the last piece of a Japanese word, other tiles keep their time", async () => {
    const drawn: { t: number; wordP: number; active: number; last: number; lastStart: number }[] = [];
    class Recording extends CaptionRenderer {
      draw(ctx: Parameters<CaptionRenderer["draw"]>[0], t: number) {
        const st = super.draw(ctx, t);
        if (st) {
          const page = this.pages[st.page];
          drawn.push({ t, wordP: st.wordP, active: st.active, last: page.words.length - 1, lastStart: page.words[page.words.length - 1].start });
        }
        return st;
      }
    }
    const engine: SnapshotEngine = { ...ENGINE, CaptionRenderer: Recording };
    for (const presetId of ["typewriter", "terminal"]) {
      const words = sampleWords(["今日は", "三つの"]);
      drawn.length = 0;
      expect((await drawCaptionSnapshot(onPage(100, 72), { engine, presetId, frame: null, frameW: 0, frameH: 0, words, lang: "ja", crop: "band" })).ok).toBe(true);
      const [d] = drawn;
      // "三つの" is cut into pieces that start after it does: the last one is the one being typed, and it is typed in
      expect(d.lastStart, presetId).toBeGreaterThan(words[1].start);
      expect(d.active, presetId).toBe(d.last);
      expect(d.wordP, presetId).toBe(1);
      expect(d.t, presetId).toBeGreaterThan(words[1].start + 0.3);
      // the English tile is drawn when it always was (its last word starts the page's last unit)
      drawn.length = 0;
      const en = sampleWords(["Hey,", "so"]);
      await drawCaptionSnapshot(onPage(100, 72), { engine, presetId, frame: null, frameW: 0, frameH: 0, words: en, lang: "en", crop: "band" });
      expect([drawn[0].t, drawn[0].wordP]).toEqual([en[1].start + 0.3, 1]);
    }
    // a style without the typing wipe keeps its time in Japanese too, settled or not
    drawn.length = 0;
    const ja = sampleWords(["今日は", "三つの"]);
    await drawCaptionSnapshot(onPage(100, 72), { engine, presetId: "karaoke", frame: null, frameW: 0, frameH: 0, words: ja, lang: "ja", crop: "band" });
    expect(drawn[0].t).toBe(ja[1].start + 0.3);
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
      drawCaptionSnapshot(onPage(100, 72), { engine, presetId, overrides, frame: null, frameW: 0, frameH: 0, words: WORDS, lang: "de", crop: "band" });
    await draw("punch");
    await draw("power", { wordsPerPage: 1 });
    await draw("power");
    expect(shown).toEqual([["Hallo"], ["Hallo"], ["Hallo", "zusammen"]]);
  });

  it("lays a shaped face out from the tables: a tile never downloads HarfBuzz for Script", async () => {
    const ensure = vi.fn(ensureFonts);
    const res = await drawCaptionSnapshot(onPage(100, 72), { engine: { ...ENGINE, ensureFonts: ensure }, presetId: "script", frame: null, frameW: 0, frameH: 0, words: WORDS, lang: "de", crop: "band" });
    expect(res.ok).toBe(true);
    expect(ensure).toHaveBeenCalledWith(expect.objectContaining({ presetId: "script" }), expect.objectContaining({ unshaped: true }));
  });

  it("shaped: the start screen's large preview lays Script out with HarfBuzz widths, as the editor and the export do", async () => {
    const ensure = vi.fn(ensureFonts);
    const input = { engine: { ...ENGINE, ensureFonts: ensure }, presetId: "script", frame: null, frameW: 0, frameH: 0, words: WORDS, lang: "de", crop: "frame" as const, docVersion: 3 };
    expect((await drawCaptionSnapshot(onPage(298, 530), { ...input, shaped: true })).ok).toBe(true);
    expect(ensure).toHaveBeenLastCalledWith(expect.objectContaining({ presetId: "script" }), expect.objectContaining({ unshaped: false }));
    // the shaper has Pacifico's bytes: its runs are measured by HarfBuzz, not the tables
    expect(hasShapingFont("pacifico-400:latin")).toBe(true);
    expect(shapeWidth("pacifico-400:latin", "zusammen")).toBeGreaterThan(0);
    await drawCaptionSnapshot(onPage(100, 72), input);
    expect(ensure).toHaveBeenLastCalledWith(expect.anything(), expect.objectContaining({ unshaped: true }));
  });

  it("Off (none) and fonts that fail draw nothing", async () => {
    const onFontsLoading = vi.fn();
    const off = await drawCaptionSnapshot(onPage(100, 72), { engine: ENGINE, presetId: "none", frame: null, frameW: 0, frameH: 0, words: WORDS, crop: "band" }, { onFontsLoading });
    expect(off).toEqual({ ok: false, withFrame: false });
    expect(onFontsLoading).not.toHaveBeenCalled();
    const failing: SnapshotEngine = { ...ENGINE, ensureFonts: () => Promise.reject(new Error("offline")) };
    const canvas = onPage(100, 72);
    expect(await drawCaptionSnapshot(canvas, { engine: failing, presetId: "power", frame: null, frameW: 0, frameH: 0, words: WORDS, crop: "band" })).toEqual({ ok: false, withFrame: false });
    expect(canvas.width).toBe(1);
  });
});
