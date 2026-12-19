// A project Cleo works on (./workProgress): the percent on its row's frame
// and in its Vorschau (the server's progress, whole, never stepping back
// on screen), and the time left under it (from the analysis' start).
import { beforeAll, beforeEach, describe, expect, it } from "vitest";
import { LANGS, loadLang, translate, type Lang, type TFn } from "@/i18n";
import {
  _resetWork,
  ESTIMATE_CAP,
  estimatePercent,
  higherPercent,
  notePercent,
  noteRunning,
  noteShown,
  queueLine,
  seenPercent,
  seenRunning,
  seenShown,
  shownPercent,
  timeLeft,
  wholePercent,
  workLine,
} from "./workProgress";

type Picture = { width: number; height: number; fps: number };
const tEn: TFn = (key, vars) => translate("en", key, vars);
const tDe: TFn = (key, vars) => translate("de", key, vars);

beforeAll(async () => {
  expect(await loadLang("de")).toBe(true);
});

describe("wholePercent: the server's progress as the percent to show", () => {
  it("rounds down to a whole percent", () => {
    expect(wholePercent(42)).toBe(42);
    expect(wholePercent(42.9)).toBe(42);
    expect(wholePercent(1)).toBe(1);
    expect(wholePercent(96.4)).toBe(96);
  });

  it("stays at 99 until the job is ready", () => {
    expect(wholePercent(99.7)).toBe(99);
    expect(wholePercent(100)).toBe(99);
    expect(wholePercent(250)).toBe(99);
  });

  it("none before the server reports progress: never a made-up 0 %", () => {
    expect(wholePercent(0)).toBeNull();
    expect(wholePercent(0.6)).toBeNull();
    expect(wholePercent(-5)).toBeNull();
    expect(wholePercent(undefined)).toBeNull();
    expect(wholePercent(null)).toBeNull();
    expect(wholePercent(Number.NaN)).toBeNull();
    expect(wholePercent(Number.POSITIVE_INFINITY)).toBeNull();
    expect(wholePercent("42")).toBeNull();
  });
});

describe("the highest percent seen of each job", () => {
  beforeEach(() => _resetWork());

  it("higherPercent: the higher of what was seen and the new progress", () => {
    expect(higherPercent(null, 30)).toBe(30);
    expect(higherPercent(30, 55.5)).toBe(55);
    expect(higherPercent(55, 30)).toBe(55);
    // No progress now (unknown, 0): what was seen stays.
    expect(higherPercent(55, 0)).toBe(55);
    expect(higherPercent(55, undefined)).toBe(55);
    expect(higherPercent(null, 0)).toBeNull();
  });

  it("never goes back for a job, also when a retry on the server starts it at 1 again", () => {
    expect(seenPercent("a")).toBeNull();
    notePercent("a", 10);
    notePercent("a", 62.4);
    expect(seenPercent("a")).toBe(62);
    // The analysis' next pass counts from its own start (42), the cleanup
    // reports 85 after a transcript at 89: the number stands.
    notePercent("a", 42);
    expect(seenPercent("a")).toBe(62);
    // A new attempt (the worker's retry) begins at 1.
    notePercent("a", 1);
    notePercent("a", 0);
    expect(seenPercent("a")).toBe(62);
    notePercent("a", 85);
    expect(seenPercent("a")).toBe(85);
    notePercent("a", 100);
    expect(seenPercent("a")).toBe(99);
  });

  it("each job has its own", () => {
    notePercent("a", 70);
    notePercent("b", 5);
    expect(seenPercent("a")).toBe(70);
    expect(seenPercent("b")).toBe(5);
    // Nothing reported: nothing kept.
    notePercent("c", 0);
    expect(seenPercent("c")).toBeNull();
  });
});

