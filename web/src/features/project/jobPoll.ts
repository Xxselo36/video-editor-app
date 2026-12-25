/**
 * The poll behind /app/p/[jobId] (useJobPoll), without React: GET
 * /jobs/{id}, again every 2 s while it runs (pending / processing),
 * paused while the tab is hidden (the hook asks again when it shows).
 *
 * Back from Feinschliff, the Vorschau shows what the server has after
 * the editor's last saves (lib/pendingSaves):
 * - the first GET waits for this job's saves still out (SAVES_WAIT_MS,
 *   as the editor's own load does); while any are out the poll goes on,
 *   and once they settle it asks again at once (also when that first
 *   wait ran out, and when they settle while a GET is out: its answer
 *   may have been read before they landed). `settled` comes with the
 *   first job asked for after them: the Vorschau reads the doc again
 *   then.
 * - a job whose proxy the Vorschau plays (proxyPlays.ts playsProxy) needs
 *   no preview: none is asked for or followed, unless the proxy couldn't
 *   be played there (needPreview()).
 * - else, in review, a preview that doesn't show the stored timeline yet
 *   (previewBehind) is followed until it does: "building" every 2 s.
 *   "stale" (none being built: a server that has the proxy skips the
 *   rebuilds, or a fresh job has none yet) asks for one, POST
 *   /jobs/{id}/preview, once per timeline revision (edit_rev). The
 *   player's own request for the file can't start it: the browser
 *   answers that from its cache. "stale" again after its build started
 *   (the POST said so, or a GET said "building"): the build was lost (a
 *   backend restart or deploy keeps none) and is asked for again, at
 *   most LOST_ASKS times. "failed" asks once more. Failed again, lost
 *   too often, the POST refused PREVIEW_ERRORS times in a row (409,
 *   429, 5xx) or "building" for BUILD_MAX_MS (a build that hangs), the
 *   poll gives up on that revision (`previewFailed`: the Vorschau says
 *   so) and tries again by itself now and then (AGAIN_MS, longer each
 *   time) while the page is open.
 *
 * setJob(job): a newer job than the last answer (POST /render's): shown
 * at once, polled again from there; an answer to a request sent before
 * it is dropped. One GET at a time: one asked for while another is out
 * goes when it is back. A request the server doesn't answer within
 * REQUEST_MS (a stalled connection: fetch has no limit of its own) is
 * given up and asked again later, so it never holds the poll. Such
 * failures in a row are counted (`failures`): the Vorschau says the
 * server can't be reached after UNREACHABLE_AFTER and keeps trying.
 *
 * At rest (nothing runs, no save is out, no preview to follow) the v2
 * Vorschau still learns what another device did (an export started or
 * finished, Feinschliff, a rename, a delete): every REST_MS it asks for
 * the job's status row (GET /jobs/status, an empty 304 while nothing
 * changed), and a row that differs from the job shown brings the whole
 * job. Not while the tab is hidden (it asks when it shows) nor while a
 * video of the page plays (`playing`: the next look then), and never for
 * a job that is gone.
 *
 * A job seen in review or exported marks this tab's export hint
 * (features/jobs/localJobs): a later queued run of it can only be an
 * export (previewStateOf).
 */
import { apiFetch } from "@/lib/api";
import { sameTimeline } from "@/lib/editSave";
import { hasPendingSaves, waitForSaves } from "@/lib/pendingSaves";
import { playsProxy } from "@/features/editor/session/proxyPlays";
import { setExportHint } from "@/features/jobs/localJobs";
import type { JobStatus } from "@/features/jobs/types";

