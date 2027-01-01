/**
 * The style tiles: what a tile must hold of a caption, how large and on
 * how many lines its sample stands, and the real engine drawing the
 * stills and speaking them (on @napi-rs/canvas).
 */
import { createCanvas, GlobalFonts, type Canvas } from "@napi-rs/canvas";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { DOC_VERSION, LAUNCH_PRESETS, type PresetId } from "@/lib/captions";
import { CaptionRenderer } from "@/lib/captions/cache";
import { ringBounds, slotBox } from "@/lib/captions/draw";
import { ensureFonts, setDefaultFontLoader } from "@/lib/captions/fonts";
import { buildPages, layoutPage } from "@/lib/captions/layout";
import { nodeFontLoader } from "@/lib/captions/node/fonts";
import { getPreset, resolveStyle } from "@/lib/captions/presets";
import type { CaptionStyle } from "@/lib/captions/types";
import { FONTS_DIR, loadRealFonts } from "@/lib/captions/__tests__/helpers";
import { sampleWords, type SnapshotEngine } from "./snapshot";
import { drawCaptionTile, playCaptionTile, tileInkBox, tileScale, type CaptionTileInput } from "./tile";

/** The frame loop (ticker.ts), turned by hand. */
const ticker = vi.hoisted(() => ({ subs: new Set<(dt: number) => void>() }));
vi.mock("@/features/landing/captions/ticker", () => ({
  subscribe: (fn: (dt: number) => void) => {
    ticker.subs.add(fn);
    return () => ticker.subs.delete(fn);
  },
}));
const turn = (dt: number) => {
  for (const fn of [...ticker.subs]) fn(dt);
};

const W = 540;
const H = 960;
const ENGINE: SnapshotEngine = { CaptionRenderer, resolveStyle, ensureFonts, ringBounds, slotBox };
const WORDS = sampleWords(["Hallo", "zusammen"]);

beforeAll(() => {
  loadRealFonts();
  setDefaultFontLoader(nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR }));
});

