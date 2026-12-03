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
 * "Los geht's" too). A stopped one, or a failed one this page holds for
 * "Try again", is given up: its interrupted multipart upload aborted on
 * the server, and only once the server answered is its record forgotten. One whose bytes were all stored may have made its job
 * although POST /jobs' answer was lost (lib/uploadResume findUploadJob):
 * that job is deleted with the projects. An upload this page can't stop
 * counts as not deleted: it runs in another tab, its POST /jobs is out (or
 * waits for the connection to go out again: the job may come), or the
 * server didn't answer. Then the projects, a few at a time: a 404 is fine
 * (gone already); any other answer, or none before the run's deadline,
 * counts as not deleted and the project stays on the list. Last, what this
 * browser still keeps about the deleted ones (forgetStoredTraces) and —
 * without accounts, when nothing failed — every other interrupted upload
 * no tab runs (the start screen would offer to continue it), each
 * forgotten once its abort was answered; one the sweep couldn't settle
 * counts as not deleted. Settings stay: the language,
 * "Zuletzt benutzt", the default caption style, the editor tour's flag.
 *
 * One deadline covers the whole run (the account's list, the uploads, the
 * projects, the records): the dialog, which waits for it, never hangs on a
 * bad connection. Past it nothing more starts: what is left counts as not
 * deleted and stays as it is.
 */
import { apiFetch } from "@/lib/api";
import { AUTH_ENABLED, getAuthState, storageScope } from "@/lib/auth";
import { ACTIVE_JOBS_KEY } from "@/lib/activeJobs";
import { LIBRARY_KEY } from "@/lib/library";
import { findRecord, findUploadJob, giveUpResumable, listResumable } from "@/lib/uploadResume";
import { CLAIMED_KEY } from "@/features/jobs/claim";
import { exportHintKey } from "@/features/jobs/localJobs";
import { isUploadId } from "@/features/jobs/projects";
import { REFINE_KEY } from "@/features/project/nav";
import { LAST_PREVIEW_KEY, parseLastPreview } from "@/features/project/pickPreview";
import { PENDING_KEY } from "@/features/start/captionDefault";
import { matchResumable } from "@/features/upload/useResumable";

/** How stopping an upload of this browser went. */
export type StopUpload =
  /** Stopped and forgotten here, its parts given up on the server. */
  | { kind: "gone" }
  /** Its POST /jobs made job `id` (the answer was lost): that job is
   *  deleted with the projects; then the upload goes, and its record `fp`. */
  | { kind: "job"; id: string; fp: string }
  /** It runs in another tab. */
  | { kind: "elsewhere" }
  /** Its POST /jobs is out: the job is being made. */
  | { kind: "starting" }
  /** The server didn't answer (its parts, its job): it stays for now. */
  | { kind: "failed" };

/** An upload whose job was deleted: what is left of it here. */
export type LeftUpload = { id: string; fp: string };

/** What a run works on and with (the real modules, unless a test passes its own). */
export type DeleteAllDeps = {
  /** Every project id of this visitor (uploads' temporary ids too) with
   *  the ones the screen showed; null: the account's list couldn't be
   *  loaded. */
  listIds(shown: readonly string[], signal: AbortSignal): Promise<string[] | null>;
  /** Stop an upload of this browser. */
  stopUpload(id: string, signal: AbortSignal): Promise<StopUpload>;
  /** DELETE /jobs/{id} and forget it here (jobsStore deleteProject). */
  deleteProject(id: string, signal: AbortSignal): Promise<"ok" | "failed">;
  /** Forget what this browser keeps about these (deleted) projects, the
   *  uploads `left` whose job was deleted, and — `sweep` — every other
   *  interrupted upload no tab runs. `report.left`: how many of those the
   *  sweep hasn't settled (yet): a job it found but couldn't delete, a
   *  question or an abort without answer, one not reached by the
   *  deadline. Read when the run ends, also at the deadline. */
  forget(ids: string[], opts: { left: LeftUpload[]; sweep: boolean; signal: AbortSignal; report: SweepReport }): Promise<void>;
};

/** What the sweep of the other interrupted uploads left (DeleteAllDeps.forget). */
export type SweepReport = { left: number };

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
  /** The whole run gives up what is still open this long after it began. */
  deadlineMs?: number;
  /** The other interrupted uploads of this browser go too (default:
   *  without accounts, where every one of them is this visitor's). */
  sweep?: boolean;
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

/** `p`, or `fallback` once `signal` aborts (whatever `p` still waits for). */
function until<T>(p: Promise<T>, signal: AbortSignal, fallback: T): Promise<T> {
  if (signal.aborted) return Promise.resolve(fallback);
  return new Promise<T>((resolve) => {
    const stop = () => resolve(fallback);
    signal.addEventListener("abort", stop, { once: true });
    p.then(resolve, () => resolve(fallback)).finally(() => signal.removeEventListener("abort", stop));
  });
}

