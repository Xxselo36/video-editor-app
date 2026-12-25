"""Error, warning and stage codes (UX5): the one catalogue the API, the
pipeline and the task queue's worker share.

Clients get codes, never our raw text:

  job.error_code / error_params   why a job failed (JOB_ERRORS), with the
                                  numbers its message needs
  job.stage / stage_params        where a running job is (STAGES); the
                                  English `message` stays for old clients
  job.audio_warnings              codes (AUDIO_WARNINGS) instead of the
                                  English sentences of before UX5
  HTTP error bodies               {"detail", "code", "params"}: `detail`
                                  unchanged (old clients read it), `code`
                                  a catalogue code, `params` its numbers

The raw exception text stays in job.error — served to admins only
(backend/jobs.py Job.to_dict) and reported to Sentry where it happens.

`catalogue()` is what the web app gets as web/src/lib/errorCodes.json
(backend/tests/test_ux5_contract.py keeps the file in sync); its i18n
check asserts every user-facing code has a message in every language.

This module is stdlib-only apart from backend.db (the transient-error
test): the worker (backend/worker.py) imports it on Modal too.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Mapping

# How many of the characters no caption font has are named.
_CHARS_NAMED = 12

# ── job errors (job.error_code) ──────────────────────────────────────
# code → the English text a job's `message` and (for everyone but
# admins) `error` get for it. New web builds translate the code; builds
# from before UX5 show this text: their friendlyError passes a sentence
# with "Please" through as it is and maps the others by keywords
# ("no speech detected", "no audio track", "render"), so every text here
# either asks something with "Please" or carries the keyword of its old
# mapping. {name}: error_params.

JOB_ERRORS: dict[str, str] = {
    # The video's fault (content), refused or failed.
    "no_speech": "No speech detected in the video.",
    "no_audio": "This video has no audio track.",
    "no_video": "This is an audio file. Please upload a video.",
    "video_too_short": "The video is shorter than {min_seconds} seconds. "
                       "Please upload a longer one.",
    "video_too_long": "The video is longer than {max_minutes} minutes. "
                      "Please upload a shorter one.",
    "file_too_large": "The file is larger than {max_gb} GB. "
                      "Please export it smaller.",
    # More pixels than are taken (backend/length_cap.py MAX_PIXELS): 8K
    # goes at 30 frames a second, 4K at 120. With params.max_fps only the
    # frame rate is too high: _TOO_MANY_FRAMES.
    "picture_too_large": "The video's resolution is too high. "
                         "Please export it smaller, for example in 4K.",
    # A file of 0 bytes (multipart init / presign, POST /jobs).
    "empty_file": "This file is empty. Please choose a video file.",
    "audio_silent": "The audio is silent.",
    "unreadable_video": "The video could not be read. "
                        "Please export it again as MP4 and upload that.",
    # Ours / a provider's.
    "transcription_unavailable": "Transcription is unavailable right now. "
                                 "Please try again in a few minutes.",
    "server_storage_full": "Our servers are busy. "
                           "Please try again in a few minutes.",
    "server_busy": "Our servers are busy. Please try again in a few minutes.",
    # The daily spend cap (backend/main.py _check_spend_cap) or the breaker:
    # new uploads refused, exports too from twice the cap (503 +
    # Retry-After). It counts the last 24 hours, so never "tomorrow": the
    # params say from when on (resets_at).
    "beta_full_today": "The beta is full right now. "
                       "Please try again later.",
    "processing_interrupted":
        "Processing was interrupted. Please upload the video again.",
    "processing_failed": "Processing failed. Please try again.",
    # Renders (the job goes back to review with these).
    "render_failed": "Render failed. Your edits are saved — please open "
                     "the project and export again.",
    "render_unavailable": "The render service is unavailable. "
                          "Please try again later.",
    "render_timeout": "The render took too long. Please try again.",
    # A character no caption font has (captions_v2.CaptionCharactersError;
    # the editor says so before the export, fonts.ts `missing`).
    "caption_characters": "Our captions can't draw {chars}. Please change "
                          "that word or turn the captions off, then export "
                          "again.",
    # Media and billing.
    "media_expired": "This project's files have expired. "
                     "Please upload the video again.",
    "media_unavailable": "The original video is no longer available. "
                         "Please upload it again.",
    "quota_exceeded": "Not enough minutes left. Please choose a plan.",
    "subscription_required": "A plan is required. Please choose one.",
    # The closed beta (backend/access.py): signed in, but nothing grants
    # access (403; with billing on subscription_required instead), and an
    # account's fair-use budget of the cost guard (backend/guard.py: 429
    # with scope, resets_at and Retry-After).
    "no_access": "CleoCuts is a closed beta right now. "
                 "Please sign in with an approved email address.",
    "usage_limit": "Your account has used a lot of processing power. "
                   "Please try again later.",
    # Refusals of the editor / export API (HTTP only today).
    "too_many_active_jobs": "Too many videos in progress. "
                            "Please wait until one is done.",
    "too_many_renders": "Too many exports in progress. "
                        "Please wait until one is done.",
    # Counts the last 24 hours, too (params resets_at).
    "render_limit": "Too many exports of this video in a short time. "
                    "Please try again later.",
    # 409 of POST /render and /reopen with params.limit
    # (backend/exports.py): final, and the last export stays there.
    "export_limit": "This video was exported as often as it can be. The last "
                    "export stays ready to download. Please upload the video "
                    "again for a new version.",
    "stale_rev": "Changed in another tab. Please reload.",
    "doc_not_ready": "The project isn't ready yet. Please try again shortly.",
    "already_rendering": "This video is already being exported. "
                         "Please wait for it.",
    "not_in_review": "This video is already being exported. "
                     "Please wait for it.",
    "auth_required": "Please sign in again.",
}

_TOO_MANY_FRAMES = ("The video has too many frames per second for its size. "
                    "Please export it with at most {max_fps} fps or in a "
                    "lower resolution.")

# Non-fatal notes on a job that still works (job.format_warning, UX6;
# per-script caption support, UT5).
JOB_WARNINGS: dict[str, str] = {
    "script_unsupported": "Captions aren't available for this script yet.",
    "smartcam_failed": "Speaker tracking failed; the video was centre-cropped.",
}

# ── audio warnings (job.audio_warnings) ──────────────────────────────
# From the ffmpeg volumedetect pre-check (backend/pipeline.py
# _precheck_audio), and of the recording as a whole: a film copied only in
# part (pipeline.end_is_missing). Nothing here claims a fix the pipeline
# doesn't make.

AUDIO_WARNINGS: dict[str, str] = {
    "audio_silent": "Audio looks silent — check your microphone is on and not muted.",
    "audio_quiet": "Audio is very quiet — speak closer to the microphone for best results.",
    "audio_clipping": "Audio is clipping at peaks — recording too loud, distortion likely.",
    "video_incomplete": "The file is incomplete: the end of the video is missing. "
                        "Please copy it again and upload it once more.",
}

# The English sentences jobs analysed before UX5 stored (and the code
# each became). Their milder "Audio is on the quiet side but should
# still work." note is gone: nothing to do about it.
_LEGACY_AUDIO: dict[str, str] = {
    text: code for code, text in AUDIO_WARNINGS.items()}
_QUIET_SIDE = "Audio is on the quiet side but should still work."


def audio_warning_texts(values: Any) -> list[str]:
    """job.audio_warnings as the English sentences clients from before
    UX5 show as they are: codes worded, stored sentences kept (also the
    old "quiet side" note), anything else dropped; each once."""
    out: list[str] = []
    for v in values or ():
        text = AUDIO_WARNINGS.get(v) or (str(v) if v in _LEGACY_AUDIO
                                         or v == _QUIET_SIDE else None)
        if text and text not in out:
            out.append(text)
    return out


def audio_warning_codes(values: Any) -> list[str]:
    """job.audio_warnings as codes: stored codes kept, the English
    sentences of older jobs mapped, anything else dropped; each once."""
    out: list[str] = []
    for v in values or ():
        code = v if v in AUDIO_WARNINGS else _LEGACY_AUDIO.get(str(v))
        if code and code not in out:
            out.append(code)
    return out


# ── stages (job.stage) ───────────────────────────────────────────────
# code → the English progress text (job.message) for old clients.
# {name}: stage_params. A stage is coarse; the pipeline's finer messages
# (Whisper's "Transcribing (35%)…") keep the stage they happen in.

STAGES: dict[str, str] = {
    "queued": "queued",   # clients match this message literally
    "analyze.normalize": "Preparing video…",
    "analyze.smartcam": "SmartCam tracking faces…",
    "analyze.transcribe": "Analyzing audio…",
    "analyze.cleanup": "Polishing transcript…",
    "analyze.cuts": "Building preview…",
    "analyze.captions": "Preparing captions…",
    "analyze.done": "Review subtitles",
    "render.prepare": "Preparing render…",
    "render.captions": "Rendering captions {i}/{n}…",
    "render.encode": "Rendering…",
    "render.hooks": "Cutting hooks…",
    "render.finish": "Saving…",
}


class StageMessage(str):
    """A progress message that knows its stage: the English text (what
    progress callbacks always got, so every callback keeps working) plus
    `code` and `params`. The progress writers store all three
    (stage_fields)."""

    code: str
    params: dict[str, Any]

    def __new__(cls, text: str, code: str,
                params: Mapping[str, Any] | None = None) -> "StageMessage":
        obj = super().__new__(cls, text)
        obj.code = code
        obj.params = dict(params or {})
        return obj


def stage_message(code: str, text: str | None = None,
                  **params: Any) -> StageMessage:
    """The progress message of `code`: `text` (a finer English message)
    or the catalogue's, filled in with `params`."""
    if code not in STAGES:
        raise KeyError(f"unknown stage {code!r}")
    tmpl = STAGES[code] if text is None else text
    return StageMessage(_fill(tmpl, params), code, params)


