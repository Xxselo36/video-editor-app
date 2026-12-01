/**
 * Where the strip is while a trim edge is dragged (the ripple round,
 * owner: the neighbours move along, and a long extension is one gesture):
 * the scroll that keeps the dragged edge under the finger, and the edge
 * auto-scroll near the view's ends. Pure; TimelineDock does the writes.
 */

/** Width of the edge zone a trim scrolls the strip in (px): 12 % of the
 *  view, at least 40 px (a phone), at most 96 px (the desktop). */
export function edgeZonePx(viewW: number): number {
  return Math.min(96, Math.max(40, viewW * 0.12));
}

/** Edge auto-scroll speed at the zone's inner boundary and at its outer
 *  edge (px/s; past the view's edge counts as the outer edge). */
export const EDGE_SPEED_MIN = 120;
export const EDGE_SPEED_MAX = 840;
/** Held in the zone, the speed grows from EDGE_RAMP_FROM_MS to
 *  EDGE_RAMP_MAX times at EDGE_RAMP_FULL_MS: a long extension needs no
 *  zooming out and in again. */
export const EDGE_RAMP_FROM_MS = 300;
export const EDGE_RAMP_FULL_MS = 1500;
export const EDGE_RAMP_MAX = 3;

/**
 * Which edge zone the pointer is in (dir -1 left, 1 right, 0 none) and how
 * deep (0 at the zone's inner boundary, 1 at the view's edge and past it).
 * A zone counts only past the press point (a handle grabbed in the zone
 * scrolls once it moves toward the edge, as before), and its depth from
 * there.
 */
export function edgeDepth(clientX: number, view: { left: number; right: number; width: number }, pressX: number): { dir: -1 | 0 | 1; depth: number } {
  const zone = edgeZonePx(view.width);
  const inL = Math.min(view.left + zone, pressX - 4);
  const inR = Math.max(view.right - zone, pressX + 4);
  if (clientX < inL) return { dir: -1, depth: Math.min(1, (inL - clientX) / zone) };
  if (clientX > inR) return { dir: 1, depth: Math.min(1, (clientX - inR) / zone) };
  return { dir: 0, depth: 0 };
}

/** Edge auto-scroll speed (px/s) at `depth` (edgeDepth) after `heldMs` in
 *  the zone: quadratic in the depth (fine control near the boundary), then
 *  a smooth ramp to EDGE_RAMP_MAX times. */
export function edgeScrollSpeed(depth: number, heldMs: number): number {
  const d = Math.min(1, Math.max(0, depth));
  const base = EDGE_SPEED_MIN + (EDGE_SPEED_MAX - EDGE_SPEED_MIN) * d * d;
  const k = Math.min(1, Math.max(0, (heldMs - EDGE_RAMP_FROM_MS) / (EDGE_RAMP_FULL_MS - EDGE_RAMP_FROM_MS)));
  return base * (1 + (EDGE_RAMP_MAX - 1) * k * k * (3 - 2 * k));
}

/**
 * The strip's effective scroll for a trim (px): the strip as laid out at
 * the press scrolled to `press`, plus — for a start trim — the ripple's
 * shift (the clips after the trimmed one moved by it: scrolled along, they
 * and the clip's right edge stay where they are on screen, and the left
 * edge stays under the finger). May be below 0: splitScroll.
 */
export function trimScroll(mode: "start" | "end", press: number, shiftPx: number): number {
  return mode === "start" ? press + shiftPx : press;
}

/** The press-time scroll back from an effective one (trimScroll inverse). */
export function pressScroll(mode: "start" | "end", eff: number, shiftPx: number): number {
  return mode === "start" ? eff - shiftPx : eff;
}

/** An effective scroll as the strip can show it: a scroll in whole px
 *  (never below 0) and the rest as the content's offset — its fraction of
 *  a px (WebKit keeps scrollLeft in whole px: a fraction written there was
 *  cut off, and during a start trim what should stand still shook by up
 *  to 1 px), and below 0 the whole offset to the right (a start trim near
 *  the strip's start; it closes up on release). */
export function splitScroll(eff: number): { scroll: number; offset: number } {
  if (!(eff >= 0)) return { scroll: 0, offset: -eff };
  const scroll = Math.floor(eff);
  return { scroll, offset: scroll - eff || 0 };
}
