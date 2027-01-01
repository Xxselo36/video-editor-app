/**
 * The launch caption styles (UT2; PLAN 3.5, owner decisions 2026-09-30).
 *
 * The twelve shipped presets plus the catalogue v2 additions (wave 1:
 * Color Edge, 3D, Marker, Underline, Metal, Glitch; wave 2: Headline,
 * Sticker, Banner, Comic, Word Pills, Scribble, Follow Along, Chat, News
 * Bar, Cinema; wave 3a: Light & Bold, Serif Mix, Magazine, Script, Notes,
 * Retro, Typewriter, 8-Bit, Terminal) and "none". Default
 * for new users: power. The shipped values come from the audited lab
 * presets (G1 gallery); the new ones from the approved catalogue v2. Sizes are × the frame's short
 * side; stroke, shadow, glow and boxes are × the font size; y is the centre
 * of the text block (0 top, 1 bottom) for portrait frames.
 *
 * Display names are i18n keys (`captions.preset.<id>.name` / `.desc`);
 * presetNames.ts holds interim German/English names until UT5 wires i18n.
 *
 * `status` comes from the live list (CLEO_CAPTION_PRESETS_LIVE, served by
 * GET /config after UX5): only live presets are offered in the Style panel
 * and accepted by the v2 render; the rest are "preview" (test page only).
 */
import { DEFAULT_LIVE_PRESETS, DEFAULT_PRESET, LEGACY_DOC_VERSION, PRESET_IDS, SHIPPED_PRESETS, docRules, isPresetId } from "./presetIds";
import { SUPPORT, fontFallbacks } from "./scripts";
import type { AnimationKind, AnimationOverride, CaptionAdjust, CaptionStyle, PresetId, ShadowLayer, StyleOverrides } from "./types";

export {
  DEFAULT_LIVE_PRESETS,
  DEFAULT_PRESET,
  DOC_VERSION,
  LEGACY_DOC_VERSION,
  docRules,
  LAUNCH_PRESETS,
  PICKER_ORDER,
  PRESET_GROUPS,
  PRESET_IDS,
  SHIPPED_PRESETS,
  isPresetId,
  type PresetGroup,
} from "./presetIds";

type PresetDef = Omit<CaptionStyle, "presetId">;

const layout = (o: Partial<CaptionStyle["layout"]> = {}): CaptionStyle["layout"] => ({
  x: 0.5,
  y: 0.68,
  maxWidth: 0.8,
  wordsPerLine: 3,
  maxLines: 2,
  wordSpacing: 1,
  maxGapSec: 0.6,
  ...o,
});
const anim = (o: Partial<CaptionStyle["animation"]>): CaptionStyle["animation"] => ({
  pageIn: "none",
  pageInSec: 0.12,
  wordIn: "none",
  wordInSec: 0.12,
  ...o,
});
const HOLD = { holdSec: 0.35 };

const hex2 = (n: number) => Math.round(n).toString(16).padStart(2, "0").toUpperCase();
/**
 * A 3D block: `n` hard layers from the farthest (dx, dy, colour `from`)
 * to the nearest (dx/n, dy/n, colour `to`), drawn in that order so the
 * nearest lies on top.
 */
export function extrusion(n: number, dx: number, dy: number, from: string, to: string): ShadowLayer[] {
  const a = [1, 3, 5].map((i) => parseInt(from.slice(i, i + 2), 16));
  const b = [1, 3, 5].map((i) => parseInt(to.slice(i, i + 2), 16));
  return Array.from({ length: n }, (_, i) => {
    const f = n > 1 ? i / (n - 1) : 1;
    const k = (n - i) / n;
    return {
      color: `#${a.map((v, j) => hex2(v + (b[j] - v) * f)).join("")}`,
      opacity: 1,
      dx: +(dx * k).toFixed(6),
      dy: +(dy * k).toFixed(6),
    };
  });
}

