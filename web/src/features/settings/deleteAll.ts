/**
 * "Alle meine Projekte löschen" (Einstellungen, Deine Daten): every project
 * of this visitor goes in one run, on our servers (DELETE /jobs/{id}, as a
 * project's own Delete does) and in this browser. Loaded when the dialog
 * confirms (./DeleteAll): it brings the upload code along.
 *
 * Whose projects: without an account, the ones this browser knows (its
 * list, features/jobs/jobsStore). The backend can't list them: an
 * anonymous project has no owner — its id is the only key — and GET /jobs
 * answers 404 not_available while accounts are off. With an account, the
 * account's list too (GET /jobs?fields=summary: every device's projects);
 * when that list can't be loaded, nothing is deleted.
 *
 * Order: the uploads first, so none of them makes a job afterwards that
 * would be left behind. One this page runs is cancelled (its request
 * stops, its multipart upload is aborted, its record goes; one waiting for
 * "Los geht's" too); a stopped one is given up (its interrupted multipart
 * upload aborted on the server, as the tile's Remove). An upload this page
 * can't stop counts as not deleted: it runs in another tab, or its POST
 * /jobs is out (the job is being made; it can be deleted in a moment).
 * Then the projects, a few at a time: a 404 is fine (gone already); any
 * other answer, or none before the run's deadline, counts as not deleted
 * and the project stays on the list. Last, what this browser still keeps
 * about the deleted ones (forgetStoredTraces) and every interrupted upload
 * no tab runs. Settings stay: the language, "Zuletzt benutzt", the default
 * caption style, the editor tour's flag.
 */
import { apiFetch } from "@/lib/api";
import { AUTH_ENABLED, getAuthState, storageScope } from "@/lib/auth";
import { ACTIVE_JOBS_KEY } from "@/lib/activeJobs";
import { LIBRARY_KEY } from "@/lib/library";
import { discardResumable, listResumable } from "@/lib/uploadResume";
import { CLAIMED_KEY } from "@/features/jobs/claim";
import { exportHintKey } from "@/features/jobs/localJobs";
import { isUploadId } from "@/features/jobs/projects";
import { REFINE_KEY } from "@/features/project/nav";
import { LAST_PREVIEW_KEY, parseLastPreview } from "@/features/project/pickPreview";
import { PENDING_KEY } from "@/features/start/captionDefault";
import { matchResumable } from "@/features/upload/useResumable";

/** How an upload of this browser ended: gone, or why it couldn't be stopped. */
export type StopUpload = "ok" | "elsewhere" | "starting";

/** What a run works on and with (the real modules, unless a test passes its own). */
export type DeleteAllDeps = {
  /** Every project id of this visitor (uploads' temporary ids too) with
   *  the ones the screen showed; null: the account's list couldn't be
   *  loaded. */
  listIds(shown: readonly string[]): Promise<string[] | null>;
  /** Stop an upload of this browser and forget its record. */
  stopUpload(id: string): Promise<StopUpload>;
  /** DELETE /jobs/{id} and forget it here (jobsStore deleteProject). */
  deleteProject(id: string, signal: AbortSignal): Promise<"ok" | "failed">;
  /** Forget what this browser keeps about these (deleted) projects. */
  forget(ids: string[]): Promise<void>;
};

export type DeleteAllResult =
  /** The account's list didn't load: nothing was deleted. */
  | { kind: "listFailed" }
  /** `failed` of `total` are still there; `elsewhere`: one of them is an
   *  upload running in another tab. */
  | { kind: "done"; total: number; failed: number; elsewhere: boolean };

export type DeleteAllProgress = { done: number; total: number };

export type DeleteAllOptions = {
  deps?: DeleteAllDeps;
  onProgress?: (p: DeleteAllProgress) => void;
  /** Projects deleted at the same time. */
  concurrency?: number;
  /** A DELETE still open this long after the projects' turn began is given up. */
  deadlineMs?: number;
};

