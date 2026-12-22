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
 * The time left counts from when the render left the line: the server's
 * render_started_at, or when this page first saw it run where that was
 * earlier (the worker writes render_started_at a second or so after the
 * export shows as running; counting on from the page's own start keeps
 * the percent from stalling or stepping back then). A new
 * render_started_at while it runs (the worker's retry) starts over.
 * Waiting in line, there is none: its place in line instead.
 */
import { useEffect, useSyncExternalStore } from "react";
import { useNow } from "@/lib/useNow";
import { toMsTime } from "@/features/jobs/days";
import { timelineSeconds } from "@/features/jobs/projects";
import type { JobStatus } from "@/features/jobs/types";
import { shownPercent, type TimeLeft } from "@/features/jobs/workProgress";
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

/** What the page keeps of one export while it runs (keyed by the export:
 *  the job and its export count, renders_ok; nothing about where its
 *  start came from, so render_started_at arriving late changes nothing). */
export type ExportMemory = {
  /** When this page first saw it run while the server had no start yet (ms). */
  seenRun: number | null;
  /** The server's render_started_at last seen (ms): a different one later is a retry. */
  lastServer: number | null;
  /** The highest percent shown. */
  highest: number | null;
};

const NONE: ExportMemory = { seenRun: null, lastServer: null, highest: null };

export type ExportProgress = {
  /** The percent to show (null: none yet). */
  pct: number | null;
  /** The time left (null: in line, or not started). */
  left: TimeLeft | null;
  /** In line for a free slot: its place instead of the time left. */
  queued: boolean;
};

/** Waiting for a free slot: nothing runs yet. */
function queued(job: Pick<JobStatus, "stage" | "message"> | null): boolean {
  return job?.stage === "queued" || job?.message === "queued";
}

/**
 * The export's percent and time left at `now` (ms) from what the page
 * kept of it (`mem`), and what to keep next (`next`; NONE once it no
 * longer runs). Pure: useExportProgress keeps `next` after the render.
 */
export function readExport(
  mem: ExportMemory,
  job: JobStatus | null,
  now: number,
  quality: Quality | null = null,
): ExportProgress & { next: ExportMemory } {
  if (job?.status !== "processing") return { pct: null, left: null, queued: false, next: NONE };
  const server = toMsTime(job.render_started_at);
  // The worker's retry wrote a new start: that try starts over.
  const retry = server !== null && mem.lastServer !== null && server !== mem.lastServer;
  const seenRun = retry ? null : mem.seenRun;
  const shown = retry ? null : mem.highest;
  const lastServer = server ?? mem.lastServer;
  if (queued(job)) return { pct: null, left: null, queued: true, next: { seenRun, lastServer, highest: shown } };
  const startedAt = server !== null && seenRun !== null ? Math.min(server, seenRun) : (server ?? seenRun ?? now);
  const eta = exportEta(renderedQuality(job) ?? quality, timelineSeconds(job.edit_segments));
  const elapsed = (now - startedAt) / 1000;
  const pct = shownPercent(shown, null, exportPercent({ server: job.progress ?? null, elapsed, eta }));
  return {
    pct,
    left: exportTimeLeft(elapsed, eta),
    queued: false,
    next: { seenRun: seenRun ?? (server === null ? now : null), lastServer, highest: pct },
  };
}

// Each export's memory, changed only in effects, never during a render.
const memory = new Map<string, ExportMemory>();
const subs = new Set<() => void>();
const subscribe = (cb: () => void) => {
  subs.add(cb);
  return () => {
    subs.delete(cb);
  };
};

/** For tests: forget every export. */
export function _resetExports(): void {
  memory.clear();
}

const same = (a: ExportMemory, b: ExportMemory) => a.seenRun === b.seenRun && a.lastServer === b.lastServer && a.highest === b.highest;

/**
 * The percent and the time left of job `job`'s export while it runs
 * (status processing; null: not read yet). `quality`: what was asked for,
 * until the job says (render_quality). One export is the job's export
 * count (renders_ok): a new export starts over, and so does the worker's
 * retry (a new render_started_at).
 */
export function useExportProgress(job: JobStatus | null, quality: Quality | null = null): ExportProgress {
  const now = useNow(1_000);
  const key = `${job?.id ?? ""}:${job?.renders_ok ?? 0}`;
  const mem = useSyncExternalStore(
    subscribe,
    () => memory.get(key) ?? NONE,
    () => NONE,
  );
  const { pct, left, queued: waiting, next } = readExport(mem, job, now, quality);

  useEffect(() => {
    // (an export that ended, done, failed or back in review: the next one starts over)
    if (same(next, memory.get(key) ?? NONE)) return;
    if (same(next, NONE)) memory.delete(key);
    else memory.set(key, next);
    subs.forEach((f) => f());
  }, [key, next]);

  return { pct, left, queued: waiting };
}
