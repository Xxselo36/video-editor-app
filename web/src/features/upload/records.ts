/**
 * Where an upload keeps its record (UX12 gate): browsers on the v2
 * editor (features/editor/v2/flag: the default, or `?editor=v2` with
 * NEXT_PUBLIC_EDITOR_V2=optin)
 * use the jobs store of the Projects page (features/jobs/jobsStore:
 * codes, no English text); everyone else keeps the dashboard cards of
 * lib/activeJobs exactly as before (card + English sentence for older
 * tabs). The upload code calls only these.
 *
 * The store is loaded on demand (its own chunk: /app/new stays light for
 * everyone off the opt-in); its calls run in order on the loaded module.
 */
import { addActiveJob, getActiveJobs, liveUploads, removeActiveJob, updateActiveJob } from "@/lib/activeJobs";
import { cardError, tEn, toCoded, type CodedError } from "@/lib/errors";
import { getLibrary } from "@/lib/library";
import { readChoice } from "@/features/editor/v2/flag";
import type { LocalJob, UploadRecord } from "@/features/jobs/projects";
import type { VideoPicture } from "@/lib/mp4Header";
import type { LastUsedPrefs } from "@/features/start/lastUsed";
import { runningUploads } from "@/lib/uploadLock";
type Store = typeof import("@/features/jobs/jobsStore");
import type { UploadSettings } from "./settings";

export { liveUploads };

/** This browser shows the v2 Projects page (read per call: a test or a
 *  `?editor=` switch takes effect at once). */
export const projectsV2 = (): boolean => readChoice();

let storeP: Promise<Store> | null = null;
function loadStore(): Promise<Store> {
  storeP ??= import("@/features/jobs/jobsStore");
  return storeP;
}
/** Run `fn` on the store, after every call queued before it (and what
 *  it awaits). */
let chain: Promise<unknown> = Promise.resolve();
function withStore(fn: (s: Store) => void | Promise<void>): void {
  chain = chain
    .then(() => loadStore())
    .then(fn)
    .catch(() => {});
}
// On the opt-in the store is fetched as the upload code loads.
if (typeof window !== "undefined" && projectsV2()) void loadStore().catch(() => {});

export type UploadInfo = {
  filename: string;
  fileSize: number;
  presetId: string | null;
  presetLabel: string | null;
  settings: UploadSettings;
  /** See features/jobs/projects UploadRecord.source (v2 only). */
  source?: "any";
  /** See features/jobs/projects UploadRecord.lastUsed (v2 only). */
  lastUsed?: LastUsedPrefs;
};

export function addUploadRecord(tempId: string, info: UploadInfo): void {
  if (projectsV2()) {
    withStore((store) =>
      store.addUpload(
        tempId,
        { filename: info.filename, fileSize: info.fileSize, presetId: info.presetId, presetLabel: info.presetLabel },
        {
          settings: info.settings,
          ...(info.source ? { source: info.source } : {}),
          ...(info.lastUsed ? { lastUsed: info.lastUsed } : {}),
        },
      ),
    );
    return;
  }
  addActiveJob({
    jobId: tempId,
    phase: "uploading",
    timestamp: Date.now(),
    filename: info.filename,
    fileSize: info.fileSize,
    presetId: info.presetId,
    presetLabel: info.presetLabel,
    presetIcon: null,
    captionPreset: info.settings.caption_preset ?? "",
    uploadPct: 0,
    lastProgressAt: Date.now(),
  });
}

// A running upload of this page is never "interrupted": a mark that
// pagehide wrote (iOS fires it for a page that lives on), or another
// tab's markStaleUploads while this one was frozen or throttled, goes
// with its next write.
const isMarked = (code: string | null | undefined) => code === "upload_interrupted";
const UNMARK_V2 = { errorCode: null, errorParams: null };
const UNMARK_V1 = { error: undefined, errorCode: null, errorParams: undefined };
const markedV1 = (id: string) => isMarked(getActiveJobs().find((j) => j.jobId === id)?.errorCode);

/** A write of a running upload of this page (`live`: unmarks it). */
function writeUpload(
  tempId: string,
  v2: Parameters<Store["updateUpload"]>[1],
  v1: Parameters<typeof updateActiveJob>[1] | null,
): void {
  const live = liveUploads.has(tempId);
  if (projectsV2()) {
    withStore((store) => {
      const unmark = live && isMarked(store.getLocalJob(tempId)?.upload?.errorCode);
      store.updateUpload(tempId, unmark ? { ...v2, ...UNMARK_V2 } : v2);
    });
  } else if (v1) {
    updateActiveJob(tempId, live && markedV1(tempId) ? { ...v1, ...UNMARK_V1 } : v1);
  }
}

