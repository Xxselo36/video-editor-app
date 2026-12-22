/**
 * How long a running upload still takes, worked out from the bytes it
 * reports (lib/chunkedUpload hands them on with its percent: one percent of
 * a long 4K take is 100 MB, too coarse to measure). `measure` is pure: the
 * meter so far and one look at the upload give the next meter; its `left`
 * is what the screen says (./useUploadLeft looks once a second).
 *
 * Nobody knows the speed before the first bytes are out, and a phone's
 * swings all the time, so what is said is slow to change its mind:
 * - nothing for the first MEASURE_MS of moving bytes, and nothing at all for
 *   an upload that is over in a moment;
 * - the speed of the last WINDOW_MS is taken every HOLD_MS, and averaged
 *   with what was measured before; only one that stays twice as fast or
 *   slow for LASTS measurements (another network) counts on its own;
 * - the time runs down as said, and goes up again only when it takes
 *   clearly longer: never up and down between two values;
 * - nothing while the upload waits for the connection, lost bytes that have
 *   to go again, or got no byte through for STALL_MS; then it is measured
 *   anew.
 */

/** One look at a running upload. */
export type Look = {
  /** ms, of any steady clock. */
  at: number;
  /** Bytes stored or on their way, of how many. */
  sent: number;
  total: number;
  /** It waits for the connection. */
  waiting?: boolean;
};

/** The time left as the screen says it: whole minutes, 0 for "any moment
 *  now", null for nothing to say. */
export type UploadLeft = number | null;

export type Meter = {
  /** The looks since bytes began to move, at most WINDOW_MS old. */
  looks: readonly { at: number; sent: number }[];
  /** Bytes move; before that the one look only waits for them. */
  moving: boolean;
  /** When the last new byte was seen. */
  movedAt: number;
  /** Bytes per ms, the average of `count` measurements (null: none yet). */
  speed: number | null;
  count: number;
  /** How many of the last measurements in a row were far faster (positive)
   *  or far slower (negative) than `speed`. */
  far: number;
  measuredAt: number;
  left: UploadLeft;
};

export const MEASURE_MS = 5_000;
export const WINDOW_MS = 10_000;
export const HOLD_MS = 5_000;
export const STALL_MS = 6_000;
/** Less than this left when it would be said for the first time: no line
 *  for a few seconds. */
export const BRIEF_MS = 10_000;
/** More minutes than this say nothing (a connection that barely moves). */
export const LONGEST_MIN = 600;
/** Far faster or slower: this many times. */
const FAR = 2;
/** Far off this often in a row (20 s): it lasts. */
const LASTS = 4;
/** The least a new measurement counts in the average. */
const LEAST_WEIGHT = 0.05;

/** A meter that knows nothing yet. */
export const NEW_METER: Meter = {
  looks: [],
  moving: false,
  movedAt: 0,
  speed: null,
  count: 0,
  far: 0,
  measuredAt: 0,
  left: null,
};

/** Measured from `look` on. */
const anew = ({ at, sent }: Look): Meter => ({ ...NEW_METER, looks: [{ at, sent }], movedAt: at });

/** `minutes` as they are said: half a minute or less is "any moment now",
 *  whole ones rounded up, from 20 on in steps of five. */
export function sayMinutes(minutes: number): number {
  if (minutes <= 0.5) return 0;
  return minutes <= 20 ? Math.ceil(minutes) : Math.ceil(minutes / 5) * 5;
}

/** At this many minutes left `said` has run down by a step … */
const runDown = (said: number): number => (said === 0 ? -Infinity : said === 1 ? 0.5 : said <= 20 ? said - 1 : said - 5);
/** … and above this many it takes clearly longer than said. */
const longer = (said: number): number => said + Math.max(1, said * 0.3);

/** `m` with one more measurement of its speed, `now`. */
function average(m: Meter, now: number): { speed: number; count: number; far: number } {
  if (m.speed === null) return { speed: now, count: 1, far: 0 };
  const way = now > m.speed * FAR ? 1 : now * FAR < m.speed ? -1 : 0;
  const far = way === 0 ? 0 : Math.sign(m.far) === way ? m.far + way : way;
  if (Math.abs(far) >= LASTS) return { speed: now, count: 1, far: 0 };
  const count = m.count + 1;
  return { speed: m.speed + (now - m.speed) * Math.max(1 / count, LEAST_WEIGHT), count, far };
}

/** The next meter: `m` after `look`. */
export function measure(m: Meter, look: Look): Meter {
  const { at, sent, total } = look;
  if (look.waiting) return NEW_METER;
  const last = m.looks.at(-1);
  // The first look; the page was asleep in between (or its clock moved);
  // or bytes were lost and go again (a part that failed or had changed).
  if (!last || at < last.at || at - last.at >= STALL_MS || sent < last.sent) return anew(look);
  const more = sent > last.sent;
  // Measured from the first look that saw bytes move: what went out before
  // it may only have filled the browser's send buffer, and a resumed upload
  // starts with all it had stored.
  if (!m.moving) return { ...anew(look), moving: more };
  // All out: the server only has to put it together.
  if (sent >= total) return { ...m, looks: [{ at, sent }], movedAt: at, left: m.left === null ? null : 0 };
  const movedAt = more ? at : m.movedAt;
  if (at - movedAt >= STALL_MS) return anew(look);
  const looks = [...m.looks.filter((l) => at - l.at <= WINDOW_MS), { at, sent }];
  const next: Meter = { ...m, looks, movedAt };
  const { at: from, sent: before } = looks[0];
  if (at - from < MEASURE_MS || sent === before || (m.speed !== null && at - m.measuredAt < HOLD_MS)) return next;
  const now = average(m, (sent - before) / (at - from));
  const ms = (total - sent) / now.speed;
  const minutes = ms / 60_000;
  let { left } = m;
  if (minutes > LONGEST_MIN) left = null;
  else if (left === null) left = ms < BRIEF_MS ? null : sayMinutes(minutes);
  else if (minutes <= runDown(left) || minutes > longer(left)) left = sayMinutes(minutes);
  return { ...next, ...now, measuredAt: at, left };
}
