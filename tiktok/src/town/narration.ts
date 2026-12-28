/**
 * The narration of a town video as scripts/narrate.py writes it: the voice
 * track's lines and words with the moment each is spoken. Everything on
 * screen is timed from these, so nothing here guesses: an unknown line or
 * word is an error, not a frame 0.
 */

/** One spoken word, as written in the script; seconds from the start of the narration. */
export type Word = { text: string; start: number; end: number; line: string };
/** One line of the script, from its first sound to its last. */
export type Line = { id: string; text: string; start: number; end: number };
export type Narration = { voice: string; speed: number; duration: number; lines: Line[]; words: Word[] };

// narrate.py writes times to 0.1 ms and puts every line start exactly on a
// frame boundary, which can then read a hair before it. That hair is forgiven.
const SLACK = 0.0002;

/**
 * The frame a moment of the narration falls into, counted from the frame the
 * narration starts on. Not the nearest frame: a word is shown from the frame
 * in which it starts to sound, never after.
 */
export const toFrame = (seconds: number, fps: number): number => Math.floor((seconds + SLACK) * fps);

/** Frame (from the start of the narration) on which word `index` starts. */
export const wordStartFrame = (n: Narration, index: number, fps: number): number => {
  const word = n.words[index];
  if (!word) {
    throw new Error(`The narration has no word ${index} (it has ${n.words.length}).`);
  }
  return toFrame(word.start, fps);
};

/** Index into `words` of the word at position `wordInLine` (from 0) of a line. */
export const indexOfWord = (n: Narration, lineId: string, wordInLine: number): number => {
  const first = n.words.findIndex((w) => w.line === lineId);
  if (first < 0) {
    throw new Error(`The narration has no line "${lineId}".`);
  }
  if (!Number.isInteger(wordInLine) || wordInLine < 0 || n.words[first + wordInLine]?.line !== lineId) {
    throw new Error(`Line "${lineId}" has no word ${wordInLine}.`);
  }
  return first + wordInLine;
};

/** Frame (from the start of the narration) on which a line starts: where to cut to its shot. */
export const lineStartFrame = (n: Narration, lineId: string, fps: number): number => {
  const line = n.lines.find((l) => l.id === lineId);
  if (!line) {
    throw new Error(`The narration has no line "${lineId}".`);
  }
  return toFrame(line.start, fps);
};
