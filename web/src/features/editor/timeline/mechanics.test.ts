import { describe, expect, it } from "vitest";
import {
  seamTapClip,
  canDelete,
  dropIndex,
  exactFps,
  frameEdge,
  frameTimes,
  MIN_CLIP_S,
  moveSeg,
  playheadCutOf,
  releasedTrim,
  roundToStep,
  rulerMarks,
  snapRadiusS,
  snapTrimToFrame,
  tickShown,
  trimFrameGrid,
  trimToStep,
  sourceAtCut,
  splitAt,
  splittableIndex,
  stripDuration,
  stripLayout,
  trimBounds,
  trimRemoves,
  trimRipple,
  trimShift,
  trimStop,
  trimTo,
  zoomLimits,
  type EditorSeg,
} from "./mechanics";
import { openingPps } from "./useTimelineZoom";

// Two clips with a removed pause (2–3 s) between them.
const segs: EditorSeg[] = [
  { id: "a", start: 0, end: 2 },
  { id: "b", start: 3, end: 6 },
];

describe("timeline mechanics", () => {
  it("lays the clips end to end", () => {
    expect(stripDuration(segs)).toBe(5);
    expect(stripDuration([])).toBe(1);
  });

  it("maps source time to the cut timeline and back", () => {
    expect(playheadCutOf(segs, 1)).toBe(1);
    expect(playheadCutOf(segs, 4)).toBe(3);
    expect(playheadCutOf(segs, 2.5)).toBeNull(); // cut out
    expect(sourceAtCut(segs, 3)).toEqual({ t: 4, segId: "b" });
    expect(sourceAtCut(segs, 0.5)).toEqual({ t: 0.5, segId: "a" });
    expect(sourceAtCut([], 1)).toBeNull();
  });

  it("prefers the playing clip at a split point", () => {
    const split: EditorSeg[] = [
      { id: "x", start: 0, end: 2 },
      { id: "y", start: 2, end: 4 },
    ];
    expect(playheadCutOf(split, 2)).toBe(2);
    expect(playheadCutOf(split, 2, "y")).toBe(2);
    // A clip moved before its neighbour: the playing clip decides.
    const moved: EditorSeg[] = [
      { id: "y", start: 2, end: 4 },
      { id: "x", start: 0, end: 2 },
    ];
    expect(playheadCutOf(moved, 2, "x")).toBe(4);
    expect(playheadCutOf(moved, 2)).toBe(0);
  });

  it("splits only inside a clip, 0.1 s from its edges", () => {
    expect(splittableIndex(segs, 1)).toBe(0);
    expect(splittableIndex(segs, 2.05)).toBe(-1);
    expect(splittableIndex(segs, 3.05)).toBe(-1);
    expect(splittableIndex(segs, 2.5)).toBe(-1);
    const next = splitAt(segs, 1, 4.5, 123);
    expect(next.map((s) => [s.id, s.start, s.end])).toEqual([
      ["a", 0, 2],
      ["b-a", 3, 4.5],
      ["b-b-123", 4.5, 6],
    ]);
  });

  it("never deletes the last clip", () => {
    expect(canDelete(segs, "a")).toBe(true);
    expect(canDelete([segs[0]], "a")).toBe(false);
  });

  it("trims within the removed footage and snaps onto a neighbour", () => {
    const bounds = trimBounds(segs, "b", 8);
    expect(bounds).toEqual({ prev: 2, next: 8 });
    // Grow b's start back by 0.5 s (strip seconds: b starts at 2).
    expect(trimTo(segs, "b", "start", 1.5, bounds)[1].start).toBeCloseTo(2.5);
    // Within TRIM_SNAP_S of a's footage: snaps onto it.
    expect(trimTo(segs, "b", "start", 1.1, bounds)[1].start).toBe(2);
    // Shrinking never goes below 0.1 s.
    expect(trimTo(segs, "b", "end", 2.01, bounds)[1].end).toBeCloseTo(3.1);
    // Growing the end stops at the source end.
    expect(trimTo(segs, "b", "end", 9, bounds)[1].end).toBe(8);
  });

  it("zooms between fit and the cap", () => {
    expect(zoomLimits(1000, 20)).toEqual({ fitPps: 50, maxPps: 400 });
    // Very long video: the cap shrinks, never below fit.
    expect(zoomLimits(1000, 3600).maxPps).toBeCloseTo(200_000 / 3600);
    expect(zoomLimits(1000, 10_000).maxPps).toBe(20);
    expect(zoomLimits(300_000, 100).maxPps).toBe(3000);
  });

  it("puts ruler labels at least minLabelPx apart", () => {
    const { marks, labelStep } = rulerMarks(0, 1400, 28, 1400);
    expect(labelStep).toBe(2); // 50 px/s → 2 s = 100 px ≥ 56
    const majors = marks.filter((m) => m.kind === "major").map((m) => m.t);
    expect(majors.slice(0, 4)).toEqual([0, 2, 4, 6]);
    expect(marks.every((m) => m.x === m.t * 50)).toBe(true);
  });
});

