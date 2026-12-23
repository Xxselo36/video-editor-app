/** So many seconds in whole words ("1 Minute", "1.5 minutes", "1分"), on
 *  one line inside a sentence. */
export function inMinutes(seconds: number, lang: string): string {
  const said = new Intl.NumberFormat(lang, {
    style: "unit",
    unit: "minute",
    unitDisplay: "long",
    maximumFractionDigits: 1,
  }).format(seconds / 60);
  // (Japanese writes a number and its unit together.)
  return said.replace(/\s/g, lang === "ja" ? "" : "\u00a0");
}
