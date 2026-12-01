import { describe, expect, it } from "vitest";
import {
  EDGE_RAMP_MAX,
  EDGE_SPEED_MAX,
  EDGE_SPEED_MIN,
  edgeDepth,
  edgeScrollSpeed,
  edgeZonePx,
  pressScroll,
  splitScroll,
  trimScroll,
} from "./trimView";

describe("trim view (the ripple round)", () => {
  it("the edge zone is 12 % of the view, 40 to 96 px", () => {
    expect(edgeZonePx(358)).toBeCloseTo(42.96, 6); // a phone's strip
    expect(edgeZonePx(1400)).toBe(96); // the desktop's
    expect(edgeZonePx(200)).toBe(40);
    expect(edgeZonePx(600)).toBeCloseTo(72, 6);
  });

  it("the zone counts past the press point, its depth from there to the view's edge (and past it)", () => {
    const view = { left: 100, right: 1500, width: 1400 }; // zone 96 px
    const mid = 800;
    expect(edgeDepth(1000, view, mid)).toEqual({ dir: 0, depth: 0 });
    // the right zone starts 96 px before the edge
    expect(edgeDepth(1404, view, mid)).toEqual({ dir: 0, depth: 0 });
    expect(edgeDepth(1452, view, mid).dir).toBe(1);
    expect(edgeDepth(1452, view, mid).depth).toBeCloseTo(0.5, 6);
    expect(edgeDepth(1500, view, mid).depth).toBe(1);
    expect(edgeDepth(1600, view, mid).depth).toBe(1); // past the view's edge
    // the left zone the same way
    expect(edgeDepth(124, view, mid)).toEqual({ dir: -1, depth: 0.75 });
    expect(edgeDepth(50, view, mid)).toEqual({ dir: -1, depth: 1 });
    // a handle grabbed in the zone: nothing until it moves toward the edge
    // (4 px), the depth counted from there
    expect(edgeDepth(1460, view, 1460).dir).toBe(0);
    expect(edgeDepth(1463, view, 1460).dir).toBe(0);
    expect(edgeDepth(1474, view, 1460).dir).toBe(1);
    expect(edgeDepth(1474, view, 1460).depth).toBeCloseTo(10 / 96, 6);
    // ... and moving away from it, into the view, is no scroll the other way
    expect(edgeDepth(1400, view, 1460).dir).toBe(0);
  });

  it("the speed grows with the depth and with the time held in the zone, up to 3x", () => {
    expect(edgeScrollSpeed(0, 0)).toBe(EDGE_SPEED_MIN);
    expect(edgeScrollSpeed(1, 0)).toBe(EDGE_SPEED_MAX);
    expect(edgeScrollSpeed(2, 0)).toBe(EDGE_SPEED_MAX);
    expect(edgeScrollSpeed(-1, 0)).toBe(EDGE_SPEED_MIN);
    // monotonic in the depth
    let was = 0;
    for (let d = 0; d <= 1.0001; d += 0.1) {
      const v = edgeScrollSpeed(d, 0);
      expect(v).toBeGreaterThanOrEqual(was);
      was = v;
    }
    // held: the same for 300 ms, then up to 3x at 1.5 s, and no more
    expect(edgeScrollSpeed(0.5, 300)).toBe(edgeScrollSpeed(0.5, 0));
    expect(edgeScrollSpeed(0.5, 900)).toBeGreaterThan(edgeScrollSpeed(0.5, 300));
    expect(edgeScrollSpeed(0.5, 900)).toBeLessThan(edgeScrollSpeed(0.5, 0) * EDGE_RAMP_MAX);
    expect(edgeScrollSpeed(0.5, 1500)).toBeCloseTo(edgeScrollSpeed(0.5, 0) * EDGE_RAMP_MAX, 9);
    expect(edgeScrollSpeed(1, 10_000)).toBeCloseTo(EDGE_SPEED_MAX * EDGE_RAMP_MAX, 9);
    was = 0;
    for (let t = 0; t <= 2000; t += 100) {
      const v = edgeScrollSpeed(0.3, t);
      expect(v).toBeGreaterThanOrEqual(was);
      was = v;
    }
  });

  it("a start trim scrolls by its ripple, an end trim doesn't; below 0 the content is offset", () => {
    expect(trimScroll("end", 300, 50)).toBe(300);
    expect(trimScroll("start", 300, 50)).toBe(350);
    expect(trimScroll("start", 300, -80)).toBe(220);
    for (const mode of ["start", "end"] as const) {
      for (const sh of [-120, 0, 37.5, 400]) expect(pressScroll(mode, trimScroll(mode, 250, sh), sh)).toBe(250);
    }
    expect(splitScroll(120)).toEqual({ scroll: 120, offset: 0 });
    expect(splitScroll(0)).toEqual({ scroll: 0, offset: 0 });
    expect(splitScroll(-45)).toEqual({ scroll: 0, offset: 45 });
    // a fraction goes to the offset, the scroll stays in whole px (WebKit
    // cuts a written fraction off); drawn at the same place either way
    const f = splitScroll(200.54);
    expect(f.scroll).toBe(200);
    expect(f.offset).toBeCloseTo(-0.54, 9);
    expect(-f.scroll + f.offset).toBeCloseTo(-200.54, 9);
    expect(Object.is(splitScroll(37).offset, -0)).toBe(false);
  });
});
