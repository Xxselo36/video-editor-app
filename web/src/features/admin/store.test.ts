import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { liveIn } from "@/lib/__tests__/zone";
import type { ApiInit } from "@/lib/api";
import { approve, removeFromBeta } from "./api";
import { blockOf, createAdminStore, holdOverview, overviewOf, partOf, USERS_FIRST } from "./store";
import type { Case, Cases, Overview } from "./types";

type Reply = { status?: number; body?: unknown };
const calls: { path: string; init?: ApiInit }[] = [];
let reply: (path: string) => Reply;
const refreshMe = vi.fn();

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  apiFetch: async (path: string, init?: ApiInit) => {
    calls.push({ path, init });
    const { status = 200, body } = reply(path);
    return { ok: status >= 200 && status < 300, status, json: async () => structuredClone(body) };
  },
}));
vi.mock("@/lib/account", () => ({ refreshMe: () => refreshMe() }));

const AT = "2026-12-22T13:32:00Z";
const LATER = "2026-12-22T13:33:00Z";
const overview = (over: Partial<Overview> = {}): Overview => ({
  as_of: AT,
  switches: { auth: "clerk", access_gate: "on", cost_guard: "on", billing: "off" },
  identity: null,
  costs: null,
  guard: null,
  access: null,
  jobs: null,
  beta: { active: 1, pending: 0 },
  users: { total: 3, with_access: 2 },
  revenue: { enabled: false },
  warnings: [],
  unavailable: [],
  ...over,
});
const ANSWERS: Record<string, unknown> = {
  "/admin/overview": overview(),
  "/admin/beta": { as_of: AT, emails: [], counts: { active: 0, pending: 0, expired: 0, removed: 0 } },
  "view=running": { as_of: AT, jobs: [], total: 0, counts: { analysis: 0, render: 0, waiting: 0 } },
  "view=failed": { as_of: AT, groups_24h: [], counts: {} },
  "/admin/users": { as_of: AT, users: [], total: 0, counts: {} },
};
const answer = (path: string): Reply => ({ body: Object.entries(ANSWERS).find(([k]) => path.includes(k))?.[1] });

liveIn("Europe/Berlin");
beforeEach(() => {
  calls.length = 0;
  reply = answer;
  refreshMe.mockClear();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("the parts of the dashboard", () => {
  it("ask on their own: one that fails leaves the others", async () => {
    reply = (path) => (path.includes("view=failed") ? { status: 500, body: { detail: "server_error" } } : answer(path));
    const store = createAdminStore();
    expect(await store.refresh()).toBe(false);
    expect(partOf(store.failures.get())).toEqual({ data: null, at: 0, failed: true });
    expect(partOf(store.running.get())).toMatchObject({ at: Date.parse(AT), failed: false });
    expect(overviewOf(store.overview.get())).toMatchObject({ at: Date.parse(AT), failed: false });
    reply = answer;
    await store.failures.load();
    expect(partOf(store.failures.get())).toMatchObject({ at: Date.parse(AT), failed: false });
    expect(await store.refresh()).toBe(true);
  });

  it("ask for a few users first, and for today as it is here", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: Date.parse("2027-03-28T10:00:00Z") });
    const store = createAdminStore();
    await store.refresh();
    const paths = calls.map((c) => c.path);
    expect(paths).toHaveLength(5);
    // By the zone's name: that night the clocks had changed, so today didn't
    // begin where the offset of now says. (It goes along for a server that
    // doesn't know the name.)
    const tz = "tz=Europe%2FBerlin&tz_offset_min=120";
    expect(paths).toContain(`/admin/users?access=all&limit=${USERS_FIRST}&${tz}`);
    expect(paths).toContain(`/admin/overview?${tz}`);
  });

  it("count an answer of another shape as none", async () => {
    for (const body of [null, [], "no", { as_of: AT }, { as_of: "soon", emails: [] }]) {
      reply = (path) => (path === "/admin/beta" ? { body } : answer(path));
      const store = createAdminStore();
      await store.beta.load();
      expect(partOf(store.beta.get()), JSON.stringify(body)).toEqual({ data: null, at: 0, failed: true });
    }
  });

  it("ask who is there again when the server knows no such page any more", async () => {
    reply = () => ({ status: 404 });
    const store = createAdminStore();
    await store.beta.load();
    expect(refreshMe).toHaveBeenCalledTimes(1);
    reply = () => ({ status: 503 });
    await store.beta.load();
    expect(refreshMe).toHaveBeenCalledTimes(1);
  });
});

