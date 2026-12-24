/**
 * Words our captions can't show: with a character no caption font has, the
 * last resort included (a Hebrew name in a German video). An export stops at
 * such a word every time, so the editor and the Vorschau say so before one
 * starts, with the way to the word. Found by the caption layer as it loads
 * its fonts (lib/captions ensureFonts `missing`): the words an export draws,
 * hidden and cut ones left out.
 */
import type { TFn } from "@/i18n";
import type { FontStatus } from "@/lib/captions";
import { charList, quotedWord } from "@/lib/missingChars";

export type MissingWord = { id: string; text: string; chars: string[] };

export const NOTHING_MISSING: readonly MissingWord[] = [];

/** ensureFonts' `missing` with the words it was asked for. */
export function missingWords(
  words: readonly { id?: string; text: string }[],
  missing: FontStatus["missing"],
): readonly MissingWord[] {
  if (!missing.length) return NOTHING_MISSING;
  return missing.map(({ index, chars }) => ({ id: words[index].id ?? "", text: words[index].text, chars }));
}

/** The same words as before: nothing to tell again (every edit looks anew). */
export function sameMissing(a: readonly MissingWord[], b: readonly MissingWord[]): boolean {
  return a === b || (a.length === b.length && a.every((w, i) => w.id === b[i].id && w.text === b[i].text));
}

/** What can't be shown, in words: a whole word, or a character in one. */
export function missingText(w: MissingWord, t: TFn): string {
  const bad = new Set(w.chars);
  const letters = [...w.text.normalize("NFC")].filter((c) => /[\p{L}\p{N}]/u.test(c));
  const word = quotedWord(w.text);
  return letters.length > 0 && letters.every((c) => bad.has(c))
    ? t("app.captions.cantShow", { word })
    : t("app.captions.cantShowIn", { chars: charList(w.chars), word });
}
