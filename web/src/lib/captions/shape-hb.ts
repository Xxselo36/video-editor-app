/**
 * HarfBuzz shaping for Devanagari widths (UT2, review C1).
 *
 * Hindi conjuncts and matras change advances, so summing per-codepoint
 * advances is wrong for Devanagari. `harfbuzzjs` (WASM, ~430 KB) is loaded
 * lazily — only when a caption text contains Devanagari (ensureFonts does
 * that) — in the browser and in Node alike, and shapes with the same font
 * bytes the browser draws with (the devanagari subset .ttf), so widths
 * match on every platform.
 *
 * The API is synchronous once loaded, so layout stays synchronous:
 * `await loadShaper()` + `registerShapingFont()` first, then measure.
 */
type HB = typeof import("harfbuzzjs");
type HBFont = InstanceType<HB["Font"]>;

let hb: HB | null = null;
let loading: Promise<HB> | null = null;
const faces = new Map<string, HBFont>();
const widths = new Map<string, number>();
const MAX_CACHE = 20000;

/** Loads the HarfBuzz module (WASM). Idempotent. */
export function loadShaper(): Promise<void> {
  if (hb) return Promise.resolve();
  if (!loading) {
    loading = import("harfbuzzjs").then((mod) => {
      hb = mod;
      return mod;
    });
    loading.catch(() => {
      loading = null;
    });
  }
  return loading.then(() => undefined);
}

export function shaperReady(): boolean {
  return hb !== null;
}

/** Registers the font bytes of a face ("<fontId>:<subset>") for shaping. */
export function registerShapingFont(faceKey: string, bytes: ArrayBuffer | Uint8Array): void {
  if (!hb) throw new Error("loadShaper() first");
  if (faces.has(faceKey)) return;
  const face = new hb.Face(new hb.Blob(bytes));
  faces.set(faceKey, new hb.Font(face));
}

export function hasShapingFont(faceKey: string): boolean {
  return faces.has(faceKey);
}

/**
 * Advance width of `text` shaped with the face's default features, in font
 * units; undefined until the shaper and the face are registered.
 */
export function shapeWidth(faceKey: string, text: string): number | undefined {
  const font = faces.get(faceKey);
  if (!hb || !font) return undefined;
  const key = `${faceKey}\u0000${text}`;
  const hit = widths.get(key);
  if (hit !== undefined) return hit;
  const buf = new hb.Buffer();
  buf.addText(text);
  buf.guessSegmentProperties();
  hb.shape(font, buf);
  let w = 0;
  for (const p of buf.getGlyphPositions()) w += p.xAdvance;
  if (widths.size >= MAX_CACHE) widths.clear();
  widths.set(key, w);
  return w;
}

const extents = new Map<string, [number, number]>();

/**
 * Ink extent of `text` shaped with the face, in font units: [top above
 * the baseline, bottom below it], from the shaped glyphs' extents plus
 * their GPOS offsets (matras, reph, stacked conjuncts). The same HarfBuzz
 * and font bytes as shapeWidth, so preview and export agree. undefined
 * until the shaper and the face are registered.
 */
export function shapeExtents(faceKey: string, text: string): [number, number] | undefined {
  const font = faces.get(faceKey);
  if (!hb || !font) return undefined;
  const key = `${faceKey}\u0000${text}`;
  const hit = extents.get(key);
  if (hit) return hit;
  const buf = new hb.Buffer();
  buf.addText(text);
  buf.guessSegmentProperties();
  hb.shape(font, buf);
  const infos = buf.getGlyphInfos();
  const pos = buf.getGlyphPositions();
  let top = -Infinity;
  let bottom = -Infinity;
  infos.forEach((g, i) => {
    const e = font.glyphExtents(g.codepoint);
    if (!e || (e.width === 0 && e.height === 0)) return;
    const y = pos[i]?.yOffset ?? 0;
    top = Math.max(top, y + e.yBearing);
    bottom = Math.max(bottom, -(y + e.yBearing + e.height));
  });
  const out: [number, number] = top === -Infinity ? [0, 0] : [top, Math.max(0, bottom)];
  if (extents.size >= MAX_CACHE) extents.clear();
  extents.set(key, out);
  return out;
}

/** A shaped glyph's ink box in font units: [left, right] from the run's pen start, [top above the baseline, bottom below it]. */
export type GlyphBox = readonly [x0: number, x1: number, top: number, bottom: number];

const boxes = new Map<string, readonly GlyphBox[]>();

/**
 * Ink boxes of the glyphs of `text` shaped with the face, in font units
 * (pen positions, GPOS offsets and glyph extents, as shapeExtents): where
 * the letters reach past the run's advance box, e.g. the curl of ई and ी
 * to the right of its word (box mode "word": a pill's rounded ends).
 * undefined until the shaper and the face are registered.
 */
export function shapeGlyphBoxes(faceKey: string, text: string): readonly GlyphBox[] | undefined {
  const font = faces.get(faceKey);
  if (!hb || !font) return undefined;
  const key = `${faceKey}\u0000${text}`;
  const hit = boxes.get(key);
  if (hit) return hit;
  const buf = new hb.Buffer();
  buf.addText(text);
  buf.guessSegmentProperties();
  hb.shape(font, buf);
  const infos = buf.getGlyphInfos();
  const pos = buf.getGlyphPositions();
  const out: GlyphBox[] = [];
  let pen = 0;
  infos.forEach((g, i) => {
    const p = pos[i];
    const e = font.glyphExtents(g.codepoint);
    if (e && (e.width !== 0 || e.height !== 0)) {
      const x0 = pen + (p?.xOffset ?? 0) + e.xBearing;
      const y = (p?.yOffset ?? 0) + e.yBearing;
      out.push([x0, x0 + e.width, y, -(y + e.height)]);
    }
    pen += p?.xAdvance ?? 0;
  });
  if (boxes.size >= MAX_CACHE) boxes.clear();
  boxes.set(key, out);
  return out;
}
