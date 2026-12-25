// With accounts on, an interrupted upload belongs to the account that was
// signed in (lib/uploadResume): whoever signs in after them in this browser
// doesn't see it, and starts an upload of their own when they pick the very
// same video.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { UploadRecord } from "@/lib/uploadResume";

const asked: string[] = [];
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  apiFetch: vi.fn(async (path: string) => {
    asked.push(path);
    return new Response(JSON.stringify({ code: "video_too_large" }), { status: 413, headers: { "Content-Type": "application/json" } });
  }),
}));

const MIB = 1024 * 1024;
const video = () => new File([new Uint8Array(3 * MIB).fill(7)], "same.webm", { type: "video/webm" });

function record(fp: string, storage_key: string, over: Partial<UploadRecord> = {}): UploadRecord {
  const before = Date.now() - 5 * 60_000;
  return {
    v: 2,
    fp,
    name: `${fp}.mov`,
    size: 3 * MIB,
    ticket: "t",
    storage_key,
    part_size: MIB,
    parts_total: 3,
    done: [1],
    created_at: before,
    updated_at: before,
    expires_at: before + 7 * 86400_000,
    ...over,
  };
}

async function browser() {
  const [resume, chunked, auth] = await Promise.all([import("@/lib/uploadResume"), import("@/lib/chunkedUpload"), import("@/lib/auth")]);
  const store = resume._useMemoryStoreForTests();
  const signIn = (userId: string | null) => auth.publishAuthState({ loaded: true, signedIn: userId !== null, userId });
  return { ...resume, ...chunked, store, signIn };
}

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", "1"); // (accounts are on)
  // Web Locks, and no tab holds one: uploads whose bytes are all stored are listed, too.
  vi.stubGlobal("navigator", { locks: { request: async () => {}, query: async () => ({ held: [] }) } });
  asked.length = 0;
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("with accounts on", () => {
  it("each account sees its own interrupted uploads, and nobody any while signed out; all of them stay", async () => {
    const { store, signIn, listResumable } = await browser();
    const all: [string, string, Partial<UploadRecord>?][] = [
      ["hers", "uploads/user_2abc/1.mov"],
      ["hers, all stored", "uploads/user_2abc/2.mov", { completed: true }],
      ["his", "uploads/user_2abcd/1.mov"],
      ["from before the accounts", "uploads/1.mov"],
    ];
    for (const [fp, key, over] of all) store.set(fp, record(fp, key, over));
    const listed = async () => (await listResumable()).map((r) => r.fp).sort();
    expect(await listed()).toEqual([]);
    signIn("user_2abc");
    expect(await listed()).toEqual(["hers", "hers, all stored"]);
    signIn(null);
    expect(await listed()).toEqual([]);
    signIn("user_2abcd");
    expect(await listed()).toEqual(["his"]);
    expect(store.size).toBe(all.length);
  });

  it("the same video picked by somebody else: neither found nor used, and hers stays", async () => {
    const { store, signIn, fingerprint, findRecord, uploadResumable } = await browser();
    const fp = (await fingerprint(video()))!;
    for (const over of [{}, { completed: true }]) {
      store.set(fp, record(fp, "uploads/user_a/1.webm", over));
      signIn("user_b");
      expect(await findRecord(video())).toBeNull();
      asked.length = 0;
      await expect(uploadResumable({ file: video() })).rejects.toMatchObject({ status: 413 });
      expect(asked).toEqual(["/uploads/multipart/init"]); // (an upload of their own, which the server refuses here)
      expect(store.get(fp)?.storage_key).toBe("uploads/user_a/1.webm");
      signIn("user_a");
      expect((await findRecord(video()))?.fp).toBe(fp);
    }
  });
});
