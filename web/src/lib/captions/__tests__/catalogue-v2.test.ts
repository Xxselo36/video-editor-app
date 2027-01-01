/**
 * Catalogue v2, wave 1: the engine additions (page-in rise / bounce /
 * stomp, wipe, bar highlight, gradient stops, the spoken word's gradient,
 * hard shadow layers) and the six new presets (Color Edge, 3D, Marker,
 * Underline, Metal, Glitch). The shipped twelve keep their pixels: the
 * parity check is in the wave's evidence; here the rules each addition
 * follows.
 */
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";
import { beforeAll, describe, expect, it } from "vitest";
import {
  BAR_GAP_SHARE,
  MAX_SHADOW_LAYERS,
  barGeometry,
  gradientFor,
  pageAlpha,
  pageBounds,
  pageScale,
  pageShift,
} from "../draw";
import { ANIM_STEPS, drawCaptions, frameState } from "../engine";
import { ensureFonts } from "../fonts";
import { buildPages, layoutPage } from "../layout";
import { nodeFontLoader } from "../node/fonts";
import { LAUNCH_PRESETS, PICKER_ORDER, PRESET_GROUPS, extrusion, getPreset, listPresets, resolveStyle } from "../presets";
import { presetSupport } from "../scripts";
import type { CaptionStyle, Ctx2D, PresetId } from "../types";
import { FONTS_DIR, loadRealFonts, timed } from "./helpers";

const NEW: PresetId[] = ["edge", "extrude", "marker", "underline", "metal", "glitch"];
const W = 540;
const H = 960;
const TEXT = "Heute zeige ich dir drei schnelle Tipps für mehr Reichweite";

beforeAll(async () => {
  loadRealFonts();
  const loader = nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR });
  for (const id of NEW) {
    const st = await ensureFonts(resolveStyle(id, {}, { W, H })!, { lang: "de", text: TEXT.split(" "), loader });
    expect(st.ok, id).toBe(true);
  }
}, 60_000);

