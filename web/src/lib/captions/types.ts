/**
 * Caption engine v2 — shared types (UT2).
 *
 * The engine is pure TypeScript: no DOM and no Node imports. It draws
 * through the small `Ctx2D` interface, which both the browser's
 * CanvasRenderingContext2D and @napi-rs/canvas (render worker, UT4)
 * satisfy. Everything is relative to the frame: sizes × the frame's short
 * side, positions 0..1 of the frame, so 1080×1920, 540×960 and 1920×1080
 * give the same look.
 */

/** A word on the OUTPUT timeline (seconds), as the engine consumes it. */
export type CaptionWord = {
  /** Stable word id (EditDoc `Word.id`); carried into pages and hit tests. */
  id?: string;
  text: string;
  start: number;
  end: number;
  /** User-forced page break before this word. */
  breakBefore?: boolean;
};

/**
 * Writing systems the engine and the font set know about. "wide": Latin,
 * Cyrillic or Greek letters no style's own font has, drawn in the last
 * resort's (fonts.ts). "rtl" and "none": no captions in it.
 */
export type Script = "latin" | "cyrillic" | "devanagari" | "cjk" | "rtl" | "wide" | "none";

export type Aspect = "9:16" | "16:9" | "original";

export type PresetId =
  | "power"
  | "mega"
  | "clipper"
  | "karaoke"
  | "boxed"
  | "punch"
  | "reveal"
  | "neon"
  | "gradient"
  | "elegant"
  | "subtitle"
  | "minimal"
  // catalogue v2, wave 1
  | "edge"
  | "extrude"
  | "marker"
  | "underline"
  | "metal"
  | "glitch"
  // catalogue v2, wave 2
  | "headline"
  | "sticker"
  | "banner"
  | "comic"
  | "pills"
  | "scribble"
  | "card"
  | "chat"
  | "news"
  | "cinema"
  // catalogue v2, wave 3a
  | "lightbold"
  | "serifmix"
  | "magazine"
  | "script"
  | "notes"
  | "retro"
  | "typewriter"
  | "pixel"
  | "terminal"
  | "none";

/**
 * "bar": a band behind or a line under the spoken word (highlighter,
 * underline). "circle": a hand-drawn ring around it. "font": the spoken
 * word in another face (highlight.fontId: light to bold, serif to sans).
 */
export type HighlightMode = "none" | "color" | "box" | "scale" | "karaoke" | "bar" | "circle" | "font";
/**
 * How a page or the spoken word comes in. Page: "rise" slides up while
 * it fades in, "bounce" springs in past its size, "stomp" lands from big.
 * Word: "wipe" grows the spoken word's bar or box from the left (on a
 * word-by-word reveal it types the word on).
 */
export type AnimationKind = "none" | "pop" | "fade" | "rise" | "bounce" | "stomp" | "wipe";
/**
 * The animation choices Customize offers (backend/doc.py validate_overrides).
 * A style whose page comes in at once takes "none" … "stomp" (how the page
 * comes in); a word-by-word style takes "none", "pop", "fade" or "typing"
 * (how each word comes in; "typing" is the word-in "wipe").
 */
export type AnimationOverride = "none" | "pop" | "fade" | "rise" | "bounce" | "stomp" | "typing";

/** A hard (unblurred) copy of a word, offset × the font size (3D block, colour split). */
export type ShadowLayer = { color: string; opacity: number; dx: number; dy: number };

/**
 * Boxes behind the text. "line": one per line, "page": one around the
 * page, "band": a full-frame-width band behind the page (news bar, cinema
 * letterbox; it takes the page's fade and rise but never its scale or
 * skew), "word": one pill per word. Paddings and radius × font size.
 */
