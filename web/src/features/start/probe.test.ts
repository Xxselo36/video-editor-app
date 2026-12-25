// What the start screen reads of a picked video before anything goes up
// (./probe): the frame as the <video> element shows it (the portrait
// check, unchanged), the length from the MP4 / MOV header first, the
// element's otherwise, and the header's picture (size, frame rate) for
// the length cap of the video's format. A video the element can't read
// within its time is refused before the upload all the same, when its
// header says it is too long.
import { afterEach, describe, expect, it, vi } from "vitest";
import { fileOf, headerMovie, sttsFor } from "@/lib/__tests__/mp4Fixtures";

const LIMITS = { max_upload_bytes: 10e9, max_seconds: 30 * 60, min_seconds: 3 };
let limits: Record<string, unknown> = LIMITS;
vi.mock("@/lib/config", () => ({ getConfig: async () => ({ limits }) }));

/** How the fake <video> element answers: its metadata, an error, or never
 *  (a codec this browser can't decode). */
type Answer = { duration: number; width: number; height: number } | "error" | "never";

/** document.createElement("video") gives an element that answers so. */
function stubElement(answer: Answer) {
  const made: string[] = [];
  class FakeVideo {
    preload = "";
    muted = false;
    duration = Number.NaN;
    videoWidth = 0;
    videoHeight = 0;
    onloadedmetadata: (() => void) | null = null;
    onerror: (() => void) | null = null;
    set src(_url: string) {
      setTimeout(() => {
        if (answer === "never") return;
        if (answer === "error") return this.onerror?.();
        this.duration = answer.duration;
        this.videoWidth = answer.width;
        this.videoHeight = answer.height;
        this.onloadedmetadata?.();
      }, 5);
    }
    removeAttribute() {}
    load() {}
  }
  vi.stubGlobal("document", {
    createElement: (tag: string) => {
      made.push(tag);
      return new FakeVideo();
    },
  });
  return made;
}

afterEach(() => {
  vi.unstubAllGlobals();
  limits = LIMITS;
});

/** A 1080p30 iPhone video (stored landscape, shown upright) of `seconds`. */
const iphone = (seconds: number) =>
  fileOf(
    headerMovie({
      duration: seconds * 600,
      tracks: [{ kind: "video", width: 1920, height: 1080, rotation: 90, ...sttsFor(seconds, 30) }, { kind: "sound" }],
    }),
  );

describe("probeVideo", () => {
  it("the frame as the element shows it; the length and the picture from the header", async () => {
    stubElement({ duration: 12.48, width: 1080, height: 1920 });
    const { probeVideo } = await import("./probe");
    expect(await probeVideo(iphone(12.5), 500)).toEqual({
      width: 1080,
      height: 1920,
      duration: 12.5,
      picture: { width: 1080, height: 1920, fps: 30 },
      tracks: { video: 1, sound: 1 },
      photo: false,
    });
  });

  it("an element that can't read the video in time: still the header's length and picture (no frame for the portrait check)", async () => {
    stubElement("never");
    const { probeVideo } = await import("./probe");
    const t0 = Date.now();
    expect(await probeVideo(iphone(45 * 60), 60)).toEqual({
      width: null,
      height: null,
      duration: 2700,
      picture: { width: 1080, height: 1920, fps: 30 },
      tracks: { video: 1, sound: 1 },
      photo: false,
    });
    expect(Date.now() - t0).toBeLessThan(1000);
  });

  it("…so a 45-minute video is refused before the upload (the heavy cap), and allowed under a light cap of 60 minutes", async () => {
    stubElement("never");
    const { probeVideo } = await import("./probe");
    const { precheckUpload } = await import("@/features/upload/precheck");
    const f = iphone(45 * 60);
    const probe = await probeVideo(f, 60);
    expect(await precheckUpload(f, probe, null, false)).toEqual({
      code: "video_too_long",
      params: { max_minutes: 30, length_seconds: 45 * 60 },
    });
    limits = { ...LIMITS, light: { max_seconds: 3600, max_short_side: 1080, max_fps: 30 } };
    expect(await precheckUpload(f, probe, null, false)).toBeNull();
    // A 4K60 header is heavy: the 30 minutes.
    const uhd = fileOf(
      headerMovie({
        duration: 45 * 60 * 600,
        tracks: [{ kind: "video", width: 3840, height: 2160, rotation: 90, ...sttsFor(45 * 60, 60) }, { kind: "sound" }],
      }),
    );
    expect(await precheckUpload(uhd, await probeVideo(uhd, 60), null, false)).toEqual({
      code: "video_too_long",
      params: { max_minutes: 30, length_seconds: 45 * 60, light_minutes: 60 },
    });
  });

  it("a picture larger than the deployment takes is refused before the upload", async () => {
    stubElement("never");
    const { probeVideo } = await import("./probe");
    const { precheckUpload } = await import("@/features/upload/precheck");
    limits = { ...LIMITS, picture: { max_pixels: 36e6, max_pixels_per_second: 1.3e9 } };
    const at = async (width: number, height: number, fps: number) => {
      const f = fileOf(
        headerMovie({ duration: 60 * 600, tracks: [{ kind: "video", width, height, rotation: 0, ...sttsFor(60, fps) }, { kind: "sound" }] }),
      );
      return precheckUpload(f, await probeVideo(f, 60), null, false);
    };
    expect(await at(7680, 4320, 30)).toBeNull();
    expect(await at(8192, 8192, 30)).toEqual({ code: "picture_too_large", params: {} });
    expect(await at(7680, 4320, 60)).toEqual({ code: "picture_too_large", params: { max_fps: 30 } });
  });

  it("a file that isn't MP4 / MOV (WebM): the element's length, no picture", async () => {
    stubElement({ duration: 75, width: 1280, height: 720 });
    const { probeVideo } = await import("./probe");
    const webm = new File([new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x42, 0x86, 0x81, 1, 2, 3])], "clip.webm", { type: "video/webm" });
    expect(await probeVideo(webm, 500)).toEqual({ width: 1280, height: 720, duration: 75, picture: null, tracks: null, photo: false });
  });

  it("neither can tell: nulls (the server probes)", async () => {
    stubElement("error");
    const { probeVideo } = await import("./probe");
    const junk = new File([new Uint8Array(64)], "x.mov", { type: "video/quicktime" });
    expect(await probeVideo(junk, 500)).toEqual({ width: null, height: null, duration: null, picture: null, tracks: null, photo: false });
  });
});

