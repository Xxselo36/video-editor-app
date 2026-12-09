/**
 * A still of a caption style, drawn by the real caption engine (D8): the
 * editor's Style tiles and the start screen's style tiles and preview.
 * The sample words are spoken over the video's frame (a dark backdrop
 * until there is one) and caught as the last one is spoken, its
 * animation settled; a tile shows the caption band, the start screen's
 * preview the whole frame.
 *
 * The engine comes in as an argument and is only typed here, so the
 * start screen can load it lazily (features/landing/captions/engine.ts)
 * while the editor passes its barrel imports.
 */
import type { CaptionRenderer } from "@/lib/captions/cache";
import type { ringBounds, slotBox } from "@/lib/captions/draw";
import type { ensureFonts } from "@/lib/captions/fonts";
import type { resolveStyle } from "@/lib/captions/presets";
import type { CaptionStyle, CaptionWord, Ctx2D, PageLayout, StyleOverrides } from "@/lib/captions/types";

export type SnapshotEngine = {
  CaptionRenderer: typeof CaptionRenderer;
  resolveStyle: typeof resolveStyle;
  ensureFonts: typeof ensureFonts;
  /** The ring of a "circle" highlight around a word (tileInkBox). */
  ringBounds: typeof ringBounds;
  /** Where a word is drawn, spoken or not, for a "font" highlight (tileInkBox). */
  slotBox: typeof slotBox;
};

/** A caption's text block in the frame, px. */
export type Box = PageLayout["box"];
/** The part of the frame a canvas shows, px. */
export type Crop = { sx: number; sy: number; sw: number; sh: number };
/** Where a picture lands in the frame, px. */
export type Rect = { x: number; y: number; w: number; h: number };

/** The short side of the frame a caption is laid out on: sharp in a tile, cheap to draw. */
const SHORT_SIDE = 540;
/** Under the caption where the video's frame isn't (yet). */
const BACKDROP = "#1B1B21";
const NOT_DRAWN = { ok: false, withFrame: false } as const;

/** The sample: the first two words as spoken words; "Aa" without any (a style of one word per page shows the first: drawCaptionSnapshot). */
export function sampleWords(texts: readonly string[]): CaptionWord[] {
  const picked = texts.slice(0, 2);
  const shown = picked.length ? picked : ["Aa"];
  return shown.map((text, i) => ({ id: `s${i}`, text, start: i * 0.5, end: i * 0.5 + 0.45 }));
}

/** Does the style show one word per caption (One Word, or "1 word" picked in Customize)? */
export function oneWordPerPage(style: Pick<CaptionStyle, "layout">): boolean {
  const L = style.layout;
  return (L.maxWords ?? L.wordsPerLine * L.maxLines) === 1;
}

/**
 * When a tile is drawn: the last sample word is being spoken, its animation
 * settled (0.3 s after it starts). A word-by-word typing wipe (reveal
 * "word" + wordIn "wipe": Typewriter, Terminal) settles on the page's last
 * unit, which for a language without spaces (Japanese, Chinese) is a piece
 * of the last word that starts later (layout.ts segments it): the tile then
 * waits until that piece is typed in, still on the same page. Every other
 * style keeps exactly the time it had.
 */
export function snapshotTime(
  r: Pick<CaptionRenderer, "pages" | "state">,
  words: readonly CaptionWord[],
  style: CaptionStyle,
): number {
  const at = words[words.length - 1].start + 0.3;
  if (style.reveal !== "word" || style.animation.wordIn !== "wipe") return at;
  const st = r.state(at);
  const page = st ? r.pages[st.page] : undefined;
  const last = page?.words[page.words.length - 1];
  if (!page || !last) return at;
  return Math.max(at, Math.min(last.start + style.animation.wordInSec + 0.02, page.end - 0.001));
}

/**
 * The caption band of a W×H frame for a cw×ch canvas: about half the
 * frame wide (the mock's zoom), never cutting the caption, centred on it
 * and kept inside the frame.
 */
export function bandCrop(box: Box, W: number, H: number, cw: number, ch: number): Crop {
  const sw = Math.min(W, Math.max(W * 0.55, (box.right - box.left) * 1.12));
  const sh = (sw * ch) / cw;
  const cx = (box.left + box.right) / 2;
  const cy = (box.top + box.bottom) / 2;
  const sx = Math.min(Math.max(0, cx - sw / 2), W - sw);
  const sy = Math.min(Math.max(0, cy - sh / 2), Math.max(0, H - sh));
  return { sx, sy, sw, sh };
}

/**
 * A fw×fh picture covering a W×H frame, centred: a wide video in an
 * upright frame shows its middle. A picture of the frame's own shape
 * fills it exactly, also when the frame's size was rounded from it.
 */
export function coverRect(fw: number, fh: number, W: number, H: number): Rect {
  const s = Math.max(W / fw, H / fh);
  const w = fw * s;
  const h = fh * s;
  if (Math.abs(w - W) < 1 && Math.abs(h - H) < 1) return { x: 0, y: 0, w: W, h: H };
  return { x: (W - w) / 2, y: (H - h) / 2, w, h };
}

