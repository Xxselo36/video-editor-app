/**
 * "Now" by our server's clock.
 *
 * What the server dates (when a run began, until when a project can be
 * edited) is compared with this and not with the device's own clock. That
 * one can be minutes or a day off: an export three seconds old then stood at
 * 96 %, and a project on its last day was "expired". Every fresh answer of
 * our server says what time it is there (lib/api hands it over); kept is only
 * by how much this device's clock differs.
 *
 * What is measured on this device alone (a heartbeat, a back-off, how long
 * something was still) stays with Date.now(): a clock that is wrong runs as
 * evenly as a right one, this one can take a step.
 */

/** The Date of an answer is whole seconds, and the server writes it anew
 *  once a second: up to two seconds old when the answer leaves. */
const DATE_AGE_MS = 2000;

/** Asked like this, no cache may answer in the server's place. */
const PAST_CACHES: readonly unknown[] = ["no-store", "no-cache", "reload"];

/** The server's clock less this device's (ms); 0 until it said something else. */
let ahead = 0;
const subs = new Set<() => void>();

export const serverNow = (): number => Date.now() + ahead;

/** For a page that shows "now": what to add to its last look at Date.now(). */
export const serverAhead = (): number => ahead;

export function subscribeServerClock(changed: () => void): () => void {
  subs.add(changed);
  return () => {
    subs.delete(changed);
  };
}

/**
 * An answer of our own server to what was asked with `init` at `sentAt`
 * (Date.now() then). It was written between then and now, which leaves a
 * range for the difference between the clocks: the one we know stays while it
 * lies in there (a clock that is right is never touched), else it goes to the
 * nearer end, closer with every answer.
 */
export function noteAnswer(r: Response, init: RequestInit, sentAt: number): void {
  // (On our own web server the module is every visitor's; an answer we were
  // sent on for is the storage's.)
  if (typeof window === "undefined" || r.redirected) return;
  const said = Date.parse(r.headers.get("Date") ?? "");
  const now = Date.now();
  if (Number.isNaN(said) || now < sentAt) return; // (< : the clock was set meanwhile)
  // One a cache kept (a tab that comes back the next day may be shown them)
  // is older than what was asked: it only says how late it is at the least.
  const fresh =
    PAST_CACHES.includes(init.cache) ||
    !["GET", "HEAD"].includes(init.method ?? "GET") ||
    /\bno-store\b/.test(r.headers.get("Cache-Control") ?? "");
  const least = said - now;
  const most = fresh ? said + DATE_AGE_MS - sentAt : Infinity;
  const next = Math.min(most, Math.max(least, ahead));
  if (next === ahead) return;
  ahead = next;
  subs.forEach((f) => f());
}

/** For tests: this device's clock again. */
export function _resetServerClock(): void {
  ahead = 0;
  subs.clear();
}
