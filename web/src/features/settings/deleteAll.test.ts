// "Alle meine Projekte löschen" (./deleteAll): uploads first, then the
// projects a few at a time; partial failures counted, only what is gone
// forgotten; one run at a time; one deadline for the whole run (the
// account's list, a hanging DELETE, the records); a job an upload made
// whose answer was lost is deleted too; and the real wiring: which upload
// is cancelled, which can't be, which records go (only once the server
// answered), what this browser forgets (and what it keeps: settings).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryStorage } from "@/features/jobs/test-storage";
import type { DeleteAllDeps, LeftUpload, StopUpload } from "./deleteAll";

// The modules the real run talks to (the last describe uses them).
const store = {
  locals: [] as { jobId: string; filename: string; fileSize?: number }[],
  removed: [] as string[],
  forgotten: [] as string[][],
  deleted: [] as string[],
  failing: new Set<string>(),
};
vi.mock("@/features/jobs/jobsStore", () => ({
  getLocalJobs: () => store.locals,
  getLocalJob: (id: string) => store.locals.find((j) => j.jobId === id) ?? null,
  removeJob: (id: string) => void store.removed.push(id),
  forgetJobs: (ids: string[]) => void store.forgotten.push(ids),
  deleteProject: async (id: string, { signal }: { signal?: AbortSignal } = {}) => {
    expect(signal).toBeInstanceOf(AbortSignal);
    store.deleted.push(id);
    return store.failing.has(id) ? "failed" : "ok";
  },
}));
const uploads = {
  live: new Map<string, { starting?: boolean; paused?: boolean }>(),
  elsewhere: new Set<string>(),
  /** Failed here and held for "Try again": the File this page keeps. */
  retry: new Map<string, { file: { name: string; size: number } }>(),
  cancelled: [] as string[],
};
vi.mock("@/features/upload/uploadState", () => ({
  getLiveUpload: (id: string) => uploads.live.get(id) ?? null,
  get retries() {
    return uploads.retry;
  },
}));
vi.mock("@/features/upload/uploadControls", () => ({
  runsElsewhere: async (id: string) => uploads.elsewhere.has(id),
  canRetryInPlace: (id: string) => uploads.retry.has(id),
  cancelUpload: async (id: string) => {
    uploads.cancelled.push(id);
    return true;
  },
}));
/** This browser's interrupted uploads, and what the server answers about
 *  them: the job one made (`job`), whether an abort gets an answer. */
const resumable = {
  list: [] as { fp: string; name: string; size: number; completed?: boolean; job?: string }[],
  answers: true,
  given: [] as string[],
  /** Given up with the caller's own hold (`held`: "Try again"). */
  held: [] as string[],
  asked: [] as string[],
};
vi.mock("@/lib/uploadResume", () => ({
  listResumable: async () => resumable.list.map((r) => ({ ...r, pct: 40, updatedAt: 1, expiresAt: 2 })),
  findUploadJob: async (fp: string) => {
    const r = resumable.list.find((x) => x.fp === fp);
    if (!r?.completed) return "none";
    resumable.asked.push(fp);
    if (!resumable.answers) return "unknown";
    return r.job ? { id: r.job } : "none";
  },
  giveUpResumable: async (fp: string, signal?: AbortSignal, opts: { held?: boolean } = {}) => {
    if (!resumable.list.some((r) => r.fp === fp)) return "ok";
    if (!resumable.answers || signal?.aborted) return "failed";
    resumable.given.push(fp);
    if (opts.held) resumable.held.push(fp);
    resumable.list = resumable.list.filter((r) => r.fp !== fp);
    return "ok";
  },
  // The record of a File this page holds: by its bytes (here: name, size).
  findRecord: async (file: { name: string; size: number }) =>
    resumable.list.find((r) => r.name === file.name && r.size === file.size) ?? null,
  subscribeResumable: () => () => {},
}));

const local = new MemoryStorage();
const session = new MemoryStorage();

