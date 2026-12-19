import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import {
  doneBytes,
  fingerprint,
  isLight,
  legacyFingerprint,
  lengthCap,
  partLength,
  recordGone,
  uploadLimitHit,
  wantsSinglePut,
} from "@/lib/chunkedUpload";
import { DEFAULT_LIMITS, type Limits } from "@/lib/config";

const MIB = 1024 * 1024;
const L = DEFAULT_LIMITS;

describe("uploadLimitHit", () => {
  it("uses the backend's defaults until GET /config answers (10 GB, 30 min, 3 s)", () => {
    expect(L).toEqual({ max_upload_bytes: 10e9, max_seconds: 1800, min_seconds: 3 });
  });

  it("counts decimal gigabytes like the backend", () => {
    expect(uploadLimitHit(10e9, 60, L)).toBeNull();
    expect(uploadLimitHit(10e9 + 1, 60, L)).toEqual({ code: "file_too_large", params: { max_gb: 10 } });
  });

  it("allows one second of slack on the length", () => {
    expect(uploadLimitHit(1000, 30 * 60 + 1, L)).toBeNull();
    expect(uploadLimitHit(1000, 30 * 60 + 1.5, L)).toEqual({ code: "video_too_long", params: { max_minutes: 30 } });
  });

  it("refuses a clip under the minimum (0.1 s of slack)", () => {
    expect(uploadLimitHit(1000, 2.95, L)).toBeNull();
    expect(uploadLimitHit(1000, 1.5, L)).toEqual({ code: "video_too_short", params: { min_seconds: 3 } });
  });

  it("follows the deployment's limits", () => {
    const custom = { max_upload_bytes: 5e8, max_seconds: null, min_seconds: 0 };
    expect(uploadLimitHit(6e8, 10, custom)).toEqual({ code: "file_too_large", params: { max_gb: 0.5 } });
    expect(uploadLimitHit(1000, 99 * 3600, custom)).toBeNull();
    expect(uploadLimitHit(1000, 0.5, custom)).toBeNull();
  });

  it("leaves an unreadable length to the server", () => {
    expect(uploadLimitHit(1000, null, L)).toBeNull();
  });

  it("reports the size first", () => {
    expect(uploadLimitHit(11e9, 99 * 60, L)?.code).toBe("file_too_large");
  });
});

describe("the length cap by the source's format (GET /config limits.light, P1)", () => {
  // Heavy 30 min (CLEO_MAX_MINUTES), light 60 min (CLEO_MAX_MINUTES_LIGHT):
  // the short side at most 1080 px, at most 30 fps (rounded).
  const LIGHT = { max_seconds: 3600, max_short_side: 1080, max_fps: 30 };
  const P: Limits = { ...L, light: LIGHT };
  const phone = { width: 1080, height: 1920, fps: 30 };

  it("a 1080p30 source has the light cap; 4K, 60 fps and an unknown picture the heavy one", () => {
    expect(lengthCap(P, phone)).toBe(3600);
    expect(lengthCap(P, { width: 1920, height: 1080, fps: 29.97 })).toBe(3600);
    expect(lengthCap(P, { width: 720, height: 1280, fps: 24 })).toBe(3600);
    expect(lengthCap(P, { width: 2160, height: 3840, fps: 30 })).toBe(1800);
    expect(lengthCap(P, { width: 1080, height: 1920, fps: 59.94 })).toBe(1800);
    expect(lengthCap(P, { width: 1440, height: 2560, fps: 30 })).toBe(1800);
    expect(lengthCap(P, null)).toBe(1800);
    expect(lengthCap(P)).toBe(1800);
  });

  it("refuses a too-long video with the cap that applied (video_too_long, max_minutes)", () => {
    expect(uploadLimitHit(1000, 45 * 60, P, phone)).toBeNull();
    expect(uploadLimitHit(1000, 3601, P, phone)).toBeNull();
    expect(uploadLimitHit(1000, 3601.5, P, phone)).toEqual({ code: "video_too_long", params: { max_minutes: 60 } });
    const uhd = { width: 3840, height: 2160, fps: 60 };
    expect(uploadLimitHit(1000, 45 * 60, P, uhd)).toEqual({ code: "video_too_long", params: { max_minutes: 30 } });
    expect(uploadLimitHit(1000, 45 * 60, P, null)).toEqual({ code: "video_too_long", params: { max_minutes: 30 } });
    // The size and the minimum as before.
    expect(uploadLimitHit(11e9, 60, P, phone)?.code).toBe("file_too_large");
    expect(uploadLimitHit(1000, 1, P, phone)).toEqual({ code: "video_too_short", params: { min_seconds: 3 } });
  });

  it("the frame rate rounded to a whole number, as the server rounds it: 30.4 is 30, 30.5 is 31", () => {
    expect(isLight({ width: 1080, height: 1920, fps: 30.4 }, LIGHT)).toBe(true);
    expect(isLight({ width: 1080, height: 1920, fps: 30.5 }, LIGHT)).toBe(false);
    expect(isLight({ width: 1081, height: 1920, fps: 30 }, LIGHT)).toBe(false);
    expect(isLight({ width: 1920, height: 1080, fps: 30 }, LIGHT)).toBe(true);
    expect(isLight({ width: 0, height: 1920, fps: 30 }, LIGHT)).toBe(false);
    expect(isLight({ width: 1080, height: 1920, fps: 0 }, LIGHT)).toBe(false);
    expect(isLight(null, LIGHT)).toBe(false);
  });

  it("no cap for the light class when it has none (null); the heavy one still applies", () => {
    const open: Limits = { ...L, light: { ...LIGHT, max_seconds: null } };
    expect(uploadLimitHit(1000, 5 * 3600, open, phone)).toBeNull();
    expect(uploadLimitHit(1000, 5 * 3600, open, { ...phone, fps: 60 })?.code).toBe("video_too_long");
  });

  it("without the rule (a backend from before it), or a malformed one: one cap for all, exactly as before", () => {
    for (const limits of [
      L,
      { ...L, light: undefined },
      { ...L, light: null },
      { ...L, light: { max_seconds: 3600 } },
      { ...L, light: { max_seconds: "3600", max_short_side: 1080, max_fps: 30 } },
      { ...L, light: { max_short_side: 1080, max_fps: 30 } },
      { ...L, light: "yes" },
    ] as unknown as Limits[]) {
      expect(lengthCap(limits, phone)).toBe(1800);
      expect(uploadLimitHit(1000, 45 * 60, limits, phone)).toEqual({ code: "video_too_long", params: { max_minutes: 30 } });
      expect(uploadLimitHit(1000, 30 * 60, limits, phone)).toBeNull();
    }
  });
});