/** A heartbeat / state change of a running upload. */
export function uploadProgress(tempId: string, p: { pct: number; lastProgressAt: number; resuming?: boolean }): void {
  const resuming = p.resuming === undefined ? {} : { resuming: p.resuming };
  writeUpload(
    tempId,
    { pct: p.pct, lastProgressAt: p.lastProgressAt, ...resuming },
    { uploadPct: p.pct, lastProgressAt: p.lastProgressAt, ...resuming },
  );
}

/** The file is stored and POST /jobs went out (v2 tile: "Starting…",
 *  no cancel). */
export function recordUploadStarting(tempId: string): void {
  writeUpload(tempId, { starting: true, pct: 100, lastProgressAt: Date.now() }, null);
}

/** The start screen's choices changed (until POST /jobs goes out): "Try
 *  again" after a reload starts with them and remembers `lastUsed` (the
 *  choices as wanted) as it goes out (v2; a v1 card keeps none). */
export function recordUploadSettings(tempId: string, settings: UploadSettings, lastUsed?: LastUsedPrefs): void {
  writeUpload(tempId, lastUsed ? { settings, lastUsed } : { settings }, null);
}

/** The upload waits for "Los geht's" (`on`), or no longer does: other
 *  tabs show it so (v2). */
export function recordUploadWaiting(tempId: string, on: boolean): void {
  writeUpload(tempId, { awaitingGo: on }, null);
}

/** The bytes are all stored (R2): other tabs show it at once (v2). */
export function recordUploadStored(tempId: string): void {
  writeUpload(tempId, { pct: 100, lastProgressAt: Date.now() }, null);
}

/** The upload failed: `e` an error, or a code ({code}). While the page
 *  may be going (pagehide), a request the browser cut is "interrupted";
 *  a server's answer (too long, no audio, …) stays what it is. */
export function recordUploadFailed(tempId: string, e: unknown): void {
  const coded = toCoded(e);
  const cut = CUT_CODES.has(coded.code ?? "");
  if (pageGone && cut) return writeFailed(tempId, INTERRUPTED);
  if (cut) cutAt.set(tempId, Date.now());
  writeFailed(tempId, coded);
}

function writeFailed(tempId: string, coded: CodedError): void {
  if (projectsV2()) withStore((store) => store.uploadFailed(tempId, coded));
  else updateActiveJob(tempId, cardError(coded));
}

// ── the page going away ──────────────────────────────────────────────
// A document load — a reload, a closed tab, or Next's fallback to a full
// page load when a client-side navigation can't be done (its RSC fetch
// failed, or a deploy since this page loaded: version skew) — ends this
// page's uploads: the browser cuts their requests. Safari reports that
// to the request as a network error or an abort, which read as
// "connection_lost" ("check your internet") on the next page. What
// happened is "upload_interrupted": the stopped tile (a multipart upload
// continues where it stopped once the file is picked again).
const INTERRUPTED: CodedError = { code: "upload_interrupted", params: null };
/** Codes of a request the browser itself ended (no server answer). */
const CUT_CODES = new Set(["connection_lost", "server_no_response", "processing_failed", "app_updated"]);
/** A failure this long before the page went may have been its doing
 *  (Safari cuts the requests as the navigation starts, before pagehide). */
export const PAGE_CUT_MS = 10_000;
const cutAt = new Map<string, number>();
let pageGone = false;

/** pagehide (exported for the unit test): this page's uploads, and the
 *  ones it just saw cut, are interrupted. Not when the page goes into the
 *  back/forward cache (`persisted`): it may come back as it was. Written
 *  in case the document dies — but iOS also fires it for a page that
 *  only goes to the background and lives on: see pageShown. */
export function pageHidden(persisted: boolean, now = Date.now()): void {
  if (persisted) return;
  pageGone = true;
  // Running ones: only the mark — "starting" / "resuming" stay for when
  // the page comes back (the tile reads them only while uploading).
  for (const id of liveUploads) {
    if (projectsV2()) withStore((store) => store.updateUpload(id, { errorCode: INTERRUPTED.code, errorParams: null }));
    else updateActiveJob(id, cardError(INTERRUPTED));
  }
  for (const [id, at] of cutAt) {
    if (now - at < PAGE_CUT_MS && !liveUploads.has(id)) writeFailed(id, INTERRUPTED);
  }
}

