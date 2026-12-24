/**
 * The pure part of the jobs store (UX12, PLAN_TECH §UX12 / tech.md §6.3):
 * what this device keeps of a project, what the server says about it,
 * and how the two make the project a tile shows. No storage, no network
 * — jobsStore.ts does that; this file is what the unit tests cover.
 *
 * localStorage keeps ids, display names and upload records only — never
 * a status or an English message (the server is asked for those).
 */
import type { ErrorParams } from "@/lib/errors";
import type { JobStatusRow } from "@/lib/jobStatus";
import type { VideoPicture } from "@/lib/mp4Header";
import type { UploadSettings } from "@/features/upload/uploadJob";
import type { LastUsedPrefs } from "@/features/start/lastUsed";
import { VIDEO_EXT } from "@/features/start/videoExts";
import { daysUntil, editingOver, monthsSince, toMsTime } from "./days";
import type { SavedSeg } from "./types";

/** An upload that has no job yet (its id is `upl-…`). */
export type UploadRecord = {
  /** 0–100, as of the last heartbeat (the live value is in memory). */
  pct?: number;
  /** Last heartbeat of the tab that uploads (ms epoch): another tab — or
   *  this one after a reload — tells a live upload from a dead one. */
  lastProgressAt?: number;
  /** Continues an interrupted upload of the same file. */
  resuming?: boolean;
  /** The file is stored and POST /jobs went out: the job may exist —
   *  no cancel any more ("Starting…"). */
  starting?: boolean;
  /** Why it stopped (lib/errors.ts codes); none while it runs. */
  errorCode?: string | null;
  errorParams?: ErrorParams | null;
  /** What POST /jobs gets: "Try again" after a reload asks for the file
   *  again and starts it with these. */
  settings?: UploadSettings;
  /** The start screen's choices as wanted (features/start/choices
   *  lastUsedPrefs): its POST /jobs remembers them as "Zuletzt benutzt",
   *  also after a reload ("Try again"), and the same video picked again
   *  comes back with them. */
  lastUsed?: LastUsedPrefs;
  /** Waits for "Los geht's" in the tab that uploads it (another tab of
   *  the browser shows it so). */
  awaitingGo?: boolean;
  /** "any": the file came from the unfiltered iOS input ("Pick anyway",
   *  iOS converted it): "Continue upload" opens that one again. */
  source?: "any";
};

/** What this device keeps of a project (cleocuts.jobs.v2). */
export type LocalJob = {
  jobId: string;
  /** Created (ms epoch). */
  timestamp: number;
  /** Picked here as an upload: when POST /jobs made the job of it (ms
   *  epoch; `timestamp` is the pick). */
  startedAt?: number;
  /** The uploaded file's name. */
  filename: string;
  fileSize?: number;
  /** The name the user gave it here (the server's title wins). */
  name?: string | null;
  presetId?: string | null;
  /** English label of a pre-UX6 workflow (presets.legacy). */
  presetLabel?: string | null;
  upload?: UploadRecord;
  /** "cancel_too_late": cancelled after POST /jobs had created the job,
   *  which was already running (the tile says so). */
  note?: string;
  /** Picked here: the source's picture as this device read it from the
   *  file's header (lib/mp4Header: size as shown, average frame rate) —
   *  the time its analysis takes (analysisEta). */
  picture?: VideoPicture;
};

/** What the server says about a project (GET /jobs?fields=summary, the
 *  status rows). Times in ms. */
