/**
 * Writing systems: language → script, character → script, and which
 * preset can caption which script (review C6, C7).
 *
 * The support table is script-support.json: read here and by
 * backend/doc.py, and checked against the fonts' real coverage by
 * scripts/font-coverage.py. What stands in it:
 *
 *   languages  every language a video can be in (backend/whisper_groq.py
 *              SPOKEN_LANGUAGES) with its script; one that is missing
 *              counts as latin. "wide": Latin, Cyrillic or Greek with
 *              letters no style's font has; the whole caption is drawn in
 *              lastFont, by the styles that keep their look in a plain
 *              sans (their cjk column). By language on purpose, not by text:
 *              else one corrected word would change a whole video's look.
 *              "rtl", "none": no captions (right-to-left scripts, and
 *              scripts no font of ours has).
 *   presets    per script native (the preset's own font), fallback (one of
 *              the same weight keeps the look) or unavailable (tile
 *              greyed, never picked for that script). gaps: languages of a
 *              supported script the font lacks letters for, greyed too
 *              (Vietnamese letters come from a font's own "vietnamese"
 *              subset, which only fonts with every one of them have).
 *              highlightFont: the face of the spoken word (highlight
 *              "font"); a level holds for both faces. Catalan ŀ is not a
 *              gap (font-coverage.py NOT_GAPS).
 *   lastResort per script, for a character the font and its fallback lack.
 *   lastFont   behind every font, for a letter or a sign (₂ ≥ √) none of
 *              them has; loaded only for a text that needs it (fonts.ts).
 */
import { docRules } from "./presetIds";
import supportJson from "./script-support.json";
import type { Script } from "./types";

export type SupportLevel = "native" | "fallback" | "unavailable";
export type FontScript = "latin" | "cyrillic" | "devanagari";
/** Per script the face that draws it where a font has none of its own. */
export type FontFallbacks = Partial<Record<FontScript, string>>;
type Level4 = Partial<Record<"latin" | "cyrillic" | "devanagari" | "cjk", SupportLevel>>;

type SupportJson = {
  languages: Record<string, Script>;
  cjk: Record<string, string>;
  fallbacks: Record<string, FontFallbacks>;
  /** Docs of version 3 and later: fallbacks and levels that replace the ones above. */
  v3: { fallbacks: Record<string, FontFallbacks>; presets: Record<string, Level4> };
  lastResort: Record<FontScript, string>;
  /** The font behind every chain (fonts.ts): what no other one has. */
  lastFont: string;
  presets: Record<
    string,
    {
      font: string;
      /** The face the spoken word is drawn in (highlight "font"); every level holds for both faces. */
      highlightFont?: string;
      /** Languages of a supported script whose letters the font lacks (greyed). */
      gaps?: string[];
    } & Record<
      "latin" | "cyrillic" | "devanagari" | "cjk",
      SupportLevel
    >
  >;
};

export const SUPPORT = supportJson as unknown as SupportJson;

/** The scripts fonts are subset for, in face order. */
export const FONT_SCRIPTS: readonly FontScript[] = ["latin", "cyrillic", "devanagari"];

/** "pt-BR" → "pt", "zh-Hant" → "zh", "" → "en". */
export function normLang(lang?: string | null): string {
  const base = (lang || "en").trim().toLowerCase().split(/[-_]/)[0];
  return base || "en";
}

/** Script of a transcript language; unknown languages are treated as Latin. */
export function scriptOfLang(lang?: string | null): Script {
  return SUPPORT.languages[normLang(lang)] ?? "latin";
}

/** Can a transcript in `lang` have captions? (Not in a right-to-left script, nor in one no font of ours has.) */
export function hasCaptions(lang?: string | null): boolean {
  const script = scriptOfLang(lang);
  return script !== "rtl" && script !== "none";
}

/** Script of a character; null for script-neutral ones (digits, punctuation, symbols, spaces). */
export function scriptOfCodepoint(cp: number): Script | null {
  if ((cp >= 0x41 && cp <= 0x5a) || (cp >= 0x61 && cp <= 0x7a)) return "latin";
  if (cp < 0xc0) return null;
  if (cp === 0xd7 || cp === 0xf7) return null;
  if (cp <= 0x24f || (cp >= 0x1e00 && cp <= 0x1eff) || (cp >= 0x2c60 && cp <= 0x2c7f) || (cp >= 0xa720 && cp <= 0xa7ff)) {
    return "latin";
  }
  if ((cp >= 0x0400 && cp <= 0x052f) || (cp >= 0x1c80 && cp <= 0x1c8f) || (cp >= 0x2de0 && cp <= 0x2dff) || (cp >= 0xa640 && cp <= 0xa69f)) {
    return "cyrillic";
  }
  if ((cp >= 0x0900 && cp <= 0x097f) || (cp >= 0xa8e0 && cp <= 0xa8ff) || (cp >= 0x1cd0 && cp <= 0x1cff)) {
    return "devanagari";
  }
  if ((cp >= 0x0590 && cp <= 0x08ff) || (cp >= 0xfb1d && cp <= 0xfdff) || (cp >= 0xfe70 && cp <= 0xfeff)) return "rtl";
  if (isCjkCodepoint(cp) || (cp >= 0xac00 && cp <= 0xd7af) || (cp >= 0x1100 && cp <= 0x11ff) || (cp >= 0x3130 && cp <= 0x318f)) {
    return "cjk";
  }
  return null;
}

