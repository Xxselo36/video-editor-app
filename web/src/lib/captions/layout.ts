/**
 * Paging and layout (captions.md §4.4), from metric tables only.
 *
 * 1. Chunks: the words are split at hard breaks — a cut, a sentence end
 *    (. ! ? … 。 ！ ？ । ॥), a pause longer than `maxGapSec`, a user
 *    `breakBefore`. A page never spans a chunk boundary.
 * 2. Pages: each chunk is filled greedily. A word joins the page if the
 *    page still fits in `maxLines` lines of at most `wordsPerLine` words and
 *    `maxWidth` (in em of the real font), and the page has fewer than
 *    `maxWords`. A clause end (, ; : 、 ，) closes a page once it is half full.
 * 3. Orphans: a chunk never ends on a one-word page while the page before
 *    has 3+ words — one word moves over (if it fits).
 * 4. Timing: a page runs from its first word's start to
 *    min(last word end + hold, next page start, next cut).
 * 5. Size: never shrink per page. The only exception is a single word
 *    wider than the line: it gets a page of its own, drawn smaller.
 *
 * Japanese and Chinese have no spaces: their tokens are merged per chunk
 * and re-cut into words with Intl.Segmenter (times interpolated by
 * characters inside a token), and no space is put between two CJK words.
 */
import { caseText } from "./case";
import { isEmphasis } from "./emphasis";
import { faceChain, highlightFontId, lastFontReady, setScript, stripUndrawable } from "./fonts";
import { FONT_OVERFLOW, INK_PAD } from "./draw";
import { devanagariInkBoxes, inkOf, measureText, requireFont } from "./metrics";
import { joinsWithoutSpace, segmentsWithoutSpaces } from "./scripts";
import type { CaptionStyle, CaptionWord, LineBox, Page, PageLayout, PageWord, WordBox } from "./types";

export type LayoutOptions = {
  W: number;
  H: number;
  /** Transcript language (case mapping, fonts, segmentation, emphasis). */
  lang?: string;
  /** Output times of cuts; a page never spans one. */
  breaks?: readonly number[];
};

const SENTENCE_END = /[.!?…。！？।॥‼⁇⁈⁉][)"'’”»›\]」』）】]*$/u;
const CLAUSE_END = /[,;:、，；：][)"'’”»›\]」』）]*$/u;

type Unit = {
  index: number;
  id?: string;
  source: string;
  start: number;
  end: number;
  breakBefore?: boolean;
  /** Position in the start-sorted units (the PagesMemo's chunk key). */
  pos?: number;
  /** SENTENCE_END.test(source), once per unit. */
  sentEnd?: boolean;
};

type ChunkPages = { words: PageWord[]; oversized: boolean }[];

/**
 * What buildPages keeps between calls that differ only in `breaks` (the
 * editor's preview: a trim, split, cut or reorder moves a cut, the words
 * stay): the units of the same words array and the pages of every chunk
 * that is still the same run of units. The output is exactly that of a
 * call without it (layout.test.ts); it is only used while the words
 * array, the style object, the size and the language are the same ones.
 * One memo per caller (CaptionRenderer).
 */
export type PagesMemo = {
  words?: readonly CaptionWord[];
  style?: CaptionStyle;
  W?: number;
  H?: number;
  lang?: string;
  /** The last resort's tables were in (they come with the first text that needs them, and measure its words anew). */
  last?: boolean;
  units?: Unit[];
  chunks: Map<string, ChunkPages>;
  /** The Page made for each chunk page last time (reused when unchanged). */
  pages?: Map<object, Page>;
};

export const pagesMemo = (): PagesMemo => ({ chunks: new Map() });

/** Sorted finite breaks and the first one above x (binary search). */
function breakIndex(breaks: readonly number[]): (x: number) => number | undefined {
  const sorted = breaks.filter((b) => !Number.isNaN(b)).sort((a, b) => a - b);
  return (x) => {
    let lo = 0;
    let hi = sorted.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (sorted[mid] > x) hi = mid;
      else lo = mid + 1;
    }
    return sorted[lo];
  };
}

function clean(text: string): string {
  return text.normalize("NFC").replace(/\s+/g, " ").trim();
}