describe("readVideoMeta (the upload's own reading when the start screen gave none)", () => {
  it("the header's length and picture, without asking the element", async () => {
    const made = stubElement({ duration: 1, width: 1, height: 1 });
    const { readVideoMeta } = await import("@/lib/chunkedUpload");
    expect(await readVideoMeta(iphone(90), 500)).toEqual({
      duration: 90,
      picture: { width: 1080, height: 1920, fps: 30 },
      tracks: { video: 1, sound: 1 },
    });
    expect(made).toEqual([]);
  });

  it("no length in the header (or no header): the element's; the header's picture stays", async () => {
    stubElement({ duration: 33, width: 1280, height: 720 });
    const { readVideoMeta } = await import("@/lib/chunkedUpload");
    const noLength = fileOf(headerMovie({ duration: 0, tracks: [{ kind: "video", width: 1280, height: 720, ...sttsFor(33, 25) }] }));
    expect(await readVideoMeta(noLength, 500)).toEqual({
      duration: 33,
      picture: { width: 1280, height: 720, fps: 25 },
      tracks: { video: 1, sound: 0 },
    });
    const webm = new File([new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x42, 0x86, 0x81])], "c.webm", { type: "video/webm" });
    expect(await readVideoMeta(webm, 500)).toEqual({ duration: 33, picture: null });
  });

  it("neither within the time: nulls", async () => {
    stubElement("never");
    const { readVideoMeta } = await import("@/lib/chunkedUpload");
    const junk = new File([new Uint8Array(64)], "x.mov", { type: "video/quicktime" });
    expect(await readVideoMeta(junk, 50)).toEqual({ duration: null, picture: null });
  });
});

describe("a photo under a video's name", () => {
  const bytes = (s: string) => Uint8Array.from(s, (c) => c.charCodeAt(0));

  it.each([
    ["JPEG", "\u00ff\u00d8\u00ff\u00e1\u0012\u0034Exif\0\0", true],
    ["PNG", "\u0089PNG\r\n\u001a\n\0\0\0\r", true],
    ["GIF", "GIF89a\u0001\0\u0001\0\u0080\0", true],
    ["WebP", "RIFF\u0024\0\0\0WEBP", true],
    ["HEIC", "\0\0\0\u0024ftypheic", true],
    ["AVIF", "\0\0\0\u0020ftypavif", true],
    ["an iPhone's video", "\0\0\0\u0014ftypqt  ", false],
    ["an MP4", "\0\0\0\u0020ftypisom", false],
    ["an AVI", "RIFF\u0024\0\0\0AVI ", false],
    ["WebM", "\u001a\u0045\u00df\u00a3\u009f\u0042\u0086\u0081\u0001\u0042\u00f7\u0081", false],
    ["nothing", "", false],
  ])("%s", async (_what, head, photo) => {
    const { isPhoto } = await import("./probe");
    expect(isPhoto(bytes(head))).toBe(photo);
  });

  it("probeVideo looks, and says how many tracks the header lists", async () => {
    stubElement("error");
    const { probeVideo } = await import("./probe");
    expect(await probeVideo(fileOf(bytes("\0\0\0\u0024ftypheic\0\0\0\0"), "IMG_0011.MOV"), 50)).toMatchObject({ photo: true, tracks: null });
    expect(await probeVideo(iphone(10), 50)).toMatchObject({ photo: false, tracks: { video: 1, sound: 1 } });
  });
});
