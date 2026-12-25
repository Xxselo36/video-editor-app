/**
 * A <video> whose file doesn't come or breaks off (offline, a server that
 * restarts, a preview that wasn't built in time, a link that ran out on a
 * tab left open) loads it again by itself: soon, then less often; offline
 * as soon as the connection is back. Where it was, and whether it played,
 * holds across the tries.
 */

/** The wait before each try after a failure; the last one from then on. */
export const RETRY_MS = [1_000, 3_000, 8_000, 20_000, 30_000];
/** A file that played on this long after a try failed for a new reason. */
const SETTLED_MS = 60_000;

type RetryVideo = Pick<
  HTMLVideoElement,
  "error" | "paused" | "currentTime" | "src" | "play" | "addEventListener" | "removeEventListener"
>;

export type VideoRetryEvents = {
  /** The file's address now (built anew: with today's token), null when
   *  the caller loads another file itself. */
  url: () => string | null;
  /** The n-th failure in a row (0: offline, not the file's), at the
   *  element time it was at before the first one. False: no try, the
   *  caller gives the video another file. */
  failed: (n: number, at: number) => boolean | void;
  /** The file is there (its metadata): the place to go on from is the
   *  caller's, set here; it plays on after if it played. */
  back: () => void;
};

export type VideoRetry = {
  /** Try now; `play`: and play then. */
  now: (play?: boolean) => void;
  stop: () => void;
};

const online = () => typeof navigator === "undefined" || navigator.onLine !== false;

export function retryVideo(v: RetryVideo, on: VideoRetryEvents): VideoRetry {
  let failures = 0;
  // from the first failure on, until the file is there
  let lost = false;
  let at = 0;
  let plays = false;
  let backAt: number | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const clear = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };
  const load = () => {
    clear();
    // (a try on its way, or another file: it goes on)
    if (!v.error) return;
    if (!v.paused) plays = true;
    const url = on.url();
    if (url) v.src = url;
  };
  const onError = () => {
    if (!v.error) return;
    if (!lost) {
      lost = true;
      at = v.currentTime;
      plays = false;
      if (backAt !== null && performance.now() - backAt > SETTLED_MS) failures = 0;
    }
    if (!v.paused) plays = true;
    clear();
    const n = online() ? ++failures : 0;
    if (on.failed(n, at) === false) {
      failures = 0;
      return;
    }
    if (n) timer = setTimeout(load, RETRY_MS[Math.min(n, RETRY_MS.length) - 1]);
  };
  const onOnline = () => {
    if (lost) load();
  };
  const onMeta = () => {
    if (!lost) return;
    lost = false;
    clear();
    backAt = performance.now();
    on.back();
    if (plays)
      v.play().catch(() => {
        /* not without a tap, or paused meanwhile */
      });
  };
  v.addEventListener("error", onError);
  v.addEventListener("loadedmetadata", onMeta);
  if (typeof window !== "undefined") window.addEventListener("online", onOnline);
  // (it failed before this was there)
  onError();
  return {
    now: (play) => {
      if (!lost) return;
      if (play) plays = true;
      load();
    },
    stop: () => {
      clear();
      v.removeEventListener("error", onError);
      v.removeEventListener("loadedmetadata", onMeta);
      if (typeof window !== "undefined") window.removeEventListener("online", onOnline);
    },
  };
}