/** Han, kana and CJK punctuation / full-width forms: text written without spaces. */
export function isCjkCodepoint(cp: number): boolean {
  return (
    (cp >= 0x2e80 && cp <= 0x2fdf) ||
    (cp >= 0x3000 && cp <= 0x30ff) ||
    (cp >= 0x31f0 && cp <= 0x31ff) ||
    (cp >= 0x3400 && cp <= 0x4dbf) ||
    (cp >= 0x4e00 && cp <= 0x9fff) ||
    (cp >= 0xf900 && cp <= 0xfaff) ||
    (cp >= 0xfe30 && cp <= 0xfe4f) ||
    (cp >= 0xff00 && cp <= 0xffef) ||
    (cp >= 0x20000 && cp <= 0x3134f)
  );
}

/** The script most letters of `text` belong to; `fallback` for digits/punctuation only. */
export function wordScript(text: string, fallback: Script): Script {
  const counts = new Map<Script, number>();
  for (const ch of text) {
    const s = scriptOfCodepoint(ch.codePointAt(0)!);
    if (s) counts.set(s, (counts.get(s) ?? 0) + 1);
  }
  let best: Script = fallback;
  let n = 0;
  for (const [s, c] of counts) {
    if (c > n || (c === n && s === fallback)) {
      best = s;
      n = c;
    }
  }
  return best;
}

/** True if no space goes between these two words (both sides Han/kana). */
export function joinsWithoutSpace(left: string, right: string): boolean {
  const a = [...left].pop();
  const b = [...right][0];
  return !!a && !!b && isCjkCodepoint(a.codePointAt(0)!) && isCjkCodepoint(b.codePointAt(0)!);
}

/** Languages whose words are not separated by spaces (segmented with Intl.Segmenter). */
export function segmentsWithoutSpaces(lang?: string | null): boolean {
  const l = normLang(lang);
  return l === "ja" || l === "zh" || l === "yue";
}

export type PresetSupport = {
  level: SupportLevel;
  script: Script;
  /** The font that renders this script (the preset's own, or the fallback). */
  font: string | null;
  /** CJK: the font is subset per job (UT3); until it arrives the browser's font is used. */
  deferred: boolean;
};

/**
 * The fallback faces of `fontId` in a doc of version `docVersion`: the
 * shared ones, with those of version-3 docs on top (One Word and Color
 * Edge draw Cyrillic in Oswald there; version-2 docs keep the last resort).
 */
export function fontFallbacks(fontId: string, docVersion?: number): FontFallbacks | undefined {
  const base = SUPPORT.fallbacks[fontId];
  const v3 = docRules(docVersion) >= 3 ? SUPPORT.v3.fallbacks[fontId] : undefined;
  return v3 ? { ...base, ...v3 } : base;
}

/**
 * Can `presetId` caption a transcript in `lang`, in a doc of version
 * `docVersion` (default: the rules of version-2 docs)? Languages without
 * captions (hasCaptions): no preset, their captions are "none". A "wide"
 * one is drawn in the last resort's font: by the styles that keep their
 * look in a plain sans, which is what the CJK column says of each.
 */
export function presetSupport(presetId: string, lang?: string | null, docVersion?: number): PresetSupport {
  const script = scriptOfLang(lang);
  if (presetId === "none") return { level: "native", script, font: null, deferred: false };
  const row = SUPPORT.presets[presetId];
  if (!row || script === "rtl" || script === "none") return { level: "unavailable", script, font: null, deferred: false };
  if (script === "wide") {
    return { level: row.cjk, script, font: row.cjk === "unavailable" ? null : SUPPORT.lastFont, deferred: false };
  }
  const v3 = docRules(docVersion) >= 3 ? SUPPORT.v3.presets[presetId]?.[script] : undefined;
  // a language the font lacks letters for (Word Pills and Cinema have no Vietnamese) is greyed too
  const level = row.gaps?.includes(normLang(lang)) ? "unavailable" : (v3 ?? row[script]);
  if (level === "unavailable") return { level, script, font: null, deferred: false };
  if (script === "cjk") {
    return { level, script, font: SUPPORT.cjk[normLang(lang)] ?? SUPPORT.cjk.ja, deferred: true };
  }
  const font = level === "native" ? row.font : (fontFallbacks(row.font, docVersion)?.[script] ?? null);
  return { level, script, font, deferred: false };
}