/** The page is back — pageshow, visible, focus (exported for the unit
 *  test): the same document, so its uploads still run (the File is still
 *  here) and go on by themselves; an "interrupted" mark on any of them —
 *  pagehide's, or another tab's — goes. */
export function pageShown(): void {
  pageGone = false;
  const now = Date.now();
  for (const id of liveUploads) {
    if (projectsV2()) {
      withStore((store) => {
        if (isMarked(store.getLocalJob(id)?.upload?.errorCode)) store.updateUpload(id, { ...UNMARK_V2, lastProgressAt: now });
      });
    } else if (markedV1(id)) {
      updateActiveJob(id, { ...UNMARK_V1, lastProgressAt: now });
    }
  }
}

if (typeof window !== "undefined") {
  window.addEventListener("pagehide", (e) => pageHidden(e.persisted));
  window.addEventListener("pageshow", pageShown);
  window.addEventListener("focus", pageShown);
  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && pageShown());
  }
}

/** POST /jobs created the job: the record becomes the project (v2: with
 *  the source's picture read at the pick, for the time its analysis
 *  takes). */
export function recordJobCreated(
  tempId: string,
  jobId: string,
  info: Omit<UploadInfo, "settings"> & { captionPreset: string; picture?: VideoPicture | null },
  opts: { cancelTooLate?: boolean } = {},
): void {
  if (projectsV2()) {
    withStore((store) => store.uploadCreated(tempId, jobId, info, opts));
    return;
  }
  removeActiveJob(tempId);
  addActiveJob({
    ...(opts.cancelTooLate ? { note: tEn("app.projects.cancelTooLate"), noteCode: "cancel_too_late" } : {}),
    jobId,
    phase: "analyzing",
    timestamp: Date.now(),
    filename: info.filename,
    fileSize: info.fileSize,
    presetId: info.presetId,
    presetLabel: info.presetLabel,
    presetIcon: null,
    captionPreset: info.captionPreset,
  });
}

/** Where Web Locks can't tell, a record no heartbeat touched for this
 *  long has no page uploading it (as jobsStore markStaleUploads). */
const STALE_MS = 20_000;

/** The picked file a stopped upload's record may stand for. */
type Picked = Pick<File, "size" | "name">;

/** The records of the stopped uploads of `f`'s bytes, newest first: no
 *  page runs them (this one: liveUploads; another tab: its upload lock,
 *  else a heartbeat older than STALE_MS), marked or not (a page that died
 *  without pagehide, an Android tab discard, leaves no mark). Of two
 *  videos of one byte count, the one of the same name. */
async function stoppedOf(store: Store, f: Picked): Promise<LocalJob[]> {
  const running = await runningUploads();
  const now = Date.now();
  const all = store.getLocalJobs().filter((j) => {
    if (!j.jobId.startsWith("upl-") || j.fileSize !== f.size || liveUploads.has(j.jobId)) return false;
    if (running) return !running.has(j.jobId);
    return Boolean(j.upload?.errorCode) || now - (j.upload?.lastProgressAt ?? j.timestamp) >= STALE_MS;
  });
  const named = all.filter((j) => j.filename === f.name);
  return named.length ? named : all;
}

/** An upload that continues an interrupted one of `f`: the stopped tiles
 *  of that video go — v2 only; the v1 dashboard keeps its cards exactly
 *  as before. */
export function removeStoppedUploads(f: Picked, exceptId: string): void {
  if (!projectsV2()) return;
  withStore(async (store) => {
    for (const j of await stoppedOf(store, f)) if (j.jobId !== exceptId) store.removeJob(j.jobId);
  });
}

/** The newest of those stopped uploads' records (the one an upload of
 *  `f` continues), read after every write queued before; null on v1 (its
 *  cards keep no choices) or when there is none. */
export function stoppedUpload(f: Picked): Promise<UploadRecord | null> {
  if (!projectsV2()) return Promise.resolve(null);
  const read = chain.then(() => loadStore()).then(async (store) => (await stoppedOf(store, f))[0]?.upload ?? null);
  chain = read.catch(() => {});
  return read;
}

export function removeUploadRecord(tempId: string): void {
  cutAt.delete(tempId);
  if (projectsV2()) withStore((store) => store.removeJob(tempId));
  else removeActiveJob(tempId);
}

/** Every project id this device knows. */
export async function knownJobIds(): Promise<Set<string>> {
  if (projectsV2()) {
    const store = await loadStore();
    return new Set(store.getLocalJobs().map((j) => j.jobId));
  }
  return new Set([...getActiveJobs().map((j) => j.jobId), ...getLibrary().map((e) => e.jobId)]);
}