describe("catalogue v2 presets (wave 1)", () => {
  it("append the six new ids after the shipped twelve", () => {
    expect(LAUNCH_PRESETS.slice(12, 18)).toEqual(NEW);
    expect(LAUNCH_PRESETS).not.toContain("cyber");
  });

  it("put every launch preset in exactly one picker section, in catalogue order", () => {
    expect([...PICKER_ORDER].sort()).toEqual([...LAUNCH_PRESETS].sort());
    expect(PRESET_GROUPS.map((g) => g.id)).toEqual(["hook", "sync", "read", "style", "fx"]);
    const at = (id: PresetId) => PRESET_GROUPS.find((g) => g.presets.includes(id))!.id;
    expect(NEW.map(at)).toEqual(["hook", "hook", "sync", "sync", "fx", "fx"]);
    // the picker order: Color Edge after Clipper, 3D after Headline (wave 2); Metal between Sunset and
    // Glitch. Waves 2 and 3a's looks sit in between and after (catalogue-v2-wave2-presets.test.ts,
    // catalogue-v2-wave3a-presets.test.ts). One Word follows the speech: with the others that do.
    expect(PRESET_GROUPS[0].presets).toEqual(
      ["power", "mega", "clipper", "edge", "headline", "extrude", "sticker", "banner", "comic"],
    );
    expect(PRESET_GROUPS[1].presets).toEqual(
      ["karaoke", "reveal", "punch", "boxed", "pills", "marker", "underline", "scribble", "lightbold"],
    );
    expect(PRESET_GROUPS[4].presets).toEqual(["neon", "gradient", "metal", "glitch", "pixel", "terminal"]);
  });

  it("offer a highlight colour on all six", () => {
    const info = Object.fromEntries(listPresets().map((p) => [p.id, p]));
    for (const id of NEW) expect(info[id].hasHighlight, id).toBe(true);
  });

  it("use shipped fonts only and say where they can't caption", () => {
    expect(presetSupport("edge", "ru").level).toBe("unavailable"); // Anton has no Cyrillic
    expect(presetSupport("marker", "ru")).toMatchObject({ level: "fallback", font: "montserrat-800" });
    expect(presetSupport("marker", "hi")).toMatchObject({ level: "native", font: "poppins-800" });
    for (const id of ["extrude", "underline", "metal", "glitch"]) {
      expect(presetSupport(id, "ru").level, id).toBe("native");
      expect(presetSupport(id, "hi").level, id).toBe("unavailable");
    }
    for (const id of NEW) expect(presetSupport(id, "ja")).toMatchObject({ level: "fallback", deferred: true });
  });

  it("Color Edge: dark letters in a cyan edge, the spoken word full of it; a picked colour recolours both", () => {
    const s = getPreset("edge")!;
    expect([s.fill.color, s.stroke!.color]).toEqual(["#0D0D10", "#3DF5FF"]);
    expect(s.highlight).toMatchObject({ mode: "scale", color: "#3DF5FF", stroke: "#0D0D10", strokeFollows: true });
    for (const docVersion of [2, 3]) {
      const red = resolveStyle("edge", { highlightColor: "#FF8A00" }, { W, H }, { docVersion })!;
      expect([red.fill.color, red.stroke!.color, red.highlight.color, red.highlight.stroke]).toEqual(["#0D0D10", "#FF8A00", "#FF8A00", "#0D0D10"]);
    }
    // the letters' own colour leaves the edge alone, and no other style's outline follows its highlight
    expect(resolveStyle("edge", { textColor: "#1D4ED8" })!.stroke!.color).toBe("#3DF5FF");
    for (const id of LAUNCH_PRESETS) {
      if (id === "edge" || !getPreset(id)!.stroke) continue;
      expect(resolveStyle(id, { highlightColor: "#FF8A00" })!.stroke!.color, id).toBe(getPreset(id)!.stroke!.color);
    }
  });

  it("Marker: black letters without an outline on a yellow stroke; Underline: a thick orange line", () => {
    expect(getPreset("marker")!.highlight).toMatchObject({ mode: "bar", color: "#F4FF3D", textColor: "#111111", stroke: "none" });
    const line = getPreset("underline")!.highlight;
    expect([line.color, line.thickness]).toEqual(["#FF5A1F", 0.16]);
  });

  it("Glitch: a red and a cyan copy apart, further for the spoken word, which keeps the text's white", () => {
    const s = getPreset("glitch")!;
    expect(s.shadows!.map((l) => [l.color, l.dx, l.dy])).toEqual([["#FF1F5A", -0.07, 0.015], ["#00E5FF", 0.07, -0.015]]);
    expect(s.highlight).toEqual({ mode: "scale", scale: 1.08, layerScale: 1.8 });
  });

  it("3D: twenty layers from the deep berry far out to pink near the letters", () => {
    const L = getPreset("extrude")!.shadows!;
    expect(L).toHaveLength(20);
    expect(L[0]).toEqual({ color: "#7A0A42", opacity: 1, dx: 0.23, dy: 0.27 });
    expect(L[1]).toEqual({ color: "#810E46", opacity: 1, dx: 0.2185, dy: 0.2565 });
    expect(L[19]).toEqual({ color: "#FF4F97", opacity: 1, dx: 0.0115, dy: 0.0135 });
    expect(extrusion(1, 0.1, 0.2, "#000000", "#FFFFFF")).toEqual([{ color: "#FFFFFF", opacity: 1, dx: 0.1, dy: 0.2 }]);
    expect(L.length).toBeLessThanOrEqual(MAX_SHADOW_LAYERS);
  });
});

describe("page-in additions", () => {
  const style = (pageIn: CaptionStyle["animation"]["pageIn"]) => {
    const s = getPreset("power")!;
    s.animation.pageIn = pageIn;
    return s;
  };
  const layout = { lineH: 100 } as Parameters<typeof pageShift>[1];

  it("rise slides up from below while it fades in, and settles in place", () => {
    const s = style("rise");
    expect(pageShift(s, layout, 0.5 / ANIM_STEPS)).toBeGreaterThan(30);
    expect(pageShift(s, layout, 0.5)).toBeGreaterThan(0);
    expect(pageShift(s, layout, 1)).toBe(0);
    expect(pageAlpha(s, 0.5 / ANIM_STEPS)).toBeLessThan(0.3);
    expect(pageAlpha(s, 1)).toBe(1);
    expect(pageScale(s, 0.3)).toBe(1);
  });

  it("bounce springs past its size, stomp lands from big; both end at 1", () => {
    const steps = Array.from({ length: ANIM_STEPS }, (_, k) => (k + 0.5) / ANIM_STEPS);
    const bounce = steps.map((p) => pageScale(style("bounce"), p));
    expect(Math.max(...bounce)).toBeGreaterThan(1.05);
    expect(Math.max(...bounce)).toBeLessThan(1.11);
    expect(bounce[0]).toBeLessThan(1);
    const stomp = steps.map((p) => pageScale(style("stomp"), p));
    expect(stomp[0]).toBeGreaterThan(1.3);
    expect(stomp.every((v, i) => i === 0 || v <= stomp[i - 1])).toBe(true);
    for (const k of ["bounce", "stomp", "rise"] as const) expect(pageScale(style(k), 1)).toBe(1);
  });

  it("pop and fade keep their curves exactly", () => {
    const p = 0.25;
    const c1 = 1.70158;
    const back = 1 + (c1 + 1) * Math.pow(p - 1, 3) + c1 * Math.pow(p - 1, 2);
    expect(pageScale(style("pop"), p)).toBe(0.8 + 0.2 * back);
    expect(pageAlpha(style("fade"), p)).toBe(1 - Math.pow(1 - p, 3));
    expect(pageShift(style("fade"), layout, p)).toBe(0);
  });
});

