/**
 * Caption fonts: manifest, fallback chains, loading (UT2).
 *
 * - fonts.json (scripts/build-caption-fonts.py) lists every shipped font
 *   with one FACE per script subset (latin, cyrillic, devanagari; and
 *   "vietnamese", the letters the latin face lacks, for the fonts that
 *   have them all), each its own CSS family "cc-<font>-<subset>". Faces
 *   load separately, so a user only downloads the scripts (and the
 *   Vietnamese letters) the captions use; so do the fonts' metric
 *   tables (face-metrics/<id>.json): ensureFonts loads those of every font
 *   the style's face chains can reach (chainFontIds) before any layout.
 * - A word is drawn with a face list (the CSS family list in ctx.font):
 *   the face for the word's script first, then the preset font's other
 *   faces, then per-script fallbacks (script-support.json), the job's CJK
 *   face (UT3) and a generic family. metrics.ts measures with the same list,
 *   so measured and drawn fonts agree.
 * - A "font" highlight draws the spoken word in a second face
 *   (highlight.fontId): ensureFonts loads both faces' tables and faces in
 *   one pass, and a symbol stays only if both chains can draw it.
 * - Behind every chain stands the LAST RESORT (script-support.json
 *   "lastFont"), with what no other face has: signs (₂ ≥ √ →), Greek, the
 *   wider Latin and Cyrillic letters. Nobody needs it for an ordinary
 *   caption, so ensureFonts loads its tables and files with the first text
 *   that does. A sign alone is drawn from it; a word with a letter the
 *   style's faces lack is set in it as a whole (setScript), so no word
 *   mixes two typefaces. What even it lacks is reported (`missing`).
 * - A face the build marks "shaped" (Pacifico) is laid out with HarfBuzz
 *   widths like Devanagari: ensureFonts loads the shaper and registers the
 *   face's bytes (the .ttf the canvas draws with), unless asked not to
 *   (`unshaped`: the Style tab's tiles, which then use the tables' widths
 *   and never download the WASM).
 * - ensureFonts() loads what a text needs before the first draw: canvas
 *   text never triggers a web font download, and a draw before the load
 *   would use a system font (the lab saw fallback-font tiles until fixed).
 *   Loading goes through a FontLoader adapter: FontFace in the browser
 *   (browserFontLoader), GlobalFonts in Node (node/fonts.ts).
 */
import {
  deferredFont,
  fontsRevision,
  getFont,
  loadFontMetrics,
  loadFontTables,
  manifestFont,
  parseUnicodeRange,
  registerFont,
  requireFont,
  type Face,
  type FontJson,
  type FontMetrics,
} from "./metrics";
import { caseText } from "./case";
import { hasShapingFont, loadShaper, registerShapingFont } from "./shape-hb";
import {
  FONT_SCRIPTS,
  SUPPORT,
  normLang,
  scriptOfCodepoint,
  scriptOfLang,
  wordScript,
  type FontFallbacks,
  type FontScript,
} from "./scripts";
import type { CaptionStyle, Script } from "./types";

// ---------------------------------------------------------------- chains

function faceOf(fontId: string | undefined, subset: string): Face | undefined {
  if (!fontId) return undefined;
  const font = getFont(fontId);
  // A built-in font with this face whose tables aren't loaded: never skip
  // it (the next face would measure with other widths than the browser draws).
  if (!font && manifestFont(fontId)?.subsets[subset]) requireFont(fontId);
  return font?.face(subset);
}

/** Does a built-in or registered font have a face for `subset`? */
function hasFace(fontId: string | undefined, subset: string): boolean {
  if (!fontId) return false;
  const font = getFont(fontId);
  return font ? !!font.face(subset) : !!manifestFont(fontId)?.subsets[subset];
}

/**
 * The fonts whose metric tables `faceChain(fontId, …)` can use, for any
 * language and script: the font itself and, per shipped script it has
 * no face for, the fallback faceChain picks (not the last resort: it comes
 * with the first text that needs it). Needs the manifest only.
 * `fallbacks`: the style's own (CaptionStyle font.fallbacks), replacing
 * script-support.json's for this font.
 */
