// What every request to our server tells about its clock (lib/serverClock),
// with accounts on and off.
import { afterEach, describe, expect, it, vi } from "vitest";

const DAY = 86_400_000;

/** The module anew, with a server whose clock is `ahead` of this device's. */
async function open({ accounts, ahead }: { accounts: boolean; ahead: number }) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", accounts ? "1" : "");
  vi.stubEnv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", "");
  vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "http://api");
  vi.stubGlobal("window", { dispatchEvent: () => true });
  const asked = vi.fn<typeof fetch>(async () => new Response("{}", { headers: { Date: new Date(Date.now() + ahead).toUTCString() } }));
  vi.stubGlobal("fetch", asked);
  const api = await import("./api");
  // (Asked before the sign-in has loaded, a request waits for its token.)
  if (accounts) (await import("./auth")).publishAuthState({ loaded: true, signedIn: false, userId: null });
  const { serverNow } = await import("./serverClock");
  return { api, asked, off: () => Math.abs(serverNow() - (Date.now() + ahead)) };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe.each([true, false])("accounts %s", (accounts) => {
  it("a fresh answer says what time it is at the server", async () => {
    const { api, off } = await open({ accounts, ahead: -DAY });
    await api.apiFetch("/jobs/status?ids=a", { cache: "no-store" });
    expect(off()).toBeLessThan(2_500);
  });

  it("one that may be a cached one doesn't put the clock back (GET /config is kept a minute)", async () => {
    const { api, off } = await open({ accounts, ahead: -DAY });
    await api.apiFetch("/config");
    expect(off()).toBeGreaterThan(DAY - 2_500);
  });

  it("the request goes out as it was", async () => {
    const { api, asked } = await open({ accounts, ahead: 0 });
    await api.apiFetch("/jobs/a", { method: "DELETE", unloading: true, keepalive: true });
    expect(asked).toHaveBeenCalledTimes(1);
    const [url, init] = asked.mock.calls[0];
    expect(url).toBe("http://api/jobs/a");
    expect(init).toMatchObject({ method: "DELETE", keepalive: true });
    expect(init).not.toHaveProperty("unloading");
  });
});

it("the open question everybody asks, what is for sale, tells it too", async () => {
  const { off } = await open({ accounts: true, ahead: -DAY });
  const { reloadBillingConfig } = await import("./account");
  await reloadBillingConfig();
  expect(off()).toBeLessThan(2_500);
});

it("who am I is never answered by a cache: a page brought back the next day knows what time it is", async () => {
  const { asked, off } = await open({ accounts: true, ahead: -DAY });
  const { publishAuthState } = await import("./auth");
  publishAuthState({ loaded: true, signedIn: true, userId: "u1" });
  const { refreshMe } = await import("./account");
  await refreshMe();
  expect(asked.mock.calls.find(([url]) => url === "http://api/me")?.[1]).toMatchObject({ cache: "no-store" });
  expect(off()).toBeLessThan(2_500);
});