const PRESETS: Record<Exclude<PresetId, "none">, PresetDef> = {
  // Bold upper case, thick black outline, the spoken word yellow, numbers green.
  // Size as in the approved DF mock (owner, UT5): 7.2 % of a 9:16 frame's
  // height = 0.128 × its width; lines up to 84 % of the width.
  power: {
    font: { id: "montserrat-900", size: 0.128, case: "upper", lineHeight: 1.08 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.11 },
    shadow: { color: "#000000", opacity: 0.8, dx: 0, dy: 0.05, blur: 0 },
    highlight: { mode: "color", color: "#FFE600" },
    reveal: "page",
    emphasis: { color: "#22E55B" },
    animation: anim({ pageIn: "pop", pageInSec: 0.12 }),
    layout: layout({ wordsPerLine: 3, maxLines: 2, wordSpacing: 1.25, maxWidth: 0.84 }),
    timing: HOLD,
  },
  // Loud comic capitals, slightly slanted, hard shadow; the active word jumps bigger.
  mega: {
    font: { id: "luckiest-guy-400", size: 0.105, case: "upper", lineHeight: 1.05 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.13 },
    shadow: { color: "#000000", opacity: 1, dx: 0.04, dy: 0.07, blur: 0 },
    highlight: { mode: "scale", color: "#FFE14D", scale: 1.14 },
    reveal: "page",
    emphasis: null,
    transform: { skewDeg: -6 },
    animation: anim({ pageIn: "pop", pageInSec: 0.14, wordIn: "pop", wordInSec: 0.1 }),
    layout: layout({ wordsPerLine: 2, maxLines: 2 }),
    timing: HOLD,
  },
  // The existing TikTok style, fixed: Bangers, active word neon green, one
  // line, fixed size (pages are cut by width, never shrunk).
  clipper: {
    font: { id: "bangers-400", size: 0.1, case: "upper", lineHeight: 1.05 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.1 },
    highlight: { mode: "color", color: "#39FF14" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "pop", pageInSec: 0.15 }),
    layout: layout({ wordsPerLine: 3, maxLines: 1, wordSpacing: 1.4 }),
    timing: HOLD,
  },
  // The whole line is visible; spoken words fill with yellow.
  karaoke: {
    font: { id: "poppins-800", size: 0.078, case: "none", lineHeight: 1.15 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.1 },
    shadow: { color: "#000000", opacity: 0.5, dx: 0, dy: 0.04, blur: 0.08 },
    highlight: { mode: "karaoke", color: "#FFD400" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.1 }),
    layout: layout({ wordsPerLine: 4, maxLines: 2, maxGapSec: 0.8, wordSpacing: 1.3 }),
    timing: HOLD,
  },
  // The active word sits on a rounded box in brand violet.
  boxed: {
    font: { id: "montserrat-800", size: 0.1, case: "upper", lineHeight: 1.22 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.06 },
    highlight: { mode: "box", boxColor: "#7C3AED", textColor: "#FFFFFF", radius: 0.2, padX: 0.16, padY: 0.1 },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "pop", pageInSec: 0.12 }),
    layout: layout({ wordsPerLine: 3, maxLines: 2 }),
    timing: HOLD,
  },
  // One big word after the other; numbers yellow.
  punch: {
    font: { id: "anton-400", size: 0.15, case: "upper", lineHeight: 1 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.07 },
    shadow: { color: "#000000", opacity: 0.6, dx: 0, dy: 0.04, blur: 0.12 },
    highlight: { mode: "none" },
    reveal: "page",
    emphasis: { color: "#FFE600" },
    animation: anim({ pageIn: "pop", pageInSec: 0.09 }),
    layout: layout({ y: 0.62, wordsPerLine: 1, maxLines: 1 }),
    timing: { holdSec: 0.15 },
  },
  // Words appear as they are spoken; the active word is turquoise.
  reveal: {
    font: { id: "poppins-800", size: 0.09, case: "none", lineHeight: 1.12 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.08 },
    shadow: { color: "#000000", opacity: 0.45, dx: 0, dy: 0.04, blur: 0.1 },
    highlight: { mode: "color", color: "#7CF3FF" },
    reveal: "word",
    emphasis: null,
    animation: anim({ pageIn: "none", wordIn: "pop", wordInSec: 0.11 }),
    layout: layout({ wordsPerLine: 3, maxLines: 2 }),
    timing: HOLD,
  },
  // Cyan glow; the active word pale yellow with a pop.
  neon: {
    font: { id: "rubik-800", size: 0.095, case: "upper", lineHeight: 1.1 },
    fill: { color: "#FFFFFF" },
    glow: { color: "#00E5FF", blur: 0.28, passes: 2 },
    highlight: { mode: "color", color: "#FFF36B" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.1, wordIn: "pop", wordInSec: 0.1 }),
    layout: layout({ wordsPerLine: 3, maxLines: 2 }),
    timing: HOLD,
  },
  // "Sunset": yellow-to-coral gradient in heavy capitals.
  gradient: {
    font: { id: "poppins-900", size: 0.085, case: "upper", lineHeight: 1.05 },
    fill: { color: "#FFFFFF", gradient: ["#FFD36E", "#FF5E62"] },
    stroke: { color: "#1A0B2E", width: 0.09 },
    shadow: { color: "#000000", opacity: 0.55, dx: 0, dy: 0.05, blur: 0.06 },
    highlight: { mode: "scale", scale: 1.1 },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "pop", pageInSec: 0.12 }),
    layout: layout({ wordsPerLine: 2, maxLines: 2 }),
    timing: HOLD,
  },
  // Serif italic, soft fade-in word by word, numbers in gold.
  elegant: {
    font: { id: "elegant-serif-800i", size: 0.088, case: "none", lineHeight: 1.15 },
    fill: { color: "#FFFFFF" },
    shadow: { color: "#000000", opacity: 0.6, dx: 0, dy: 0.03, blur: 0.2 },
    highlight: { mode: "none" },
    reveal: "word",
    emphasis: { color: "#E8B04A" },
    animation: anim({ pageIn: "none", wordIn: "fade", wordInSec: 0.14 }),
    layout: layout({ wordsPerLine: 4, maxLines: 2 }),
    timing: HOLD,
  },
  // Classic subtitles on a translucent black bar, 1–2 lines, normal case.
  subtitle: {
    font: { id: "inter-display-700", size: 0.056, case: "none", lineHeight: 1.3 },
    fill: { color: "#FFFFFF" },
    box: { mode: "line", color: "#000000", opacity: 0.72, radius: 0.25, padX: 0.35, padY: 0.12 },
    highlight: { mode: "none" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.08 }),
    layout: layout({ y: 0.72, wordsPerLine: 7, maxLines: 2, maxGapSec: 1 }),
    timing: { holdSec: 0.6 },
  },
  // Plain white text with a soft shadow, no effects.
  minimal: {
    font: { id: "inter-display-700", size: 0.058, case: "none", lineHeight: 1.2 },
    fill: { color: "#FFFFFF" },
    shadow: { color: "#000000", opacity: 0.75, dx: 0, dy: 0.03, blur: 0.25 },
    highlight: { mode: "none" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.1 }),
    layout: layout({ y: 0.74, wordsPerLine: 6, maxLines: 2, maxGapSec: 1 }),
    timing: { holdSec: 0.5 },
  },

  // ── catalogue v2, wave 1 ──
  // "Color Edge": tall black capitals in a cyan edge; the spoken word fills
  // with the edge's colour. One colour does both, so a picked highlight
  // colour recolours the edge too (strokeFollows).
  edge: {
    font: { id: "anton-400", size: 0.11, case: "upper", lineHeight: 1.12 },
    fill: { color: "#0D0D10" },
    stroke: { color: "#3DF5FF", width: 0.065 },
    shadow: { color: "#000000", opacity: 0.85, dx: 0, dy: 0.04, blur: 0.18 },
    highlight: { mode: "scale", scale: 1.06, color: "#3DF5FF", stroke: "#0D0D10", strokeFollows: true },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "rise", pageInSec: 0.22 }),
    layout: layout({ y: 0.66, maxWidth: 0.84, wordsPerLine: 3, maxLines: 2, wordSpacing: 1.2 }),
    timing: HOLD,
  },
  // "3D": white capitals on a deep pink block; the spoken word pops out further.
  extrude: {
    font: { id: "rubik-800", size: 0.09, case: "upper", lineHeight: 1.28 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#3A0A24", width: 0.04 },
    shadows: extrusion(20, 0.23, 0.27, "#7A0A42", "#FF4F97"),
    highlight: { mode: "scale", scale: 1.14, layerScale: 1.9 },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "pop", pageInSec: 0.14 }),
    layout: layout({ y: 0.66, maxWidth: 0.82, wordsPerLine: 2, maxLines: 2, wordSpacing: 1.25 }),
    timing: HOLD,
  },
  // "Marker": a yellow highlighter stroke runs over the spoken word, which
  // turns black on it and drops its outline. Padding + half the slant are
  // cut to 40 % of the space (draw.ts BAR_GAP_SHARE), so the band never
  // runs into the next word. Every highlight swatch is light: the black reads.
  marker: {
    font: { id: "poppins-800", size: 0.078, case: "none", lineHeight: 1.22 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.07 },
    highlight: { mode: "bar", color: "#F4FF3D", textColor: "#111111", opacity: 1, offset: -0.86, thickness: 1.12, padX: 0.05, radius: 0.02, slant: 0.18, stroke: "none" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.1, wordIn: "wipe", wordInSec: 0.18 }),
    layout: layout({ wordsPerLine: 4, maxLines: 2, wordSpacing: 1.25 }),
    timing: HOLD,
  },
  // "Underline": clean text; a thick orange line grows under the spoken word.
  underline: {
    font: { id: "montserrat-800", size: 0.074, case: "none", lineHeight: 1.42 },
    fill: { color: "#FFFFFF" },
    glow: { color: "#000000", blur: 0.3, passes: 2 },
    shadow: { color: "#000000", opacity: 0.6, dx: 0, dy: 0.03, blur: 0.18 },
    highlight: { mode: "bar", color: "#FF5A1F", edge: "#000000", offset: 0.17, thickness: 0.16, padX: 0.04, radius: 0.08 },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.1, wordIn: "wipe", wordInSec: 0.16 }),
    layout: layout({ wordsPerLine: 4, maxLines: 2 }),
    timing: HOLD,
  },
  // "Metal": polished silver capitals; the spoken word turns to gold.
  metal: {
    font: { id: "rubik-800", size: 0.1, case: "upper", lineHeight: 1.08 },
    fill: { color: "#FFFFFF", gradient: ["#FFFFFF", "#BFC8DC", "#262B47", "#DCE3F2"], stops: [0, 0.5, 0.53, 1] },
    stroke: { color: "#0B0D1E", width: 0.055 },
    shadow: { color: "#000000", opacity: 0.55, dx: 0, dy: 0.05, blur: 0.1 },
    highlight: { mode: "scale", scale: 1.08, gradient: ["#FFF7D6", "#FFD36A", "#6B3A00", "#FFE7A3"], stops: [0, 0.5, 0.53, 1] },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "pop", pageInSec: 0.12 }),
    layout: layout({ y: 0.66, wordsPerLine: 2, maxLines: 2 }),
    timing: HOLD,
  },
  // "Glitch": capitals with a wide red and cyan split, its halves a little up and down; the spoken word splits wider.
  // The soft shadow sits 0.06 em low (catalogue: 0.03): its blurred top edge
  // then stays inside the parity suite's 2 px between Chromium and the
  // render worker's Skia (0.03 put it 3 px apart on Montserrat Black).
  glitch: {
    font: { id: "montserrat-900", size: 0.1, case: "upper", lineHeight: 1.06 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#0A0A0A", width: 0.035 },
    shadows: [
      { color: "#FF1F5A", opacity: 1, dx: -0.07, dy: 0.015 },
      { color: "#00E5FF", opacity: 1, dx: 0.07, dy: -0.015 },
    ],
    shadow: { color: "#000000", opacity: 0.55, dx: 0, dy: 0.06, blur: 0.16 },
    highlight: { mode: "scale", scale: 1.08, layerScale: 1.8 },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.08 }),
    layout: layout({ wordsPerLine: 3, maxLines: 2 }),
    timing: { holdSec: 0.3 },
  },

  // ── catalogue v2, wave 2 ──
  // Every box sits on the page's real ink (boxFit "ink": accents, descenders,
  // Devanagari and CJK never poke out); the shipped box looks keep the cap band.
  // "Headline": tall black capitals on white strips, one per line, like a cut-out newspaper headline; the spoken word red.
  headline: {
    font: { id: "oswald-700", size: 0.105, case: "upper", lineHeight: 1.2 },
    fill: { color: "#0E0E12" },
    box: { mode: "line", color: "#FFFFFF", opacity: 1, radius: 0, padX: 0.16, padY: 0.07 },
    highlight: { mode: "color", color: "#E5161C" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "rise", pageInSec: 0.22 }),
    layout: layout({ y: 0.64, maxWidth: 0.82, wordsPerLine: 3, maxLines: 2 }),
    timing: { holdSec: 0.3 },
    boxFit: "ink",
  },
  // "Sticker": pink letters cut out with a white border and a hard shadow; the line bounces in.
  sticker: {
    font: { id: "baloo-2-800", size: 0.11, case: "none", lineHeight: 1.12 },
    fill: { color: "#FF3E9A" },
    stroke: { color: "#FFFFFF", width: 0.15 },
    shadows: [{ color: "#000000", opacity: 0.5, dx: 0.03, dy: 0.06 }],
    highlight: { mode: "color", color: "#2D7BFF" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "bounce", pageInSec: 0.24 }),
    layout: layout({ y: 0.66, maxWidth: 0.82, wordsPerLine: 3, maxLines: 2, wordSpacing: 1.15 }),
    timing: HOLD,
    boxFit: "ink",
  },
  // "Banner": white capitals on red labels, one per line, slanted; the spoken word yellow.
  banner: {
    font: { id: "montserrat-900", size: 0.082, case: "upper", lineHeight: 1.34 },
    fill: { color: "#FFFFFF" },
    box: { mode: "line", color: "#E5262D", opacity: 1, radius: 0.1, padX: 0.22, padY: 0.1 },
    highlight: { mode: "color", color: "#FFE600" },
    reveal: "page",
    emphasis: null,
    transform: { skewDeg: -5 },
    animation: anim({ pageIn: "pop", pageInSec: 0.12 }),
    layout: layout({ y: 0.66, maxWidth: 0.82, wordsPerLine: 3, maxLines: 2 }),
    timing: HOLD,
    boxFit: "ink",
  },
  // "Comic": black lettering in a yellow caption box with a hard shadow; the spoken word red.
  comic: {
    font: { id: "bangers-400", size: 0.095, case: "upper", lineHeight: 1.08 },
    fill: { color: "#111111" },
    box: { mode: "page", color: "#FFD60A", opacity: 1, radius: 0.04, padX: 0.32, padY: 0.2, shadow: { color: "#111111", dx: 0.1, dy: 0.12 } },
    highlight: { mode: "color", color: "#E5262D" },
    reveal: "page",
    emphasis: null,
    transform: { skewDeg: -6 },
    animation: anim({ pageIn: "pop", pageInSec: 0.12 }),
    layout: layout({ y: 0.66, maxWidth: 0.8, wordsPerLine: 3, maxLines: 2, wordSpacing: 1.2 }),
    timing: HOLD,
    boxFit: "ink",
  },
  // "Word Pills": every word on its own white pill; the spoken word's pill turns pink. A highlight
  // colour recolours the pill and its text follows (dark or white, whichever reads: resolveStyle).
  pills: {
    font: { id: "poppins-800", size: 0.07, case: "none", lineHeight: 1.5 },
    fill: { color: "#141414" },
    box: { mode: "word", color: "#FFFFFF", opacity: 1, radius: 0.5, padX: 0.2, padY: 0.08 },
    highlight: { mode: "box", boxColor: "#FF3EA5", textColor: "#FFFFFF", radius: 0.5, padX: 0.2, padY: 0.08, textFollows: true },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "pop", pageInSec: 0.12 }),
    layout: layout({ y: 0.68, maxWidth: 0.8, wordsPerLine: 3, maxLines: 2, wordSpacing: 1.9 }),
    timing: HOLD,
    boxFit: "ink",
  },
  // "Scribble": clean text with a dark halo; a red pen circles the spoken word.
  scribble: {
    font: { id: "montserrat-800", size: 0.082, case: "none", lineHeight: 1.5 },
    fill: { color: "#FFFFFF" },
    glow: { color: "#000000", blur: 0.3, passes: 2 },
    shadow: { color: "#000000", opacity: 0.6, dx: 0, dy: 0.03, blur: 0.18 },
    highlight: { mode: "circle", color: "#FF453A", thickness: 0.1, padX: 0.18, padY: 0.24, rotate: -5 },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.1, wordIn: "wipe", wordInSec: 0.24 }),
    layout: layout({ y: 0.68, maxWidth: 0.8, wordsPerLine: 3, maxLines: 2, wordSpacing: 1.5 }),
    timing: { holdSec: 0.4 },
    boxFit: "ink",
  },
  // "Follow Along": dark text on a white card; words still to come wait in grey, the spoken one violet.
  card: {
    font: { id: "native-sans-700", size: 0.062, case: "none", lineHeight: 1.26 },
    fill: { color: "#16141C" },
    box: { mode: "page", color: "#FFFFFF", opacity: 0.96, radius: 0.32, padX: 0.42, padY: 0.26 },
    highlight: { mode: "color", color: "#6D28D9" },
    upcoming: { opacity: 0.38 },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.12 }),
    layout: layout({ y: 0.72, maxWidth: 0.82, wordsPerLine: 5, maxLines: 2, maxGapSec: 0.9 }),
    timing: { holdSec: 0.5 },
    boxFit: "ink",
  },
  // "Chat": the words in a blue message bubble with a tail that springs in; the spoken word yellow.
  chat: {
    font: { id: "native-sans-700", size: 0.064, case: "none", lineHeight: 1.24 },
    fill: { color: "#FFFFFF" },
    box: { mode: "page", color: "#1F7AFF", opacity: 1, radius: 0.6, padX: 0.5, padY: 0.3, tail: "left" },
    highlight: { mode: "color", color: "#FFE34D" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "bounce", pageInSec: 0.24 }),
    layout: layout({ y: 0.7, maxWidth: 0.78, wordsPerLine: 4, maxLines: 2 }),
    timing: { holdSec: 0.45 },
    boxFit: "ink",
  },
  // "News Bar": condensed capitals on a full-width navy band with a red top line; numbers yellow.
  news: {
    font: { id: "oswald-700", size: 0.07, case: "upper", lineHeight: 1.22 },
    fill: { color: "#FFFFFF" },
    box: { mode: "band", color: "#0B1A4A", opacity: 0.95, radius: 0, padX: 0, padY: 0.32, accent: { color: "#E5262D", height: 0.12 } },
    highlight: { mode: "color", color: "#FFD400" },
    reveal: "page",
    emphasis: { color: "#FFD400" },
    animation: anim({ pageIn: "fade", pageInSec: 0.12 }),
    layout: layout({ y: 0.8, maxWidth: 0.88, wordsPerLine: 5, maxLines: 2, maxGapSec: 0.8 }),
    timing: { holdSec: 0.45 },
    boxFit: "ink",
  },
  // "Cinema": a light serif in pale yellow on a black letterbox band; no spoken-word marking.
  cinema: {
    font: { id: "instrument-serif-400", size: 0.064, case: "none", lineHeight: 1.22 },
    fill: { color: "#FFE680" },
    box: { mode: "band", color: "#000000", opacity: 0.88, radius: 0, padX: 0, padY: 0.42 },
    highlight: { mode: "none" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.2 }),
    layout: layout({ y: 0.82, maxWidth: 0.86, wordsPerLine: 7, maxLines: 2, maxGapSec: 1 }),
    timing: { holdSec: 0.6 },
    boxFit: "ink",
  },

  // ── catalogue v2, wave 3a ──
  // Every look sits on the page's real ink (boxFit "ink"). Two of them lower
  // the text (font.case "lower"); three draw the spoken word in another face
  // (highlight "font": every word's slot keeps room for it, layout.ts).
  // "Light & Bold": thin lowercase with a soft halo; the spoken word turns bold.
  lightbold: {
    font: { id: "montserrat-300", size: 0.074, case: "lower", lineHeight: 1.18 },
    fill: { color: "#FFFFFF" },
    glow: { color: "#000000", blur: 0.32, passes: 2 },
    shadow: { color: "#000000", opacity: 0.6, dx: 0, dy: 0.02, blur: 0.22 },
    highlight: { mode: "font", fontId: "montserrat-800", keep: 0.95 },
    reveal: "page",
    emphasis: null,
    animation: anim({}),
    layout: layout({ y: 0.7, maxWidth: 0.8, wordsPerLine: 4, maxLines: 2 }),
    timing: { holdSec: 0.4 },
    boxFit: "ink",
  },
  // "Serif Mix": a thin italic serif with a soft halo; the spoken word steps out in a bold condensed sans.
  serifmix: {
    font: { id: "instrument-serif-400i", size: 0.1, case: "none", lineHeight: 1.1 },
    fill: { color: "#FFFFFF" },
    glow: { color: "#000000", blur: 0.32, passes: 2 },
    shadow: { color: "#000000", opacity: 0.65, dx: 0, dy: 0.03, blur: 0.2 },
    highlight: { mode: "font", fontId: "oswald-700" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.14 }),
    layout: layout({ y: 0.68, maxWidth: 0.8, wordsPerLine: 4, maxLines: 2, wordSpacing: 1.3 }),
    timing: { holdSec: 0.4 },
    boxFit: "ink",
  },
  // "Magazine": white capitals on black bars like a cover line; the spoken word in the bold italic serif.
  magazine: {
    font: { id: "montserrat-800", size: 0.08, case: "upper", lineHeight: 1.46 },
    fill: { color: "#FFFFFF" },
    box: { mode: "line", color: "#000000", opacity: 1, radius: 0, padX: 0.32, padY: 0.2 },
    highlight: { mode: "font", fontId: "elegant-serif-800i" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.12 }),
    layout: layout({ y: 0.68, maxWidth: 0.8, wordsPerLine: 3, maxLines: 2 }),
    timing: HOLD,
    boxFit: "ink",
  },
  // "Script": flowing brush lettering with a dark halo; the spoken word soft pink.
  script: {
    font: { id: "pacifico-400", size: 0.085, case: "none", lineHeight: 1.3 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#2A0F1F", width: 0.03 },
    shadow: { color: "#000000", opacity: 0.6, dx: 0, dy: 0.03, blur: 0.18 },
    glow: { color: "#000000", blur: 0.32, passes: 2 },
    highlight: { mode: "color", color: "#FFB3D1" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.16 }),
    layout: layout({ y: 0.68, maxWidth: 0.8, wordsPerLine: 4, maxLines: 2 }),
    timing: { holdSec: 0.4 },
    boxFit: "ink",
  },
  // "Notes": lowercase handwriting like a note to yourself; the spoken word yellow.
  notes: {
    font: { id: "gloria-hallelujah-400", size: 0.08, case: "lower", lineHeight: 1.32 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#1A1A1A", width: 0.035 },
    shadow: { color: "#000000", opacity: 0.45, dx: 0, dy: 0.03, blur: 0.12 },
    glow: { color: "#000000", blur: 0.3, passes: 2 },
    highlight: { mode: "color", color: "#FFE14D" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "fade", pageInSec: 0.12 }),
    layout: layout({ y: 0.68, maxWidth: 0.8, wordsPerLine: 4, maxLines: 2 }),
    timing: { holdSec: 0.4 },
    boxFit: "ink",
  },
  // "Retro": cream seventies poster letters with brown and orange drop shadows; the spoken word teal.
  retro: {
    font: { id: "fraunces-900s", size: 0.105, case: "none", lineHeight: 1.12 },
    fill: { color: "#FFF1D6" },
    stroke: { color: "#4A1409", width: 0.035 },
    shadows: [
      { color: "#7A2414", opacity: 1, dx: 0.075, dy: 0.075 },
      { color: "#F08A2C", opacity: 1, dx: 0.04, dy: 0.04 },
    ],
    highlight: { mode: "color", color: "#3CCFBE" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "rise", pageInSec: 0.2 }),
    layout: layout({ y: 0.66, maxWidth: 0.8, wordsPerLine: 3, maxLines: 2 }),
    timing: HOLD,
    boxFit: "ink",
  },
  // "Typewriter": dark typewriter letters on cream paper strips; each word is typed in as it is spoken.
  typewriter: {
    font: { id: "courier-prime-700", size: 0.068, case: "none", lineHeight: 1.36 },
    fill: { color: "#161412" },
    box: { mode: "line", color: "#F4EFE3", opacity: 1, radius: 0.02, padX: 0.24, padY: 0.12 },
    highlight: { mode: "none" },
    reveal: "word",
    emphasis: null,
    animation: anim({ wordIn: "wipe", wordInSec: 0.22 }),
    layout: layout({ y: 0.7, maxWidth: 0.8, wordsPerLine: 4, maxLines: 2 }),
    timing: { holdSec: 0.45 },
    boxFit: "ink",
  },
  // "8-Bit": chunky pixel capitals with a hard black shadow; the spoken word cyan.
  pixel: {
    font: { id: "jersey-10-400", size: 0.17, case: "upper", lineHeight: 0.95 },
    fill: { color: "#FFFFFF" },
    stroke: { color: "#000000", width: 0.06 },
    shadows: [{ color: "#000000", opacity: 1, dx: 0.06, dy: 0.06 }],
    highlight: { mode: "color", color: "#3DF5FF" },
    reveal: "page",
    emphasis: null,
    animation: anim({ pageIn: "pop", pageInSec: 0.1 }),
    layout: layout({ y: 0.64, maxWidth: 0.8, wordsPerLine: 3, maxLines: 2, wordSpacing: 1.1 }),
    timing: { holdSec: 0.3 },
    boxFit: "ink",
  },
  // "Terminal": green screen letters on black strips, typed in as spoken; the spoken word selected
  // (a green chip with dark text). No textFollows: every highlight swatch it offers is light.
  terminal: {
    font: { id: "vt323-400", size: 0.105, case: "none", lineHeight: 1.12 },
    fill: { color: "#3BFF6E" },
    box: { mode: "line", color: "#050A06", opacity: 0.9, radius: 0, padX: 0.3, padY: 0.1 },
    highlight: { mode: "box", boxColor: "#3BFF6E", textColor: "#050A06", radius: 0, padX: 0.06, padY: 0.04 },
    reveal: "word",
    emphasis: null,
    animation: anim({ wordIn: "wipe", wordInSec: 0.2 }),
    layout: layout({ y: 0.7, maxWidth: 0.8, wordsPerLine: 4, maxLines: 2 }),
    timing: { holdSec: 0.4 },
    boxFit: "ink",
  },
};