describe("UX10: 0.1 s ruler marks, precise trims, the frame grid, reordering", () => {
  it("draws 0.1 s and 0.5 s marks once they are 6 px apart; labels keep their step", () => {
    expect(tickShown("tenth", 59)).toBe(false);
    expect(tickShown("tenth", 60)).toBe(true);
    expect(tickShown("half", 12)).toBe(true);
    expect(tickShown("half", 11)).toBe(false);
    expect(tickShown("major", 1)).toBe(true);
    // 80 px/s on a phone: every 0.1 s mark is there, the labels every second
    const { marks, labelStep } = rulerMarks(0, 800, 10, 358, 48);
    expect(labelStep).toBe(1);
    const shown = marks.filter((m) => tickShown(m.kind, 80));
    expect(shown.filter((m) => m.t < 1).map((m) => m.t)).toEqual([0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]);
    // only the visible window (+100 px) is generated
    expect(Math.max(...marks.map((m) => m.x))).toBeLessThanOrEqual(358 + 100);
  });

  it("trims move the edge on a 0.01 s grid and keep a snapped edge exact", () => {
    const clips: EditorSeg[] = [
      { id: "a", start: 0, end: 2 },
      { id: "b", start: 3.123, end: 6 },
    ];
    const bounds = trimBounds(clips, "b", 10);
    expect(roundToStep(3.4749999)).toBe(3.47);
    expect(roundToStep(3.475)).toBe(3.48);
    // drag b's start handle to 2.5373 s of the strip → source 3.123 + (2.5373 - 2) = 3.6603
    const out = trimToStep(clips, "b", "start", 2.5373, bounds);
    expect(out[1].start).toBe(3.66);
    // snapped onto clip a's footage: exactly a's end, not rounded
    expect(trimToStep(clips, "b", "start", 0.95, bounds)[1].start).toBe(2);
    // end handle: 0.01 grid, clamped to the source end
    expect(trimToStep(clips, "b", "end", 2 + 4.0049, trimBounds(clips, "b", 7.5))[1].end).toBe(7.13);
    expect(trimToStep(clips, "b", "end", 50, trimBounds(clips, "b", 7.234))[1].end).toBe(7.234);
  });

  it("a drag back onto the step an off-grid edge started on gives that edge back: nothing to commit", () => {
    // (cuts sit off the 0.01 s grid: b's start at 17.063 s, a's end at 13.656 s)
    const clips: EditorSeg[] = [
      { id: "a", start: 7.322, end: 13.656 },
      { id: "b", start: 17.063, end: 20.84 },
    ];
    const bounds = trimBounds(clips, "b", 30);
    // b's start sits at 6.334 s of the strip: back there (a hair off, or
    // within half a step) it is the same edge, not the grid's 17.06
    for (const at of [6.334 + 1e-9, 6.331, 6.336]) {
      expect(trimToStep(clips, "b", "start", at, bounds, { minLen: 0 })[1].start).toBe(17.063);
    }
    // a step away it moves on the grid as before
    expect(trimToStep(clips, "b", "start", 6.344, bounds, { minLen: 0 })[1].start).toBe(17.07);
    expect(trimToStep(clips, "b", "start", 6.324, bounds, { minLen: 0 })[1].start).toBe(17.05);
    // the same for an end
    const aBounds = trimBounds(clips, "a", 30);
    expect(trimToStep(clips, "a", "end", 6.334 - 1e-9, aBounds, { minLen: 0 })[0].end).toBe(13.656);
    expect(trimToStep(clips, "a", "end", 6.354, aBounds, { minLen: 0 })[0].end).toBe(13.68);
  });

  it("puts a released edge exactly on frame k / fps, the one both exports cut at (review 13)", () => {
    for (const stored of [24, 25, 29.97, 30, 59.94, 60]) {
      const fps = exactFps(stored);
      for (let k = 0; k < 400; k++) {
        const t = roundToStep(k * 0.0137 + 0.004);
        const e = frameEdge(t, stored);
        const frame = Math.round(t * fps);
        // exactly k / fps, through JSON as well (the server keeps it)
        expect(e).toBe(frame / fps);
        expect(JSON.parse(JSON.stringify(e))).toBe(e);
        // v2 (captions_v2.clip_plan): the nearest frame
        expect(Math.round(e * fps)).toBe(frame);
        // v1, MoviePy read frame by frame: int(fps * t + 1e-5)
        expect(Math.floor(e * fps + 1e-5)).toBe(frame);
        // never more than half a frame from what was shown
        expect(Math.abs(e - t)).toBeLessThanOrEqual(0.5 / fps + 1e-9);
      }
    }
    expect(exactFps(29.97)).toBe(30000 / 1001);
    expect(exactFps(23.976)).toBe(24000 / 1001);
    expect(exactFps(59.94)).toBe(60000 / 1001);
    expect(exactFps(30.0004)).toBe(30);
    expect(exactFps(12.5)).toBe(12.5);
    expect(frameEdge(3.47, null)).toBe(3.47);
    expect(frameEdge(0.01, 30)).toBe(0);
    const clips: EditorSeg[] = [
      { id: "a", start: 0, end: 2 },
      { id: "b", start: 3.47, end: 6.11 },
    ];
    const b = trimBounds(clips, "b", 10);
    expect(snapTrimToFrame(clips, "b", "start", b, 30)[1].start).toBe(104 / 30);
    expect(snapTrimToFrame(clips, "b", "end", b, 30)[1].end).toBe(183 / 30);
    expect(snapTrimToFrame(clips, "b", "start", b, null)).toBe(clips);
    // an edge on the neighbour's footage stays exact
    const joined: EditorSeg[] = [clips[0], { id: "b", start: 2, end: 6.11 }];
    expect(snapTrimToFrame(joined, "b", "start", trimBounds(joined, "b", 10), 30)[1].start).toBe(2);
  });

  it("lists the frame grid (k / fps) inside a range", () => {
    expect(frameTimes(1, 1.1, 30).map((x) => +x.toFixed(4))).toEqual([1, 1.0333, 1.0667, 1.1]);
    expect(frameTimes(0.01, 0.05, 25)).toEqual([0.04]);
    expect(frameTimes(0, 100, 30, 10)).toHaveLength(10);
    expect(frameTimes(1, 0, 30)).toEqual([]);
    // an edge rounded to 0.01 is never more than half a frame from the frame the v2 export picks
    for (const t of [3.47, 0.01, 12.35, 7.99]) {
      const f = Math.round(t * 30) / 30;
      expect(Math.abs(f - t)).toBeLessThanOrEqual(0.5 / 30 + 1e-9);
    }
  });

  it("the trim grid is counted from the visible window: the end handle of a long clip has it (review 3/10)", () => {
    // a 30 s clip (10–40 s source) at strip 5 s, 30 fps, magnified around its end handle
    const clip = { left: 5, start: 10, end: 40 };
    const lo = 5 + 29.6;
    const hi = 5 + 30.4;
    const end = trimFrameGrid(clip, "end", lo, hi, 30);
    expect(end.length).toBeGreaterThanOrEqual(23);
    expect(Math.min(...end)).toBeGreaterThanOrEqual(lo - 1e-9);
    expect(Math.max(...end)).toBeLessThanOrEqual(hi + 1e-9);
    // the handle itself (strip 35 = source 40) is a grid line
    expect(end.some((x) => Math.abs(x - 35) < 1e-9)).toBe(true);
    // 60 fps, past the end: what a trim grows into (up to 2 s)
    const grow = trimFrameGrid(clip, "end", 5 + 31, 5 + 31.5, 60);
    expect(grow.length).toBe(31);
    expect(trimFrameGrid(clip, "end", 5 + 32.5, 5 + 33, 60)).toEqual([]);
    // the start handle: 2 s before the clip, none after the window
    const start = trimFrameGrid(clip, "start", 4, 5.5, 30);
    expect(Math.min(...start)).toBeCloseTo(4, 9);
    expect(Math.max(...start)).toBeCloseTo(5.5, 9);
    // the old cap counted from the clip start: nothing here
    const capped = frameTimes(10, 42, 30, 600).map((f) => 5 + (f - 10)).filter((x) => x >= lo && x <= hi);
    expect(capped).toEqual([]);
  });

  it("moves a clip to a drop index; the others make room", () => {
    const clips: EditorSeg[] = [
      { id: "a", start: 0, end: 2 },
      { id: "b", start: 3, end: 4 },
      { id: "c", start: 5, end: 8 },
    ];
    // a's centre dragged to 2.6 s: past b's middle (0.5 s), before c's (2.5 s)
    expect(dropIndex(clips, "a", 2.6)).toBe(2);
    expect(moveSeg(clips, "a", 2).map((s) => s.id)).toEqual(["b", "c", "a"]);
    expect(dropIndex(clips, "a", 0.4)).toBe(0);
    expect(moveSeg(clips, "a", 0)).toBe(clips); // stays: same array, no undo step
    expect(dropIndex(clips, "c", 0.2)).toBe(0);
    expect(moveSeg(clips, "c", 0).map((s) => s.id)).toEqual(["c", "a", "b"]);
    expect(moveSeg(clips, "zz", 1)).toBe(clips);
    // a disabled clip has no place in the layout
    const withOff = [...clips.slice(0, 1), { id: "x", start: 9, end: 9.5, disabled: true }, ...clips.slice(1)];
    expect(dropIndex(withOff, "c", 2.4)).toBe(2);
  });
});

