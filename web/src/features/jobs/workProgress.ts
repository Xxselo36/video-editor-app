/**
 * A project Cleo works on, as its row on Projekte and its Vorschau show it
 * (owner, Dec 2026: blurred, with a percentage, "damit er abschätzen
 * kann, wie lange es noch dauert"): the server's progress as a whole
 * percent, and the time left.
 *
 * The percent never steps back on screen, though the server's progress
 * does: every attempt starts at 1 again (backend/worker.py, a retry), and
 * the analysis' passes count from their own start (backend/pipeline.py
 * _analyze_cb: the transcript reports 90 × its share, the passes after
 * it 10 + 80 × step / steps, the cleanup 85). So the page keeps the
 * highest percent it saw of each job for as long as it is open, the row
 * and the Vorschau of the same job alike; and it shows none before the
 * server reports progress (never a made-up "0 %").
 *
 * The time left is the estimate of the analysis (projects.ts
 * analysisEta: from the video's length, which the server knows from the
 * upload on), counted from when the analysis began: the server says when
 * (analysis_started_at); a server that doesn't, from the moment this page
 * first saw it running (a wait in line is no analysis). It goes on
 * counting down while the percent stands still. From 85 % it never says
 * minutes: the server is past the transcript (its passes end at 90, the
 * cleanup reports 85, the cuts 95, the saving 96–98), and what is left
 * (the text cleanup, the cuts, the saving) takes seconds, so it says
 * "under a minute" until the estimate is used up. Once it is, it says
 * "almost done" only while the percent says so too (85 % or more) and
 * not past twice the estimate; else that it takes longer than usual and
 * still runs.
 */
import { useEffect, useState, useSyncExternalStore } from "react";
import type { TFn } from "@/i18n";
import { plural } from "@/lib/i18n/plural";
import { analysisEta } from "./projects";

// Row and Vorschau share what this page saw of each job (one store each,
// changed only in effects: never during a server render).
function store<T>() {
  const values = new Map<string, T>();
  const subs = new Set<() => void>();
  return {
    get: (id: string): T | null => values.get(id) ?? null,
    set(id: string, value: T) {
      values.set(id, value);
      subs.forEach((f) => f());
    },
    subscribe(cb: () => void) {
      subs.add(cb);
      return () => {
        subs.delete(cb);
      };
    },
    clear: () => values.clear(),
  };
}

// ── the percent ──────────────────────────────────────────────────────

/** The server's progress (0–100) as the percent to show: rounded down,
 *  99 at most (100 is the review state itself), null under 1 % or when
 *  there is none. */
export function wholePercent(progress: unknown): number | null {
  if (typeof progress !== "number" || !Number.isFinite(progress)) return null;
  const n = Math.min(99, Math.floor(progress));
  return n >= 1 ? n : null;
}

/** `seen` (the highest so far) and the percent of `progress`, whichever is higher. */
export function higherPercent(seen: number | null, progress: unknown): number | null {
  const now = wholePercent(progress);
  if (now === null) return seen;
  return seen === null ? now : Math.max(seen, now);
}

// The highest percent this page saw of each job.
const highest = store<number>();

/** The highest percent this page saw of job `id` (null: none yet). */
export function seenPercent(id: string): number | null {
  return highest.get(id);
}

/** Job `id` reported `progress`: kept if it is the highest so far. */
export function notePercent(id: string, progress: unknown): void {
  const next = higherPercent(seenPercent(id), progress);
  if (next === null || next === highest.get(id)) return;
  highest.set(id, next);
}

/** The percent to show for job `id` while Cleo works on it: `progress`
 *  (the server's, null when it isn't the analysis') or the highest seen
 *  before, whichever is higher. */
export function usePercent(id: string, progress: number | null): number | null {
  const seen = useSyncExternalStore(highest.subscribe, () => seenPercent(id), () => null);
  useEffect(() => {
    if (progress !== null) notePercent(id, progress);
  }, [id, progress]);
  return higherPercent(seen, progress);
}

// ── when the analysis began ──────────────────────────────────────────