describe("tileInkBox: what a tile must hold", () => {
  /** The sample as the style breaks it, every letter's own ink measured (tile.ts). */
  const at = (id: string, texts = ["Hallo", "zusammen"]) => {
    const style = resolveStyle(id, {}, { W, H }, { docVersion: DOC_VERSION })!;
    const measured: CaptionStyle = { ...style, boxFit: "ink" };
    const words = sampleWords(texts);
    const layout = layoutPage(buildPages(words, measured, { W, H })[0], measured, { W, H });
    const ink = tileInkBox(layout, style, { ringBounds, slotBox });
    return { style, layout, ink, px: layout.px, outline: (style.stroke?.width ?? 0) * layout.px, first: layout.lines[0], last: layout.lines.at(-1)! };
  };

  it("the letters with their outline, as they are: capitals reach nothing below their line", () => {
    const { layout, ink, px, outline, last } = at("power");
    expect(outline).toBeGreaterThan(0);
    expect(ink.left).toBeCloseTo(layout.box.left - outline, 9);
    expect(ink.right).toBeCloseTo(layout.box.right + outline, 9);
    // (round letters hang a hair under the line)
    expect(ink.bottom - last.baseline - outline).toBeLessThan(0.03 * px);
    expect(ink.bottom).toBeLessThan(layout.box.bottom);
    // a descender counts
    const low = at("minimal", ["Tagsüber", "gejoggt"]);
    expect(low.ink.bottom - low.last.baseline).toBeGreaterThan(0.15 * low.px);
  });

  it("the spoken word's growth (scale) on both sides", () => {
    const { layout, ink, outline } = at("mega");
    expect(layout.box.left - ink.left).toBeGreaterThan(outline + 1);
    expect(layout.box.left - ink.left).toBeCloseTo(ink.right - layout.box.right, 9);
  });

  it("the 3D block: down and right, as far as the spoken word's (× layerScale)", () => {
    const { layout, ink, px, outline, first, last } = at("extrude");
    expect(ink.right).toBeGreaterThanOrEqual(layout.box.right + 0.23 * 1.9 * px);
    expect(ink.bottom).toBeGreaterThanOrEqual(last.baseline + 0.27 * 1.9 * px);
    expect(ink.right - layout.box.right).toBeGreaterThan(layout.box.left - ink.left);
    expect(ink.top).toBeCloseTo(first.baseline - Math.max(...first.words.map((w) => w.ink![0])) - outline, 9);
  });

  it("Glitch's two copies, one to each side", () => {
    const { layout, ink, px } = at("glitch");
    expect(layout.box.left - ink.left).toBeGreaterThan(0.07 * 1.8 * px);
    expect(ink.right - layout.box.right).toBeGreaterThan(0.07 * 1.8 * px);
  });

  it("an underline's bar below the last line, a marker's stroke around its word and its slant", () => {
    const u = at("underline");
    expect(u.ink.bottom).toBeGreaterThanOrEqual(u.last.baseline + (0.17 + 0.16) * u.px - 1e-9);
    const m = at("marker");
    expect(m.layout.box.left - m.ink.left).toBeGreaterThanOrEqual((0.05 + 0.18 / 2) * m.px - 1e-9);
    expect(m.ink.top).toBeLessThanOrEqual(m.first.baseline - 0.86 * m.px);
    expect(m.ink.bottom).toBeGreaterThanOrEqual(m.last.baseline + (1.12 - 0.86) * m.px - 1e-9);
  });

  it("the box around the spoken word (Highlight Box), whichever word it is", () => {
    const { layout, ink, px } = at("boxed");
    expect(layout.box.left - ink.left).toBeGreaterThanOrEqual(0.16 * px - 1e-9);
    expect(ink.right - layout.box.right).toBeGreaterThanOrEqual(0.16 * px - 1e-9);
    expect(at("boxed").ink.top).toBeLessThan(at("boxed").first.baseline - Math.max(...at("boxed").first.words.map((w) => w.ink![0])) - 0.1 * px);
  });

  it("the strips of Word by Word and Headline, with their padding around the ink", () => {
    for (const [id, padX, padY] of [["reveal", 0.26, 0.08], ["headline", 0.16, 0.07], ["typewriter", 0.24, 0.12], ["terminal", 0.3, 0.1]] as const) {
      const { layout, ink, px, first } = at(id);
      expect(layout.box.left - ink.left, id).toBeGreaterThanOrEqual(padX * px - 1e-9);
      expect(ink.right - layout.box.right, id).toBeGreaterThanOrEqual(padX * px - 1e-9);
      expect(ink.top, id).toBeLessThanOrEqual(first.baseline - layout.ink!.top * px - padY * px + 1e-9);
    }
  });

  it("Comic's box with its hard shadow and its slant, more to the shadow's side", () => {
    const { layout, ink, px } = at("comic");
    expect(ink.right - layout.box.right).toBeGreaterThan((0.32 + 0.1) * px);
    expect(layout.box.left - ink.left).toBeGreaterThan(0.32 * px);
    expect(ink.right - layout.box.right).toBeGreaterThan(layout.box.left - ink.left);
    expect(ink.bottom - layout.box.bottom).toBeGreaterThan((0.2 + 0.12) * px - 0.22 * px);
  });

  it("Chat's bubble tail below its box", () => {
    const chat = at("chat");
    const card = at("card");
    // Follow Along's card: the same face, no tail
    expect(chat.ink.bottom - chat.last.baseline).toBeGreaterThan(card.ink.bottom - card.last.baseline + 0.3 * chat.px);
  });

  it("News Bar's band above and below, but not across the frame", () => {
    const { layout, ink, px } = at("news");
    expect(ink.left).toBe(layout.box.left);
    expect(ink.right).toBe(layout.box.right);
    expect(layout.box.top - ink.top).toBeGreaterThan((0.32 + 0.12) * px - 1e-9);
    expect(ink.right - ink.left).toBeLessThan(W * 0.55);
  });

  it("Scribble's ring around any spoken word, its overshoot and stroke (draw.ts ringBounds)", () => {
    const { layout, ink, style, px } = at("scribble");
    for (const r of layout.lines.flatMap((l) => l.words)) {
      const q = ringBounds(style, layout, r);
      expect(ink.left, r.text).toBeLessThanOrEqual(q.left);
      expect(ink.right, r.text).toBeGreaterThanOrEqual(q.right);
      expect(ink.top, r.text).toBeLessThanOrEqual(q.top);
      expect(ink.bottom, r.text).toBeGreaterThanOrEqual(q.bottom);
    }
    // past the padding and the stroke
    expect(layout.box.left - ink.left).toBeGreaterThan((0.18 + 0.1) * px);
  });

  it("a spoken word drawn in another face past its slot (Light & Bold's bold, Magazine's serif in its bars)", async () => {
    for (const id of ["lightbold", "magazine"]) {
      const style = resolveStyle(id, {}, { W, H })!;
      expect((await ensureFonts(style, { lang: "de", text: ["Hallo", "zusammen"] })).ok, id).toBe(true);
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
      expect(b.x).toBeGreaterThan(mg.ink.left + 0.2 * mg.px);
      expect(b.x + b.w).toBeLessThan(mg.ink.right - 0.2 * mg.px);
    }
  });
});