export type RemoteJob = {
  id: string;
  status: string;
  message: string;
  progress: number;
  queuePosition: number | null;
  stage: string | null;
  stageParams: ErrorParams | null;
  errorCode: string | null;
  errorParams: ErrorParams | null;
  refunded: boolean | null;
  hasOutput: boolean;
  /** When the whole project goes (null: no such date, or Cleo works on it). */
  expiresAt: number | null;
  /** The storage rule's dates (./deadlines): until when it can be edited,
   *  and until when its finished video stays (null: never exported).
   *  undefined: the rule is off, or a server from before it. */
  editUntil?: number | null;
  keepUntil?: number | null;
  title: string | null;
  filename: string | null;
  createdAt: number | null;
  duration: number | null;
  /** When the analysis began (ms; null: not yet, or a server from before it). */
  analysisStartedAt: number | null;
  presetId: string | null;
  presetLabel: string | null;
  /** Back in review after a failed export (edits kept). */
  renderFailed: boolean;
  /** ms; changes with every edit, export and rename (a revision). */
  updatedAt: number | null;
  /** The export's generation (renders_ok): in its download link. */
  rendersOk: number;
  /** The token in its download link (lib/api fileUrl); null: the answer has
   *  none (GET /jobs?fields=summary: no row has the link; accounts off). */
  downloadToken: string | null;
  /** GET /jobs/{id}/poster has a frame (the analysis made one). */
  hasPoster: boolean;
  /** Length of the video the saved timeline makes (s); null until known. */
  outputSeconds: number | null;
};

/** The server doesn't know the job (deleted after its retention, or not
 *  this account's). */
export const MISSING = "missing" as const;
export type Remote = RemoteJob | typeof MISSING;

export type ProjectState =
  | "uploading"
  | "upload_failed"
  | "unknown" // not asked yet
  | "processing"
  | "ready" // in review, never exported
  | "edited" // in review again after an export
  | "exporting"
  | "exported"
  | "failed"
  | "expired";

export type Project = {
  id: string;
  state: ProjectState;
  /** Title, name or file name ("" = untitled). */
  name: string;
  filename: string;
  /** ms epoch. */
  createdAt: number;
  /** An upload picked here: when its job was made (LocalJob). */
  startedAt: number | null;
  /** Of the source (seconds; null: unknown): the server knows it from
   *  the upload on, the time left of the analysis is reckoned from it. */
  duration: number | null;
  /** When the server began the analysis (ms; null: not yet, or a server
   *  from before it): its time left counts from it (workProgress). */
  analysisStartedAt: number | null;
  /** The source's picture as this device read it at the pick (LocalJob);
   *  null: not known here. With `duration`, the time its analysis takes. */
  picture: VideoPicture | null;
  presetId: string | null;
  presetLabel: string | null;
  progress: number;
  queuePosition: number | null;
  stage: string | null;
  stageParams: ErrorParams | null;
  errorCode: string | null;
  errorParams: ErrorParams | null;
  refunded: boolean | null;
  hasOutput: boolean;
  /** ms epoch, null = kept. */
  expiresAt: number | null;
  /** RemoteJob.editUntil, .keepUntil (undefined: the storage rule is off). */
  editUntil?: number | null;
  keepUntil?: number | null;
  renderFailed: boolean;
  /** The server's updated_at (ms): the project's revision. */
  updatedAt: number | null;
  /** RemoteJob.rendersOk (0 until the server said). */
  rendersOk: number;
  /** RemoteJob.downloadToken. */
  downloadToken: string | null;
  /** RemoteJob.hasPoster. */
  hasPoster: boolean;
  /** What a row shows as the length: the cut video's (RemoteJob
   *  outputSeconds), else the source's (seconds; null: unknown, also
   *  finishedLength). */
  length: number | null;
  /** LocalJob.note. */
  note: string | null;
  upload: UploadRecord | null;
  /** On this device's list (else: only the account's server list). */
  local: boolean;
};

const num = (v: unknown): number | null => (typeof v === "number" && isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const obj = (v: unknown): ErrorParams | null =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as ErrorParams) : null;

/** A stored picture, when it is one (positive numbers; the list is this
 *  device's storage: anything else is no picture). */
function storedPicture(v: unknown): VideoPicture | null {
  const p = v as Partial<VideoPicture> | null | undefined;
  if (!p || typeof p !== "object") return null;
  const { width, height, fps } = p;
  return [width, height, fps].every((n) => typeof n === "number" && Number.isFinite(n) && n > 0)
    ? { width: width as number, height: height as number, fps: fps as number }
    : null;
}

