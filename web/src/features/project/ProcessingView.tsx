"use client";
/**
 * The Vorschau of a video Cleo works on: what its row on Projekte says,
 * larger (owner, Dec 2026: no page of steps; how long it still takes is
 * what counts). Its frame where the video will play, blurred (the row's
 * picture: features/jobs/ProjectThumb), the percent big on it and the
 * time left under it (features/jobs/workProgress: the server's progress,
 * never lower than this page saw of it; the time left counts down while
 * the percent stands still). PreviewScreen puts the title, its ⋯ menu
 * and the notes beside the frame and, once the analysis is done, the
 * video in its place. Nothing here is live: screen readers read the
 * percent and the time where they are, and hear no updates.
 */
import { cx } from "@/components/ui/cx";
import { useLang, useT } from "@/i18n";
import { formatPct } from "@/lib/percent";
import { ProjectThumb } from "@/features/jobs/ProjectThumb";
import { toMsTime, type Project } from "@/features/jobs/projects";
import type { JobStatus } from "@/features/jobs/types";
import { timeLeft, useNow, usePercent, workLine } from "@/features/jobs/workProgress";
import ps from "./player.module.css";
import s from "./preview.module.css";

/** Waiting for a free slot: nothing runs yet (no time left), its place
 *  in line is PreviewScreen's note. */
export function isQueued(job: Pick<JobStatus, "stage" | "message">): boolean {
  return job.stage === "queued" || job.message === "queued";
}

export function ProcessingFrame({ job, project, wide }: { job: JobStatus; project: Project; wide: boolean }) {
  const t = useT();
  const lang = useLang();
  const now = useNow(5_000);
  const pct = usePercent(job.id, job.progress);
  const left = isQueued(job) ? null : timeLeft({ duration: job.duration, createdAt: toMsTime(job.created_at), now });
  return (
    <div className={ps.player} data-shape={wide ? "wide" : "tall"} data-testid="processing" data-phase="analyzing">
      <div className={cx(ps.frame, s.busy)} data-testid="processing-frame">
        <ProjectThumb p={project} className={s.busyPicture} testId="processing" />
        <span className={s.busyShine} aria-hidden="true" />
        <div className={s.busyText}>
          {pct !== null && (
            <p className={s.busyPct} data-testid="processing-pct">
              {formatPct(pct, lang)}
            </p>
          )}
          <p className={s.busyLeft} data-testid="processing-eta" data-kind={left?.kind ?? "none"}>
            {workLine(left, t, lang)}
          </p>
        </div>
      </div>
    </div>
  );
}