/**
 * What docs of version 3 change in the twelve shipped presets (catalogue
 * v2 §4): a highlight row, boxes on the real ink, and since January 2027
 * looks of their own for the six that sat too close to another one (most
 * were white with a black outline and one coloured word). Docs of version
 * 2 keep the presets above exactly, with any stored override (a highlight
 * colour on Minimal stays ignored there). New presets look the same in
 * every doc. Each rule edits a fresh copy.
 */
const V3_RULES: Partial<Record<PresetId, (s: CaptionStyle) => void>> = {
  // yellow to orange in a violet outline; the spoken word jumps out in white
  mega: (s) => {
    s.fill = { color: "#FFD21F", gradient: ["#FFF36B", "#FF8A00"] };
    s.stroke = { color: "#4A0E8F", width: 0.13 };
    s.shadow = { color: "#1E0340", opacity: 1, dx: 0.04, dy: 0.09, blur: 0 };
    s.highlight.color = "#FFFFFF";
  },
  // the sing-along screen: a royal blue outline, the words filling with yellow
  karaoke: (s) => {
    s.stroke = { color: "#1D3BFF", width: 0.11 };
    s.shadow = { color: "#0A1250", opacity: 0.9, dx: 0, dy: 0.05, blur: 0.02 };
    s.highlight.color = "#FFE14A";
  },
  // dark letters on turquoise strips that grow with every spoken word: the
  // newest word is the spoken one, so it needs no colour until one is picked
  reveal: (s) => {
    delete s.stroke;
    delete s.shadow;
    s.font.size = 0.08;
    s.font.lineHeight = 1.42;
    s.fill = { color: "#07222A" };
    s.box = { mode: "line", color: "#5FF0E6", opacity: 1, radius: 0.22, padX: 0.26, padY: 0.08 };
    s.boxFit = "ink";
    s.highlight = { mode: "color" };
  },
  // a pink sign: pale letters in a thin pink tube (it holds them on a white
  // wall too), a deep pink glow; the spoken word cyan
  neon: (s) => {
    s.fill = { color: "#FFE6FB" };
    s.stroke = { color: "#C4149C", width: 0.03 };
    s.glow = { color: "#FF2BD6", blur: 0.34, passes: 3 };
    s.highlight.color = "#7CF7FF";
  },
  // the whole evening sky: yellow through pink to violet, a little larger
  gradient: (s) => {
    s.font.size = 0.095;
    s.fill = { color: "#FF6A8A", gradient: ["#FFD94A", "#FF5C7A", "#C45CFF"], stops: [0.05, 0.5, 0.95] };
  },
  // the highlight row: a colour for the spoken word once the user picks one
  // (without one the spoken word looks like the others, as in version 2)
  minimal: (s) => {
    s.highlight = { mode: "color" };
  },
  // … Elegant in a soft gold, with a dark halo that holds it on bright video
  elegant: (s) => {
    s.fill = { color: "#F6DFA8", gradient: ["#FFFAEC", "#F0C67E"] };
    s.glow = { color: "#000000", blur: 0.3, passes: 1 };
    s.highlight = { mode: "color" };
  },
  // the same, and its bar sized from the page's real ink
  subtitle: (s) => {
    s.highlight = { mode: "color" };
    s.boxFit = "ink";
  },
  // the chip's text follows the chip colour (near-black without an outline
  // on light chips) and the chip encloses the word's real ink
  boxed: (s) => {
    s.highlight.textFollows = true;
    s.boxFit = "ink";
  },
};