// The first moment this page saw each job's analysis run (out of the
// line): the start of a server that doesn't say when it began.
const running = store<number>();

/** When this page first saw job `id`'s analysis run (ms; null: not yet). */
export function seenRunning(id: string): number | null {
  return running.get(id);
}

/** Job `id`'s analysis runs at `at` (ms): kept if it is the first seen. */
export function noteRunning(id: string, at: number): void {
  if (running.get(id) === null) running.set(id, at);
}

/** For tests: forget every job's percent and start. */
export function _resetWork(): void {
  highest.clear();
  running.clear();
}

/** When job `id`'s analysis began (ms): the server's `startedAt`, else the
 *  first moment this page saw it running (`now` until that is noted);
 *  null while it waits in line (`runs` false; also back in line for
 *  another attempt). */
export function useWorkStart(id: string, startedAt: number | null, runs: boolean, now: number): number | null {
  const seen = useSyncExternalStore(running.subscribe, () => seenRunning(id), () => null);
  useEffect(() => {
    if (runs && startedAt === null) noteRunning(id, Date.now());
  }, [id, runs, startedAt]);
  if (!runs) return null;
  return startedAt ?? seen ?? now;
}

// ── the time left ────────────────────────────────────────────────────

/** The percent from which the server is past the transcript (backend
 *  pipeline.py: its passes end at 90, the cleanup reports 85, then 95 and
 *  up): what is left takes seconds. */
export const NEAR_DONE = 85;

export type TimeLeft = { kind: "minutes"; n: number } | { kind: "underMinute" | "almost" | "slow" };

/** The time left of the analysis at `now` (ms): null without an estimate
 *  (its length or start unknown). More than a minute: whole minutes
 *  (rounded up), unless `percent` is 85 or more (NEAR_DONE): then under a
 *  minute, as with more than 5 s left; then the estimate is used up:
 *  "almost" while `percent` is NEAR_DONE or more and it runs less than
 *  twice the estimate, else "slow". */
export function timeLeft({
  duration,
  startedAt,
  now,
  percent,
}: {
  /** Of the video, seconds. */
  duration: number | null | undefined;
  /** When the analysis began (ms). */
  startedAt: number | null;
  now: number;
  /** The percent shown (null: none yet). */
  percent: number | null;
}): TimeLeft | null {
  const eta = analysisEta(duration ?? null);
  if (eta === null || startedAt === null) return null;
  const elapsed = Math.max(0, (now - startedAt) / 1000);
  const left = eta - elapsed;
  const nearDone = percent !== null && percent >= NEAR_DONE;
  if (left > 60 && !nearDone) return { kind: "minutes", n: Math.ceil(left / 60) };
  if (left > 5) return { kind: "underMinute" };
  return nearDone && elapsed < 2 * eta ? { kind: "almost" } : { kind: "slow" };
}

/** The line under a project Cleo works on: the time left, else (no
 *  estimate) that it is being worked on. On its row ("row") the estimate
 *  used up is said in its first sentence only (one line on a phone in
 *  every language: the row's pulsing dot says it still runs); its
 *  Vorschau's frame has room for the whole. */
export function workLine(left: TimeLeft | null, t: TFn, lang: string, on: "row" | "frame" = "frame"): string {
  if (!left) return t("app.projects.badge.processing");
  switch (left.kind) {
    case "minutes":
      return t(plural(lang, left.n, { one: "app.processing.etaMinutesOne", other: "app.processing.etaMinutesOther" }), { n: left.n });
    case "underMinute":
      return t("app.processing.etaUnderMinute");
    case "almost":
      return t("app.processing.etaAlmost");
    case "slow":
      return t(on === "row" ? "app.projects.slow" : "app.processing.slow");
  }
}

/** Waiting for a free slot (nothing runs yet, so no time left): its
 *  place in line, on its row and in its Vorschau alike. */
export function queueLine(position: number | null | undefined, t: TFn): string {
  return position ? t("app.card.queued.title", { n: position }) : t("app.card.queued.titleNoPos");
}

/** Date.now(), again every `ms`. */
export function useNow(ms: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}