let running: Promise<DeleteAllResult> | null = null;

/** One run at a time: a second call while one runs gets that one. */
export function deleteAllProjects(shown: readonly string[], opts: DeleteAllOptions = {}): Promise<DeleteAllResult> {
  if (!running) {
    running = run(shown, opts).finally(() => {
      running = null;
    });
  }
  return running;
}

async function run(
  shown: readonly string[],
  { deps = realDeps(), onProgress, concurrency = 4, deadlineMs = 60_000 }: DeleteAllOptions,
): Promise<DeleteAllResult> {
  const listed = await deps.listIds(shown);
  if (listed === null) return { kind: "listFailed" };
  const ids = [...new Set(listed)];
  const uploads = ids.filter(isUploadId);
  const jobs = ids.filter((id) => !isUploadId(id));
  const total = ids.length;
  const gone: string[] = [];
  let failed = 0;
  let elsewhere = false;
  const step = () => onProgress?.({ done: gone.length + failed, total });

  for (const id of uploads) {
    let r: StopUpload;
    try {
      r = await deps.stopUpload(id);
    } catch {
      r = "starting";
    }
    if (r === "ok") gone.push(id);
    else {
      failed++;
      if (r === "elsewhere") elsewhere = true;
    }
    step();
  }

  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), deadlineMs);
  try {
    let next = 0;
    const worker = async () => {
      while (next < jobs.length) {
        const id = jobs[next++];
        let r: "ok" | "failed";
        try {
          r = await deps.deleteProject(id, stop.signal);
        } catch {
          r = "failed";
        }
        if (r === "ok") gone.push(id);
        else failed++;
        step();
      }
    };
    await Promise.all(Array.from({ length: Math.min(concurrency, jobs.length) }, worker));
  } finally {
    clearTimeout(timer);
  }

  try {
    await deps.forget(gone);
  } catch {
    /* the projects are gone; a trace left is removed with the next run */
  }
  return { kind: "done", total, failed, elsewhere };
}

// ── this browser's traces ────────────────────────────────────────────

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/**
 * What this browser still keeps about deleted projects, beyond the jobs
 * store's own forgetJobs (the device's list, the editor's unsaved copies
 * and title): the tab's export marks, its last Vorschau and Feinschliff
 * mark, a caption style a job still waited for, their entries in the lists
 * of before UX12 (kept for a rollback) and in the ids sent to the account.
 * Ids only: everything else (settings) stays. Every access guarded.
 */
export function forgetStoredTraces(
  ids: readonly string[],
  s: { local: StorageLike; session: StorageLike; scope: string; userId: string | null },
): void {
  if (ids.length === 0) return;
  const gone = new Set(ids);
  const guard = (fn: () => void) => {
    try {
      fn();
    } catch {
      /* storage blocked or the value unreadable: nothing to forget there */
    }
  };
  const read = (store: StorageLike, key: string): unknown => JSON.parse(store.getItem(key) ?? "null");

  for (const id of ids) guard(() => s.session.removeItem(exportHintKey(id)));
  guard(() => {
    const last = parseLastPreview(s.session.getItem(LAST_PREVIEW_KEY));
    if (last && gone.has(last.id)) s.session.removeItem(LAST_PREVIEW_KEY);
  });
  guard(() => {
    const mark = s.session.getItem(REFINE_KEY);
    if (mark !== null && gone.has(mark)) s.session.removeItem(REFINE_KEY);
  });
  guard(() => {
    const map = read(s.local, PENDING_KEY);
    if (!map || typeof map !== "object" || Array.isArray(map)) return;
    const keep = Object.fromEntries(Object.entries(map).filter(([id]) => !gone.has(id)));
    if (Object.keys(keep).length === Object.keys(map).length) return;
    if (Object.keys(keep).length) s.local.setItem(PENDING_KEY, JSON.stringify(keep));
    else s.local.removeItem(PENDING_KEY);
  });
  const dropFrom = (key: string, idOf: (entry: unknown) => unknown) =>
    guard(() => {
      const list = read(s.local, key);
      if (!Array.isArray(list)) return;
      const keep = list.filter((e) => !gone.has(String(idOf(e))));
      if (keep.length !== list.length) s.local.setItem(key, JSON.stringify(keep));
    });
  const jobIdOf = (e: unknown) => (e && typeof e === "object" ? (e as { jobId?: unknown }).jobId : undefined);
  dropFrom(ACTIVE_JOBS_KEY + s.scope, jobIdOf);
  dropFrom(LIBRARY_KEY + s.scope, jobIdOf);
  if (s.userId) dropFrom(`${CLAIMED_KEY}:${s.userId}`, (e) => e);
}

