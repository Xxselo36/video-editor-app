// A page is one person's (./onePerson): it loads anew when somebody else
// signs in, once and without a question, and nothing of it goes out in their
// name; whoever signs in again keeps it.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** The page loads (location.replace). */
const load = vi.fn();

async function page() {
  const [{ isTheirPage }, { unload }, auth] = await Promise.all([import("./onePerson"), import("@/lib/unload"), import("@/lib/auth")]);
  return { isTheirPage, unload, auth };
}

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", "1"); // (accounts are on)
  vi.stubGlobal("window", { location: { href: "https://app.test/app/new?lang=de#top", replace: load } });
  load.mockReset();
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("a page is one person's", () => {
  it("whoever signs in first, and again, as often as they like", async () => {
    const { isTheirPage, unload } = await page();
    for (let i = 0; i < 3; i++) expect(isTheirPage("first")).toBe(true);
    expect(load).not.toHaveBeenCalled();
    expect(unload.asks).toBe(true); // (a running upload goes on: leaving asks)
  });

  it("somebody else: it loads anew, once, and doesn't ask whether to leave", async () => {
    const { isTheirPage, unload } = await page();
    isTheirPage("first");
    load.mockImplementation(() => expect(unload.asks).toBe(false));
    expect(isTheirPage("next")).toBe(false);
    expect(isTheirPage("next")).toBe(false);
    expect(isTheirPage("first")).toBe(false); // (it is on its way out)
    expect(load.mock.calls).toEqual([["https://app.test/app/new?lang=de"]]); // (with the "#…" it would only scroll)
  });

  it("nothing of it goes out in the new one's name", async () => {
    const { isTheirPage, auth } = await page();
    let signedIn = "first";
    auth.registerTokenGetter(async () => `${signedIn}'s`);
    isTheirPage("first");
    auth.publishAuthState({ loaded: true, signedIn: true, userId: "first" });
    expect(await auth.getAuthToken()).toBe("first's");
    signedIn = "next"; // (Clerk has switched: its token is the new one's)
    isTheirPage("next");
    expect(await auth.getAuthToken()).toBeNull();
    expect(auth.getAuthState().userId).toBe("first");
  });
});
