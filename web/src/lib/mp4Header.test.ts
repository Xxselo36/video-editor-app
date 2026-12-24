// The movie header read in the browser before an upload (lib/mp4Header):
// length, the picture as shown (rotation applied), and the average frame
// rate, from small File.slice reads wherever moov is; null for whatever
// isn't a plain MP4 / QuickTime file (the <video> element decides then).
import { describe, expect, it } from "vitest";
import { pictureOf, readVideoHeader, readVideoHeaderWithin, rotationOf, WINDOW } from "@/lib/mp4Header";
import {
  box,
  concat,
  fileOf,
  headerMoov,
  headerMovie,
  largeBoxHead,
  movie,
  noise,
  sparseFile,
  sttsFor,
  type TrackSpec,
} from "./__tests__/mp4Fixtures";

const read = (bytes: Uint8Array) => readVideoHeader(fileOf(bytes));
const video = (o: Partial<Extract<TrackSpec, { kind: "video" }>> & { seconds?: number; fps?: number } = {}): TrackSpec => {
  const { seconds = 12.5, fps = 30, ...rest } = o;
  return { kind: "video", width: 1920, height: 1080, ...sttsFor(seconds, fps), ...rest };
};

describe("readVideoHeader", () => {
  it("reads an iPhone export (ftyp, moov, wide, mdat): length, the upright picture, 30 fps", async () => {
    const h = await read(headerMovie());
    expect(h).toEqual({ duration: 12.5, width: 1080, height: 1920, rotation: 90, fps: 30, videoTracks: 1, soundTracks: 1 });
  });

  it("finds moov at the end, behind a 64-bit mdat (camera files)", async () => {
    const bytes = headerMovie({ moovAtEnd: true, media: 50_000 });
    // (The mdat really is a largesize box.)
    expect(new DataView(bytes.buffer, bytes.byteOffset).getUint32(20)).toBe(1);
    expect(await read(bytes)).toEqual({ duration: 12.5, width: 1080, height: 1920, rotation: 90, fps: 30, videoTracks: 1, soundTracks: 1 });
  });

  it("a 12 GB file with moov at its end: a few small reads at the start and at moov, none in between", async () => {
    const moov = headerMoov({ duration: 25 * 60 * 600, tracks: [video({ width: 3840, height: 2160, rotation: 90, seconds: 25 * 60, fps: 59.94 }), { kind: "sound" }] });
    const ftyp = box("ftyp", new TextEncoder().encode("qt  "), new Uint8Array(8));
    const media = 12e9;
    const head = concat(ftyp, largeBoxHead("mdat", media));
    const size = head.length + media + moov.length;
    const { file, reads } = sparseFile(size, [
      { at: 0, bytes: head },
      { at: head.length + media, bytes: moov },
    ]);
    const h = await readVideoHeader(file);
    expect(h).toMatchObject({ duration: 1500, width: 2160, height: 3840, rotation: 90, videoTracks: 1 });
    expect(h!.fps).toBeCloseTo(59.94, 3);
    // The stsz of 90,000 frames (360 KB) is never read: a window at the
    // start, then windows at moov's start, at its second track and at its
    // last box (640 KB of moov, under 200 KB read).
    const bytesRead = reads.reduce((n, [a, b]) => n + (b - a), 0);
    expect(moov.length).toBeGreaterThan(9 * WINDOW);
    expect(bytesRead).toBeLessThan(4 * WINDOW);
    expect(reads.length).toBeLessThanOrEqual(4);
    expect(reads.every(([a]) => a < head.length || a >= head.length + media)).toBe(true);
  });

  it("an iOS export with moov at the start takes one read", async () => {
    const { file, reads } = sparseFile(30e9, [{ at: 0, bytes: headerMovie({ media: 0 }) }]);
    // (A 30 GB "file": the mdat's 32-bit size is wrong for it, but moov
    // comes first and is all that is read.)
    expect(await readVideoHeader(file)).toMatchObject({ duration: 12.5, fps: 30 });
    expect(reads).toEqual([[0, WINDOW]]);
  });

  it("60 fps, 59.94 fps and 29.97 fps: the average rate from stts and mdhd's timescale", async () => {
    const at = async (fps: number) => (await read(headerMovie({ tracks: [video({ fps })] })))!.fps!;
    expect(await at(60)).toBe(60);
    expect(await at(59.94)).toBeCloseTo(60000 / 1001, 9);
    expect(await at(29.97)).toBeCloseTo(30000 / 1001, 9);
    expect(await at(25)).toBe(25);
  });

  it("a variable frame rate: frames over their whole duration (as ffprobe's avg_frame_rate)", async () => {
    // 600 frames in 600ths of a second: 300 of 20 (1/30 s), 200 of 19, 100 of 21.
    const h = await read(headerMovie({ tracks: [video({ timescale: 600, stts: [[300, 20], [200, 19], [100, 21]] })] }));
    expect(h!.fps).toBeCloseTo((600 * 600) / (300 * 20 + 200 * 19 + 100 * 21), 9);
    expect(h!.fps).toBeCloseTo(30.25, 2);
  });

  it("turns the stored picture by tkhd's matrix: 90 / 270 swap width and height, 0 / 180 don't", async () => {
    for (const [rotation, w, hgt] of [
      [0, 1920, 1080],
      [90, 1080, 1920],
      [180, 1920, 1080],
      [270, 1080, 1920],
    ] as const) {
      const h = await read(headerMovie({ tracks: [video({ rotation })] }));
      expect(h, `${rotation}°`).toMatchObject({ rotation, width: w, height: hgt });
    }
  });

  it("reads version 1 boxes (64-bit times and durations)", async () => {
    const h = await read(headerMovie({ version: 1, duration: 90 * 60 * 600, tracks: [video({ seconds: 90 * 60, fps: 30, rotation: 90 })] }));
    expect(h).toMatchObject({ duration: 5400, width: 1080, height: 1920, fps: 30 });
  });

  it("the sample entry's size wins over tkhd's (a Retina screen recording: 2880 × 1800 stored, shown as 1440 × 900)", async () => {
    const h = await read(headerMovie({ tracks: [video({ width: 2880, height: 1800, tkhdWidth: 1440, tkhdHeight: 900, rotation: 0 })] }));
    expect(h).toMatchObject({ width: 2880, height: 1800 });
    // No size in the sample entry: tkhd's.
    const t = await read(headerMovie({ tracks: [video({ width: 0, height: 0, tkhdWidth: 1280, tkhdHeight: 720, rotation: 90 })] }));
    expect(t).toMatchObject({ width: 720, height: 1280, rotation: 90 });
  });

  it("several video tracks: the largest short side and the highest rate; one unknown makes that one unknown", async () => {
    const two = await read(headerMovie({ tracks: [video({ width: 1280, height: 720, fps: 60 }), video({ width: 3840, height: 2160, fps: 30, rotation: 0 })] }));
    expect(two).toMatchObject({ width: 3840, height: 2160, rotation: 0, fps: 60, videoTracks: 2 });
    // (Either way round: the largest picture first, the highest rate second.)
    const swapped = await read(headerMovie({ tracks: [video({ width: 3840, height: 2160, fps: 30, rotation: 90 }), video({ width: 1280, height: 720, fps: 60 })] }));
    expect(swapped).toMatchObject({ width: 2160, height: 3840, rotation: 90, fps: 60, videoTracks: 2 });
    const noRate = await read(headerMovie({ tracks: [video(), video({ stts: null })] }));
    expect(noRate).toMatchObject({ width: 1920, height: 1080, fps: null });
    const noSize = await read(headerMovie({ tracks: [video(), video({ width: 0, height: 0, tkhdWidth: 0, tkhdHeight: 0 })] }));
    expect(noSize).toMatchObject({ width: null, height: null, fps: 30 });
  });

  it("a sound-only file: its length, no picture", async () => {
    expect(await read(headerMovie({ tracks: [{ kind: "sound" }] }))).toEqual({
      duration: 12.5,
      width: null,
      height: null,
      rotation: 0,
      fps: null,
      videoTracks: 0,
      soundTracks: 1,
    });
  });

  it("a video without sound (a time-lapse, a drone's clip): no sound track", async () => {
    expect(await read(headerMovie({ tracks: [video()] }))).toMatchObject({ videoTracks: 1, soundTracks: 0 });
    // Two microphones, two languages: counted, not more.
    expect(await read(headerMovie({ tracks: [video(), { kind: "sound" }, { kind: "sound" }] }))).toMatchObject({ videoTracks: 1, soundTracks: 2 });
  });

  it("no length when mvhd has none (0, or all ones: unknown)", async () => {
    const tracks = [video({ seconds: 1 })];
    expect((await read(headerMovie({ duration: 0, tracks })))?.duration).toBeNull();
    expect((await read(headerMovie({ duration: 0xffffffff, tracks })))?.duration).toBeNull();
    // (In version 1 that is a length: unknown is 64 bits of ones.)
    expect((await read(headerMovie({ duration: 0xffffffff, version: 1, tracks })))?.duration).toBe(0xffffffff / 600);
  });

  it("truncated files: a moov cut short, or one behind an mdat that runs past the end, gives null", async () => {
    const atEnd = headerMovie({ moovAtEnd: true });
    expect(await read(atEnd.slice(0, atEnd.length - 1))).toBeNull();
    expect(await read(atEnd.slice(0, atEnd.length - 600))).toBeNull();
    const atStart = headerMovie();
    const moovEnd = 20 + headerMoov().length;
    expect(await read(atStart.slice(0, moovEnd - 1))).toBeNull();
    expect(await read(atStart.slice(0, 200))).toBeNull();
    // moov whole, the media cut (the server's probe reads this moov too).
    expect(await read(atStart.slice(0, moovEnd + 100))).toMatchObject({ duration: 12.5, fps: 30 });
  });

  it("is null for what isn't a plain MP4 / QuickTime file", async () => {
    // WebM / Matroska (EBML), random bytes, an empty file, zeros.
    expect(await read(concat(new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x42, 0x86, 0x81]), noise(4000, 3)))).toBeNull();
    expect(await read(noise(9000, 5))).toBeNull();
    expect(await read(new Uint8Array(0))).toBeNull();
    expect(await read(new Uint8Array(4096))).toBeNull();
    // A fragmented MP4: mvex in moov, or a moof before any moov.
    expect(await read(headerMovie({ fragmented: true }))).toBeNull();
    expect(await read(concat(box("ftyp", new Uint8Array(8)), box("moof", new Uint8Array(16)), headerMoov()))).toBeNull();
    // A moov without mvhd; a trak without mdia.
    const mvhd = headerMoov().subarray(8, 8 + 108);
    expect(new TextDecoder().decode(mvhd.subarray(4, 8))).toBe("mvhd");
    expect(await read(concat(box("ftyp", new Uint8Array(8)), box("moov", box("trak", box("tkhd", new Uint8Array(84))))))).toBeNull();
    expect(await read(concat(box("ftyp", new Uint8Array(8)), box("moov", mvhd, box("trak", box("tkhd", new Uint8Array(84))))))).toBeNull();
    expect(await read(concat(box("ftyp", new Uint8Array(8)), box("moov", mvhd)))).toMatchObject({ duration: 12.5, videoTracks: 0 });
  });

  it("reads the fingerprint fixture's movie too (its one track)", async () => {
    expect(await read(movie())).toMatchObject({ duration: 10, videoTracks: 1 });
  });

  it("never throws: a file that can't be read gives null", async () => {
    const broken = { size: 5000, slice: () => ({ arrayBuffer: () => Promise.reject(new Error("NotReadableError")) }) };
    expect(await readVideoHeader(broken as unknown as Blob)).toBeNull();
  });

  it("readVideoHeaderWithin: null once the time is up", async () => {
    const hanging = { size: 5000, slice: () => ({ arrayBuffer: () => new Promise<ArrayBuffer>(() => {}) }) };
    expect(await readVideoHeaderWithin(hanging as unknown as Blob, 20)).toBeNull();
    expect(await readVideoHeaderWithin(fileOf(headerMovie()), 1000)).toMatchObject({ duration: 12.5 });
  });
});

describe("rotationOf / pictureOf", () => {
  it("the nearest quarter turn, clockwise", () => {
    expect(rotationOf(1, 0)).toBe(0);
    expect(rotationOf(0, 1)).toBe(90);
    expect(rotationOf(-1, 0)).toBe(180);
    expect(rotationOf(0, -1)).toBe(270);
    expect(rotationOf(0.999, 0.02)).toBe(0);
    expect(rotationOf(0, 0)).toBe(0);
    expect(rotationOf(Number.NaN, 1)).toBe(0);
  });

  it("a picture only with size and rate; the rate to 3 decimals", () => {
    const h = { duration: 10, width: 1080, height: 1920, rotation: 90 as const, fps: 30000 / 1001, videoTracks: 1, soundTracks: 1 };
    expect(pictureOf(h)).toEqual({ width: 1080, height: 1920, fps: 29.97 });
    expect(pictureOf({ ...h, fps: null })).toBeNull();
    expect(pictureOf({ ...h, width: null })).toBeNull();
    expect(pictureOf(null)).toBeNull();
  });
});
