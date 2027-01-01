/**
 * A still of a caption style, drawn by the real caption engine (D8). The
 * sample words are caught as the last one is spoken, its animation
 * settled. Here: what the style tiles (tile.ts: the caption alone) and
 * the start screen's large preview share, and that preview
 * (drawCaptionSnapshot: the caption on the video's whole frame).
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
  /** The ring of a "circle" highlight around a word (tile.ts tileInkBox). */
  ringBounds: typeof ringBounds;
  /** Where a word is drawn, spoken or not, for a "font" highlight (tile.ts tileInkBox). */
  slotBox: typeof slotBox;
};

/** A caption's text block in the frame, px. */
export type Box = PageLayout["box"];
/** Where a picture lands in the frame, px. */
export type Rect = { x: number; y: number; w: number; h: number };

/** The short side of the frame the caption is laid out on: sharp in the preview, cheap to draw. */
const SHORT_SIDE = 540;
/** Under the caption where the video's frame isn't (yet). */
const BACKDROP = "#1B1B21";

/** A comma or a full stop after a word: the sample is two words, not a sentence. */
const PAUSE = /[.,;:…،、。]+$/u;

/** The sample: the first two words as spoken words; "Aa" without any (a style of one word per page shows the first). */
export function sampleWords(texts: readonly string[]): CaptionWord[] {
  const picked = texts.slice(0, 2).map((text) => text.replace(PAUSE, "") || text);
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

/** A video draws once it has a frame, an image once it has loaded. */
function hasPicture(f: CanvasImageSource): boolean {
  if ("readyState" in f) return f.readyState >= 2 && f.videoWidth > 0;
  if ("naturalWidth" in f) return f.complete && f.naturalWidth > 0;
  return true;
}

/**
 * Draws `words` (sampleWords) in the style on the video's frame onto
 * `canvas` at its CSS size, device pixels up to 2×. The canvas's box has
 * the format the video gets; `frame` is the picture that covers it and
 * frameW×frameH its own size (none: a dark backdrop). `onFontsLoading`
 * runs just before the style's fonts are awaited; once `signal` aborts
 * nothing is drawn. Resolves whether it is drawn.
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
    words: CaptionWord[];
    lang?: string;
    /** The doc's version (EditDoc `v`); DOC_VERSION for a doc not made yet (start screen). */
    docVersion?: number;
  },
  opts: { onFontsLoading?: () => void; signal?: AbortSignal } = {},
): Promise<boolean> {
  const { engine, presetId, frame, lang } = input;
  // The canvas's layout box, unlike its rounded client size, keeps the
  // output format exact (a 4:5 stays 4:5 for presets.ts defaultY).
  const out = canvas.getBoundingClientRect();
  const [ow, oh] = out.width && out.height ? [out.width, out.height] : [9, 16];
  const k = SHORT_SIDE / Math.min(ow, oh);
  const W = Math.round(ow * k);
  const H = Math.round(oh * k);
  const style = engine.resolveStyle(presetId, input.overrides as StyleOverrides | undefined, { W, H }, { docVersion: input.docVersion });
  if (!style) return false;
  // one word per caption: the sample's first word (spoken last, it would be the second)
  const words = oneWordPerPage(style) ? input.words.slice(0, 1) : input.words;
  opts.onFontsLoading?.();
  // one large preview: a shaped face (Script's Pacifico) is laid out with
  // HarfBuzz widths, as the editor and the export do
  const fonts = await engine.ensureFonts(style, { lang, text: words.map((w) => w.text) }).catch(() => null);
  if (opts.signal?.aborted || !fonts?.ok) return false;
  const shot = document.createElement("canvas");
  shot.width = W;
  shot.height = H;
  const sctx = shot.getContext("2d");
  if (!sctx) return false;
  sctx.fillStyle = BACKDROP;
  sctx.fillRect(0, 0, W, H);
  if (frame && hasPicture(frame)) {
    try {
      const d = coverRect(input.frameW || 9, input.frameH || 16, W, H);
      sctx.drawImage(frame, d.x, d.y, d.w, d.h);
    } catch {
      /* not decodable yet */
    }
  }
  const r = new engine.CaptionRenderer({ words, style, W, H, lang });
  r.draw(sctx as unknown as Ctx2D, snapshotTime(r, words, style));
  r.dispose();
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round((canvas.clientWidth || 100) * dpr);
  canvas.height = Math.round((canvas.clientHeight || 72) * dpr);
  canvas.getContext("2d")?.drawImage(shot, 0, 0, canvas.width, canvas.height);
  shot.width = 0;
  return true;
}
