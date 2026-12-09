/**
 * Drawing one caption state (captions.md §4.4.7 draw order):
 *   0. a full-width band (box mode "band"), outside the page's scale and skew
 *   1. line / page boxes or word pills (with their hard shadow, a bubble tail)
 *   2. the active-word box, its bar (highlighter band, underline) or ring
 *   3. a) the hard shadow layers of every word (3D block, colour split)
 *      b) glow, shadow and stroke of every word (the spoken word's own outline)
 *   4. the fills on top (so a stroke never covers a neighbour's fill)
 * Every addition of the catalogue v2 (bars, layers, gradient stops,
 * rise / bounce / stomp / wipe, box modes, ink-fit boxes, the ring, the
 * spoken word's outline) and of wave 3a (the spoken word in another face)
 * is opt-in style data: a style without it draws exactly as before.
 * The karaoke sweep of the active word is a separate layer (drawSweep)
 * that the caller clips to the spoken part.
 *
 * Every word is drawn with fillText/strokeText at the x the layout computed
 * from the metric tables; the canvas only rasterises. A rasterizer may draw
 * a word wider than the tables say (Linux Chromium without subpixel
 * positioning rounds every glyph advance up): such a word is compressed
 * horizontally into its layout box (fitScale), so its ink never runs into
 * the space and line breaks and positions stay identical everywhere.
 */
import { cssFont, faceChain } from "./fonts";
import type { CaptionBox, CaptionStyle, Ctx2D, Page, PageLayout, WordBox } from "./types";

/** A quantized animation state: what a frame shows. */
export type DrawState = {
  /** Index (within the page) of the word being spoken. */
  active: number;
  /** Page-in progress, 0..1 (1 = settled). */
  pageP: number;
  /** Word-in progress of the active word, 0..1 (1 = settled). */
  wordP: number;
};

const easeOutBack = (p: number, c1 = 1.70158) => {
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(p - 1, 3) + c1 * Math.pow(p - 1, 2);
};
const easeOutCubic = (p: number) => 1 - Math.pow(1 - p, 3);

