/**
 * One jobs store (UX12, tech.md §6.3): every screen that shows projects
 * reads them from here (useProjects), every flow that changes one writes
 * here. It replaces the three browser lists of before (the dashboard
 * cards in `cleocuts.activeJobs.v1`, the library in `cleo-library-v1`
 * and the server list merged on top of both, twice).
 *
 * Sources:
 *   - this device's list, `cleocuts.jobs.v2` (per user with accounts on,
 *     lib/auth storageScope): ids, names and upload records only — never
 *     a status or an English message (projects.ts);
 *   - accounts on: the account's list, GET /jobs?fields=summary (ETag);
 *   - the batched status poll, GET /jobs/status (lib/jobStatus, ETag) for
 *     what is still running — and once, when the page opens, for every
 *     id of this device's list that the account's list doesn't cover.
 *
 * The poll runs while a screen uses the projects and the tab is visible
 * (review G9): every 2 s, every 5 s after a minute without a change.
 * With notifications allowed it also runs in a hidden tab (every 5 s),
 * so the "your video is ready" notification comes when Cleo finishes —
 * also from a page that polls only its own project and pauses while
 * hidden (./watchWhileHidden: the project page, the editor's export).
 *
 * The lists of before UX12 are read once per device (and user) into the
 * new one; they stay as they are (rollback), but nothing writes them.
 * Signed in, the ids of this device are claimed for the account
 * (claim.ts, POST /me/claim) and the ones it can't have are dropped.
 */
import { useEffect, useSyncExternalStore } from "react";
import { currentLang, translate } from "@/i18n";
import { ACTIVE_JOBS_KEY, dropLegacyActiveJob, liveUploads } from "@/lib/activeJobs";
import { runningUploads, uploadLocks } from "@/lib/uploadLock";
import { track } from "@/lib/analytics";
import { apiFetch } from "@/lib/api";
import { AUTH_ENABLED, getAuthState, storageScope, subscribeAuth } from "@/lib/auth";
import type { CodedError } from "@/lib/errors";
import { legacyCardCode } from "@/lib/legacyCards";
import type { VideoPicture } from "@/lib/mp4Header";
import { JobStatusPoller, STATUS_BATCH_MAX } from "@/lib/jobStatus";
import { LIBRARY_KEY } from "@/lib/library";
import { notificationsGranted, notifyIfHidden } from "@/lib/notify";
import { foldScopedKeys, JOBS_KEY } from "@/lib/scopedStorage";
import { serverNow, subscribeServerClock } from "@/lib/serverClock";
import { forgetCopies } from "@/features/editor/session/deviceCopy";
import { claimLocalJobs } from "./claim";
import { hasExportHint, setExportHint } from "./localJobs";
import {
  capLocal,
  displayName,
  isUploadId,
  mergeLocal,
  mergeProjects,
  migrateLegacy,
  MISSING,
  needsPoll,
  parseLocal,
  remoteFrom,
  type LocalJob,
  type Project,
  type Remote,
  type RemoteJob,
  type UploadRecord,
} from "./projects";

export { JOBS_KEY };
export type { LocalJob, Project, UploadRecord };

/** Set once this device's (user's) lists of before UX12 were read. */
export const MIGRATED_KEY = "cleocuts.jobs.v2.migrated";

// Dashboard status poll: every 2 s, every 5 s after a minute unchanged.
const POLL_FAST_MS = 2000;
const POLL_SLOW_MS = 5000;
const POLL_BACKOFF_AFTER_MS = 60_000;

const hasWindow = () => typeof window !== "undefined";

// ── state ────────────────────────────────────────────────────────────

let loadedScope: string | null = null;
let locals: LocalJob[] = [];
const remotes = new Map<string, Remote>();
/** Accounts on: the ids of the account's list (null = not loaded). */
let serverIds: string[] | null = null;
/** Ids whose queued status is an export (seen in review / exported). */
const exportHints = new Set<string>();
/** The first full refresh after the page opened is done. */
let refreshed = false;

const subs = new Set<() => void>();
let version = 0;
let snapshot: ProjectsSnapshot & { version: number } = {
  version: -1,
  ready: false,
  serverLoaded: false,
  statusFailed: false,
  projects: [],
};

function emit(): void {
  version++;
  subs.forEach((f) => f());
}