async function run(
  shown: readonly string[],
  { deps = realDeps(), onProgress, concurrency = 4, deadlineMs = 60_000, sweep = !AUTH_ENABLED }: DeleteAllOptions,
): Promise<DeleteAllResult> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), deadlineMs);
  const signal = stop.signal;
  try {
    const listed = await until(deps.listIds(shown, signal), signal, null);
    if (listed === null) return { kind: "listFailed" };
    const ids = [...new Set(listed)];
    const total = ids.length;
    const jobs = ids.filter((id) => !isUploadId(id));
    const isListed = new Set(jobs);
    // job id → the uploads it came from (their answer lost): decided with it.
    const madeBy = new Map<string, LeftUpload[]>();
    const gone: string[] = [];
    const left: LeftUpload[] = [];
    let decided = 0;
    let failed = 0;
    let elsewhere = false;
    const step = () => onProgress?.({ done: decided, total });

    // Past the deadline nothing more starts: what is left counts as not
    // deleted and stays as it is (the result already says so).
    const late = { kind: "failed" } as StopUpload;
    for (const id of ids.filter(isUploadId)) {
      const r = signal.aborted ? late : await until(deps.stopUpload(id, signal), signal, late);
      if (r.kind === "job") {
        madeBy.set(r.id, [...(madeBy.get(r.id) ?? []), { id, fp: r.fp }]);
        if (!jobs.includes(r.id)) jobs.push(r.id);
        continue;
      }
      decided++;
      if (r.kind === "gone") gone.push(id);
      else {
        failed++;
        if (r.kind === "elsewhere") elsewhere = true;
      }
      step();
    }

    let next = 0;
    const worker = async () => {
      while (next < jobs.length) {
        const id = jobs[next++];
        const r = signal.aborted ? "failed" : await until(deps.deleteProject(id, signal), signal, "failed" as const);
        const uploads = madeBy.get(id) ?? [];
        const items = (isListed.has(id) ? 1 : 0) + uploads.length;
        decided += items;
        if (r === "ok") {
          gone.push(id, ...uploads.map((u) => u.id));
          left.push(...uploads);
        } else failed += items;
        step();
      }
    };
    await Promise.all(Array.from({ length: Math.min(concurrency, jobs.length) }, worker));

    // The deleted ones are forgotten also past the deadline (they are gone
    // on the server); the sweep counts what it couldn't settle.
    const report: SweepReport = { left: 0 };
    await until(deps.forget(gone, { left, sweep: sweep && failed === 0, signal, report }), signal, undefined);
    return { kind: "done", total: total + report.left, failed: failed + report.left, elsewhere };
  } finally {
    clearTimeout(timer);
  }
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

async function listIds(shown: readonly string[], signal: AbortSignal): Promise<string[] | null> {
  const store = await loadStore();
  const ids = new Set<string>([...shown, ...store.getLocalJobs().map((j) => j.jobId)]);
  if (AUTH_ENABLED && getAuthState().signedIn) {
    try {
      const r = await apiFetch("/jobs?fields=summary", { cache: "no-store", signal });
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

async function stopUpload(id: string, signal: AbortSignal): Promise<StopUpload> {
  const [store, controls, { getLiveUpload, retries }] = await Promise.all([
    loadStore(),
    import("@/features/upload/uploadControls"),
    import("@/features/upload/uploadState"),
  ]);
  // Its POST /jobs is out, or waits for the connection to go out again:
  // the job may exist or still come (the tile offers no Cancel for the
  // first). The next run finds it on the list.
  if (getLiveUpload(id)?.starting) return { kind: "starting" };
  if (await controls.runsElsewhere(id)) return { kind: "elsewhere" };
  // Its interrupted multipart upload: by the File this page holds for
  // "Try again" (failed here), else — stopped: no page runs it, its File
  // not here — as the tile's Remove finds it. Its bytes all stored, its
  // POST /jobs may have made a job whose answer was lost: that job goes
  // with the projects. Else the upload is given up, its record forgotten
  // only once the server answered.
  const held = retries.get(id)?.file;
  let fp: string | null = null;
  if (held) fp = (await findRecord(held).catch(() => null))?.fp ?? null;
  else if (!getLiveUpload(id)) {
    const rec = store.getLocalJob(id);
    fp = matchResumable(await listResumable().catch(() => []), rec?.fileSize, rec?.filename ?? "")?.fp ?? null;
  }
  if (fp) {
    const job = await findUploadJob(fp, signal);
    if (job === "unknown") return { kind: "failed" };
    if (job !== "none") return { kind: "job", id: job.id, fp };
    const given = await giveUpResumable(fp, signal, { held: Boolean(held) });
    if (given !== "ok") return { kind: given === "running" ? "elsewhere" : "failed" };
  }
  // The run's deadline came meanwhile: it counted this one as not
  // deleted, so it stays.
  if (signal.aborted) return { kind: "failed" };
  // Running here (also one waiting for "Los geht's": its start lets go of
  // it, pendingStart restoreStart) or failed here: cancelled, its record
  // gone; that removal runs on the upload records' own queue, so the
  // record goes here at once too.
  if (!(await controls.cancelUpload(id))) return { kind: (await controls.runsElsewhere(id)) ? "elsewhere" : "starting" };
  store.removeJob(id);
  return { kind: "gone" };
}

async function forget(
  ids: string[],
  { left, sweep, signal, report }: { left: LeftUpload[]; sweep: boolean; signal: AbortSignal; report: SweepReport },
): Promise<void> {
  const store = await loadStore();
  // Uploads whose job is gone: their tile, then their parts (kept on no
  // answer: offered again, and given up by a later run).
  if (left.length) {
    const controls = await import("@/features/upload/uploadControls");
    for (const u of left) {
      await controls.cancelUpload(u.id).catch(() => false);
      await giveUpResumable(u.fp, signal).catch(() => "failed");
    }
  }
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
  if (!sweep) return;
  // Every other interrupted upload no tab runs (the start screen would
  // offer to continue it). One whose bytes were all stored may have made a
  // job (its answer lost): that goes first; no answer, and it stays. Each
  // counts as left (report) until it is settled: what stays is in the
  // result, not "all deleted".
  try {
    const records = await listResumable();
    report.left = records.length;
    for (const r of records) {
      if (signal.aborted) return;
      const job = await findUploadJob(r.fp, signal);
      if (job === "unknown") continue;
      if (job !== "none" && (await store.deleteProject(job.id, { signal })) !== "ok") continue;
      if ((await giveUpResumable(r.fp, signal)) === "ok") report.left--;
    }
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