/** A server row (summary list, status row or full job) → RemoteJob. */
export function remoteFrom(raw: Record<string, unknown> | JobStatusRow): RemoteJob {
  const r = raw as Record<string, unknown>;
  const status = String(r.status ?? "");
  const errorCode = str(r.error_code);
  return {
    id: String(r.id ?? ""),
    status,
    message: typeof r.message === "string" ? r.message : "",
    progress: num(r.progress) ?? 0,
    queuePosition: num(r.queue_position) && (r.queue_position as number) > 0 ? (r.queue_position as number) : null,
    stage: str(r.stage),
    stageParams: obj(r.stage_params),
    errorCode,
    errorParams: obj(r.error_params),
    refunded: typeof r.refunded === "boolean" ? r.refunded : null,
    hasOutput: Boolean(r.has_output),
    expiresAt: toMsTime(r.expires_at),
    editUntil: r.edit_until === undefined ? undefined : toMsTime(r.edit_until),
    keepUntil: r.keep_until === undefined ? undefined : toMsTime(r.keep_until),
    title: str(r.title),
    filename: str(r.filename),
    createdAt: toMsTime(r.created_at),
    duration: num(r.duration) && (r.duration as number) > 0 ? (r.duration as number) : null,
    analysisStartedAt: toMsTime(r.analysis_started_at),
    presetId: str(r.preset_id),
    presetLabel: str(r.preset_label),
    renderFailed: status === "awaiting_review" && Boolean(errorCode || str(r.error)),
    updatedAt: toMsTime(r.updated_at),
    rendersOk: num(r.renders_ok) ?? 0,
    downloadToken: str(r.download_token),
    hasPoster: Boolean(r.has_poster),
    outputSeconds: num(r.output_seconds) && (r.output_seconds as number) > 0 ? (r.output_seconds as number) : null,
  };
}

export const isUploadId = (id: string) => id.startsWith("upl-");

/** A running job is an export (not an analysis): its stage says so, or —
 *  waiting for a render slot ("queued") — it was in review or exported
 *  before (`exportHint`). */
function exporting(r: RemoteJob, exportHint: boolean): boolean {
  if (r.stage?.startsWith("render.")) return true;
  if (r.stage?.startsWith("analyze.")) return false;
  return exportHint || r.hasOutput || /render/i.test(r.message);
}

/** Past the day it goes. Under the storage rule it stays until the day a
 *  screen named is over for the viewer (the server deletes it later
 *  still); without the rule, to the minute. */
function isOver(r: RemoteJob, now: number): boolean {
  if (r.expiresAt === null) return false;
  return r.keepUntil === undefined ? r.expiresAt <= now : daysUntil(r.expiresAt, now) < 0;
}

export function stateOf(
  local: LocalJob | undefined,
  remote: Remote | undefined,
  { now, exportHint = false }: { now: number; exportHint?: boolean },
): ProjectState {
  if (local && (isUploadId(local.jobId) || local.upload)) {
    return local.upload?.errorCode ? "upload_failed" : "uploading";
  }
  if (remote === MISSING) return "expired";
  if (!remote) return "unknown";
  if (isOver(remote, now)) return "expired";
  switch (remote.status) {
    case "pending":
    case "processing":
      return exporting(remote, exportHint) ? "exporting" : "processing";
    case "awaiting_review":
      // (Its time to edit over, an exported one is its finished video, also
      // where that is missing: what the server makes of it soon.)
      if (editingOver(remote, now) && (remote.hasOutput || typeof remote.keepUntil === "number")) return "exported";
      return remote.hasOutput ? "edited" : "ready";
    case "done":
      return "exported";
    case "error":
    case "cancelled":
      return "failed";
    default:
      return "unknown";
  }
}

/** Polled until it settles: running on the server, or not asked yet. */
export function needsPoll(p: Project): boolean {
  return p.state === "processing" || p.state === "exporting" || p.state === "unknown";
}