export function chainFontIds(fontId: string, fallbacks?: FontFallbacks): string[] {
  const out = [fontId];
  for (const s of FONT_SCRIPTS) {
    if (hasFace(fontId, s)) continue;
    const fb = (fallbacks ?? SUPPORT.fallbacks[fontId])?.[s];
    const id = hasFace(fb, s) ? fb : hasFace(SUPPORT.lastResort[s], s) ? SUPPORT.lastResort[s] : undefined;
    if (id && !out.includes(id)) out.push(id);
  }
  return out;
}

/** The job's CJK face (registered by UT5 from the job's font subset), if any. */
function cjkFaces(lang: string): Face[] {
  const id = SUPPORT.cjk[normLang(lang)];
  const f = id ? getFont(id) : undefined;
  return f ? f.faces : [];
}

const LAST = SUPPORT.lastFont;

/** Are the last resort's metric tables in (it then ends every chain)? */
export function lastFontReady(): boolean {
  return !!getFont(LAST);
}

let lastCps: { subsets: object; cps: Set<number> } | null = null;

/** Does the last resort have `cp`? By the manifest: loaded or not. */
function lastHas(cp: number): boolean {
  const subsets = manifestFont(LAST)?.subsets;
  if (!subsets) return false;
  if (lastCps?.subsets !== subsets) {
    const cps = new Set<number>();
    for (const s of Object.values(subsets)) for (const c of parseUnicodeRange(s.unicodeRange)) cps.add(c);
    lastCps = { subsets, cps };
  }
  return lastCps.cps.has(cp);
}

/** Does a face of the chain before the last resort have `cp`? */
function ownFace(faces: readonly Face[], cp: number): boolean {
  return faces.some((f) => f.fontId !== LAST && f.cps.has(cp));
}

const chainCache = new Map<string, Face[]>();
let chainRevision = -1;

/**
 * Face list for a word of `script` in a caption set in `fontId`, for a
 * transcript in `lang`: the script's face first ("wide": the last resort's
 * letters), the last resort at the end once it is loaded. Deterministic;
 * cached until fonts are registered. Throws if a font of the chain is in the manifest but its metric tables
 * are not loaded (ensureFonts loads them). `fallbacks`: the style's own
 * (CaptionStyle font.fallbacks; only for the style's own font), replacing
 * script-support.json's.
 */
export function faceChain(fontId: string, lang: string | undefined, script: Script, fallbacks?: FontFallbacks): Face[] {
  if (chainRevision !== fontsRevision()) {
    chainCache.clear();
    chainRevision = fontsRevision();
  }
  const fb = fallbacks ?? SUPPORT.fallbacks[fontId];
  const key = `${fontId}|${normLang(lang)}|${script}${fallbacks ? `|${JSON.stringify(fallbacks)}` : ""}`;
  const hit = chainCache.get(key);
  if (hit) return hit;
  const primary = requireFont(fontId);
  const out: Face[] = [];
  const push = (f: Face | undefined) => {
    if (f && !out.includes(f)) out.push(f);
  };
  const forScript = (s: FontScript) =>
    primary.face(s) ?? faceOf(fb?.[s], s) ?? faceOf(SUPPORT.lastResort[s], s);
  const last = getFont(LAST);
  if (script === "cjk") for (const f of cjkFaces(lang ?? "")) push(f);
  else if (script === "wide") push(last?.face("letters"));
  else if (script !== "rtl" && script !== "none") push(forScript(script));
  for (const f of primary.faces) push(f);
  for (const s of FONT_SCRIPTS) push(forScript(s));
  for (const f of cjkFaces(lang ?? "")) push(f);
  // the signs first: they are the small file
  push(last?.face("signs"));
  push(last?.face("letters"));
  chainCache.set(key, out);
  return out;
}

// Emoji, pictographs, dingbats and other symbols, private use, keycaps,
// regional indicators and tags: characters no caption font is expected
// to have.
const SYMBOL = /[\p{Extended_Pictographic}\p{Emoji_Modifier}\p{Regional_Indicator}\p{So}\p{Co}⃣\u{E0020}-\u{E007F}]/u;
// What glues an emoji sequence together (ZWJ, variation selectors): it
// goes with the symbol it belongs to, and only then (ZWJ also shapes
// Indic text).
const EMOJI_GLUE = /[‍︎️\u{E0100}-\u{E01EF}\u{1F3FB}-\u{1F3FF}]/u;