describe("tileScale: as large as the tile holds it", () => {
  const plain = getPreset("power")!;
  const box = (w: number, h: number) => ({ left: 0, right: w, top: 0, bottom: h });

  it("a wide sample fills the width, a tall one the height, each with air around it", () => {
    expect(tileScale(box(400, 60), plain, 300, 200) * 400).toBeCloseTo(300 / 1.12, 9);
    expect(tileScale(box(250, 240), plain, 300, 200) * 240).toBeCloseTo(200 / 1.16, 9);
  });

  it("a short word doesn't fill it: a loud style still looks louder than a quiet one", () => {
    const at = tileScale(box(60, 30), plain, 300, 200);
    expect(at).toBe(tileScale(box(120, 30), plain, 300, 200));
    expect(at * 60).toBeLessThan(300 / 3);
  });

  it("a band is as wide as the frame: the tile never shows its ends", () => {
    const news = getPreset("news")!;
    expect(tileScale(box(530, 40), news, 300, 200)).toBeCloseTo(300 / W, 9);
    expect(tileScale(box(530, 40), plain, 300, 200)).toBeLessThan(300 / W);
  });
});

describe("the tiles on a canvas (the real engine)", { timeout: 60_000 }, () => {
  type Tile = HTMLCanvasElement & { dataset: Record<string, string | undefined> };
  /** A tile's canvas on the page (the phone's three columns). */
  const tile = (w = 118, h = 79) => Object.assign(createCanvas(1, 1), { clientWidth: w, clientHeight: h, dataset: {} }) as unknown as Tile;
  const data = (c: HTMLCanvasElement) => {
    const n = c as unknown as Canvas;
    return n.getContext("2d").getImageData(0, 0, n.width, n.height).data;
  };
  const input = (presetId: string, more: Partial<CaptionTileInput> = {}): CaptionTileInput => ({
    engine: ENGINE,
    presetId,
    words: WORDS,
    lang: "de",
    docVersion: DOC_VERSION,
    ...more,
  });
  /** Where a canvas is painted, px; `min` leaves out what is fainter (halos, glows). */
  const painted = (c: HTMLCanvasElement, min = 0) => {
    const d = data(c);
    const b = { left: c.width, right: -1, top: c.height, bottom: -1 };
    for (let y = 0; y < c.height; y++) {
      for (let x = 0; x < c.width; x++) {
        if (d[(y * c.width + x) * 4 + 3] <= min) continue;
        b.left = Math.min(b.left, x);
        b.right = Math.max(b.right, x);
        b.top = Math.min(b.top, y);
        b.bottom = Math.max(b.bottom, y);
      }
    }
    return b;
  };
  /** An engine that writes down what it draws. */
  const recording = () => {
    const shown: { t: number; lines: string[][]; wordP: number; active: number; last: number; lastStart: number }[] = [];
    class Recording extends CaptionRenderer {
      draw(ctx: Parameters<CaptionRenderer["draw"]>[0], t: number) {
        const st = super.draw(ctx, t);
        if (st) {
          const page = this.pages[st.page];
          shown.push({
            t,
            lines: this.layout(st.page).lines.map((l) => l.words.map((w) => w.text)),
            wordP: st.wordP,
            active: st.active,
            last: page.words.length - 1,
            lastStart: page.words[page.words.length - 1].start,
          });
        }
        return st;
      }
    }
    return { engine: { ...ENGINE, CaptionRenderer: Recording } as SnapshotEngine, shown };
  };

  beforeEach(() => {
    vi.stubGlobal("document", { createElement: () => createCanvas(1, 1) });
    vi.stubGlobal("window", { devicePixelRatio: 3 });
    ticker.subs.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("draw the caption and nothing else: clear around it, every style whole and in the middle", async () => {
    for (const id of LAUNCH_PRESETS) {
      const canvas = tile();
      expect(await drawCaptionTile(canvas, input(id)), id).toBe(true);
      expect([canvas.width, canvas.height], id).toEqual([354, 237]);
      const ink = painted(canvas, 128);
      const band = getPreset(id, DOC_VERSION)!.box?.mode === "band";
      if (band) expect([ink.left, ink.right], id).toEqual([0, 353]);
      else {
        expect(ink.left, id).toBeGreaterThanOrEqual(6);
        expect(ink.right, id).toBeLessThanOrEqual(353 - 6);
        // (the last word is the spoken one: a mark on it alone may weigh to one side)
        expect(Math.abs(ink.left + ink.right - 353) / 2, id).toBeLessThan(0.05 * 354);
      }
      expect(ink.top, id).toBeGreaterThanOrEqual(6);
      expect(ink.bottom, id).toBeLessThanOrEqual(236 - 6);
      expect(Math.abs(ink.top + ink.bottom - 236) / 2, id).toBeLessThan(0.06 * 237);
      // large: it fills most of the tile's width, except where one short word stands alone
      if (id !== "punch") expect(ink.right - ink.left, id).toBeGreaterThan(0.6 * 354);
    }
  });

  it("device pixels, up to 3×", async () => {
    vi.stubGlobal("window", { devicePixelRatio: 4 });
    const canvas = tile(100, 72);
    await drawCaptionTile(canvas, input("power"));
    expect([canvas.width, canvas.height]).toEqual([300, 216]);
    vi.stubGlobal("window", { devicePixelRatio: 1 });
    await drawCaptionTile(canvas, input("power"));
    expect([canvas.width, canvas.height]).toEqual([100, 72]);
  });

  it("one word under the other where that is larger; two short ones stay on a line", async () => {
    const { engine, shown } = recording();
    const lines = async (presetId: string, ...texts: string[]) => {
      shown.length = 0;
      await drawCaptionTile(tile(), input(presetId, { engine, words: sampleWords(texts) }));
      return shown[0].lines;
    };
    expect(await lines("power", "Hallo", "zusammen")).toEqual([["HALLO"], ["ZUSAMMEN"]]);
    expect(await lines("karaoke", "Hallo", "zusammen")).toEqual([["Hallo"], ["zusammen"]]);
    // stacked they would stand there as a tower
    expect(await lines("power", "Hey", "so")).toEqual([["HEY", "SO"]]);
    expect(await lines("glitch", "Hey", "so")).toEqual([["HEY", "SO"]]);
    // one line by nature: Clipper, and a band across the frame
    expect(await lines("clipper", "Hallo", "zusammen")).toEqual([["HALLO", "ZUSAMMEN"]]);
    expect(await lines("news", "Hallo", "zusammen")).toEqual([["HALLO", "ZUSAMMEN"]]);
  });

  it("a style of one word per caption shows the sample's first word, the others the last one spoken", async () => {
    const { engine, shown } = recording();
    await drawCaptionTile(tile(), input("punch", { engine }));
    await drawCaptionTile(tile(), input("power", { engine, overrides: { wordsPerPage: 1 } }));
    await drawCaptionTile(tile(), input("power", { engine }));
    expect(shown.map((s) => s.lines.flat().length)).toEqual([1, 1, 2]);
    expect(shown.map((s) => s.t)).toEqual([0.3, 0.3, 0.8]);
  });

  it("a typing wipe is drawn typed in: Typewriter and Terminal wait for the last piece of a Japanese word, other tiles keep their time", async () => {
    const { engine, shown } = recording();
    for (const presetId of ["typewriter", "terminal"]) {
      const words = sampleWords(["今日は", "三つの"]);
      shown.length = 0;
      expect(await drawCaptionTile(tile(), input(presetId, { engine, words, lang: "ja" }))).toBe(true);
      const [d] = shown;
      // "三つの" is cut into pieces that start after it does: the last one is the one being typed, and it is typed in
      expect(d.lastStart, presetId).toBeGreaterThan(words[1].start);
      expect(d.active, presetId).toBe(d.last);
      expect(d.wordP, presetId).toBe(1);
      expect(d.t, presetId).toBeGreaterThan(words[1].start + 0.3);
      // the English tile: its last word starts the page's last unit
      shown.length = 0;
      const en = sampleWords(["Hey", "everyone"]);
      await drawCaptionTile(tile(), input(presetId, { engine, words: en, lang: "en" }));
      expect([shown[0].t, shown[0].wordP]).toEqual([en[1].start + 0.3, 1]);
    }
    // a style without the typing wipe keeps its time in Japanese too, settled or not
    shown.length = 0;
    const ja = sampleWords(["今日は", "三つの"]);
    await drawCaptionTile(tile(), input("karaoke", { engine, words: ja, lang: "ja" }));
    expect(shown[0].t).toBe(ja[1].start + 0.3);
  });

  it("the doc's version and its own look reach the style; a shaped face never downloads HarfBuzz for a tile", async () => {
    const resolve = vi.fn(resolveStyle);
    const ensure = vi.fn(ensureFonts);
    const engine: SnapshotEngine = { ...ENGINE, resolveStyle: resolve, ensureFonts: ensure };
    await drawCaptionTile(tile(), input("script", { engine, overrides: { sizeScale: 1.2 }, docVersion: 2 }));
    expect(resolve).toHaveBeenCalledWith("script", { sizeScale: 1.2 }, { W, H }, { docVersion: 2 });
    expect(ensure).toHaveBeenCalledWith(expect.objectContaining({ presetId: "script" }), expect.objectContaining({ unshaped: true }));
  });

  it("onFontsLoading runs before the fonts are awaited; after an abort nothing is drawn", async () => {
    let release = () => {};
    const held = new Promise<void>((r) => (release = r));
    const engine: SnapshotEngine = { ...ENGINE, ensureFonts: (style, o) => held.then(() => ensureFonts(style, o)) };
    const canvas = tile();
    const ac = new AbortController();
    const onFontsLoading = vi.fn();
    const drawing = drawCaptionTile(canvas, input("power", { engine }), { onFontsLoading, signal: ac.signal });
    expect(onFontsLoading).toHaveBeenCalledTimes(1);
    ac.abort();
    release();
    expect(await drawing).toBe(false);
    expect(canvas.width).toBe(1);
  });

  it("Off (none) and fonts that fail draw nothing", async () => {
    const onFontsLoading = vi.fn();
    expect(await drawCaptionTile(tile(), input("none"), { onFontsLoading })).toBe(false);
    expect(onFontsLoading).not.toHaveBeenCalled();
    const canvas = tile();
    const failing: SnapshotEngine = { ...ENGINE, ensureFonts: () => Promise.reject(new Error("offline")) };
    expect(await drawCaptionTile(canvas, input("power", { engine: failing }))).toBe(false);
    expect(canvas.width).toBe(1);
  });

  it("no two tiles show nearly the same picture", async () => {
    // each on its dark stage, in CSS pixels: the mean difference per colour channel (0–255)
    const seen = async (id: PresetId) => {
      const big = tile();
      await drawCaptionTile(big, input(id));
      const small = createCanvas(118, 79);
      const ctx = small.getContext("2d");
      ctx.fillStyle = "#1B1A22";
      ctx.fillRect(0, 0, 118, 79);
      ctx.drawImage(big as unknown as Canvas, 0, 0, 118, 79);
      return ctx.getImageData(0, 0, 118, 79).data;
    };
    const shots = new Map<PresetId, Uint8ClampedArray>();
    for (const id of LAUNCH_PRESETS) shots.set(id, await seen(id));
    const apart: [number, string][] = [];
    for (const [i, a] of LAUNCH_PRESETS.entries()) {
      for (const b of LAUNCH_PRESETS.slice(i + 1)) {
        const [x, y] = [shots.get(a)!, shots.get(b)!];
        let sum = 0;
        for (let k = 0; k < x.length; k++) sum += Math.abs(x[k] - y[k]);
        apart.push([sum / (118 * 79 * 3), `${a} / ${b}`]);
      }
    }
    apart.sort((p, q) => p[0] - q[0]);
    // closest: Subtitle Bar and Minimal at 12.7, the same face with and without a bar (half of all pairs are over 30)
    expect(apart[0][0], `${apart[0][1]} look alike`).toBeGreaterThan(10);
  });

  describe("a tile that speaks", () => {
    /** The canvas's picture, to compare. */
    const picture = (c: HTMLCanvasElement) => Buffer.from(data(c)).toString("base64");

    it("says the sample twice in under three seconds and ends exactly on the still", async () => {
      for (const id of ["karaoke", "reveal", "typewriter", "punch", "scribble"]) {
        const { engine, shown } = recording();
        const canvas = tile();
        await drawCaptionTile(canvas, input(id, { engine }));
        const still = picture(canvas);
        const stillAt = shown[0].t;
        shown.length = 0;
        await playCaptionTile(canvas, input(id, { engine }), new AbortController().signal);
        expect(canvas.dataset.playing, id).toBe("");
        const seen = new Set<string>();
        let sec = 0;
        while (ticker.subs.size) {
          turn(1 / 30);
          sec += 1 / 30;
          seen.add(picture(canvas));
          expect(sec, `${id} never ends`).toBeLessThan(4);
        }
        expect(sec, id).toBeGreaterThan(1.2);
        expect(sec, id).toBeLessThan(3);
        expect(seen.size, id).toBeGreaterThan(1);
        // spoken from its first word on, and once more
        const times = shown.map((d) => d.t);
        expect(times[0], id).toBeLessThan(0.1);
        expect(times.filter((t, i) => i > 0 && t < times[i - 1]), id).toHaveLength(1);
        // (a moment that looks like the one before isn't drawn again)
        expect(times.at(-1), id).toBeLessThanOrEqual(stillAt);
        expect(canvas.dataset.playing, id).toBeUndefined();
        expect(picture(canvas), id).toBe(still);
      }
    });

    it("stops on the still when another tile is picked", async () => {
      const canvas = tile();
      await drawCaptionTile(canvas, input("reveal"));
      const still = picture(canvas);
      const ac = new AbortController();
      await playCaptionTile(canvas, input("reveal"), ac.signal);
      turn(0.1);
      expect(picture(canvas)).not.toBe(still);
      ac.abort();
      expect(ticker.subs.size).toBe(0);
      expect(canvas.dataset.playing).toBeUndefined();
      expect(picture(canvas)).toBe(still);
    });

    it("never starts once it was stopped", async () => {
      const canvas = tile();
      await drawCaptionTile(canvas, input("karaoke"));
      const still = picture(canvas);
      const ac = new AbortController();
      const playing = playCaptionTile(canvas, input("karaoke"), ac.signal);
      ac.abort();
      await playing;
      expect(ticker.subs.size).toBe(0);
      expect(canvas.dataset.playing).toBeUndefined();
      expect(picture(canvas)).toBe(still);
    });
  });
});
