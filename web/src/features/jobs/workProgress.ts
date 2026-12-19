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
 * and the Vorschau of the same job alike.
 *
 * The server's percent alone stands at 1–3 % for most of a run and then
 * jumps to 74–98 % near its end: the transcript reports no progress of
 * its own on a short video (owner, Dec 2026: "man hat nur 1 % gesehen und
 * dann war das video schon fertig"). So while the analysis runs, the
 * percent shown is the higher of the server's and an estimate from the
 * time it has run against the time it should take (estimatePercent: the
 * same analysisEta as the time left, eased, 90 at most): it moves on
 * steadily and slows down towards its cap, and the server's own percent
 * takes over once it is ahead. Counted from the server's start, a page
 * loaded again shows what it showed before. It shows none while the job
 * waits in line, nor before the server reports progress when the
 * video's length is unknown (never a made-up "0 %").
 *
 * The time left is the estimate of the analysis (projects.ts
 * analysisEta: from the video's length, which the server knows from the
 * upload on, and its picture — size and frame rate — as this device read
 * it at the pick), counted from when the analysis began: the server says when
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
import type { VideoPicture } from "@/lib/mp4Header";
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

/** Where the estimate begins, and the most it says: the server's own
 *  percent goes on from there (its cleanup reports 85, the cuts 95). */
export const ESTIMATE_FROM = 3;
export const ESTIMATE_CAP = 90;
// How fast the estimate eases towards its cap: about 73 % when the
// estimated time is used up, 87 % at twice that.
const EASE = 1.6;

/** The percent the time says, while the analysis runs: from
 *  ESTIMATE_FROM at its start towards ESTIMATE_CAP, eased (quick at
 *  first, slower and slower on), whole; null without an estimate (the
 *  video's length or the start unknown, or waiting in line). */
export function estimatePercent({
  duration,
  picture,
  startedAt,
  now,
}: {
  /** Of the video, seconds. */
  duration: number | null | undefined;
  /** Of the video, as read at its pick (null: not known here). */
  picture?: VideoPicture | null;
  /** When the analysis began (ms; null: not running). */
  startedAt: number | null;
  now: number;
}): number | null {
  const eta = analysisEta(duration ?? null, picture);
  if (eta === null || startedAt === null) return null;
  const share = Math.max(0, (now - startedAt) / 1000) / eta;
  const eased = 1 - Math.exp(-EASE * share);
  return Math.min(ESTIMATE_CAP, Math.floor(ESTIMATE_FROM + (ESTIMATE_CAP - ESTIMATE_FROM) * eased));
}

/** The percent to show: the highest of `shown` (before), the server's
 *  `progress` and the time's `estimate` (null: none of them). */
export function shownPercent(shown: number | null, progress: unknown, estimate: number | null): number | null {
  const both = higherPercent(shown, progress);
  if (estimate === null) return both;
  return both === null ? estimate : Math.max(both, estimate);
}

// The highest percent the server reported of each job (the time left
// reads it: from NEAR_DONE the server is past the transcript), and the
// highest this page showed of each.
const highest = store<number>();
const shownStore = store<number>();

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

/** The highest percent this page showed of job `id` (null: none yet). */
export function seenShown(id: string): number | null {
  return shownStore.get(id);
}

/** Job `id` showed `percent`: kept if it is the highest so far. */
export function noteShown(id: string, percent: number | null): void {
  if (percent === null) return;
  const before = shownStore.get(id);
  if (before === null || percent > before) shownStore.set(id, percent);
}

/** The percents of job `id` while Cleo works on it. `shown`: the one to
 *  show, the highest of the server's `progress` (null when it isn't the
 *  analysis'), the estimate from the time its analysis has run (`work`:
 *  the video's length and picture, when it began, null while it waits in
 *  line; the clock) and what was shown before. `server`: the highest the
 *  server reported (for the time left). */
export function usePercent(
  id: string,
  progress: number | null,
  work: { duration: number | null | undefined; picture?: VideoPicture | null; startedAt: number | null; now: number },
): { shown: number | null; server: number | null } {
  const seen = useSyncExternalStore(highest.subscribe, () => seenPercent(id), () => null);
  const before = useSyncExternalStore(shownStore.subscribe, () => seenShown(id), () => null);
  const server = higherPercent(seen, progress);
  const shown = shownPercent(before, server, estimatePercent(work));
  useEffect(() => {
    if (progress !== null) notePercent(id, progress);
  }, [id, progress]);
  useEffect(() => {
    noteShown(id, shown);
  }, [id, shown]);
  return { shown, server };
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
  shownStore.clear();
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

/** The time left of the analysis at `now` (ms; the estimate from the
 *  video's length and picture, projects.ts analysisEta): null without an
 *  estimate (its length or start unknown). More than a minute: whole minutes
 *  (rounded up), unless `percent` is 85 or more (NEAR_DONE): then under a
 *  minute, as with more than 5 s left; then the estimate is used up:
 *  "almost" while `percent` is NEAR_DONE or more and it runs less than
 *  twice the estimate, else "slow". */
export function timeLeft({
  duration,
  picture,
  startedAt,
  now,
  percent,
}: {
  /** Of the video, seconds. */
  duration: number | null | undefined;
  /** Of the video, as read at its pick (null: not known here). */
  picture?: VideoPicture | null;
  /** When the analysis began (ms). */
  startedAt: number | null;
  now: number;
  /** The highest percent the server reported (null: none yet). */
  percent: number | null;
}): TimeLeft | null {
  const eta = analysisEta(duration ?? null, picture);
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