/** The length of a project whose time to edit is over is its finished
 *  video's: none where the server doesn't know that, and not the open
 *  timeline's (opened again, it may be another cut). */
function finishedLength(r: RemoteJob): number | null {
  return r.status === "done" ? r.outputSeconds : null;
}

/** When a video was put up: picked `here` (its upload took a while), but not
 *  after its job was made `there`: then the time from here is wrong (a clock
 *  that ran ahead, before anybody had said what time it is). */
const putUpAt = (here: number | null, there: number | null): number =>
  here !== null && there !== null ? Math.min(here, there) : (here ?? there ?? 0);

export function buildProject(
  id: string,
  local: LocalJob | undefined,
  remote: Remote | undefined,
  opts: { now: number; exportHint?: boolean },
): Project {
  const r = remote && remote !== MISSING ? remote : null;
  const state = stateOf(local, remote, opts);
  return {
    id,
    state,
    name: r?.title ?? local?.name ?? (local?.filename || r?.filename || ""),
    filename: local?.filename || r?.filename || "",
    createdAt: putUpAt(local?.timestamp || null, r?.createdAt ?? null),
    startedAt: local?.startedAt ?? null,
    duration: r?.duration ?? null,
    analysisStartedAt: r?.analysisStartedAt ?? null,
    picture: storedPicture(local?.picture),
    presetId: local?.presetId ?? r?.presetId ?? null,
    presetLabel: local?.presetLabel ?? r?.presetLabel ?? null,
    progress: local?.upload?.pct ?? r?.progress ?? 0,
    queuePosition: r?.queuePosition ?? null,
    stage: r?.stage ?? null,
    stageParams: r?.stageParams ?? null,
    errorCode: local?.upload?.errorCode ?? r?.errorCode ?? null,
    errorParams: local?.upload?.errorParams ?? r?.errorParams ?? null,
    refunded: r?.refunded ?? null,
    hasOutput: r?.hasOutput ?? false,
    expiresAt: r?.expiresAt ?? null,
    editUntil: r?.editUntil,
    keepUntil: r?.keepUntil,
    renderFailed: r?.renderFailed ?? false,
    updatedAt: r?.updatedAt ?? null,
    rendersOk: r?.rendersOk ?? 0,
    downloadToken: r?.downloadToken ?? null,
    hasPoster: r?.hasPoster ?? false,
    length: r && state === "exported" && editingOver(r, opts.now) ? finishedLength(r) : (r?.outputSeconds ?? r?.duration ?? null),
    note: local?.note ?? null,
    upload: local?.upload ?? (local && isUploadId(local.jobId) ? {} : null),
    local: Boolean(local),
  };
}

/** Every project of the device's list and the account's server list (if
 *  any), newest first. */
export function mergeProjects(
  locals: LocalJob[],
  remotes: Map<string, Remote>,
  serverIds: string[] | null,
  opts: { now: number; exportHints?: Set<string> },
): Project[] {
  const byId = new Map<string, Project>();
  const hint = (id: string) => opts.exportHints?.has(id) ?? false;
  for (const l of locals) {
    byId.set(l.jobId, buildProject(l.jobId, l, remotes.get(l.jobId), { now: opts.now, exportHint: hint(l.jobId) }));
  }
  for (const id of serverIds ?? []) {
    if (byId.has(id)) continue;
    byId.set(id, buildProject(id, undefined, remotes.get(id), { now: opts.now, exportHint: hint(id) }));
  }
  return [...byId.values()].sort((a, b) => b.createdAt - a.createdAt);
}

// ── the stored list ──────────────────────────────────────────────────

/** At most this many projects are kept on a device (oldest go first). */
export const MAX_LOCAL = 100;

