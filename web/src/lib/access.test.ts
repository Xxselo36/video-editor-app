// Who the signed-in account is to the app, from GET /me's answers as the
// phase 2 backend gives them (backend/access.py me_fields; the bodies as
// the e2e stub answered them, placeholder addresses only): the access gate
// on, in shadow and off, an older backend, a beta grant that is over, a
// /me that fails or takes its time. Only can_process: false is "none".
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeWindow, MemoryStorage } from "@/features/jobs/test-storage";
import { accessOf, exportsPerVideo, isClosedOut, isOwner, minutesOf } from "./access";
import type { Me, MeAccess } from "./account";

// The store is read outside React here (useMe).
vi.mock("react", async (importOriginal) => {
  const orig = await importOriginal<typeof import("react")>();
  const useSyncExternalStore = <T,>(_sub: unknown, get: () => T) => get();
  return { ...orig, default: { ...orig, useSyncExternalStore }, useSyncExternalStore };
});

type Gate = NonNullable<MeAccess["gate"]>;
type Minutes = NonNullable<Me["minutes"]>;

/** What GET /me says whoever is signed in (billing off). */
const base = (id: string): Me => ({
  auth_enabled: true,
  user: { id, email: `${id}@example.com`, email_verified: true },
  billing: { enabled: false, enforce: false },
  plan: null,
  subscription: null,
  minutes: null,
  admin: false,
  media_token: `${id}.20809.0`,
});

const betaMonth = { period_start: "2026-12-22T11:11:02Z", period_end: "2027-01-22T11:11:02Z" };
const planMonth = { period_start: "2026-12-01T00:00:00Z", period_end: "2027-01-01T00:00:00Z" };
const grant = {
  active: true,
  activated_at: "2026-12-22T11:11:02Z",
  until: "2027-12-22T11:11:02Z",
  minutes_per_month: 300,
};
const seconds = (limit: number, used: number) => ({ limit_seconds: limit, used_seconds: used, remaining_seconds: limit - used });
const beta86: Minutes = {
  limit: 300,
  used: 86,
  remaining: 214,
  ...seconds(18_000, 5160),
  ...betaMonth,
  unlimited: false,
  buckets: [{ kind: "beta", ...seconds(18_000, 5160), ...betaMonth }],
};
const plan300: Minutes = {
  limit: 300,
  used: 0,
  remaining: 300,
  ...seconds(18_000, 0),
  ...planMonth,
  unlimited: false,
  buckets: [{ kind: "plan", ...seconds(18_000, 0), ...planMonth }],
};

/** Uploads are counted (and minutes sent) unless the gate is off. */
const counted = (gate: Gate, minutes: Minutes) => (gate === "off" ? null : minutes);

const owner = (gate: Gate): Me => ({
  ...base("owner"),
  access: { gate, can_process: true, sources: ["owner"], owner: true, beta: null },
  admin: true,
  minutes: counted(gate, {
    limit: null,
    used: 12.5,
    remaining: null,
    limit_seconds: null,
    used_seconds: 750,
    remaining_seconds: null,
    ...planMonth,
    unlimited: true,
    buckets: [],
  }),
});
const onBeta = (gate: Gate): Me => ({
  ...base("beta"),
  access: { gate, can_process: true, sources: ["beta"], owner: false, beta: grant },
  minutes: counted(gate, beta86),
});
const onPlan = (gate: Gate): Me => ({
  ...base("plan"),
  access: { gate, can_process: true, sources: ["plan"], owner: false, beta: null },
  minutes: counted(gate, plan300),
});
const onBoth = (gate: Gate): Me => ({
  ...base("both"),
  access: { gate, can_process: true, sources: ["plan", "beta"], owner: false, beta: grant },
  minutes: counted(gate, {
    limit: 600,
    used: 86,
    remaining: 514,
    ...seconds(36_000, 5160),
    ...planMonth,
    unlimited: false,
    buckets: [...beta86.buckets!, ...plan300.buckets!],
  }),
});
const notApproved = (gate: Gate): Me => ({
  ...base("nobody"),
  access: { gate, can_process: gate !== "on", sources: [], owner: false, beta: null },
});
/** Its twelve months are over. */
const expired = (gate: Gate): Me => ({
  ...base("expired"),
  access: {
    gate,
    can_process: gate !== "on",
    sources: [],
    owner: false,
    beta: { ...grant, active: false, activated_at: "2025-11-17T11:11:02Z", until: "2026-11-17T11:11:02Z" },
  },
});
/** A backend from before phase 2, billing on. */
const older: Me = {
  auth_enabled: true,
  user: { id: "u1", email: "u1@example.com" },
  billing: { enabled: true, enforce: true },
  plan: "starter",
  minutes: { limit: 90, used: 30.5, remaining: 59.5, period_end: "2027-01-09T00:00:00Z" },
};