// Control characters but the white space among them, and what stands at
// U+0091 to U+0097 in the character set of old Windows files (windows-1252):
// text pasted from one brings them along, and nobody sees them.
const CONTROL = /[^\P{Cc}\s]/gu;
const WINDOWS = "‘’“”•–—";

/**
 * The spoken word's face of a "font" highlight, if it differs from the
 * style's own face: the second font ensureFonts loads and stripUndrawable
 * checks. Undefined for every other style.
 */
export function highlightFontId(style: {
  font: { id: string };
  highlight?: { mode?: string; fontId?: string };
}): string | undefined {
  const H = style.highlight;
  return H?.mode === "font" && H.fontId && H.fontId !== style.font.id ? H.fontId : undefined;
}

const LETTER = /[\p{L}\p{M}]/u;

/**
 * The script a word is set in: its own (wordScript), or "wide", in the last
 * resort's letters as a whole. That is for a language whose alphabet no
 * style's font has (Greek, Azeri …: script-support.json), and for a word
 * with a letter the style's faces lack ("Əliyev", "Ωmega"). A missing sign
 * (₂, ≥) changes nothing: it alone comes from the last resort. `alsoFontId`:
 * a "font" highlight's spoken face, which must have the letters too.
 */
export function setScript(text: string, fontId: string, lang?: string, alsoFontId?: string, fallbacks?: FontFallbacks): Script {
  const langScript = scriptOfLang(lang);
  const script = wordScript(text, langScript);
  if (script === "wide") return script;
  if (script !== "latin" && script !== "cyrillic") return script;
  if (langScript === "wide") return "wide";
  let chains: Face[][] | null = null;
  for (const ch of text) {
    const cp = ch.codePointAt(0)!;
    if (cp < 0x80 || !LETTER.test(ch) || !lastHas(cp)) continue;
    chains ??= [
      faceChain(fontId, lang, script, fallbacks),
      ...(alsoFontId && alsoFontId !== fontId ? [faceChain(alsoFontId, lang, script)] : []),
    ];
    if (chains.some((faces) => !ownFace(faces, cp))) return "wide";
  }
  return script;
}

/**
 * `written` without the symbols no face of the caption's chain can draw
 * (emoji, pictographs, dingbats, private use …) and the joiners and
 * variation selectors around them. The editor preview and the render
 * worker (UT4) both lay out and draw only what this returns, so neither
 * shows tofu or a system emoji the other doesn't have. The last resort is
 * not asked: what a caption was exported without stays left out. Letters of
 * any script are never stripped: one that even the last resort lacks is
 * reported by ensureFonts as `missing`. `alsoFontId` (a
 * "font" highlight's spoken face, highlightFontId): a symbol stays only
 * if that chain draws it too, as any word may be spoken. Control characters
 * become the quote, dash or bullet they were meant as (WINDOWS), or go; not
 * counted in `removed`, for nobody misses them.
 */
export function stripUndrawable(
  written: string,
  fontId: string,
  lang?: string,
  alsoFontId?: string,
  fallbacks?: FontFallbacks,
): { text: string; removed: number } {
  const text = written.replace(CONTROL, (ch) => WINDOWS.charAt(ch.charCodeAt(0) - 0x91));
  if (!SYMBOL.test(text) && !EMOJI_GLUE.test(text)) return { text, removed: 0 };
  const chars = [...text];
  const script = wordScript(text, scriptOfLang(lang));
  const chains = [faceChain(fontId, lang, script, fallbacks)];
  if (alsoFontId && alsoFontId !== fontId) chains.push(faceChain(alsoFontId, lang, script));
  const drawable = (ch: string) => chains.every((faces) => ownFace(faces, ch.codePointAt(0)!));
  const drop = chars.map((ch) => SYMBOL.test(ch) && !drawable(ch));
  // glue next to a dropped symbol (or next to glue that goes) goes too
  for (let changed = true; changed; ) {
    changed = false;
    chars.forEach((ch, i) => {
      if (drop[i] || !EMOJI_GLUE.test(ch)) return;
      if (drop[i - 1] || drop[i + 1]) {
        drop[i] = true;
        changed = true;
      }
    });
  }
  const removed = drop.filter(Boolean).length;
  if (!removed) return { text, removed: 0 };
  return { text: chars.filter((_, i) => !drop[i]).join(""), removed };
}