const POLL_MS = 2000;
// After an answer that isn't a job (a 502 / 503 while the backend
// restarts on a deploy, offline), or a preview nothing is building:
// again after 2 s, doubling to 30 s.
const RETRY_MAX_MS = 30_000;
/** How long the first GET waits for the editor's last saves (the editor's own load waits as long). */
export const SAVES_WAIT_MS = 8000;
/** How often a revision's preview is asked for again after its build was lost. */
export const LOST_ASKS = 2;
/** POST /jobs/{id}/preview answered with an error (not 410) this often in a row for one revision: given up on it. */
export const PREVIEW_ERRORS = 5;
/** A revision whose preview has been "building" this long (since this page saw it so): given up on it (a build that hangs). */
export const BUILD_MAX_MS = 15 * 60_000;
/** Given up on a preview: asked for again after this long, twice as long after each time it fails again, at most AGAIN_MAX_MS. */
export const AGAIN_MS = 60_000;
const AGAIN_MAX_MS = 10 * 60_000;
/** A request without an answer after this long is given up (and asked again later). */
export const REQUEST_MS = 20_000;
/** At rest: how often the page looks whether the job changed elsewhere (its status row). */
export const REST_MS = 45_000;
/** GETs in a row without an answer to go by (offline, none in time, a
 *  5xx / 429) after which the page says the server can't be reached:
 *  about 6 s offline (tries at 0, 2 and 6 s), longer when they hang. */
export const UNREACHABLE_AFTER = 3;
// Saves still out after that are waited for this long at a time.
const SAVES_WATCH_MS = 60_000;

/** The wait before the next try after `failures` failed ones in a row. */
function retryDelay(failures: number): number {
  return Math.min(POLL_MS * 2 ** Math.max(0, failures - 1), RETRY_MAX_MS);
}

export type Load =
  | { state: "loading" }
  | { state: "job"; job: JobStatus }
  | { state: "gone" }
  | { state: "failed"; status: number };

const running = (job: JobStatus) => job.status === "pending" || job.status === "processing";

/**
 * A preview that doesn't show the job's stored timeline (yet): the
 * server isn't done with it (a preview_status other than "ready"), or
 * the preview's clips aren't the stored ones (the editor's sameTimeline
 * rule, on start and end: the file has the clips' volume and fades
 * baked in, the player applies their speed). The Vorschau plays none
 * such, in review and while Fertigstellen runs (PreviewVideo).
 */
export function previewOutdated(job: JobStatus): boolean {
  if (job.preview_status && job.preview_status !== "ready") return true;
  return !sameTimeline(
    (job.preview_segments ?? []).map(([start, end]) => ({ start, end })),
    (job.edit_segments ?? []).map((x) => ({ start: x.start, end: x.end })),
    job.duration ?? 0,
  );
}

/** A job in review whose preview is outdated: the poll follows it
 *  until it isn't, and asks for it (only a job in review can build one). */
export function previewBehind(job: JobStatus): boolean {
  return job.status === "awaiting_review" && previewOutdated(job);
}

/**
 * The status row of GET /jobs/status says the job changed since `job`
 * was shown: another state, another export (renders_ok), another preview,
 * another name, another day's download_token (in the page's download
 * links), or a later write at all (updated_at: any change of the job;
 * compared only where both have it).
 */
export function changedSince(job: JobStatus, row: Record<string, unknown>): boolean {
  if (row.status !== job.status) return true;
  if ((Number(row.renders_ok) || 0) !== (job.renders_ok ?? 0)) return true;
  if ((row.preview_version ?? null) !== (job.preview_version ?? null)) return true;
  if ((row.title ?? null) !== (job.title ?? null)) return true;
  if ((row.download_token ?? null) !== (job.download_token ?? null)) return true;
  return typeof row.updated_at === "number" && typeof job.updated_at === "number" && row.updated_at !== job.updated_at;
}

export type PollEvents = {
  /** The v2 Vorschau shows every state; v1 opens the editor on review (toEditor). */
  v2: boolean;
  load(load: Load): void;
  /** This job's pending saves settled; the job shown with it was asked for after them. */
  settled(): void;
  /** true: the preview of the stored timeline couldn't be built (asked once more, it failed
   *  again); false: a newer timeline, or a preview that shows it. */
  previewFailed(failed: boolean): void;
  toEditor(): void;
  /** A video of the page plays: the look at rest waits (nothing may change under it). */
  playing?(): boolean;
  /** GETs in a row without an answer to go by (see UNREACHABLE_AFTER);
   *  0 again with the next answer. */
  failures?(n: number): void;
};

export type JobPollControl = {
  setJob(job: JobStatus): void;
  /** GET /jobs/{id} now (the first one waits for the saves all the same). */
  refresh(): void;
  /** The proxy can't be played here after all: the preview is needed. */
  needPreview(): void;
  stop(): void;
};

