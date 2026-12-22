// The gate's exact spot in uploadJob (D1, plan §4 P1-B): on R2 the bytes
// go up, then POST /jobs waits for "Let's go" with the heartbeat on and
// the wake lock off, and reads the settings only after it; the legacy
// upload sends the bytes with POST /jobs, so both wait; Cancel while it
// waits leaves nothing (no POST, no record, the stored upload aborted),
// also right after the gate opened.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { createGate } from "./gate";

vi.mock("@/lib/account", () => ({
  fetchServerJobs: vi.fn(async () => null),
  refreshMe: vi.fn(),
  paywallFrom: vi.fn(() => null),
  toMs: () => null,
}));
vi.mock("@/lib/config", () => ({
  getConfig: async () => ({ limits: { max_upload_bytes: 10e9, max_seconds: 1800, min_seconds: 3 } }),
}));
const abortResumable = vi.fn<(o: { file: File }) => Promise<void>>(async () => {});
type Meta = { duration: number | null; picture: { width: number; height: number; fps: number } | null };
const readVideoMeta = vi.fn(async (): Promise<Meta> => ({ duration: 20, picture: null }));
const uploadResumable = vi.fn();
vi.mock("@/lib/chunkedUpload", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/chunkedUpload")>()),
  abortResumable: (o: { file: File }) => abortResumable(o),
  readVideoMeta: () => readVideoMeta(),
  resumableProgress: async () => null,
  uploadResumable: (o: unknown) => uploadResumable(o),
}));
vi.mock("./records", () => ({
  knownJobIds: async () => new Set(),
  liveUploads: new Set(),
  recordJobCreated: vi.fn(),
  recordUploadFailed: vi.fn(),
  removeStoppedUploads: vi.fn(),
  removeUploadRecord: vi.fn(),
  uploadProgress: vi.fn(),
}));