/** The stored list, cleaned: one entry per id (the first), newest first. */
export function parseLocal(raw: string | null): LocalJob[] {
  if (!raw) return [];
  let v: unknown;
  try {
    v = JSON.parse(raw);
  } catch {
    return [];
  }
  if (!Array.isArray(v)) return [];
  const seen = new Set<string>();
  const out: LocalJob[] = [];
  for (const e of v) {
    if (!e || typeof e !== "object") continue;
    const j = e as Partial<LocalJob>;
    if (typeof j.jobId !== "string" || !j.jobId || seen.has(j.jobId)) continue;
    seen.add(j.jobId);
    out.push({
      ...j,
      jobId: j.jobId,
      timestamp: typeof j.timestamp === "number" ? j.timestamp : 0,
      filename: typeof j.filename === "string" ? j.filename : "",
    } as LocalJob);
  }
  return out.sort((a, b) => b.timestamp - a.timestamp);
}

/** The list to store: newest first, capped (uploads are never dropped). */
export function capLocal(list: LocalJob[]): LocalJob[] {
  const sorted = [...list].sort((a, b) => b.timestamp - a.timestamp);
  if (sorted.length <= MAX_LOCAL) return sorted;
  const keep = sorted.filter((j) => isUploadId(j.jobId));
  for (const j of sorted) {
    if (keep.length >= MAX_LOCAL) break;
    if (!isUploadId(j.jobId)) keep.push(j);
  }
  return keep.sort((a, b) => b.timestamp - a.timestamp);
}

// ── migration from the lists of before UX12 ──────────────────────────

/** A card of lib/activeJobs (cleocuts.activeJobs.v1), as stored. */
type LegacyCard = {
  jobId?: unknown;
  phase?: unknown;
  timestamp?: unknown;
  filename?: unknown;
  fileSize?: unknown;
  presetId?: unknown;
  presetLabel?: unknown;
  uploadPct?: unknown;
  error?: unknown;
  errorCode?: unknown;
  errorParams?: unknown;
};

/** An entry of lib/library (cleo-library-v1), as stored. */
type LegacyEntry = { jobId?: unknown; timestamp?: unknown; filename?: unknown; presetId?: unknown; presetLabel?: unknown };

function list(raw: string | null): Record<string, unknown>[] {
  if (!raw) return [];
  try {
    const v = JSON.parse(raw) as unknown;
    return Array.isArray(v) ? v.filter((e): e is Record<string, unknown> => Boolean(e) && typeof e === "object") : [];
  } catch {
    return [];
  }
}

export type Migrated = {
  jobs: LocalJob[];
  /** Ids whose card said "rendering": a queued status is an export. */
  exporting: string[];
};

/**
 * The cards (activeJobs) and the library of a device from before UX12 as
 * the new list: ids, names and upload records — the statuses and English
 * sentences they stored are dropped (the server is asked). An upload card
 * left from an earlier page load can't be running any more: it becomes a
 * failed upload ("Try again"). `legacyCode` maps a card's stored English
 * sentence to its code (lib/legacyCards).
 */
