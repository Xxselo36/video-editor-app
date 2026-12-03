// "Alle meine Projekte löschen" (./deleteAll): uploads first, then the
// projects a few at a time; partial failures counted, only what is gone
// forgotten; one run at a time; a hanging DELETE given up at the deadline;
// and the real wiring: which upload is cancelled, which can't be, what
// this browser forgets (and what it keeps: settings).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryStorage } from "@/features/jobs/test-storage";
import type { DeleteAllDeps, StopUpload } from "./deleteAll";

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
  retry: new Set<string>(),
  cancelled: [] as string[],
};
vi.mock("@/features/upload/uploadState", () => ({ getLiveUpload: (id: string) => uploads.live.get(id) ?? null }));
vi.mock("@/features/upload/uploadControls", () => ({
  runsElsewhere: async (id: string) => uploads.elsewhere.has(id),
  canRetryInPlace: (id: string) => uploads.retry.has(id),
  cancelUpload: async (id: string) => void uploads.cancelled.push(id),
}));
const resumable = { list: [] as { fp: string; name: string; size: number }[], discarded: [] as string[] };
vi.mock("@/lib/uploadResume", () => ({
  listResumable: async () => resumable.list.map((r) => ({ ...r, pct: 40, updatedAt: 1, expiresAt: 2 })),
  discardResumable: async (fp: string) => {
    resumable.discarded.push(fp);
    resumable.list = resumable.list.filter((r) => r.fp !== fp);
    return true;
  },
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
  uploads.retry = new Set();
  uploads.cancelled = [];
  resumable.list = [];
  resumable.discarded = [];
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** Fake deps that log what happens, in order. */
function fake(opts: {
  ids: string[] | null;
  stop?: Record<string, StopUpload>;
  failing?: string[];
  hang?: string[];
}) {
  const log: string[] = [];
  const forgot: string[][] = [];
  let inFlight = 0;
  let maxInFlight = 0;
  const deps: DeleteAllDeps = {
    listIds: async (shown) => {
      log.push(`list:${shown.join(",")}`);
      return opts.ids;
    },
    stopUpload: async (id) => {
      log.push(`stop:${id}`);
      return opts.stop?.[id] ?? "ok";
    },
    deleteProject: async (id, signal) => {
      log.push(`delete:${id}`);
      inFlight++;
      maxInFlight = Math.max(maxInFlight, inFlight);
      try {
        if (opts.hang?.includes(id)) {
          await new Promise<void>((_, reject) => signal.addEventListener("abort", () => reject(new Error("aborted"))));
        }
        await Promise.resolve();
        return opts.failing?.includes(id) ? "failed" : "ok";
      } finally {
        inFlight--;
      }
    },
    forget: async (ids) => void forgot.push(ids),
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
    expect(f.forgot).toEqual([["upl-1", "upl-2", "job-a", "job-b"]]);
    expect(progress.at(-1)).toBe("4/4");
  });

  it("partial failure: counted, and only what is gone is forgotten", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["a", "b", "c", "d"], failing: ["b", "d"] });
    const r = await deleteAllProjects([], { deps: f.deps });
    expect(r).toEqual({ kind: "done", total: 4, failed: 2, elsewhere: false });
    expect(f.forgot).toEqual([["a", "c"]]);
  });

  it("an upload it can't stop counts as not deleted: in another tab (said), or its job being made", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    const f = fake({ ids: ["upl-here", "upl-tab", "upl-post", "job"], stop: { "upl-tab": "elsewhere", "upl-post": "starting" } });
    const r = await deleteAllProjects([], { deps: f.deps });
    expect(r).toEqual({ kind: "done", total: 4, failed: 2, elsewhere: true });
    expect(f.forgot).toEqual([["upl-here", "job"]]);
    // The uploads were all asked before any project went.
    expect(f.log.indexOf("stop:upl-post")).toBeLessThan(f.log.indexOf("delete:job"));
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
    expect(f.forgot).toEqual([["a", "b"]]);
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
  it("cancels what runs here, gives up what stopped, leaves what it can't stop; deletes the rest", async () => {
    store.locals = [
      { jobId: "upl-live", filename: "live.mov", fileSize: 10 },
      { jobId: "upl-post", filename: "post.mov", fileSize: 11 },
      { jobId: "upl-tab", filename: "tab.mov", fileSize: 12 },
      { jobId: "upl-stopped", filename: "stopped.mov", fileSize: 60 },
      { jobId: "job-a", filename: "a.mp4" },
      { jobId: "job-b", filename: "b.mp4" },
    ];
    uploads.live.set("upl-live", {});
    uploads.live.set("upl-post", { starting: true });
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

    expect(r).toEqual({ kind: "done", total: 6, failed: 3, elsewhere: true });
    // Running here and stopped: cancelled and off the list; the one whose
    // POST /jobs is out and the one in another tab: left alone.
    expect(uploads.cancelled).toEqual(["upl-live", "upl-stopped"]);
    expect(store.removed).toEqual(["upl-live", "upl-stopped"]);
    // Every project on the server, with the run's signal; job-b refused.
    expect(store.deleted).toEqual(["job-a", "job-b"]);
    expect(store.forgotten).toEqual([["upl-live", "upl-stopped", "job-a"]]);
    // The stopped upload's parts, and every interrupted upload no tab runs.
    expect(resumable.discarded).toEqual(["m1:60:stopped", "m1:99:orphan"]);
    expect(session.getItem("cleocuts.exporting.job-a")).toBeNull();
    expect(local.getItem("cleocuts.lang")).toBe("de");
  });

  it("an upload this page failed and still holds (Try again) is cancelled without touching another's record", async () => {
    store.locals = [{ jobId: "upl-failed", filename: "f.mov", fileSize: 7 }];
    uploads.retry.add("upl-failed");
    resumable.list = [{ fp: "m1:7:f", name: "f.mov", size: 7 }];
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects([])).toEqual({ kind: "done", total: 1, failed: 0, elsewhere: false });
    expect(uploads.cancelled).toEqual(["upl-failed"]);
    // (cancelUpload aborts its multipart upload itself: the File is here.)
    expect(store.forgotten).toEqual([["upl-failed"]]);
  });
});
