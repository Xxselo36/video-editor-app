/**
 * An export or a reopen the server refuses (or not: notInReview): why, in
 * the words of the error catalogue (lib/errors), whether another try could
 * go, and whether the page's own project is out of date (another tab or
 * device exported it, its time to edit ran out meanwhile): then it is read
 * again.
 */
import type { TFn } from "@/i18n";
import type { ApiError } from "@/lib/api";
import { describeError, errorFromApi, toCoded } from "@/lib/errors";

/** The project isn't in review any more (409 of POST /render): it is
 *  exporting already (another tab, a double tap) or done. Nothing was
 *  refused, the job itself says which. Any other 409 is a refusal
 *  (export_limit). */
export function notInReview(e: ApiError): boolean {
  const { code } = errorFromApi(e);
  return e.status === 409 && (code === "not_in_review" || code === "already_rendering");
}

/** Why it didn't start. Its time to edit is over (410): it can't be edited
 *  any more, but its finished video may well be there, so not "this
 *  project no longer exists". */
export function exportRefusal(e: unknown, t: TFn): string {
  return toCoded(e).code === "media_expired" ? t("app.errors.notEditable") : describeError(e, t);
}

/** Refusals another try doesn't change: no "Nochmal versuchen" (not_found:
 *  another device deleted the project). */
const FINAL: ReadonlySet<string> = new Set(["export_limit", "media_expired", "media_unavailable", "not_found", "timeline_too_long"]);

export function refusedForGood(e: unknown): boolean {
  return FINAL.has(toCoded(e).code ?? "");
}

/** What this page knows of the project is no longer true: read it again. */
const STALE: ReadonlySet<string> = new Set(["export_limit", "media_expired"]);

export function refusedAsStale(e: unknown): boolean {
  return STALE.has(toCoded(e).code ?? "");
}