export type CaptionBox = {
  mode: "line" | "page" | "band" | "word";
  color: string;
  opacity: number;
  radius: number;
  padX: number;
  padY: number;
  /** A hard copy of each box, offset × font size, under it (comic panel). */
  shadow?: { color: string; dx: number; dy: number };
  /** "page": a speech-bubble tail at the bottom left or right corner. */
  tail?: "left" | "right";
  /** "band": a strip of this colour along the band's top edge, height × font size. */
  accent?: { color: string; height: number };
};

/**
 * A fully resolved style. Sizes are × the frame's short side (font.size)
 * or × the font size (stroke, shadow, glow, boxes, paddings).
 */
export type CaptionStyle = {
  /** The preset this style was resolved from. */
  presetId: PresetId;
  font: {
    /** Font id from fonts.json (e.g. "montserrat-900"). */
    id: string;
    size: number;
    /** "upper" capitals, "lower" lower case (case.ts), "none" as transcribed. */
    case: "none" | "upper" | "lower";
    lineHeight: number;
    /**
     * Per script the face that draws it when this font has none, replacing
     * script-support.json's shared fallbacks for this style (scripts.ts
     * fontFallbacks: set by resolveStyle for docs of version 3).
     */
    fallbacks?: Partial<Record<"latin" | "cyrillic" | "devanagari", string>>;
  };
  /** gradient: 2–4 colours top to bottom; stops: their offsets 0..1 (default: evenly spaced). */
  fill: { color: string; gradient?: readonly string[]; stops?: readonly number[] };
  stroke?: { color: string; width: number };
  shadow?: { color: string; opacity: number; dx: number; dy: number; blur: number };
  /** Hard copies of every word under its outline, drawn first to last (at most MAX_SHADOW_LAYERS). */
  shadows?: readonly ShadowLayer[];
  glow?: { color: string; blur: number; passes: number };
  box?: CaptionBox;
  /**
   * "ink": every box (line, page, band, word pills, the active-word box) is
   * sized from the page's real ink (accents, descenders, Devanagari, CJK:
   * metrics.ts inkOf), never cutting a glyph. Without it boxes use the cap band.
   */
  boxFit?: "ink";
  /** How the ACTIVE word (the one being spoken) is marked. */
  highlight: {
    mode: HighlightMode;
    color?: string;
    /** The spoken word in its own 2–4 colour gradient (a highlight colour replaces it). */
    gradient?: readonly string[];
    stops?: readonly number[];
    /** The spoken word's shadow layers in this colour instead of their own. */
    layers?: string;
    /** The spoken word's shadow layers this many times further out (a deeper block, a wider split). */
    layerScale?: number;
    boxColor?: string;
    textColor?: string;
    scale?: number;
    radius?: number;
    padX?: number;
    padY?: number;
    /** "bar": top edge below the baseline and thickness, × font size (negative offset = above the baseline). */
    offset?: number;
    thickness?: number;
    /** "bar": fill opacity (a translucent highlighter). */
    opacity?: number;
    /** "bar" under the text: an edge in this colour (default: the text's outline, if any). */
    edge?: string;
    /** "bar": the top edge shifted right by this × font size against the bottom one (a marker stroke). */
    slant?: number;
    /** The spoken word's outline: a colour instead of the style's, or "none" (no outline). */
    stroke?: string;
    /**
     * The style's outline takes a picked highlight colour too (Color Edge:
     * the spoken word and the edge around the others are one colour).
     */
    strokeFollows?: boolean;
    /** "circle": the ring's tilt in degrees (thickness, padX and padY size it). */
    rotate?: number;
    /**
     * "font": the face the spoken word is drawn in (a fonts.json id). Every
     * word's slot keeps room for it (layout.ts FONT_SLOT_ALLOW), so nothing
     * moves when the spoken word changes; a colour (highlight.color) is optional.
     */
    fontId?: string;
    /**
     * "font": the share of its own width the spoken word keeps at least
     * (default layout.ts FONT_KEEP 0.9); its slot widens instead.
     */
    keep?: number;
    /**
     * "box": the chip's text follows the chip colour (#111111 or #FFFFFF,
     * whichever reads better; presets.ts resolveStyle) when a highlight
     * colour is set.
     */
    textFollows?: boolean;
  };
  /** Words not spoken yet (e.g. dimmed). */
  upcoming?: { opacity: number };
  /** "word": words appear one by one as they are spoken. */
  reveal: "page" | "word";
  /** Colour for numbers (emphasis.ts); null = numbers look like any word. */
  emphasis: { color: string } | null;
  animation: { pageIn: AnimationKind; pageInSec: number; wordIn: AnimationKind; wordInSec: number };
  transform?: { skewDeg: number };
  layout: {
    /** Centre of the text block, 0..1 of the frame. */
    x: number;
    y: number;
    /** × frame width. */
    maxWidth: number;
    wordsPerLine: number;
    maxLines: number;
    /** Hard cap per page (the "words per caption" override); default wordsPerLine × maxLines. */
    maxWords?: number;
    /** × the primary font's space advance. */
    wordSpacing: number;
    /** A pause longer than this always starts a new page. */
    maxGapSec: number;
  };
  timing: { holdSec: number };
  /** The size scale the style's own "size" override applied (1 when unset). */
  sizeScale?: number;
  /**
   * Per-caption position and size (UT5), by caption id: the id of the
   * caption page's first word. Only present when some caption has one.
   */
  captions?: Readonly<Record<string, CaptionAdjust>>;
};

