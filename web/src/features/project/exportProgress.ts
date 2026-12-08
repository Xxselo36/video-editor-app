/**
 * An export while it runs, as the Vorschau and the editor's export sheet
 * show it (owner, Dec 2026: a percent and the time left, as while Cleo
 * works on a video, "damit man weiß, was gerade geschieht").
 *
 * The render reports little: 1 % when it starts, 10 % when the render
 * worker takes it (Modal), nothing more until it is done. So the percent
 * is the time it has run against the estimate (exportEta, measured on
 * production at 1080p: about 20 s and a little per second of the cut),
 * from 10 % up to 95 % at the estimate, then slowly towards 97 %; the
 * server's own percent wins where it is higher (a local render reports
 * more). It never steps back on screen while the page is open: the page
 * keeps the highest it showed of each export (workProgress shownPercent,
 * as while Cleo works on a video; a store of its own, so an analysis the
 * same visit watched never starts the export at its 99 %).
 *
 * The time left counts from when the render left the line (the server's
 * render_started_at; a server without it: when this page first saw it
 * run). Waiting in line, there is none: its place in line instead.
 */
import { useEffect, useSyncExternalStore } from "react";
import { timelineSeconds, toMsTime } from "@/features/jobs/projects";
import type { JobStatus } from "@/features/jobs/types";
import { shownPercent, useNow, type TimeLeft } from "@/features/jobs/workProgress";
import { renderedQuality, type Quality } from "./quality/quality";

// ── the estimate ─────────────────────────────────────────────────────

/** The fixed part (s): the render worker's start, the bonus clips' LLM
 *  call, the video in and the file out (measured, 1080p). */
const BASE_S = 20;
/** How much longer than 1080p the encode of each quality takes. 720p
 *  decodes the same 1080p video and encodes fewer pixels; 4K is about
 *  four times the pixels (not measured yet: on the long side). */
const FACTOR: Record<Quality, number> = { "720": 0.8, "1080": 1, "2160": 4.5 };
/** 4K: the bigger video in and out, per second of the cut. */
const TRANSFER_4K_S = 0.03;

/**
 * Seconds an export of a `cutSeconds` cut takes at `quality` (null: 1080p,
 * the server's default), from the render's start. Measured on production
 * at 1080p (cut 26 s: 23 s; 51 s: 25 s; 157 s: 37 s; 526 s: 51 s): 20 s,
 * then 0.11 s per second of the cut up to 150 s and 0.045 s after.
 */
export function exportEta(quality: Quality | null, cutSeconds: number): number {
  const cut = Math.max(0, cutSeconds || 0);
  const encode = 0.11 * Math.min(cut, 150) + 0.045 * Math.max(0, cut - 150);
  const q = quality ?? "1080";
  return BASE_S + FACTOR[q] * encode + (q === "2160" ? TRANSFER_4K_S * cut : 0);
}

// ── the percent ──────────────────────────────────────────────────────

/** Where the time-based percent starts (the render worker took it). */
const FROM = 10;
/** Where it is when the estimate is used up. */
const AT_ETA = 95;
/** What it creeps towards after that (100 is done itself). */
const CEILING = 97;

/**
 * The percent of an export that has run `elapsed` seconds of an `eta`
 * estimate, or the server's `server` percent where that is higher: whole,
 * 99 at most. Nothing while it hasn't started (`elapsed` null) unless the
 * server says more than nothing.
 */
export function exportPercent({ server, elapsed, eta }: { server: number | null; elapsed: number | null; eta: number }): number | null {
  let timed: number | null = null;
  if (elapsed !== null && eta > 0) {
    const t = Math.max(0, elapsed);
    timed = t <= eta ? FROM + (AT_ETA - FROM) * (t / eta) : AT_ETA + (CEILING - AT_ETA) * (1 - Math.exp(-(t - eta) / eta));
  }
  const s = typeof server === "number" && Number.isFinite(server) && server >= 1 ? server : null;
  const best = Math.max(timed ?? 0, s ?? 0);
  return best >= 1 ? Math.min(99, Math.floor(best)) : null;
}

