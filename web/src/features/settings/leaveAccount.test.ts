// The account is deleted: what this browser keeps about it goes, another
// account's things and the browser's own settings stay, it is signed out, and
// the page that says so comes, whatever fails on the way (./leaveAccount).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryStorage } from "@/features/jobs/test-storage";
import { DELETED_PATH, GONE_KEY, farewell, forgetGone, goneOf, markGone, readGone } from "@/lib/accountGone";

const auth = { userId: "u1" as string | null, signOut: vi.fn<(to: string) => Promise<void>>(async () => {}) };
vi.mock("@/lib/auth", () => ({
  AUTH_ENABLED: true,
  getAuthState: () => ({ signedIn: auth.userId !== null, userId: auth.userId }),
  storageScope: () => `:${auth.userId}`,
  signOutTo: (to: string) => auth.signOut(to),
}));
const store = { ids: [] as string[], forgotten: [] as string[] };
vi.mock("@/features/jobs/jobsStore", () => ({
  knownJobIds: () => store.ids,
  forgetJobs: (ids: string[]) => {
    store.forgotten = ids;
    // (As the real one: it writes its lists.)
    localStorage.setItem("cleocuts.jobs.v2:u1", "[]");
    localStorage.setItem("cleocuts.jobs.v2.deleted:u1", JSON.stringify(ids));
  },
}));
const records = { forgotten: [] as string[], hangs: false };
vi.mock("@/lib/uploadResume", () => ({
  forgetUploadsOf: async (userId: string) => {
    if (records.hangs) await new Promise(() => {});
    records.forgotten.push(userId);
  },
}));
const uploads = { controllers: new Map<string, AbortController>(), retries: new Map<string, unknown>(), cancelled: [] as string[] };
vi.mock("@/features/upload/uploadState", () => ({
  get controllers() {
    return uploads.controllers;
  },
  get retries() {
    return uploads.retries;
  },
}));
vi.mock("@/features/upload/uploadControls", () => ({
  cancelUpload: async (id: string) => {
    uploads.cancelled.push(id);
    return id !== "upl-starting";
  },
}));

let local: MemoryStorage;
let session: MemoryStorage;
const went = vi.fn();
const page = { pathname: "/app/settings" };

