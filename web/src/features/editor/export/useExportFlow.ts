"use client";
/**
 * The export sheet's state machine (UX11, PLAN_TECH §UX11 "Web"): the v2
 * editor exports in place instead of sending the user to the dashboard.
 *
 *   closed ─open→ confirm ─Export→ saving ─(timeline stored)→ rendering
 *   rendering ─poll: done→ done        (instant: straight to done)
 *   rendering ─poll: back in review with an error→ failed ─Try again→ rendering
 *
 * `saving` is the session's apply (useEditSession: the timeline on screen
 * is stored first — never an older cut), which then calls start() as the
 * editor's onApply. Leaving while it renders is fine: the project page
 * and its card show the rest.
 *
 * Every opening reads the job again: how often this video can still be
 * exported (exportsInfo exportLine). A start the server refuses for good
 * (none left, too long, its time to edit over) is failed too, without
 * Try again (`final`); one that says this tab's numbers are out of date
 * reads the job once more, and the sheet shows what is true now.
 *
 * Done hands over to the Vorschau's "Exportiert" screen (one design for
 * the moment, PreviewScreen): the job is marked (nav.ts
 * markJustExported: the Vorschau fetches the file ahead, says "Dein
 * Video ist fertig", focuses Teilen), then onExported leaves, once. It is
 * called from the two places that see done (the poll, an instant
 * export), never from an effect on the phase: the editor's leave is a
 * new function every render, and such an effect could leave twice
 * (router.back() twice goes past the Vorschau).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { useT, type TFn } from "@/i18n";
import { jobErrorText } from "@/lib/errors";
import type { JobStatus } from "@/features/jobs/types";
import { useWatchWhileHidden } from "@/features/jobs/watchWhileHidden";
import { markJustExported } from "@/features/project/nav";
import { readJob } from "@/features/project/projectApi";
import { chosenQuality, type Quality } from "@/features/project/quality/quality";
import { exportRefusal, refusedAsStale, refusedForGood } from "@/features/project/refusals";

export type ExportPhase = "closed" | "confirm" | "saving" | "rendering" | "done" | "failed";

const POLL_MS = 1500;
const RENDER_FAILURES = new Set(["render_failed", "render_unavailable", "render_timeout"]);
/** Failed at a character no caption font has: the same export fails again. */
const SAME_AGAIN = "caption_characters";
/** A message in the UI language of the moment. */
type Wording = (t: TFn) => string;

export type ExportFlow = {
  phase: ExportPhase;
  /** The job as last read (its exports left, stage). */
  job: JobStatus | null;
  /** Read since the sheet opened (or it couldn't be). */
  checked: boolean;
  /** Why it failed (failed), mapped from the code. */
  error: string | null;
  /** Failed, and another try changes nothing (refusals.ts refusedForGood). */
  final: boolean;
  /** Render failures in a row (2: "failed again"). */
  failures: number;
  /** Saving or rendering: the editor's Export shows "Exporting…". */
  busy: boolean;
  /** The export's quality: the user's pick, else the job's default
   *  (null: a server without the choice, or the job not read yet). */
  quality: Quality | null;
  pickQuality: (q: Quality) => void;
  open: (actions: { save: () => Promise<void>; reset: () => void }) => void;
  confirm: () => void;
  retry: () => void;
  close: () => void;
  /** The editor's onApply (after the timeline was stored). */
  start: () => void;
};