export function rgba(hex: string, a: number): string {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h.slice(0, 6);
  const n = parseInt(full, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

function roundRect(ctx: Ctx2D, x: number, y: number, w: number, h: number, r: number) {
  const rr = Math.max(0, Math.min(r, h / 2, w / 2));
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

/** boxFit "ink": room kept between the outermost ink and a box's edge, × font size (before its padding). */
export const INK_PAD = 0.02;

/**
 * Vertical extent of text around the baseline, in px (above, below): the
 * cap band. With boxFit "ink" it also covers the page's real ink
 * (layout.ink: accented capitals, descenders, Devanagari, CJK) wherever a
 * box with padding `padY` (px) would cut it: the band grows only by what
 * the padding doesn't already cover, so ordinary pages keep the cap band.
 */
export function textBand(
  style: CaptionStyle,
  layout: PageLayout,
  px = layout.px,
  padY = 0,
): { above: number; below: number } {
  const capH = (layout.capH / layout.px) * px;
  const band =
    style.font.case === "upper"
      ? { above: capH + 0.02 * px, below: 0.04 * px }
      : { above: capH + 0.07 * px, below: 0.24 * px };
  if (style.boxFit !== "ink" || !layout.ink) return band;
  return {
    above: Math.max(band.above, (layout.ink.top + INK_PAD) * px - padY),
    below: Math.max(band.below, (layout.ink.bottom + INK_PAD) * px - padY),
  };
}

/** Most hard shadow layers a style may have (draw cost: each is a stroke and a fill per word). */
export const MAX_SHADOW_LAYERS = 24;

/** Largest page scale each page-in reaches in its quantized steps (pageBounds). */
const MAX_PAGE_SCALE: Partial<Record<string, number>> = { bounce: 1.11, stomp: 1.43 };

export function pageScale(style: CaptionStyle, pageP: number): number {
  if (pageP >= 1) return 1;
  const k = style.animation.pageIn;
  if (k === "pop") return 0.8 + 0.2 * easeOutBack(pageP);
  // a springy overshoot (≈ 1.10 at its peak) and a landing from 1.45×
  if (k === "bounce") return 0.5 + 0.5 * easeOutBack(pageP, 2.6);
  if (k === "stomp") return 1 + 0.45 * (1 - easeOutCubic(pageP));
  return 1;
}

export function pageAlpha(style: CaptionStyle, pageP: number): number {
  if (pageP >= 1) return 1;
  const k = style.animation.pageIn;
  if (k === "fade" || k === "rise") return easeOutCubic(pageP);
  if (k === "bounce" || k === "stomp") return Math.min(1, pageP * 3);
  return 1;
}

/** "rise": how far (px) below its place the page is while it comes in. */
export function pageShift(style: CaptionStyle, layout: PageLayout, pageP: number): number {
  return style.animation.pageIn === "rise" && pageP < 1 ? (1 - easeOutCubic(pageP)) * RISE_LINES * layout.lineH : 0;
}
/** "rise" starts this many line heights below the page's place. */
const RISE_LINES = 0.45;

function wordScale(style: CaptionStyle, k: number, s: DrawState, room = Infinity): number {
  if (k !== s.active) return 1;
  let scale = style.highlight.mode === "scale" ? (style.highlight.scale ?? 1.12) : 1;
  if (style.animation.wordIn === "pop" && s.wordP < 1) {
    // the pop may use at most 70 % of the gap to each neighbour, so a
    // popping word never covers the word next to it
    const pop = 1 + 0.25 * (1 - easeOutCubic(s.wordP));
    scale *= Math.max(1, Math.min(pop, room));
  }
  return scale;
}

/** Largest pop scale that keeps 30 % of the gaps to both neighbours free. */
function popRoom(c: Ctx, r: WordBox): number {
  const line = c.layout.lines.find((l) => l.words.includes(r));
  if (!line) return Infinity;
  const i = line.words.indexOf(r);
  const prev = line.words[i - 1];
  const next = line.words[i + 1];
  const left = prev ? r.x - (prev.x + prev.width) : Infinity;
  const right = next ? next.x - (r.x + r.width) : Infinity;
  const gap = Math.min(left, right);
  return gap === Infinity ? Infinity : 1 + (2 * 0.7 * gap) / Math.max(1, r.width);
}

function visible(style: CaptionStyle, k: number, s: DrawState): boolean {
  return style.reveal !== "word" || k <= s.active;
}

function wordAlpha(style: CaptionStyle, k: number, s: DrawState): number {
  if (style.reveal === "word" && k === s.active && style.animation.wordIn === "fade") return s.wordP;
  if (style.upcoming && k > s.active) return style.upcoming.opacity;
  return 1;
}

/** Applies the page transform (page-in scale and shift, skew) around the block centre. */
function pageTransform(ctx: Ctx2D, style: CaptionStyle, layout: PageLayout, s: DrawState) {
  const scale = pageScale(style, s.pageP);
  const skew = style.transform?.skewDeg ?? 0;
  const dy = pageShift(style, layout, s.pageP);
  if (scale === 1 && !skew && !dy) return;
  ctx.translate(layout.cx, layout.cy + dy);
  if (scale !== 1) ctx.scale(scale, scale);
  if (skew) ctx.transform(1, 0, Math.tan((skew * Math.PI) / 180), 1, 0, 0);
  ctx.translate(-layout.cx, -layout.cy);
}

type Ctx = {
  ctx: Ctx2D;
  page: Page;
  layout: PageLayout;
  style: CaptionStyle;
  state: DrawState;
  lang?: string;
  fonts: Map<string, string>;
  /** Horizontal fit per font + text (see fitScale). */
  fits: Map<string, number>;
};

/**
 * Horizontal factor that fits text the canvas draws `drawn` px wide into
 * its layout box of `box` px: 1 unless it is wider by more than
 * `tolerance` px (sub-pixel noise), else box / drawn.
 */
export function fitScale(drawn: number, box: number, tolerance = 0.25): number {
  if (!(drawn > 0) || !(box > 0) || drawn <= box + tolerance) return 1;
  return box / drawn;
}

/**
 * The baseline `y` moved so that it lands on a whole DEVICE pixel. Both
 * Chromium and Skia in Node (the render worker, UT4) snap an axis-aligned
 * glyph run's baseline to the pixel grid, but round differently (40.3 →
 * 40 in Chromium, 41 in @napi-rs/canvas), which moved text a pixel
 * between preview and export. Under a scale (pop, active word) the snap
 * happens in device space, so it is done there; skewed text (no snap in
 * either) keeps its y. x keeps sub-pixel positioning (both agree).
 */
function pixelBaseline(ctx: Ctx2D, y: number): number {
  const m = typeof ctx.getTransform === "function" ? ctx.getTransform() : null;
  if (!m) return Math.round(y);
  if (m.b !== 0 || m.c !== 0 || !(m.d !== 0)) return y;
  return (Math.round(m.d * y + m.f) - m.f) / m.d;
}

/** "font" highlight: the face word `r` is drawn in (the spoken word's own, or the style's). */
function fontOf(c: Ctx, r: WordBox): string {
  const H = c.style.highlight;
  return H.mode === "font" && H.fontId && r.k === c.state.active ? H.fontId : c.style.font.id;
}

/**
 * "font" highlight: how far the spoken word may reach past its slot on each
 * side, × the space next to it. Beyond that it is compressed (fitScale).
 */
export const FONT_OVERFLOW = 0.4;

/**
 * x and width (px) word `r` is drawn into: its layout box, or with a "font"
 * highlight (WordBox.slot) its own width centred in its slot. The spoken
 * word in its other face may be wider than the slot (layout.ts
 * FONT_SLOT_ALLOW): it overflows by at most FONT_OVERFLOW of a space per
 * side and is compressed beyond that.
 */
export function slotBox(r: WordBox, spoken: boolean): { x: number; w: number } {
  const s = r.slot;
  if (!s) return { x: r.x, w: r.width };
  const w = Math.min(spoken ? s.alt : s.own, spoken ? r.width + 2 * FONT_OVERFLOW * s.space : r.width);
  return { x: r.x + (r.width - w) / 2, w };
}

/** fillText / strokeText of a word at its layout box (slotBox), compressed to fit it if needed. */
function drawWordText(c: Ctx, r: WordBox, op: "fill" | "stroke", text = r.text) {
  const { ctx } = c;
  const box = slotBox(r, r.k === c.state.active);
  let fit = 1;
  if (typeof ctx.measureText === "function") {
    const key = `${ctx.font}|${text}|${box.w}`;
    let f = c.fits.get(key);
    if (f === undefined) {
      f = fitScale(ctx.measureText(text).width, box.w);
      c.fits.set(key, f);
    }
    fit = f;
  }
  const y = pixelBaseline(ctx, r.baseline);
  if (fit === 1) {
    if (op === "fill") ctx.fillText(text, box.x, y);
    else ctx.strokeText(text, box.x, y);
    return;
  }
  ctx.save();
  ctx.translate(box.x, 0);
  ctx.scale(fit, 1);
  if (op === "fill") ctx.fillText(text, 0, y);
  else ctx.strokeText(text, 0, y);
  ctx.restore();
}

function withWord(c: Ctx, r: WordBox, fn: () => void) {
  const { ctx, style, state } = c;
  const s = wordScale(style, r.k, state, style.animation.wordIn === "pop" ? popRoom(c, r) : Infinity);
  ctx.save();
  ctx.globalAlpha = pageAlpha(style, state.pageP) * wordAlpha(style, r.k, state);
  if (s !== 1) {
    const mx = r.x + r.width / 2;
    const my = r.baseline - r.px * 0.35;
    ctx.translate(mx, my);
    ctx.scale(s, s);
    ctx.translate(-mx, -my);
  }
  // "wipe" on a word-by-word reveal: the spoken word is typed on from the left
  if (style.reveal === "word" && style.animation.wordIn === "wipe" && r.k === state.active && state.wordP < 1) {
    ctx.beginPath();
    ctx.rect(r.x - r.px, r.baseline - 2 * r.px, r.px + r.width * state.wordP, 3 * r.px);
    ctx.clip();
  }
  fn();
  ctx.restore();
}

function setFont(c: Ctx, r: WordBox) {
  const w = c.page.words[r.k];
  const fid = fontOf(c, r);
  const key = `${fid}|${w.script}|${r.px}`;
  let font = c.fonts.get(key);
  if (!font) {
    // the style's own fallbacks (docs of version 3) belong to its own font, not the spoken word's
    font = cssFont(faceChain(fid, c.lang, w.script, fid === c.style.font.id ? c.style.font.fallbacks : undefined), r.px);
    c.fonts.set(key, font);
  }
  c.ctx.font = font;
}

function prepareText(ctx: Ctx2D) {
  ctx.textBaseline = "alphabetic";
  ctx.textAlign = "left";
  const k = ctx as unknown as { fontKerning?: string };
  if ("fontKerning" in ctx) k.fontKerning = "normal";
}

/**
 * The outline of word `r`: the style's, or for the spoken word
 * highlight.stroke (another colour at the same width, or "none"). A style
 * without an outline gives the spoken word none either.
 */
function strokeFor(c: Ctx, r: WordBox): { color: string; width: number } | undefined {
  const K = c.style.stroke && c.style.stroke.width > 0 ? c.style.stroke : undefined;
  const own = c.style.highlight.stroke;
  if (own === undefined || r.k !== c.state.active) return K;
  if (own === "none" || !K) return undefined;
  return { color: own, width: K.width };
}

/**
 * A vertical gradient over word `r` (top of the capitals to just below the
 * baseline): 2–4 colours at `stops` (default evenly spaced). Two colours
 * without stops give exactly the stops 0 and 1 the gradient always had.
 */
export function gradientFor(ctx: Ctx2D, r: WordBox, colors: readonly string[], stops?: readonly number[]): unknown {
  const g = ctx.createLinearGradient(0, r.baseline - r.px * 0.8, 0, r.baseline + r.px * 0.1);
  colors.forEach((col, i) => g.addColorStop(Math.min(1, Math.max(0, stops?.[i] ?? i / (colors.length - 1))), col));
  return g;
}

function fillFor(c: Ctx, r: WordBox): unknown {
  const { style, state, ctx } = c;
  const w = c.page.words[r.k];
  const H = style.highlight;
  let fill: unknown = style.fill.color;
  const G = style.fill.gradient;
  if (G && G.length >= 2) fill = gradientFor(ctx, r, G, style.fill.stops);
  if (w.emphasis && style.emphasis) fill = style.emphasis.color;
  const active = r.k === state.active;
  if (active && (H.mode === "color" || H.mode === "scale" || H.mode === "font")) {
    // the spoken word's own gradient (Metal's gold); a highlight colour replaces it (presets.ts)
    if (H.gradient && H.gradient.length >= 2) fill = gradientFor(ctx, r, H.gradient, H.stops);
    else if (H.color) fill = H.color;
  }
  if (active && (H.mode === "box" || H.mode === "bar") && H.textColor) fill = H.textColor;
  if (H.mode === "karaoke" && r.k < state.active && H.color) fill = H.color;
  return fill;
}

/** Draws a page in state `state` (everything but the karaoke sweep). */
export function drawPage(
  ctx: Ctx2D,
  page: Page,
  layout: PageLayout,
  style: CaptionStyle,
  state: DrawState,
  lang?: string,
): void {
  const c: Ctx = { ctx, page, layout, style, state, lang, fonts: new Map(), fits: new Map() };
  const words = layout.lines.flatMap((l) => l.words);
  const alpha = pageAlpha(style, state.pageP);
  ctx.save();
  prepareText(ctx);
  const B = style.box;
  // 0) a full-width band takes the page's fade and rise but not its scale
  //    or skew: a pop / bounce / stomp never shows a band narrower than the frame
  if (B && B.mode === "band") drawBand(c, B, alpha);
  pageTransform(ctx, style, layout, state);

  // 1) boxes behind lines / the page, or one pill per word
  if (B && B.mode !== "band") {
    const px = layout.px;
    const padX = B.padX * px;
    const padY = B.padY * px;
    const band = textBand(style, layout, px, padY);
    const rows = layout.lines
      .map((l) => l.words.filter((r) => visible(style, r.k, state)))
      .filter((ws) => ws.length);
    const rects: { x: number; y: number; w: number; h: number }[] = [];
    if (B.mode === "word") {
      for (const r of rows.flat()) {
        const [eL, eR] = r.pill ?? [0, 0];
        rects.push({ x: r.x - padX - eL, y: r.baseline - band.above - padY, w: r.width + 2 * padX + eL + eR, h: band.above + band.below + 2 * padY });
      }
    } else if (B.mode === "line") {
      // a word-by-word typing wipe (Typewriter, Terminal): the line's box ends where the
      // spoken word's letters are typed to (withWord's clip), not at its full width
      const typing = style.reveal === "word" && style.animation.wordIn === "wipe" && state.wordP < 1;
      for (const ws of rows) {
        const last = ws[ws.length - 1];
        const right = last.x + last.width * (typing && last.k === state.active ? state.wordP : 1);
        const left = ws[0].x;
        const top = ws[0].baseline - band.above - padY;
        rects.push({ x: left - padX, y: top, w: right - left + 2 * padX, h: band.above + band.below + 2 * padY });
      }
    } else if (rows.length) {
      const left = Math.min(...rows.map((ws) => ws[0].x));
      const right = Math.max(...rows.map((ws) => ws[ws.length - 1].x + ws[ws.length - 1].width));
      const top = rows[0][0].baseline - band.above - padY;
      const bottom = rows[rows.length - 1][0].baseline + band.below + padY;
      rects.push({ x: left - padX, y: top, w: right - left + 2 * padX, h: bottom - top });
    }
    const radius = B.radius * px;
    ctx.save();
    ctx.globalAlpha = alpha;
    if (B.shadow) {
      // a hard copy of each box, under it (comic panel)
      ctx.fillStyle = B.shadow.color;
      for (const q of rects) {
        roundRect(ctx, q.x + B.shadow.dx * px, q.y + B.shadow.dy * px, q.w, q.h, radius);
        ctx.fill();
      }
    }
    ctx.fillStyle = rgba(B.color, B.opacity);
    for (const q of rects) {
      roundRect(ctx, q.x, q.y, q.w, q.h, radius);
      ctx.fill();
    }
    if (B.tail && B.mode === "page" && rects.length) drawTail(ctx, rects[0], Math.min(radius, rects[0].h / 2), B.tail, px);
    ctx.restore();
  }

  // 2) the active-word box or bar
  const H = style.highlight;
  if (H.mode === "box" && state.active >= 0) {
    const r = words.find((x) => x.k === state.active);
    if (r && visible(style, r.k, state)) {
      withWord(c, r, () => {
        const padX = (H.padX ?? 0.18) * r.px;
        const padY = (H.padY ?? 0.08) * r.px;
        const band = textBand(style, layout, r.px, padY);
        ctx.fillStyle = H.boxColor ?? "#7C3AED";
        // box mode "word": the spoken word's pill is as wide as its own one
        const [eL, eR] = (B?.mode === "word" && r.pill) || [0, 0];
        // "wipe": the box grows from the left while the word comes in
        const w = (r.width + 2 * padX + eL + eR) * wipeOf(style, state);
        roundRect(ctx, r.x - padX - eL, r.baseline - band.above - padY, w, band.above + band.below + 2 * padY, (H.radius ?? 0.18) * r.px);
        ctx.fill();
      });
    }
  }
  if (H.mode === "bar" && state.active >= 0) {
    const r = words.find((x) => x.k === state.active);
    if (r && visible(style, r.k, state)) withWord(c, r, () => drawBar(c, r));
  }
  if (H.mode === "circle" && state.active >= 0) {
    const r = words.find((x) => x.k === state.active);
    if (r && visible(style, r.k, state)) withWord(c, r, () => drawRing(c, r));
  }

  // 3a) hard shadow layers of every word, under every outline
  const SL = style.shadows;
  if (SL && SL.length) {
    for (const r of words) {
      if (!visible(style, r.k, state)) continue;
      withWord(c, r, () => {
        setFont(c, r);
        const K = strokeFor(c, r);
        const spoken = r.k === state.active;
        const own = spoken ? H.layers : undefined;
        const k = spoken ? (H.layerScale ?? 1) : 1;
        for (const L of SL.slice(0, MAX_SHADOW_LAYERS)) {
          ctx.save();
          ctx.translate(L.dx * r.px * k, L.dy * r.px * k);
          const col = rgba(own ?? L.color, L.opacity);
          if (K) {
            ctx.lineJoin = "round";
            ctx.miterLimit = 2;
            ctx.lineWidth = 2 * K.width * r.px;
            ctx.strokeStyle = col;
            drawWordText(c, r, "stroke");
          }
          ctx.fillStyle = col;
          drawWordText(c, r, "fill");
          ctx.restore();
        }
      });
    }
  }

  // 3b) glow / shadow / stroke for every word
  const S = style.shadow;
  const G = style.glow;
  for (const r of words) {
    if (!visible(style, r.k, state)) continue;
    withWord(c, r, () => {
      setFont(c, r);
      const text = r.text;
      const K = strokeFor(c, r);
      if (G) {
        ctx.save();
        ctx.shadowColor = G.color;
        ctx.shadowBlur = G.blur * r.px;
        ctx.fillStyle = G.color;
        for (let i = 0; i < G.passes; i++) drawWordText(c, r, "fill", text);
        ctx.restore();
      }
      if (S) {
        ctx.save();
        ctx.shadowColor = rgba(S.color, S.opacity);
        ctx.shadowBlur = S.blur * r.px;
        ctx.shadowOffsetX = S.dx * r.px;
        ctx.shadowOffsetY = S.dy * r.px;
        if (K) {
          ctx.lineJoin = "round";
          ctx.miterLimit = 2;
          ctx.lineWidth = 2 * K.width * r.px;
          ctx.strokeStyle = K.color;
          drawWordText(c, r, "stroke", text);
        } else {
          ctx.fillStyle = rgba(S.color, S.opacity);
          drawWordText(c, r, "fill", text);
        }
        ctx.restore();
      }
      if (K) {
        ctx.lineJoin = "round";
        ctx.miterLimit = 2;
        ctx.lineWidth = 2 * K.width * r.px;
        ctx.strokeStyle = K.color;
        drawWordText(c, r, "stroke", text);
      }
    });
  }

  // 4) fills on top
  for (const r of words) {
    if (!visible(style, r.k, state)) continue;
    withWord(c, r, () => {
      setFont(c, r);
      ctx.fillStyle = fillFor(c, r);
      drawWordText(c, r, "fill");
    });
  }
  ctx.restore();
}

/** "wipe" on the spoken word: how much of its box, bar or ring is drawn, 0..1. */
function wipeOf(style: CaptionStyle, state: DrawState): number {
  return style.animation.wordIn === "wipe" ? easeOutCubic(state.wordP) : 1;
}

/**
 * Box mode "band": the frame's full width (a little past both edges) from
 * the first line's top to the last line's bottom plus padY, with an accent
 * strip along its top edge (boxFit "ink": never over a glyph). Drawn in
 * frame space with the page's alpha and rise shift.
 */
function drawBand(c: Ctx, B: CaptionBox, alpha: number) {
  const { ctx, style, layout, state } = c;
  const px = layout.px;
  const padY = B.padY * px;
  // the accent strip covers the top of the padding: only the rest keeps ink clear of it
  const accent = B.accent ? Math.min(padY, B.accent.height * px) : 0;
  const above = textBand(style, layout, px, padY - accent).above;
  const below = textBand(style, layout, px, padY).below;
  const top = layout.lines[0].baseline - above - padY;
  const bottom = layout.lines[layout.lines.length - 1].baseline + below + padY;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.translate(0, pageShift(style, layout, state.pageP));
  ctx.fillStyle = rgba(B.color, B.opacity);
  ctx.beginPath();
  ctx.rect(-2, top, layout.W + 4, bottom - top);
  ctx.fill();
  if (B.accent) {
    ctx.fillStyle = B.accent.color;
    ctx.beginPath();
    ctx.rect(-2, top, layout.W + 4, B.accent.height * px);
    ctx.fill();
  }
  ctx.restore();
}

/** How far a speech-bubble tail reaches below its box, × font size (pageBounds). */
const TAIL_REACH = 0.42 * 0.85;

/** A speech-bubble tail under the bottom-left (or right) corner of box `q` (radius `rr`, px). */
function drawTail(ctx: Ctx2D, q: { x: number; y: number; w: number; h: number }, rr: number, side: "left" | "right", px: number) {
  const s = 0.42 * px;
  const dir = side === "right" ? 1 : -1;
  const x0 = side === "right" ? q.x + q.w - rr * 0.9 : q.x + rr * 0.9;
  const bottom = q.y + q.h;
  ctx.beginPath();
  // starts and ends 1 px inside the box, so no seam shows between them
  ctx.moveTo(x0 - dir * s * 0.9, bottom - 1);
  ctx.lineTo(x0 + dir * s * 0.55, bottom + s * 0.85);
  ctx.lineTo(x0 + dir * s * 0.15, bottom - 1);
  ctx.closePath();
  ctx.fill();
}

/** "circle": how far the ring reaches past the word's band, × font size, for its padding (pageBounds). */
function ringReach(H: CaptionStyle["highlight"]): number {
  return Math.max(H.padX ?? 0.22, H.padY ?? 0.2) * 1.12 + (H.thickness ?? 0.07) + 0.1;
}

/** "circle": the ring's tilt is damped for wide rings: at most `rotate` × RING_LEVEL × (half height / half width). */
const RING_LEVEL = 2;
/** "circle": the squarest a ring gets (superellipse exponent; 2 is an ellipse). */
const RING_MAX_EXP = 5;
/** "circle": the highest a corner of the word's ink may reach of the ring's half height. */
const RING_ROOM = 0.9;
/** "circle": the overshoot stroke, × the ring's half axes (a loop drawn by hand runs past its start). */
const RING_OVER_X = 1.05;
const RING_OVER_Y = 1.12;

/**
 * "circle": the ring around word `r`, in px: centre, half axes a and b,
 * superellipse exponent n (2: an ellipse) and tilt (radians). The half
 * axes are the word's half width and its band's half height plus the
 * padding; a wide word gets a flatter tilt (a tilted long ring would run
 * through the letters at its ends and reach the line above) and, where an
 * ellipse would cut the corners of the word's box, a squarer outline
 * (|x/a|^n + |y/b|^n = 1) that holds them with the stroke clear of them.
 */
export function ringGeometry(style: CaptionStyle, layout: PageLayout, r: WordBox) {
  const H = style.highlight;
  const band = textBand(style, layout, r.px);
  const hw = r.width / 2;
  const hh = (band.above + band.below) / 2;
  const cx = r.x + hw;
  const cy = r.baseline - (band.above - band.below) / 2;
  const t = (H.thickness ?? 0.07) * r.px;
  let a = hw + (H.padX ?? 0.22) * r.px;
  let b = hh + (H.padY ?? 0.2) * r.px;
  const rot0 = ((H.rotate ?? -4) * Math.PI) / 180;
  const rot = rot0 * Math.min(1, (RING_LEVEL * b) / a);
  // the corners of the word's own ink box (boxFit "ink": its ascenders, dots, accents and
  // descenders; else cap height to baseline) in the ring's own, untilted frame, the stroke's
  // half width clear of them
  const cos = Math.cos(rot);
  const sin = Math.sin(rot);
  const capH = (layout.capH / layout.px) * r.px;
  const above = Math.max(capH, r.ink?.[0] ?? 0);
  const below = Math.max(0, r.ink?.[1] ?? 0);
  const x0 = hw + t / 2;
  const corners: [number, number][] = [];
  for (const y of [r.baseline - above - cy - t / 2, r.baseline + below - cy + t / 2]) {
    for (const x of [-x0, x0]) corners.push([Math.abs(x * cos + y * sin), Math.abs(-x * sin + y * cos)]);
  }
  // a corner as high as the half height (tall accents over a short word): the ring grows taller first
  const tallest = Math.max(...corners.map(([, y]) => y));
  if (tallest > RING_ROOM * b) b = tallest / RING_ROOM;
  const reach = (n: number, aa: number) => Math.max(...corners.map(([x, y]) => (x / aa) ** n + (y / b) ** n));
  let n = 2;
  if (reach(2, a) > 1) {
    if (reach(RING_MAX_EXP, a) <= 1) {
      // the least n that holds the corners (a superellipse grows towards its box as n grows)
      let lo = 2;
      let hi = RING_MAX_EXP;
      for (let i = 0; i < 24; i++) {
        const mid = (lo + hi) / 2;
        if (reach(mid, a) <= 1) hi = mid;
        else lo = mid;
      }
      n = hi;
    } else {
      // even the squarest outline is too short: it grows sideways, never towards the lines around it
      n = RING_MAX_EXP;
      a = Math.max(...corners.map(([x, y]) => x / Math.pow(1 - (y / b) ** n, 1 / n)));
    }
  }
  return { cx, cy, a, b, n, rot, damp: rot0 === 0 ? 1 : rot / rot0 };
}

/** The ring's outline from angle t0 to t1 (superellipse parameter), as a path. */
function ringPath(ctx: Ctx2D, cx: number, cy: number, a: number, b: number, n: number, rot: number, t0: number, t1: number) {
  if (n === 2) {
    ctx.ellipse(cx, cy, a, b, rot, t0, t1);
    return;
  }
  const cos = Math.cos(rot);
  const sin = Math.sin(rot);
  const e = 2 / n;
  const steps = Math.max(2, Math.ceil((Math.abs(t1 - t0) / (2 * Math.PI)) * 160));
  for (let i = 0; i <= steps; i++) {
    const th = t0 + ((t1 - t0) * i) / steps;
    const c = Math.cos(th);
    const s = Math.sin(th);
    const x = a * Math.sign(c) * Math.abs(c) ** e;
    const y = b * Math.sign(s) * Math.abs(s) ** e;
    const px = cx + x * cos - y * sin;
    const py = cy + x * sin + y * cos;
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }
}

/** Axis-aligned bounds of the ring around `r` (its overshoot and stroke included), in px. */
export function ringBounds(style: CaptionStyle, layout: PageLayout, r: WordBox) {
  const g = ringGeometry(style, layout, r);
  const t = ((style.highlight.thickness ?? 0.07) * r.px) / 2 + 1;
  const a = g.a * RING_OVER_X;
  const b = g.b * RING_OVER_Y;
  const rot = Math.abs(g.rot) + 0.06 * g.damp;
  const cy = g.cy - 0.04 * r.px;
  const w = a * Math.cos(rot) + b * Math.sin(rot) + t;
  const h = a * Math.sin(rot) + b * Math.cos(rot) + t;
  return { left: g.cx - w, right: g.cx + w, top: Math.min(cy, g.cy) - h, bottom: Math.max(cy, g.cy) + h };
}

/**
 * "circle": a hand-drawn ring around the spoken word, tilted by `rotate`
 * degrees (less for a wide word), an ellipse or, around a long word, a
 * squarer oval that keeps clear of its letters (ringGeometry). With
 * "wipe" it is drawn on as the word comes in; once closed, the pen runs a
 * little past its start, like a loop drawn by hand.
 */
function drawRing(c: Ctx, r: WordBox) {
  const { ctx, style, layout, state } = c;
  const H = style.highlight;
  const { cx, cy, a, b, n, rot, damp } = ringGeometry(style, layout, r);
  const p = wipeOf(style, state);
  if (p <= 0) return;
  const a0 = -Math.PI * 0.62;
  ctx.strokeStyle = H.color ?? "#FF3B30";
  ctx.lineWidth = (H.thickness ?? 0.07) * r.px;
  ctx.lineJoin = "round";
  const k = ctx as unknown as { lineCap?: string };
  if ("lineCap" in ctx) k.lineCap = "round";
  ctx.beginPath();
  ringPath(ctx, cx, cy, a, b, n, rot, a0, a0 + 2 * Math.PI * p);
  ctx.stroke();
  if (p >= 1) {
    ctx.beginPath();
    ringPath(ctx, cx, cy - 0.04 * r.px, a * RING_OVER_X, b * RING_OVER_Y, n, rot + 0.06 * damp, a0 - 0.1, a0 + 0.55);
    ctx.stroke();
  }
}

/**
 * Of the gap to its nearest neighbour on the line, how much a bar may
 * cover on each side of the spoken word: the space between two words
 * stays readable as a space (a highlighter band that touched the word
 * before read as one long word).
 */
export const BAR_GAP_SHARE = 0.4;

/** Room (px) a bar may take on each side of word `r`: BAR_GAP_SHARE of the smaller gap to a neighbour. */
function barRoom(layout: PageLayout, r: WordBox): number {
  const line = layout.lines.find((l) => l.words.includes(r));
  if (!line) return Infinity;
  const i = line.words.indexOf(r);
  const prev = line.words[i - 1];
  const next = line.words[i + 1];
  const left = prev ? r.x - (prev.x + prev.width) : Infinity;
  const right = next ? next.x - (r.x + r.width) : Infinity;
  return BAR_GAP_SHARE * Math.max(0, Math.min(left, right));
}

/**
 * Where the "bar" highlight of word `r` goes (px, unscaled word space): a
 * band behind the letters (offset < 0, a highlighter) or a line under
 * them. With a slant it is a parallelogram whose top edge starts `slant`
 * further right than its bottom edge, centred on the word. Its reach past
 * the word (padding plus half the slant) never takes more than
 * BAR_GAP_SHARE of the space to a neighbour: padding and slant shrink
 * together to keep it. `grow` (0..1, "wipe") is how much of it is drawn
 * from the left.
 */
export function barGeometry(style: CaptionStyle, layout: PageLayout, r: WordBox, grow = 1) {
  const H = style.highlight;
  let padX = (H.padX ?? 0.06) * r.px;
  let slant = (H.slant ?? 0) * r.px;
  const reach = padX + slant / 2;
  const room = barRoom(layout, r);
  if (reach > room) {
    const k = room / reach;
    padX *= k;
    slant *= k;
  }
  const offset = H.offset ?? 0.12;
  const w = (r.width + 2 * padX) * grow;
  return {
    /** Left end of the bottom edge; the top edge starts `slant` further right. */
    x: r.x - padX - slant / 2,
    top: r.baseline + offset * r.px,
    w,
    h: (H.thickness ?? 0.08) * r.px,
    slant,
    under: offset >= 0,
  };
}

/** Draws the "bar" highlight of word `r` (barGeometry), with an edge under a line below the letters. */
function drawBar(c: Ctx, r: WordBox) {
  const { ctx, style, state } = c;
  const H = style.highlight;
  const g = barGeometry(style, c.layout, r, wipeOf(style, state));
  if (g.w <= 0) return;
  const rad = (H.radius ?? 0.02) * r.px;
  // a line under the letters gets an edge (its own, else the text's outline) so it reads on bright frames
  const K = H.edge ? { color: H.edge, width: style.stroke?.width ?? 0.05 } : style.stroke;
  if (g.under && K && K.width > 0) {
    const e = K.width * 0.6 * r.px;
    ctx.fillStyle = K.color;
    roundRect(ctx, g.x - e, g.top - e, g.w + 2 * e, g.h + 2 * e, rad + e);
    ctx.fill();
  }
  ctx.fillStyle = rgba(H.color ?? "#FFE600", H.opacity ?? 1);
  if (g.slant) {
    ctx.beginPath();
    ctx.moveTo(g.x + g.slant, g.top);
    ctx.lineTo(g.x + g.slant + g.w, g.top);
    ctx.lineTo(g.x + g.w, g.top + g.h);
    ctx.lineTo(g.x, g.top + g.h);
    ctx.closePath();
  } else roundRect(ctx, g.x, g.top, g.w, g.h, rad);
  ctx.fill();
}

/** The karaoke layer: the active word's fill in the highlight colour. */
export function drawSweep(
  ctx: Ctx2D,
  page: Page,
  layout: PageLayout,
  style: CaptionStyle,
  state: DrawState,
  lang?: string,
): void {
  const H = style.highlight;
  if (H.mode !== "karaoke" || !H.color) return;
  const r = layout.lines.flatMap((l) => l.words).find((x) => x.k === state.active);
  if (!r) return;
  const c: Ctx = { ctx, page, layout, style, state, lang, fonts: new Map(), fits: new Map() };
  ctx.save();
  prepareText(ctx);
  pageTransform(ctx, style, layout, state);
  withWord(c, r, () => {
    setFont(c, r);
    ctx.fillStyle = H.color;
    drawWordText(c, r, "fill");
  });
  ctx.restore();
}

/** Canvas-space rectangle of the spoken part of the active word (karaoke). */
export function sweepRect(layout: PageLayout, active: number, progress: number) {
  const r = layout.lines.flatMap((l) => l.words).find((x) => x.k === active);
  if (!r) return null;
  const p = Math.min(1, Math.max(0, progress));
  return { x: r.x - r.px, y: r.baseline - r.px * 1.2, w: r.px + r.width * p, h: r.px * 1.6 };
}

/**
 * Conservative bounds of everything a page can draw in any state
 * (effects, scale, skew), in canvas px — the bitmap size for cache.ts.
 */
export function pageBounds(layout: PageLayout, style: CaptionStyle) {
  const px = layout.px;
  const band = textBand(style, layout);
  const H = style.highlight;
  let m = 0.3 * px;
  if (style.stroke) m += style.stroke.width * px;
  if (style.shadow) m += (Math.max(Math.abs(style.shadow.dx), Math.abs(style.shadow.dy)) + 2 * style.shadow.blur) * px;
  if (style.shadows?.length) {
    const far = Math.max(...style.shadows.map((l) => Math.max(Math.abs(l.dx), Math.abs(l.dy))));
    m += far * Math.max(1, H.layerScale ?? 1) * px;
  }
  if (style.glow) m += 2.5 * style.glow.blur * px;
  const B = style.box;
  if (B) {
    m += Math.max(B.padX, B.padY) * px;
    // box mode "word": a pill wider than its padding (Devanagari, layout.ts pillReach)
    if (B.mode === "word") m += Math.max(0, ...layout.lines.flatMap((l) => l.words.flatMap((w) => w.pill ?? [0])));
    if (B.shadow) m += Math.max(Math.abs(B.shadow.dx), Math.abs(B.shadow.dy)) * px;
    if (B.tail) m += TAIL_REACH * px;
  }
  if (H.mode === "box") m += Math.max(H.padX ?? 0.18, H.padY ?? 0.08) * px;
  if (H.mode === "circle") {
    // the ring of the widest reach past its word (a long word's ring is squarer, a short one's tilted)
    let reach = ringReach(H) * px;
    for (const r of layout.lines.flatMap((l) => l.words)) {
      const q = ringBounds(style, layout, r);
      const above = r.baseline - band.above;
      const below = r.baseline + band.below;
      reach = Math.max(reach, r.x - q.left, q.right - (r.x + r.width), above - q.top, q.bottom - below);
    }
    m += reach;
  }
  if (H.mode === "bar") {
    // padding plus half the slant to the side; below the letters: the bar, its edge
    const side = (H.padX ?? 0.06) + (H.slant ?? 0) / 2;
    const under = (H.offset ?? 0.12) + (H.thickness ?? 0.08) + 0.6 * (style.stroke?.width ?? 0.05);
    m += Math.max(side, under) * px;
  }
  if (H.mode === "font") {
    // the spoken word's reach past its slot (slotBox), the farthest of the page's words
    let over = 0;
    for (const r of layout.lines.flatMap((l) => l.words)) {
      const b = slotBox(r, true);
      over = Math.max(over, r.x - b.x);
    }
    m += over;
  }
  const left = layout.box.left;
  const right = layout.box.right;
  const top = layout.lines[0].baseline - band.above;
  const bottom = layout.lines[layout.lines.length - 1].baseline + band.below;
  // active-word scale (≤ 1.14 × 1.25)
  const widest = Math.max(...layout.lines.flatMap((l) => l.words.map((w) => w.width)));
  const grow = 0.2 * widest + 0.2 * px;
  const skew = Math.abs(Math.tan(((style.transform?.skewDeg ?? 0) * Math.PI) / 180)) * (bottom - top);
  // the page-in scale around the block centre: pop ≈ 1.03 (0.04 of the width), bounce / stomp more
  const over = (MAX_PAGE_SCALE[style.animation.pageIn] ?? 1) - 1;
  const popX = Math.max(0.04, over) * (right - left) + over * m;
  const popY = (over * (bottom - top + 2 * m)) / 2;
  const rise = style.animation.pageIn === "rise" ? RISE_LINES * layout.lineH : 0;
  // a band runs the frame's full width
  const full = B?.mode === "band";
  const x0 = full ? 0 : Math.floor(Math.max(0, left - m - grow - skew - popX));
  const x1 = full ? layout.W : Math.ceil(Math.min(layout.W, right + m + grow + skew + popX));
  const y0 = Math.floor(Math.max(0, top - m - 0.2 * px - popY));
  const y1 = Math.ceil(Math.min(layout.H, bottom + m + 0.2 * px + popY + rise));
  return { x: x0, y: y0, w: Math.max(1, x1 - x0), h: Math.max(1, y1 - y0) };
}
