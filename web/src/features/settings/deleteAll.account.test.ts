// "Alle meine Projekte löschen" with accounts on (./deleteAll listIds): the
// account's list (GET /jobs?fields=summary, every device's projects) joins
// this browser's; when it can't be loaded, nothing is deleted.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryStorage } from "@/features/jobs/test-storage";

const net = {
  answer: null as null | { status: number; body?: unknown } | "throw",
  asked: [] as string[],
};
vi.mock("@/lib/api", () => ({
  apiFetch: async (path: string) => {
    net.asked.push(path);
    const a = net.answer;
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
vi.mock("@/lib/uploadResume", () => ({ listResumable: async () => [], discardResumable: async () => true, subscribeResumable: () => () => {} }));

beforeEach(() => {
  vi.stubGlobal("localStorage", new MemoryStorage());
  vi.stubGlobal("sessionStorage", new MemoryStorage());
  net.answer = null;
  net.asked = [];
  store.locals = [{ jobId: "job-here", filename: "a.mp4" }];
  store.deleted = [];
});

describe("with an account", () => {
  it("deletes this browser's projects and the account's (every device's), each once", async () => {
    net.answer = { status: 200, body: [{ id: "job-here" }, { id: "job-phone" }, { id: "job-shown" }] };
    const { deleteAllProjects } = await import("./deleteAll");
    expect(await deleteAllProjects(["job-shown"])).toEqual({ kind: "done", total: 3, failed: 0, elsewhere: false });
    expect(net.asked).toEqual(["/jobs?fields=summary"]);
    expect([...store.deleted].sort()).toEqual(["job-here", "job-phone", "job-shown"]);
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
