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
 * The time left is the estimate of before (projects.ts analysisEta: the
 * video's length, counted from the job's creation): it goes on counting
 * down while the percent stands still, and past 3× the estimate it says
 * so (flows.md §3.4).
 */
import { useEffect, useState, useSyncExternalStore } from "react";
import type { TFn } from "@/i18n";
import { plural } from "@/lib/i18n/plural";
import { analysisEta } from "./projects";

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
const highest = new Map<string, number>();
const subs = new Set<() => void>();

const subscribe = (cb: () => void) => {
  subs.add(cb);
  return () => {
    subs.delete(cb);
  };
};

/** The highest percent this page saw of job `id` (null: none yet). */
export function seenPercent(id: string): number | null {
  return highest.get(id) ?? null;
}

/** Job `id` reported `progress`: kept if it is the highest so far. */
export function notePercent(id: string, progress: unknown): void {
  const next = higherPercent(seenPercent(id), progress);
  if (next === null || next === highest.get(id)) return;
  highest.set(id, next);
  subs.forEach((f) => f());
}

/** For tests: forget every job's percent. */
export function _resetPercents(): void {
  highest.clear();
}

/** The percent to show for job `id` while Cleo works on it: `progress`
 *  (the server's, null when it isn't the analysis') or the highest seen
 *  before, whichever is higher. */
export function usePercent(id: string, progress: number | null): number | null {
  const seen = useSyncExternalStore(subscribe, () => seenPercent(id), () => null);
  useEffect(() => {
    if (progress !== null) notePercent(id, progress);
  }, [id, progress]);
  return higherPercent(seen, progress);
}

// ── the time left ────────────────────────────────────────────────────

export type TimeLeft = { kind: "minutes"; n: number } | { kind: "underMinute" | "almost" | "slow" };

/** The time left of the analysis, `now` (ms): null without an estimate
 *  (its length or creation unknown). "slow" past 3× the estimate. */
export function timeLeft({
  duration,
  createdAt,
  now,
}: {
  /** Of the video, seconds. */
  duration: number | null | undefined;
  /** The job's creation (ms). */
  createdAt: number | null;
  now: number;
}): TimeLeft | null {
  const eta = analysisEta(duration ?? null);
  if (eta === null || createdAt === null) return null;
  const elapsed = Math.max(0, (now - createdAt) / 1000);
  if (elapsed > eta * 3) return { kind: "slow" };
  const left = eta - elapsed;
  if (left <= 5) return { kind: "almost" };
  if (left < 60) return { kind: "underMinute" };
  return { kind: "minutes", n: Math.ceil(left / 60) };
}

/** The line under a project Cleo works on: the time left, else (waiting
 *  in line, no estimate) that it is being worked on. */
export function workLine(left: TimeLeft | null, t: TFn, lang: string): string {
  if (!left) return t("app.projects.badge.processing");
  switch (left.kind) {
    case "minutes":
      return t(plural(lang, left.n, { one: "app.processing.etaMinutesOne", other: "app.processing.etaMinutesOther" }), { n: left.n });
    case "underMinute":
      return t("app.processing.etaUnderMinute");
    case "almost":
      return t("app.processing.etaAlmost");
    case "slow":
      return t("app.processing.slow");
  }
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
