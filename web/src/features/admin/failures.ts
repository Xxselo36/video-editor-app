/**
 * Why a video failed, in a few words, from the code of its event
 * (backend/main.py _record_event: the job's error code, backend/errors.py;
 * else Modal's, backend/executor_modal.py, or the task queue's,
 * backend/taskq.py). One without words here is named by what failed and
 * shows its code.
 */
import type { AdminKey } from "./messages";
import type { FailureGroup } from "./types";

const NAMES: Record<string, AdminKey> = {
  // Ours, or a provider's
  transcription_unavailable: "f.transcription",
  "provider:groq": "f.transcription",
  "provider:anthropic_spend": "f.claude",
  provider_hold: "f.provider",
  modal_failed: "f.modal",
  analyze_unavailable: "f.modal",
  analyze_missing: "f.modal",
  processing_interrupted: "f.interrupted",
  interrupted: "f.interrupted",
  attempts_exhausted: "f.givenUp",
  server_storage_full: "f.storage",
  server_busy: "f.busy",
  schema_behind: "f.versions",
  protocol_mismatch: "f.versions",
  timeout: "f.analysisTimeout",
  analyze_timeout: "f.analysisTimeout",
  analyze_stalled: "f.analysisStalled",
  render_timeout: "f.exportTimeout",
  render_unavailable: "f.exportDown",
  media_expired: "f.gone",
  media_unavailable: "f.gone",
  // The file's
  no_speech: "f.noSpeech",
  no_audio: "f.noAudio",
  audio_silent: "f.silent",
  no_video: "f.noVideo",
  video_too_short: "f.tooShort",
  video_too_long: "f.tooLong",
  file_too_large: "f.tooLarge",
  picture_too_large: "f.tooManyPixels",
  empty_file: "f.empty",
  unreadable_video: "f.unreadable",
  caption_characters: "f.captionChars",
  // The account's
  no_access: "f.noAccess",
  subscription_required: "f.noPlan",
  quota_exceeded: "f.noMinutes",
  usage_limit: "f.costLimit",
};

/** The name of a group of failures, and its code where the name alone
 *  doesn't say what happened. */
export function failureName(g: Pick<FailureGroup, "code" | "kind">): { key: AdminKey; code: string | null } {
  const key = Object.prototype.hasOwnProperty.call(NAMES, g.code) ? NAMES[g.code] : null;
  if (key) return { key, code: null };
  const known = g.code === "render_failed" || g.code === "processing_failed" || g.code === "unknown";
  return { key: g.kind === "render" ? "f.export" : "f.analysis", code: known ? null : g.code };
}

/** What lies with us first (that is what the owner can do something about),
 *  each as the server sorts it: the most frequent first. */
export function sortFailures(groups: readonly FailureGroup[]): FailureGroup[] {
  const rank = { ours: 0, file: 1, account: 2 } as const;
  return groups
    .map((g, i) => ({ g, i }))
    .sort((a, b) => (rank[a.g.fault] ?? 0) - (rank[b.g.fault] ?? 0) || a.i - b.i)
    .map(({ g }) => g);
}
