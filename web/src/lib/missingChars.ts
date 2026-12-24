/**
 * Characters no caption font has, inside a sentence of ours: the editor's
 * and the Vorschau's line before an export (captions-ui/missing), and the
 * server's answer after one that stopped at them (lib/errors).
 */

const MAX_CHARS = 6;
const MAX_WORD = 24;

/** Text of any script as one piece of the sentence around it: a Hebrew word
 *  would else pull the sentence's marks to its own side. */
const isolated = (s: string) => `\u2068${s}\u2069`;

const cut = (chars: string[], max: number) => (chars.length > max ? [...chars.slice(0, max - 1), "…"] : chars);

/** "ש ל ו ם": one by one (they would else join to the word), the first few. */
export function charList(chars: Iterable<string>): string {
  return isolated(cut([...new Set(chars)], MAX_CHARS).join(" "));
}

/** The word they are in, a very long one cut. */
export function quotedWord(word: string): string {
  return isolated(cut([...word], MAX_WORD).join(""));
}
