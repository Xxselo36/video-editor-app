// What a refusal leads to (lib/account): the plans, the closed beta's own
// words, or no dialog at all; and what the closed beta is at build time
// (lib/auth CLOSED_BETA).
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Me } from "@/lib/account";

// The stores are read outside React here (useBillingConfig).
vi.mock("react", async (importOriginal) => {
  const orig = await importOriginal<typeof import("react")>();
  const useSyncExternalStore = <T,>(_sub: unknown, get: () => T) => get();
  const useEffect = () => {};
  return { ...orig, default: { ...orig, useSyncExternalStore, useEffect }, useSyncExternalStore, useEffect };
});

async function load(env: { accounts: boolean; plans?: boolean }) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", "");
  vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", env.accounts ? "1" : "");
  vi.stubEnv("NEXT_PUBLIC_BILLING_ENABLED", env.plans ? "1" : "");
  return { auth: await import("@/lib/auth"), account: await import("@/lib/account"), sitemap: (await import("@/app/sitemap")).default };
}
afterEach(() => vi.unstubAllEnvs());

const billing = (enabled: boolean): Me => ({ auth_enabled: true, billing: { enabled, enforce: false } });

describe("CLOSED_BETA", () => {
  it("accounts on, and no plans for sale", async () => {
    expect((await load({ accounts: true })).auth.CLOSED_BETA).toBe(true);
    expect((await load({ accounts: true, plans: true })).auth.CLOSED_BETA).toBe(false);
    // Production today: the open beta's words stay.
    expect((await load({ accounts: false })).auth.CLOSED_BETA).toBe(false);
    expect((await load({ accounts: false, plans: true })).auth.CLOSED_BETA).toBe(false);
  });

  it("the sitemap lists the prices only once there are plans to buy", async () => {
    const prices = async (env: { accounts: boolean; plans?: boolean }) =>
      (await load(env)).sitemap().some((e) => e.url.endsWith("/pricing"));
    expect(await prices({ accounts: false })).toBe(false);
    expect(await prices({ accounts: true })).toBe(false);
    expect(await prices({ accounts: true, plans: true })).toBe(true);
  });
});

describe("GET /billing/config", () => {
  /** What the app keeps of an answer. */
  const kept = async (status: number, body: unknown) => {
    const { account } = await load({ accounts: true });
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status }));
    await account.loadBillingConfig();
    vi.unstubAllGlobals();
    return account.useBillingConfig();
  };

  it("while plans are sold: the sale, the notes, who sells", async () => {
    const answer = {
      enabled: true, enforce: false, test_mode: false,
      plans: [{ id: "pro", name: "Pro", minutes: 240, price: 2999, currency: "EUR" }],
      sale: { open: false, reason: "paused" },
      notes: { pay: "Bezahlen mit Karte.", countries: "…", minutes: "…" },
      operator: { name: "Vera Muster", address: "Musterstraße 1, 12345 Musterstadt", phone: "030 23125 000", hours: "Mo bis Fr 10 bis 12 Uhr", email: "hallo@example.com" },
      order_hours: 24,
    };
    expect(await kept(200, answer)).toEqual({ ...answer, testers_only: false });
  });

  it("while billing is off, or for an older backend: off, and nothing to sell", async () => {
    const off = { enabled: false, enforce: false, test_mode: false, testers_only: false, plans: [] };
    expect(await kept(200, { enabled: false, enforce: false })).toEqual(off);
    expect(await kept(404, { detail: "Not Found" })).toEqual(off);
    expect(await kept(503, {})).toBeNull();
  });
});

