// A project Cleo works on (./workProgress): the percent on its row's frame
// and in its Vorschau (the server's progress, whole, never stepping back
// on screen), and the time left under it.
import { beforeAll, beforeEach, describe, expect, it } from "vitest";
import { loadLang, translate, type TFn } from "@/i18n";
import {
  _resetPercents,
  higherPercent,
  notePercent,
  seenPercent,
  timeLeft,
  wholePercent,
  workLine,
} from "./workProgress";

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
  beforeEach(() => _resetPercents());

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

describe("the time left", () => {
  const T0 = Date.UTC(2026, 11, 5, 10, 0, 0);
  const at = (duration: number | null, seconds: number) => timeLeft({ duration, createdAt: T0, now: T0 + seconds * 1000 });

  it("from the video's length: a 2-minute video takes about 144 s", () => {
    expect(at(120, 10)).toEqual({ kind: "minutes", n: 3 });
    expect(at(120, 30)).toEqual({ kind: "minutes", n: 2 });
    expect(at(120, 100)).toEqual({ kind: "underMinute" });
    expect(at(120, 140)).toEqual({ kind: "almost" });
  });

  it("counts down while the percent stands still: only the clock moves", () => {
    const seen = [0, 30, 60, 90, 120, 139].map((s) => at(120, s));
    expect(seen.map((l) => (l?.kind === "minutes" ? l.n : l?.kind))).toEqual([3, 2, 2, "underMinute", "underMinute", "almost"]);
  });

  it("past 3× the estimate it says so", () => {
    expect(at(120, 432)).toEqual({ kind: "almost" });
    expect(at(120, 433)).toEqual({ kind: "slow" });
    expect(at(60, 3600)).toEqual({ kind: "slow" });
  });

  it("no estimate without the length or the creation", () => {
    expect(at(null, 10)).toBeNull();
    expect(at(0, 10)).toBeNull();
    expect(timeLeft({ duration: 120, createdAt: null, now: T0 })).toBeNull();
    // (A clock behind the server's: never more than the whole estimate.)
    expect(timeLeft({ duration: 120, createdAt: T0 + 60_000, now: T0 })).toEqual({ kind: "minutes", n: 3 });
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
});