/**
 * One caption's own position and size (UT5, "Nur hier"): `y` is the centre
 * of its text block (0..1 of the frame), `sizeScale` its size against the
 * preset (0.6–1.6), replacing the style's own y / sizeScale for that caption.
 */
export type CaptionAdjust = { y?: number; sizeScale?: number };

/** Per-video overrides (EditDoc `style.overrides`, launch set, review G3). */
export type StyleOverrides = Partial<{
  y: number;
  sizeScale: number;
  wordsPerPage: 1 | 2 | 3 | "auto";
  case: "none" | "upper" | "lower";
  textColor: string;
  highlightColor: string;
  animation: AnimationOverride;
  offsetMs: number;
  /** Per-caption position / size by caption id (UT5; backend/doc.py validate_overrides). */
  captions: Record<string, CaptionAdjust>;
}>;

export type StyleRef = { presetId: string; overrides: StyleOverrides };

/** A word placed on a page (display text already cased). */
export type PageWord = {
  /** Index into the words the pages were built from. */
  index: number;
  id?: string;
  /** Original text (emphasis, hit tests). */
  source: string;
  /** Text as drawn (case mapping applied, NFC). */
  text: string;
  start: number;
  end: number;
  emphasis: boolean;
  /** Script used to pick the font face order for this word. */
  script: Script;
  /**
   * Width in em of the style's font size (metric tables). With a "font"
   * highlight: the word's slot (its own width plus room for the spoken face).
   */
  em: number;
  /** "font" highlight only: the word's width in em in the style's face and in the spoken word's face. */
  emOwn?: number;
  emAlt?: number;
  /** Space before the NEXT word in em (0 between two CJK words). */
  spaceAfterEm: number;
  /** Some character had no metrics: `em` is an estimate. */
  approximate?: boolean;
  /** boxFit "ink": the word's ink in em, [top above the baseline, bottom below it]. */
  ink?: readonly [number, number];
  /**
   * Box mode "word": how much wider than its padding the word's pill is on
   * the left and right, in em, so letters that reach past the advance box
   * (the curl of ई / ी) stay inside its rounded ends (layout.ts pillReach).
   */
  pill?: readonly [number, number];
};

export type Page = {
  index: number;
  words: PageWord[];
  start: number;
  end: number;
  /** A single word wider than the line: this page alone gets a smaller font. */
  oversized: boolean;
  /** The caption's own position / size (style.captions), keyed by `id`. */
  adjust?: CaptionAdjust & { id: string };
};

