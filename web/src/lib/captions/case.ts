/**
 * Letter case as captions draw it (font.case), by the language's rules. The
 * layout and ensureFonts both ask here, so the faces loaded are the faces
 * drawn. (Not in scripts.ts: the landing's first load has that one.)
 */
import { normLang } from "./scripts";
import type { CaptionStyle } from "./types";

/**
 * Lower case ("aa"). Turkish and Azeri lower with their locale (İ → i, I →
 * ı). Every other language first turns İ into a plain i: the default
 * mapping (and Lithuanian's) makes it i + U+0307, a combining dot no served
 * subset has.
 */
export function lowerText(text: string, lang?: string | null): string {
  const l = normLang(lang);
  if (l === "tr" || l === "az") {
    try {
      return text.toLocaleLowerCase(l);
    } catch {
      // no locale data: the plain mapping below
    }
  }
  return text.replace(/\u0130/g, "i").toLowerCase();
}

// A micro sign, or the Greek letter typed for one.
const MU = /[\u00b5\u03bc]/;
const GREEK = /\p{Script=Greek}/u;

/**
 * Upper case ("AA"), with the language's locale. A micro sign stays: "5 µm"
 * in capitals would read as 5 MM. (Not the mu of a Greek word.)
 */
export function upperText(text: string, lang?: string | null): string {
  const upper = (s: string) => {
    try {
      return s.toLocaleUpperCase(lang ? normLang(lang) : undefined);
    } catch {
      return s.toUpperCase();
    }
  };
  if (!MU.test(text)) return upper(text);
  const chars = [...text];
  const greek = (i: number) => GREEK.test(chars[i] ?? "");
  let out = "";
  let run = "";
  chars.forEach((ch, i) => {
    if (MU.test(ch) && !greek(i - 1) && !greek(i + 1)) {
      out += upper(run) + ch;
      run = "";
    } else run += ch;
  });
  return out + upper(run);
}

export function caseText(text: string, mode: CaptionStyle["font"]["case"], lang?: string | null): string {
  return mode === "lower" ? lowerText(text, lang) : mode === "upper" ? upperText(text, lang) : text;
}