describe("accessOf", () => {
  it("the gate on: what grants access, and nobody else gets in", () => {
    expect(accessOf(owner("on"))).toBe("owner");
    expect(accessOf(onBeta("on"))).toBe("beta");
    expect(accessOf(onPlan("on"))).toBe("plan");
    // The beta's minutes come on top of the plan: a plan account.
    expect(accessOf(onBoth("on"))).toBe("plan");
    expect(accessOf(notApproved("on"))).toBe("none");
    expect(accessOf(expired("on"))).toBe("none");
  });

  it.each(["shadow", "off"] as const)("the gate %s: nobody is refused, so nobody is without access", (gate) => {
    expect(accessOf(owner(gate))).toBe("owner");
    expect(accessOf(onBeta(gate))).toBe("beta");
    expect(accessOf(onPlan(gate))).toBe("plan");
    expect(accessOf(onBoth(gate))).toBe("plan");
    expect(accessOf(notApproved(gate))).toBe("unknown");
    expect(accessOf(expired(gate))).toBe("unknown");
  });

  it("an older backend, one without accounts, no answer: unknown, never none", () => {
    expect(accessOf(older)).toBe("unknown");
    expect(accessOf({ auth_enabled: false })).toBe("unknown");
    expect(accessOf(null)).toBe("unknown");
    expect(accessOf(undefined)).toBe("unknown");
  });

  it("only the server's own false is a no: a part it left out, or null, isn't", () => {
    expect(accessOf({ ...base("x"), access: {} })).toBe("unknown");
    expect(accessOf({ ...base("x"), access: { gate: "on", sources: [] } })).toBe("unknown");
    const odd = { ...base("x"), access: { gate: "on", can_process: null, sources: null, beta: null } };
    expect(accessOf(odd as unknown as Me)).toBe("unknown");
  });
});

describe("isClosedOut", () => {
  it("only the server's own no, and only where no plan would open the door", () => {
    expect(isClosedOut(notApproved("on"))).toBe(true);
    expect(isClosedOut(expired("on"))).toBe(true);
    // Plans for sale: the app leads to them instead (as the server's 402).
    expect(isClosedOut({ ...notApproved("on"), billing: { enabled: true, enforce: true } })).toBe(false);
  });

  it("nobody else: approved, in shadow, the gate off, an older backend, no answer", () => {
    for (const gate of ["on", "shadow", "off"] as const) {
      for (const me of [owner(gate), onBeta(gate), onPlan(gate), onBoth(gate)]) expect(isClosedOut(me), gate).toBe(false);
    }
    for (const gate of ["shadow", "off"] as const) expect(isClosedOut(notApproved(gate)), gate).toBe(false);
    for (const me of [older, { auth_enabled: false }, null, undefined]) expect(isClosedOut(me)).toBe(false);
  });
});

describe("isOwner", () => {
  it("the account the server calls admin, whatever the gate says", () => {
    for (const gate of ["on", "shadow", "off"] as const) {
      expect(isOwner(owner(gate)), gate).toBe(true);
      for (const other of [onBeta, onPlan, onBoth, notApproved, expired]) {
        expect(isOwner(other(gate)), `${other.name} ${gate}`).toBe(false);
      }
    }
    expect(isOwner(older)).toBe(false);
    expect(isOwner({ auth_enabled: false })).toBe(false);
    expect(isOwner(null)).toBe(false);
  });
});