/** CSS font shorthand for ctx.font. */
export function cssFont(faces: readonly Face[], px: number): string {
  const families = faces.map((f) => `"${f.family}"`).join(", ");
  return `${Math.round(px * 100) / 100}px ${families ? families + ", " : ""}sans-serif`;
}

/**
 * Registers a font at runtime — a job's CJK subset (UT3: woff2 for the
 * browser, metrics in the fonts.json entry format) — and refreshes the
 * face chains.
 */
export function registerCaptionFont(id: string, json: FontJson, baseUrl = ""): FontMetrics {
  return registerFont(id, json, baseUrl);
}

// ---------------------------------------------------------------- loading

export interface FontLoader {
  /** Makes `face` available to the canvas under `face.family`. */
  load(face: Face): Promise<void>;
  /**
   * The bytes of a face, for HarfBuzz shaping (Devanagari). Optional: a
   * loader that returns them from load() may register them itself.
   */
  bytes?(face: Face): Promise<ArrayBuffer | Uint8Array>;
}

export type FontStatus = {
  /** Every face the text needs is loaded. */
  ok: boolean;
  loaded: string[];
  /** Faces (key) that didn't load; "metrics:<font>" for a font's metric tables, "harfbuzz" for the shaper. */
  failed: { face: string; error: string }[];
  /** Characters no shipped face covers (CJK before the job's subset, a Hebrew letter): drawn with a system font. */
  uncovered: string[];
  /**
   * What an export can't draw: the texts (index into `text`) with characters
   * no caption font has, as they are written there. Not the CJK characters
   * of a CJK transcript whose job font isn't registered here (`deferred`):
   * the server makes that font for every export.
   */
  missing: { index: number; chars: string[] }[];
  /** A deferred CJK font is needed but not registered yet (tile: "fallback font"). */
  deferred: string[];
};

// one load per face and loader (a loader stands for one font set)
const loadsByLoader = new WeakMap<FontLoader, Map<string, Promise<void>>>();

function loadFace(face: Face, loader: FontLoader): Promise<void> {
  const loads = loadsByLoader.get(loader) ?? new Map<string, Promise<void>>();
  loadsByLoader.set(loader, loads);
  const key = `${face.key}|${face.url}`;
  let p = loads.get(key);
  if (!p) {
    // one retry (review F10 row 20), then report
    p = loader.load(face).catch(() => loader.load(face));
    loads.set(key, p);
    p.catch(() => loads.delete(key));
  }
  return p;
}

let defaultLoader: FontLoader | null = null;
/** Sets the loader ensureFonts() uses when none is passed (Node: node/fonts.ts). */
export function setDefaultFontLoader(loader: FontLoader | null): void {
  defaultLoader = loader;
}

// The browser's loader, made once: a new one per call had an empty cache
// every time, so each edit in the editor loaded every face again (a new
// FontFace added to document.fonts per prepare) — and one failed fetch of
// those repeats blanked the captions (preview-8). One loader: a face is
// loaded and added once; a failed one is asked for again next time.
let sharedBrowserLoader: FontLoader | null = null;
function browserDefault(): FontLoader {
  sharedBrowserLoader ??= browserFontLoader();
  return sharedBrowserLoader;
}

/**
 * Loads every face `text` needs in `style` for a transcript in `lang` (the
 * last resort's too, only then), plus HarfBuzz when Devanagari appears.
 * Without `text`, loads the faces for the language's script. A "font"
 * highlight's spoken face is loaded the same way in the same pass (any word
 * may be spoken): a character is uncovered if either chain lacks it. Never
 * throws for a missing font: the status says what is missing and the caller
 * decides (UT5 shows "Preview font didn't load").
 */