describe("the trim flow round (owner: length changes must feel direct)", () => {
  const three: EditorSeg[] = [
    { id: "a", start: 0, end: 4 },
    { id: "b", start: 6, end: 10 },
    { id: "c", start: 14, end: 18 },
  ];
  const bounds = trimBounds(three, "b", 20);

  it("the ripple round: a trim is drawn as it will be committed — the clips after it move with the edge", () => {
    // without a trim: end to end
    expect(stripLayout(three).map((x) => [x.left, x.width])).toEqual([
      [0, 4],
      [4, 4],
      [8, 4],
    ]);
    const rest = stripLayout(three);
    /** Where the dock draws each clip: the press's layout, the clips after the trimmed one moved by the shift. */
    const drawn = (next: EditorSeg[]) => {
      const { shift, after } = trimRipple(three, next, "b");
      return rest.map((c) => ({ id: c.seg.id, left: c.left + (after.has(c.seg.id) ? shift : 0) }));
    };
    // the end handle, shortened and extended: its edge at the finger, clip c right after it
    for (const finger of [7.5, 6, 9, 10]) {
      const next = trimTo(three, "b", "end", finger, bounds);
      const b = stripLayout(next).find((x) => x.seg.id === "b")!;
      expect(b.left + b.width).toBeCloseTo(finger, 9);
      const at = drawn(next);
      // c follows b's end: no overlap, no gap — what the release lays out
      expect(at.find((x) => x.id === "c")!.left).toBeCloseTo(finger, 9);
      expect(at.map((x) => x.left)).toEqual(stripLayout(next).map((x) => x.left));
      expect(at.find((x) => x.id === "a")!.left).toBe(0);
    }
    // the start handle (the finger at press-time strip seconds 4 + f): b
    // grows or shrinks at its start; drawn as committed, c moves by the change
    // of b's length and the strip scrolls by as much (trimView.trimScroll),
    // so on screen b's right edge and c stay and its left edge is at the finger
    for (const f of [-1, -0.5, 0.5, 1]) {
      const next = trimTo(three, "b", "start", 4 + f, bounds);
      const shift = trimShift(three, next, "b");
      expect(shift).toBeCloseTo(-f, 9);
      const lay = stripLayout(next);
      const b = lay.find((x) => x.seg.id === "b")!;
      expect(b.left).toBe(4);
      // on screen (strip seconds minus the scroll the shift adds): left edge at the finger, right edge where it was
      expect(b.left - shift).toBeCloseTo(4 + f, 9);
      expect(b.left + b.width - shift).toBeCloseTo(8, 9);
      expect(lay.find((x) => x.seg.id === "c")!.left - shift).toBeCloseTo(8, 9);
      expect(drawn(next).map((x) => x.left)).toEqual(lay.map((x) => x.left));
    }
  });

  it("the ripple's clips: those after the trimmed one, for the first, last and only clip too", () => {
    expect([...trimRipple(three, three, "a").after]).toEqual(["b", "c"]);
    expect([...trimRipple(three, three, "b").after]).toEqual(["c"]);
    expect([...trimRipple(three, three, "c").after]).toEqual([]);
    expect(trimRipple(three, three, "b").shift).toBe(0);
    const only: EditorSeg[] = [{ id: "x", start: 2, end: 5 }];
    expect([...trimRipple(only, only, "x").after]).toEqual([]);
    const longer = trimTo(only, "x", "end", 4, trimBounds(only, "x", 10));
    expect(trimShift(only, longer, "x")).toBeCloseTo(1, 9);
    // a disabled clip has no place in the strip: not moved, not counted
    const withOff: EditorSeg[] = [three[0], { id: "off", start: 4.5, end: 5, disabled: true }, three[1], three[2]];
    expect([...trimRipple(withOff, withOff, "a").after]).toEqual(["b", "c"]);
    // the first clip's end extended: every other clip moves along, end to end
    const first = trimTo(three, "a", "end", 5, trimBounds(three, "a", 20));
    const { shift, after } = trimRipple(three, first, "a");
    expect(shift).toBeCloseTo(1, 9);
    expect(stripLayout(three).map((c) => c.left + (after.has(c.seg.id) ? shift : 0))).toEqual(stripLayout(first).map((c) => c.left));
    // the last clip's start: nothing after it moves (its scroll does the rest)
    const last = trimTo(three, "c", "start", 7, trimBounds(three, "c", 20));
    expect(trimRipple(three, last, "c").after.size).toBe(0);
    expect(trimShift(three, last, "c")).toBeCloseTo(1, 9);
  });

  it("a long edit opens showing its first minute; a short one at Fit (owner request)", () => {
    // desktop strip 1400 px: 60 s fill it
    expect(openingPps(1400, 218, 60)).toBeCloseTo(1400 / 60, 9);
    expect(openingPps(358, 610, 60)).toBeCloseTo(358 / 60, 9);
    // 60 s or less: Fit (0), as before
    expect(openingPps(1400, 60, 60)).toBe(0);
    expect(openingPps(1400, 30, 60)).toBe(0);
    expect(openingPps(1400, 218, null)).toBe(0);
  });
});