/** Splits units into chunks at hard breaks (rule 1). */
function chunk(units: Unit[], maxGapSec: number, breaks: readonly number[]): Unit[][] {
  const chunks: Unit[][] = [];
  let cur: Unit[] = [];
  // the first break after prev.start (one search per unit, not a scan of every break)
  const above = breakIndex(breaks);
  for (const u of units) {
    const prev = cur[cur.length - 1];
    if (prev) {
      const gap = u.start - prev.end;
      const next = above(prev.start + 1e-3);
      const cut = next !== undefined && next <= u.start + 1e-3;
      const sentEnd = prev.sentEnd ?? (prev.sentEnd = SENTENCE_END.test(prev.source));
      if (u.breakBefore || cut || gap > maxGapSec + 1e-9 || sentEnd) {
        chunks.push(cur);
        cur = [];
      }
    }
    cur.push(u);
  }
  if (cur.length) chunks.push(cur);
  return chunks;
}

const PUNCT_ONLY = /^[\p{P}\p{S}]+$/u;
const OPENING = /^[\p{Ps}\p{Pi}¿¡]+$/u;

/**
 * A token that is only punctuation or a symbol ("%", "–", "!", "«") never
 * stands alone on a line: it joins the word before it (opening marks: the
 * word after it) with a no-break space, as in "100 %" or "kommst –".
 */
function gluePunctuation(units: Unit[]): Unit[] {
  const out: Unit[] = [];
  let lead = null as Unit | null;
  for (const u of units) {
    if (PUNCT_ONLY.test(u.source)) {
      const prev = out[out.length - 1];
      if (prev && !OPENING.test(u.source) && !lead) {
        out[out.length - 1] = { ...prev, source: `${prev.source} ${u.source}`, end: Math.max(prev.end, u.end) };
      } else {
        lead = lead ? { ...lead, source: `${lead.source} ${u.source}`, end: u.end } : u;
      }
      continue;
    }
    if (lead) {
      out.push({ ...u, index: lead.index, id: lead.id ?? u.id, source: `${lead.source} ${u.source}`, start: lead.start });
      lead = null;
    } else out.push(u);
  }
  if (lead) {
    const prev = out[out.length - 1];
    if (prev) out[out.length - 1] = { ...prev, source: `${prev.source} ${lead.source}`, end: Math.max(prev.end, lead.end) };
    else out.push(lead);
  }
  return out;
}

type SegmenterLike = { segment(s: string): Iterable<{ segment: string; index: number; isWordLike?: boolean }> };

function segmenter(lang: string): SegmenterLike | null {
  const Seg = (Intl as unknown as { Segmenter?: new (l: string, o: object) => SegmenterLike }).Segmenter;
  if (!Seg) return null;
  try {
    return new Seg(lang, { granularity: "word" });
  } catch {
    return null;
  }
}

/**
 * Japanese/Chinese: Whisper tokens are characters or fragments. Merge a
 * chunk's tokens and cut the text into words with Intl.Segmenter;
 * punctuation sticks to the word before it. A word's times come from the
 * tokens it covers, interpolated by character inside a split token.
 */
export function segmentChunk(units: Unit[], lang: string): Unit[] {
  const seg = segmenter(lang);
  if (!seg || units.length === 0) return units;
  const text = units.map((u) => u.source).join("");
  // character offset → unit
  const bounds: { from: number; to: number; u: Unit }[] = [];
  let pos = 0;
  for (const u of units) {
    const len = u.source.length;
    bounds.push({ from: pos, to: pos + len, u });
    pos += len;
  }
  const timeAt = (offset: number, isEnd: boolean): number => {
    const b =
      bounds.find((x) => (isEnd ? offset > x.from && offset <= x.to : offset >= x.from && offset < x.to)) ??
      bounds[isEnd ? bounds.length - 1 : 0];
    const f = b.to > b.from ? (offset - b.from) / (b.to - b.from) : 0;
    return b.u.start + (b.u.end - b.u.start) * Math.min(1, Math.max(0, f));
  };
  const pieces: { from: number; to: number; word: boolean }[] = [];
  for (const s of seg.segment(text)) {
    const from = s.index;
    const to = s.index + s.segment.length;
    if (!s.segment.trim()) continue;
    const word = s.isWordLike !== false;
    const last = pieces[pieces.length - 1];
    if (!word && last) last.to = to;
    else if (word && last && !last.word) {
      last.to = to;
      last.word = true;
    } else pieces.push({ from, to, word });
  }
  return pieces.map((p) => {
    const first = bounds.find((b) => p.from < b.to) ?? bounds[0];
    const covered = bounds.filter((b) => b.from < p.to && b.to > p.from);
    return {
      index: first.u.index,
      id: covered.map((b) => b.u.id).find(Boolean),
      source: text.slice(p.from, p.to),
      start: timeAt(p.from, false),
      end: timeAt(p.to, true),
      breakBefore: p.from === first.from ? first.u.breakBefore : undefined,
    };
  });
}