/**
 * The preset's own style (no overrides, portrait position) under the
 * rules of a doc of version `docVersion` (default: version 2).
 */
export function getPreset(id: PresetId, docVersion: number = LEGACY_DOC_VERSION): CaptionStyle | null {
  if (id === "none") return null;
  const def = PRESETS[id];
  const s = structuredCloneStyle({ presetId: id, ...def });
  if (docRules(docVersion) >= 3) {
    V3_RULES[id]?.(s);
    // One Word and Color Edge: Cyrillic in Oswald (script-support.json "v3")
    if (SUPPORT.v3.fallbacks[s.font.id]) s.font.fallbacks = fontFallbacks(s.font.id, docVersion);
  }
  return s;
}

function structuredCloneStyle(s: CaptionStyle): CaptionStyle {
  return JSON.parse(JSON.stringify(s)) as CaptionStyle;
}

export type PresetStatus = "live" | "preview";

/** "clipper,power" → ["clipper", "power"]; "all" / "*" → every launch preset. */
export function parseLiveList(value: string | null | undefined): PresetId[] {
  const raw = (value ?? DEFAULT_LIVE_PRESETS).trim();
  if (raw === "all" || raw === "*") return [...PRESET_IDS];
  const ids = raw
    .split(/[\s,]+/)
    .map((s) => s.trim().toLowerCase())
    .filter(isPresetId);
  return ids.includes("none") ? ids : [...ids, "none"];
}