describe("round 2: trims that remove, a zoom-scaled snap (state-3, drag-13)", () => {
  const three: EditorSeg[] = [
    { id: "a", start: 0, end: 2 },
    { id: "b", start: 3, end: 6 },
    { id: "c", start: 7, end: 9 },
  ];

  it("the neighbour snap is a few px on screen, not a fixed 0.3 s", () => {
    expect(snapRadiusS(400)).toBeCloseTo(0.02);
    expect(snapRadiusS(10)).toBe(0.3); // capped
    const bounds = trimBounds(three, "b", 9);
    // 400 px/s, b's start pulled back to source 2.25 (strip 1.25): 0.25 s of
    // the 1 s gap before it stays (the fixed 0.3 s snapped it onto a's end)
    expect(trimTo(three, "b", "start", 1.25, bounds, { snapS: snapRadiusS(400) })[1].start).toBeCloseTo(2.25);
    expect(trimTo(three, "b", "start", 1.25, bounds)[1].start).toBe(2);
    // within a few px of the neighbour's footage: onto it
    expect(trimTo(three, "b", "start", 1.01, bounds, { snapS: snapRadiusS(400) })[1].start).toBe(2);
  });

  it("dragged all the way, the clip goes — one commit, no 0.1 s blip", () => {
    const bounds = trimBounds(three, "b", 9);
    // the v2 dock lets it shrink to nothing while dragging
    const dragged = trimToStep(three, "b", "end", 2 + 0.05, bounds, { minLen: 0 });
    expect(dragged[1].end - dragged[1].start).toBeLessThan(MIN_CLIP_S);
    expect(trimRemoves(dragged, "b")).toBe(true);
    expect(releasedTrim(dragged, "b", "end").map((x) => x.id)).toEqual(["a", "c"]);
    // past the other edge: the same
    const past = trimToStep(three, "b", "start", 2 + 9, bounds, { minLen: 0 });
    expect(releasedTrim(past, "b", "start").map((x) => x.id)).toEqual(["a", "c"]);
    // a clip left at MIN_CLIP_S or more stays as it is
    const ok = trimToStep(three, "b", "end", 2 + 0.2, bounds, { minLen: 0 });
    expect(releasedTrim(ok, "b", "end")).toBe(ok);
    // the last clip never goes: it stays at MIN_CLIP_S
    const only: EditorSeg[] = [{ id: "x", start: 1, end: 5 }];
    const tiny = trimToStep(only, "x", "end", 0.02, trimBounds(only, "x", 9), { minLen: 0 });
    const kept = releasedTrim(tiny, "x", "end");
    expect(kept).toHaveLength(1);
    expect(kept[0].end - kept[0].start).toBeCloseTo(MIN_CLIP_S);
  });

  it("the frame snap never takes a kept clip under MIN_CLIP_S", () => {
    // end trim: 0.155 s kept (no "Remove clip"); the nearest frame (3.6)
    // would leave 0.145 s and the release would delete it
    const a: EditorSeg[] = [
      { id: "a", start: 0, end: 2 },
      { id: "b", start: 3.455, end: 3.61 },
      { id: "c", start: 7, end: 9 },
    ];
    const ab = trimBounds(a, "b", 10);
    const endSnap = snapTrimToFrame(a, "b", "end", ab, 30, MIN_CLIP_S);
    expect(endSnap[1].end).toBe(109 / 30);
    expect(endSnap[1].end - endSnap[1].start).toBeGreaterThanOrEqual(MIN_CLIP_S);
    expect(releasedTrim(endSnap, "b", "end").map((x) => x.id)).toEqual(["a", "b", "c"]);
    // start trim: 0.154 s kept; the nearest frame (146 / 30) would leave 0.143 s
    const s: EditorSeg[] = [
      { id: "a", start: 0, end: 2 },
      { id: "b", start: 4.856, end: 5.01 },
      { id: "c", start: 7, end: 9 },
    ];
    const startSnap = snapTrimToFrame(s, "b", "start", trimBounds(s, "b", 10), 30, MIN_CLIP_S);
    expect(startSnap[1].start).toBe(145 / 30);
    expect(startSnap[1].end - startSnap[1].start).toBeGreaterThanOrEqual(MIN_CLIP_S);
    expect(releasedTrim(startSnap, "b", "start").map((x) => x.id)).toEqual(["a", "b", "c"]);
    // a bound before that frame wins: the edge stays at the bound, the clip still kept
    const bound = { ...ab, next: 3.62 };
    const atBound = snapTrimToFrame(a, "b", "end", bound, 30, MIN_CLIP_S);
    expect(atBound[1].end).toBe(3.62);
    expect(releasedTrim(atBound, "b", "end").map((x) => x.id)).toEqual(["a", "b", "c"]);
    // a nearest frame that keeps MIN_CLIP_S is still the nearest frame
    const roomy: EditorSeg[] = [a[0], { id: "b", start: 3.47, end: 3.63 }, a[2]];
    expect(snapTrimToFrame(roomy, "b", "end", trimBounds(roomy, "b", 10), 30, MIN_CLIP_S)[1].end).toBe(109 / 30);
  });

  it("trimStop: where the trim itself stops a shortening edge (the edge scroll's limit)", () => {
    const keep = MIN_CLIP_S + 0.5 / 30;
    const list = (b: { start: number; end: number }): EditorSeg[] => [
      { id: "a", start: 0, end: 2 },
      { id: "b", ...b },
      { id: "c", start: 40, end: 50 },
    ];
    const stopOf = (segs: EditorSeg[], mode: "start" | "end") => trimStop(segs, "b", mode, trimBounds(segs, "b", 60), { minLen: keep });
    // end: start + keep (21.9067) rounds up to 21.91 — the trim stops there,
    // not at start + keep, so a scroll measured against that never ended
    const up = list({ start: 21.74, end: 29.304 });
    expect(stopOf(up, "end")).toBe(21.91);
    const far = trimToStep(up, "b", "end", -1e6, trimBounds(up, "b", 60), { minLen: keep })[1];
    expect(far.end).toBe(stopOf(up, "end"));
    // rounding towards the clip would make it shorter: exactly start + keep
    const down = list({ start: 21.748, end: 29.304 });
    expect(stopOf(down, "end")).toBeCloseTo(21.748 + keep, 9);
    // start: end - keep (4.8433) rounds down to 4.84, away from the clip
    expect(stopOf(list({ start: 3, end: 5.01 }), "start")).toBe(4.84);
    // end - keep (4.8383) would round up into the clip: exactly end - keep
    expect(stopOf(list({ start: 3, end: 5.005 }), "start")).toBeCloseTo(5.005 - keep, 9);
    // a press-time edge within half a step of it: the trim keeps that edge
    expect(stopOf(list({ start: 21.74, end: 21.913 }), "end")).toBe(21.913);
    expect(trimStop(up, "x", "end", trimBounds(up, "x", 60), { minLen: keep })).toBeNull();
  });

  it("a split never leaves a piece under MIN_CLIP_S (v2)", () => {
    expect(splittableIndex(three, 3.12, MIN_CLIP_S)).toBe(-1);
    expect(splittableIndex(three, 3.16, MIN_CLIP_S)).toBe(1);
  });
});