describe("recordGone", () => {
  const e = (status: number, detail: unknown = "x") => new ApiError(status, detail);

  it("drops the resume record on definitive answers only", () => {
    for (const s of [400, 403, 404, 405, 410]) expect(recordGone(e(s))).toBe(true);
    expect(recordGone(e(409, "use_single_put"))).toBe(true);
  });

  it("keeps it on retryable answers", () => {
    for (const s of [401, 409, 429, 500, 502, 503]) expect(recordGone(e(s))).toBe(false);
  });
});

describe("wantsSinglePut", () => {
  const e = (status: number, detail: unknown = "x") => new ApiError(status, detail);

  it("falls back when there is no multipart API or no R2", () => {
    for (const s of [404, 405]) expect(wantsSinglePut(e(s))).toBe(true);
    expect(wantsSinglePut(e(409, "use_single_put"))).toBe(true);
    expect(wantsSinglePut(e(503, "Direct upload not available on this deployment."))).toBe(true);
  });

  it("takes a capacity 503 as the answer, so no bytes go up", () => {
    for (const code of ["server_busy", "beta_full_today", "server_storage_full"]) {
      expect(wantsSinglePut(e(503, { code, message: "m" }))).toBe(false);
    }
    expect(wantsSinglePut(e(400, { code: "empty_file", message: "m" }))).toBe(false);
  });
});

describe("resume-record keys", () => {
  const file = (name: string, bytes: Uint8Array, lastModified = 1) =>
    new File([bytes as BlobPart], name, { type: "video/mp4", lastModified });
  const bytes = (n: number, fill = 7) => new Uint8Array(n).fill(fill);

  it("fingerprint is size + SHA-256 of the content, independent of lastModified", async () => {
    const a = await fingerprint(file("a.mp4", bytes(1000), 1));
    const b = await fingerprint(file("a.mp4", bytes(1000), 999));
    expect(a).toMatch(/^c2:1000:[0-9a-f]{64}$/);
    expect(b).toBe(a);
  });

  it("changes with the content, not with the name (iOS renames re-picked videos)", async () => {
    const a = await fingerprint(file("IMG_0042.MOV", bytes(1000)));
    expect(await fingerprint(file("trim.6F1C2D3A-0B7E.MOV", bytes(1000), 5))).toBe(a);
    expect(await fingerprint(file("IMG_0042.MOV", bytes(1000, 8)))).not.toBe(a);
    expect(await fingerprint(file("IMG_0042.MOV", bytes(1001)))).not.toBe(a);
  });

  it("the old key (records from before) still hashes the name", async () => {
    const a = await legacyFingerprint(file("a.mp4", bytes(1000)));
    expect(a).toMatch(/^1000:[0-9a-f]{64}$/);
    expect(await legacyFingerprint(file("b.mp4", bytes(1000)))).not.toBe(a);
  });

  it("samples only the first and last 2 MiB of big files", async () => {
    const big = bytes(5 * MIB);
    const middle = big.slice();
    middle[Math.floor(2.5 * MIB)] = 1;
    const tail = big.slice();
    tail[5 * MIB - 1] = 1;
    const a = await fingerprint(file("big.mp4", big));
    expect(await fingerprint(file("big.mp4", middle))).toBe(a);
    expect(await fingerprint(file("big.mp4", tail))).not.toBe(a);
  });

  it("is null without crypto.subtle (plain-http LAN dev)", async () => {
    vi.stubGlobal("crypto", {});
    try {
      expect(await fingerprint(file("n.mp4", bytes(10)))).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("partLength / doneBytes: the last part is the remainder", () => {
    const size = 60 * MIB + 12345;
    const part = 16 * MIB;
    expect(partLength(1, part, size, 4)).toBe(part);
    expect(partLength(4, part, size, 4)).toBe(12 * MIB + 12345);
    expect(doneBytes([1, 2], part, size, 4)).toBe(32 * MIB);
    expect(doneBytes([1, 2, 3, 4], part, size, 4)).toBe(size);
  });
});