/** Everything paging and layout need about the style at this frame size. */
export type Geometry = {
  /** Font size in px as drawn: on the PX_STEP grid. */
  px: number;
  /**
   * The exact font size (style size × short side). Paging and line breaks
   * use it (through maxEm), never the snapped px: they must not depend on
   * the canvas size, so the editor's preview pages like the export.
   */
  pxExact: number;
  maxEm: number;
  spaceEm: number;
  /** Box mode "word": the least space between two words in em (two pills never touch), also between two CJK words. */
  pillGapEm?: number;
};

/**
 * Font sizes are whole multiples of PX_STEP device pixels (UT5 parity):
 * Chromium and Skia in Node (the render worker) rasterise a fractional
 * size differently enough to show in the caption crop's SSIM; on the same
 * whole size they agree. 0 turns it off.
 */
export const PX_STEP = 1;

/** `px` on the PX_STEP grid (down: never larger, for sizes that must still fit). */
export function snapPx(px: number, down = false): number {
  if (!(PX_STEP > 0) || !(px > 0)) return px;
  const v = (down ? Math.floor(px / PX_STEP + 1e-9) : Math.round(px / PX_STEP)) * PX_STEP;
  return Math.max(PX_STEP, v);
}

export function geometry(style: CaptionStyle, W: number, H: number): Geometry {
  const font = requireFont(style.font.id);
  const pxExact = style.font.size * Math.min(W, H);
  const px = snapPx(pxExact);
  const maxEm = (style.layout.maxWidth * W) / pxExact;
  const space = (font.advance(0x20) ?? font.upm * 0.26) / font.upm;
  // a scaled active word needs room so it never touches its neighbours
  const grow = style.highlight.mode === "scale" ? ((style.highlight.scale ?? 1.12) - 1) * 2.2 : 0;
  const spaceEm = space * style.layout.wordSpacing + grow;
  const pills = pillShape(style);
  // box mode "word": two pills never touch, whatever the font's space
  const out: Geometry = { px, pxExact, maxEm, spaceEm };
  if (pills) {
    out.spaceEm = Math.max(spaceEm, pills.gap);
    out.pillGapEm = pills.gap;
  }
  return out;
}

/** Box mode "word": the clear space between two pills, × font size (beyond their padding). */
export const PILL_GAP = 0.08;

/** Box mode "word": the pills' padding, corner radius and least distance between two words, in em. */
function pillShape(style: CaptionStyle): { padX: number; radius: number; gap: number } | null {
  const B = style.box;
  if (B?.mode !== "word") return null;
  const H = style.highlight;
  // the spoken word's pill (highlight "box") is drawn over the word's own
  const own = H.mode === "box";
  const padX = Math.max(B.padX, own ? (H.padX ?? 0.18) : 0);
  const radius = Math.max(B.radius, own ? (H.radius ?? 0.18) : 0);
  return { padX, radius, gap: 2 * padX + PILL_GAP };
}

/**
 * Box mode "word" with boxFit "ink": how much wider than its padding a
 * Devanagari word's pill must be, [left, right] in em, so every glyph's ink
 * box stays inside the pill's rounded ends (the curl of ई / ी reaches
 * about 0.15 em past the advance, at the very top of the ink). Assumes the
 * lowest pill top and bottom the page can give the word (its own ink, or
 * the cap band, plus the padding) and the largest corner radius, so the
 * real pill always holds its letters. null: no extension (other scripts,
 * or the shaper not loaded yet).
 */