def stage_fields(msg: Any) -> dict[str, Any]:
    """The job fields a progress message writes: always `message`;
    `stage` / `stage_params` too when it is a StageMessage (a plain one
    keeps the stage the job is in)."""
    fields: dict[str, Any] = {"message": str(msg)}
    code = getattr(msg, "code", None)
    if code:
        fields["stage"] = code
        fields["stage_params"] = dict(getattr(msg, "params", None) or {})
    return fields


def stage(code: str, **params: Any) -> dict[str, Any]:
    """Job fields for a stage written directly (store.update(**stage(…)))."""
    return stage_fields(stage_message(code, **params))


# ── HTTP error bodies ────────────────────────────────────────────────
# Codes the API answers with that only the client's code handles (the
# upload protocol, validation); they need no user-facing message.

PROTOCOL_CODES: frozenset[str] = frozenset({
    "bad_request", "invalid_request", "invalid_json", "forbidden",
    "not_found", "not_available", "method_not_allowed", "conflict", "gone",
    "request_too_large", "too_many_requests", "server_error", "bad_gateway",
    "service_unavailable",
    # uploads (backend/uploads.py, lib/chunkedUpload.ts)
    "use_single_put", "bad_ticket", "upload_expired", "storage_error",
    "storage_unavailable", "upload_incomplete", "upload_already_used",
    "bad_part_numbers", "parts_missing", "too_many_uploads",
    "event_required",
    # the editor / media routes
    "proxy_not_ready", "preview_not_ready", "format_not_ready",
    "thumbnail_not_ready", "timeline_too_long", "too_many_segments",
    "invalid_segments", "invalid_payload", "too_many_ids",
    "unknown_caption_preset", "busy", "invalid_title", "not_editable",
    # POST /jobs/{id}/transcribe-span: the video's budget is used up
    "span_limit",
    # POST /render {"source": "stored"} (the Vorschau's Fertigstellen):
    # only the editor can export this job's captions
    "needs_editor",
    # the edit document (UT3, backend/doc.py)
    "no_doc", "doc_read_only", "doc_patch_too_large", "peaks_not_ready",
    "poster_not_ready",
    "bad_format", "bad_rev", "bad_style", "bad_word", "bad_words",
    "clips_not_supported", "duplicate_word_id", "preset_not_live",
    "too_many_words", "unknown_field", "unknown_preset",
    "word_out_of_range", "words_not_monotonic",
    # the timeline filmstrip (UX7b)
    "filmstrip_pending", "filmstrip_unavailable",
    # billing / admin
    "billing_disabled", "unknown_plan", "test_mode_testers_only",
    "already_subscribed", "checkout_failed", "no_subscription",
    "bad_signature", "bad_admin_token", "webhook_failed", "presign_failed",
    # ordering and changing a plan (backend/orders_api.py, change_api.py):
    # their pages are German only and bring their own sentences
    "sale_closed", "texts_changed", "tick_missing", "email_missing",
    "order_busy", "order_ended", "order_pause", "order_required",
    "no_order", "file_mismatch", "no_contract", "same_plan",
    "change_blocked", "change_failed",
    # deleting an account (backend/account_deletion.py), and what its
    # tokens get from then on
    "not_deletable", "clerk_unavailable", "plan_running", "account_deleted",
    # the owner would end a plan whose account is there again
    # (backend/lost_sign_ins.py)
    "sign_in_back",
    # remembered upload defaults (UX6, backend/prefs.py)
    "bad_prefs",
})

