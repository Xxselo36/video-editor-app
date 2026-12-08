/**
 * The caption presets' ids, order and picker sections — without their
 * looks (presets.ts), so the landing's first load can name and order
 * presets without carrying every style's definition.
 */
import type { PresetId } from "./types";

export const DEFAULT_PRESET: PresetId = "power";

/**
 * Every preset the product offers. The twelve shipped first, in their
 * original order (the landing's `.find` picks and the Hindi → Karaoke
 * recommendation depend on it); the catalogue v2 additions are appended.
 * The Style panel shows them by PRESET_GROUPS, not in this order.
 */
export const LAUNCH_PRESETS = [
  "power",
  "mega",
  "clipper",
  "karaoke",
  "boxed",
  "punch",
  "reveal",
  "neon",
  "gradient",
  "elegant",
  "subtitle",
  "minimal",
  // catalogue v2, wave 1
  "edge",
  "extrude",
  "marker",
  "underline",
  "metal",
  "glitch",
  // catalogue v2, wave 2 (picker order)
  "headline",
  "sticker",
  "banner",
  "comic",
  "pills",
  "scribble",
  "card",
  "chat",
  "news",
  "cinema",
  // catalogue v2, wave 3a (picker order)
  "lightbold",
  "serifmix",
  "magazine",
  "script",
  "notes",
  "retro",
  "typewriter",
  "pixel",
  "terminal",
] as const satisfies readonly PresetId[];

export const PRESET_IDS: readonly PresetId[] = [...LAUNCH_PRESETS, "none"];

/**
 * The twelve presets every doc and export since UT5 knows: the UX7
 * placeholder Style panel (v1 docs, before the doc loads) offers only these,
 * since a v1 export cannot draw the catalogue's looks.
 */
export const SHIPPED_PRESETS = LAUNCH_PRESETS.slice(0, 12) as readonly PresetId[];

/**
 * Live by default: every launch preset (each is in the parity suite,
 * __tests__/parity.test.ts). CLEO_CAPTION_PRESETS_LIVE narrows it on the
 * server; the editor gets the server's list with the doc.
 */
export const DEFAULT_LIVE_PRESETS: string = LAUNCH_PRESETS.join(",");

/** The picker's sections: what a caption is for (catalogue v2 §9). */
export type PresetGroup = "hook" | "sync" | "read" | "style" | "fx";

/** The sections in picker order, each with its presets in picker order. */
export const PRESET_GROUPS: readonly { id: PresetGroup; presets: readonly PresetId[] }[] = [
  { id: "hook", presets: ["power", "mega", "clipper", "punch", "edge", "headline", "extrude", "sticker", "banner", "comic"] },
  { id: "sync", presets: ["karaoke", "reveal", "boxed", "pills", "marker", "underline", "scribble", "lightbold"] },
  { id: "read", presets: ["subtitle", "minimal", "card", "chat", "news", "cinema"] },
  { id: "style", presets: ["elegant", "serifmix", "magazine", "script", "notes", "retro", "typewriter"] },
  { id: "fx", presets: ["neon", "gradient", "metal", "glitch", "pixel", "terminal"] },
];

/** Every launch preset in picker order (the sections one after the other). */
export const PICKER_ORDER: readonly PresetId[] = PRESET_GROUPS.flatMap((g) => g.presets);

export function isPresetId(id: unknown): id is PresetId {
  return typeof id === "string" && (PRESET_IDS as readonly string[]).includes(id);
}