/**
 * The time left of an export that has run `elapsed` seconds of `eta`:
 * whole minutes over a minute, then under a minute, then "almost" until
 * twice the estimate, then "slow" (it takes longer than usual: a cold
 * worker, a retry). The same words as while Cleo works on a video
 * (workProgress workLine).
 */
export function exportTimeLeft(elapsed: number | null, eta: number): TimeLeft | null {
  if (elapsed === null) return null;
  const t = Math.max(0, elapsed);
  const left = eta - t;
  if (left > 60) return { kind: "minutes", n: Math.ceil(left / 60) };
  if (left > 5) return { kind: "underMinute" };
  return t < 2 * eta ? { kind: "almost" } : { kind: "slow" };
}

// ── the page's memory ────────────────────────────────────────────────

// The highest percent this page showed of each export, and when it first
// saw each one run (a server without render_started_at). Changed only in
// effects, never during a render.
const highest = new Map<string, number>();
const firstRun = new Map<string, number>();
const subs = new Set<() => void>();
const changed = () => subs.forEach((f) => f());
const subscribe = (cb: () => void) => {
  subs.add(cb);
  return () => {
    subs.delete(cb);
  };
};

/** For tests: forget every export. */
export function _resetExports(): void {
  highest.clear();
  firstRun.clear();
}

/** Waiting for a free slot: nothing runs yet. */
function queued(job: Pick<JobStatus, "stage" | "message"> | null): boolean {
  return job?.stage === "queued" || job?.message === "queued";
}

export type ExportProgress = {
  /** The percent to show (null: none yet). */
  pct: number | null;
  /** The time left (null: in line, or not started). */
  left: TimeLeft | null;
  /** In line for a free slot: its place instead of the time left. */
  queued: boolean;
};

/**
 * The percent and the time left of job `job`'s export while it runs
 * (status processing; null: not read yet). `quality`: what was asked for, until the job says
 * (render_quality). One export is the job's export count (renders_ok)
 * plus the moment its render began: a new export, or a retry after a
 * failure, starts over.
 */
export function useExportProgress(job: JobStatus | null, quality: Quality | null = null): ExportProgress {
  const now = useNow(1_000);
  const runs = job?.status === "processing";
  const waiting = runs && queued(job);
  const server = toMsTime(job?.render_started_at);
  const exportKey = `${job?.id ?? ""}:${job?.renders_ok ?? 0}`;
  const seenRun = useSyncExternalStore(
    subscribe,
    () => firstRun.get(exportKey) ?? null,
    () => null,
  );
  const startedAt = runs && !waiting ? (server ?? seenRun ?? now) : null;
  const key = `${exportKey}:${startedAt === null ? "-" : (server ?? "seen")}`;
  const seen = useSyncExternalStore(
    subscribe,
    () => highest.get(key) ?? null,
    () => null,
  );
  const eta = exportEta((job && renderedQuality(job)) ?? quality, timelineSeconds(job?.edit_segments));
  const elapsed = startedAt === null ? null : (now - startedAt) / 1000;
  const fresh = runs ? exportPercent({ server: waiting ? null : (job?.progress ?? null), elapsed, eta }) : null;
  const pct = shownPercent(seen, null, fresh);

  useEffect(() => {
    if (runs && !waiting && server === null && !firstRun.has(exportKey)) {
      firstRun.set(exportKey, Date.now());
      changed();
    }
    // An export that ended (done, failed, back in review): the next one starts over.
    if (!runs && firstRun.delete(exportKey)) changed();
  }, [runs, waiting, server, exportKey]);
  useEffect(() => {
    if (pct !== null && runs && pct !== highest.get(key)) {
      highest.set(key, pct);
      changed();
    }
  }, [pct, runs, key]);

  return { pct: runs && !waiting ? pct : null, left: runs && !waiting ? exportTimeLeft(elapsed, eta) : null, queued: waiting };
}