export function pillReach(text: string, chain: Parameters<typeof devanagariInkBoxes>[1], style: CaptionStyle): [number, number] | null {
  const shape = pillShape(style);
  if (!shape || style.boxFit !== "ink") return null;
  const boxes = devanagariInkBoxes(text, chain);
  if (!boxes || !boxes.length) return null;
  const font = requireFont(style.font.id);
  const capH = font.capHeight / font.upm;
  const B = style.box!;
  const band = style.font.case === "upper" ? { above: capH + 0.02, below: 0.04 } : { above: capH + 0.07, below: 0.24 };
  let inkTop = -Infinity;
  let inkBottom = -Infinity;
  for (const b of boxes) {
    inkTop = Math.max(inkTop, b[2]);
    inkBottom = Math.max(inkBottom, b[3]);
  }
  // the pill's edges above and below the baseline (textBand with boxFit "ink", then the padding)
  const top = Math.max(band.above, inkTop + INK_PAD - B.padY) + B.padY;
  const bottom = Math.max(band.below, inkBottom + INK_PAD - B.padY) + B.padY;
  const r = Math.min(shape.radius, (top + bottom) / 2);
  // how far the rounded end is in from the pill's side, at depth d below its top (or above its bottom)
  const cut = (d: number) => (d >= r ? 0 : r - Math.sqrt(r * r - (r - d) * (r - d)));
  const em = measureText(text, chain).em;
  let left = 0;
  let right = 0;
  for (const [x0, x1, t, b] of boxes) {
    const inset = Math.max(INK_PAD, cut(Math.min(top - t, bottom - b)));
    right = Math.max(right, x1 + inset - (em + shape.padX));
    left = Math.max(left, -shape.padX - (x0 - inset));
  }
  return left > 0 || right > 0 ? [Math.max(0, left), Math.max(0, right)] : null;
}

/**
 * "font" highlight: a word's slot is its own width plus at most this share
 * of a space for its spoken face. Not the wider of both faces, which left
 * every word that is not being spoken in a slot too wide for it: draw.ts
 * lets the spoken word overflow its slot a little (FONT_OVERFLOW) and
 * compresses it beyond that, so nothing reflows when the spoken word
 * changes and the gaps stay even.
 */
export const FONT_SLOT_ALLOW = 0.25;

/**
 * "font" highlight: the share of its own width the spoken word keeps at
 * least (highlight.keep, default this). A word whose spoken face is so much
 * wider that slot + 2 × FONT_OVERFLOW would compress it further gets a
 * wider slot instead: slightly wider gaps around that word, no squashed
 * letters (catalogue v2 §1 #5: Light & Bold ≥ 95 %, Serif Mix ≥ 90 %).
 */
export const FONT_KEEP = 0.9;

/**
 * A word is drawn up to this many characters. One line of so many is a
 * pixel or two high, so nothing of the rest could be seen; a document's word
 * has 200 at most (backend/doc.py MAX_WORD_TEXT), but any number of marks
 * may have joined it (gluePunctuation, segmentChunk).
 */
export const MAX_WORD_CHARS = 1000;

const drawnPart = (source: string) =>
  source.length > MAX_WORD_CHARS ? source.slice(0, MAX_WORD_CHARS).replace(/[\ud800-\udbff]$/, "") : source;

