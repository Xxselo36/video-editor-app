/**
 * "Preparing video…" between a file chooser closing and its file arriving
 * (a file still in iCloud; an iOS that closes its picker first and
 * prepares the video after that). `arm()` in the tap that opens the
 * chooser, before `input.click()`; it shows once the chooser has closed
 * (onceChooserCloses) and goes with `done()` (a file, a cancel).
 * `timeoutMs`: off by itself after that long; null keeps it until `done()`
 * (iOS: ./pickWatch's fallback speaks up instead). `slow`: on for
 * PREPARING_SLOW_MS already (iOS is still at it).
 *
 * From `arm()` to `done()` the screen stays on, too: iOS may prepare for
 * minutes, and only that tap may ask for it (lib/keepAwake).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { holdAwake } from "@/lib/keepAwake";
import { BACK_MIN_OPEN_MS } from "./pickWatch";

/** The chooser closed: this long for the file, or for its cancel (iOS
 *  sends that once its menu has faded out), before "Preparing video…". */
export const PREPARING_AFTER_MS = 700;
/** How long "Preparing video…" shows before it says iOS is still at it. */
export const PREPARING_SLOW_MS = 4000;
/** A chooser that never answers keeps the screen on for this long at most
 *  (an iPhone took up to 22 minutes for a 10-minute 4K video). */
const AWAKE_MS = 30 * 60_000;

type Win = Pick<EventTarget, "addEventListener" | "removeEventListener">;

/**
 * Calls `then` once the chooser that opens now has closed: the window has
 * the focus again after the chooser took it. A focus alone says nothing on
 * an iPhone (Safari 26.4, Dec 2026): the tap itself can bring one, and a
 * tap within the second in which the menu before fades out gets that one's
 * — "Preparing video…" stood on the page under the open menu, and pushed
 * the button up, with nothing chosen. Returns how to stop.
 */
export function onceChooserCloses(then: () => void, win: Win = window, now: () => number = Date.now): () => void {
  const openedAt = now();
  let away = false;
  const blur = () => {
    away = true;
  };
  const focus = () => {
    if (!away || now() - openedAt < BACK_MIN_OPEN_MS) return;
    stop();
    then();
  };
  const stop = () => {
    win.removeEventListener("blur", blur);
    win.removeEventListener("focus", focus);
  };
  win.addEventListener("blur", blur);
  win.addEventListener("focus", focus);
  return stop;
}

export function usePreparing(timeoutMs: number | null): {
  preparing: boolean;
  slow: boolean;
  arm: () => void;
  done: () => void;
} {
  const [preparing, setPreparing] = useState(false);
  const [slow, setSlow] = useState(false);
  /** Ends what the open chooser keeps going. */
  const open = useRef<(() => void) | null>(null);

  const close = useCallback(() => {
    open.current?.();
    open.current = null;
  }, []);
  useEffect(() => close, [close]);

  const arm = useCallback(() => {
    close();
    const sleep = holdAwake(AWAKE_MS);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const stop = onceChooserCloses(() => {
      timer = setTimeout(() => {
        setSlow(false);
        setPreparing(true);
      }, PREPARING_AFTER_MS);
    });
    open.current = () => {
      stop();
      clearTimeout(timer);
      sleep();
    };
  }, [close]);

  const done = useCallback(() => {
    close();
    setPreparing(false);
  }, [close]);

  useEffect(() => {
    if (!preparing) return;
    const slowTimer = setTimeout(() => setSlow(true), PREPARING_SLOW_MS);
    const offTimer = timeoutMs === null ? null : setTimeout(() => setPreparing(false), timeoutMs);
    return () => {
      clearTimeout(slowTimer);
      if (offTimer !== null) clearTimeout(offTimer);
    };
  }, [preparing, timeoutMs]);

  return { preparing, slow: preparing && slow, arm, done };
}