beforeEach(() => {
  local.clear();
  session.clear();
  vi.stubGlobal("localStorage", local);
  vi.stubGlobal("sessionStorage", session);
  store.locals = [];
  store.removed = [];
  store.forgotten = [];
  store.deleted = [];
  store.failing = new Set();
  uploads.live = new Map();
  uploads.elsewhere = new Set();
  uploads.retry = new Map();
  uploads.cancelled = [];
  resumable.list = [];
  resumable.answers = true;
  resumable.given = [];
  resumable.held = [];
  resumable.asked = [];
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const gone: StopUpload = { kind: "gone" };

/** Fake deps that log what happens, in order. */
function fake(opts: {
  ids: string[] | null;
  stop?: Record<string, StopUpload>;
  failing?: string[];
  hang?: string[];
  hangList?: boolean;
  hangForget?: boolean;
  hangStop?: string[];
  /** What the sweep leaves (forget's report). */
  sweepLeft?: number;
}) {
  const log: string[] = [];
  const forgot: { ids: string[]; left: LeftUpload[]; sweep: boolean }[] = [];
  let inFlight = 0;
  let maxInFlight = 0;
  const waitForAbort = (signal: AbortSignal) =>
    new Promise<never>((_, reject) => signal.addEventListener("abort", () => reject(new Error("aborted"))));
  const deps: DeleteAllDeps = {
    listIds: async (shown, signal) => {
      log.push(`list:${shown.join(",")}`);
      if (opts.hangList) await new Promise<never>(() => {});
      expect(signal).toBeInstanceOf(AbortSignal);
      return opts.ids;
    },
    stopUpload: async (id) => {
      log.push(`stop:${id}`);
      if (opts.hangStop?.includes(id)) await new Promise<never>(() => {});
      return opts.stop?.[id] ?? gone;
    },
    deleteProject: async (id, signal) => {
      log.push(`delete:${id}`);
      inFlight++;
      maxInFlight = Math.max(maxInFlight, inFlight);
      try {
        if (opts.hang?.includes(id)) await waitForAbort(signal);
        await Promise.resolve();
        return opts.failing?.includes(id) ? "failed" : "ok";
      } finally {
        inFlight--;
      }
    },
    forget: async (ids, { left, sweep, report }) => {
      forgot.push({ ids, left, sweep });
      if (opts.sweepLeft) report.left = opts.sweepLeft;
      if (opts.hangForget) await new Promise<never>(() => {});
    },
  };
  return { deps, log, forgot, maxInFlight: () => maxInFlight };
}

describe("the run", () => {
  it("stops the uploads first, then deletes the projects; all gone", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["job-a", "upl-1", "job-b", "upl-2"] });
    const progress: string[] = [];
    const r = await deleteAllProjects(["job-a"], { deps: f.deps, onProgress: (p) => progress.push(`${p.done}/${p.total}`) });
    expect(r).toEqual({ kind: "done", total: 4, failed: 0, elsewhere: false });
    expect(f.log).toEqual(["list:job-a", "stop:upl-1", "stop:upl-2", "delete:job-a", "delete:job-b"]);
    expect(f.forgot).toEqual([{ ids: ["upl-1", "upl-2", "job-a", "job-b"], left: [], sweep: true }]);
    expect(progress.at(-1)).toBe("4/4");
  });

  it("partial failure: counted, only what is gone is forgotten, and the other records stay (no sweep)", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a", "b", "c", "d"], failing: ["b", "d"] });
    const r = await deleteAllProjects([], { deps: f.deps });
    expect(r).toEqual({ kind: "done", total: 4, failed: 2, elsewhere: false });
    expect(f.forgot).toEqual([{ ids: ["a", "c"], left: [], sweep: false }]);
  });

  it("an upload it can't stop counts as not deleted: in another tab (said), its job being made, no answer from the server", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({
      ids: ["upl-here", "upl-tab", "upl-post", "upl-mute", "job"],
      stop: { "upl-tab": { kind: "elsewhere" }, "upl-post": { kind: "starting" }, "upl-mute": { kind: "failed" } },
    });
    const r = await deleteAllProjects([], { deps: f.deps });
    expect(r).toEqual({ kind: "done", total: 5, failed: 3, elsewhere: true });
    expect(f.forgot).toEqual([{ ids: ["upl-here", "job"], left: [], sweep: false }]);
    // The uploads were all asked before any project went.
    expect(f.log.indexOf("stop:upl-mute")).toBeLessThan(f.log.indexOf("delete:job"));
  });

  it("an upload whose POST /jobs made a job (its answer lost): that job goes too, the upload with it", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["upl-lost", "job-a"], stop: { "upl-lost": { kind: "job", id: "job-x", fp: "m1:9:lost" } } });
    const progress: string[] = [];
    const r = await deleteAllProjects([], { deps: f.deps, onProgress: (p) => progress.push(`${p.done}/${p.total}`) });
    expect(r).toEqual({ kind: "done", total: 2, failed: 0, elsewhere: false });
    expect(f.log.filter((l) => l.startsWith("delete:")).sort()).toEqual(["delete:job-a", "delete:job-x"]);
    expect(f.forgot[0].ids.sort()).toEqual(["job-a", "job-x", "upl-lost"]);
    expect(f.forgot[0].left).toEqual([{ id: "upl-lost", fp: "m1:9:lost" }]);
    expect(progress.at(-1)).toBe("2/2");
    // Its DELETE refused: the upload stays as well (its record, its tile).
    const g = fake({ ids: ["upl-lost"], stop: { "upl-lost": { kind: "job", id: "job-x", fp: "m1:9:lost" } }, failing: ["job-x"] });
    expect(await deleteAllProjects([], { deps: g.deps })).toEqual({ kind: "done", total: 1, failed: 1, elsewhere: false });
    expect(g.forgot).toEqual([{ ids: [], left: [], sweep: false }]);
  });

  it("the account's list didn't load: nothing is deleted", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: null });
    expect(await deleteAllProjects(["job"], { deps: f.deps })).toEqual({ kind: "listFailed" });
    expect(f.log).toEqual(["list:job"]);
    expect(f.forgot).toEqual([]);
  });

  it("the same id twice (shown and on the list) is deleted once", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a", "a", "b"] });
    expect(await deleteAllProjects(["a"], { deps: f.deps })).toEqual({ kind: "done", total: 2, failed: 0, elsewhere: false });
    expect(f.log.filter((l) => l.startsWith("delete:"))).toEqual(["delete:a", "delete:b"]);
  });

  it("a few at a time", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const ids = Array.from({ length: 11 }, (_, i) => `job-${i}`);
    const f = fake({ ids });
    const r = await deleteAllProjects([], { deps: f.deps, concurrency: 3 });
    expect(r).toMatchObject({ total: 11, failed: 0 });
    expect(f.maxInFlight()).toBe(3);
  });

  it("a DELETE that hangs is given up at the deadline and counted", async () => {
    vi.useFakeTimers();
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a", "slow", "b"], hang: ["slow"] });
    const run = deleteAllProjects([], { deps: f.deps, deadlineMs: 30_000 });
    await vi.advanceTimersByTimeAsync(30_000);
    expect(await run).toEqual({ kind: "done", total: 3, failed: 1, elsewhere: false });
    expect(f.forgot).toEqual([{ ids: ["a", "b"], left: [], sweep: false }]);
  });

  it("past the deadline nothing more starts: the uploads and projects it didn't reach count as not deleted and are left as they are", async () => {
    vi.useFakeTimers();
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["upl-slow", "upl-next", "a"], hangStop: ["upl-slow"] });
    const run = deleteAllProjects([], { deps: f.deps, deadlineMs: 20_000 });
    await vi.advanceTimersByTimeAsync(20_000);
    expect(await run).toEqual({ kind: "done", total: 3, failed: 3, elsewhere: false });
    await vi.advanceTimersByTimeAsync(5_000);
    expect(f.log).toEqual(["list:", "stop:upl-slow"]);
    expect(f.forgot).toEqual([{ ids: [], left: [], sweep: false }]);
  });

  it("what the sweep of the other records couldn't settle is in the result: not \"all deleted\"", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a", "b"], sweepLeft: 1 });
    expect(await deleteAllProjects([], { deps: f.deps, sweep: true })).toEqual({ kind: "done", total: 3, failed: 1, elsewhere: false });
  });

  it("one deadline for the whole run: an account list that hangs ends it (nothing deleted); records still open don't hold the dialog", async () => {
    vi.useFakeTimers();
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a"], hangList: true });
    const run = deleteAllProjects([], { deps: f.deps, deadlineMs: 20_000 });
    await vi.advanceTimersByTimeAsync(20_000);
    expect(await run).toEqual({ kind: "listFailed" });
    expect(f.log.filter((l) => l.startsWith("delete:"))).toEqual([]);
    // The traces and records past the deadline: the result doesn't wait.
    const g = fake({ ids: ["a"], hangForget: true });
    const run2 = deleteAllProjects([], { deps: g.deps, deadlineMs: 20_000 });
    await vi.advanceTimersByTimeAsync(20_000);
    expect(await run2).toEqual({ kind: "done", total: 1, failed: 0, elsewhere: false });
  });

  it("the other records of the browser go only without accounts (sweep: false with them)", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a"] });
    await deleteAllProjects([], { deps: f.deps, sweep: false });
    expect(f.forgot).toEqual([{ ids: ["a"], left: [], sweep: false }]);
  });

  it("one run at a time: a second tap while it runs gets the same run", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a", "b"] });
    const first = deleteAllProjects([], { deps: f.deps });
    const second = deleteAllProjects([], { deps: f.deps });
    expect(second).toBe(first);
    await first;
    expect(f.log.filter((l) => l.startsWith("list"))).toHaveLength(1);
    // Done: a new tap starts a new run.
    await deleteAllProjects([], { deps: f.deps });
    expect(f.log.filter((l) => l.startsWith("list"))).toHaveLength(2);
  });
});