# Codes by status, for errors raised with free text.
_STATUS_CODES: dict[int, str] = {
    400: "bad_request", 401: "auth_required", 403: "forbidden",
    404: "not_found", 405: "method_not_allowed", 409: "conflict",
    410: "gone", 413: "request_too_large", 422: "invalid_request",
    429: "too_many_requests", 500: "server_error", 502: "bad_gateway",
    503: "service_unavailable", 507: "server_storage_full",
}

# Free-text details of the routes (prefix match, lower case) → code.
_TEXT_CODES: tuple[tuple[str, str], ...] = (
    ("job not found", "not_found"),
    ("job not in review state", "not_in_review"),
    ("job not ready for review", "not_in_review"),
    ("normalized video no longer on disk", "media_expired"),
    ("preview video not ready", "preview_not_ready"),
    ("requested format not ready", "format_not_ready"),
    ("thumbnail not ready", "thumbnail_not_ready"),
    ("unknown caption preset", "unknown_caption_preset"),
    ("segments must be", "invalid_segments"),
    ("no valid segments", "invalid_segments"),
    ("payload.", "invalid_payload"),
    ("phrases must be", "invalid_payload"),
    ("invalid events payload", "invalid_payload"),
    ("settings must be", "invalid_payload"),
    ("either 'file'", "invalid_payload"),
    ("storage_key not yours", "forbidden"),
    ("days must be", "invalid_payload"),
    ("bad signature", "bad_signature"),
    ("invalid json", "invalid_json"),
    ("invalid payload", "invalid_payload"),
    ("webhook processing failed", "webhook_failed"),
    ("bad admin token", "bad_admin_token"),
    ("presign failed", "presign_failed"),
    ("not found", "not_found"),
)