export async function ensureFonts(
  style: Pick<CaptionStyle, "font" | "presetId"> & { highlight?: Pick<CaptionStyle["highlight"], "mode" | "fontId"> },
  opts: {
    lang?: string;
    text?: string | readonly string[];
    loader?: FontLoader;
    /**
     * Lay shaped faces (Face.shaped) out with the tables' widths instead of
     * loading HarfBuzz for them (a tile: approximate widths, no WASM).
     * Devanagari is shaped either way.
     */
    unshaped?: boolean;
  } = {},
): Promise<FontStatus> {
  await loadFontTables();
  const status: FontStatus = { ok: true, loaded: [], failed: [], uncovered: [], missing: [], deferred: [] };
  if (style.presetId === "none") return status;
  const alt = highlightFontId(style);
  const drawn = alt ? [style.font.id, alt] : [style.font.id];
  // the style's own fallbacks (docs of version 3) belong to its own font only
  const own = style.font.fallbacks;
  const fbOf = (fid: string) => (fid === style.font.id ? own : undefined);
  // the metric tables first: nothing below may measure before they're in
  const ids: string[] = [];
  for (const fid of drawn) for (const id of chainFontIds(fid, fbOf(fid))) if (!ids.includes(id)) ids.push(id);
  const tables = await Promise.allSettled(ids.map((id) => loadFontMetrics([id])));
  tables.forEach((r, i) => {
    if (r.status === "rejected") {
      status.failed.push({ face: `metrics:${ids[i]}`, error: errorText(r.reason) });
    }
  });
  if (status.failed.length) {
    status.ok = false;
    return status;
  }
  const loader = opts.loader ?? defaultLoader ?? browserDefault();
  const lang = opts.lang;
  const langScript = scriptOfLang(lang);
  const texts = opts.text === undefined ? [] : typeof opts.text === "string" ? [opts.text] : opts.text;
  const cased = (raw: string) => caseText(raw, style.font.case, lang);
  const cjkId = SUPPORT.cjk[normLang(lang)];
  const cjkLater = !!cjkId && !getFont(cjkId) && !!deferredFont(cjkId);

  /** The faces the texts need of the fonts whose tables are in. */
  const look = () => {
    const needed = new Map<string, Face>();
    const uncovered = new Set<string>();
    const missing: FontStatus["missing"] = [];
    let devanagari = langScript === "devanagari";
    // the last resort has something for them
    let last = langScript === "wide";
    if (!texts.length) {
      // no text yet (e.g. a tile before the transcript): the script's face + Latin,
      // and for Vietnamese the font's Vietnamese face (its letters the latin face lacks)
      for (const s of new Set<Script>(["latin", langScript])) {
        if (s === "rtl" || s === "none") continue;
        for (const fid of drawn) {
          const f = faceChain(fid, lang, s, fbOf(fid))[0];
          if (f) needed.set(f.key, f);
        }
      }
      if (normLang(lang) === "vi") {
        for (const fid of drawn) {
          const f = getFont(fid)?.face("vietnamese");
          if (f) needed.set(f.key, f);
        }
      }
    }
    texts.forEach((raw, index) => {
      const bad = new Set<string>();
      for (const full of cased(raw).normalize("NFC").split(/\s+/)) {
        // what the layout will draw: emoji and symbols no face has are
        // stripped there (stripUndrawable), so they're not "uncovered"
        const word = stripUndrawable(full, style.font.id, lang, alt, own).text;
        if (!word) continue;
        const script = setScript(word, style.font.id, lang, alt, own);
        for (const fid of drawn) {
          const faces = faceChain(fid, lang, script, fbOf(fid));
          for (const ch of word) {
            const cp = ch.codePointAt(0)!;
            const face = faces.find((f) => f.cps.has(cp));
            if (face) {
              needed.set(face.key, face);
              if (face.subset === "devanagari" && scriptOfCodepoint(cp) === "devanagari") devanagari = true;
            } else if (lastHas(cp)) {
              last = true;
            } else if (cp > 0x20 && !/\p{Default_Ignorable_Code_Point}|\p{M}/u.test(ch)) {
              uncovered.add(ch);
              if (!cjkLater || scriptOfCodepoint(cp) !== "cjk") bad.add(ch);
            }
          }
        }
      }
      if (!bad.size) return;
      // as they are written, not as the style draws them (capitals)
      const typed = [...raw.normalize("NFC")].filter((ch) => [...cased(ch)].some((c) => bad.has(c)));
      missing.push({ index, chars: [...new Set(typed.length ? typed : bad)] });
    });
    return { needed, uncovered, missing, devanagari, last };
  };
  let found = look();
  if (found.last && !lastFontReady()) {
    try {
      await loadFontMetrics([LAST]);
    } catch (e) {
      status.failed.push({ face: `metrics:${LAST}`, error: errorText(e) });
      status.ok = false;
      return status;
    }
    found = look();
  }
  const { needed, uncovered, devanagari } = found;
  status.missing = found.missing;
  // a shaped face (Pacifico) is measured by HarfBuzz too, unless the caller lays it out from the tables
  const shapes = (face: Face) => (face.subset === "devanagari" && devanagari) || (face.shaped && !opts.unshaped);
  const shaping = [...needed.values()].some(shapes);
  if (cjkLater && (langScript === "cjk" || [...uncovered].some((c) => scriptOfCodepoint(c.codePointAt(0)!) === "cjk"))) {
    status.deferred.push(cjkId);
  }
  status.uncovered = [...uncovered];
  if (devanagari || shaping) {
    try {
      await loadShaper();
    } catch (e) {
      status.failed.push({ face: "harfbuzz", error: String(e) });
    }
  }
  await Promise.all(
    [...needed.values()].map(async (face) => {
      try {
        await loadFace(face, loader);
        if (shapes(face) && !hasShapingFont(face.key) && loader.bytes) {
          registerShapingFont(face.key, await loader.bytes(face));
        }
        status.loaded.push(face.key);
      } catch (e) {
        status.failed.push({ face: face.key, error: errorText(e) });
      }
    }),
  );
  status.loaded.sort();
  status.ok = status.failed.length === 0;
  return status;
}

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

