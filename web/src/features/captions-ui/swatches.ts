/**
 * Customize's colour swatches per style (catalogue v2 §8). The first
 * swatch is always the style's own colour (or its gradient: Sunset,
 * Metal), the others come from the style's set. Text that sits on the
 * video (its outline, shadow or halo carries the contrast) gets the light
 * set; a style whose text sits on a light surface of its own will name a
 * set with ≥ 3:1 against that surface here (later waves). A set colour
 * too close to the style's own is left out: two swatches that look the
 * same are one choice.
 */
import type { CaptionStyle, PresetId } from "@/lib/captions";

/** For text on video: the shipped six. */
export const LIGHT_SET = ["#FFFFFF", "#FFE600", "#22E55B", "#38BDF8", "#FF5CA8", "#FF8A00"] as const;

type Row = "text" | "highlight";
/** Styles whose rows use another set than LIGHT_SET (none in wave 1: every new look's text sits on the video). */
const SETS: Partial<Record<PresetId, Partial<Record<Row, readonly string[]>>>> = {};

/** How many swatches a row shows, the style's own included. */
export const SWATCHES = 6;
/** RGB distance under which a set colour reads as the style's own. */
const SAME = 80;

function rgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((x) => x + x).join("") : h.slice(0, 6);
  const n = parseInt(full, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function distance(a: string, b: string): number {
  const [r1, g1, b1] = rgb(a);
  const [r2, g2, b2] = rgb(b);
  return Math.hypot(r1 - r2, g1 - g2, b1 - b2);
}

/** The style's own swatch of a row: a colour, or its gradient (CSS background) when it has one. */
export type StyleSwatch = { color: string; background: string; gradient: boolean };

function css(colors: readonly string[], stops?: readonly number[]): string {
  const at = (i: number) => Math.round(100 * Math.min(1, Math.max(0, stops?.[i] ?? i / (colors.length - 1))));
  return `linear-gradient(180deg, ${colors.map((c, i) => `${c} ${at(i)}%`).join(", ")})`;
}

/** The style's own text or highlight colour, as Customize's first swatch shows it. */
export function styleSwatch(preset: CaptionStyle | null, row: Row): StyleSwatch {
  if (!preset) return { color: "#FFFFFF", background: "#FFFFFF", gradient: false };
  if (row === "text") {
    const G = preset.fill.gradient;
    if (G && G.length >= 2) return { color: G[0].toUpperCase(), background: css(G, preset.fill.stops), gradient: true };
    const c = preset.fill.color.toUpperCase();
    return { color: c, background: c, gradient: false };
  }
  const H = preset.highlight;
  if (H.gradient && H.gradient.length >= 2) return { color: H.gradient[0].toUpperCase(), background: css(H.gradient, H.stops), gradient: true };
  // the colour the spoken word is marked with: the box, the bar or the word itself (white = the text's own)
  const c = (H.mode === "box" ? (H.boxColor ?? "#FFFFFF") : (H.color ?? "#FFFFFF")).toUpperCase();
  return { color: c, background: c, gradient: false };
}

/** The other swatches of a row (hex, upper case): the style's set, without colours too close to its own. */
export function setSwatches(presetId: PresetId, row: Row, own: StyleSwatch): string[] {
  const set = SETS[presetId]?.[row] ?? LIGHT_SET;
  return set
    .map((c) => c.toUpperCase())
    .filter((c) => own.gradient || distance(c, own.color) >= SAME)
    .slice(0, SWATCHES - 1);
}
