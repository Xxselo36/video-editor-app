import { describe, expect, it } from "vitest";
import type { JobStatus } from "@/features/jobs/types";
import { exportEta, exportPercent, exportTimeLeft, readExport, type ExportMemory } from "./exportProgress";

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

describe("readExport: the page's memory of one export", () => {
  const NONE: ExportMemory = { seenRun: null, lastServer: null, highest: null };
  // A 60 s cut at 1080p (eta about 27 s); render_started_at in seconds, as the server sends it.
  const job = (o: Partial<JobStatus> = {}): JobStatus =>
    ({ id: "j", status: "processing", renders_ok: 0, progress: 10, edit_segments: [{ start: 0, end: 60 }], ...o }) as JobStatus;
  /** Polls once a second from `from` to `to` (s), each answer from `at(t)`; the percents shown. */
  function watch(at: (t: number) => JobStatus, from: number, to: number, mem0 = NONE) {
    let mem = mem0;
    const shown: (number | null)[] = [];
    for (let t = from; t <= to; t++) {
      const r = readExport(mem, at(t), 1_000_000 + t * 1000);
      shown.push(r.pct);
      mem = r.next;
    }
    return { shown, mem };
  }
  const T0 = 1_000; // the server's clock in seconds: 1_000_000 ms

  it("render_started_at a few seconds after the page saw it run: the percent never steps back nor stalls", () => {
    // The worker writes its start 4 s after the export shows as running (and its clock is 4 s on).
    const { shown } = watch((t) => job({ render_started_at: t < 4 ? null : T0 + 4 }), 0, 12);
    for (let i = 1; i < shown.length; i++) expect(shown[i]!, `second ${i}`).toBeGreaterThan(shown[i - 1]!);
    expect(shown[0]).toBe(10);
  });
  it("also when render_started_at is a little before the page saw it run", () => {
    const { shown } = watch((t) => job({ render_started_at: t < 2 ? null : T0 - 1 }), 0, 10);
    for (let i = 1; i < shown.length; i++) expect(shown[i]!).toBeGreaterThan(shown[i - 1]!);
  });
  it("a worker retry (a new render_started_at) starts over at 10 %", () => {
    const first = watch(() => job({ render_started_at: T0 }), 0, 15);
    expect(first.shown.at(-1)!).toBeGreaterThan(50);
    const retry = watch(() => job({ render_started_at: T0 + 16 }), 16, 18, first.mem);
    expect(retry.shown).toEqual([10, expect.any(Number), expect.any(Number)]);
    expect(retry.shown[2]!).toBeLessThan(20);
  });
  it("waiting in line: no percent; once it ends the memory is gone", () => {
    const r = readExport(NONE, job({ stage: "queued", render_started_at: null }), 0);
    expect(r).toMatchObject({ pct: null, left: null, queued: true });
    const run = watch(() => job({ render_started_at: T0 }), 0, 5);
    expect(readExport(run.mem, job({ status: "done" }), 1_010_000).next).toEqual(NONE);
    expect(readExport(run.mem, null, 1_010_000).next).toEqual(NONE);
  });
});
