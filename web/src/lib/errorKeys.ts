/**
 * Backend code → message key (UX5). The codes come from backend/errors.py
 * (exported as ./errorCodes.json by the backend tests); the i18n check
 * (scripts/i18n-check.mjs, rule "codes") asserts every code there has a
 * key here and the key exists in every language. Pure data — the check
 * evaluates this file on its own. Wording: lib/errors.ts describeError.
 */
import type { MessageKey } from "../i18n/messages/en";

/** Why a job failed / a request was refused (job.error_code, the error body's `code`). */
export const ERROR_KEYS: Record<string, MessageKey> = {
  already_rendering: "app.notice.alreadyExporting",
  audio_silent: "app.audio.silent",
  auth_required: "app.errors.signInRequired",
  // What the beta may use in 24 hours is used up (503): not for good, and not
  // "until tomorrow" (lib/errors says from when on: UNTIL_KEYS).
  beta_full_today: "app.errors.betaFullToday",
  // 409s of POST /jobs/{id}/reopen (UX11): running, or a failed analysis
  busy: "app.errors.busy",
  // An export stopped at a character no caption font has (params.chars).
  caption_characters: "app.errors.captionCharacters",
  doc_not_ready: "app.errors.docNotReady",
  // An upload of 0 bytes (400; also refused when picked, StartScreen).
  empty_file: "app.errors.emptyFile",
  // A video exported as often as it can be (409 of POST /render and
  // /reopen, params.limit): final.
  export_limit: "app.errors.exportLimit",
  // With what the browser knows of the video, lib/errors says more: its
  // size or length, and what goes (the same for video_too_long).
  file_too_large: "app.errors.fileTooLargeMax",
  media_expired: "app.errors.expired",
  media_unavailable: "app.errors.mediaUnavailable",
  // Closed beta: signed in, but the account isn't approved (403; with
  // billing on the backend answers subscription_required instead).
  no_access: "app.errors.noAccess",
  no_audio: "app.errors.noAudioTrack",
  no_speech: "app.errors.noSpeech",
  no_video: "app.errors.noVideoTrack",
  not_editable: "app.errors.notEditable",
  not_in_review: "app.notice.alreadyExporting",
  // More pixels than are taken, a frame or a second (413; also refused
  // before the upload: lib/uploadLimits).
  picture_too_large: "app.errors.pictureTooLarge",
  processing_failed: "app.errors.generic",
  processing_interrupted: "app.errors.processingInterrupted",
  quota_exceeded: "app.errors.quotaExceeded",
  render_failed: "app.errors.renderFailed",
  render_limit: "app.errors.renderLimit",
  render_timeout: "app.errors.renderFailed",
  render_unavailable: "app.errors.renderFailed",
  server_busy: "app.errors.serverBusy",
  server_storage_full: "app.errors.serverBusy",
  stale_rev: "app.errors.staleRev",
  subscription_required: "app.errors.subscriptionRequired",
  too_many_active_jobs: "app.errors.tooManyJobs",
  too_many_renders: "app.errors.tooManyRenders",
  transcription_unavailable: "app.errors.serverBusy",
  unreadable_video: "app.errors.unreadableVideo",
  // The account's fair-use limit for now (429, params scope, resets_at).
  usage_limit: "app.errors.usageLimit",
  video_too_long: "app.errors.videoTooLongMax",
  video_too_short: "app.errors.videoTooShort",
};

/** Full for now, where the server says from when on it goes again (params
 *  resets_at): with {time}. */
export const UNTIL_KEYS: Record<string, MessageKey> = {
  beta_full_today: "app.errors.betaFullUntil",
  render_limit: "app.errors.renderLimitUntil",
};

/** Codes the browser itself gives a failure (no server answer to go by). */
export const CLIENT_ERROR_KEYS: Record<string, MessageKey> = {
  connection_lost: "app.errors.connection",
  // The upload code (a chunk) of this build is gone: a new one is live.
  app_updated: "app.errors.appUpdated",
  upload_interrupted: "app.errors.interrupted",
  // The picked file can't be read any more (lib/fileGone).
  file_gone: "app.errors.fileGone",
  server_no_response: "app.errors.serverNoResponse",
  // Refusals the upload protocol answers with (backend "protocol" codes).
  too_many_uploads: "app.errors.serverBusy",
  // More from one address than the server takes in a minute (429).
  too_many_requests: "app.errors.serverBusy",
  storage_unavailable: "app.errors.serverBusy",
  request_too_large: "app.errors.tooLarge",
  not_found: "app.errors.expired",
  // An export that would play longer than one may (400, params.max_seconds).
  timeline_too_long: "app.errors.timelineTooLong",
};

/** The v2 opt-in (Projects tiles) words these refusals on their own —
 *  not as "servers are busy": the video doesn't fit the server's disk
 *  right now (507), or too many uploads were started (429). The v1
 *  dashboard keeps ERROR_KEYS / CLIENT_ERROR_KEYS' wording. */
export const V2_ERROR_KEYS: Record<string, MessageKey> = {
  server_storage_full: "app.errors.serverStorageFull",
  too_many_uploads: "app.errors.tooManyUploads",
};

/** Notes on a job that still works. */
export const WARNING_KEYS: Record<string, MessageKey> = {
  script_unsupported: "app.warnings.scriptUnsupported",
  smartcam_failed: "app.warnings.smartcamFailed",
};

/** job.audio_warnings. */
export const AUDIO_WARNING_KEYS: Record<string, MessageKey> = {
  audio_clipping: "app.audio.clipping",
  audio_quiet: "app.audio.quiet",
  audio_silent: "app.audio.silent",
  video_incomplete: "app.warnings.videoIncomplete",
};

/** job.stage: where a running job is. */
export const STAGE_KEYS: Record<string, MessageKey> = {
  queued: "app.stage.queued",
  "analyze.normalize": "app.stage.analyze.normalize",
  "analyze.smartcam": "app.stage.analyze.smartcam",
  "analyze.transcribe": "app.stage.analyze.transcribe",
  "analyze.cleanup": "app.stage.analyze.cleanup",
  "analyze.cuts": "app.stage.analyze.cuts",
  "analyze.captions": "app.stage.analyze.captions",
  "analyze.done": "app.stage.analyze.done",
  "render.prepare": "app.stage.render.prepare",
  "render.captions": "app.stage.render.captions",
  "render.encode": "app.stage.render.encode",
  "render.hooks": "app.stage.render.hooks",
  "render.finish": "app.stage.render.finish",
};
