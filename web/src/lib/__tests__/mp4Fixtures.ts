/**
 * Synthetic MP4 / QuickTime files for the unit tests of lib/mp4Moov and
 * the resume fingerprint (lib/uploadResume): just the boxes those read
 * (ftyp, moov with mvhd / trak / tkhd / mdia / mdhd / stbl, wide, mdat),
 * with chosen creation / modification times. Test-only.
 */

const enc = new TextEncoder();

export function concat(...parts: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((s, p) => s + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

const u32 = (n: number) => {
  const b = new Uint8Array(4);
  new DataView(b.buffer).setUint32(0, n);
  return b;
};
const u64 = (n: number) => {
  const b = new Uint8Array(8);
  const dv = new DataView(b.buffer);
  dv.setUint32(0, Math.floor(n / 0x100000000));
  dv.setUint32(4, n % 0x100000000);
  return b;
};

/** A box with a 32-bit size. */
export function box(type: string, ...payload: Uint8Array[]): Uint8Array {
  const body = concat(...payload);
  return concat(u32(8 + body.length), enc.encode(type), body);
}

/** A box with size 1 and the 64-bit largesize. */
export function largeBox(type: string, ...payload: Uint8Array[]): Uint8Array {
  const body = concat(...payload);
  return concat(u32(1), enc.encode(type), u64(16 + body.length), body);
}

const fullHead = (version: number) => new Uint8Array([version, 0, 0, 0]);
const times = (version: number, c: number, m: number) => (version === 1 ? concat(u64(c), u64(m)) : concat(u32(c), u32(m)));

/** mvhd / mdhd / tkhd: version + flags, the two times, then a body. */
export function timedBox(type: "mvhd" | "tkhd" | "mdhd", version: number, created: number, modified: number, body: Uint8Array): Uint8Array {
  return box(type, fullHead(version), times(version, created, modified), body);
}

export type MovieOpts = {
  /** Creation / modification times (seconds since 1904). */
  created?: number;
  modified?: number;
  /** 0 or 1 for mvhd, tkhd and mdhd. */
  version?: number;
  /** Per-sample sizes (stsz) of the one track. */
  sampleSizes?: number[];
  /** The media bytes. */
  media?: Uint8Array;
  /** moov after mdat (camera files), mdat with a largesize. */
  moovAtEnd?: boolean;
  /** An mvex in moov (a fragmented file). */
  fragmented?: boolean;
  tracks?: number;
};

export function moovBox(o: MovieOpts = {}): Uint8Array {
  const v = o.version ?? 0;
  const c = o.created ?? 3_900_000_000;
  const m = o.modified ?? c + 1;
  const sizes = o.sampleSizes ?? [1000, 2000, 3000];
  const stsz = box("stsz", fullHead(0), u32(0), u32(sizes.length), ...sizes.map(u32));
  const stco = box("stco", fullHead(0), u32(1), u32(48));
  const trak = (id: number) =>
    box(
      "trak",
      timedBox("tkhd", v, c, m, concat(u32(id), new Uint8Array(68))),
      box(
        "mdia",
        timedBox("mdhd", v, c, m, concat(u32(600), v === 1 ? u64(6000) : u32(6000), new Uint8Array(4))),
        box("hdlr", fullHead(0), u32(0), enc.encode("vide"), new Uint8Array(12), enc.encode("Core Media Video\0")),
        box("minf", box("stbl", stsz, stco)),
      ),
    );
  return box(
    "moov",
    timedBox("mvhd", v, c, m, concat(u32(600), v === 1 ? u64(6000) : u32(6000), new Uint8Array(80))),
    ...Array.from({ length: o.tracks ?? 1 }, (_, i) => trak(i + 1)),
    ...(o.fragmented ? [box("mvex", box("trex", fullHead(0), new Uint8Array(20)))] : []),
  );
}

/** A whole movie file: ftyp, moov, wide, mdat (iOS's export layout), or
 *  ftyp, mdat (largesize), moov with `moovAtEnd`. */
export function movie(o: MovieOpts = {}): Uint8Array {
  const ftyp = box("ftyp", enc.encode("qt  "), u32(0), enc.encode("qt  "));
  const media = o.media ?? new Uint8Array(6000).fill(7);
  const moov = moovBox(o);
  if (o.moovAtEnd) return concat(ftyp, largeBox("mdat", media), moov);
  return concat(ftyp, moov, box("wide"), box("mdat", media));
}

/** Deterministic bytes (seed → content). */
export function noise(n: number, seed: number): Uint8Array {
  const out = new Uint8Array(n);
  let x = seed * 2654435761;
  for (let i = 0; i < n; i++) {
    x = (x * 1103515245 + 12345) >>> 0;
    out[i] = x >>> 24;
  }
  return out;
}

export const fileOf = (bytes: Uint8Array, name = "IMG_0001.MOV", lastModified = 1) =>
  new File([bytes as BlobPart], name, { type: "video/quicktime", lastModified });

// ── whole movie headers (lib/mp4Header) ──────────────────────────────

const u16 = (n: number) => {
  const b = new Uint8Array(2);
  new DataView(b.buffer).setUint16(0, n);
  return b;
};
const i32 = (n: number) => {
  const b = new Uint8Array(4);
  new DataView(b.buffer).setInt32(0, n);
  return b;
};
const fixed = (n: number) => i32(Math.round(n * 65536));

/** tkhd's display matrix for a clockwise rotation (a b u / c d v / x y w). */
function matrix(rotation: 0 | 90 | 180 | 270): Uint8Array {
  const [cos, sin] = { 0: [1, 0], 90: [0, 1], 180: [-1, 0], 270: [0, -1] }[rotation];
  return concat(fixed(cos), fixed(sin), u32(0), fixed(-sin), fixed(cos), u32(0), u32(0), u32(0), u32(0x40000000));
}

export type TrackSpec =
  | {
      kind: "video";
      /** The stored picture (the sample entry's size; 0: none there). */
      width: number;
      height: number;
      /** tkhd's presentation size (default: the stored one). */
      tkhdWidth?: number;
      tkhdHeight?: number;
      rotation?: 0 | 90 | 180 | 270;
      /** mdhd's timescale (iPhones: 600). */
      timescale?: number;
      /** stts: [sample count, sample duration] runs; null: no stts box. */
      stts?: [number, number][] | null;
    }
  | { kind: "sound" };

export type HeaderOpts = {
  /** mvhd: duration in units of `scale` (default 600 per second). */
  duration?: number;
  scale?: number;
  /** 0 or 1 for mvhd, tkhd and mdhd. */
  version?: 0 | 1;
  tracks?: TrackSpec[];
  /** moov after a 64-bit mdat (camera files). */
  moovAtEnd?: boolean;
  /** An mvex in moov (a fragmented file). */
  fragmented?: boolean;
  /** mdat's payload size (bytes of zeros). */
  media?: number;
};

/** The runs of stts for `seconds` at `fps` in a timescale of 600 (iOS),
 *  or for 23.976 / 29.97 / 59.94 the NTSC rate (24000 / 30000 / 60000,
 *  1001 a frame). */
export function sttsFor(seconds: number, fps: number): { timescale: number; stts: [number, number][] } {
  const whole = Math.round(fps * 1.001);
  if (!Number.isInteger(fps) && Math.abs(fps - whole / 1.001) < 0.01) {
    return { timescale: whole * 1000, stts: [[Math.round(seconds * fps), 1001]] };
  }
  return { timescale: 600, stts: [[Math.round(seconds * fps), 600 / fps]] };
}

function trakOf(t: TrackSpec, id: number, v: 0 | 1, seconds: number): Uint8Array {
  const times = v === 1 ? concat(u64(3_900_000_000), u64(3_900_000_001)) : concat(u32(3_900_000_000), u32(3_900_000_001));
  const video = t.kind === "video";
  const tkhd = box(
    "tkhd",
    new Uint8Array([v, 0, 0, 7]),
    times,
    u32(id),
    u32(0),
    v === 1 ? u64(Math.round(seconds * 600)) : u32(Math.round(seconds * 600)),
    new Uint8Array(8),
    u16(0),
    u16(0),
    u16(video ? 0 : 0x0100),
    u16(0),
    matrix(video ? (t.rotation ?? 0) : 0),
    fixed(video ? (t.tkhdWidth ?? t.width) : 0),
    fixed(video ? (t.tkhdHeight ?? t.height) : 0),
  );
  const scale = video ? (t.timescale ?? 600) : 48000;
  const mdhd = box(
    "mdhd",
    new Uint8Array([v, 0, 0, 0]),
    times,
    u32(scale),
    v === 1 ? u64(Math.round(seconds * scale)) : u32(Math.round(seconds * scale)),
    u16(0x55c4),
    u16(0),
  );
  const hdlr = box("hdlr", new Uint8Array(4), u32(0), enc.encode(video ? "vide" : "soun"), new Uint8Array(12), enc.encode("Core Media\0"));
  const entry = video
    ? box(
        "hvc1",
        new Uint8Array(6),
        u16(1),
        new Uint8Array(16),
        u16(t.width),
        u16(t.height),
        u32(0x00480000),
        u32(0x00480000),
        u32(0),
        u16(1),
        new Uint8Array(32),
        u16(24),
        u16(0xffff),
        box("hvcC", new Uint8Array(23)),
      )
    : box("mp4a", new Uint8Array(6), u16(1), new Uint8Array(8), u16(2), u16(16), u16(0), u16(0), u32(48000 * 65536));
  const stsd = box("stsd", new Uint8Array(4), u32(1), entry);
  // (No runs given: 30 fps in 600ths.)
  const runs = video ? (t.stts === undefined ? sttsFor(seconds, 30).stts : t.stts) : [[Math.round(seconds * 47), 1024] as [number, number]];
  const stts = runs === null ? null : box("stts", new Uint8Array(4), u32(runs.length), ...runs.flatMap(([n, d]) => [u32(n), u32(d)]));
  const samples = (runs ?? []).reduce((s, [n]) => s + n, 0);
  // The tables this never reads: big on a real file (a size per sample,
  // up to 200,000 samples; one size for all beyond).
  const table = samples <= 200_000;
  const stsz = box("stsz", new Uint8Array(4), u32(table ? 0 : 1000), u32(samples), new Uint8Array(table ? 4 * samples : 0));
  const stco = box("stco", new Uint8Array(4), u32(1), u32(48));
  const stbl = box("stbl", stsd, ...(stts ? [stts] : []), box("stsc", new Uint8Array(4), u32(0)), stsz, stco);
  const minf = box(
    "minf",
    video ? box("vmhd", new Uint8Array([0, 0, 0, 1]), new Uint8Array(8)) : box("smhd", new Uint8Array(8)),
    box("dinf", box("dref", new Uint8Array(4), u32(1), box("url ", new Uint8Array([0, 0, 0, 1])))),
    stbl,
  );
  return box("trak", tkhd, box("edts", box("elst", new Uint8Array(4), u32(0))), box("mdia", mdhd, hdlr, minf));
}

/** A movie's moov: mvhd, its tracks, a udta. */
export function headerMoov(o: HeaderOpts = {}): Uint8Array {
  const v = o.version ?? 0;
  const scale = o.scale ?? 600;
  const duration = o.duration ?? 12.5 * scale;
  const seconds = duration / scale;
  const tracks = o.tracks ?? [{ kind: "video", width: 1920, height: 1080, rotation: 90, ...sttsFor(seconds, 30) }, { kind: "sound" }];
  const times = v === 1 ? concat(u64(3_900_000_000), u64(3_900_000_001)) : concat(u32(3_900_000_000), u32(3_900_000_001));
  const mvhd = box(
    "mvhd",
    new Uint8Array([v, 0, 0, 0]),
    times,
    u32(scale),
    v === 1 ? u64(duration) : u32(duration),
    u32(0x00010000),
    u16(0x0100),
    new Uint8Array(10),
    matrix(0),
    new Uint8Array(24),
    u32(tracks.length + 1),
  );
  return box(
    "moov",
    mvhd,
    ...tracks.map((t, i) => trakOf(t, i + 1, v, seconds)),
    ...(o.fragmented ? [box("mvex", box("trex", new Uint8Array(4), new Uint8Array(20)))] : []),
    box("udta", box("meta", new Uint8Array(4), box("hdlr", new Uint8Array(4), u32(0), enc.encode("mdir"), new Uint8Array(13)))),
  );
}

/** A whole file around headerMoov: ftyp, moov, wide, mdat (an iOS
 *  export), or ftyp, a 64-bit mdat, moov (`moovAtEnd`). */
export function headerMovie(o: HeaderOpts = {}): Uint8Array {
  const ftyp = box("ftyp", enc.encode("qt  "), u32(0), enc.encode("qt  "));
  const media = new Uint8Array(o.media ?? 4000);
  const moov = headerMoov(o);
  if (o.moovAtEnd) return concat(ftyp, largeBox("mdat", media), moov);
  return concat(ftyp, moov, box("wide"), box("mdat", media));
}

/** A File-like blob of `size` bytes that has `parts` at their offsets and
 *  zeros elsewhere, without holding the zeros (a multi-GB file). Every
 *  slice it gives is logged in `reads` as [from, to). */
export function sparseFile(size: number, parts: { at: number; bytes: Uint8Array }[]) {
  const reads: [number, number][] = [];
  const file = {
    size,
    slice(from = 0, to = size) {
      const a = Math.max(0, Math.min(size, from));
      const b = Math.max(a, Math.min(size, to));
      reads.push([a, b]);
      const out = new Uint8Array(b - a);
      for (const p of parts) {
        const lo = Math.max(a, p.at);
        const hi = Math.min(b, p.at + p.bytes.length);
        if (lo < hi) out.set(p.bytes.subarray(lo - p.at, hi - p.at), lo - a);
      }
      return new Blob([out]);
    },
  };
  return { file: file as unknown as Blob, reads };
}

/** The header bytes of a 64-bit mdat of `payload` bytes (its payload not
 *  included). */
export function largeBoxHead(type: string, payload: number): Uint8Array {
  return concat(u32(1), enc.encode(type), u64(16 + payload));
}