describe("the contracts, while billing is on", () => {
  const LIST: Omit<Cases, "as_of"> = {
    cases: [{ id: "d_1", needs: "late", via: "account" }, { id: "d_2", needs: "no_contract", via: "web" }] as Case[],
    open: 1,
    strangers: 1,
  };
  const withList = (path: string): Reply => (path.startsWith("/admin/contracts") ? { body: LIST } : answer(path));
  const asked = () => calls.filter((c) => c.path.startsWith("/admin/contracts")).map((c) => c.path);
  beforeEach(() => {
    reply = withList;
  });

  it("are asked with everything else, and never while it is off", async () => {
    await createAdminStore(true).refresh();
    expect(asked()).toEqual(["/admin/contracts?view=open"]);
    calls.length = 0;
    await createAdminStore().refresh();
    expect(asked()).toEqual([]);
  });

  it("a case that is dealt with stays to be read, for half a minute at least", async () => {
    vi.useFakeTimers();
    const store = createAdminStore(true);
    await store.refresh();
    store.caseDone(LIST.cases[0]);
    expect(store.contracts.get().data).toMatchObject({ open: 0, strangers: 1, cases: [{ id: "d_1" }, { id: "d_2" }] });
    // The minute's own reload leaves it alone, the owner's doesn't.
    calls.length = 0;
    await store.refresh(true);
    expect(asked()).toEqual([]);
    await store.refresh();
    expect(asked()).toHaveLength(1);
    vi.advanceTimersByTime(30_000);
    await store.refresh(true);
    expect(asked()).toHaveLength(2);
    vi.useRealTimers();
  });

  it("one that fits nobody is off the list at once", async () => {
    const store = createAdminStore(true);
    await store.refresh();
    store.caseDone(LIST.cases[1]);
    expect(store.contracts.get().data).toMatchObject({ open: 1, strangers: 0, cases: [{ id: "d_1" }] });
  });

  it("look for somebody by what the owner typed: in the body, for it is an address, and every minute anew", async () => {
    const store = createAdminStore();
    const here = `tz=${encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone)}&tz_offset_min=${-new Date().getTimezoneOffset() || 0}`;
    const asked = () => calls.splice(0).map(({ path, init }) => [init?.method ?? "GET", path, init?.body && JSON.parse(init.body as string)]);
    await store.users.ask({ filter: "all", limit: USERS_FIRST, q: "lena@example.com" });
    const looked = ["POST", `/admin/users/search?access=all&limit=${USERS_FIRST}&${here}`, { q: "lena@example.com" }];
    expect(asked()).toEqual([looked]);
    await store.users.load();
    expect(asked()).toEqual([looked]);
    await store.users.ask({ filter: "all", limit: USERS_FIRST });
    expect(asked()).toEqual([["GET", `/admin/users?access=all&limit=${USERS_FIRST}&${here}`, undefined]]);
  });

  it("an account that was deleted is gone from the users, and its address from the beta list", async () => {
    const store = createAdminStore(true);
    ANSWERS["/admin/users"] = { as_of: AT, users: [{ id: "user_1" }, { id: "user_2" }], total: 2, counts: {} };
    await store.refresh();
    calls.length = 0;
    const answered = store.users.hold(); // the question is still open at its row
    store.accountGone("user_1");
    expect(store.users.get().data?.users).toEqual([{ id: "user_2" }]);
    expect(calls.map((c) => c.path.split("?")[0]).sort()).toEqual(["/admin/beta", "/admin/overview", "/admin/users"]);
    answered();
    ANSWERS["/admin/users"] = { as_of: AT, users: [], total: 0, counts: {} };
  });
});

describe("a block the newest overview doesn't have", () => {
  it("keeps its last value and the time that is from", async () => {
    const store = createAdminStore();
    await store.overview.load();
    reply = () => ({ body: overview({ as_of: LATER, beta: null, users: { total: 4, with_access: 2 }, unavailable: ["beta"] }) });
    await store.overview.load();
    const s = store.overview.get();
    expect(blockOf(s, "beta")).toEqual({ data: { active: 1, pending: 0 }, at: Date.parse(AT), failed: true });
    expect(blockOf(s, "users")).toEqual({ data: { total: 4, with_access: 2 }, at: Date.parse(LATER), failed: false });
    // Never there: nothing to show, and it failed.
    expect(blockOf(s, "costs")).toEqual({ data: null, at: 0, failed: true });
    expect(overviewOf(s)).toMatchObject({ failed: false, at: Date.parse(LATER) });
  });

  it("is back with the next one that has it", () => {
    const first = holdOverview(overview(), null);
    const second = holdOverview(overview({ as_of: LATER, beta: null }), first);
    const third = holdOverview(overview({ as_of: LATER, beta: { active: 2, pending: 1 } }), second);
    expect(second.blocks.beta?.value).toEqual({ active: 1, pending: 0 });
    expect(third.blocks.beta).toEqual({ value: { active: 2, pending: 1 }, at: Date.parse(LATER) });
    expect(first.blocks.beta?.at).toBe(Date.parse(AT));
  });

  it("isn't missing while the first overview is on its way", () => {
    const store = createAdminStore();
    expect(blockOf(store.overview.get(), "costs")).toEqual({ data: null, at: 0, failed: false });
  });
});

describe("an address", () => {
  it("goes in the body only, never in a URL", async () => {
    reply = () => ({ body: { results: [{ index: 0, result: "added" }, { index: 1, result: "already" }] } });
    await approve(["lena@example.com", "tom@example.com"]);
    await removeFromBeta("lena@example.com");
    expect(calls.map((c) => c.path)).toEqual(["/admin/beta", "/admin/beta/remove"]);
    expect(calls.map((c) => JSON.parse(c.init?.body as string))).toEqual([
      { emails: ["lena@example.com", "tom@example.com"] },
      { emails: ["lena@example.com"] },
    ]);
  });

  it("gets its own result, by its place", async () => {
    reply = () => ({ body: { results: [{ index: 2, result: "invalid" }, { index: 0, result: "added" }, { index: 1, result: "reactivated" }] } });
    expect(await approve(["a@example.com", "b@example.com", "c@example.com", "d@example.com"])).toEqual(["added", "reactivated", "invalid", "invalid"]);
  });

  it("isn't in the error of a request that failed", async () => {
    reply = () => ({ status: 422, body: { detail: "lena@example.com" } });
    await expect(removeFromBeta("lena@example.com")).rejects.toThrow(/^admin: 422$/);
  });
});