export function presetStatus(id: PresetId, live: readonly string[]): PresetStatus {
  return id === "none" || live.includes(id) ? "live" : "preview";
}

export type PresetInfo = {
  id: PresetId;
  status: PresetStatus;
  nameKey: `captions.preset.${PresetId}.name`;
  descKey: `captions.preset.${PresetId}.desc`;
  /** Does "highlight colour" change anything for this preset? */
  hasHighlight: boolean;
  /** Does the preset colour numbers? */
  hasEmphasis: boolean;
};

/**
 * Every preset with its status and what Customize can change on it, under
 * the rules of a doc of version `docVersion` (default: version 2; the
 * highlight row of Minimal, Subtitle Bar and Elegant exists from 3 on).
 */
export function listPresets(
  live: readonly string[] = parseLiveList(undefined),
  docVersion: number = LEGACY_DOC_VERSION,
): PresetInfo[] {
  return PRESET_IDS.map((id) => {
    const s = getPreset(id, docVersion);
    return {
      id,
      status: presetStatus(id, live),
      nameKey: `captions.preset.${id}.name` as const,
      descKey: `captions.preset.${id}.desc` as const,
      hasHighlight: !!s && s.highlight.mode !== "none",
      hasEmphasis: !!s && s.emphasis !== null,
    };
  });
}