describe("the percent shown while the analysis runs: the server's or the time's, whichever is higher", () => {
  beforeEach(() => _resetWork());
  const T0 = Date.UTC(2026, 11, 8, 10, 0, 0);
  // A video of 1:45 (1080p, or a picture not known): its analysis should
  // take round(25 + 0.43 × 105) = 70 s.
  const est = (seconds: number, duration: number | null = 105) =>
    estimatePercent({ duration, startedAt: T0, now: T0 + seconds * 1000 });

  it("begins at 3 % when the analysis starts", () => {
    expect(est(0)).toBe(3);
    // A clock a little behind the server's start: still the start.
    expect(est(-5)).toBe(3);
  });

  it("moves on steadily in the middle, slower and slower", () => {
    const seen = [5, 10, 20, 30, 35, 45, 60, 70].map((s) => est(s)!);
    expect(seen).toEqual([...seen].sort((a, b) => a - b));
    expect(new Set(seen).size).toBe(seen.length);
    expect(est(10)).toBe(20);
    expect(est(35)).toBe(50);
    // Each step of 10 s adds less than the one before.
    const steps = [0, 10, 20, 30, 40, 50, 60, 70].map((s) => est(s)!);
    const gains = steps.slice(1).map((v, i) => v - steps[i]);
    for (let i = 1; i < gains.length; i++) expect(gains[i]).toBeLessThanOrEqual(gains[i - 1] + 1);
  });

  it("past the estimate it goes on slowly, never over its cap", () => {
    expect(est(70)).toBe(72);
    expect(est(140)).toBe(86);
    expect(est(3600)).toBeLessThanOrEqual(ESTIMATE_CAP);
    expect(est(3600)).toBeGreaterThanOrEqual(ESTIMATE_CAP - 1);
  });

  it("none without an estimate: the length unknown, or waiting in line", () => {
    expect(est(30, null)).toBeNull();
    expect(est(30, 0)).toBeNull();
    expect(estimatePercent({ duration: 180, startedAt: null, now: T0 })).toBeNull();
  });

  it("a heavier picture moves slower: 5 min of 4K60 (about 675 s) against 5 min of 1080p (about 154 s)", () => {
    const at = (seconds: number, picture: { width: number; height: number; fps: number } | null) =>
      estimatePercent({ duration: 300, picture, startedAt: T0, now: T0 + seconds * 1000 })!;
    const uhd60 = { width: 3840, height: 2160, fps: 60 };
    // Half of each one's estimate: the same percent.
    expect(at(77, null)).toBe(50);
    expect(at(337.5, uhd60)).toBe(50);
    expect(at(77, uhd60)).toBeLessThan(at(77, null));
    expect(at(77, { width: 1080, height: 1920, fps: 30 })).toBe(at(77, null));
  });

  it("the server's own percent once it is ahead of the estimate", () => {
    expect(shownPercent(null, 1, est(30))).toBe(est(30));
    expect(shownPercent(null, 95.4, est(30))).toBe(95);
    expect(shownPercent(null, 100, est(30))).toBe(99);
    // No estimate: the server's, as before (none before it reports).
    expect(shownPercent(null, 42, null)).toBe(42);
    expect(shownPercent(null, 0, null)).toBeNull();
  });

  it("never lower than what was shown before", () => {
    // The page's clock was ahead, or the server's percent was: it stands.
    expect(shownPercent(60, 2, est(10))).toBe(60);
    noteShown("a", 60);
    noteShown("a", 20);
    noteShown("a", null);
    expect(seenShown("a")).toBe(60);
    noteShown("a", 61);
    expect(seenShown("a")).toBe(61);
    expect(seenShown("b")).toBeNull();
  });

  it("a page loaded again shows what it showed before, counted from the server's start", () => {
    const before = shownPercent(seenShown("a"), 2, est(45));
    noteShown("a", before);
    _resetWork();
    expect(seenShown("a")).toBeNull();
    expect(shownPercent(seenShown("a"), 2, est(45))).toBe(before);
    expect(shownPercent(seenShown("a"), 2, est(50))).toBeGreaterThan(before!);
  });
});