describe("minutesOf", () => {
  it("the beta's month: left of all, exact seconds, and when new ones come", () => {
    expect(minutesOf(onBeta("on"))).toEqual({
      left: 214,
      total: 300,
      used: 86,
      leftSeconds: 12_840,
      renewsAt: "2027-01-22T11:11:02Z",
    });
    // In shadow the uploads are counted too.
    expect(minutesOf(onBeta("shadow"))?.left).toBe(214);
  });

  it("the grant's last month: nothing renews, it ends with the grant", () => {
    const last = onBeta("on");
    last.access = { ...last.access, beta: { ...grant, until: betaMonth.period_end } };
    expect(minutesOf(last)).toMatchObject({ left: 214, renewsAt: null });
    // With a plan the period sent is the plan's, which goes on.
    const both = onBoth("on");
    both.access = { ...both.access, beta: { ...grant, until: planMonth.period_end } };
    expect(minutesOf(both)).toMatchObject({ left: 514, total: 600, renewsAt: planMonth.period_end });
  });

  it("the day the server names itself while billing is on, and how many come", () => {
    const customer = (new_minutes: Me["new_minutes"]): Me => ({ ...onBeta("on"), new_minutes });
    // A booked smaller plan: its minutes, from the next month on.
    expect(minutesOf(customer({ at: "2027-01-16T06:33:17Z", minutes: 90 }))).toEqual({
      left: 214,
      total: 300,
      used: 86,
      leftSeconds: 12_840,
      renewsAt: "2027-01-16T06:33:17Z",
      renewsTo: 90,
    });
    // Cancelled, or the month isn't paid: none come, whatever the period says.
    expect(minutesOf(customer(null))).toEqual({ left: 214, total: 300, used: 86, leftSeconds: 12_840, renewsAt: null });
  });

  it("no number of them: the owner, an account without access, the gate off, no answer", () => {
    expect(minutesOf(owner("on"))).toBeNull();
    expect(minutesOf(notApproved("on"))).toBeNull();
    expect(minutesOf(expired("on"))).toBeNull();
    expect(minutesOf(onBeta("off"))).toBeNull();
    expect(minutesOf({ auth_enabled: false })).toBeNull();
    expect(minutesOf(null)).toBeNull();
    // Without a limit there is nothing to count down, and none counts for
    // an account that is unlimited.
    expect(minutesOf({ ...base("x"), minutes: { limit: null, used: 3, remaining: null } })).toBeNull();
    expect(minutesOf({ ...base("x"), minutes: { ...beta86, unlimited: true } })).toBeNull();
  });

  it("an older backend's minutes: the seconds from the rounded minutes", () => {
    expect(minutesOf(older)).toEqual({
      left: 59.5,
      total: 90,
      used: 30.5,
      leftSeconds: 3570,
      renewsAt: "2027-01-09T00:00:00Z",
    });
  });

  it("all of them used: 0 left, not less", () => {
    const used = { ...older, minutes: { limit: 90, used: 95, remaining: -5, remaining_seconds: -300 } };
    expect(minutesOf(used)).toEqual({ left: 0, total: 90, used: 95, leftSeconds: 0, renewsAt: null });
  });
});