function toPageWords(units: Unit[], style: CaptionStyle, geo: Geometry, lang?: string): PageWord[] {
  const alt = highlightFontId(style);
  const words = units.map((u): PageWord => {
    const source = drawnPart(u.source);
    const text = caseText(source, style.font.case, lang);
    const script = setScript(text, style.font.id, lang, alt, style.font.fallbacks);
    const chain = faceChain(style.font.id, lang, script, style.font.fallbacks);
    const m = measureText(text, chain);
    // "font" highlight: the word measured in the spoken face too (both
    // chains are strict: ensureFonts loads their tables first)
    const altChain = alt ? faceChain(alt, lang, script) : null;
    const a = altChain ? measureText(text, altChain) : null;
    // the slot's room beyond the word's own width: at most FONT_SLOT_ALLOW of a space,
    // more only where the spoken word would otherwise keep less than `keep` of its width
    const keep = style.highlight.keep ?? FONT_KEEP;
    const allow = a
      ? Math.max(Math.min(Math.max(0, a.em - m.em), FONT_SLOT_ALLOW * geo.spaceEm), keep * a.em - 2 * FONT_OVERFLOW * geo.spaceEm - m.em)
      : 0;
    // boxFit "ink": how far the word's letters reach (only for such styles,
    // so every other style's pages stay exactly as they were); with a
    // "font" highlight, the farther of both faces
    let ink = style.boxFit === "ink" ? inkOf(text, chain) : null;
    if (ink && altChain) {
      const b = inkOf(text, altChain);
      if (b) ink = [Math.max(ink[0], b[0]), Math.max(ink[1], b[1])];
    } else if (style.boxFit === "ink" && altChain) ink = inkOf(text, altChain);
    const pill = geo.pillGapEm !== undefined ? pillReach(text, chain, style) : null;
    return {
      index: u.index,
      ...(u.id ? { id: u.id } : {}),
      source,
      text,
      start: u.start,
      end: Math.max(u.start, u.end),
      emphasis: isEmphasis(source),
      script,
      em: m.em + allow,
      ...(a ? { emOwn: m.em, emAlt: a.em } : {}),
      spaceAfterEm: geo.spaceEm,
      ...(m.approximate || a?.approximate ? { approximate: true } : {}),
      ...(ink ? { ink } : {}),
      ...(pill ? { pill } : {}),
    };
  });
  for (let i = 0; i + 1 < words.length; i++) {
    const w = words[i];
    if (geo.pillGapEm !== undefined) {
      // box mode "word": every word its own pill, CJK words too, wider by what its letters need
      w.spaceAfterEm = Math.max(geo.spaceEm, geo.pillGapEm + (w.pill?.[1] ?? 0) + (words[i + 1].pill?.[0] ?? 0));
    } else if (joinsWithoutSpace(w.text, words[i + 1].text)) w.spaceAfterEm = 0;
  }
  return words;
}

/** Greedy line breaking; returns word counts per line. */
function breakLines(words: readonly PageWord[], wordsPerLine: number, maxEm: number): number[] {
  const lines: number[] = [];
  let n = 0;
  let cur = 0;
  words.forEach((w, i) => {
    const gap = n ? words[i - 1].spaceAfterEm : 0;
    if (n && (n >= wordsPerLine || cur + gap + w.em > maxEm + 1e-9)) {
      lines.push(n);
      n = 0;
      cur = 0;
    }
    cur += (n ? gap : 0) + w.em;
    n++;
  });
  if (n) lines.push(n);
  return lines;
}

function fits(words: readonly PageWord[], style: CaptionStyle, maxEm: number): boolean {
  const L = style.layout;
  if (L.maxWords && words.length > L.maxWords) return false;
  return breakLines(words, L.wordsPerLine, maxEm).length <= L.maxLines;
}

