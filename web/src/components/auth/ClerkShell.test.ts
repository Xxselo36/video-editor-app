// What ClerkShell tells the app of Clerk's sessions: who is signed in, and
// that nobody is; but nothing of somebody else, for then the page loads anew
// (./onePerson). Its bridge runs without a page here: after each render the
// effects, in their order, whose dependencies have changed.
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Effect = { run: () => unknown; deps: readonly unknown[] };
const react = vi.hoisted(() => ({ effects: [] as Effect[], before: [] as Effect[], refs: [] as { current: unknown }[], ref: 0 }));
vi.mock("react", async (orig) => ({
  ...(await orig<typeof import("react")>()),
  useState: (now: unknown) => [now, () => {}],
  useMemo: (make: () => unknown) => make(),
  useRef: (current: unknown) => (react.refs[react.ref++] ??= { current }),
  useEffect: (run: () => unknown, deps: readonly unknown[]) => void react.effects.push({ run, deps }),
}));
function render(component: () => unknown) {
  react.before = react.effects;
  react.effects = [];
  react.ref = 0;
  component();
  react.effects.forEach(({ run, deps }, i) => {
    if (deps.some((d, k) => d !== react.before[i]?.deps[k]) || !react.before[i]) run();
  });
}

/** Clerk, as its hooks say it. */
const clerk = vi.hoisted(() => ({ isLoaded: false, isSignedIn: undefined as boolean | undefined, userId: undefined as string | null | undefined }));
const getToken = async () => `the token of ${clerk.userId}`;
const client = { signOut: vi.fn(), openSignIn: vi.fn() };
vi.mock("@clerk/nextjs", () => ({
  ClerkProvider: "clerk",
  ClerkFailed: "failed",
  useAuth: () => ({ ...clerk, getToken }),
  useUser: () => ({ user: clerk.userId ? { id: clerk.userId, primaryEmailAddress: { emailAddress: `${clerk.userId}@example.com` } } : null }),
  useClerk: () => client,
}));
vi.mock("./clerkWords", () => ({ clerkWords: () => ({}) }));
vi.mock("@/i18n", () => ({ useLang: () => "en", useT: () => (key: string) => key }));
const account = vi.hoisted(() => ({ adoptLegacyLocalData: vi.fn(), clearMe: vi.fn(), refreshMe: vi.fn() }));
vi.mock("@/lib/account", () => account);

/** The page loads anew. */
const load = vi.fn();
const ME = { loaded: true, signedIn: true, userId: "first", email: "first@example.com" };
const NOBODY = { loaded: true, signedIn: false, userId: null, email: null };

/** The shell in a page of its own. `become`: what Clerk says next, and what
 *  the app knows then. */
async function shell() {
  const { default: ClerkShell } = await import("./ClerkShell");
  const auth = await import("@/lib/auth");
  const shown = ClerkShell({ children: null }) as ReactElement<{ children: ReactElement[] }>;
  const Bridge = shown.props.children[0].type as () => null;
  react.effects = [];
  const become = (now: Partial<typeof clerk>) => {
    Object.assign(clerk, now);
    render(Bridge);
    const { loaded, signedIn, userId, email } = auth.getAuthState();
    return { loaded, signedIn, userId, email };
  };
  return { become, auth };
}
const signedIn = (userId: string) => ({ isLoaded: true, isSignedIn: true, userId });
const signedOut = { isLoaded: true, isSignedIn: false, userId: null };
/** Between two sessions, until the next page is there. */
const between = { isLoaded: false, isSignedIn: undefined, userId: undefined };

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  react.refs = [];
  Object.assign(clerk, between);
  vi.stubEnv("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY", "pk_test_ZXhhbXBsZS5jb20k");
  vi.stubGlobal("window", Object.assign(new EventTarget(), { location: { replace: load, href: "https://app.test/app" } }));
  vi.stubGlobal("document", Object.assign(new EventTarget(), { visibilityState: "visible" }));
  vi.stubGlobal("setInterval", vi.fn());
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("ClerkShell", () => {
  it("whoever signs out and in again stays in the page", async () => {
    const { become, auth } = await shell();
    expect(become(between).loaded).toBe(false);
    expect(become(signedIn("first"))).toEqual(ME);
    become(between);
    expect(become(signedOut)).toEqual(NOBODY);
    expect(account.clearMe).toHaveBeenCalled();
    become(between);
    expect(become(signedIn("first"))).toEqual(ME);
    expect(await auth.getAuthToken()).toBe("the token of first");
    expect(load).not.toHaveBeenCalled();
  });

  it("somebody else signs in after them: the page loads anew, and nothing here hears of it", async () => {
    const { become, auth } = await shell();
    become(signedIn("first"));
    become(signedOut);
    become(between);
    vi.clearAllMocks();
    expect(become(signedIn("next"))).toEqual({ ...NOBODY, loaded: false });
    expect(load).toHaveBeenCalledTimes(1);
    expect(account.refreshMe).not.toHaveBeenCalled();
    expect(account.adoptLegacyLocalData).not.toHaveBeenCalled();
    expect(auth.getAuthState().signedIn).toBe(false);
  });

  it("the account is switched without signing out: the same", async () => {
    const { become, auth } = await shell();
    become(signedIn("first"));
    vi.clearAllMocks();
    expect(become(signedIn("next"))).toEqual(ME);
    expect(load).toHaveBeenCalledTimes(1);
    expect(account.refreshMe).not.toHaveBeenCalled();
    expect(await auth.getAuthToken()).toBeNull();
  });
});