describe("gradient stops", () => {
  function recorder() {
    const stops: [number, string][] = [];
    const ctx = { createLinearGradient: () => ({ addColorStop: (o: number, c: string) => stops.push([o, c]) }) } as unknown as Ctx2D;
    return { ctx, stops };
  }
  const r = { k: 0, text: "A", x: 0, width: 10, baseline: 100, px: 50 };

  it("two colours without stops are 0 and 1, as the gradient always was", () => {
    const { ctx, stops } = recorder();
    gradientFor(ctx, r, ["#FFD36E", "#FF5E62"]);
    expect(stops).toEqual([
      [0, "#FFD36E"],
      [1, "#FF5E62"],
    ]);
  });

  it("up to four colours at their own stops (Metal's hard horizon)", () => {
    const { ctx, stops } = recorder();
    gradientFor(ctx, r, ["#FFFFFF", "#BFC8DC", "#262B47", "#DCE3F2"], [0, 0.5, 0.53, 1]);
    expect(stops.map((s) => s[0])).toEqual([0, 0.5, 0.53, 1]);
    const even = recorder();
    gradientFor(even.ctx, r, ["#000", "#111", "#222"]);
    expect(even.stops.map((s) => s[0])).toEqual([0, 0.5, 1]);
  });
});

describe("resolveStyle for the new presets", () => {
  it("a highlight colour replaces Metal's gold, a text colour its silver", () => {
    const m = resolveStyle("metal", { highlightColor: "#FF5CA8", textColor: "#FFE600" })!;
    expect(m.highlight.gradient).toBeUndefined();
    expect(m.highlight.stops).toBeUndefined();
    expect(m.highlight.color).toBe("#FF5CA8");
    expect(m.fill).toEqual({ color: "#FFE600" });
    expect(resolveStyle("metal")!.highlight.gradient).toHaveLength(4);
  });

  it("a highlight colour recolours Marker's and Underline's bar", () => {
    expect(resolveStyle("marker", { highlightColor: "#38BDF8" })!.highlight).toMatchObject({ mode: "bar", color: "#38BDF8" });
    expect(resolveStyle("underline", { highlightColor: "#22E55B" })!.highlight.color).toBe("#22E55B");
  });

  it("the bar's wipe stays with any entrance but None", () => {
    expect(resolveStyle("marker", { animation: "pop" })!.animation).toMatchObject({ pageIn: "pop", wordIn: "wipe" });
    expect(resolveStyle("marker", { animation: "fade" })!.animation).toMatchObject({ pageIn: "fade", wordIn: "wipe" });
    expect(resolveStyle("marker", { animation: "none" })!.animation).toMatchObject({ pageIn: "none", wordIn: "none" });
    expect(resolveStyle("edge", { animation: "fade" })!.animation.pageIn).toBe("fade");
    expect(resolveStyle("edge")!.animation.pageIn).toBe("rise");
  });
});

/** Ink bounds (alpha > 0) of a W×H RGBA buffer, or null. */
function inkOf(data: Uint8ClampedArray) {
  let x0 = W, y0 = H, x1 = -1, y1 = -1;
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      if (data[(y * W + x) * 4 + 3] === 0) continue;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
    }
  }
  return x1 < 0 ? null : { x0, y0, x1, y1 };
}