/** Rules 1–5: words (output time) → pages. */
export function buildPages(
  words: readonly CaptionWord[],
  style: CaptionStyle,
  opts: LayoutOptions,
  memo?: PagesMemo,
): Page[] {
  const { W, H, lang, breaks = [] } = opts;
  const geo = geometry(style, W, H);
  const L = style.layout;
  const same =
    !!memo?.units &&
    memo.words === words &&
    memo.style === style &&
    memo.W === W &&
    memo.H === H &&
    memo.lang === lang &&
    memo.last === lastFontReady();
  let units: Unit[];
  if (same) units = memo!.units!;
  else {
    units = [];
    words.forEach((w, index) => {
      const source = clean(stripUndrawable(w.text, style.font.id, lang, highlightFontId(style), style.font.fallbacks).text);
      if (!source) return;
      units.push({ index, ...(w.id ? { id: w.id } : {}), source, start: w.start, end: w.end, breakBefore: w.breakBefore });
    });
    units.sort((a, b) => a.start - b.start || a.index - b.index);
    units.forEach((u, pos) => (u.pos = pos));
    if (memo) Object.assign(memo, { words, style, W, H, lang, last: lastFontReady(), units, chunks: new Map(), pages: undefined });
  }
  const used = memo ? new Map<string, ChunkPages>() : null;
  const segment = segmentsWithoutSpaces(lang);
  const capacity = L.maxWords ?? L.wordsPerLine * L.maxLines;
  const halfFull = Math.max(2, Math.ceil(capacity / 2));
  const pages: { words: PageWord[]; oversized: boolean }[] = [];
  for (const raw of chunk(units, L.maxGapSec, breaks)) {
    // the same run of units as last time: its pages as they were
    const key = memo ? `${raw[0].pos}:${raw.length}` : "";
    const known = memo?.chunks.get(key);
    if (known) {
      used!.set(key, known);
      pages.push(...known);
      continue;
    }
    const ws = toPageWords(segment ? segmentChunk(raw, lang ?? "ja") : gluePunctuation(raw), style, geo, lang);
    const out: { words: PageWord[]; oversized: boolean }[] = [];
    let pg: PageWord[] = [];
    const flush = () => {
      if (pg.length) out.push({ words: pg, oversized: false });
      pg = [];
    };
    for (const w of ws) {
      if (w.em > geo.maxEm + 1e-9) {
        flush();
        out.push({ words: [w], oversized: true });
        continue;
      }
      const prev = pg[pg.length - 1];
      const clauseEnd = prev && CLAUSE_END.test(prev.source) && pg.length >= halfFull;
      if (pg.length && (clauseEnd || !fits([...pg, w], style, geo.maxEm))) flush();
      pg.push(w);
    }
    flush();
    // rule 3: no lonely last word after a full page
    const n = out.length;
    if (n >= 2 && capacity > 1 && L.wordsPerLine > 1) {
      const last = out[n - 1];
      const before = out[n - 2];
      if (!last.oversized && !before.oversized && last.words.length === 1 && before.words.length >= 3) {
        const moved = before.words[before.words.length - 1];
        const candidate = [moved, ...last.words];
        if (fits(candidate, style, geo.maxEm)) {
          before.words = before.words.slice(0, -1);
          last.words = candidate;
        }
      }
    }
    used?.set(key, out);
    pages.push(...out);
  }
  if (memo && used) memo.chunks = used;
  const hold = style.timing.holdSec;
  const above = breakIndex(breaks);
  // with a memo, an unchanged page is the same object as last time
  const before = memo?.pages;
  const after = memo ? new Map<object, Page>() : null;
  const out = pages.map((p, i): Page => {
    const start = p.words[0].start;
    let lastEnd = -Infinity;
    for (const w of p.words) lastEnd = Math.max(lastEnd, w.end);
    const next = pages[i + 1];
    const cut = above(start + 1e-3);
    const end = Math.max(Math.min(lastEnd + hold, next ? next.words[0].start : Infinity, cut ?? Infinity), start + 1e-3);
    // the memo only lives while the style object is the same, so a kept
    // page's adjust (UT5, from style.captions) is still right
    const old = before?.get(p);
    let page: Page;
    if (old && old.index === i && old.end === end) page = old;
    else {
      page = { index: i, words: p.words, start, end, oversized: p.oversized };
      const adjust = pageAdjust(p.words, style);
      if (adjust) page.adjust = adjust;
    }
    after?.set(p, page);
    return page;
  });
  if (memo && after) memo.pages = after;
  return out;
}

/**
 * A page's own position / size (UT5): the adjustment of the first word on
 * it that has one (style.captions is keyed by the id of a caption's first
 * word; after a re-paging the word may sit further into a page).
 */
function pageAdjust(words: readonly PageWord[], style: CaptionStyle): Page["adjust"] | null {
  const map = style.captions;
  if (!map) return null;
  for (const w of words) {
    const a = w.id !== undefined && Object.prototype.hasOwnProperty.call(map, w.id) ? map[w.id] : undefined;
    if (a) return { id: w.id!, ...a };
  }
  return null;
}

/** Widest share of the frame width a caption may grow to (per-caption size). */
export const ADJUST_MAX_WIDTH = 0.96;

// ---------------------------------------------------------------- layout

// Layouts are cached per page object; styles are treated as immutable
// (resolveStyle returns a fresh object for every change).
const layoutCache = new WeakMap<Page, { key: string; layout: PageLayout }>();
const styleIds = new WeakMap<CaptionStyle, number>();
let nextStyleId = 1;
function styleKey(style: CaptionStyle): number {
  let id = styleIds.get(style);
  if (!id) {
    id = nextStyleId++;
    styleIds.set(style, id);
  }
  return id;
}

