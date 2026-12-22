/**
 * m:ss of a moment or a length, the seconds rounded down: the v2
 * editor's labels (features/editor/v2/model.ts) and the Vorschau's
 * length, so one edit reads the same on both. (A cost rounds up
 * instead: features/project/exportsInfo.ts clock.)
 */
export function fmtClock(s: number): string {
  const v = Math.max(0, s);
  const m = Math.floor(v / 60);
  const sec = Math.floor(v % 60);
  return `${m}:${sec.toString().padStart(2, "0")}`;
}

/** A limit in the same way, from an hour on h:mm:ss ("1:06:40"): rounded
 *  down too, so it is never said longer than it is. */
export function fmtLimit(s: number): string {
  const v = Math.floor(Math.max(0, s));
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(v / 3600);
  const m = Math.floor((v % 3600) / 60);
  return h ? `${h}:${two(m)}:${two(v % 60)}` : `${m}:${two(v % 60)}`;
}