export function startJobPoll(jobId: string, on: PollEvents): JobPollControl {
  let stopped = false;
  let started = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  // A GET is out; one asked for meanwhile goes when it is back.
  let busy = false;
  let queued = false;
  let failures = 0;
  // Answers in a row whose preview is behind with nothing building.
  let idle = 0;
  // Bumped by setJob: answers to requests sent before are older.
  let shown = 0;
  let hadJob = false;
  // The editor's saves: how often they settled, and the last of those
  // reported (with the first job asked for after it).
  let settles = 0;
  let reported = 0;
  let watching = false;
  // The preview of the stored timeline, per revision: asked for
  // ("stale"), its build started, asked again after a lost build (how
  // often), asked once more after a failure, the POST's errors in a row,
  // "building" since (this page's clock), given up.
  const forRev = (rev: number) => ({
    rev,
    asked: false,
    started: false,
    lost: 0,
    retried: false,
    errors: 0,
    buildingSince: null as number | null,
    gaveUp: false,
    againAt: Infinity,
  });
  let rebuild = forRev(NaN);
  let failedNow = false;
  // How often it was given up on in a row (the wait before it is asked for again).
  let givenUp = 0;
  // needPreview(): the Vorschau's proxy failed.
  let proxyFailed = false;
  // The job on screen (what a look at rest compares with); the job is
  // gone or not this visitor's (404, 401, 403): no looks at rest.
  let shownJob: JobStatus | null = null;
  let halted = false;
  // Bumped by every GET and setJob: a look at rest that was out
  // meanwhile schedules nothing.
  let epoch = 0;
  // The last status row of a look at rest and its ETag (If-None-Match).
  let restRow: Record<string, unknown> | null = null;
  let restTag: string | null = null;

  const hidden = () => typeof document !== "undefined" && document.hidden;
  const setFailures = (n: number) => {
    if (n === failures) return;
    failures = n;
    on.failures?.(n);
  };
  /** A preview to follow: the Vorschau plays it, and it isn't there yet. */
  const follows = (job: JobStatus) => previewBehind(job) && (proxyFailed || !playsProxy(job));
  const setFailed = (failed: boolean) => {
    if (failed === failedNow) return;
    failedNow = failed;
    on.previewFailed(failed);
  };

  /** The next GET soon (`again`), else the next look at rest (the v2
   *  Vorschau's: v1's project page stays as it was). */
  const next = (again: boolean) => {
    clearTimeout(timer);
    if (stopped || hidden()) return;
    if (!again) {
      if (!halted && on.v2) timer = setTimeout(() => void rest(), REST_MS);
      return;
    }
    const backoff = failures || idle;
    timer = setTimeout(() => void tick(), backoff ? retryDelay(backoff) : POLL_MS);
  };

  /** GET /jobs/status for this job: its row, "missing" (gone), "unknown"
   *  (a server without the batch endpoint: 404), "denied" (401, 403: not
   *  signed in, or not this visitor's), null (no answer). */
  const statusRow = async (): Promise<Record<string, unknown> | "missing" | "unknown" | "denied" | null> => {
    const limit = new AbortController();
    const timer = setTimeout(() => limit.abort(), REQUEST_MS);
    try {
      const headers: Record<string, string> = {};
      if (restTag && restRow) headers["If-None-Match"] = restTag;
      // our own If-None-Match decides: the HTTP cache must not answer
      const r = await apiFetch(`/jobs/status?ids=${encodeURIComponent(jobId)}`, { headers, cache: "no-store", signal: limit.signal });
      if (r.status === 304 && restRow) return restRow;
      if (r.status === 404) return "unknown";
      if (r.status === 401 || r.status === 403) return "denied";
      if (!r.ok) return null;
      const body = (await r.json()) as { jobs?: unknown; missing?: unknown };
      const rows = Array.isArray(body.jobs) ? (body.jobs as Record<string, unknown>[]) : [];
      const row = rows.find((x) => x && typeof x === "object" && x.id === jobId);
      if (!row) return Array.isArray(body.missing) && body.missing.includes(jobId) ? "missing" : null;
      restRow = row;
      restTag = r.headers.get("ETag");
      return row;
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  };

  /** A look at rest: the whole job once its status row says it changed
   *  (or can't say: a server without the batch endpoint), else the next
   *  look in REST_MS. Not while the tab is hidden, nor while a video plays. */
  const rest = async () => {
    if (stopped || hidden()) return;
    if (on.playing?.()) return next(false);
    if (rebuild.gaveUp && Date.now() >= rebuild.againAt) {
      // One more ask, not a whole round (the note stays until a preview is
      // there); a build that still hangs isn't followed again.
      rebuild = {
        ...forRev(rebuild.rev),
        lost: LOST_ASKS,
        errors: PREVIEW_ERRORS - 1,
        buildingSince: rebuild.buildingSince,
      };
      void tick();
      return;
    }
    const at = epoch;
    const row = await statusRow();
    if (stopped || at !== epoch) return;
    if (row === "denied") {
      // As for the GET: sign-in opens (apiFetch); no looks meanwhile.
      halted = true;
      return;
    }
    const changed = row === "missing" || row === "unknown" || (row !== null && shownJob !== null && changedSince(shownJob, row));
    if (changed) void tick();
    else next(false);
  };

  const show = (job: JobStatus, fresh: boolean) => {
    shownJob = job;
    halted = false;
    hadJob = true;
    const nothingBuilds = job.preview_status === "stale" || job.preview_status === "failed";
    idle = follows(job) && nothingBuilds ? idle + 1 : 0;
    if (job.status === "awaiting_review" || job.status === "done") setExportHint(jobId);
    on.load({ state: "job", job });
    if (fresh) on.settled();
  };

  /** No preview of this revision to come: the Vorschau says so. */
  const giveUp = () => {
    rebuild.gaveUp = true;
    rebuild.againAt = Date.now() + Math.min(AGAIN_MS * 2 ** givenUp++, AGAIN_MAX_MS);
    setFailed(true);
  };

  /** A build of this revision failed (the job says so, or the server refused one): asked once more, then given up. */
  const failedBuild = (): "retry" | null => {
    if (!rebuild.retried) {
      rebuild.retried = true;
      return "retry";
    }
    giveUp();
    return null;
  };

  /** Whether the shown job's preview is to be asked for: "ask" (stale), "retry" (failed). */
  const wanted = (job: JobStatus): "ask" | "retry" | null => {
    if (!follows(job)) {
      rebuild = forRev(NaN);
      givenUp = 0;
      setFailed(false);
      return null;
    }
    const rev = job.edit_rev ?? 0;
    if (rev !== rebuild.rev) {
      rebuild = forRev(rev);
      givenUp = 0;
      setFailed(false);
    }
    if (rebuild.gaveUp) return null;
    if (job.preview_status === "building") {
      rebuild.started = true;
      const now = Date.now();
      rebuild.buildingSince ??= now;
      // a build that never ends (a hung encode)
      if (now - rebuild.buildingSince >= BUILD_MAX_MS) giveUp();
      return null;
    }
    rebuild.buildingSince = null;
    if (job.preview_status === "stale") {
      if (!rebuild.asked) {
        rebuild.asked = true;
        return "ask";
      }
      if (rebuild.started) {
        // Its build is gone without a preview or a failure: lost.
        rebuild.started = false;
        if (rebuild.lost < LOST_ASKS) {
          rebuild.lost++;
          return "ask";
        }
        giveUp();
      }
      return null;
    }
    return job.preview_status === "failed" ? failedBuild() : null;
  };

  /** POST /jobs/{id}/preview: "started" (building, or ready already),
   *  "refused" (410: nothing to build from, or the server started none),
   *  "error" (another refusal: 409, 429, 5xx), null (no answer). Both
   *  are asked again with a later "stale" or "failed". */
  const askForPreview = async (): Promise<"started" | "refused" | "error" | null> => {
    const limit = new AbortController();
    const timer = setTimeout(() => limit.abort(), REQUEST_MS);
    try {
      const r = await apiFetch(`/jobs/${jobId}/preview`, { method: "POST", signal: limit.signal });
      if (r.status === 410) return "refused";
      if (!r.ok) return "error";
      const a = (await r.json()) as { preview_status?: string };
      return a.preview_status === "building" || a.preview_status === "ready" ? "started" : "refused";
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  };

  /** Show the job and ask for the preview it wants. Whether to poll
   *  again; null: setJob showed a newer one meanwhile. */
  const settle = async (job: JobStatus, asked: number, fresh: boolean): Promise<boolean | null> => {
    show(job, fresh);
    let want = wanted(job);
    while (want) {
      const res = await askForPreview();
      if (stopped || asked !== shown) return null;
      if (res === "started") {
        // something builds it now: followed every 2 s
        rebuild.started = true;
        rebuild.errors = 0;
        idle = 0;
        break;
      }
      if (res === null || res === "error") {
        if (want === "ask") rebuild.asked = false;
        else rebuild.retried = false;
        // a server that keeps refusing (not a connection that comes and goes)
        if (res === "error" && ++rebuild.errors >= PREVIEW_ERRORS) giveUp();
        break;
      }
      want = failedBuild();
    }
    return running(job) || hasPendingSaves(jobId) || (follows(job) && !rebuild.gaveUp);
  };

  /** One GET /jobs/{id}. Whether to poll again; null: nothing to schedule from it. */
  const poll = async (): Promise<boolean | null> => {
    const asked = shown;
    const settledBefore = settles;
    const limit = new AbortController();
    const timer = setTimeout(() => limit.abort(), REQUEST_MS);
    try {
      // (Past the browser's cache: a tab brought back the next day may be
      // shown yesterday's project there, and wouldn't know what day it is.)
      const r = await apiFetch(`/jobs/${jobId}`, { cache: "no-store", signal: limit.signal });
      if (stopped || asked !== shown) return null;
      if (r.status === 404) {
        setFailures(0);
        halted = true;
        on.load({ state: "gone" });
        return false;
      }
      if (r.status === 401 || r.status === 403) {
        // Sign-in opens (apiFetch); nothing to poll meanwhile.
        setFailures(0);
        halted = true;
        if (!hadJob) on.load({ state: "failed", status: r.status });
        return false;
      }
      if (!r.ok) {
        // A hiccup (5xx, 429): keep what is shown, try again later.
        setFailures(failures + 1);
        return true;
      }
      setFailures(0);
      const job: JobStatus = await r.json();
      clearTimeout(timer);
      if (stopped || asked !== shown) return null;
      if (!on.v2 && job.status === "awaiting_review") {
        on.toEditor();
        return null;
      }
      const fresh = settledBefore > reported;
      if (fresh) reported = settledBefore;
      return await settle(job, asked, fresh);
    } catch {
      // offline, or no answer in time: try again
      if (stopped || asked !== shown) return null;
      setFailures(failures + 1);
      return true;
    } finally {
      clearTimeout(timer);
    }
  };

  const tick = async (): Promise<void> => {
    clearTimeout(timer);
    if (stopped) return;
    if (busy) {
      queued = true;
      return;
    }
    // A save that settles while this GET is out: its answer may have been
    // read before the save landed, so it is asked again then.
    if (hasPendingSaves(jobId)) watch();
    busy = true;
    epoch++;
    let again: boolean | null = null;
    try {
      again = await poll();
    } finally {
      busy = false;
    }
    if (stopped) return;
    if (queued) {
      queued = false;
      void tick();
      return;
    }
    if (again !== null) next(again);
    if (hasPendingSaves(jobId)) watch();
  };

  /** Saves of this job still out: asked again as soon as they settle. */
  const watch = () => {
    if (watching || stopped) return;
    watching = true;
    void waitForSaves(jobId, SAVES_WATCH_MS).then((done) => {
      watching = false;
      if (stopped) return;
      if (!done) {
        watch();
        return;
      }
      settles++;
      void tick();
    });
  };

  void (async () => {
    // A save the editor sent as it closed may still be on its way: the
    // first answer shows the state the user left.
    if (hasPendingSaves(jobId)) {
      if (await waitForSaves(jobId, SAVES_WAIT_MS)) settles++;
      if (stopped) return;
    }
    started = true;
    void tick();
  })();

  return {
    setJob(job) {
      shown++;
      epoch++;
      clearTimeout(timer);
      setFailures(0);
      void settle(job, shown, false).then((again) => {
        if (again !== null && started) next(again);
      });
    },
    refresh() {
      if (started) void tick();
    },
    needPreview() {
      proxyFailed = true;
      if (started) void tick();
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
    },
  };
}
