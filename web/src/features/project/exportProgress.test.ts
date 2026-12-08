import { describe, expect, it } from "vitest";
import { exportEta, exportPercent, exportTimeLeft } from "./exportProgress";

describe("exportEta: measured at 1080p on production", () => {
  it("fits the measured exports within a few seconds", () => {
    for (const [cut, took] of [
      [26, 23],
      [51.46, 25],
      [157.51, 37],
      [526.11, 51],
    ] as const)
      expect(Math.abs(exportEta("1080", cut) - took), `${cut} s`).toBeLessThanOrEqual(3);
    expect(exportEta(null, 60)).toBe(exportEta("1080", 60));
  });
  it("720p a little shorter, 4K much longer; never under the fixed part", () => {
    expect(exportEta("720", 120)).toBeLessThan(exportEta("1080", 120));
    expect(exportEta("2160", 120)).toBeGreaterThan(3 * exportEta("1080", 120) - 40);
    expect(exportEta("1080", 0)).toBe(20);
    expect(exportEta("1080", Number.NaN)).toBe(20);
  });
});

describe("exportPercent: time against the estimate, never past 99", () => {
  it("10 % at the start, 95 % at the estimate, then slowly towards 97 %", () => {
    expect(exportPercent({ server: 1, elapsed: 0, eta: 40 })).toBe(10);
    expect(exportPercent({ server: 10, elapsed: 20, eta: 40 })).toBe(52);
    expect(exportPercent({ server: 10, elapsed: 40, eta: 40 })).toBe(95);
    const late = exportPercent({ server: 10, elapsed: 400, eta: 40 })!;
    expect(late).toBeGreaterThanOrEqual(96);
    expect(late).toBeLessThanOrEqual(97);
  });
  it("the server's own percent where it is higher; whole; 99 at most", () => {
    expect(exportPercent({ server: 70.6, elapsed: 2, eta: 40 })).toBe(70);
    expect(exportPercent({ server: 100, elapsed: 2, eta: 40 })).toBe(99);
  });
  it("nothing before it runs, unless the server says something", () => {
    expect(exportPercent({ server: null, elapsed: null, eta: 40 })).toBeNull();
    expect(exportPercent({ server: 0, elapsed: null, eta: 40 })).toBeNull();
    expect(exportPercent({ server: 2, elapsed: null, eta: 40 })).toBe(2);
  });
  it("grows with time: never lower a second later", () => {
    let last = 0;
    for (let s = 0; s <= 300; s += 1) {
      const p = exportPercent({ server: 10, elapsed: s, eta: 37 })!;
      expect(p).toBeGreaterThanOrEqual(last);
      last = p;
    }
  });
});

describe("exportTimeLeft", () => {
  it("minutes, then under a minute, then almost, then slow past twice the estimate", () => {
    expect(exportTimeLeft(0, 240)).toEqual({ kind: "minutes", n: 4 });
    expect(exportTimeLeft(100, 240)).toEqual({ kind: "minutes", n: 3 });
    expect(exportTimeLeft(10, 40)).toEqual({ kind: "underMinute" });
    expect(exportTimeLeft(38, 40)).toEqual({ kind: "almost" });
    expect(exportTimeLeft(79, 40)).toEqual({ kind: "almost" });
    expect(exportTimeLeft(80, 40)).toEqual({ kind: "slow" });
    expect(exportTimeLeft(null, 40)).toBeNull();
  });
});