/** Frame shape → default block centre y (review: 9:16 → 0.68, 16:9 → 0.85). */
export function defaultY(presetY: number, W: number, H: number): number {
  const r = W / H;
  if (r >= 1.25) return 0.85;
  if (r > 0.8) return 0.8;
  return presetY;
}

const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** Per-caption adjustments, clamped like the style's own y / sizeScale; null when there are none. */
export function captionAdjusts(value: unknown): Record<string, CaptionAdjust> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const out: Record<string, CaptionAdjust> = {};
  let n = 0;
  for (const [id, raw] of Object.entries(value as Record<string, unknown>)) {
    if (!raw || typeof raw !== "object") continue;
    const a = raw as Record<string, unknown>;
    const adj: CaptionAdjust = {};
    if (finite(a.y)) adj.y = clamp(a.y, 0.05, 0.95);
    if (finite(a.sizeScale)) adj.sizeScale = clamp(a.sizeScale, 0.6, 1.6);
    if (adj.y === undefined && adj.sizeScale === undefined) continue;
    out[id] = adj;
    n++;
  }
  return n ? out : null;
}
const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;

/** WCAG relative luminance of a #rgb / #rrggbb colour. */
export function luminance(hex: string): number {
  const h = hex.replace("#", "");
  const full = h.length === 3 ? h.split("").map((c) => c + c).join("") : h.slice(0, 6);
  const ch = [0, 2, 4]
    .map((i) => parseInt(full.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)));
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