export type WordBox = {
  /** Index within the page. */
  k: number;
  text: string;
  x: number;
  width: number;
  baseline: number;
  /** Font size in px for this word. */
  px: number;
  /** Box mode "word": the pill's extra width left and right of its padding, in px (PageWord.pill). */
  pill?: readonly [number, number];
  /** boxFit "ink": the word's own ink in px, [top above the baseline, bottom below it] (PageWord.ink). */
  ink?: readonly [number, number];
  /**
   * "font" highlight only, in px: the word's width in the style's face
   * (`own`) and in the spoken word's face (`alt`), and the space next to it.
   * `x` / `width` are its slot; draw.ts slotBox centres the word in it.
   */
  slot?: { own: number; alt: number; space: number };
};

export type LineBox = {
  words: WordBox[];
  left: number;
  right: number;
  baseline: number;
};

export type PageLayout = {
  W: number;
  H: number;
  /** Font size in px (the style's size, or smaller on an oversized page). */
  px: number;
  lineH: number;
  /** Cap height in px (primary font) — used to place boxes. */
  capH: number;
  cx: number;
  cy: number;
  lines: LineBox[];
  /** Text block bounds (no effects), in px. */
  box: { left: number; top: number; right: number; bottom: number };
  /** True if some character had no metrics (deferred CJK font, emoji): widths are estimates. */
  approximate: boolean;
  /** boxFit "ink": the page's ink in em (the highest top and lowest bottom of its words). */
  ink?: { top: number; bottom: number };
};

/**
 * The subset of CanvasRenderingContext2D the engine uses. Structural, so
 * the DOM context, OffscreenCanvasRenderingContext2D and @napi-rs/canvas's
 * SKRSContext2D all fit.
 */
export interface Ctx2D {
  save(): void;
  restore(): void;
  translate(x: number, y: number): void;
  scale(x: number, y: number): void;
  transform(a: number, b: number, c: number, d: number, e: number, f: number): void;
  setTransform(a: number, b: number, c: number, d: number, e: number, f: number): void;
  beginPath(): void;
  moveTo(x: number, y: number): void;
  lineTo(x: number, y: number): void;
  arcTo(x1: number, y1: number, x2: number, y2: number, r: number): void;
  ellipse(x: number, y: number, rx: number, ry: number, rotation: number, start: number, end: number): void;
  closePath(): void;
  rect(x: number, y: number, w: number, h: number): void;
  clip(): void;
  fill(): void;
  stroke(): void;
  clearRect(x: number, y: number, w: number, h: number): void;
  fillText(text: string, x: number, y: number): void;
  strokeText(text: string, x: number, y: number): void;
  /**
   * Optional: draw.ts measures each word at its draw font and compresses a
   * word the rasterizer draws wider than its layout box (fitScale).
   */
  measureText?(text: string): { width: number };
  /** Optional: draw.ts snaps text baselines to device pixels with it. */
  getTransform?(): { a: number; b: number; c: number; d: number; e: number; f: number };
  createLinearGradient(x0: number, y0: number, x1: number, y1: number): GradientLike;
  // drawImage is typed loosely: every backend has its own image types.
  drawImage(image: never, dx: number, dy: number): void;
  globalAlpha: number;
  font: string;
  fillStyle: unknown;
  strokeStyle: unknown;
  lineWidth: number;
  lineJoin: string;
  miterLimit: number;
  shadowColor: string;
  shadowBlur: number;
  shadowOffsetX: number;
  shadowOffsetY: number;
  textBaseline: string;
  textAlign: string;
}

export interface GradientLike {
  addColorStop(offset: number, color: string): void;
}

/** An offscreen surface for the bitmap cache (cache.ts). */
export type Surface = { canvas: unknown; ctx: Ctx2D };
/** Creates offscreen surfaces: document canvas / OffscreenCanvas in the browser, createCanvas in Node. */
export type SurfaceFactory = (width: number, height: number) => Surface;
