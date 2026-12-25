// The upload limits (GET /config) as the server applies them: which one a
// file breaks, the two length caps, and what a refusal's words get to know
// of the video.
import { describe, expect, it } from "vitest";
import { DEFAULT_LIMITS, type Limits } from "@/lib/config";
import {
  isLight,
  lengthCap,
  refusalParams,
  twoLengths,
  uploadLimitHit,
} from "@/lib/uploadLimits";

const L = DEFAULT_LIMITS;
/** 1080p at 30 fps up to 60 minutes, everything else up to 30. */
const LIGHT = { max_seconds: 3600, max_short_side: 1080, max_fps: 30 };
const TWO: Limits = { ...L, light: LIGHT };
const PHONE = { width: 1080, height: 1920, fps: 30 };
const UHD = { width: 2160, height: 3840, fps: 60 };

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

describe("the largest picture (GET /config limits.picture)", () => {
  // As backend/length_cap.py: MAX_PIXELS a frame, MAX_PIXELS_PER_S a second.
  const P: Limits = { ...L, picture: { max_pixels: 36e6, max_pixels_per_second: 1.3e9 } };
  const of = (width: number, height: number, fps: number) => uploadLimitHit(1000, 60, P, { width, height, fps });

  it("takes everything phones and cameras record", () => {
    for (const [w, h, fps] of [
      [1080, 1920, 240],
      [2160, 3840, 120],
      [5312, 2988, 60],
      [3024, 3024, 60],
      [7680, 4320, 30],
      [8192, 4320, 30],
      // a recording of a 6K screen
      [6016, 3384, 60],
    ]) {
      expect(of(w, h, fps)).toBeNull();
    }
  });

  it("refuses more, whatever the length", () => {
    const no = { code: "picture_too_large", params: {} };
    expect(of(8192, 8192, 30)).toEqual(no);
    expect(of(12288, 6480, 24)).toEqual(no);
    // … before its length, after the size of the file
    expect(uploadLimitHit(1000, 99 * 60, P, { width: 8192, height: 8192, fps: 30 })).toEqual(no);
    expect(uploadLimitHit(11e9, 60, P, { width: 8192, height: 8192, fps: 30 })?.code).toBe("file_too_large");
  });

  it("where one frame is small enough, it names the frame rate that goes (as backend/tests/test_largest_picture.py)", () => {
    for (const [w, h, fps, goes] of [
      [1920, 1080, 960, 240],
      [2560, 1440, 480, 240],
      [3840, 2160, 240, 120],
      [4096, 2160, 240, 120],
      [5312, 2988, 120, 60],
      [6016, 3384, 120, 60],
      [7680, 4320, 60, 30],
      [8192, 4320, 59.94, 30],
    ]) {
      expect(of(w, h, fps), `${w} x ${h} at ${fps}`).toEqual({ code: "picture_too_large", params: { max_fps: goes } });
      expect(of(w, h, goes)).toBeNull();
    }
  });

  it("leaves a picture the browser couldn't read to the server, and a server without the rule alone", () => {
    expect(uploadLimitHit(1000, 60, P, null)).toBeNull();
    expect(uploadLimitHit(1000, 60, L, { width: 8192, height: 8192, fps: 30 })).toBeNull();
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

describe("twoLengths: is there a longer cap for 1080p at 30 fps at all?", () => {
  it("both, in minutes, only when the light one really is the higher one", () => {
    expect(twoLengths(TWO)).toEqual({ light: 60, other: 30 });
    expect(twoLengths({ ...L, max_seconds: 90, light: { ...LIGHT, max_seconds: 150 } })).toEqual({ light: 2.5, other: 1.5 });
  });

  it("null for one cap: no rule (an older server), the same number twice (its default), a lower one, none at all", () => {
    expect(twoLengths(L)).toBeNull();
    expect(twoLengths({ ...L, light: { ...LIGHT, max_seconds: 1800 } })).toBeNull();
    expect(twoLengths({ ...L, light: { ...LIGHT, max_seconds: 600 } })).toBeNull();
    expect(twoLengths({ ...L, light: { ...LIGHT, max_seconds: null } })).toBeNull();
    expect(twoLengths({ ...TWO, max_seconds: null })).toBeNull();
    expect(twoLengths({ ...L, light: { max_seconds: 3600 } } as unknown as Limits)).toBeNull();
  });
});

describe("refusalParams: what the words get to know of the video", () => {
  const video = (over: Partial<Parameters<typeof refusalParams>[2]> = {}) => ({ size: 2e9, duration: 42 * 60, picture: UHD, ...over });

  it("too long: its length; the longer cap only when the lower one refused it", () => {
    expect(refusalParams("video_too_long", { max_minutes: 30 }, video(), TWO)).toEqual({
      max_minutes: 30,
      length_seconds: 2520,
      light_minutes: 60,
    });
    // One cap for all, or the video is 1080p at 30 fps and over 60 minutes.
    expect(refusalParams("video_too_long", { max_minutes: 30 }, video(), L)).toEqual({ max_minutes: 30, length_seconds: 2520 });
    expect(refusalParams("video_too_long", { max_minutes: 60 }, video({ duration: 4000.4, picture: PHONE }), TWO)).toEqual({
      max_minutes: 60,
      length_seconds: 4000,
    });
  });

  it("too long, says the server, of a video this browser took for 1080p at 30 fps (a screen recording): the lower cap refused it", () => {
    expect(refusalParams("video_too_long", { max_minutes: 30 }, video({ picture: PHONE }), TWO)).toMatchObject({ light_minutes: 60 });
  });

  it("a length nobody read: the server's own numbers only", () => {
    expect(refusalParams("video_too_long", { max_minutes: 30 }, video({ duration: null }), TWO)).toEqual({ max_minutes: 30 });
  });

  it("too large: its size; that an hour of 1080p fits only for a video known to be above it", () => {
    const big = { size: 12.34e9 };
    expect(refusalParams("file_too_large", { max_gb: 10 }, video(big), TWO)).toEqual({ max_gb: 10, size_bytes: 12.34e9, hour_fits: true });
    for (const picture of [{ ...PHONE, fps: 60 }, { width: 2560, height: 1440, fps: 30 }]) {
      expect(refusalParams("file_too_large", { max_gb: 10 }, video({ ...big, picture }), TWO), JSON.stringify(picture)).toHaveProperty("hour_fits");
    }
    for (const picture of [PHONE, { width: 1280, height: 720, fps: 24 }, null, undefined]) {
      expect(refusalParams("file_too_large", { max_gb: 10 }, video({ ...big, picture }), TWO), JSON.stringify(picture)).toEqual({
        max_gb: 10,
        size_bytes: 12.34e9,
      });
    }
  });

  it("no word of an hour where an hour isn't allowed, wouldn't fit, or nobody said what 1080p may be", () => {
    const big = video({ size: 12e9 });
    expect(refusalParams("file_too_large", { max_gb: 10 }, big, { ...L, light: { ...LIGHT, max_seconds: 1800 } })).not.toHaveProperty("hour_fits");
    expect(refusalParams("file_too_large", { max_gb: 5 }, big, TWO)).not.toHaveProperty("hour_fits");
    expect(refusalParams("file_too_large", { max_gb: 10 }, big, L)).not.toHaveProperty("hour_fits");
    expect(refusalParams("file_too_large", {}, big, TWO)).toEqual({ size_bytes: 12e9 });
    // No length cap for 1080p at all: an hour goes.
    expect(refusalParams("file_too_large", { max_gb: 10 }, big, { ...L, light: { ...LIGHT, max_seconds: null } })).toHaveProperty("hour_fits");
  });

  it("any other refusal keeps its params", () => {
    const params = { min_seconds: 3 };
    expect(refusalParams("video_too_short", params, video(), TWO)).toBe(params);
    expect(refusalParams(null, params, video(), TWO)).toBe(params);
  });
});
