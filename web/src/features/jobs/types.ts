/**
 * Job shapes of the /app screens (moved from app/app/page.tsx in
 * UX4): GET /jobs/{id} and what a dashboard card shows of GET /jobs/status.
 */
import type { ErrorParams } from "@/lib/errors";

// What a dashboard card shows of its job (from GET /jobs/status).
export type CardStatus = {
  progress: number;
  message: string;
  status: string;
  /** Place in line while waiting for a free server slot. */
  queuePosition: number | null;
  /** Why it failed / where it is (backend/errors.py codes, UX5). */
  error_code?: string | null;
  error_params?: ErrorParams | null;
  refunded?: boolean | null;
  stage?: string | null;
  stage_params?: ErrorParams | null;
};

export type JobStatus = {
  id: string;
  status:
    | "pending"
    | "processing"
    | "awaiting_review"
    | "done"
    | "error"
    | "cancelled";
  message: string;
  progress: number;
  queue_position?: number | null;
  /** Its error code for everyone but admins (the raw text, UX5). */
  error: string | null;
  error_code?: string | null;
  error_params?: ErrorParams | null;
  refunded?: boolean | null;
  /** Where a running job is (backend/errors.py STAGES). */
  stage?: string | null;
  stage_params?: ErrorParams | null;
  has_output: boolean;
  /** English sentences (what builds before UX5 show). */
  audio_warnings?: string[];
  /** The same as codes (lib/errors.ts audioWarningText), UX5. */
  audio_warning_codes?: string[];
  /** A note on the format (UX6): "smartcam_failed" — speaker tracking
   *  failed and the video was centre-cropped. */
  format_warning?: string | null;
  audio_levels?: { mean_db?: number | null; max_db?: number | null };
  /** Of the source, seconds: from the upload on (0 while unknown), the
   *  analysis' own measure once it is done. */
  duration?: number;
  /** When the analysis (its current attempt) began, Unix seconds; null
   *  before, or a server from before it. Its time left counts from here. */
  analysis_started_at?: number | null;
  cut_ranges?: CutRange[];
  /** What a command before any "Cleo start" would remove beyond a
   *  minute (a "Cleo cut"'s take, a "Cleo finish"'s rest, …): NOT cut by
   *  the analysis, the editor offers each one (src/scene_triggers.py).
   *  Missing on older jobs. */
  cut_suggestions?: CutRange[];
  // The user's saved timeline (job.segments + effects). Seed the editor
  // from this — cut_ranges only describe the automatic cuts.
  edit_segments?: SavedSeg[];
  // Its revision (the /edit-segments revision rule, review F3): a save's
  // base_rev. 0 / missing: never saved with one.
  edit_rev?: number;
  // Segments the served preview.mp4 was built from + its version.
  preview_segments?: [number, number][];
  preview_version?: number;
  // The rebuild of the preview for the stored timeline (a backend that
  // builds it in the background): building / ready / failed / stale.
  preview_status?: "ready" | "building" | "failed" | "stale";
  // GET /jobs/{id}/proxy-video exists: the editor and the Vorschau play
  // it and apply the edit themselves (lib/editPlayback) when its rate
  // lets them (session/proxyPlays.ts). Missing = unknown, probed.
  has_proxy?: boolean;
  /** The proxy's own frame rate: a video faster than 30 fps has one with
   *  every n-th of its frames. Missing (a job analysed before, a server
   *  from before): the video's rate, `fps`. */
  proxy_fps?: number | null;
  /** UT5: GET /jobs/{id}/poster (the first kept frame) answers. */
  has_poster?: boolean;
  caption_preset?: string | null;
  // The video's own frame rate, what the renders cut (the mezz, UT3):
  // the v2 editor's trim frame grid (UX10).
  fps?: number | null;
  // The v2 timeline's thumbnail sprite (GET /jobs/{id}/filmstrip): n
  // tiles of tileW × tileH px, tile i the frame at i · interval s (UX7b).
  // null: none yet (a job from before it gets one on request).
  filmstrip?: { n: number; interval: number; tileW: number; tileH: number } | null;
  // The finished job (done): what the Done view shows.
  outputs?: string[];
  social_caption?: string;
  social_hashtags?: string[];
  hook_clips?: { key: string; title: string; reason: string; start: number; end: number }[];
  /** The uploaded file's name (the v2 editor's default title). */
  filename?: string | null;
  /** The name the user gave the project (rename); wins over the file name. */
  title?: string | null;
  /** Created (Unix seconds). */
  created_at?: number | null;
  /** Last changed (Unix seconds): any write of the job. */
  updated_at?: number | null;
  /** When the whole project goes (Unix seconds; null: no such date). */
  expires_at?: number | null;
  /** The storage rule's dates (Unix seconds, ./deadlines): the end of
   *  editing (the server then answers 410 to an export and a reopen,
   *  whatever exports_left says), and of the finished video (null: never
   *  exported). Missing while the rule is off, and from a server from
   *  before it. */
  edit_until?: number | null;
  keep_until?: number | null;
  /** "Nur Untertitel": the analysis cuts nothing (the Vorschau hides its
   *  cutting step). Missing on servers before PR2. */
  no_cuts?: boolean;
  /** "Ohne Untertitel": no captions (the Vorschau hides its captions step). */
  captions_off?: boolean;
  preset_id?: string | null;
  preset_label?: string | null;
  /** UT4: the caption engine pinned at the first export (v1 / v2). */
  caption_engine?: string | null;
  scene_events?: unknown[];
} & ExportFields;