describe("drawing", () => {
  it("pageBounds holds every state of every new preset (the bitmap cache never clips)", () => {
    const canvas = createCanvas(W, H);
    const ctx = canvas.getContext("2d") as unknown as Ctx2D & { getImageData: (...a: number[]) => { data: Uint8ClampedArray } };
    for (const id of NEW) {
      const style = resolveStyle(id, {}, { W, H })!;
      const words = timed(TEXT);
      const pages = buildPages(words, style, { W, H, lang: "de" });
      const A = style.animation;
      for (const w of words.slice(0, 6)) {
        for (let k = 0; k <= ANIM_STEPS; k++) {
          const t = w.start + (k < ANIM_STEPS ? ((k + 0.5) / ANIM_STEPS) * Math.max(A.pageInSec, A.wordInSec) : 0.25);
          ctx.clearRect(0, 0, W, H);
          const res = drawCaptions(ctx, pages, t, style, { W, H, lang: "de" });
          if (!res) continue;
          const ink = inkOf(ctx.getImageData(0, 0, W, H).data);
          const b = pageBounds(res.layout, style);
          expect(ink, `${id} t=${t}`).not.toBeNull();
          const msg = `${id} t=${t} ${JSON.stringify(ink)} in ${JSON.stringify(b)}`;
          expect(ink!.x0, msg).toBeGreaterThanOrEqual(b.x);
          expect(ink!.y0, msg).toBeGreaterThanOrEqual(b.y);
          expect(ink!.x1, msg).toBeLessThan(b.x + b.w);
          expect(ink!.y1, msg).toBeLessThan(b.y + b.h);
        }
      }
    }
  }, 60_000);

  it("Marker's band leaves the space before and after the spoken word readable", () => {
    const style = resolveStyle("marker", {}, { W, H })!;
    const page = buildPages(timed(TEXT), style, { W, H, lang: "de" })[0];
    const layout = layoutPage(page, style, { W, H, lang: "de" });
    for (const line of layout.lines) {
      line.words.forEach((r, i) => {
        const g = barGeometry(style, layout, r);
        const left = Math.min(g.x, g.x + g.slant); // the band's leftmost corner
        const right = Math.max(g.x + g.w, g.x + g.slant + g.w);
        const prev = line.words[i - 1];
        const next = line.words[i + 1];
        if (prev) expect(left - (prev.x + prev.width), r.text).toBeGreaterThanOrEqual((1 - BAR_GAP_SHARE) * (r.x - (prev.x + prev.width)) - 1e-6);
        if (next) expect(next.x - right, r.text).toBeGreaterThanOrEqual((1 - BAR_GAP_SHARE) * (next.x - (r.x + r.width)) - 1e-6);
      });
    }
  });

  it("a bar wider than the room shrinks its padding and slant together", () => {
    const style = resolveStyle("marker", {}, { W, H })!;
    style.highlight.padX = 0.3;
    style.highlight.slant = 0.4;
    const page = buildPages(timed("aa bb cc"), style, { W, H })[0];
    const layout = layoutPage(page, style, { W, H });
    const mid = layout.lines[0].words[1];
    const g = barGeometry(style, layout, mid);
    const gap = mid.x - (layout.lines[0].words[0].x + layout.lines[0].words[0].width);
    expect(mid.x - g.x).toBeCloseTo(BAR_GAP_SHARE * gap, 6); // padX + slant/2 = the room
    expect(g.slant / (mid.x - g.x - g.slant / 2)).toBeCloseTo(0.4 / 0.3, 6); // ratio kept
    // a word alone on its line keeps the preset's values
    const lone = layoutPage(buildPages(timed("aa"), style, { W, H })[0], style, { W, H });
    const r = lone.lines[0].words[0];
    expect(r.x - barGeometry(style, lone, r).x).toBeCloseTo((0.3 + 0.2) * r.px, 6);
  });

  it("wipe grows the bar from the left while the word comes in", () => {
    const style = resolveStyle("underline", {}, { W, H })!;
    const page = buildPages(timed("eins zwei"), style, { W, H })[0];
    const layout = layoutPage(page, style, { W, H });
    const r = layout.lines[0].words[1];
    const full = barGeometry(style, layout, r, 1);
    const part = barGeometry(style, layout, r, 0.4);
    expect(part.x).toBe(full.x);
    expect(part.w).toBeCloseTo(0.4 * full.w, 9);
    // the engine steps the wipe like any word-in
    const st = frameState([page], page.words[1].start + 0.01, style)!;
    expect(st.wordP).toBeLessThan(1);
  });

  it("Glitch's spoken word splits wider than the others (layerScale)", () => {
    const canvas = createCanvas(W, H);
    const ctx = canvas.getContext("2d") as unknown as Ctx2D & { getImageData: (...a: number[]) => { data: Uint8ClampedArray } };
    const style = resolveStyle("glitch", {}, { W, H })!;
    const words = timed("MMM MMM");
    const pages = buildPages(words, style, { W, H });
    const redRun = (k: number) => {
      ctx.clearRect(0, 0, W, H);
      const res = drawCaptions(ctx, pages, words[1].start + 0.2, style, { W, H })!;
      const r = res.layout.lines[0].words[k];
      const d = ctx.getImageData(0, 0, W, H).data;
      // the red copy left of the word's own left edge, on its middle row
      const y = Math.round(r.baseline - r.px * 0.35);
      let n = 0;
      for (let x = Math.floor(r.x) - 1; x > r.x - r.px; x--) {
        const i = (y * W + x) * 4;
        if (d[i] > 150 && d[i + 1] < 120 && d[i + 3] > 100) n++;
      }
      return n;
    };
    expect(redRun(1)).toBeGreaterThan(redRun(0));
  });
});