describe("GET /me as the app asks it", () => {
  const fetched = vi.fn<(url: string) => Promise<Response>>();
  let account: typeof import("./account");
  let access: typeof import("./access");
  const who = () => access.accessOf(account.useMe().me);

  beforeEach(async () => {
    vi.useFakeTimers();
    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", "1");
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "http://api");
    vi.stubGlobal("window", fakeWindow(new MemoryStorage()));
    vi.stubGlobal("fetch", fetched);
    fetched.mockReset();
    const auth = await import("./auth");
    account = await import("./account");
    access = await import("./access");
    auth.registerTokenGetter(async () => "u1");
    auth.publishAuthState({ loaded: true, signedIn: true, userId: "u1" });
  });
  afterEach(() => {
    account.clearMe(); // (its retry timer)
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("slow, then failing: unknown until the server has said no itself", async () => {
    expect(who()).toBe("unknown");
    let answer!: (r: Response) => void;
    fetched.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    const asked = account.refreshMe();
    await vi.advanceTimersByTimeAsync(20_000);
    expect(account.useMe().status).toBe("loading");
    expect(who()).toBe("unknown");

    answer(new Response("{}", { status: 503 }));
    await asked;
    expect(account.useMe().status).toBe("error");
    expect(who()).toBe("unknown");

    // It asks again by itself: no network, then the answer.
    fetched.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await vi.advanceTimersByTimeAsync(5000);
    expect(fetched).toHaveBeenCalledTimes(2);
    expect(who()).toBe("unknown");
    fetched.mockResolvedValueOnce(Response.json(notApproved("on")));
    await vi.advanceTimersByTimeAsync(10_000);
    expect(account.useMe().status).toBe("ready");
    expect(who()).toBe("none");
  });

  it("a later one that fails keeps what the server said last", async () => {
    fetched.mockResolvedValueOnce(Response.json(onBeta("on")));
    await account.refreshMe();
    fetched.mockResolvedValueOnce(new Response("{}", { status: 500 }));
    await account.refreshMe();
    expect(account.useMe().status).toBe("error");
    expect(who()).toBe("beta");
    expect(access.minutesOf(account.useMe().me)?.left).toBe(214);
  });

  it("the server couldn't read the address yet: unknown, and asked again by itself", async () => {
    // (Clerk not answering, a wrong key: backend/access.py identity_unknown.)
    const no = notApproved("on");
    fetched.mockResolvedValueOnce(Response.json({ ...no, access: { ...no.access, identity_unknown: true } }));
    await account.refreshMe();
    expect(who()).toBe("unknown");
    expect(access.isClosedOut(account.useMe().me)).toBe(false);
    fetched.mockResolvedValueOnce(Response.json(onBeta("on")));
    // (The server asks Clerk again after a minute.)
    await vi.advanceTimersByTimeAsync(60_000);
    expect(fetched).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(fetched).toHaveBeenCalledTimes(2);
    expect(who()).toBe("beta");
    // Known: not asked again.
    await vi.advanceTimersByTimeAsync(120_000);
    expect(fetched).toHaveBeenCalledTimes(2);
  });

  it("a backend without accounts (404): unknown", async () => {
    fetched.mockResolvedValueOnce(new Response("{}", { status: 404 }));
    await account.refreshMe();
    expect(account.useMe()).toEqual({ status: "ready", me: { auth_enabled: false } });
    expect(who()).toBe("unknown");
  });
});

describe("exportsPerVideo: how often each of the account's videos can be exported", () => {
  const three = { exports_per_video: 3 };
  const me = (access: Partial<MeAccess>, billing = false): Me => ({
    ...base("u1"),
    billing: { enabled: billing, enforce: billing },
    access: { gate: "on", can_process: true, sources: ["beta"], owner: false, ...access },
  });

  it("the server's number, where uploads are counted", () => {
    expect(exportsPerVideo(me({}), three)).toBe(3);
    expect(exportsPerVideo(me({ gate: "shadow" }), three)).toBe(3);
    expect(exportsPerVideo(me({ gate: "off" }, true), three)).toBe(3);
  });

  it("none for the owner, with nothing counted, with the limit off, or while it isn't known", () => {
    expect(exportsPerVideo(me({ owner: true, sources: ["owner"] }), three)).toBeNull();
    expect(exportsPerVideo(me({ identity_unknown: true }), three)).toBeNull();
    expect(exportsPerVideo(me({ gate: "off" }), three)).toBeNull();
    expect(exportsPerVideo(me({}), { exports_per_video: null })).toBeNull();
    expect(exportsPerVideo(me({}), {})).toBeNull();
    expect(exportsPerVideo(base("u1"), three)).toBeNull();
    expect(exportsPerVideo(null, three)).toBeNull();
  });
});
