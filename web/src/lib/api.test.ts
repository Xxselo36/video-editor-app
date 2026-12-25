// A 401 from the backend: signed out (the app asks to sign in), or the
// account was deleted (the app says so and signs out). Whoever asked reads
// the answer all the same. A read that came too soon waits for its turn. And
// the addresses the browser loads by itself: the token each one carries.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadHref } from "@/features/project/done/useShareFile";
import {
  ACCOUNT_DELETED_EVENT,
  AUTH_REQUIRED_EVENT,
  apiError,
  apiFetch,
  fileUrl,
  mediaUrl,
  setMediaAccess,
  TURN_MAX_MS,
} from "./api";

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

describe("a request that came too soon (429, Retry-After)", () => {
  /** When each request went out (s), on a server that goes again `free` s from now. */
  const server = (free: number, wait = (left: number) => String(Math.ceil(left))) => {
    const start = Date.now();
    const asked: number[] = [];
    vi.stubGlobal("fetch", async (_url: string, init?: RequestInit) => {
      init?.signal?.throwIfAborted();
      const at = (Date.now() - start) / 1000;
      asked.push(at);
      if (at >= free) return new Response("[1]");
      return new Response(JSON.stringify({ code: "too_many_requests" }), { status: 429, headers: { "Retry-After": wait(free - at) } });
    });
    return asked;
  };

  it("a read waits for its turn and is asked again: whoever asked gets the answer, and hears nothing else", async () => {
    const asked = server(7.5);
    const got = apiFetch("/jobs/j1");
    await vi.advanceTimersByTimeAsync(7_900);
    expect(asked).toEqual([0]);
    await vi.advanceTimersByTimeAsync(100);
    expect(await (await got).json()).toEqual([1]);
    expect(asked).toEqual([0, 8]);
  });

  it("as often as it takes, but not for longer than a minute: the refusal then", async () => {
    let asked = server(50, () => "10");
    let got = apiFetch("/jobs/j1/doc");
    await vi.advanceTimersByTimeAsync(TURN_MAX_MS);
    expect((await got).status).toBe(200);
    expect(asked).toEqual([0, 10, 20, 30, 40, 50]);
    asked = server(Infinity, () => "25");
    got = apiFetch("/jobs/j1/doc");
    await vi.advanceTimersByTimeAsync(TURN_MAX_MS);
    expect((await apiError(await got)).status).toBe(429);
    expect(asked).toEqual([0, 25, 50]);
  });

  it("a wait that long, or none named: the refusal at once", async () => {
    for (const wait of ["3600", ""]) {
      const asked = server(Infinity, () => wait);
      expect((await apiFetch("/billing/orders")).status).toBe(429);
      expect(asked).toEqual([0]);
    }
  });

  it("whoever stops waiting isn't waited for", async () => {
    const asked = server(30);
    const stop = new AbortController();
    const got = apiFetch("/jobs/j1", { signal: stop.signal }).catch((e: Error) => e.name);
    await vi.advanceTimersByTimeAsync(20_000);
    stop.abort();
    expect(await got).toBe("AbortError");
    expect(asked).toEqual([0]);
  });

  it("so does what deletes something", async () => {
    const asked = server(3);
    const got = apiFetch("/jobs/j1", { method: "DELETE" });
    await vi.advanceTimersByTimeAsync(3_000);
    expect((await got).status).toBe(200);
    expect(asked).toEqual([0, 3]);
  });

  it("what is saved or started is its sender's to send again", async () => {
    const asked = server(2);
    for (const method of ["POST", "PATCH", "PUT"]) expect((await apiFetch("/jobs/j1", { method })).status).toBe(429);
    expect(asked).toEqual([0, 0, 0]);
  });
});

describe("the token in an address", () => {
  const DAY = 20_811;
  const account = `user_a.${DAY}.account`;
  const token = (url: string) => new URL(url).searchParams.get("t");
  beforeEach(() => setMediaAccess(account, true));

  it("the finished video and a file to take away have their project's own, the editor's media the account's", () => {
    const own = `user_a.${DAY}.project`;
    expect(token(fileUrl("j1", "watch", own, { v: 2 }))).toBe(own);
    expect(token(downloadHref({ id: "j1", renders_ok: 2, download_token: own }, "primary"))).toBe(own);
    expect(token(downloadHref({ id: "j1", download_token: own }, "hook_1"))).toBe(own);
    expect(token(fileUrl("j1", "captions.srt", own))).toBe(own);
    for (const route of ["proxy-video", "preview-video", "thumbnail"] as const) expect(token(mediaUrl("j1", route))).toBe(account);
  });

  it("the server takes one on its day and the next: after that, and without one, the account's stands in", () => {
    const yesterdays = `user_a.${DAY - 1}.project`;
    expect(token(fileUrl("j1", "download", yesterdays))).toBe(yesterdays);
    expect(token(fileUrl("j1", "download", `user_a.${DAY - 2}.project`))).toBe(account);
    expect(token(fileUrl("j1", "download", undefined))).toBe(account);
  });
});