describe("seamTapClip (phone-tiny-seam)", () => {
  it("a tap on the seam next to clips big enough to tap: the seam (Restore)", () => {
    expect(seamTapClip(100, 102, 40, 60, 24)).toBeNull();
    expect(seamTapClip(105, 102, 40, 60, 24)).toBeNull();
  });
  it("the tiny-clip rule only on the tiny clip's side of the line", () => {
    // tiny clip after the seam: its 3 px part selects it, the big side is the seam
    expect(seamTapClip(103.5, 102, 80, 12, 24)).toBe("next");
    expect(seamTapClip(95, 102, 80, 12, 24)).toBeNull();
    // tiny clip before it
    expect(seamTapClip(101, 102, 6, 80, 24)).toBe("prev");
    expect(seamTapClip(110, 102, 6, 80, 24)).toBeNull();
    // between two tiny clips: the side the tap is on
    expect(seamTapClip(101, 102, 6, 9, 24)).toBe("prev");
    expect(seamTapClip(103, 102, 6, 9, 24)).toBe("next");
  });
  it("a tap on the line itself (a click's whole-px x next to a fractional line) is the seam, even between tiny clips", () => {
    expect(seamTapClip(77, 77.06, 2, 22, 12)).toBeNull();
    expect(seamTapClip(102.4, 102, 6, 9, 24)).toBeNull();
    expect(seamTapClip(103, 102, 6, 9, 24)).toBe("next");
  });
  it("a phone's core: a finger lands a few px off the glyph it aims at — within 2.5 px of the line, the seam whatever its neighbours", () => {
    // between two 2 px clips (the opening zoom of a long edit)
    for (const dx of [-2.4, -1.5, 0, 1.5, 2.4]) expect(seamTapClip(102 + dx, 102, 2, 2, 12, 2.5)).toBeNull();
    // the gap's last half px, right at the tiny clip: the clip
    expect(seamTapClip(104.7, 102, 80, 2, 12, 2.5)).toBe("next");
    expect(seamTapClip(99.3, 102, 2, 80, 12, 2.5)).toBe("prev");
    // a clip big enough to tap: the seam on that side, any distance
    expect(seamTapClip(110, 102, 2, 80, 12, 2.5)).toBeNull();
  });
  it("the desktop's threshold is its own (10 px)", () => {
    expect(seamTapClip(103, 102, 80, 18, 10)).toBeNull();
    expect(seamTapClip(103, 102, 80, 8, 10)).toBe("next");
  });
});