export function migrateLegacy(
  activeRaw: string | null,
  libraryRaw: string | null,
  legacyCode: (text: string) => { code: string | null; params?: ErrorParams | null },
): Migrated {
  const jobs = new Map<string, LocalJob>();
  const exportingIds: string[] = [];
  for (const c of list(activeRaw) as LegacyCard[]) {
    if (typeof c.jobId !== "string" || !c.jobId || jobs.has(c.jobId)) continue;
    const entry: LocalJob = {
      jobId: c.jobId,
      timestamp: typeof c.timestamp === "number" ? c.timestamp : 0,
      filename: typeof c.filename === "string" ? c.filename : "",
      presetId: typeof c.presetId === "string" ? c.presetId : null,
      presetLabel: typeof c.presetLabel === "string" ? c.presetLabel : null,
    };
    if (typeof c.fileSize === "number") entry.fileSize = c.fileSize;
    if (c.phase === "uploading" || isUploadId(c.jobId)) {
      if (!isUploadId(c.jobId)) continue; // can't happen; never a job id with an upload record
      const coded =
        typeof c.errorCode === "string" && c.errorCode
          ? { code: c.errorCode, params: (c.errorParams as ErrorParams) ?? null }
          : typeof c.error === "string" && c.error
            ? legacyCode(c.error)
            : { code: "upload_interrupted", params: null };
      entry.upload = {
        pct: typeof c.uploadPct === "number" ? c.uploadPct : 0,
        errorCode: coded.code ?? "upload_interrupted",
        errorParams: coded.params ?? null,
      };
    } else if (c.phase === "rendering") {
      exportingIds.push(c.jobId);
    }
    jobs.set(c.jobId, entry);
  }
  for (const e of list(libraryRaw) as LegacyEntry[]) {
    if (typeof e.jobId !== "string" || !e.jobId) continue;
    const prev = jobs.get(e.jobId);
    const entry: LocalJob = {
      jobId: e.jobId,
      timestamp: typeof e.timestamp === "number" ? e.timestamp : 0,
      filename: typeof e.filename === "string" ? e.filename : "",
      presetId: typeof e.presetId === "string" ? e.presetId : null,
      presetLabel: typeof e.presetLabel === "string" ? e.presetLabel : null,
    };
    // A job on both lists: the card's (older) creation time and name.
    jobs.set(e.jobId, prev ? { ...entry, ...prev, filename: prev.filename || entry.filename } : entry);
  }
  return { jobs: [...jobs.values()], exporting: exportingIds };
}

/** `extra` added to `base` where `base` lacks the id. */
export function mergeLocal(base: LocalJob[], extra: LocalJob[]): LocalJob[] {
  const ids = new Set(base.map((j) => j.jobId));
  return capLocal([...base, ...extra.filter((j) => !ids.has(j.jobId))]);
}

// ── what the page shows ──────────────────────────────────────────────

/**
 * Accounts on and no project to show: on to the start screen only when
 * the account's list really loaded and is empty ("redirect"); when it
 * couldn't be loaded (offline, a 5xx) the page says so with a retry
 * ("retry") — a transient error must not look like "no projects".
 * "wait" until the first answer; "show" when there is something.
 */
export function emptyListAction(s: {
  ready: boolean;
  serverLoaded: boolean;
  count: number;
}): "wait" | "show" | "redirect" | "retry" {
  if (s.count > 0) return "show";
  if (!s.ready) return "wait";
  return s.serverLoaded ? "redirect" : "retry";
}

/** "Folge_12_mit_einem_sehr_langen_Namen.mp4" → "Folge_12_mit…Namen.mp4"
 *  (the extension stays visible). */
export function middleEllipsis(name: string, max = 34): string {
  const chars = [...name];
  if (chars.length <= max) return name;
  const tail = Math.max(8, Math.floor((max - 1) * 0.4));
  const head = max - 1 - tail;
  return `${chars.slice(0, head).join("")}…${chars.slice(chars.length - tail).join("")}`;
}

/** A project's name as the Vorschau shows it: "Morgenroutine.mov" →
 *  "Morgenroutine". Only a video file's extension goes (the ones the
 *  uploads take), so a title keeps its dots ("Folge 2.10"); a name that
 *  is only an extension stays as it is. */
export function displayName(name: string): string {
  const base = name.replace(VIDEO_EXT, "");
  return base.trim() ? base : name;
}

/** How long the edit plays (s): its clips at their speed. */
export function timelineSeconds(segments: readonly SavedSeg[] = []): number {
  let total = 0;
  for (const s of segments) total += Math.max(0, s.end - s.start) / (s.speed && s.speed > 0 ? s.speed : 1);
  return total;
}

/** Whole days until `expiresAt` (≥ 0), or null. */
export function daysLeft(expiresAt: number | null, now: number): number | null {
  if (expiresAt === null) return null;
  return Math.max(0, Math.ceil((expiresAt - now) / 86_400_000));
}