/** WCAG contrast of two colours, 1 to 21. */
export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a) + 0.05, luminance(b) + 0.05];
  return Math.max(x, y) / Math.min(x, y);
}

/** Does near-black text (#111111) read better than white on a chip of this colour? */
export function onChipDark(chip: string): boolean {
  return contrast("#111111", chip) > contrast("#FFFFFF", chip);
}

/** What letters need against a surface of the style's own (WCAG, large text), … */
const ON_SURFACE = 3;
/** … and against their outline or halo, which draws their shapes. */
const IN_OUTLINE = 1.85;

/**
 * The picked colours a style can take (`style`: the preset, under the
 * same version's rules). They were picked for the style the video had
 * then and stay with the video when it gets another one; where they can't
 * be read (yellow letters on a white card, black ones in a black outline)
 * the style keeps its own. Every colour its own rows offer is taken
 * (captions-ui/swatches.ts). A doc before version 3 draws the first
 * twelve styles as they were shipped, with any colour.
 */
export function heldColors(
  style: CaptionStyle,
  o: StyleOverrides,
  docVersion: number = LEGACY_DOC_VERSION,
): Pick<StyleOverrides, "textColor" | "highlightColor"> {
  const H = style.highlight;
  const picked = (c: string | undefined) => (c && HEX.test(c) ? c : undefined);
  const any = docRules(docVersion) < 3 && (SHIPPED_PRESETS as readonly string[]).includes(style.presetId);
  const reads = (c: string, outline: string | undefined) => {
    if (style.box) return contrast(c, style.box.color) >= ON_SURFACE;
    const around = outline ?? style.glow?.color ?? style.shadow?.color;
    return !around || contrast(c, around) >= IN_OUTLINE;
  };
  const spoken = (c: string) => {
    if (H.mode === "circle") return true;
    // a box or bar lies under the spoken word: under letters with a colour
    // of their own and no outline it has to let them be read
    if (H.mode === "box" || H.mode === "bar") {
      const bare = H.stroke === "none" || !style.stroke;
      return H.textFollows || !H.textColor || !bare || contrast(c, H.textColor) >= ON_SURFACE;
    }
    return reads(c, H.stroke && H.stroke !== "none" ? H.stroke : style.stroke?.color);
  };
  const text = picked(o.textColor);
  const highlight = picked(o.highlightColor);
  return {
    ...(text && (any || reads(text, style.stroke?.color)) ? { textColor: text } : {}),
    ...(highlight && (any || spoken(highlight)) ? { highlightColor: highlight } : {}),
  };
}

