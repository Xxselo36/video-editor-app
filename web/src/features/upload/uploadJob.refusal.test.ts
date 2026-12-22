// What a refused upload leaves (accounts on): the failed card keeps the
// server's code and numbers, which lib/errors words later; only a 402 (a
// plan, minutes) opens the dialog; the closed beta's 403 and fair use's 429
// never do, nor are they tried again or sent another way; and what this
// page knew of the account was old, so GET /me is asked again.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiErrorFromText } from "@/lib/api";
import type { Paywall } from "@/lib/account";

// (Before the imports: lib/auth reads it as it loads.)
vi.hoisted(() => vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", "1"));

const refreshMe = vi.fn(async () => null);
vi.mock("@/lib/account", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/account")>()),
  refreshMe: () => refreshMe(),
  fetchServerJobs: async () => null,
}));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  authHeaders: async () => ({ "X-Test-User": "u1" }),
}));
vi.mock("@/lib/config", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/config")>()),
  getConfig: async () => ({ limits: { max_upload_bytes: 10e9, max_seconds: 1800, min_seconds: 3 } }),
}));
const uploadResumable = vi.fn();
vi.mock("@/lib/chunkedUpload", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/chunkedUpload")>()),
  resumableProgress: async () => null,
  uploadResumable: () => uploadResumable(),
}));
const recordUploadFailed = vi.fn<(id: string, failure: unknown) => void>();
vi.mock("./records", () => ({
  knownJobIds: async () => new Set(),
  liveUploads: new Set(),
  recordJobCreated: vi.fn(),
  recordUploadFailed: (id: string, failure: unknown) => recordUploadFailed(id, failure),
  removeStoppedUploads: vi.fn(),
  removeUploadRecord: vi.fn(),
  uploadProgress: vi.fn(),
}));

/** POST /jobs, answered with `reply` at once. */
let reply = { status: 200, body: "{}" };
let posts = 0;
class FakeXhr {
  status = 0;
  responseText = "";
  timeout = 0;
  upload = {};
  onload: (() => void) | null = null;
  open() {}
  setRequestHeader() {}
  send() {
    posts++;
    this.status = reply.status;
    this.responseText = reply.body;
    this.onload?.();
  }
}

const release = vi.fn(async () => {});
beforeEach(() => {
  posts = 0;
  refreshMe.mockClear();
  recordUploadFailed.mockClear();
  release.mockClear();
  uploadResumable.mockReset();
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  vi.stubGlobal("document", { visibilityState: "visible", addEventListener() {}, removeEventListener() {} });
  vi.stubGlobal("navigator", { onLine: true, userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)" });
});
afterEach(() => {
  vi.unstubAllGlobals();
});

/** An answer as the backend words it (backend/errors.py ApiProblem): the
 *  code, its numbers, and `detail` for older pages: the code, or with the
 *  minutes next to it. */
const refusal = (status: number, code: string, params: Record<string, unknown> = {}, detail: unknown = code) => ({
  status,
  body: { detail, code, params },
});

/** An upload the server refuses, as it starts or once its bytes are up. */
async function refused(at: "start" | "job", { status, body }: ReturnType<typeof refusal>) {
  if (at === "start") uploadResumable.mockRejectedValue(apiErrorFromText(status, JSON.stringify(body)));
  else {
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k1", release });
    reply = { status, body: JSON.stringify(body) };
  }
  const { uploadJob } = await import("./uploadJob");
  const { cardError } = await import("@/lib/errors");
  const seen = { paywalls: [] as Paywall[], created: [] as string[], failed: 0 };
  await uploadJob(new File([new Uint8Array(8)], "clip.mp4", { type: "video/mp4" }), () => ({}) as never, null, {
    tempId: "upl-1",
    duration: 720,
    onPaywall: (p) => seen.paywalls.push(p),
    onCreated: (id) => seen.created.push(id),
    onFailed: () => seen.failed++,
  });
  expect(seen.created).toEqual([]);
  expect(seen.failed).toBe(1);
  expect(recordUploadFailed).toHaveBeenCalledTimes(1);
  return { ...seen, card: cardError(recordUploadFailed.mock.calls[0][1]) };
}

describe.each(["start", "job"] as const)("refused at the upload's %s", (at) => {
  it("403 no_access: the closed beta's reason, no dialog; the page looks who the account is again", async () => {
    const { paywalls, card } = await refused(at, refusal(403, "no_access"));
    expect(card).toMatchObject({ errorCode: "no_access" });
    expect(paywalls).toEqual([]);
    expect(refreshMe).toHaveBeenCalledTimes(1);
    // Once, and by no other way (the old direct upload).
    expect(posts).toBe(at === "job" ? 1 : 0);
  });

  it("429 usage_limit: from when on it works again; no dialog, nothing about the account to ask", async () => {
    const params = { scope: "day", resets_at: "2026-12-22T14:40:00Z" };
    const { paywalls, card } = await refused(at, refusal(429, "usage_limit", params));
    expect(card).toMatchObject({ errorCode: "usage_limit", errorParams: params });
    expect(paywalls).toEqual([]);
    expect(refreshMe).not.toHaveBeenCalled();
    expect(posts).toBe(at === "job" ? 1 : 0);
    // The stored bytes stay: later the same video goes on from them.
    expect(release).not.toHaveBeenCalled();
  });

  it("413 for the length or the size: the server's limit, and what this browser read of the video", async () => {
    // (12 minutes, 8 bytes: `refused`. The server's limits are lower than
    // the ones this page has: a deploy in between.)
    const long = await refused(at, refusal(413, "video_too_long", { max_minutes: 10 }));
    expect(long.card).toMatchObject({ errorCode: "video_too_long", errorParams: { max_minutes: 10, length_seconds: 720 } });
    expect(long.card.error).toBe("This video is 12\u00a0min long. The limit is\u00a010. Shorten or split it.");
    recordUploadFailed.mockClear();
    const large = await refused(at, refusal(413, "file_too_large", { max_gb: 5 }));
    expect(large.card).toMatchObject({ errorCode: "file_too_large", errorParams: { max_gb: 5, size_bytes: 8 } });
    expect(large.paywalls).toEqual([]);
  });

  it("402 quota_exceeded: the dialog, and the card keeps its numbers", async () => {
    const params = { remaining_seconds: 240, needed_seconds: 720, resets_at: "2027-01-03T14:05:00Z" };
    const { paywalls, card } = await refused(at, refusal(402, "quota_exceeded", params, { code: "quota_exceeded", ...params }));
    expect(paywalls).toEqual([{ code: "quota_exceeded", remainingSeconds: 240, neededSeconds: 720, resetsAt: params.resets_at }]);
    expect(card).toMatchObject({ errorCode: "quota_exceeded", errorParams: params });
    expect(refreshMe).toHaveBeenCalledTimes(1);
  });
});
