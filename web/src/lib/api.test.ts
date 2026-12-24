// A 401 from the backend: signed out (the app asks to sign in), or the
// account was deleted (the app says so and signs out). Whoever asked reads
// the answer all the same.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ACCOUNT_DELETED_EVENT, AUTH_REQUIRED_EVENT, apiError, apiFetch } from "./api";

vi.mock("@/lib/auth", () => ({
  AUTH_ENABLED: true,
  authHeader: (token: string) => ["Authorization", `Bearer ${token}`],
  cachedAuthToken: () => "t",
  getAuthToken: async () => "t",
}));

const heard: string[] = [];
let answer: () => Response = () => new Response("{}");
let clock = Date.now();
beforeEach(() => {
  heard.length = 0;
  vi.stubGlobal("window", Object.assign(new EventTarget(), { location: { protocol: "http:", hostname: "localhost" } }));
  for (const name of [AUTH_REQUIRED_EVENT, ACCOUNT_DELETED_EVENT]) window.addEventListener(name, () => heard.push(name));
  vi.stubGlobal("fetch", async () => answer());
  vi.useFakeTimers({ now: (clock += 60_000) }); // (past the pause between two requests to sign in)
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const refused = (code: string) => () => new Response(JSON.stringify({ detail: code, code, params: {} }), { status: 401 });

it("tells a deleted account from somebody who isn't signed in", async () => {
  answer = refused("account_deleted");
  expect((await apiError(await apiFetch("/me"))).code).toBe("account_deleted");
  await vi.waitFor(() => expect(heard).toEqual([ACCOUNT_DELETED_EVENT]));
  answer = refused("auth_required");
  expect((await apiError(await apiFetch("/jobs"))).code).toBe("auth_required");
  await vi.waitFor(() => expect(heard).toEqual([ACCOUNT_DELETED_EVENT, AUTH_REQUIRED_EVENT]));
});

it("a 401 that isn't ours asks to sign in, as before", async () => {
  answer = () => new Response("<html>401</html>", { status: 401 });
  await apiFetch("/me");
  await vi.waitFor(() => expect(heard).toEqual([AUTH_REQUIRED_EVENT]));
});

it("everything else is the caller's", async () => {
  answer = () => new Response(JSON.stringify({ detail: "account_deleted" }), { status: 403 });
  await apiFetch("/me");
  answer = () => new Response("{}");
  await apiFetch("/me");
  await vi.advanceTimersByTimeAsync(50);
  expect(heard).toEqual([]);
});