_CODE_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def http_code(status: int, detail: Any) -> tuple[str, dict[str, Any]]:
    """(code, params) of an HTTP error: a `{"code": …}` detail gives its
    code and the rest as params; a snake_case detail is the code; free
    text goes through _TEXT_CODES, else the status' code."""
    if isinstance(detail, Mapping):
        code = detail.get("code")
        if isinstance(code, str) and code:
            return code, {k: v for k, v in detail.items() if k != "code"}
    if isinstance(detail, str):
        if _CODE_RE.match(detail):
            return detail, {}
        low = detail.strip().lower()
        for prefix, code in _TEXT_CODES:
            if low.startswith(prefix):
                return code, {}
    return _STATUS_CODES.get(int(status), "server_error" if status >= 500
                             else "bad_request"), {}


def http_body(status: int, detail: Any,
              extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The JSON body of an HTTP error: `detail` exactly as before, the
    refusal's extra fields next to it as before ({"detail":
    "file_too_large", "max_gb": 4}), plus `code` and `params`."""
    code, params = http_code(status, detail)
    extra = dict(extra or {})
    return {"detail": detail, **extra, "code": code,
            "params": {**params, **extra}}


def refusal_body(code: str, **params: Any) -> dict[str, Any]:
    """http_body of a refusal answered without an exception (the body
    limit middleware)."""
    return http_body(413 if code in ("file_too_large", "request_too_large")
                     else 400, code, params)


def resets_at_param(when: Any) -> dict[str, str]:
    """{"resets_at": "2026-12-19T10:00:00Z"} for a refusal that knows when
    it ends (usage_limit; quota_exceeded once the charge says when the
    minutes renew): `when` as Unix seconds or an ISO time already, in
    UTC like GET /me's dates. {} without one."""
    if isinstance(when, str):
        return {"resets_at": when} if when else {}
    if isinstance(when, bool) or not isinstance(when, (int, float)):
        return {}
    if not math.isfinite(when) or when <= 0:
        return {}
    try:
        at = datetime.fromtimestamp(when, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return {}
    return {"resets_at": at.strftime("%Y-%m-%dT%H:%M:%SZ")}


# ── classification (backend/main.py WP1 path + backend/worker.py) ────

# The English sentence pipelines from before NoSpeechError raise.
NO_SPEECH_TEXT = "No speech detected in the video."
# How the transcription step says the video has no sound track at all
# (src/audio.py: "Video has no audio track") — an upload POST /jobs
# couldn't probe (no_audio is normally refused there, before the charge).
NO_AUDIO_TEXTS = ("no audio track", "no audio stream", "has no audio")
# The `code` of an upload the normalize can't use
# (pipeline.UnusableMediaError: no picture ffmpeg can decode, the only
# sound in a codec ffprobe doesn't name; its NoVideoError and
# PictureTooLargeError; kept when rebuilt from a Modal analysis): the
# file's, not ours — the analysis_failed event says infra false on both
# paths
# (backend/worker.py _never_readable, backend/main.py
# _analysis_failed); the minutes go back all the same. A codec this
# ffmpeg can't decode (no_decoder) stays ours.
UNUSABLE_MEDIA = ("unreadable_video", "no_video", "picture_too_large")
# The `code` of a failed fetch of the analysis' upload when the upload
# isn't there at all (R2's NoSuchKey, a local file gone) — not a
# transfer to retry: every attempt would fetch nothing again. The job
# fails at once as processing_interrupted ("Please upload the video
# again"), refunded (backend/worker.py _ingest_failure).
UPLOAD_MISSING = "upload_missing"


def analysis_error_code(exc: BaseException, msg: str) -> str | None:
    """job.error_code of a failed analysis, or None when there is no
    specific one (the client shows a generic message)."""
    code = getattr(exc, "code", None)
    if code == "no_speech" or msg.strip() == NO_SPEECH_TEXT:
        return "no_speech"
    if code in ("no_video", "picture_too_large"):
        # sound, no picture (pipeline.NoVideoError): an audio file; or
        # more picture than is taken (pipeline.PictureTooLargeError)
        return code
    if code == UPLOAD_MISSING:
        return "processing_interrupted"
    low = msg.lower()
    if any(t in low for t in NO_AUDIO_TEXTS):
        return "no_audio"
    if msg == "server_storage_full":
        return "server_storage_full"
    if msg == "container_restart":
        return "processing_interrupted"
    if (low.startswith("transcription_unavailable")
            or type(exc).__name__ == "GroqTranscriptionError"):
        return "transcription_unavailable"
    if low.startswith("ffmpeg"):
        # Normalizing the upload failed: a file ffmpeg can't decode.
        return "unreadable_video"
    return None


def render_error_code(exc: BaseException) -> str:
    """job.error_code of a failed render: render_timeout /
    render_unavailable when the render worker gave up
    (pipeline.RenderUnavailableError), render_timeout too when drawing the
    captions took too long here, caption_characters when they hold a
    character no font has, else render_failed."""
    name = type(exc).__name__
    if name == "RenderUnavailableError":
        return ("render_timeout" if getattr(exc, "code", None) == "render_timeout"
                else "render_unavailable")
    if name == "CaptionCharactersError":
        return "caption_characters"
    if name == "CaptionTimeoutError":
        return "render_timeout"
    return "render_failed"


def render_error_params(exc: BaseException) -> dict[str, Any]:
    """job.error_params of a failed render: which characters the captions
    can't be drawn with. For the person's own answer only: they are their
    words, so no message and no log line carries them."""
    if render_error_code(exc) != "caption_characters":
        return {}
    return {"chars": str(getattr(exc, "chars", "") or "?")[:_CHARS_NAMED]}


def is_infra_failure(exc: BaseException, msg: str) -> bool:
    """Analysis failures that are our fault (full disk, IO, ffmpeg,
    restart) give the minutes back. Content problems don't — they
    already cost Groq/Claude time, and a refund would let the same file
    be retried for free forever — except a video with (almost) no
    speech at all (refund_content_failure). The database staying down
    (a finished analysis that couldn't be saved) is ours too."""
    from backend import db
    if msg in ("server_storage_full", "container_restart"):
        return True
    if isinstance(exc, (OSError, MemoryError)) or db.is_transient(exc):
        return True
    return msg.lower().startswith("ffmpeg")


def refund_content_failure(exc: BaseException, code: str | None,
                           no_speech_refund_s: float) -> bool:
    """A content failure whose minutes still go back: no sound track at
    all (never charged), or no speech with less than
    `no_speech_refund_s` of it detected."""
    if code == "no_audio":
        return True
    if code != "no_speech":
        return False
    speech = getattr(exc, "speech_seconds", 0.0) or 0.0
    return float(speech) < no_speech_refund_s


# ── failures in the logs ─────────────────────────────────────────────
# Server logs hold no content (the privacy policy): an exception's
# message can carry what the upload or the transcript holds — ffmpeg's
# dump of the upload (title, comment, GPS position, the device model),
# MoviePy's copy of it, caption characters, a provider's answer. A log
# line names the failure by its class, its message's length and, for an
# ffmpeg failure, ffmpeg's own error lines; the message itself stays in
# job.error and the task's last_error (admins) and goes to Sentry
# (backend/observability.py scrubs it).


def failure_summary(exc: BaseException, **fields: Any) -> str:
    """One log line's worth of `exc`: its class, the classes it came
    from, the length of its message, `fields` as k=v (codes, numbers) —
    a database error's SQLSTATE too (Postgres' message quotes the row it
    failed on) — and last — a message that starts with "ffmpeg" —
    ffmpeg's own error lines (src/ffmpeg_utils.ffmpeg_cause: no input
    dump, paths cut to file names). Never the message."""
    msg = str(exc)
    names, seen = [], set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen and len(names) < 4:
        seen.add(id(cur))
        names.append(type(cur).__name__)
        cur = cur.__cause__ or (None if cur.__suppress_context__
                                else cur.__context__)
    state = getattr(exc, "sqlstate", None)
    if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state):
        fields = {"sqlstate": state, **fields}
    out = " <- ".join(names) + f" ({len(msg)} chars)"
    out += "".join(f" {k}={v}" for k, v in fields.items())
    if msg.lower().startswith("ffmpeg"):
        from src.ffmpeg_utils import ffmpeg_cause
        out += f" ffmpeg: {ffmpeg_cause(msg)}"
    return out


