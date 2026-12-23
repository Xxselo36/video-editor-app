/**
 * Days as the viewer's own calendar counts them, and the end of a
 * project's time to edit. What a screen says about them is ./deadlines';
 * this part has no words, so the lists and the first load of a page can
 * tell the state of a project without them.
 */

/** Unix seconds or ms → ms (null: no such time). */
export function toMsTime(v: unknown): number | null {
  if (typeof v !== "number" || !Number.isFinite(v)) return null;
  return v < 1e12 ? v * 1000 : v;
}

/** The day a moment falls on where the viewer is, as a running number. */
function dayNumber(ms: number): number {
  const d = new Date(ms);
  return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / 86_400_000;
}

/** Midnights between now and `ms`: 0 today, 1 tomorrow, negative once its day is over. */
export function daysUntil(ms: number, now: number): number {
  return dayNumber(ms) - dayNumber(now);
}

/** Whole months gone by since `ms`, by the viewer's calendar: from 1 to
 *  31 December none, from 31 December to 1 February one. */
export function monthsSince(ms: number, now: number): number {
  const [from, to] = [new Date(ms), new Date(now)];
  const months = (to.getFullYear() - from.getFullYear()) * 12 + to.getMonth() - from.getMonth();
  return months - (to.getDate() < from.getDate() ? 1 : 0);
}

/** The time to edit is over: the day the screens named has passed where the
 *  viewer is. (The server exports and reopens the project a little longer,
 *  until that day is over everywhere, then answers 410: backend/jobs.py
 *  EDIT_GRACE_S.) Told from its date alone: it can have exports left. */
export function editingOver(p: { editUntil?: number | null }, now: number): boolean {
  return typeof p.editUntil === "number" && daysUntil(p.editUntil, now) < 0;
}