/** POST /jobs as uploadJob sends it; `answer` gives the server's reply. */
class FakeXhr {
  static sent: FakeXhr[] = [];
  status = 0;
  responseText = "";
  timeout = 0;
  body: FormData | null = null;
  upload: { onprogress: unknown; onload: (() => void) | null } = { onprogress: null, onload: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  ontimeout: (() => void) | null = null;
  onabort: (() => void) | null = null;
  open() {}
  setRequestHeader() {}
  abort() {
    this.onabort?.();
  }
  send(body: FormData) {
    this.body = body;
    FakeXhr.sent.push(this);
  }
  answer(status: number, responseText: string) {
    this.status = status;
    this.responseText = responseText;
    this.upload.onload?.();
    this.onload?.();
  }
}

const wake = { requests: 0, releases: 0 };
// The wake lock request number `hold.at` waits until `hold.release()`.
const hold = { at: 0, release: () => {} };
const onDocument = new Map<string, () => void>();

beforeEach(() => {
  FakeXhr.sent = [];
  wake.requests = wake.releases = 0;
  hold.at = 0;
  onDocument.clear();
  abortResumable.mockClear();
  readVideoMeta.mockClear();
  uploadResumable.mockReset();
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  vi.stubGlobal("document", {
    visibilityState: "visible",
    addEventListener: (ev: string, f: () => void) => onDocument.set(ev, f),
    removeEventListener: (ev: string) => onDocument.delete(ev),
  });
  vi.stubGlobal("navigator", {
    onLine: true,
    userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    wakeLock: {
      request: async () => {
        wake.requests++;
        if (wake.requests === hold.at) await new Promise<void>((r) => (hold.release = r));
        const held = {
          released: false,
          release: async () => {
            held.released = true;
            wake.releases++;
          },
        };
        return held;
      },
    },
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const SETTINGS = {
  style: "tight",
  voice_triggers: true,
  remove_fillers: true,
  smartcam_enabled: true,
  smartcam_format: "portrait" as const,
  resolution: "1080",
  output_formats: [],
};

/** The start screen's choice: the hint and the whole style (D7). */
const NEON = { caption_style_hint: "neon", caption_style: { presetId: "neon", overrides: {} } };

async function run(
  opts: {
    ready?: Promise<void>;
    duration?: number | null;
    picture?: { width: number; height: number; fps: number } | null;
    size?: number;
    file?: File;
  } = {},
) {
  const { uploadJob } = await import("./uploadJob");
  const records = await import("./records");
  const ctl = new AbortController();
  const settings = vi.fn(() => ({ ...SETTINGS, ...NEON }));
  const seen = { uploaded: 0, starting: 0, created: [] as string[], failed: 0, progress: [] as [number, unknown][] };
  const file = opts.file ?? new File([new Uint8Array(opts.size ?? 8)], "clip.mp4", { type: "video/mp4" });
  const done = uploadJob(file, settings, null, {
    tempId: "upl-1",
    signal: ctl.signal,
    ready: opts.ready,
    duration: opts.duration,
    picture: opts.picture,
    onPaywall: () => {},
    onCreated: (id) => seen.created.push(id),
    onFailed: () => seen.failed++,
    onStarting: () => seen.starting++,
    onUploaded: () => seen.uploaded++,
    onProgress: (_id, pct, _resuming, bytes) => seen.progress.push([pct, bytes]),
  });
  return { done, ctl, settings, seen, records };
}

/** The settings POST /jobs carried. */
const sentSettings = (x: FakeXhr) => JSON.parse(String(x.body?.get("settings")));

describe("the gate in uploadJob", () => {
  it("R2: the bytes go up, POST /jobs waits for the gate and reads the settings after it", async () => {
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k1", release: async () => {} });
    const gate = createGate();
    const { done, settings, seen } = await run({ ready: gate.promise, duration: 20 });
    await vi.waitFor(() => expect(seen.uploaded).toBe(1));
    await new Promise((r) => setTimeout(r, 20));
    expect(FakeXhr.sent).toHaveLength(0);
    expect(settings).not.toHaveBeenCalled();
    expect(seen.starting).toBe(0);
    // The length read at the pick went along; it isn't read again.
    expect(readVideoMeta).not.toHaveBeenCalled();
    expect(uploadResumable.mock.calls[0][0]).toMatchObject({ duration: 20 });
    // No wake lock while it waits, also when the page comes back.
    expect(wake).toEqual({ requests: 1, releases: 1 });
    onDocument.get("visibilitychange")?.();
    await new Promise((r) => setTimeout(r, 0));
    expect(wake.requests).toBe(1);

    gate.open();
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    expect(wake.requests).toBe(2);
    expect(seen.starting).toBe(1);
    const xhr = FakeXhr.sent[0];
    expect(xhr.body?.get("storage_key")).toBe("uploads/k1");
    expect(sentSettings(xhr)).toMatchObject(NEON);
    xhr.answer(200, '{"id":"j1"}');
    await done;
    expect(seen.created).toEqual(["j1"]);
  });

  it("R2: Cancel while it waits for the gate: no POST, the record goes, the stored upload is aborted", async () => {
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k2", release: async () => {} });
    const { done, ctl, seen, records } = await run({ ready: createGate().promise });
    await vi.waitFor(() => expect(seen.uploaded).toBe(1));
    ctl.abort();
    await done;
    expect(FakeXhr.sent).toHaveLength(0);
    expect(records.removeUploadRecord).toHaveBeenCalledWith("upl-1");
    expect(abortResumable).toHaveBeenCalledExactlyOnceWith({ file: expect.any(File) });
    expect(records.recordUploadFailed).not.toHaveBeenCalled();
    expect(seen).toMatchObject({ starting: 0, created: [], failed: 0 });
    expect(wake.releases).toBe(wake.requests);
  });

  it("legacy upload (no R2): the bytes wait for the gate with POST /jobs", async () => {
    uploadResumable.mockRejectedValue(new ApiError(503, "Direct upload not available", { detail: "x" }));
    const gate = createGate();
    const { done, settings, seen } = await run({ ready: gate.promise });
    await vi.waitFor(() => expect(uploadResumable).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(FakeXhr.sent).toHaveLength(0);
    expect(settings).not.toHaveBeenCalled();
    expect(seen.uploaded).toBe(0);
    gate.open();
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    const xhr = FakeXhr.sent[0];
    expect(xhr.body?.get("file")).toBeInstanceOf(File);
    expect(sentSettings(xhr)).toMatchObject(NEON);
    xhr.answer(200, '{"id":"j2"}');
    await done;
    expect(seen.created).toEqual(["j2"]);
  });

  it("legacy upload: Cancel right after the gate opened (the wake lock being taken again): nothing goes out", async () => {
    uploadResumable.mockRejectedValue(new ApiError(503, "Direct upload not available", { detail: "x" }));
    const gate = createGate();
    const { done, ctl, settings, seen, records } = await run({ ready: gate.promise });
    vi.mocked(records.removeUploadRecord).mockClear();
    await vi.waitFor(() => expect(uploadResumable).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    // The lock taken again once the gate opens.
    hold.at = wake.requests + 1;
    gate.open();
    await vi.waitFor(() => expect(wake.requests).toBe(hold.at));
    ctl.abort();
    hold.release();
    await Promise.race([done, new Promise((r) => setTimeout(r, 500))]);
    expect(FakeXhr.sent).toHaveLength(0);
    expect(settings).not.toHaveBeenCalled();
    expect(records.removeUploadRecord).toHaveBeenCalledWith("upl-1");
    expect(seen).toMatchObject({ starting: 0, created: [], failed: 0 });
  });

  it("hands on the bytes with the percent, of either upload", async () => {
    uploadResumable.mockImplementation(async (o: { onProgress: (pct: number, bytes: object) => void }) => {
      o.onProgress(40, { sent: 4, total: 10 });
      return { storage_key: "uploads/k6", release: async () => {} };
    });
    const r2 = await run({ duration: 20 });
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    expect(r2.seen.progress.at(-1)).toEqual([40, { sent: 4, total: 10 }]);
    FakeXhr.sent[0].answer(200, '{"id":"j7"}');
    await r2.done;
    // No R2: the bytes go with POST /jobs.
    uploadResumable.mockRejectedValue(new ApiError(503, "Direct upload not available", { detail: "x" }));
    const legacy = await run({ duration: 20 });
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(2));
    const report = FakeXhr.sent[1].upload.onprogress as (e: object) => void;
    report({ lengthComputable: true, loaded: 3, total: 12 });
    expect(legacy.seen.progress.at(-1)).toEqual([25, { sent: 3, total: 12 }]);
    FakeXhr.sent[1].answer(200, '{"id":"j8"}');
    await legacy.done;
  });

  it("the picture read at the pick goes to the upload start with the length", async () => {
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k4", release: async () => {} });
    const picture = { width: 1080, height: 1920, fps: 30 };
    const { done } = await run({ duration: 20, picture });
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    expect(readVideoMeta).not.toHaveBeenCalled();
    expect(uploadResumable.mock.calls[0][0]).toMatchObject({ duration: 20, picture });
    FakeXhr.sent[0].answer(200, '{"id":"j4"}');
    await done;
  });

  it("the job's record keeps the picture read at the pick (the time its analysis takes); none read, none kept", async () => {
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k5", release: async () => {} });
    const picture = { width: 2160, height: 3840, fps: 59.94 };
    const first = await run({ duration: 300, picture });
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    FakeXhr.sent[0].answer(200, '{"id":"j5"}');
    await first.done;
    const created = vi.mocked(first.records.recordJobCreated).mock.calls;
    expect(created.at(-1)?.slice(0, 2)).toEqual(["upl-1", "j5"]);
    expect(created.at(-1)?.[2]).toMatchObject({ filename: "clip.mp4", picture });
    // Read here, without a picture (a WebM): none.
    readVideoMeta.mockResolvedValueOnce({ duration: 30, picture: null });
    const second = await run();
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(2));
    FakeXhr.sent[1].answer(200, '{"id":"j6"}');
    await second.done;
    expect(created.at(-1)?.[1]).toBe("j6");
    expect(created.at(-1)?.[2]).not.toHaveProperty("picture");
  });

  it("read here (no length from the pick): the header's length refuses a too-long video before any byte goes up", async () => {
    // 45 minutes by the file's header, the <video> element nowhere in
    // sight: refused with the deployment's cap, nothing uploaded.
    readVideoMeta.mockResolvedValueOnce({ duration: 45 * 60, picture: { width: 1080, height: 1920, fps: 30 } });
    const { done, seen, records } = await run();
    await done;
    expect(readVideoMeta).toHaveBeenCalledTimes(1);
    expect(uploadResumable).not.toHaveBeenCalled();
    expect(FakeXhr.sent).toHaveLength(0);
    expect(seen.failed).toBe(1);
    const [id, e] = vi.mocked(records.recordUploadFailed).mock.calls.at(-1)!;
    expect(id).toBe("upl-1");
    expect(e).toBeInstanceOf(ApiError);
    expect([(e as ApiError).status, (e as ApiError).code, (e as ApiError).num("max_minutes")]).toEqual([413, "video_too_long", 30]);
  });

  it("without a gate POST /jobs goes as soon as the bytes are up (and the length is read here)", async () => {
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k3", release: async () => {} });
    const { done, seen } = await run();
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    expect(readVideoMeta).toHaveBeenCalledTimes(1);
    expect(wake).toEqual({ requests: 1, releases: 0 });
    FakeXhr.sent[0].answer(200, '{"id":"j3"}');
    await done;
    expect(seen.created).toEqual(["j3"]);
  });
});

/** Web Locks as the browser keeps them: the names held now. */
function fakeLocks(): Set<string> {
  const held = new Set<string>();
  vi.stubGlobal("navigator", {
    ...navigator,
    locks: {
      async request(name: string, a: unknown, b?: unknown) {
        const opts = (typeof a === "function" ? {} : a) as { ifAvailable?: boolean };
        const cb = (typeof a === "function" ? a : b) as (lock: unknown) => Promise<void>;
        if (held.has(name) && opts.ifAvailable) return cb(null);
        held.add(name);
        try {
          return await cb({ name });
        } finally {
          held.delete(name);
        }
      },
      async query() {
        return { held: [...held].map((name) => ({ name })) };
      },
    },
  });
  return held;
}

describe("the stored bytes while the job waits for the gate", () => {
  /** Bytes of their own (a resume key of their own). */
  const video = (seed: number) => new File([new Uint8Array(64).fill(seed)], `clip-${seed}.mp4`, { type: "video/mp4" });

  it("stay this page's (another tab picking the same video neither reuses nor discards them) until the job exists", async () => {
    const held = fakeLocks();
    const { fingerprint, heldElsewhere } = await import("@/lib/uploadResume");
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k4", release: async () => {} });
    const file = video(4);
    const lock = `cleocuts-upload:${await fingerprint(file)}`;
    const gate = createGate();
    const { done, seen } = await run({ ready: gate.promise, file });
    await vi.waitFor(() => expect(seen.uploaded).toBe(1));
    await new Promise((r) => setTimeout(r, 20));
    expect(held.has(lock)).toBe(true);
    gate.open();
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    expect(held.has(lock)).toBe(true);
    FakeXhr.sent[0].answer(200, '{"id":"j4"}');
    await done;
    await vi.waitFor(() => expect(held.has(lock)).toBe(false));
    expect(await heldElsewhere(file)).toBe(false);
  });

  it("Cancel while it waits: they are let go before the abort (which leaves bytes a page holds alone)", async () => {
    const held = fakeLocks();
    const { fingerprint } = await import("@/lib/uploadResume");
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k5", release: async () => {} });
    const file = video(5);
    const fp = (await fingerprint(file))!;
    let heldAtAbort: boolean | null = null;
    abortResumable.mockImplementationOnce(async () => {
      await new Promise((r) => setTimeout(r, 0));
      heldAtAbort = held.has(`cleocuts-upload:${fp}`);
    });
    const { done, ctl, seen } = await run({ ready: createGate().promise, file });
    await vi.waitFor(() => expect(seen.uploaded).toBe(1));
    expect(held.has(`cleocuts-upload:${fp}`)).toBe(true);
    ctl.abort();
    await done;
    expect(heldAtAbort).toBe(false);
  });

  it("a failure hands them to the caller, who lets them go", async () => {
    const held = fakeLocks();
    const { fingerprint } = await import("@/lib/uploadResume");
    uploadResumable.mockResolvedValue({ storage_key: "uploads/k6", release: async () => {} });
    const file = video(6);
    const lock = `cleocuts-upload:${await fingerprint(file)}`;
    const { uploadJob } = await import("./uploadJob");
    let unhold: (() => void) | null = null;
    const done = uploadJob(file, () => ({ ...SETTINGS, ...NEON }), null, {
      tempId: "upl-6",
      onPaywall: () => {},
      onCreated: () => {},
      onFailed: (u) => (unhold = u),
    });
    await vi.waitFor(() => expect(FakeXhr.sent).toHaveLength(1));
    FakeXhr.sent[0].answer(400, '{"detail":"no_audio","code":"no_audio"}');
    await done;
    expect(unhold).not.toBeNull();
    expect(held.has(lock)).toBe(true);
    unhold!();
    await vi.waitFor(() => expect(held.has(lock)).toBe(false));
  });
});