export function useExportFlow({
  jobId,
  render,
  onLeave,
  onExported,
}: {
  jobId: string;
  /** POST /render with the editor's captions (startRender), at `quality`. */
  render: (quality: Quality | null) => Promise<{ outcome: "started" | "not_in_review"; job: JobStatus | null }>;
  /** Close while it renders: the project page. */
  onLeave: () => void;
  /** The export is done: on to its Vorschau, in place of the editor
   *  (called once by the flow; the sheet's × after done calls it again). */
  onExported: () => void;
}): ExportFlow {
  const t = useT();
  const [phase, setPhase] = useState<ExportPhase>("closed");
  const [job, setJob] = useState<JobStatus | null>(null);
  const [checked, setChecked] = useState(false);
  // Why it didn't go: worded at
  // render, so a language switch in the header rewords it.
  const [error, setError] = useState<Wording | null>(null);
  const [final, setFinal] = useState(false);
  const [failures, setFailures] = useState(0);
  const [picked, setPicked] = useState<Quality | null>(null);
  // The quality as the sheet shows it, for start() (a retry too).
  const qualityRef = useRef<Quality | null>(null);
  // POST /render answered: from then on the job's state is the truth.
  const [posted, setPosted] = useState(false);
  // A hidden tab: "your video is ready" comes from the jobs store's poll.
  useWatchWhileHidden(phase === "rendering" && posted);
  const actions = useRef<{ save: () => Promise<void>; reset: () => void } | null>(null);
  const started = useRef(false);
  const phaseRef = useRef(phase);
  useEffect(() => {
    phaseRef.current = phase;
  });
  const renderRef = useRef(render);
  useEffect(() => {
    renderRef.current = render;
  });
  const exportedRef = useRef(onExported);
  useEffect(() => {
    exportedRef.current = onExported;
  });
  // Done: marked for the Vorschau, and left once; never from an editor
  // already left (an answer that comes after × while it rendered).
  const left = useRef(false);
  useEffect(() => {
    left.current = false;
    return () => {
      left.current = true;
    };
  }, []);
  const handOver = useCallback(() => {
    if (left.current) return;
    left.current = true;
    markJustExported(jobId);
    exportedRef.current();
  }, [jobId]);

  const load = useCallback(() => readJob(jobId), [jobId]);

  // ── polling while it renders ──────────────────────────────────────
  useEffect(() => {
    if (phase !== "rendering" || !posted) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      const j = await load();
      if (!live) return;
      if (j) {
        setJob(j);
        if (j.status === "done") {
          setPhase("done");
          setFailures(0);
          actions.current?.reset();
          handOver();
          return;
        }
        if (j.status === "awaiting_review" || j.status === "error") {
          // A render failure: the sheet's own words ("Export failed" +
          // "Your edits are saved"); the v1 catalogue text points to the
          // dashboard ("open the project"). Other causes as mapped.
          setError(RENDER_FAILURES.has(j.error_code ?? "") ? null : () => (tt: TFn) => jobErrorText(j, tt));
          setFinal(j.error_code === SAME_AGAIN);
          setFailures((n) => n + 1);
          setPhase("failed");
          actions.current?.reset();
          return;
        }
      }
      timer = setTimeout(() => void tick(), POLL_MS);
    };
    timer = setTimeout(() => void tick(), POLL_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [phase, posted, load, handOver]);

  const open = useCallback(
    (a: { save: () => Promise<void>; reset: () => void }) => {
      actions.current = a;
      setError(null);
      setFinal(false);
      setFailures(0);
      setChecked(false);
      setPhase("confirm");
      void load().then((j) => {
        if (j) setJob(j);
        setChecked(true);
      });
    },
    [load],
  );

  const start = useCallback(() => {
    started.current = true;
    setPosted(false);
    setPhase("rendering");
    renderRef
      .current(qualityRef.current)
      .then(({ outcome, job: j }) => {
        if (j) setJob(j);
        setPosted(true);
        if (outcome === "started" && j?.instant) {
          setPhase("done");
          actions.current?.reset();
          handOver();
        }
        // not_in_review: already exporting (another tab) or done — the
        // poll shows which.
      })
      .catch(async (e: unknown) => {
        // Not started (a cap, none left, offline): nothing failed on the server.
        setError(() => (tt: TFn) => exportRefusal(e, tt));
        setFinal(refusedForGood(e));
        setPhase("failed");
        actions.current?.reset();
        const j = refusedAsStale(e) ? await load() : null;
        if (j) setJob(j);
      });
  }, [handOver, load]);

  const confirm = useCallback(() => {
    const a = actions.current;
    if (!a) return;
    started.current = false;
    setPhase("saving");
    void a.save().then(() => {
      // The session didn't get to onApply: the timeline wasn't stored.
      if (!started.current && phaseRef.current === "saving") {
        setError(() => (tt: TFn) => tt("app.errors.saveEditsFailed"));
        setPhase("failed");
        a.reset();
      }
    });
  }, []);

  const retry = useCallback(() => {
    setError(null);
    // Stored before the first try (the editor stayed read-only since):
    // render again straight away; else store it first.
    if (started.current) start();
    else confirm();
  }, [start, confirm]);

  const close = useCallback(() => {
    const p = phaseRef.current;
    if (p === "saving") return;
    if (p === "rendering") {
      onLeave();
      return;
    }
    // Done: the hand-off's way again (a route change that stalls can be
    // tried once more; the editor's leave never goes back twice).
    if (p === "done") {
      exportedRef.current();
      return;
    }
    setPhase("closed");
  }, [onLeave]);

  // The quality as it shows: read by start() from the ref (written in an
  // effect, as the other refs here).
  const quality = chosenQuality(job, picked);
  useEffect(() => {
    qualityRef.current = quality;
  });

  return {
    phase,
    job,
    checked,
    error: error?.(t) ?? null,
    final,
    failures,
    busy: phase === "saving" || phase === "rendering",
    quality,
    pickQuality: setPicked,
    open,
    confirm,
    retry,
    close,
    start,
  };
}