def failure_frames(exc: BaseException) -> str:
    """The traceback of `exc` and of the exceptions it came from, as
    Python prints it — every exception by its class only, never its
    message."""
    import traceback
    chain: list[BaseException] = []
    cur: BaseException | None = exc
    while (cur is not None and all(cur is not c for c in chain)
           and len(chain) < 4):
        chain.append(cur)
        cur = cur.__cause__ or (None if cur.__suppress_context__
                                else cur.__context__)
    parts = []
    for i, e in enumerate(reversed(chain)):
        if i:
            parts.append("\nThe above exception was the direct cause of "
                         "the following exception:\n\n"
                         if e.__cause__ is not None else
                         "\nDuring handling of the above exception, "
                         "another exception occurred:\n\n")
        kind = type(e)
        name = (kind.__qualname__ if kind.__module__ == "builtins"
                else f"{kind.__module__}.{kind.__qualname__}")
        parts.append("Traceback (most recent call last):\n"
                     + "".join(traceback.format_list(
                         traceback.extract_tb(e.__traceback__)))
                     + f"{name}\n")
    return "".join(parts)


def job_error(code: str | None, **params: Any) -> dict[str, Any]:
    """The client-facing fields of a failed job: error_code, error_params
    and the catalogue's English `message` for it ("Processing failed."
    without a known code) — never the raw text, which goes to `error`."""
    return {"error_code": code, "error_params": dict(params),
            "message": public_text(code, params)}