/** Customize's animation row for a style whose page comes in at once: how the page comes in. */
export const PAGE_ANIMATIONS = ["none", "pop", "fade", "rise", "bounce", "stomp"] as const satisfies readonly AnimationOverride[];
/** … and for a word-by-word style: how each word comes in ("typing" types it on). */
export const WORD_ANIMATIONS = ["none", "pop", "fade", "typing"] as const satisfies readonly AnimationOverride[];
/** Seconds a page entrance takes when the style has another one (Sticker and Chat bounce in 0.24 s, Retro rises in 0.2 s). */
const ENTRANCE_SEC: Partial<Record<AnimationKind, number>> = { rise: 0.22, bounce: 0.24, stomp: 0.18 };
/** The slowest a word is typed on (Typewriter 0.22 s, Terminal 0.2 s); faster words are slowed to this. */
const TYPING_SEC = 0.2;

/**
 * The animation choice that applies to a style (null: the style's own
 * animation). A choice the style's row does not offer (a stored override
 * that outlived a style change) maps to the nearest one it does: a page
 * entrance on a word-by-word style pops each word in, typing on a style
 * whose page comes in at once fades the page in.
 */
export function animationChoice(value: unknown, wordByWord: boolean): AnimationOverride | null {
  if (typeof value !== "string") return null;
  const offered: readonly string[] = wordByWord ? WORD_ANIMATIONS : PAGE_ANIMATIONS;
  if (offered.includes(value)) return value as AnimationOverride;
  if (wordByWord) return value === "rise" || value === "bounce" || value === "stomp" ? "pop" : null;
  return value === "typing" ? "fade" : null;
}

/** A style's own animation as the choice that gives it (Customize shows it pressed; picking it clears the override). */
export function ownAnimation(style: CaptionStyle): AnimationOverride {
  const a = style.animation;
  if (style.reveal === "word") {
    if (a.wordIn === "wipe") return "typing";
    return a.wordIn === "none" || a.wordIn === "pop" || a.wordIn === "fade" ? a.wordIn : "pop";
  }
  return (PAGE_ANIMATIONS as readonly string[]).includes(a.pageIn) ? (a.pageIn as AnimationOverride) : "fade";
}

/**
 * The style to draw: preset + per-video overrides, for a frame of W×H,
 * under the rules of the doc's version (`opts.docVersion`, the EditDoc's
 * `v`; default 2, the rules every doc before version 3 keeps: callers
 * pass the doc's `v`, or DOC_VERSION where no doc exists yet).
 * Returns null for "none". Unknown preset ids fall back to the default.
 * (offsetMs is a timing override: see timeline.ts `mapToOutput`.)
 */
export function resolveStyle(
  presetId: string,
  overrides: StyleOverrides = {},
  frame: { W: number; H: number } = { W: 1080, H: 1920 },
  opts: { docVersion?: number } = {},
): CaptionStyle | null {
  const id: PresetId = isPresetId(presetId) ? presetId : DEFAULT_PRESET;
  const s = getPreset(id, opts.docVersion ?? LEGACY_DOC_VERSION);
  if (!s) return null;
  const o = overrides ?? {};
  s.layout.y = typeof o.y === "number" && Number.isFinite(o.y) ? clamp(o.y, 0.05, 0.95) : defaultY(s.layout.y, frame.W, frame.H);
  if (typeof o.sizeScale === "number" && Number.isFinite(o.sizeScale)) {
    s.sizeScale = clamp(o.sizeScale, 0.6, 1.6);
    s.font.size *= s.sizeScale;
  }
  const captions = captionAdjusts(o.captions);
  if (captions) s.captions = captions;
  if (o.wordsPerPage === 1 || o.wordsPerPage === 2 || o.wordsPerPage === 3) {
    s.layout.maxWords = o.wordsPerPage;
    if (o.wordsPerPage === 1) {
      s.layout.wordsPerLine = 1;
      s.layout.maxLines = 1;
    }
  }
  if (o.case === "none" || o.case === "upper" || o.case === "lower") s.font.case = o.case;
  const { textColor, highlightColor } = heldColors(s, o, opts.docVersion);
  // a text colour replaces the fill's gradient (Sunset, Metal)
  if (textColor) s.fill = { color: textColor };
  if (highlightColor) {
    const h = s.highlight;
    if (h.mode === "box") {
      h.boxColor = highlightColor;
      if (h.textFollows) {
        // the chip's text follows the chip (Word Pills): near-black without an outline, or white
        const dark = onChipDark(highlightColor);
        h.textColor = dark ? "#111111" : "#FFFFFF";
        if (dark) h.stroke = "none";
      }
    } else if (h.mode !== "none") {
      // the spoken word's colour, or the bar's; it replaces the spoken word's gradient (Metal's gold)
      h.color = highlightColor;
      delete h.gradient;
      delete h.stops;
      // one colour for the spoken word and the edge around the others (Color Edge)
      if (h.strokeFollows && s.stroke) s.stroke.color = highlightColor;
    }
  }
  const choice = animationChoice(o.animation, s.reveal === "word");
  if (choice) {
    const a = s.animation;
    if (s.reveal === "word") {
      // words appear one by one: the choice is how each word comes in;
      // "typing" types it on (the word-in wipe) at the pace of Typewriter
      a.pageIn = "none";
      if (choice === "typing") {
        a.wordIn = "wipe";
        a.wordInSec = Math.max(a.wordInSec, TYPING_SEC);
      } else a.wordIn = choice as AnimationKind;
    } else {
      // the page comes in; an active-word pop stays only with "pop", a
      // bar's or ring's wipe (Marker, Underline, Scribble) with any entrance but "none"
      const k = choice as AnimationKind;
      a.wordIn = a.wordIn === "pop" && k === "pop" ? "pop" : a.wordIn === "wipe" && k !== "none" ? "wipe" : "none";
      a.pageInSec =
        k === "pop" ? Math.max(a.pageInSec, 0.12) : k === "none" || k === "fade" ? 0.1 : a.pageIn === k ? a.pageInSec : ENTRANCE_SEC[k] ?? 0.1;
      a.pageIn = k;
    }
  }
  return s;
}
