// The Vorschau's states from the job as GET /jobs/{id} answers it.
import { afterEach, describe, expect, it, vi } from "vitest";
import { setExportHint } from "@/features/jobs/localJobs";
import type { JobStatus } from "@/features/jobs/types";
import { noteAnswer, _resetServerClock } from "@/lib/serverClock";
import { isExport, isGone, previewStateOf, renderFailed } from "./previewState";

const job = (o: Partial<JobStatus> = {}): JobStatus => ({
  id: "j1",
  status: "processing",
  message: "",
  progress: 10,
  error: null,
  has_output: false,
  ...o,
});

describe("previewStateOf", () => {
  it("names every status", () => {
    expect(previewStateOf(job({ status: "pending" }), false)).toBe("processing");
    expect(previewStateOf(job({ stage: "analyze.transcribe" }), false)).toBe("processing");
    expect(previewStateOf(job({ stage: "render.encode" }), false)).toBe("finishing");
    expect(previewStateOf(job({ status: "awaiting_review", progress: 100 }), false)).toBe("ready");
    expect(previewStateOf(job({ status: "awaiting_review", has_output: true }), false)).toBe("edited");
    expect(previewStateOf(job({ status: "done", has_output: true }), false)).toBe("done");
    expect(previewStateOf(job({ status: "error", error_code: "no_speech" }), false)).toBe("failed");
    expect(previewStateOf(job({ status: "cancelled" }), false)).toBe("failed");
  });

  it("a failed export is back in review: ready or edited", () => {
    expect(previewStateOf(job({ status: "awaiting_review", error_code: "render_failed" }), true)).toBe("ready");
    expect(previewStateOf(job({ status: "awaiting_review", error_code: "render_timeout", has_output: true }), true)).toBe("edited");
  });

  it("its time to edit over: opened again it is its finished video, never exported it is gone", () => {
    // The viewer's own days: it is over at midnight after the day it names.
    const NOW = new Date(2027, 0, 21, 14, 3).getTime();
    const at = (day: number, h = 9) =>
      ({ status: "awaiting_review", edit_until: new Date(2027, 0, day, h).getTime() / 1000 }) as const;
    const TODAY = at(21);
    const OVER = at(20, 23);
    expect(previewStateOf(job({ ...TODAY, has_output: true }), false, NOW)).toBe("edited");
    expect(previewStateOf(job({ ...OVER, has_output: true }), false, NOW)).toBe("done");
    expect(isGone(job(TODAY), NOW)).toBe(false);
    expect(isGone(job(OVER), NOW)).toBe(true);
    expect(isGone(job({ ...OVER, has_output: true }), NOW)).toBe(false);
    // exported, but its finished video is missing: still not "never exported"
    const lost = job({ ...OVER, keep_until: NOW / 1000 + 86_400 });
    expect(isGone(lost, NOW)).toBe(false);
    expect(previewStateOf(lost, false, NOW)).toBe("done");
    expect(previewStateOf({ ...lost, ...TODAY }, false, NOW)).toBe("ready");
    // running (the server names no date meanwhile), done, or no rule: as ever
    expect(isGone(job({ status: "processing", edit_until: null }), NOW)).toBe(false);
    expect(isGone(job({ ...OVER, status: "done" }), NOW)).toBe(false);
    expect(isGone(job({ status: "awaiting_review" }), NOW)).toBe(false);
    expect(previewStateOf(job({ status: "awaiting_review", has_output: true }), false, NOW)).toBe("edited");
  });

  describe("on a device whose clock is wrong", () => {
    afterEach(() => {
      _resetServerClock();
      vi.unstubAllGlobals();
    });

    it("the server says what day it is: on its last day a project isn't gone, the day after it is", () => {
      vi.stubGlobal("window", {});
      const DAY = 86_400_000;
      const review = (until: number) => job({ status: "awaiting_review", edit_until: until / 1000 });
      const says = (now: number) =>
        noteAnswer(new Response("{}", { headers: { Date: new Date(now).toUTCString() } }), { cache: "no-store" }, Date.now());
      // Its clock is a day ahead, and it is the project's last day.
      const today = Date.now() - DAY;
      says(today);
      expect(isGone(review(today))).toBe(false);
      expect(previewStateOf({ ...review(today), has_output: true }, false)).toBe("edited");
      // Its clock is right again, a day has gone by.
      says(today + 2 * DAY);
      expect(isGone(review(today))).toBe(true);
      expect(previewStateOf({ ...review(today), has_output: true }, false)).toBe("done");
    });
  });

  it("waiting for a render slot is the export when this tab started one or saw it in review", () => {
    const queued = job({ stage: "queued", message: "queued" });
    expect(previewStateOf(queued, false)).toBe("processing");
    expect(previewStateOf(queued, true)).toBe("finishing");
    // Exported before: a queued run can only be the next export.
    expect(previewStateOf({ ...queued, has_output: true }, false)).toBe("finishing");
    // Builds before the stage codes: the message says so.
    expect(previewStateOf(job({ stage: null, message: "Rendering…" }), false)).toBe("finishing");
    // The stage wins over the hint.
    expect(previewStateOf(job({ stage: "analyze.cuts" }), true)).toBe("processing");
  });

  it("reads this tab's export hint unless given", () => {
    const queued = job({ stage: "queued", message: "queued" });
    // No storage (outside a browser, blocked): no hint.
    expect(previewStateOf(queued)).toBe("processing");
    const stored = new Map<string, string>();
    vi.stubGlobal("sessionStorage", {
      getItem: (k: string) => stored.get(k) ?? null,
      setItem: (k: string, v: string) => void stored.set(k, v),
    });
    try {
      expect(previewStateOf(queued)).toBe("processing");
      setExportHint("j1");
      expect(previewStateOf(queued)).toBe("finishing");
      expect(previewStateOf({ ...queued, id: "j2" })).toBe("processing");
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("isExport", () => {
  it("goes by the stage first", () => {
    expect(isExport({ stage: "render.prepare", message: "", has_output: false }, false)).toBe(true);
    expect(isExport({ stage: "analyze.normalize", message: "Rendering…", has_output: true }, true)).toBe(false);
    expect(isExport({ stage: null, message: "", has_output: false }, false)).toBe(false);
  });
});

describe("renderFailed", () => {
  it("is the failed export's code while the job is back in review", () => {
    for (const code of ["render_failed", "render_unavailable", "render_timeout"]) {
      expect(renderFailed(job({ status: "awaiting_review", error_code: code, error: "x" }))).toBe(code);
    }
    // A job from before UX5: the text only.
    expect(renderFailed(job({ status: "awaiting_review", error: "Render failed" }))).toBe("render_failed");
  });

  it("is null otherwise", () => {
    expect(renderFailed(job({ status: "awaiting_review" }))).toBeNull();
    expect(renderFailed(job({ status: "awaiting_review", error_code: null, error: null }))).toBeNull();
    expect(renderFailed(job({ status: "error", error_code: "no_speech", error: "x" }))).toBeNull();
    expect(renderFailed(job({ status: "processing", stage: "render.encode" }))).toBeNull();
    expect(renderFailed(job({ status: "done", has_output: true }))).toBeNull();
  });
});