describe("what this browser forgets", () => {
  it("the deleted projects' traces go; settings and other projects' stay", async () => {
    const { forgetStoredTraces } = await import("./deleteAll");
    local.setItem("cleocuts.lang", "de");
    local.setItem("cleocuts.prefs.v1", JSON.stringify({ last_used: { style: "clipper" } }));
    local.setItem("cleocuts.editor.tourDone.v1", "1");
    local.setItem("cleocuts.captionDefault.pending.v1", JSON.stringify({ gone: { presetId: "neon" }, kept: { presetId: "clean" } }));
    local.setItem("cleocuts.activeJobs.v1", JSON.stringify([{ jobId: "gone", filename: "a.mp4" }, { jobId: "kept", filename: "b.mp4" }]));
    local.setItem("cleo-library-v1", JSON.stringify([{ jobId: "gone", filename: "a.mp4", socialCaption: "hi" }]));
    local.setItem("cleocuts.jobs.claimed:u1", JSON.stringify(["gone", "kept"]));
    session.setItem("cleocuts.exporting.gone", "1");
    session.setItem("cleocuts.exporting.kept", "1");
    session.setItem("cleocuts.preview.last.v1", JSON.stringify({ id: "gone", at: 5 }));
    session.setItem("cleocuts.refine.v1", "gone");

    forgetStoredTraces(["gone"], { local, session, scope: "", userId: "u1" });

    expect(local.getItem("cleocuts.lang")).toBe("de");
    expect(local.getItem("cleocuts.prefs.v1")).toContain("clipper");
    expect(local.getItem("cleocuts.editor.tourDone.v1")).toBe("1");
    expect(JSON.parse(local.getItem("cleocuts.captionDefault.pending.v1")!)).toEqual({ kept: { presetId: "clean" } });
    expect(JSON.parse(local.getItem("cleocuts.activeJobs.v1")!)).toEqual([{ jobId: "kept", filename: "b.mp4" }]);
    expect(JSON.parse(local.getItem("cleo-library-v1")!)).toEqual([]);
    expect(JSON.parse(local.getItem("cleocuts.jobs.claimed:u1")!)).toEqual(["kept"]);
    expect(session.getItem("cleocuts.exporting.gone")).toBeNull();
    expect(session.getItem("cleocuts.exporting.kept")).toBe("1");
    expect(session.getItem("cleocuts.preview.last.v1")).toBeNull();
    expect(session.getItem("cleocuts.refine.v1")).toBeNull();
  });

  it("per user with accounts on; another project's marks stay; unreadable values are left alone", async () => {
    const { forgetStoredTraces } = await import("./deleteAll");
    local.setItem("cleocuts.activeJobs.v1:u1", JSON.stringify([{ jobId: "gone" }]));
    local.setItem("cleocuts.activeJobs.v1:u2", JSON.stringify([{ jobId: "gone" }]));
    local.setItem("cleocuts.captionDefault.pending.v1", JSON.stringify({ gone: {} }));
    local.setItem("cleo-library-v1:u1", "{not json");
    session.setItem("cleocuts.preview.last.v1", JSON.stringify({ id: "other", at: 5 }));
    session.setItem("cleocuts.refine.v1", "other");
    forgetStoredTraces(["gone"], { local, session, scope: ":u1", userId: "u1" });
    expect(JSON.parse(local.getItem("cleocuts.activeJobs.v1:u1")!)).toEqual([]);
    expect(JSON.parse(local.getItem("cleocuts.activeJobs.v1:u2")!)).toEqual([{ jobId: "gone" }]);
    expect(local.getItem("cleocuts.captionDefault.pending.v1")).toBeNull();
    expect(local.getItem("cleo-library-v1:u1")).toBe("{not json");
    expect(session.getItem("cleocuts.preview.last.v1")).toContain("other");
    expect(session.getItem("cleocuts.refine.v1")).toBe("other");
  });
});

