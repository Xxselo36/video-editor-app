/** What stands between two sentences (Japanese puts no space there). */
export const sentenceGap = (lang: string): string => (lang === "ja" ? "" : " ");

/** Sentences after each other, the ones that don't hold (null) left out. */
export function sentences(lang: string, ...parts: (string | null)[]): string {
  return parts.filter(Boolean).join(sentenceGap(lang));
}
