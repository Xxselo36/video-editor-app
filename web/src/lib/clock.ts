/** Whole seconds, rounded down. To the millisecond first, as the server
 *  stores a length: clips that play 15 s add up to 14.999999999999998. */
const whole = (s: number) => Math.floor(Math.round(Math.max(0, s) * 1000) / 1000);

const two = (n: number) => String(n).padStart(2, "0");

/** m:ss of a moment or a length, the seconds rounded down: the v2 editor's
 *  labels (features/editor/v2/model.ts), the minutes an upload uses. Past
 *  an hour the minutes go on ("60:00"). */
export function fmtClock(s: number): string {
  const v = whole(s);
  return `${Math.floor(v / 60)}:${two(v % 60)}`;
}

/** A video's length, or a limit of one, in the same way and from an hour on
 *  h:mm:ss ("1:06:40"): its row on Projekte, the Vorschau, the export
 *  window, a refusal. Rounded down too: one video reads the same
 *  everywhere, and a limit is never said longer than it is. */
export function fmtLength(s: number): string {
  const v = whole(s);
  const h = Math.floor(v / 3600);
  const m = Math.floor((v % 3600) / 60);
  return h ? `${h}:${two(m)}:${two(v % 60)}` : `${m}:${two(v % 60)}`;
}