// ── the real modules ─────────────────────────────────────────────────

let storeModule: Promise<typeof import("@/features/jobs/jobsStore")> | null = null;
/** The jobs store, loaded once for the run's many calls (a chunk that
 *  didn't load is tried again next time). */
const loadStore = () =>
  (storeModule ??= import("@/features/jobs/jobsStore").catch((e: unknown) => {
    storeModule = null;
    throw e;
  }));

async function listIds(shown: readonly string[]): Promise<string[] | null> {
  const store = await loadStore();
  const ids = new Set<string>([...shown, ...store.getLocalJobs().map((j) => j.jobId)]);
  if (AUTH_ENABLED && getAuthState().signedIn) {
    try {
      const r = await apiFetch("/jobs?fields=summary", { cache: "no-store" });
      if (!r.ok) return null;
      const rows = (await r.json()) as unknown;
      if (!Array.isArray(rows)) return null;
      for (const row of rows) {
        const id = row && typeof row === "object" ? String((row as { id?: unknown }).id ?? "") : "";
        if (id) ids.add(id);
      }
    } catch {
      return null;
    }
  }
  return [...ids];
}

async function stopUpload(id: string): Promise<StopUpload> {
  const [store, controls, { getLiveUpload }] = await Promise.all([
    loadStore(),
    import("@/features/upload/uploadControls"),
    import("@/features/upload/uploadState"),
  ]);
  const live = getLiveUpload(id);
  // Its POST /jobs is out: the job is being made and can't be stopped
  // (the tile offers no Cancel then either).
  if (live?.starting && !live.paused) return "starting";
  if (await controls.runsElsewhere(id)) return "elsewhere";
  // Stopped (no page runs it): its interrupted multipart upload goes on
  // the server too, as the tile's Remove does.
  if (!live && !controls.canRetryInPlace(id)) {
    const rec = store.getLocalJob(id);
    const match = matchResumable(await listResumable().catch(() => []), rec?.fileSize, rec?.filename ?? "");
    if (match) await discardResumable(match.fp);
  }
  // Running here (also one waiting for "Los geht's": its start lets go of
  // it, pendingStart restoreStart) or failed here: cancelled, its record
  // gone; that removal runs on the upload records' own queue, so the
  // record goes here at once too.
  await controls.cancelUpload(id);
  store.removeJob(id);
  return "ok";
}

async function forget(ids: string[]): Promise<void> {
  const store = await loadStore();
  if (ids.length) store.forgetJobs(ids);
  let local: StorageLike | null = null;
  let session: StorageLike | null = null;
  try {
    local = localStorage;
    session = sessionStorage;
  } catch {
    /* storage blocked: nothing kept there */
  }
  if (local && session) forgetStoredTraces(ids, { local, session, scope: storageScope(), userId: getAuthState().userId ?? null });
  // Every interrupted upload no tab runs (the start screen would offer to
  // continue it): its record goes, its parts on the server too.
  try {
    for (const r of await listResumable()) await discardResumable(r.fp);
  } catch {
    /* no IndexedDB here */
  }
}

function realDeps(): DeleteAllDeps {
  return {
    listIds,
    stopUpload,
    deleteProject: async (id, signal) => (await loadStore()).deleteProject(id, { signal }),
    forget,
  };
}