def no_error() -> dict[str, Any]:
    """The fields that clear a job's last error (a new render starts)."""
    return {"error": None, "error_code": None, "error_params": {}}


def public_text(code: str | None, params: Mapping[str, Any] | None = None) -> str:
    """The catalogue's English text of a failure ("Processing failed."
    without a known code)."""
    params = params or {}
    tmpl = JOB_ERRORS.get(code or "", JOB_ERRORS["processing_failed"])
    if code == "picture_too_large" and params.get("max_fps"):
        tmpl = _TOO_MANY_FRAMES
    return _fill(tmpl, params)


def public_error(error: str | None, code: str | None,
                 params: Mapping[str, Any] | None = None) -> str | None:
    """What a non-admin sees of job.error: the catalogue's English text
    for its code (public_text), never the raw text — that may hold
    paths, provider answers or transcript words. Old clients word it as
    they always did (JOB_ERRORS); new ones read error_code."""
    if not error:
        return None
    return public_text(code, params)


# ── export for the web app ───────────────────────────────────────────


def user_error_codes() -> list[str]:
    """Codes a user can see as an error message (need an i18n key)."""
    return sorted(JOB_ERRORS)


def catalogue() -> dict[str, Any]:
    """web/src/lib/errorCodes.json."""
    return {
        "errors": user_error_codes(),
        "warnings": sorted(JOB_WARNINGS),
        "audio_warnings": sorted(AUDIO_WARNINGS),
        "stages": sorted(STAGES),
        "protocol": sorted(PROTOCOL_CODES - set(JOB_ERRORS)),
    }


def _fill(tmpl: str, params: Mapping[str, Any]) -> str:
    out = tmpl
    for k, v in params.items():
        out = out.replace("{" + k + "}", str(v))
    return out