describe("useForSale", () => {
  /** What a visitor is told: the public answer, and GET /me once signed in
   *  (null: it hasn't come). */
  const told = async (config: { enabled: boolean; test_mode?: boolean; testers_only?: boolean }, who: "nobody knows" | "signed out" | { me: boolean | null }) => {
    const { auth, account } = await load({ accounts: true });
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "http://api");
    vi.stubGlobal("window", {});
    vi.stubGlobal("fetch", async (url: string) => {
      if (url.endsWith("/billing/config")) return new Response(JSON.stringify(config));
      const enabled = typeof who === "object" && who.me;
      return new Response(JSON.stringify({ auth_enabled: true, billing: { enabled, enforce: false, test_mode: config.test_mode } }));
    });
    const before = account.useForSale();
    await account.loadBillingConfig();
    if (who !== "nobody knows") auth.publishAuthState({ loaded: true, signedIn: who !== "signed out", userId: who === "signed out" ? null : "u1" });
    if (typeof who === "object" && who.me !== null) await account.refreshMe();
    vi.unstubAllGlobals();
    expect(before).toBeNull();
    expect(account.useBillingEnabled()).toBe(account.useForSale() === true);
    return account.useForSale();
  };

  it("once the sale has started the public answer holds for everybody", async () => {
    for (const enabled of [true, false]) {
      expect(await told({ enabled, testers_only: false }, "nobody knows")).toBe(enabled);
      expect(await told({ enabled, testers_only: false }, "signed out")).toBe(enabled);
      expect(await told({ enabled, testers_only: false }, { me: enabled })).toBe(enabled);
    }
  });

  it.each([
    ["before the start", { enabled: true, test_mode: false, testers_only: true }],
    ["with a test key", { enabled: true, test_mode: true, testers_only: true }],
    ["with a test key, from an older backend", { enabled: true, test_mode: true }],
  ])("%s to the testers only: everybody else sees no plans", async (_, config) => {
    expect(await told(config, "nobody knows")).toBeNull();
    expect(await told(config, "signed out")).toBe(false);
    expect(await told(config, { me: null })).toBeNull();
    expect(await told(config, { me: false })).toBe(false);
    expect(await told(config, { me: true })).toBe(true);
  });
});

describe("plansOffered", () => {
  it("the backend's word once it has answered, the build's until then", async () => {
    const closed = (await load({ accounts: true })).account;
    expect(closed.plansOffered(null)).toBe(false);
    expect(closed.plansOffered(billing(false))).toBe(false);
    expect(closed.plansOffered(billing(true))).toBe(true);
    const plans = (await load({ accounts: true, plans: true })).account;
    expect(plans.plansOffered(null)).toBe(true);
    expect(plans.plansOffered(billing(false))).toBe(false);
  });

  it("accounts off: as before (no minutes are counted at all)", async () => {
    const { plansOffered } = (await load({ accounts: false })).account;
    expect(plansOffered(null)).toBe(true);
  });
});

describe("paywallFrom", () => {
  it("only a 402 opens the dialog: never the closed beta's 403, nor fair use's 429", async () => {
    const { paywallFrom } = (await load({ accounts: true })).account;
    expect(paywallFrom(403, "no_access")).toBeNull();
    expect(paywallFrom(403, { code: "quota_exceeded" })).toBeNull();
    expect(paywallFrom(429, "usage_limit")).toBeNull();
    expect(paywallFrom(503, "beta_full_today")).toBeNull();
    expect(paywallFrom(402, "subscription_required")).toEqual({ code: "subscription_required" });
  });

  it("keeps the minutes and when new ones come", async () => {
    const { paywallFrom } = (await load({ accounts: true })).account;
    const detail = { code: "quota_exceeded", remaining_seconds: 240, needed_seconds: 720, resets_at: "2027-01-03T14:05:00Z" };
    expect(paywallFrom(402, detail)).toEqual({
      code: "quota_exceeded",
      remainingSeconds: 240,
      neededSeconds: 720,
      resetsAt: "2027-01-03T14:05:00Z",
    });
    // An older backend leaves the day out; odd values are no numbers.
    expect(paywallFrom(402, { code: "quota_exceeded", remaining_seconds: "4", needed_seconds: null })).toEqual({
      code: "quota_exceeded",
      remainingSeconds: null,
      neededSeconds: null,
      resetsAt: null,
    });
  });
});

describe("signing out for another account (signOutTo)", () => {
  it("goes through the sign-in code's own sign-out, and says so when there is none", async () => {
    const { auth } = await load({ accounts: true });
    await expect(auth.signOutTo("/sign-in")).rejects.toThrow("not ready");
    const out = vi.fn(async () => {});
    auth.registerSignOut(out);
    await auth.signOutTo("/sign-in?redirect_url=x");
    expect(out).toHaveBeenCalledWith("/sign-in?redirect_url=x");
    out.mockRejectedValueOnce(new Error("offline"));
    await expect(auth.signOutTo("/sign-in")).rejects.toThrow("offline");
  });
});
