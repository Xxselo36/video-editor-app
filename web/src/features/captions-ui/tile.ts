/**
 * A caption style's tile (the start screen's "Untertitel wählen", the
 * editor's Style tab): a sample in the style and nothing else, drawn by
 * the real caption engine, as large as the tile holds it. Side by side
 * the looks then differ by their own shapes and colours, not by the
 * picture behind them. The canvas stays clear around the caption; the
 * dark stage it stands on is the tile's CSS (--caption-stage), there
 * before the fonts are.
 *
 * At rest a tile is a still: the last word spoken, its animation settled.
 * playCaptionTile speaks the sample twice, so the user sees how the style
 * moves, and ends on that still (useCaptionTile.ts decides when).
 */
import { subscribe } from "@/features/landing/captions/ticker";
import type { CaptionStyle, CaptionWord, Ctx2D, PageLayout, StyleOverrides } from "@/lib/captions/types";
import { oneWordPerPage, snapshotTime, type Box, type SnapshotEngine } from "./snapshot";

export type CaptionTileInput = {
  engine: SnapshotEngine;
  presetId: string;
  overrides?: Record<string, unknown>;
  /** The sample (snapshot.ts sampleWords). */
  words: readonly CaptionWord[];
  lang?: string;
  /** The doc's version (EditDoc `v`); DOC_VERSION for a doc not made yet (start screen). */
  docVersion: number;
};

/** The upright frame a tile's caption is laid out on, before it is scaled to the tile. */
const FRAME = { W: 540, H: 960 } as const;
/** The share of the frame's width a tile shows at least: a short word doesn't fill it, so a loud style still looks louder than a quiet one. */
const MIN_SHARE = 0.42;
/** Air around the caption, × its own width and height. */
const AIR_X = 1.12;
const AIR_Y = 1.16;
/** Times a tile speaks its sample when it plays, and the rest in between (s). */
const RUNS = 2;
const REST = 0.7;

/**
 * The caption's box with what a style draws past the text, so a tile
 * never cuts its signature off, and stands it in its middle: without a box
 * behind them the letters count as they are (capitals reach nothing below
 * their line; measured where the layout carries their ink), with their
 * outline. A "scale" highlight draws the spoken word bigger around its own
 * centre, hard shadow layers (3D block, colour split; the spoken word's
 * further out) reach past the letters, a box around the spoken word adds
 * its padding, and a bar
 * highlight reaches past its word (padding and half its slant) and above
 * the first line (a marker) or below the last one (an underline).
 * A box drawn behind the text (a label, a card, a bubble, word pills)
 * adds its padding around the real ink, its hard shadow, a bubble's
 * tail and, slanted, half its slant; a full-width band adds its padding
 * above and below (it runs off the tile's sides, as on the video); a ring
 * around the spoken word adds its padding and stroke; a spoken word in
 * another face (Magazine's serif italic) may reach past its slot.
 */
