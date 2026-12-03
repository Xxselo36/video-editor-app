// "Alle meine Projekte löschen" with accounts on (./deleteAll listIds): the
// account's list (GET /jobs?fields=summary, every device's projects) joins
// this browser's; when it can't be loaded — also not before the run's
// deadline — nothing is deleted; the browser's other upload records (maybe
// another user's of this browser) are left alone.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryStorage } from "@/features/jobs/test-storage";

const net = {
  answer: null as null | { status: number; body?: unknown } | "throw" | "hang",
  asked: [] as string[],
};
vi.mock("@/lib/api", () => ({
  apiFetch: async (path: string, init: RequestInit = {}) => {
    net.asked.push(path);
    const a = net.answer;
    if (a === "hang") {
      return new Promise((_, reject) => init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError"))));
    }
    if (a === "throw" || a === null) throw new TypeError("Failed to fetch");
    return { ok: a.status >= 200 && a.status < 300, status: a.status, json: async () => a.body };
  },
}));
vi.mock("@/lib/auth", () => ({
  AUTH_ENABLED: true,
  getAuthState: () => ({ signedIn: true, userId: "u1" }),
  storageScope: () => ":u1",
}));
const store = { locals: [] as { jobId: string; filename: string }[], deleted: [] as string[] };
vi.mock("@/features/jobs/jobsStore", () => ({
  getLocalJobs: () => store.locals,
  getLocalJob: (id: string) => store.locals.find((j) => j.jobId === id) ?? null,
  removeJob: () => {},
  forgetJobs: () => {},
  deleteProject: async (id: string) => {
    store.deleted.push(id);
    return "ok";
  },
}));
const resumable = { listed: 0 };
vi.mock("@/lib/uploadResume", () => ({
  listResumable: async () => {
    resumable.listed++;
    return [{ fp: "m1:5:other-user", name: "x.mov", size: 5, pct: 10, updatedAt: 1, expiresAt: 2 }];
  },
  findUploadJob: async () => "none",
  giveUpResumable: async () => "ok",
  subscribeResumable: () => () => {},
}));

beforeEach(() => {
  vi.stubGlobal("localStorage", new MemoryStorage());
  vi.stubGlobal("sessionStorage", new MemoryStorage());
  net.answer = null;
  net.asked = [];
  store.locals = [{ jobId: "job-here", filename: "a.mp4" }];
  store.deleted = [];
  resumable.listed = 0;
});
afterEach(() => {
  vi.useRealTimers();
});

describe("with an account", () => {
  it("deletes this browser's projects and the account's (every device's), each once", async () => {
    net.answer = { status: 200, body: [{ id: "job-here" }, { id: "job-phone" }, { id: "job-shown" }] };
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects(["job-shown"])).toEqual({ kind: "done", total: 3, failed: 0, elsewhere: false });
    expect(net.asked).toEqual(["/jobs?fields=summary"]);
    expect([...store.deleted].sort()).toEqual(["job-here", "job-phone", "job-shown"]);
    // The browser's other interrupted uploads aren't swept (whose are they?).
    expect(resumable.listed).toBe(0);
  });

  it("the account's list hangs: the run's deadline gives it up, and nothing is deleted", async () => {
    vi.useFakeTimers();
    net.answer = "hang";
    const { deleteAllProjects } = await import("./deleteAll");
    const run = deleteAllProjects(["job-shown"], { deadlineMs: 15_000 });
    await vi.advanceTimersByTimeAsync(15_000);
    expect(await run).toEqual({ kind: "listFailed" });
    expect(store.deleted).toEqual([]);
  });

  it("the account's list doesn't load (an error answer, no answer): nothing is deleted", async () => {
    const { deleteAllProjects } = await import("./deleteAll");
    for (const answer of [{ status: 500 }, { status: 200, body: { detail: "?" } }, "throw"] as const) {
      net.answer = answer;
      expect(await deleteAllProjects(["job-shown"]), JSON.stringify(answer)).toEqual({ kind: "listFailed" });
    }
    expect(store.deleted).toEqual([]);
  });
});
