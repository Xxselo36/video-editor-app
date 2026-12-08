/**
 * The export's quality (owner, Dec 2026: "720p, 1080p oder 4K, nur bis
 * zur Qualität des Originals"): what the server offers for a job
 * (backend/exports.py export_qualities: up to the video's own; 4K only
 * for a video that has it), the one picked until the user picks another
 * (1080p, or the video's own when lower), and how each is named. Plain
 * TS, so the tests drive it.
 */
import type { MessageKey } from "@/i18n/messages/en";
import type { JobStatus } from "@/features/jobs/types";

export type Quality = "720" | "1080" | "2160";

const LABELS: Record<Quality, MessageKey> = {
  "720": "app.export.quality720",
  "1080": "app.export.quality1080",
  "2160": "app.export.quality2160",
};

const isQuality = (q: unknown): q is Quality => typeof q === "string" && q in LABELS;

/** The name of a quality ("720p", "1080p", "4K"). */
export function qualityLabel(q: Quality): MessageKey {
  return LABELS[q];
}

/** The qualities the job offers, lowest first ([] from a server without
 *  the choice: then the export sends none, as before). */
export function qualitiesOf(job: Pick<JobStatus, "export_qualities"> | null | undefined): Quality[] {
  return (job?.export_qualities ?? []).filter(isQuality);
}

/** The quality an export sends: the user's pick while the job offers it,
 *  else the server's default (null: a server without the choice). */
export function chosenQuality(
  job: Pick<JobStatus, "export_qualities" | "export_quality_default"> | null | undefined,
  picked: Quality | null,
): Quality | null {
  const offered = qualitiesOf(job);
  if (!offered.length) return null;
  if (picked && offered.includes(picked)) return picked;
  const d = job?.export_quality_default;
  return isQuality(d) && offered.includes(d) ? d : offered[offered.length - 1];
}

/** The latest export's quality (null: from before the choice). */
export function renderedQuality(job: Pick<JobStatus, "render_quality">): Quality | null {
  return isQuality(job.render_quality) ? job.render_quality : null;
}