export function tileInkBox(
  layout: PageLayout,
  style: CaptionStyle,
  engine: Pick<SnapshotEngine, "ringBounds" | "slotBox">,
): Box {
  let { left, right, top, bottom } = layout.box;
  const px = layout.px;
  const H = style.highlight;
  const B = style.box;
  if (!B) {
    const letters = layout.lines.flatMap((l) => l.words).filter((w) => w.ink);
    if (letters.length) {
      top = Math.min(...letters.map((w) => w.baseline - w.ink![0]));
      bottom = Math.max(...letters.map((w) => w.baseline + w.ink![1]));
    }
    const outline = (style.stroke?.width ?? 0) * px;
    left -= outline;
    right += outline;
    top -= outline;
    bottom += outline;
  }
  if (H.mode === "font") {
    // any word may be the spoken one: where it is drawn then (draw.ts slotBox, its overflow included)
    for (const r of layout.lines.flatMap((l) => l.words)) {
      const b = engine.slotBox(r, true);
      left = Math.min(left, b.x);
      right = Math.max(right, b.x + b.w);
    }
  }
  if (H.mode === "scale") {
    const widest = Math.max(...layout.lines.flatMap((l) => l.words.map((w) => w.width)));
    const grow = (((H.scale ?? 1.12) - 1) * widest) / 2;
    left -= grow;
    right += grow;
  }
  const layers = style.shadows ?? [];
  if (layers.length) {
    const k = Math.max(1, H.layerScale ?? 1) * px;
    left += Math.min(0, ...layers.map((l) => l.dx)) * k;
    right += Math.max(0, ...layers.map((l) => l.dx)) * k;
    top += Math.min(0, ...layers.map((l) => l.dy)) * k;
    bottom += Math.max(0, ...layers.map((l) => l.dy)) * k;
  }
  if (H.mode === "box" && !B) {
    const padX = (H.padX ?? 0.18) * px;
    const padY = (H.padY ?? 0.08) * px;
    left = Math.min(left, layout.box.left - padX);
    right = Math.max(right, layout.box.right + padX);
    bottom += padY;
    top -= padY;
  }
  if (H.mode === "bar") {
    const side = ((H.padX ?? 0.06) + (H.slant ?? 0) / 2) * px;
    left -= side;
    right += side;
    const offset = H.offset ?? 0.12;
    const first = layout.lines[0];
    const last = layout.lines[layout.lines.length - 1];
    if (first) top = Math.min(top, first.baseline + offset * px);
    if (last) bottom = Math.max(bottom, last.baseline + (offset + (H.thickness ?? 0.08)) * px);
  }
  if (H.mode === "circle") {
    // any word may be the spoken one: the ring around each (its outline, overshoot and stroke)
    for (const r of layout.lines.flatMap((l) => l.words)) {
      const q = engine.ringBounds(style, layout, r);
      left = Math.min(left, q.left);
      right = Math.max(right, q.right);
      top = Math.min(top, q.top);
      bottom = Math.max(bottom, q.bottom);
    }
  }
  if (B && style.boxFit === "ink") {
    // the box hugs the real ink (accents, descenders), plus its padding
    const first = layout.lines[0];
    const last = layout.lines[layout.lines.length - 1];
    if (layout.ink && first && last) {
      top = Math.min(top, first.baseline - layout.ink.top * px);
      bottom = Math.max(bottom, last.baseline + layout.ink.bottom * px);
    }
    top -= B.padY * px + (B.accent?.height ?? 0) * px;
    bottom += B.padY * px;
    if (B.mode !== "band") {
      const sh = B.shadow;
      // word pills a Devanagari word's letters make wider (layout.ts pillReach)
      const words = layout.lines.flatMap((l) => l.words);
      const pillL = Math.max(0, ...words.map((w) => w.pill?.[0] ?? 0));
      const pillR = Math.max(0, ...words.map((w) => w.pill?.[1] ?? 0));
      left -= B.padX * px + pillL - Math.min(0, sh?.dx ?? 0) * px;
      right += B.padX * px + pillR + Math.max(0, sh?.dx ?? 0) * px;
      top += Math.min(0, sh?.dy ?? 0) * px;
      bottom += Math.max(0, sh?.dy ?? 0) * px + (B.tail ? TAIL * px : 0);
      const slant = Math.abs(Math.tan(((style.transform?.skewDeg ?? 0) * Math.PI) / 180)) * ((bottom - top) / 2);
      left -= slant;
      right += slant;
    }
  }
  return { left, right, top, bottom };
}
/** How far a speech bubble's tail reaches below its box, × font size (draw.ts TAIL_REACH). */
const TAIL = 0.42 * 0.85;

/** Canvas pixels per frame pixel at which a caption of this box fills a w×h canvas. */
export function tileScale(box: Box, style: CaptionStyle, w: number, h: number): number {
  const wide = Math.max(MIN_SHARE * FRAME.W, (box.right - box.left) * AIR_X);
  // a band is as wide as the frame: the tile never shows its ends
  const shown = style.box?.mode === "band" ? Math.min(FRAME.W, wide) : wide;
  return Math.min(w / shown, h / ((box.bottom - box.top) * AIR_Y));
}

/**
 * The ways to set the sample: as the style breaks it on a video, and for
 * a style of more than one line with each word on its own, which is
 * larger in a tile (taken when it is, unless two short words would stand
 * there as a tower). A full-width band stays one line.
 */
function settings(style: CaptionStyle, words: readonly CaptionWord[]): CaptionStyle[] {
  if (words.length < 2 || style.layout.maxLines < 2 || style.box?.mode === "band") return [style];
  const layout = { ...style.layout, wordsPerLine: 1, maxLines: 2 };
  delete layout.maxWords;
  return [style, { ...style, layout }];
}

/** How much larger the second way has to be to be taken, and how wide for its height (about the shape of a tile). */
const CLEARLY = 1.05;
const WIDE = 1.5;

type Stage = {
  /** The still's moment, and the last one of the sample (s). */
  still: number;
  end: number;
  draw(t: number): void;
  dispose(): void;
};

