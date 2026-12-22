import { describe, expect, it } from "vitest";
import { niceTop, peakIndex } from "./chart";

describe("the cost chart's scale", () => {
  it("ends at a plain number that holds the highest day", () => {
    const tops = [
      [5.18, 6], [3.42, 4], [1, 1], [1.01, 2], [9.72, 10], [10, 10], [10.5, 20], [47.1, 60], [114.1, 200], [1242.72, 2000], [0.03, 0.04], [0.3, 0.4], [0.07, 0.08],
    ];
    for (const [max, top] of tops) expect(niceTop(max), String(max)).toBe(top);
  });

  it("always holds the highest day, and its half is a plain number", () => {
    for (let max = 0.01; max < 5000; max *= 1.07) {
      const top = niceTop(max);
      expect(top).toBeGreaterThanOrEqual(max * (1 - 1e-9));
      expect(top).toBeLessThanOrEqual(max * 2.0001);
      // One digit and zeros: 3, 0.5, 200.
      expect(Number((top / 2).toPrecision(1)), String(max)).toBeCloseTo(top / 2, 9);
    }
  });

  it("is nothing without costs", () => {
    for (const none of [0, -1, NaN, Infinity]) expect(niceTop(none)).toBe(0);
  });
});

describe("peakIndex", () => {
  it("finds the highest day, the latest of equal ones", () => {
    expect(peakIndex([0, 3, 1, 3, 2])).toBe(3);
    expect(peakIndex([0, 0])).toBe(-1);
    expect(peakIndex([])).toBe(-1);
  });
});
