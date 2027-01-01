/**
 * Customize's colour swatches per style (catalogue v2 §8). The first
 * swatch is always the style's own colour (or its gradient: Sunset,
 * Metal), the others come from the style's set. Text that sits on the
 * video (its outline, shadow or halo carries the contrast) gets the light
 * set; a style whose text sits on a surface of its own (a card, a pill, a
 * label, a bubble) gets a set with at least 3:1 against that surface
 * (WCAG large text): the dark set on light surfaces (Typewriter's cream
 * strips, Headline's white ones, Word by Word's teal ones in docs of
 * version 3), white, yellow and near-black on Banner's red labels and
 * Chat's blue bubble, a saturated set against Sticker's white die-cut
 * border. Color Edge's dark letters inside their bright edge take the
 * dark set too; its spoken word, edge and all in one colour, the light
 * set. Word Pills' spoken word is marked by its pill's colour, so its
 * highlight row has no white and no yellow (no marking against the white
 * pills). A set colour too close to the style's own is left out: two
 * swatches that look the same are one choice. So is one too close to the
 * style's outline: the outline draws the letter shapes, and a fill in its
 * colour melts them into a blob (Mega's violet edge), unless the outline
 * takes the picked colour with the word (Color Edge). Terminal's dark
 * strips take the light set, which leaves out the green next to its own.
 */
import { docRules, getPreset, type CaptionStyle, type PresetId } from "@/lib/captions";

/** For text on video: the shipped six. */
export const LIGHT_SET = ["#FFFFFF", "#FFE600", "#22E55B", "#38BDF8", "#FF5CA8", "#FF8A00"] as const;

type Row = "text" | "highlight";

/** For text on a light surface of its own (card, pill, comic box, paper strip, teal strip): 3.67–18.25:1. */
const DARK_SET = ["#16141C", "#1D4ED8", "#B91C1C", "#047857", "#6D28D9", "#C2410C"] as const;

/** On Banner's red labels and Chat's blue bubble only these reach 3:1 (3.13–4.59:1). */
const ON_COLOUR_SET = ["#FFFFFF", "#FFE600", "#16141C"] as const;

/** Sticker: saturated colours against its white die-cut border (3.28–5.70:1). */
const STICKER_SET = ["#FF3E9A", "#2D7BFF", "#7C3AED", "#E5262D", "#0A9B5C", "#F25C05", "#D61F7A"] as const;

/** Word Pills' spoken-word pill: no white, no yellow (they vanish against the white pills). */
const PILL_SET = ["#FF8A00", "#22E55B", "#38BDF8", "#6D28D9", "#16141C"] as const;

/** Styles whose rows use another set than LIGHT_SET. */
const SETS: Partial<Record<PresetId, Partial<Record<Row, readonly string[]>>>> = {
  edge: { text: DARK_SET },
  headline: { text: DARK_SET, highlight: DARK_SET },
  sticker: { text: STICKER_SET, highlight: STICKER_SET },
  banner: { text: ON_COLOUR_SET, highlight: ON_COLOUR_SET },
  comic: { text: DARK_SET, highlight: DARK_SET },
  pills: { text: DARK_SET, highlight: PILL_SET },
  card: { text: DARK_SET, highlight: DARK_SET },
  chat: { text: ON_COLOUR_SET, highlight: ON_COLOUR_SET },
  // no highlight row: Typewriter marks no spoken word
  typewriter: { text: DARK_SET },
};
/** The same for docs of version 3, where Word by Word's text sits on teal strips. */
const SETS_V3: typeof SETS = { ...SETS, reveal: { text: DARK_SET, highlight: DARK_SET } };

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

const plain = (hex: string): StyleSwatch => {
  const c = hex.toUpperCase();
  return { color: c, background: c, gradient: false };
};

/**
 * The style's own text or highlight colour, as Customize's first swatch
 * shows it. A spoken word with no colour of its own (Minimal, Subtitle
 * Bar and Elegant in docs of version 3, Sunset, 3D, the face-change
 * looks) keeps the text's look, so its highlight row's first swatch is
 * the text's: the text colour the user picked (`textColor`), else the
 * style's own. The text row's first swatch is always the style's own.
 */
export function styleSwatch(preset: CaptionStyle | null, row: Row, textColor?: string): StyleSwatch {
  if (!preset) return plain("#FFFFFF");
  const H = preset.highlight;
  const followsText = row === "highlight" && highlightFollowsText(preset);
  if (row === "text" || followsText) {
    if (followsText && textColor) return plain(textColor);
    const G = preset.fill.gradient;
    if (G && G.length >= 2) return { color: G[0].toUpperCase(), background: css(G, preset.fill.stops), gradient: true };
    return plain(preset.fill.color);
  }
  if (H.gradient && H.gradient.length >= 2) return { color: H.gradient[0].toUpperCase(), background: css(H.gradient, H.stops), gradient: true };
  // the colour the spoken word is marked with: the box, the bar or the word itself
  return plain(H.mode === "box" ? (H.boxColor ?? "#FFFFFF") : (H.color ?? "#FFFFFF"));
}

/**
 * Whether the style's spoken word has no colour of its own and keeps the
 * text's (its highlight row's first swatch is the text's: "Same as the
 * text").
 */
export function highlightFollowsText(preset: CaptionStyle | null): boolean {
  if (!preset) return false;
  const H = preset.highlight;
  return (H.mode === "color" || H.mode === "scale" || H.mode === "font") && !H.color && !(H.gradient && H.gradient.length >= 2);
}

/**
 * The other swatches of a row (hex, upper case): the style's set, without
 * colours too close to its own or to the outline the word keeps, under
 * the rules of the doc's version.
 */
export function setSwatches(presetId: PresetId, row: Row, own: StyleSwatch, docVersion?: number): string[] {
  const set = (docRules(docVersion) >= 3 ? SETS_V3 : SETS)[presetId]?.[row] ?? LIGHT_SET;
  const style = getPreset(presetId, docVersion);
  const outline = row === "highlight" && style?.highlight.strokeFollows ? undefined : style?.stroke?.color;
  return set
    .map((c) => c.toUpperCase())
    .filter((c) => own.gradient || distance(c, own.color) >= SAME)
    .filter((c) => !outline || distance(c, outline) >= SAME)
    .slice(0, SWATCHES - 1);
}