/**
 * The caption's box for the band: the laid-out text plus what a style
 * draws past it, so a tile never cuts its signature off: a "scale"
 * highlight draws the spoken word bigger around its own centre, hard
 * shadow layers (3D block, colour split; the spoken word's further out)
 * reach past the letters, and a bar highlight reaches past its word
 * (padding and half its slant) and, under the text, below the last line.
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
  if (H.mode === "bar") {
    const side = ((H.padX ?? 0.06) + (H.slant ?? 0) / 2) * px;
    left -= side;
    right += side;
    const last = layout.lines[layout.lines.length - 1];
    if (last) bottom = Math.max(bottom, last.baseline + ((H.offset ?? 0.12) + (H.thickness ?? 0.08)) * px);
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
  const B = style.box;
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

/** A video draws once it has a frame, an image once it has loaded. */
function hasPicture(f: CanvasImageSource): boolean {
  if ("readyState" in f) return f.readyState >= 2 && f.videoWidth > 0;
  if ("naturalWidth" in f) return f.complete && f.naturalWidth > 0;
  return true;
}

/**
 * Draws `words` (sampleWords) in the style onto `canvas` at its CSS size,
 * device pixels up to 2×. `frame` is the picture under the caption and
 * frameW×frameH its own size (a video's videoWidth×videoHeight; 9:16 when
 * unknown). The caption is laid out on a frame with short side 540, which
 * the picture covers: for crop "band" `shape` (the format the video gets,
 * as width×height in any unit) or else the picture's own shape; for
 * "frame" the canvas's own (its box has the output format).
 * `onFontsLoading` runs just before the style's fonts are awaited; once
 * `signal` aborts nothing is drawn. Resolves `ok` once drawn, and whether
 * the picture is in it.
 */
export async function drawCaptionSnapshot(
  canvas: HTMLCanvasElement,
  input: {
    engine: SnapshotEngine;
    presetId: string;
    overrides?: Record<string, unknown>;
    frame: CanvasImageSource | null;
    frameW: number;
    frameH: number;
    shape?: { width: number; height: number };
    words: CaptionWord[];
    lang?: string;
    crop: "band" | "frame";
    /** The doc's version (EditDoc `v`); DOC_VERSION for a doc not made yet (start screen). */
    docVersion?: number;
    /**
     * Lay a shaped face (Script's Pacifico) out with HarfBuzz widths, as the
     * editor and the export do: the start screen's one large preview. Off
     * for tiles (the tables' widths, no HarfBuzz download for 37 tiles).
     */
    shaped?: boolean;
  },
  opts: { onFontsLoading?: () => void; signal?: AbortSignal } = {},
): Promise<{ ok: boolean; withFrame: boolean }> {
  const { engine, presetId, frame, lang, crop } = input;
  const fw = input.frameW || 9;
  const fh = input.frameH || 16;
  // The canvas's layout box, unlike its rounded client size, keeps the
  // output format exact (a 4:5 stays 4:5 for presets.ts defaultY).
  const out = crop === "frame" ? canvas.getBoundingClientRect() : input.shape;
  const [ow, oh] = out?.width && out.height ? [out.width, out.height] : [fw, fh];
  const k = SHORT_SIDE / Math.min(ow, oh);
  const W = Math.round(ow * k);
  const H = Math.round(oh * k);
  const style = engine.resolveStyle(presetId, input.overrides as StyleOverrides | undefined, { W, H }, { docVersion: input.docVersion });
  if (!style) return NOT_DRAWN;
  // one word per caption: the sample's first word (spoken last, it would be the second)
  const words = oneWordPerPage(style) ? input.words.slice(0, 1) : input.words;
  opts.onFontsLoading?.();
  // a tile lays a shaped face (Script's Pacifico) out from the tables: no HarfBuzz download for the Style tab
  const fonts = await engine
    .ensureFonts(style, { lang, text: words.map((w) => w.text), unshaped: !input.shaped })
    .catch(() => null);
  if (opts.signal?.aborted || !fonts?.ok) return NOT_DRAWN;
  const shot = document.createElement("canvas");
  shot.width = W;
  shot.height = H;
  const sctx = shot.getContext("2d");
  if (!sctx) return NOT_DRAWN;
  sctx.fillStyle = BACKDROP;
  sctx.fillRect(0, 0, W, H);
  let withFrame = false;
  if (frame && hasPicture(frame)) {
    try {
      const d = coverRect(fw, fh, W, H);
      sctx.drawImage(frame, d.x, d.y, d.w, d.h);
      withFrame = true;
    } catch {
      /* not decodable yet */
    }
  }
  const r = new engine.CaptionRenderer({ words, style, W, H, lang });
  const at = snapshotTime(r, words, style);
  const st = r.draw(sctx as unknown as Ctx2D, at);
  const cw = canvas.clientWidth || 100;
  const ch = canvas.clientHeight || 72;
  const src =
    crop === "frame"
      ? { sx: 0, sy: 0, sw: W, sh: H }
      : bandCrop(st ? tileInkBox(r.layout(st.page), style, engine) : { left: W * 0.3, right: W * 0.7, top: H * 0.6, bottom: H * 0.7 }, W, H, cw, ch);
  r.dispose();
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round(cw * dpr);
  canvas.height = Math.round(ch * dpr);
  canvas.getContext("2d")?.drawImage(shot, src.sx, src.sy, src.sw, src.sh, 0, 0, canvas.width, canvas.height);
  shot.width = 0;
  return { ok: true, withFrame };
}