/** Positions of a page's lines and words, in px of a W×H frame. */
export function layoutPage(page: Page, style: CaptionStyle, opts: { W: number; H: number; lang?: string }): PageLayout {
  const { W, H } = opts;
  const key = `${W}x${H}|${styleKey(style)}`;
  const hit = layoutCache.get(page);
  if (hit && hit.key === key) return hit.layout;
  const L = style.layout;
  const font = requireFont(style.font.id);
  const geo = geometry(style, W, H);
  // Decisions in em (size-independent); only the drawn px is snapped.
  let exact = geo.pxExact;
  let down = false;
  if (page.oversized) {
    const widest = Math.max(...page.words.map((w) => w.em));
    exact *= Math.min(1, geo.maxEm / widest);
    down = true;
  }
  const counts = breakLines(page.words, L.wordsPerLine, page.oversized ? Infinity : geo.maxEm);
  // A caption's own size scales the page as broken at the style's size
  // (same lines), never wider than ADJUST_MAX_WIDTH of the frame.
  const adj = page.adjust;
  if (adj?.sizeScale !== undefined) {
    let f = adj.sizeScale / (style.sizeScale ?? 1);
    if (f > 1) {
      let widest = 0;
      let k0 = 0;
      for (const count of counts) {
        let em = 0;
        for (let j = 0; j < count; j++) em += page.words[k0 + j].em + (j ? page.words[k0 + j - 1].spaceAfterEm : 0);
        widest = Math.max(widest, em * exact);
        k0 += count;
      }
      if (widest > 0) f = Math.min(f, Math.max(1, (ADJUST_MAX_WIDTH * W) / widest));
    }
    exact *= f;
    down ||= f > 1;
  }
  const px = snapPx(exact, down);
  const lineH = px * style.font.lineHeight;
  const capH = (font.capHeight / font.upm) * px;
  const blockH = lineH * counts.length;
  const cx = L.x * W;
  let top = (adj?.y ?? L.y) * H - blockH / 2;
  top = Math.min(Math.max(top, H * 0.02), H * 0.98 - blockH);
  const lines: LineBox[] = [];
  let k = 0;
  counts.forEach((count, li) => {
    const ws = page.words.slice(k, k + count);
    let width = 0;
    ws.forEach((w, j) => {
      width += w.em * px + (j ? ws[j - 1].spaceAfterEm * px : 0);
    });
    const baseline = top + lineH * li + (lineH + capH) / 2;
    let x = cx - width / 2;
    const boxes: WordBox[] = ws.map((w, j) => {
      const box: WordBox = { k: k + j, text: w.text, x, width: w.em * px, baseline, px };
      if (w.pill) box.pill = [w.pill[0] * px, w.pill[1] * px];
      if (w.ink) box.ink = [w.ink[0] * px, w.ink[1] * px];
      if (w.emOwn !== undefined && w.emAlt !== undefined) {
        // the space after the word (0 only between two CJK words: then the one before it)
        const space = w.spaceAfterEm || page.words[Math.max(0, k + j - 1)].spaceAfterEm;
        box.slot = { own: w.emOwn * px, alt: w.emAlt * px, space: space * px };
      }
      x += w.em * px + w.spaceAfterEm * px;
      return box;
    });
    lines.push({ words: boxes, left: cx - width / 2, right: cx + width / 2, baseline });
    k += count;
  });
  const approximate = page.words.some((w) => w.approximate === true);
  // boxFit "ink": the page's ink, one height for every box of the page
  let ink: PageLayout["ink"];
  for (const w of page.words) {
    if (!w.ink) continue;
    ink = ink ? { top: Math.max(ink.top, w.ink[0]), bottom: Math.max(ink.bottom, w.ink[1]) } : { top: w.ink[0], bottom: w.ink[1] };
  }
  const layout: PageLayout = {
    W,
    H,
    px,
    lineH,
    capH,
    cx,
    cy: top + blockH / 2,
    lines,
    box: {
      left: Math.min(...lines.map((l) => l.left)),
      top: lines[0].baseline - capH,
      right: Math.max(...lines.map((l) => l.right)),
      bottom: lines[lines.length - 1].baseline + px * 0.22,
    },
    approximate,
    ...(ink ? { ink } : {}),
  };
  layoutCache.set(page, { key, layout });
  return layout;
}

/** Rounded, JSON-friendly layout (parity suite, test page). */
export function layoutJSON(page: Page, layout: PageLayout) {
  const r = (v: number) => Math.round(v * 100) / 100;
  return {
    index: page.index,
    start: r(page.start),
    end: r(page.end),
    px: r(layout.px),
    lines: layout.lines.map((l) =>
      l.words.map((b) => ({
        k: b.k,
        id: page.words[b.k].id,
        text: b.text,
        x: r(b.x),
        w: r(b.width),
        y: r(b.baseline),
      })),
    ),
  };
}
