/**
 * When the filming tip above New video's card shows (./FilmTip): once per
 * device, until "Verstanden" or the first video picked here. The flag is in
 * localStorage, per browser; where that is blocked the tip counts as seen
 * (as the editor's tour does), so it never comes back with every visit.
 */
import { useSyncExternalStore } from "react";
import type { NavigatorLike } from "./ios";

export const FILM_TIP_KEY = "cleocuts.start.filmTip.v1";

const subs = new Set<() => void>();
// Over in this page, whatever the storage says.
let over = false;

/** The tip is still due on this device. */
export function tipDue(): boolean {
  if (over) return false;
  try {
    return localStorage.getItem(FILM_TIP_KEY) === null;
  } catch {
    return false;
  }
}

/** The tip goes: for good (`seen`: "Verstanden", a video picked), or only
 *  while this page lives (a file that isn't a video). */
export function endTip(seen: boolean): void {
  over = true;
  try {
    if (seen) localStorage.setItem(FILM_TIP_KEY, "1");
  } catch {
    /* storage blocked: over in this page */
  }
  subs.forEach((f) => f());
}

function subscribe(cb: () => void): () => void {
  subs.add(cb);
  return () => {
    subs.delete(cb);
  };
}

/** tipDue for a component (false in the server render). */
export function useTipDue(): boolean {
  return useSyncExternalStore(subscribe, tipDue, () => false);
}

/** Whose way to the camera's settings the tip shows: this iPhone's own
 *  ("this"), an iPhone's, named so (a computer, an iPad: the phone lies
 *  beside it), or none on Android, where every maker has another. */
export function tipPath(nav: Pick<NavigatorLike, "userAgent"> | undefined): "this" | "iphone" | "none" {
  const ua = nav?.userAgent ?? "";
  if (!ua || /Android/i.test(ua)) return "none";
  return /iPhone|iPod/.test(ua) ? "this" : "iphone";
}

/** For tests: as a page just loaded. */
export function _resetTip(): void {
  over = false;
}