describe("the time left", () => {
  const T0 = Date.UTC(2026, 11, 5, 10, 0, 0);
  /** `seconds` after the analysis began, the percent shown `percent`. */
  const at = (duration: number | null, seconds: number, percent: number | null = 40, picture: Picture | null = null) =>
    timeLeft({ duration, picture, startedAt: T0, now: T0 + seconds * 1000, percent });
  const kinds = (l: ReturnType<typeof timeLeft>[]) => l.map((x) => (x?.kind === "minutes" ? x.n : x?.kind));
  // A video of 5:49 (1080p, or a picture not known): its analysis should
  // take round(25 + 0.43 × 349) = 175 s.
  const V175 = 349;

  it("from the video's length: 5:49 of video takes about 175 s", () => {
    expect(at(V175, 10)).toEqual({ kind: "minutes", n: 3 });
    expect(at(V175, 60)).toEqual({ kind: "minutes", n: 2 });
    expect(at(V175, 120)).toEqual({ kind: "underMinute" });
  });

  it("a 10-minute 1080p video takes about 283 s (production: 280 and 281 s)", () => {
    expect(at(600, 10)).toEqual({ kind: "minutes", n: 5 });
    expect(at(600, 60)).toEqual({ kind: "minutes", n: 4 });
    expect(at(600, 222)).toEqual({ kind: "minutes", n: 2 });
    expect(at(600, 223)).toEqual({ kind: "underMinute" });
    expect(at(600, 283, 90)).toEqual({ kind: "almost" });
  });

  it("long 1080p jobs: 30 min of video about 13 min, an hour about 26 min", () => {
    const p1080 = { width: 1080, height: 1920, fps: 30 };
    expect(at(1800, 0, 3, p1080)).toEqual({ kind: "minutes", n: 14 });
    expect(at(1800, 400, 40, p1080)).toEqual({ kind: "minutes", n: 7 });
    expect(at(1800, 799, 90, p1080)).toEqual({ kind: "almost" });
    expect(at(3600, 0, 3, p1080)).toEqual({ kind: "minutes", n: 27 });
    // Unknown here (another device's upload): the same.
    expect(at(3600, 0, 3)).toEqual({ kind: "minutes", n: 27 });
  });

  it("4K60 jobs (the picture read at the pick): about 93 s per minute of video plus 210 s", () => {
    const uhd60 = { width: 2160, height: 3840, fps: 60 };
    // 5 min: 675 s, not the 154 s of 5 min of 1080p.
    expect(at(300, 10, 3, uhd60)).toEqual({ kind: "minutes", n: 12 });
    expect(at(300, 10, 3)).toEqual({ kind: "minutes", n: 3 });
    // Where 1080p would say it takes longer than usual, 4K60 still counts down.
    expect(at(300, 200, 40)).toEqual({ kind: "slow" });
    expect(at(300, 200, 40, uhd60)).toEqual({ kind: "minutes", n: 8 });
    // 30 min: 3000 s, 50 min.
    expect(at(1800, 0, 3, uhd60)).toEqual({ kind: "minutes", n: 50 });
    expect(at(1800, 2990, 90, uhd60)).toEqual({ kind: "underMinute" });
    expect(at(1800, 3000, 90, uhd60)).toEqual({ kind: "almost" });
  });

  it("whole minutes while more than one is left, under a minute down to 5 s", () => {
    // 175 s: 61 s left at 114 s (2 min), exactly 60 s left at 115 s.
    expect(kinds([at(V175, 60), at(V175, 114), at(V175, 115), at(V175, 169), at(V175, 170)])).toEqual([
      2,
      2,
      "underMinute",
      "underMinute",
      "slow",
    ]);
  });

  it("counts down while the percent stands still: only the clock moves", () => {
    const seen = [0, 30, 60, 90, 120, 170].map((s) => at(V175, s, 40));
    expect(kinds(seen)).toEqual([3, 3, 2, 2, "underMinute", "slow"]);
  });

  it("from 85 % never minutes: under a minute until the estimate is used up", () => {
    // 10 s in, 165 s of the estimate left: minutes below 85 %, not from it.
    expect(at(V175, 10, 84)).toEqual({ kind: "minutes", n: 3 });
    for (const pct of [85, 90, 95, 98, 99]) expect(at(V175, 10, pct), `${pct} %`).toEqual({ kind: "underMinute" });
    // A high percent right at the start (a reload during the cleanup).
    expect(at(V175, 0, 95)).toEqual({ kind: "underMinute" });
    // The percent stands still near the end: the same line until the
    // estimate is used up, then "almost done" as before.
    expect(kinds([0, 60, 120, 169, 170].map((s) => at(V175, s, 90)))).toEqual([
      "underMinute",
      "underMinute",
      "underMinute",
      "underMinute",
      "almost",
    ]);
  });

  it("the live run (a 3-minute clip, ready after 47 s): never minutes next to 95 %", () => {
    // It said "3 %, Noch etwa 4 Min.", then "95 %, Noch etwa 3 Min.". (Its
    // estimate is 102 s now, by the cost tests; that clip was quicker.)
    expect(at(180, 0, 3)).toEqual({ kind: "minutes", n: 2 });
    expect(at(180, 15, 40)).toEqual({ kind: "minutes", n: 2 });
    expect(at(180, 30, 95)).toEqual({ kind: "underMinute" });
    expect(at(180, 40, 98)).toEqual({ kind: "underMinute" });
    // (Ready at 47 s; had it gone on: "almost done" from 97 s at 98 %.)
    expect(at(180, 65, 98)).toEqual({ kind: "underMinute" });
    expect(at(180, 97, 98)).toEqual({ kind: "almost" });
  });

  it("the estimate used up: 'almost done' only at 85 % or more and under twice the estimate, else 'takes longer'", () => {
    // A video of 70 s: 55 s.
    expect(at(70, 60, 85)).toEqual({ kind: "almost" });
    expect(at(70, 109, 99)).toEqual({ kind: "almost" });
    // Twice the estimate (110 s): longer than usual, whatever the percent.
    expect(at(70, 110, 99)).toEqual({ kind: "slow" });
    // A low percent says it takes longer, at once (not minutes of
    // "almost done" next to 35 %).
    expect(at(70, 60, 84)).toEqual({ kind: "slow" });
    expect(at(70, 200, 35)).toEqual({ kind: "slow" });
    expect(at(70, 60, null)).toEqual({ kind: "slow" });
    expect(at(60, 3600, 99)).toEqual({ kind: "slow" });
  });

  it("no estimate without the length or the start", () => {
    expect(at(null, 10)).toBeNull();
    expect(at(0, 10)).toBeNull();
    expect(timeLeft({ duration: V175, startedAt: null, now: T0, percent: 40 })).toBeNull();
    // (A clock behind the server's: never more than the whole estimate.)
    expect(timeLeft({ duration: V175, startedAt: T0 + 60_000, now: T0, percent: 40 })).toEqual({ kind: "minutes", n: 3 });
  });

  it("the line: the time left in the UI language, else that it is being worked on", () => {
    expect(workLine({ kind: "minutes", n: 3 }, tDe, "de")).toBe("Noch etwa 3 Min.");
    expect(workLine({ kind: "minutes", n: 1 }, tDe, "de")).toBe("Noch etwa 1 Min.");
    expect(workLine({ kind: "underMinute" }, tDe, "de")).toBe("Weniger als eine Minute");
    expect(workLine({ kind: "almost" }, tDe, "de")).toBe("Fast fertig");
    expect(workLine({ kind: "slow" }, tDe, "de")).toBe("Dauert länger als sonst. Es läuft aber noch.");
    expect(workLine(null, tDe, "de")).toBe("Wird bearbeitet…");
    expect(workLine({ kind: "minutes", n: 3 }, tEn, "en")).toBe("About 3 min left");
    expect(workLine({ kind: "slow" }, tEn, "en")).toBe("Taking longer than usual. It's still working.");
    expect(workLine(null, tEn, "en")).toBe("Processing");
  });

  it("on the row: 'takes longer' in its first sentence only (one line on a phone), the rest the same", () => {
    expect(workLine({ kind: "slow" }, tDe, "de", "row")).toBe("Dauert länger als sonst.");
    expect(workLine({ kind: "slow" }, tEn, "en", "row")).toBe("Taking longer than usual.");
    expect(workLine({ kind: "slow" }, tDe, "de", "frame")).toBe("Dauert länger als sonst. Es läuft aber noch.");
    for (const left of [{ kind: "minutes", n: 3 }, { kind: "underMinute" }, { kind: "almost" }, null] as const) {
      expect(workLine(left, tDe, "de", "row")).toBe(workLine(left, tDe, "de"));
    }
  });

  it("every language: the row's line is the first sentence of the Vorschau's", async () => {
    for (const lang of Object.keys(LANGS) as Lang[]) {
      expect(await loadLang(lang), lang).toBe(true);
      const t: TFn = (key, vars) => translate(lang, key, vars);
      const row = workLine({ kind: "slow" }, t, lang, "row");
      const frame = workLine({ kind: "slow" }, t, lang, "frame");
      expect(frame.startsWith(row), `${lang}: ${row} | ${frame}`).toBe(true);
      expect(row.length, lang).toBeLessThan(frame.length);
    }
  });
});

describe("waiting in line", () => {
  it("its place in line, the row's and the Vorschau's line alike", () => {
    expect(queueLine(3, tDe)).toBe("In der Warteschlange (#3)");
    expect(queueLine(3, tEn)).toBe("Waiting in line (#3)");
    // No place known (yet): in line, without a number.
    expect(queueLine(null, tDe)).toBe("In der Warteschlange");
    expect(queueLine(undefined, tEn)).toBe("Waiting in line");
    expect(queueLine(0, tEn)).toBe("Waiting in line");
  });
});

describe("when the analysis began, for a server that doesn't say", () => {
  beforeEach(() => _resetWork());

  it("the first moment this page saw it running, per job; later sightings don't move it", () => {
    expect(seenRunning("a")).toBeNull();
    noteRunning("a", 1_000);
    noteRunning("a", 9_000);
    noteRunning("b", 5_000);
    expect(seenRunning("a")).toBe(1_000);
    expect(seenRunning("b")).toBe(5_000);
  });
});