// ── how long the analysis takes ──────────────────────────────────────
// Seconds from the analysis' start to ready (the span the time left
// counts), by the source's work rate r — its pixels per second against
// 1080p30 (workRate: 1 for 1080p30, every smaller format and a picture
// not read here; 4 for 4K30, 8 for 4K60):
//   25 s + 5 s × (r − 1) + 0.25 s × r per second of video.
// At r = 1 that is 25 s plus a quarter of the length: the estimate
// production shows today, fitted to the owner's live runs of 1080p
// videos (Dec 2026; "Los": from the tap, "start": from the analysis'
// start): 30 s took 31 (Los), 60 s 38 (Los), 180 s 47 (start), 601 s
// 161 (Los, three at once).
// A heavier format costs per second of video in step with its pixels;
// its fixed part grows only a little. The cost tests on Modal
// (.github/scripts/cost_test.py; synthetic clips with sensor noise):
//   4K30 SDR H.264, 1.09 min    115 s     estimate 105
//   4K30 HDR, 2.07 min          125 s     estimate 164
//   4K30 HDR, 10.0 min          626 s     estimate 641
//   4K60 HDR, 2.07 min          393 s     estimate 308
//   4K60 HDR, 5.05 min          666 s     estimate 666
// (4K60 below 2 minutes was never measured, and these runs are from
// before the HDR resize moved ahead of the tonemap: recalibrate after a
// cost test with it.) The same tests' 1080p30 clips (16 Mbit/s with
// noise) ran 1.1-2.2 times the estimate — 1.09 min 60-89 s, 3.11 min
// 80-112 s, 10 min 280-281 s; 1080p HDR 2.07 min 84 s — while the live
// runs ran at it: which of the two the 1080p line follows is the
// owner's call. Rather a little long than short — the percent
// (workProgress.ts timeLeft) cuts it short near the end.
const ETA = { fixed: 25, fixedPerRate: 5, perSecond: 0.25 };
/** Pixels per second beyond this many 1080p30s count no further (junk,
 *  or a format far beyond the runs: 4K120 is 16). */
export const MAX_WORK_RATE = 16;

/** A source's pixels per second against 1080p30 (1920 × 1080 × 30): 1
 *  for 1080p30 and every smaller format, 4 for 4K30, 8 for 4K60; 1 when
 *  the picture isn't known; at most MAX_WORK_RATE. */
export function workRate(picture: VideoPicture | null | undefined): number {
  const p = storedPicture(picture);
  if (!p) return 1;
  return Math.min(MAX_WORK_RATE, Math.max(1, (p.width * p.height * p.fps) / (1920 * 1080 * 30)));
}

/** Seconds of analysis we expect for a video of `duration` s whose
 *  picture is `picture` (null: 1080p30), from the runs above: never
 *  shorter for a longer video or a heavier format. */
export function analysisEta(duration: number | null, picture?: VideoPicture | null): number | null {
  if (!duration || duration <= 0) return null;
  const r = workRate(picture);
  return Math.round(ETA.fixed + ETA.fixedPerRate * (r - 1) + ETA.perSecond * r * duration);
}

/** "vor 5 Min.", "gestern" in the UI language (Intl.RelativeTimeFormat,
 *  short); `justNow` under a minute, and for a moment still to come (two
 *  clocks a little apart). From 24 hours on it counts the viewer's days, as
 *  people do: "gestern" is the day before, however many hours ago. A month
 *  is a whole one and always a number: on 1 February the video from
 *  19 December isn't last month's. */
export function relativeTime(ms: number, lang: string, now: number, justNow: string): string {
  const s = Math.round((now - ms) / 1000);
  if (s < 60) return justNow;
  const months = monthsSince(ms, now);
  const [v, unit]: [number, Intl.RelativeTimeFormatUnit] =
    s < 3600 ? [Math.round(s / 60), "minute"]
      : s < 86_400 ? [Math.round(s / 3600), "hour"]
        : months < 1 ? [-daysUntil(ms, now), "day"]
          : [months, "month"];
  try {
    return new Intl.RelativeTimeFormat(lang, { numeric: unit === "month" ? "always" : "auto", style: "short" }).format(-v, unit);
  } catch {
    return new Date(ms).toLocaleDateString();
  }
}