/** The sample laid out for the canvas; null when the style draws nothing ("none"), its fonts didn't load or `signal` aborted. */
async function stageOf(
  canvas: HTMLCanvasElement,
  input: CaptionTileInput,
  opts: { onFontsLoading?: () => void; signal?: AbortSignal },
): Promise<Stage | null> {
  const { engine, lang } = input;
  const own = engine.resolveStyle(input.presetId, input.overrides as StyleOverrides | undefined, FRAME, { docVersion: input.docVersion });
  if (!own) return null;
  // one word per caption: the sample's first word (spoken last, it would be the second)
  const words = oneWordPerPage(own) ? input.words.slice(0, 1) : input.words;
  opts.onFontsLoading?.();
  // a shaped face (Script's Pacifico) is laid out from the tables: no HarfBuzz download for a tile
  const fonts = await engine.ensureFonts(own, { lang, text: words.map((w) => w.text), unshaped: true }).catch(() => null);
  if (opts.signal?.aborted || !fonts?.ok) return null;

  const dpr = Math.min(3, window.devicePixelRatio || 1);
  const w = Math.round((canvas.clientWidth || 100) * dpr);
  const h = Math.round((canvas.clientHeight || 72) * dpr);
  const setIn = (style: CaptionStyle, scale: number) =>
    new engine.CaptionRenderer({ words, style, W: Math.round(FRAME.W * scale), H: Math.round(FRAME.H * scale), lang });
  // (mostly one page; a very long word gets its own)
  const boxesIn = (style: CaptionStyle, scale: number) => {
    // measured with every letter's own ink, which a layout carries for boxes that hug it; drawn as the style is
    const r = setIn({ ...style, boxFit: "ink" }, scale);
    const boxes = r.pages.map((_, i) => tileInkBox(r.layout(i), style, engine));
    r.dispose();
    return boxes;
  };
  let best: { style: CaptionStyle; scale: number } | null = null;
  for (const style of settings(own, words)) {
    const boxes = boxesIn(style, 1);
    const scale = Math.min(...boxes.map((box) => tileScale(box, style, w, h)));
    const tower = boxes.some((box) => box.right - box.left < WIDE * (box.bottom - box.top));
    if (!best || (!tower && scale > best.scale * CLEARLY)) best = { style, scale };
  }
  const ctx = canvas.getContext("2d");
  if (!best || !ctx) return null;

  // Laid out again at the tile's own scale: every letter is drawn in the
  // canvas's pixels, never stretched.
  const { style } = best;
  const r = setIn(style, best.scale);
  const boxes = boxesIn(style, best.scale);
  const still = snapshotTime(r, words, style);
  let last = "";
  return {
    still,
    end: Math.max(still, words[words.length - 1].end - 0.02),
    draw(t) {
      const key = r.frameKey(t);
      if (key === last) return;
      last = key;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const box = boxes[r.state(t)?.page ?? -1];
      if (!box) return;
      // each page in the tile's middle, on whole pixels
      ctx.setTransform(1, 0, 0, 1, Math.round((w - box.left - box.right) / 2), Math.round((h - box.top - box.bottom) / 2));
      r.draw(ctx as unknown as Ctx2D, t);
    },
    dispose: () => r.dispose(),
  };
}

/**
 * Draws the style's still onto `canvas` at its CSS size, device pixels up
 * to 3×. `onFontsLoading` runs just before the style's fonts are awaited;
 * once `signal` aborts nothing is drawn. Resolves whether it is drawn.
 */
export async function drawCaptionTile(
  canvas: HTMLCanvasElement,
  input: CaptionTileInput,
  opts: { onFontsLoading?: () => void; signal?: AbortSignal } = {},
): Promise<boolean> {
  const stage = await stageOf(canvas, input, opts);
  if (!stage) return false;
  stage.draw(stage.still);
  stage.dispose();
  return true;
}

/**
 * Speaks the sample on a drawn tile, RUNS times (under three seconds),
 * and ends on the still: nothing jumps when it stops. Once `signal`
 * aborts the tile is its still again.
 */
export async function playCaptionTile(canvas: HTMLCanvasElement, input: CaptionTileInput, signal: AbortSignal): Promise<void> {
  const stage = await stageOf(canvas, input, { signal });
  if (!stage || signal.aborted) return;
  const rest = () => {
    unsubscribe();
    signal.removeEventListener("abort", rest);
    stage.draw(stage.still);
    stage.dispose();
    delete canvas.dataset.playing;
  };
  let t = 0;
  let run = 1;
  const unsubscribe = subscribe((dt) => {
    t += dt;
    if (run < RUNS) {
      // spoken to its end, and the caption stays for a moment
      stage.draw(Math.min(t, stage.end));
      if (t < stage.end + REST) return;
      t = 0;
      run++;
    } else if (t < stage.still) stage.draw(t);
    else rest();
  });
  canvas.dataset.playing = "";
  signal.addEventListener("abort", rest);
}