describe("the real run (this browser's uploads and list)", () => {
  it("cancels what runs here, gives up what stopped, leaves what it can't stop (its POST /jobs out or waiting to go out again); deletes the rest", async () => {
    store.locals = [
      { jobId: "upl-live", filename: "live.mov", fileSize: 10 },
      { jobId: "upl-post", filename: "post.mov", fileSize: 11 },
      { jobId: "upl-wait", filename: "wait.mov", fileSize: 13 },
      { jobId: "upl-tab", filename: "tab.mov", fileSize: 12 },
      { jobId: "upl-stopped", filename: "stopped.mov", fileSize: 60 },
      { jobId: "job-a", filename: "a.mp4" },
      { jobId: "job-b", filename: "b.mp4" },
    ];
    uploads.live.set("upl-live", {});
    uploads.live.set("upl-post", { starting: true });
    // POST /jobs waits for the connection: a try may still make the job.
    uploads.live.set("upl-wait", { starting: true, paused: true });
    uploads.elsewhere.add("upl-tab");
    store.failing.add("job-b");
    // The stopped upload's interrupted multipart upload, and one of a
    // video no longer on the list (the start screen would offer it).
    resumable.list = [
      { fp: "m1:60:stopped", name: "stopped.mov", size: 60 },
      { fp: "m1:99:orphan", name: "orphan.mov", size: 99 },
    ];
    session.setItem("cleocuts.exporting.job-a", "1");
    local.setItem("cleocuts.lang", "de");

    const { deleteAllProjects } = await import("./deleteAll");
    const r = await deleteAllProjects(["job-a"]);

    expect(r).toEqual({ kind: "done", total: 7, failed: 4, elsewhere: true });
    // Running here and stopped: cancelled and off the list; the ones whose
    // POST /jobs is out or waits, and the one in another tab: left alone.
    expect(uploads.cancelled).toEqual(["upl-live", "upl-stopped"]);
    expect(store.removed).toEqual(["upl-live", "upl-stopped"]);
    // Every project on the server, with the run's signal; job-b refused.
    expect(store.deleted).toEqual(["job-a", "job-b"]);
    expect(store.forgotten).toEqual([["upl-live", "upl-stopped", "job-a"]]);
    // The stopped upload's parts, answered; not the orphan: a project
    // failed, so the browser's other records stay for the next run.
    expect(resumable.given).toEqual(["m1:60:stopped"]);
    expect(resumable.list.map((x) => x.fp)).toEqual(["m1:99:orphan"]);
    expect(session.getItem("cleocuts.exporting.job-a")).toBeNull();
    expect(local.getItem("cleocuts.lang")).toBe("de");
  });

  it("all gone: every other interrupted upload no tab runs goes too, each once the server answered", async () => {
    store.locals = [{ jobId: "job-a", filename: "a.mp4" }];
    resumable.list = [{ fp: "m1:99:orphan", name: "orphan.mov", size: 99 }];
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 1, failed: 0, elsewhere: false });
    expect(resumable.given).toEqual(["m1:99:orphan"]);
    expect(resumable.list).toEqual([]);
  });

  it("offline: a stopped upload whose abort gets no answer stays (record and tile), counted as not deleted", async () => {
    store.locals = [{ jobId: "upl-stopped", filename: "stopped.mov", fileSize: 60 }];
    resumable.list = [{ fp: "m1:60:stopped", name: "stopped.mov", size: 60 }];
    resumable.answers = false;
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 1, failed: 1, elsewhere: false });
    expect(uploads.cancelled).toEqual([]);
    expect(store.removed).toEqual([]);
    expect(resumable.list.map((x) => x.fp)).toEqual(["m1:60:stopped"]);
  });

  it("a stopped upload whose bytes were all stored and whose POST /jobs answer was lost: the job it made is deleted, then the upload goes", async () => {
    store.locals = [{ jobId: "upl-lost", filename: "lost.mov", fileSize: 70 }];
    resumable.list = [{ fp: "m1:70:lost", name: "lost.mov", size: 70, completed: true, job: "job-made" }];
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 1, failed: 0, elsewhere: false });
    expect(resumable.asked).toEqual(["m1:70:lost"]);
    expect(store.deleted).toEqual(["job-made"]);
    expect(uploads.cancelled).toEqual(["upl-lost"]);
    expect(store.forgotten).toEqual([["job-made", "upl-lost"]]);
    expect(resumable.list).toEqual([]);
    // No answer to that question: nothing decided, the upload stays.
    store.locals = [{ jobId: "upl-lost2", filename: "lost2.mov", fileSize: 71 }];
    resumable.list = [{ fp: "m1:71:lost2", name: "lost2.mov", size: 71, completed: true, job: "job-made2" }];
    resumable.answers = false;
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 1, failed: 1, elsewhere: false });
    expect(store.deleted).toEqual(["job-made"]);
    expect(resumable.list.map((x) => x.fp)).toEqual(["m1:71:lost2"]);
  });

  it("an upload this page failed and still holds (Try again): its record found by the File, given up once the server answered (its own hold aside), then cancelled; offline it stays", async () => {
    store.locals = [{ jobId: "upl-failed", filename: "f.mov", fileSize: 7 }];
    uploads.retry.set("upl-failed", { file: { name: "f.mov", size: 7 } });
    resumable.list = [{ fp: "m1:7:f", name: "f.mov", size: 7 }];
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects([], { sweep: false })).toEqual({ kind: "done", total: 1, failed: 0, elsewhere: false });
    // Not all its bytes stored: no POST /jobs went out, nothing to ask.
    expect(resumable.asked).toEqual([]);
    expect(resumable.held).toEqual(["m1:7:f"]);
    expect(uploads.cancelled).toEqual(["upl-failed"]);
    expect(store.forgotten).toEqual([["upl-failed"]]);
    // Offline: its abort gets no answer. It stays (held, its record and
    // tile) and counts as not deleted.
    store.locals = [{ jobId: "upl-failed2", filename: "g.mov", fileSize: 8 }];
    uploads.retry = new Map([["upl-failed2", { file: { name: "g.mov", size: 8 } }]]);
    uploads.cancelled = [];
    resumable.list = [{ fp: "m1:8:g", name: "g.mov", size: 8 }];
    resumable.answers = false;
    expect(await deleteAllProjects([], { sweep: false })).toEqual({ kind: "done", total: 1, failed: 1, elsewhere: false });
    expect(uploads.cancelled).toEqual([]);
    expect(resumable.list.map((x) => x.fp)).toEqual(["m1:8:g"]);
  });

  it("an upload held for Try again whose bytes were all stored and whose POST /jobs answer was lost: the job it made is deleted, then the upload goes; no answer, and it stays", async () => {
    store.locals = [{ jobId: "upl-held", filename: "h.mov", fileSize: 9 }];
    uploads.retry.set("upl-held", { file: { name: "h.mov", size: 9 } });
    resumable.list = [{ fp: "m1:9:h", name: "h.mov", size: 9, completed: true, job: "job-held" }];
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects([], { sweep: false })).toEqual({ kind: "done", total: 1, failed: 0, elsewhere: false });
    expect(resumable.asked).toEqual(["m1:9:h"]);
    expect(store.deleted).toEqual(["job-held"]);
    expect(uploads.cancelled).toEqual(["upl-held"]);
    expect(store.forgotten).toEqual([["job-held", "upl-held"]]);
    expect(resumable.list).toEqual([]);
    // No answer to that question: nothing decided, the upload stays held.
    store.locals = [{ jobId: "upl-held2", filename: "i.mov", fileSize: 10 }];
    uploads.retry = new Map([["upl-held2", { file: { name: "i.mov", size: 10 } }]]);
    uploads.cancelled = [];
    resumable.list = [{ fp: "m1:10:i", name: "i.mov", size: 10, completed: true, job: "job-held2" }];
    resumable.answers = false;
    expect(await deleteAllProjects([], { sweep: false })).toEqual({ kind: "done", total: 1, failed: 1, elsewhere: false });
    expect(store.deleted).toEqual(["job-held"]);
    expect(uploads.cancelled).toEqual([]);
  });

  it("the sweep's leftovers are counted: a job it found but couldn't delete, a question or an abort without answer; the next run settles them", async () => {
    store.locals = [{ jobId: "job-a", filename: "a.mp4" }];
    resumable.list = [
      { fp: "m1:5:lost", name: "lost.mov", size: 5, completed: true, job: "job-lost" },
      { fp: "m1:6:orphan", name: "orphan.mov", size: 6 },
    ];
    store.failing.add("job-lost");
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 2, failed: 1, elsewhere: false });
    expect(store.deleted).toEqual(["job-a", "job-lost"]);
    // The orphan is given up; the record whose job stayed is kept.
    expect(resumable.list.map((x) => x.fp)).toEqual(["m1:5:lost"]);
    // Next run: the job goes now, then the record; all deleted.
    store.failing.clear();
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 1, failed: 0, elsewhere: false });
    expect(resumable.list).toEqual([]);
    // No answers at all: both records stay, both counted.
    resumable.list = [
      { fp: "m1:5:lost", name: "lost.mov", size: 5, completed: true, job: "job-lost" },
      { fp: "m1:6:orphan", name: "orphan.mov", size: 6 },
    ];
    resumable.answers = false;
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 3, failed: 2, elsewhere: false });
    expect(resumable.list).toHaveLength(2);
  });
});