export function subscribeJobs(cb: () => void): () => void {
  ensureLoaded();
  subs.add(cb);
  return () => {
    subs.delete(cb);
  };
}

// ── this device's list ───────────────────────────────────────────────

const key = () => {
  foldScopedKeys(JOBS_KEY);
  return JOBS_KEY + storageScope();
};

function readStored(k: string): string | null {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
}

/** Write this device's list; false when the browser refused (quota,
 *  blocked storage) — the list then stays in memory for this page. */
function persist(): boolean {
  if (!hasWindow()) return false;
  try {
    localStorage.setItem(key(), JSON.stringify(locals));
    return true;
  } catch {
    return false;
  }
}

/** Ids removed from this device's list (deleted, cancelled, not this
 *  account's): never brought back from the lists of before. */
const DELETED_KEY = "cleocuts.jobs.v2.deleted";
const MAX_DELETED = 500;

function readDeleted(scope: string): Set<string> {
  try {
    const v = JSON.parse(readStored(DELETED_KEY + scope) ?? "[]") as unknown;
    return new Set(Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}

function noteDeleted(ids: string[]): void {
  if (!hasWindow() || ids.length === 0) return;
  const scope = storageScope();
  const all = readDeleted(scope);
  ids.forEach((id) => all.add(id));
  try {
    localStorage.setItem(DELETED_KEY + scope, JSON.stringify([...all].slice(-MAX_DELETED)));
  } catch {
    /* blocked: nothing to bring back from either */
  }
}

/**
 * The lists of before UX12 (dashboard cards, library) → this list. The
 * first time per device and user everything is taken over (an upload
 * card of an earlier page load as a stopped upload). On every later load
 * the jobs a tab still on the old build added since are taken over too:
 * ids not on this list and not removed from it (idempotent; their
 * upload cards stay with that tab). The flag is only set once the list
 * was written.
 */
function migrate(scope: string): void {
  const flag = MIGRATED_KEY + scope;
  const first = !readStored(flag);
  if (first) dropLegacyActiveJob();
  foldScopedKeys(ACTIVE_JOBS_KEY);
  foldScopedKeys(LIBRARY_KEY);
  const m = migrateLegacy(
    readStored(ACTIVE_JOBS_KEY + scope),
    readStored(LIBRARY_KEY + scope),
    (text) => legacyCardCode(text),
  );
  const deleted = readDeleted(scope);
  const have = new Set(locals.map((j) => j.jobId));
  const add = m.jobs.filter(
    (j) => !have.has(j.jobId) && !deleted.has(j.jobId) && (first || !isUploadId(j.jobId)),
  );
  m.exporting.forEach((id) => exportHints.add(id));
  if (add.length === 0 && !first) return;
  locals = mergeLocal(locals, add);
  if (!persist() || !first) return;
  try {
    localStorage.setItem(flag, "1");
  } catch {
    /* blocked: taken over again next time (idempotent) */
  }
}

/** Read the list of the current scope (user) — again after a sign-in. */
function ensureLoaded(): void {
  if (!hasWindow()) return;
  installListeners();
  const scope = storageScope();
  if (loadedScope === scope) return;
  const switched = loadedScope !== null;
  loadedScope = scope;
  locals = parseLocal(readStored(key()));
  migrate(scope);
  if (switched) {
    remotes.clear();
    serverIds = null;
    refreshed = false;
    listStale = false;
    goneFromList.clear();
  }
  maybeClaim();
  if (switched) {
    emit();
    if (pollers > 0) void refreshAll();
  }
}

let listening = false;
function installListeners(): void {
  if (listening || !hasWindow()) return;
  listening = true;
  // Another tab changed the list (an upload there, a delete).
  window.addEventListener("storage", (e) => {
    if (e.key !== null && e.key !== JOBS_KEY + storageScope()) return;
    locals = parseLocal(readStored(key()));
    emit();
    schedule(true);
  });
  // What is over, or how long ago, reads anew by the server's clock.
  subscribeServerClock(emit);
  // Signed in / out / another user: that user's list. (After the auth
  // provider moved the beta's lists over: lib/account adoptLegacyLocalData
  // runs right after the state is published.)
  if (AUTH_ENABLED) subscribeAuth(() => setTimeout(ensureLoaded, 0));
}

let claiming = false;
function maybeClaim(): void {
  if (!AUTH_ENABLED || claiming) return;
  const { signedIn, userId } = getAuthState();
  if (!signedIn || !userId) return;
  const ids = locals.map((j) => j.jobId).filter((id) => !isUploadId(id));
  if (ids.length === 0) return;
  claiming = true;
  void claimLocalJobs(userId, ids)
    .then(({ drop, claimed }) => {
      if (drop.length) forgetJobs(drop);
      if ((claimed.length || drop.length) && pollers > 0) void refreshAll();
    })
    .finally(() => {
      claiming = false;
    });
}

export function getLocalJobs(): LocalJob[] {
  ensureLoaded();
  return locals;
}

export function getLocalJob(id: string): LocalJob | null {
  ensureLoaded();
  return locals.find((j) => j.jobId === id) ?? null;
}

/** Every project of the account this page knows of: this device's list and
 *  the account's, as far as it was loaded. */
export function knownJobIds(): string[] {
  ensureLoaded();
  return [...new Set([...locals.map((j) => j.jobId), ...(serverIds ?? []), ...remotes.keys()])];
}

function setLocals(next: LocalJob[]): void {
  locals = capLocal(next);
  persist();
  emit();
}

/** Add (or replace) a project on this device's list. */
export function rememberJob(entry: LocalJob): void {
  ensureLoaded();
  setLocals([entry, ...locals.filter((j) => j.jobId !== entry.jobId)]);
  schedule(true);
  maybeClaim();
}

export function updateLocalJob(id: string, patch: Partial<LocalJob>): void {
  ensureLoaded();
  if (!locals.some((j) => j.jobId === id)) return;
  setLocals(locals.map((j) => (j.jobId === id ? { ...j, ...patch } : j)));
}

/** Off this device's list (deleted, cancelled, or not this account's);
 *  what the editor kept of it on this device (unsaved changes, the
 *  title it showed) goes too. */
export function forgetJobs(ids: string[]): void {
  ensureLoaded();
  const drop = new Set(ids);
  noteDeleted(ids.filter((id) => !isUploadId(id)));
  for (const id of ids) {
    remotes.delete(id);
    exportHints.delete(id);
    if (!isUploadId(id)) forgetCopies(id);
  }
  if (serverIds) serverIds = serverIds.filter((id) => !drop.has(id));
  setLocals(locals.filter((j) => !drop.has(j.jobId)));
}

export const removeJob = (id: string) => forgetJobs([id]);

// ── uploads (features/upload) ────────────────────────────────────────

/** Uploads running in THIS page. Module state, so it is empty again
 *  after a reload — which is exactly when an upload record has lost its
 *  request and can never finish. */
export { liveUploads };

/** Put up a new upload (its temporary id until POST /jobs names the job).
 *  When: by the server's clock, as every project's day. (Its heartbeat by
 *  this device's: other tabs compare it with the same one.) */
export function addUpload(tempId: string, entry: Omit<LocalJob, "jobId" | "timestamp" | "upload">, upload: UploadRecord): void {
  rememberJob({ ...entry, jobId: tempId, timestamp: serverNow(), upload: { pct: 0, lastProgressAt: Date.now(), ...upload } });
}

export function updateUpload(tempId: string, patch: Partial<UploadRecord>): void {
  ensureLoaded();
  const cur = locals.find((j) => j.jobId === tempId);
  if (!cur) return;
  setLocals(locals.map((j) => (j.jobId === tempId ? { ...j, upload: { ...j.upload, ...patch } } : j)));
}

/** The upload stopped: its code (lib/errors) on the record. */
export function uploadFailed(tempId: string, e: CodedError): void {
  updateUpload(tempId, { errorCode: e.code ?? "processing_failed", errorParams: e.params ?? null, resuming: false, starting: false });
}

/** POST /jobs created the job: the upload record becomes the project. */
export function uploadCreated(
  tempId: string,
  jobId: string,
  info: {
    filename: string;
    fileSize?: number;
    presetId?: string | null;
    presetLabel?: string | null;
    /** The source's picture read at the pick (LocalJob.picture). */
    picture?: VideoPicture | null;
  },
  { cancelTooLate = false }: { cancelTooLate?: boolean } = {},
): void {
  ensureLoaded();
  // (Cancelled too late, the record is gone already: the name comes from
  // the upload itself.)
  const cur = locals.find((j) => j.jobId === tempId);
  const entry: LocalJob = {
    filename: cur?.filename || info.filename,
    fileSize: cur?.fileSize ?? info.fileSize,
    presetId: cur?.presetId ?? info.presetId ?? null,
    presetLabel: cur?.presetLabel ?? info.presetLabel ?? null,
    ...(cur?.name ? { name: cur.name } : {}),
    jobId,
    timestamp: cur?.timestamp || serverNow(),
    startedAt: serverNow(),
    ...(cancelTooLate ? { note: "cancel_too_late" } : {}),
    ...(info.picture ? { picture: info.picture } : {}),
  };
  remotes.set(jobId, pendingRemote(jobId));
  setLocals([entry, ...locals.filter((j) => j.jobId !== tempId && j.jobId !== jobId)]);
  schedule(true);
}

function pendingRemote(id: string): RemoteJob {
  return remoteFrom({ id, status: "pending", progress: 0, message: "" });
}

/**
 * Upload records whose upload no longer exists become failed uploads
 * ("Try again"), instead of staying frozen at their last percentage: not
 * this page's, not running in another tab (its Web Lock: lib/uploadLock)
 * and — where Web Locks are missing — no heartbeat for `idleMs`.
 */
export function markStaleUploads(idleMs = 20_000): void {
  if (!uploadLocks()) return markStale(idleMs, null);
  void runningUploads().then((running) => markStale(idleMs, running));
}

function markStale(idleMs: number, running: Set<string> | null): void {
  ensureLoaded();
  const now = Date.now();
  let changed = false;
  const next = locals.map((j) => {
    if (!isUploadId(j.jobId) || j.upload?.errorCode || liveUploads.has(j.jobId) || running?.has(j.jobId)) return j;
    if (now - (j.upload?.lastProgressAt ?? j.timestamp) < idleMs) return j;
    changed = true;
    return { ...j, upload: { ...j.upload, errorCode: "upload_interrupted", resuming: false } };
  });
  if (changed) setLocals(next);
}

// ── renders (the editor) ─────────────────────────────────────────────


/** An export was just started (the editor): shown as exporting at once
 *  (and a queued run of it counts as the export, also on /app/p). */
export function noteExporting(id: string): void {
  exportHints.add(id);
  setExportHint(id);
  const r = remotes.get(id);
  if (r && r !== MISSING) {
    remotes.set(id, { ...r, status: "processing", stage: r.stage?.startsWith("render.") ? r.stage : "render.prepare", renderFailed: false });
  }
  emit();
  schedule(true);
}

/** A running job of `id` is an export (not the analysis), as far as this
 *  tab knows. */
export function exportHinted(id: string): boolean {
  return exportHints.has(id) || hasExportHint(id);
}

// ── rename / delete ──────────────────────────────────────────────────

/** Rename a project: on the server (PATCH /jobs/{id} {title}) and here.
 *  False when the server refused or couldn't be reached. */
export async function renameProject(id: string, name: string): Promise<boolean> {
  const title = name.trim().slice(0, 120);
  const r = remotes.get(id);
  try {
    const res = await apiFetch(`/jobs/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    if (!res.ok) return false;
  } catch {
    return false;
  }
  if (r && r !== MISSING) remotes.set(id, { ...r, title: title || null });
  if (locals.some((j) => j.jobId === id)) updateLocalJob(id, { name: title || null });
  else emit();
  try {
    // The v2 editor's title field reads this (EditorShell).
    if (title) localStorage.setItem(`cleocuts.editor.title.${id}`, title);
    else localStorage.removeItem(`cleocuts.editor.title.${id}`);
  } catch {
    /* ignore */
  }
  return true;
}

/** Delete a project on the server (video, edits, exports) and here, in
 *  any state: while Cleo still works on it, the server stops that.
 *  `signal`: a request given up (aborted) counts as failed, the project
 *  stays here. */
export async function deleteProject(id: string, { signal }: { signal?: AbortSignal } = {}): Promise<"ok" | "failed"> {
  if (!isUploadId(id)) {
    try {
      const r = await apiFetch(`/jobs/${encodeURIComponent(id)}`, { method: "DELETE", signal });
      // 404: gone already — fine.
      if (!r.ok && r.status !== 404) return "failed";
    } catch {
      return "failed";
    }
  }
  forgetJobs([id]);
  return "ok";
}

/** The full job (outputs, post text) of a project — for the tile's menu. */
export async function fetchJob(id: string): Promise<Record<string, unknown> | null> {
  try {
    const r = await apiFetch(`/jobs/${encodeURIComponent(id)}`);
    return r.ok ? ((await r.json()) as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

// ── the poll ─────────────────────────────────────────────────────────

let pollers = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let running = false;
let again = false;
/** A full refresh was asked for while a poll was out (the tab came
 *  back): it runs when that poll ends, not just another tick. */
let againAll = false;
let lastChange = Date.now();
const poller = new JobStatusPoller();
let listEtag: string | null = null;
let listBody: Record<string, unknown>[] | null = null;
/** A job of the account's list came back missing — or one this page
 *  last saw running (accounts on): deleted elsewhere (in another window
 *  or on another device — also while Cleo worked on it). The list is
 *  asked again (it, not one status answer, says what the account has);
 *  until then the row stays as it was. */
let listStale = false;
/** Those ids (the poll asks only for jobs Cleo works on). */
const goneFromList = new Set<string>();
/** Last seen running and not past the expiry the server gave it: it
 *  can't have gone for its age (the server never purges a running job)
 *  — missing now, it was deleted, not expired. Whether or not this
 *  page's copy of the account's list held it (a job made while the list
 *  was shown, a tab that comes back). */
function seenRunning(prev: Remote | undefined, now: number): boolean {
  return (
    prev !== undefined &&
    prev !== MISSING &&
    (prev.status === "pending" || prev.status === "processing") &&
    (prev.expiresAt === null || prev.expiresAt > now)
  );
}

function projectsNow(): Project[] {
  return mergeProjects(locals, remotes, serverIds, { now: serverNow(), exportHints });
}

const RUNNING = new Set(["pending", "processing"]);
const FINISHED = new Set(["awaiting_review", "done"]);

function setRemote(row: Record<string, unknown>): boolean {
  let next = remoteFrom(row);
  const prev = remotes.get(next.id);
  if (prev && prev !== MISSING) {
    // A status row has no file name or preset (the account's list has):
    // kept, or another device's project would turn "Untitled" at its
    // first poll.
    next = {
      ...next,
      filename: next.filename ?? prev.filename,
      presetId: next.presetId ?? prev.presetId,
      presetLabel: next.presetLabel ?? prev.presetLabel,
    };
    if (prev.status === "awaiting_review" || prev.status === "done") exportHints.add(next.id);
    // An export finished while the page watched it.
    if (prev.status === "processing" && next.status === "done") track("export_done", { outputs: 1, hooks: 0 });
    // Cleo finished (the analysis or an export) while the page watched
    // it: a notification when the tab isn't in view. Not for an export
    // that failed (back in review with its error: the row says so).
    if (RUNNING.has(prev.status) && FINISHED.has(next.status) && !next.renderFailed) {
      const local = locals.find((j) => j.jobId === next.id);
      const lang = currentLang();
      // The row's name, as buildProject and ProjectRow show it.
      const name = next.title ?? local?.name ?? (local?.filename || next.filename || "");
      notifyIfHidden(
        translate(lang, "app.notify.readyTitle"),
        displayName(name || translate(lang, "app.library.untitled")),
        `cleocuts-ready-${next.id}`,
      );
    }
    if (next.status === "done" || next.status === "error") exportHints.delete(next.id);
    if (JSON.stringify(prev) === JSON.stringify(next)) return false;
  } else if (next.status === "awaiting_review" || next.status === "done") {
    exportHints.add(next.id);
  }
  remotes.set(next.id, next);
  return true;
}

/** Accounts on: the account's list (304 = as before). Whether anything
 *  changed; null: the list didn't answer — or answered for an account
 *  that isn't signed in any more (another one meanwhile): nothing of it
 *  is kept (serverIds as they were). */
async function loadServerList(): Promise<boolean | null> {
  const asked = storageScope();
  try {
    const headers: Record<string, string> = {};
    if (listEtag && listBody) headers["If-None-Match"] = listEtag;
    const r = await apiFetch("/jobs?fields=summary", { headers, cache: "no-store" });
    if (storageScope() !== asked) return null;
    let rows: Record<string, unknown>[];
    if (r.status === 304 && listBody) rows = listBody;
    else if (!r.ok) return null;
    else {
      const body = (await r.json()) as unknown;
      if (storageScope() !== asked) return null;
      rows = Array.isArray(body) ? (body as Record<string, unknown>[]) : [];
      listEtag = r.headers.get("ETag");
      listBody = rows;
    }
    const before = serverIds;
    const ids = rows.map((x) => String(x.id ?? "")).filter(Boolean);
    serverIds = ids;
    // A project gone from the list (deleted elsewhere) is a change too.
    let changed = before === null || before.length !== ids.length || before.some((id, i) => id !== ids[i]);
    for (const row of rows) changed = setRemote(row) || changed;
    return changed;
  } catch {
    return null;
  }
}

/** Ids whose last status request failed (offline, a 5xx): their state is
 *  unknown because the server didn't answer, not because nobody asked
 *  yet (a job another tab just made). */
const failedIds = new Set<string>();

/** Status rows for `ids` (in batches); unknown ids are MISSING. */
async function loadStatuses(ids: string[], p: JobStatusPoller | null): Promise<boolean> {
  let changed = false;
  for (let i = 0; i < ids.length; i += STATUS_BATCH_MAX) {
    const chunk = ids.slice(i, i + STATUS_BATCH_MAX);
    const res = await (p ?? new JobStatusPoller()).poll(chunk);
    if (!res) {
      for (const id of chunk) {
        if (!failedIds.has(id)) changed = true;
        failedIds.add(id);
      }
      continue;
    }
    for (const id of chunk) changed = failedIds.delete(id) || changed;
    for (const row of res.rows) {
      // (Back in an answer: not gone after all.)
      goneFromList.delete(String(row.id));
      changed = setRemote(row as unknown as Record<string, unknown>) || changed;
    }
    const signedIn = AUTH_ENABLED && getAuthState().signedIn;
    for (const id of res.missing) {
      if (serverIds?.includes(id) || (signedIn && seenRunning(remotes.get(id), serverNow()))) {
        listStale = true;
        goneFromList.add(id);
        continue;
      }
      if (remotes.get(id) !== MISSING) {
        remotes.set(id, MISSING);
        changed = true;
      }
    }
  }
  return changed;
}

/** Everything once: the account's list (accounts on) and the status of
 *  every id of this device's list it doesn't cover. */
async function refreshAll(): Promise<void> {
  if (running) {
    again = true;
    againAll = true;
    return;
  }
  running = true;
  const scope = storageScope();
  try {
    let changed = false;
    if (AUTH_ENABLED && getAuthState().signedIn) changed = (await loadServerList()) || changed;
    const covered = new Set(serverIds ?? []);
    const ids = locals.map((j) => j.jobId).filter((id) => !isUploadId(id) && !covered.has(id));
    if (ids.length) changed = (await loadStatuses(ids, null)) || changed;
    // (Another account signed in meanwhile: its own refresh is still
    // to come — its list wasn't asked yet.)
    if (!refreshed && storageScope() === scope) {
      refreshed = true;
      changed = true;
    }
    if (changed) {
      lastChange = Date.now();
      emit();
    }
  } finally {
    running = false;
  }
  if (again) {
    again = false;
    const all = againAll || !refreshed;
    againAll = false;
    return all ? refreshAll() : tick();
  }
  schedule();
}

const polledIds = () => projectsNow().filter((p) => needsPoll(p) && !isUploadId(p.id)).map((p) => p.id);

/** A hidden tab still polls when it can tell about a finished video. */
const pollsNow = () => !document.hidden || notificationsGranted();

async function tick(): Promise<void> {
  clearTimeout(timer);
  timer = undefined;
  if (pollers === 0 || !pollsNow()) return;
  if (running) {
    again = true;
    return;
  }
  const ids = polledIds();
  if (ids.length) {
    running = true;
    const scope = storageScope();
    try {
      let changed = await loadStatuses(ids.slice(0, STATUS_BATCH_MAX), poller);
      if (listStale && AUTH_ENABLED && getAuthState().signedIn) {
        listStale = false;
        const gone = [...goneFromList];
        goneFromList.clear();
        // (None left: their status came back meanwhile.)
        const listed = gone.length ? await loadServerList() : false;
        if (listed === null) {
          // No answer: asked again at the next tick, nothing decided —
          // for this account only (another one meanwhile: nothing of
          // this one carries over).
          if (storageScope() === scope) {
            listStale = true;
            gone.forEach((id) => goneFromList.add(id));
          }
        } else {
          changed = listed || changed;
          // Out of the list while Cleo worked on them (a running job
          // never goes for its age): deleted elsewhere, so gone from this
          // device's list too — not an "expired" row on the device that
          // uploaded it.
          // (Another account meanwhile: these answers aren't its list's.)
          const deleted =
            storageScope() === scope ? gone.filter((id) => serverIds !== null && !serverIds.includes(id)) : [];
          if (deleted.length) {
            forgetJobs(deleted);
            changed = true;
          }
        }
      }
      if (changed) {
        lastChange = Date.now();
        emit();
      }
    } catch {
      /* offline / transient — next tick retries */
    } finally {
      running = false;
    }
  }
  if (again) {
    again = false;
    const all = againAll || !refreshed;
    againAll = false;
    return all ? refreshAll() : tick();
  }
  schedule();
}

/** The next tick (`now`: a project joined the polled set — at once). */
function schedule(now = false): void {
  if (pollers === 0 || !hasWindow()) return;
  if (now) {
    lastChange = Date.now();
    if (!refreshed) return; // refreshAll runs and schedules
    void tick();
    return;
  }
  clearTimeout(timer);
  timer = undefined;
  if (!pollsNow() || polledIds().length === 0) return;
  const quiet = document.hidden || Date.now() - lastChange > POLL_BACKOFF_AFTER_MS;
  timer = setTimeout(() => void tick(), quiet ? POLL_SLOW_MS : POLL_FAST_MS);
}

function onVisibility(): void {
  if (document.hidden) {
    // (Allowed notifications: the poll goes on, slower — schedule.)
    if (!pollsNow()) {
      clearTimeout(timer);
      timer = undefined;
    }
    return;
  }
  // Back: fresh status of everything now, quick ticks again.
  lastChange = Date.now();
  void refreshAll();
}

/** The store's poll for a page that polls only its own project (see
 *  ./watchWhileHidden); returns the stop. */
export function watchProjects(): () => void {
  return acquirePolling();
}

/** Start the poll while a screen shows projects; returns the stop. */
function acquirePolling(): () => void {
  ensureLoaded();
  pollers++;
  if (pollers === 1) {
    document.addEventListener("visibilitychange", onVisibility);
    void refreshAll();
  }
  let released = false;
  return () => {
    if (released) return;
    released = true;
    pollers--;
    if (pollers === 0) {
      clearTimeout(timer);
      timer = undefined;
      document.removeEventListener("visibilitychange", onVisibility);
    }
  };
}

// ── hooks ────────────────────────────────────────────────────────────

export type ProjectsSnapshot = {
  /** This device's list was read and the first refresh is done. */
  ready: boolean;
  /** Accounts on: the account's list (GET /jobs) was loaded. */
  serverLoaded: boolean;
  /** The last status request of a project of this device's list failed. */
  statusFailed: boolean;
  projects: Project[];
};

const SERVER_SNAPSHOT: ProjectsSnapshot = { ready: false, serverLoaded: false, statusFailed: false, projects: [] };

function getSnapshot(): ProjectsSnapshot {
  if (snapshot.version !== version) {
    snapshot = {
      version,
      ready: refreshed,
      serverLoaded: serverIds !== null,
      statusFailed: locals.some((j) => failedIds.has(j.jobId)),
      projects: projectsNow(),
    };
  }
  return snapshot;
}

/** Ask the server again now (the page's "Try again"). */
export function refreshProjects(): void {
  lastChange = Date.now();
  void refreshAll().then(() => emit());
}

/** The projects (polled while mounted). */
export function useProjects(): ProjectsSnapshot {
  useEffect(() => acquirePolling(), []);
  return useSyncExternalStore(subscribeJobs, getSnapshot, () => SERVER_SNAPSHOT);
}

/** The projects of this device's list, without the poll (e.g. "is there
 *  anything to go back to?"). */
export function useLocalJobs(): LocalJob[] {
  return useSyncExternalStore(subscribeJobs, getLocalJobs, () => EMPTY);
}
const EMPTY: LocalJob[] = [];

/** For tests: forget everything. */
export function _resetForTests(): void {
  loadedScope = null;
  locals = [];
  remotes.clear();
  serverIds = null;
  exportHints.clear();
  failedIds.clear();
  refreshed = false;
  listEtag = null;
  listBody = null;
  listStale = false;
  goneFromList.clear();
  version++;
}
