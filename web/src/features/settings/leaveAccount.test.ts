// The account is deleted: what this browser keeps about it goes, another
// account's things and the browser's own settings stay, it is signed out, and
// the page that says so comes, whatever fails on the way (./leaveAccount).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryStorage } from "@/features/jobs/test-storage";
import { DELETED_PATH, GONE_KEY, isGone } from "@/lib/accountGone";
import { deletedPage, forgetGone, goneOf, markGone, readGone, signedInAfter } from "@/lib/accountGoneMark";
import { ACCOUNT_DELETED_EVENT } from "@/lib/api";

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
const unload = { asks: true };
vi.mock("@/features/upload/uploadState", () => ({
  unload,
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
const told: string[] = [];
const page = { pathname: "/app/settings" };

beforeEach(() => {
  local = new MemoryStorage();
  session = new MemoryStorage();
  vi.stubGlobal("localStorage", local);
  vi.stubGlobal("sessionStorage", session);
  told.length = 0;
  vi.stubGlobal(
    "window",
    Object.assign(new EventTarget(), { location: { get pathname() { return page.pathname; }, replace: went } }),
  );
  window.addEventListener(ACCOUNT_DELETED_EVENT, () => told.push(ACCOUNT_DELETED_EVENT));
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

/** `plan`: the dialog has said that one ends with the account. */
const leaveAccount = async ({ plan }: { plan?: boolean } = {}) => {
  const page = await import("./leaveAccount");
  if (plan !== undefined) page.planEndsToo(plan);
  return page.leaveAccount();
};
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
    unload.asks = true;
    await leaveAccount();
    expect(unload.asks).toBe(false); // (whether to leave the page, while they wind down)
    expect(uploads.cancelled).toEqual(["upl-1", "upl-starting", "upl-failed"]);
    expect(starting.signal.aborted).toBe(true);
  });

  it("a browser that stores nothing", async () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.stubGlobal("localStorage", { getItem: blocked, setItem: blocked, removeItem: blocked, key: blocked, length: 0 });
    vi.stubGlobal("sessionStorage", undefined);
    await leaveAccount({ plan: true });
    expect(auth.signOut).toHaveBeenCalledWith("/deleted?plan=1");
    expect(told).toHaveLength(1);
  });

  it("another tab was faster: signed out already, and this one forgets the same account", async () => {
    fill(local, { ...MINE, [GONE_KEY]: '{"id":"u1","plan":true}' });
    auth.userId = null;
    await leaveAccount();
    expect(keys(local)).toEqual([GONE_KEY]);
    expect(records.forgotten).toEqual(["u1"]);
    expect(auth.signOut).toHaveBeenCalledWith("/deleted?plan=1");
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

  it("a refusal tells of it before the answer to the dialog does: the plan isn't forgotten", async () => {
    (await import("./leaveAccount")).planEndsToo(true);
    await leaveAccount(); // the gate's, for a request on the side
    expect(auth.signOut).toHaveBeenCalledExactlyOnceWith("/deleted?plan=1");
    expect(readGone()).toEqual({ id: "u1", plan: true });
  });

  it("and when that answer comes, the page has said it: there is nothing to do, and no mark stays", async () => {
    await leaveAccount({ plan: true }); // the gate's; Clerk changes the page without loading it anew
    auth.userId = null;
    forgetGone(); // (/deleted, once it is there)
    await leaveAccount(); // the dialog's
    expect(auth.signOut).toHaveBeenCalledTimes(1);
    expect(isGone()).toBe(false);
  });

  it("the server said no: a deletion heard of later is another one", async () => {
    (await import("./leaveAccount")).planEndsToo(true);
    await leaveAccount({ plan: false });
    expect(auth.signOut).toHaveBeenCalledExactlyOnceWith("/deleted");
  });

  it("once, however many tell of it", async () => {
    await Promise.all([leaveAccount({ plan: true }), leaveAccount(), leaveAccount()]);
    expect(auth.signOut).toHaveBeenCalledExactlyOnceWith("/deleted?plan=1");
    // The app here is told, too: signed out isn't "please sign in" now.
    expect(told).toHaveLength(1);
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
  it("knows the page that says it: the plan's end is in its address", () => {
    expect(deletedPage()).toBe("/deleted");
    expect(deletedPage(true)).toBe("/deleted?plan=1");
    markGone({ id: "u1", plan: true });
    expect(deletedPage()).toBe("/deleted?plan=1");
  });

  it("is there until it was said; what one tab knows of it no other takes back", () => {
    expect(isGone()).toBe(false);
    markGone({ id: "u1", plan: true });
    expect(isGone()).toBe(true);
    markGone({ id: null, plan: false }); // another tab, signed out by now
    expect(readGone()).toEqual({ id: "u1", plan: true });
    forgetGone();
    expect(isGone()).toBe(false);
  });

  it("is over when another account signs in, not while the deleted one's session lives on", () => {
    markGone({ id: "u1", plan: false });
    signedInAfter("u1");
    expect(isGone()).toBe(true);
    signedInAfter("u2");
    expect(isGone()).toBe(false);
  });

  it("reads anything else as nothing", () => {
    for (const text of [null, "", "null", "{", "1", '"x"']) expect(goneOf(text)).toBeNull();
    expect(goneOf('{"id":5,"plan":"yes"}')).toEqual({ id: null, plan: false });
  });
});
