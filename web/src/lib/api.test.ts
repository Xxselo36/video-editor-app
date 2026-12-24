// A 401 from the backend: signed out (the app asks to sign in), or the
// account was deleted (the app says so and signs out). Whoever asked reads
// the answer all the same. And the addresses the browser loads by itself:
// the token each one carries.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadHref } from "@/features/project/done/useShareFile";
import { ACCOUNT_DELETED_EVENT, AUTH_REQUIRED_EVENT, apiError, apiFetch, fileUrl, mediaUrl, setMediaAccess } from "./api";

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

describe("the token in an address", () => {
  const DAY = 20_811;
  const account = `user_a.${DAY}.account`;
  const token = (url: string) => new URL(url).searchParams.get("t");
  beforeEach(() => setMediaAccess(account, true));

  it("a file to take away has its project's own, a player the account's", () => {
    const own = `user_a.${DAY}.project`;
    expect(token(downloadHref({ id: "j1", renders_ok: 2, download_token: own }, "primary"))).toBe(own);
    expect(token(downloadHref({ id: "j1", download_token: own }, "hook_1"))).toBe(own);
    expect(token(fileUrl("j1", "captions.srt", own))).toBe(own);
    expect(token(mediaUrl("j1", "watch", { v: 2 }))).toBe(account);
    expect(token(mediaUrl("j1", "thumbnail"))).toBe(account);
  });

  it("the server takes one on its day and the next: after that, and without one, the account's stands in", () => {
    const yesterdays = `user_a.${DAY - 1}.project`;
    expect(token(fileUrl("j1", "download", yesterdays))).toBe(yesterdays);
    expect(token(fileUrl("j1", "download", `user_a.${DAY - 2}.project`))).toBe(account);
    expect(token(fileUrl("j1", "download", undefined))).toBe(account);
  });
});