/** UX11 (backend/exports.py): exports after the first one. */
export type ExportFields = {
  /** Successful exports (instant ones not counted). */
  renders_ok?: number;
  /** How often this video can be exported, and how often still (backend/
   *  exports.py; features/project/exportsInfo words it). null: no limit
   *  holds for this viewer (accounts off, the owner); missing from a
   *  server from before the rule. */
  exports_limit?: number | null;
  exports_left?: number | null;
  /** One per distinct rendered file (aliases of the primary left out). */
  downloads?: { format: string; bytes: number | null }[];
  /** The download's file name per format ({slug}_cleocuts_{aspect}.mp4). */
  download_names?: Record<string, string>;
  /** In the addresses of the project's files (lib/api fileUrl); missing:
   *  accounts off, no finished video, or a server from before it. */
  download_token?: string;
  /** The same, for the finished video's player (GET /watch); missing also
   *  from a server whose player takes the account's token alone. */
  watch_token?: string;
  /** The primary's frame: "9:16", "16:9" or "original". */
  output_aspect?: string | null;
  social_caption_edited?: string | null;
  has_captions_file?: boolean;
  spec_status?: string | null;
  /** A finished speculative render matches: the export is instant. */
  spec_ready?: boolean;
  /** The export's quality (backend/exports.py): the ones it offers, up
   *  to the video's own ("720", "1080", "2160" = 4K; none from a server
   *  before the choice), the one picked unless the user picks another,
   *  and the latest export's (null: from before the choice). */
  export_qualities?: string[];
  export_quality_default?: string;
  render_quality?: string | null;
  /** When the current render left the line, Unix seconds (null: none
   *  yet). The export's time left counts from here. */
  render_started_at?: number | null;
  /** POST /render's answer. */
  instant?: boolean;
  gen?: number;
};

export type SavedSeg = {
  start: number;
  end: number;
  speed?: number;
  fadeIn?: number;
  fadeOut?: number;
  volume?: number;
};

export type CutRange = {
  id: number;
  start: number;
  end: number;
  /** Why the analysis cut it (UX10, backend/cut_kinds.py): "silence",
   *  "filler", "voice_cmd" or "bad_take"; missing on jobs from before. */
  kind?: string;
};