beforeEach(() => {
  local = new MemoryStorage();
  session = new MemoryStorage();
  vi.stubGlobal("localStorage", local);
  vi.stubGlobal("sessionStorage", session);
  vi.stubGlobal("window", { location: { get pathname() { return page.pathname; }, replace: went } });
  page.pathname = "/app/settings";
  went.mockClear();
  auth.userId = "u1";
  auth.signOut = vi.fn(async () => {
    page.pathname = DELETED_PATH;
  });
  store.ids = ["job-a", "job-elsewhere", "upl-1"];
  store.forgotten = [];
  records.forgotten = [];
  records.hangs = false;
  uploads.controllers.clear();
  uploads.retries.clear();
  uploads.cancelled = [];
  forgetGone();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const leaveAccount = async (opts?: { plan?: boolean }) => (await import("./leaveAccount")).leaveAccount(opts);
const keys = (s: MemoryStorage) => Array.from({ length: s.length }, (_, i) => s.key(i)!).sort();

/** What the app keeps of a person here (their lists, what the editor kept,
 *  the last choices), and of the browser itself. */
const MINE: Record<string, string> = {
  "cleocuts.jobs.v2:u1": '[{"jobId":"job-a"}]',
  "cleocuts.jobs.v2.migrated:u1": "1",
  "cleocuts.jobs.claimed:u1": '["job-a"]',
  "cleo-library-v1:u1": '[{"jobId":"job-a"}]',
  "cleocuts.activeJobs.v1:u1": "[]",
  "cleocuts.editor.unsaved.v1.job-a": "{}",
  "cleocuts.editor.unsavedDoc.v1.job-elsewhere": "{}",
  "cleocuts.editor.title.job-a": "Urlaub",
  "cleocuts.prefs.v1": "{}",
  "cleocuts.captionDefault.pending.v1": '{"job-a":{"presetId":"clean"}}',
};
const BROWSERS: Record<string, string> = {
  "cleocuts.lang": "de",
  "cleocuts.editor.tourDone.v1": "1",
  "cleocuts.config.v1": "{}",
  "cleocuts.editor.version.v1": "v2",
};
const fill = (s: MemoryStorage, all: Record<string, string>) => Object.entries(all).forEach(([k, v]) => s.setItem(k, v));

describe("what this browser keeps about the account", () => {
  it("goes, with the marks of this tab; the browser's own settings stay", async () => {
    fill(local, { ...MINE, ...BROWSERS, "cleocuts.editor.unsaved.v1.job-nobody-knows": "{}" });
    fill(session, { "cleocuts.exporting.job-a": "1", "cleocuts.refine.v1": "job-a", "other.app": "x" });
    await leaveAccount();
    expect(keys(local)).toEqual([...Object.keys(BROWSERS), GONE_KEY].sort());
    expect(keys(session)).toEqual(["other.app"]);
    expect(store.forgotten).toEqual(["job-a", "job-elsewhere", "upl-1"]);
    expect(records.forgotten).toEqual(["u1"]);
  });

  it("where another account has lists, only what is known to be this one's", async () => {
    const theirs = {
      "cleocuts.jobs.v2:u2": '[{"jobId":"job-b"}]',
      "cleocuts.editor.unsaved.v1.job-b": "{}",
      "cleocuts.editor.unsaved.v1.job-nobody-knows": "{}",
    };
    fill(local, { ...MINE, ...theirs, "cleocuts.captionDefault.pending.v1": '{"job-a":1,"job-b":2}' });
    await leaveAccount();
    expect(keys(local)).toEqual([...Object.keys(theirs), "cleocuts.captionDefault.pending.v1", GONE_KEY].sort());
    expect(local.getItem("cleocuts.captionDefault.pending.v1")).toBe('{"job-b":2}');
  });

  it("one account's id at the end of another's isn't it", async () => {
    auth.userId = "1";
    fill(local, { "cleocuts.jobs.v2:u1": "[]", "cleocuts.jobs.v2:1": "[]" });
    await leaveAccount();
    expect(keys(local)).toContain("cleocuts.jobs.v2:u1");
    expect(keys(local)).not.toContain("cleocuts.jobs.v2:1");
  });

  it("stops this page's uploads, also one whose project is just being made", async () => {
    const [running, starting] = [new AbortController(), new AbortController()];
    uploads.controllers.set("upl-1", running).set("upl-starting", starting);
    uploads.retries.set("upl-failed", {});
    await leaveAccount();
    expect(uploads.cancelled).toEqual(["upl-1", "upl-starting", "upl-failed"]);
    expect(starting.signal.aborted).toBe(true);
  });

  it("a browser that stores nothing", async () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.stubGlobal("localStorage", { getItem: blocked, setItem: blocked, removeItem: blocked, key: blocked, length: 0 });
    vi.stubGlobal("sessionStorage", undefined);
    await leaveAccount();
    expect(auth.signOut).toHaveBeenCalledWith(DELETED_PATH);
  });
});

describe("signed out, and told", () => {
  it("goes to the page that says so, with the plan that ended", async () => {
    await leaveAccount({ plan: true });
    expect(auth.signOut).toHaveBeenCalledExactlyOnceWith("/deleted?plan=1");
    expect(went).not.toHaveBeenCalled(); // (Clerk went there.)
    expect(goneOf(local.getItem(GONE_KEY))).toEqual({ id: "u1", plan: true });
  });

  it("goes there itself when Clerk can't sign out any more", async () => {
    auth.signOut = vi.fn(async () => {
      throw new Error("the session is gone");
    });
    await leaveAccount();
    expect(went).toHaveBeenCalledExactlyOnceWith("/deleted");
  });

  it("and when nothing answers at all", async () => {
    vi.useFakeTimers();
    records.hangs = true;
    auth.signOut = vi.fn(() => new Promise<void>(() => {}));
    const leaving = leaveAccount({ plan: true });
    await vi.advanceTimersByTimeAsync(8_000);
    await leaving;
    expect(went).toHaveBeenCalledExactlyOnceWith("/deleted?plan=1");
  });

  it("once, however many tell of it; who knows of the plan is heard", async () => {
    await Promise.all([leaveAccount(), leaveAccount({ plan: true }), leaveAccount()]);
    expect(auth.signOut).toHaveBeenCalledExactlyOnceWith("/deleted?plan=1");
    // Another account, later, in the same page.
    page.pathname = "/app/settings";
    auth.userId = "u2";
    forgetGone();
    await leaveAccount();
    expect(auth.signOut).toHaveBeenCalledTimes(2);
    expect(readGone()).toEqual({ id: "u2", plan: false });
  });
});

describe("the mark", () => {
  it("is there until it was said, for this tab and for others", () => {
    expect(farewell()).toBeNull();
    markGone({ id: "u1", plan: false });
    expect(farewell()).toBe("/deleted");
    forgetGone();
    expect(farewell()).toBeNull();
    // From another tab, or an earlier page of this one.
    local.setItem(GONE_KEY, '{"id":"u1","plan":true}');
    expect(farewell()).toBe("/deleted?plan=1");
  });

  it("reads anything else as nothing", () => {
    for (const text of [null, "", "null", "{", "1", '"x"']) expect(goneOf(text)).toBeNull();
    expect(goneOf('{"id":5,"plan":"yes"}')).toEqual({ id: null, plan: false });
  });
});