// ---------------------------------------------------------------- browser

type FontFaceCtor = new (
  family: string,
  source: string | ArrayBuffer | ArrayBufferView,
  descriptors?: { unicodeRange?: string; weight?: string; style?: string; display?: string },
) => { load(): Promise<unknown>; family: string };

type FontSetLike = { add(face: unknown): unknown };

/**
 * FontFace-based loader. The DOM stays in here: the rest of the engine
 * only sees the FontLoader interface. Faces are registered with weight 400
 * and style normal (each family has exactly one face), so the browser
 * never synthesizes bold or italic. Devanagari faces are .ttf: the same
 * bytes feed FontFace and HarfBuzz, one download.
 */
export function browserFontLoader(
  opts: { fontSet?: FontSetLike; FontFace?: FontFaceCtor; fetch?: typeof fetch } = {},
): FontLoader {
  const g = globalThis as unknown as { FontFace?: FontFaceCtor; document?: { fonts?: FontSetLike }; fonts?: FontSetLike };
  const FF = opts.FontFace ?? g.FontFace;
  const set = opts.fontSet ?? g.document?.fonts ?? g.fonts;
  const doFetch = opts.fetch ?? globalThis.fetch?.bind(globalThis);
  const bytes = new Map<string, Promise<ArrayBuffer>>();
  const getBytes = (face: Face) => {
    let p = bytes.get(face.url);
    if (!p) {
      if (!doFetch) return Promise.reject(new Error("fetch is not available"));
      p = doFetch(face.url).then((r) => {
        if (!r.ok) throw new Error(`${face.url}: HTTP ${r.status}`);
        return r.arrayBuffer();
      });
      bytes.set(face.url, p);
      p.catch(() => bytes.delete(face.url));
    }
    return p;
  };
  return {
    async load(face) {
      if (!FF || !set) throw new Error("FontFace API is not available");
      const descriptors = { unicodeRange: face.unicodeRange, weight: "400", style: "normal", display: "block" };
      const source = face.format === "truetype" ? await getBytes(face) : `url(${JSON.stringify(face.url)}) format("woff2")`;
      const ff = new FF(face.family, source, descriptors);
      await ff.load();
      set.add(ff);
    },
    bytes: getBytes,
  };
}
