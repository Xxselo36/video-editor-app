"use client";
/* ── Beside a window ──
 * A click on the backdrop closes a window: the shared Dialog and the
 * editor's export sheet, by this one rule.
 *
 * Not the second tap of the double tap that opened it. Somebody who taps
 * twice on "Export" or "Delete" hits, the second time, what the window has
 * just put under the finger: its backdrop, and it was gone again (the
 * button seemed to do nothing), or one of its own buttons, the answer to a
 * question nobody has read yet. So for a moment after it opened the
 * backdrop takes no click, and nothing in the window takes one where the
 * opening tap was. Escape, the X and every key work at once.
 *
 * And only a press that began on the backdrop: text marked with the mouse
 * and let go outside the panel is no click beside it.
 */
import { useLayoutEffect, useRef, type MouseEvent } from "react";

/** A slow double click is 500 ms from press to press, and the window is
 *  there a little after the first one. */
export const SECOND_TAP_MS = 400;
/** … and a finger lands this near to where it was. */
export const SAME_SPOT_PX = 24;

/** When a window opened (performance.now()), and where the last press
 *  before that was. */
export type Opening = { at: number; x: number; y: number };

export function secondTap(
  e: Pick<MouseEvent, "timeStamp" | "clientX" | "clientY" | "detail">,
  opened: Opening,
  onBackdrop: boolean,
): boolean {
  // The time of the tap itself: a busy phone hands it on later.
  if (e.timeStamp - opened.at >= SECOND_TAP_MS) return false;
  // (The click of a key has no place: detail 0.)
  return onBackdrop || (e.detail > 0 && Math.hypot(e.clientX - opened.x, e.clientY - opened.y) <= SAME_SPOT_PX);
}

let press = { x: NaN, y: NaN };
if (typeof window !== "undefined") {
  window.addEventListener("pointerdown", (e) => (press = { x: e.clientX, y: e.clientY }), { capture: true, passive: true });
}

/** The props of the element that covers the page behind a window (the
 *  panel is its child). `onClose` null: it can't be closed right now. */
export function useBackdrop(open: boolean, onClose: (() => void) | null) {
  const opened = useRef<Opening>({ at: 0, x: NaN, y: NaN });
  const pressed = useRef(false);
  useLayoutEffect(() => {
    if (open) opened.current = { at: performance.now(), ...press };
  }, [open]);
  const swallow = (e: MouseEvent) => {
    const second = secondTap(e, opened.current, e.target === e.currentTarget);
    if (second) {
      e.preventDefault(); // the focus stays in the window, too
      e.stopPropagation();
    }
    return second;
  };
  return {
    onMouseDownCapture: (e: MouseEvent) => {
      pressed.current = !swallow(e) && e.target === e.currentTarget;
    },
    onClickCapture: (e: MouseEvent) => void swallow(e),
    onClick: (e: MouseEvent) => {
      if (e.target === e.currentTarget && pressed.current) onClose?.();
    },
  };
}
