/**
 * Keeps the screen on while something runs that a phone going to sleep
 * would stop: an upload, and the chooser before it (iOS prepares a long
 * video for minutes).
 *
 * Safari grants the screen's wake lock only within a tap; once it did, the
 * page may take it again at any time (WebKit WakeLock::request; checked in
 * Safari 26.4, Dec 2026). An upload starts long after the tap that opened
 * the chooser. Asked for only then, it was refused without a word, and the
 * phone went dark in the middle of the upload. So:
 *
 *   - whoever opens a chooser holds it from that tap on: `holdAwake()`
 *     before `input.click()`;
 *   - while anybody holds it and it isn't granted, the next tap anywhere
 *     on the page asks again;
 *   - the browser drops it with a hidden page: asked for again once the
 *     page is back.
 *
 * Without the API (iOS before 16.4) nothing happens. Nobody waits for it:
 * an upload never depends on it.
 */

type Lock = { released?: boolean; release: () => Promise<void> };
type WakeNavigator = { wakeLock?: { request: (type: "screen") => Promise<Lock> } };

/** The last one let go: this long before the lock is given back, so that
 *  the next one (the upload after its chooser) has it without a gap. */
export const LINGER_MS = 3_000;

/** What counts as a tap for the browser. */
const TAPS = ["touchend", "click", "keydown"] as const;

const holders = new Set<object>();
let lock: Lock | null = null;
let lingering: ReturnType<typeof setTimeout> | null = null;

const held = () => lock !== null && !lock.released;

async function ask(): Promise<void> {
  if (!holders.size || held() || document.visibilityState !== "visible") return;
  const wake = (navigator as unknown as WakeNavigator).wakeLock;
  if (!wake?.request) return;
  let got: Lock;
  try {
    got = await wake.request("screen");
  } catch {
    return; // no tap yet, hidden meanwhile, not supported: asked again above
  }
  // Two were asked for at once, or nobody needs it any more.
  if (held() || (!holders.size && lingering === null)) void got.release().catch(() => {});
  else lock = got;
}

const again = () => void ask();

function listen(on: boolean): void {
  const set = on ? "addEventListener" : "removeEventListener";
  document[set]("visibilitychange", again);
  for (const tap of TAPS) document[set](tap, again, true);
}

function giveBack(): void {
  lingering = null;
  listen(false);
  const was = lock;
  lock = null;
  if (was && !was.released) void was.release().catch(() => {});
}

/**
 * Keep the screen on until the returned function is called, for `ms` at
 * most when given (a chooser that never answers must not keep a phone
 * awake for good).
 */
export function holdAwake(ms?: number): () => void {
  if (typeof document === "undefined") return () => {};
  const me = {};
  holders.add(me);
  if (lingering !== null) {
    clearTimeout(lingering);
    lingering = null;
  } else if (holders.size === 1) listen(true);
  void ask();
  let end: ReturnType<typeof setTimeout> | undefined;
  const letGo = () => {
    clearTimeout(end);
    if (holders.delete(me) && !holders.size) lingering = setTimeout(giveBack, LINGER_MS);
  };
  if (ms !== undefined) end = setTimeout(letGo, ms);
  return letGo;
}
