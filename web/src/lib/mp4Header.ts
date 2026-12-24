/**
 * The length, picture size, rotation and frame rate of an MP4 /
 * QuickTime file, read in the browser from its movie header (moov)
 * before any byte is uploaded: for the pre-upload checks (the length cap
 * of GET /config follows the source's format: lib/uploadLimits
 * uploadLimitHit; a file without a picture or a sound track) and what the
 * upload start tells the server (width, height, fps next to duration).
 *
 * The same readings as the server's probe (ffprobe; backend/length_cap.py
 * decides the class from them):
 *   - length: mvhd's duration / timescale (ffprobe's format duration);
 *   - size: each video track's stored picture — its sample entry in stsd,
 *     else tkhd's width / height — turned by tkhd's display matrix: at
 *     90 / 270 degrees (a phone held upright) width and height swap; the
 *     short side stays. Not quite ffprobe's width / height: for H.264 and
 *     HEVC ffprobe takes the size from the stream itself (its SPS, after
 *     cropping), which the entry only repeats. Where the two differ — an
 *     entry of 1920 × 1088 for a stream cropped to 1080 — this reads 1088
 *     (heavy, held to that cap before the upload) where POST /jobs reads
 *     1080 (light); the other way round (an entry of 1080 for an uncropped
 *     1088 stream) it would be refused only after the upload. Every phone
 *     and ffmpeg file tried agreed; the SPS isn't read here;
 *   - frame rate: the average one, the samples over their duration (stts,
 *     in mdhd's timescale: ffprobe's avg_frame_rate). The server judges a
 *     bursty VFR source (a screen recording: its average far from its
 *     real rate) by the rate its mezz keeps, which ffprobe's r_frame_rate
 *     tells and this doesn't: POST /jobs can find heavy what this average
 *     calls light, never the other way;
 *   - several video tracks: the largest short side and the highest rate
 *     decide, and one track without a size (or a rate) leaves that field
 *     unknown.
 *
 * Only small File.slice reads, in windows of WINDOW bytes: one box header
 * per top-level box up to moov (at the start of an iOS export, at the end
 * of many camera files, behind a 64-bit mdat of any size), then moov's
 * own boxes — skipping the big sample tables it doesn't need (stsz, stco,
 * stss …: most of moov). Null for whatever this can't read for certain:
 * not an MP4 / QuickTime file (WebM, MKV, AVI), a fragmented MP4 (its
 * samples are in moof boxes), a truncated file, a moov that doesn't add
 * up. The caller falls back to the <video> element then. Never throws.
 */
import { boxSize, printable, typeAt } from "@/lib/mp4Moov";

/** Bytes per read: a moov at the start of a phone video is read in one
 *  or two, its box headers and small boxes from the windows in memory. */
export const WINDOW = 64 * 1024;
/** Windows kept (the newest): moov's boxes are visited box by box, the
 *  payloads of a track after its later tables' headers. */
const WINDOWS = 4;
/** More top-level boxes before moov than this: not a file we can read. */
const MAX_TOP_BOXES = 1024;
/** File reads per header, at most (a pathological file stops early). */
const MAX_READS = 4096;
/** Boxes looked at inside moov, at most. */
const MAX_BOXES = 20_000;
/** stts (the sample durations) bigger than this: the rate stays unknown
 *  (2 hours at 120 fps with one entry per frame is under 7 MB). */
const MAX_STTS_BYTES = 16 * 1024 * 1024;
/** Sizes and rates beyond these are junk, not a video (as the server's
 *  backend/length_cap.py _MAX_SIDE / _MAX_FPS). */
const MAX_SIDE = 65_536;
const MAX_FPS = 1000;

export type Rotation = 0 | 90 | 180 | 270;

export type VideoHeader = {
  /** Seconds (mvhd); null when the header has none. */
  duration: number | null;
  /** The picture as shown (rotation applied), in pixels: the video track
   *  with the largest short side; null when not known. */
  width: number | null;
  height: number | null;
  /** Degrees clockwise tkhd's display matrix turns that track's stored
   *  picture. */
  rotation: Rotation;
  /** The average frame rate: the highest of the video tracks; null when
   *  not known. */
  fps: number | null;
  /** Video tracks (0: a sound-only file). */
  videoTracks: number;
  /** Sound tracks (0: nothing to cut or caption). */
  soundTracks: number;
};

/** What decides the length cap of a source (backend/length_cap.py): its
 *  picture as shown, in pixels, and its average frame rate. */
export type VideoPicture = { width: number; height: number; fps: number };

/** The picture of a header that knows size and rate; else null. The rate
 *  to 3 decimals: the browser's own check and the server (which gets
 *  this number at the upload start) round the same value. */
export function pictureOf(h: VideoHeader | null | undefined): VideoPicture | null {
  if (!h || !h.width || !h.height || !h.fps) return null;
  return { width: h.width, height: h.height, fps: Math.round(h.fps * 1000) / 1000 };
}

/** What a box reader needs: a plain readable blob (File is one). */
type Readable = Pick<Blob, "size" | "slice">;

/** File.slice reads through the last WINDOWS windows of WINDOW bytes. */
class Reader {
  private reads = 0;
  private wins: { at: number; bytes: Uint8Array }[] = [];

  constructor(private readonly file: Readable) {}

  get size(): number {
    return this.file.size;
  }

  /** `len` bytes at `at`; null past the end of the file, or after too
   *  many reads. */
  async bytes(at: number, len: number): Promise<Uint8Array | null> {
    if (!Number.isSafeInteger(at) || at < 0 || len < 0 || at + len > this.file.size) return null;
    const w = this.wins.find((x) => at >= x.at && at + len <= x.at + x.bytes.length);
    if (w) return w.bytes.subarray(at - w.at, at - w.at + len);
    if (++this.reads > MAX_READS) return null;
    const want = Math.min(this.file.size - at, Math.max(len, WINDOW));
    const got = new Uint8Array(await this.file.slice(at, at + want).arrayBuffer());
    if (got.length < len) return null;
    // A big read (a long stts) isn't kept: the next headers are elsewhere.
    if (want <= WINDOW) this.wins = [{ at, bytes: got }, ...this.wins].slice(0, WINDOWS);
    return got.subarray(0, len);
  }
}

type Box = { type: string; start: number; size: number; header: number };
const payloadOf = (b: Box) => b.start + b.header;
const endOf = (b: Box) => b.start + b.size;
const view = (b: Uint8Array) => new DataView(b.buffer, b.byteOffset, b.byteLength);

/** The box whose header is at `at`, within [at, end); null when its
 *  header can't be read or it runs past `end`. */
async function boxAt(r: Reader, at: number, end: number): Promise<Box | null> {
  if (at + 8 > end) return null;
  const head = await r.bytes(at, Math.min(16, end - at));
  if (!head || head.length < 8 || !printable(head, 4)) return null;
  const s = boxSize(view(head), 0, end - at);
  if (!s || s.size < s.header || at + s.size > end) return null;
  return { type: typeAt(head, 4), start: at, size: s.size, header: s.header };
}

/** The boxes that tile [from, to) — a few stray bytes under a box header
 *  at the end are let be — or null. `budget` counts the boxes looked at.
 *  `enough`: the boxes so far are all that is needed (the rest isn't
 *  looked at: a track's big sample tables come after the ones read). */
async function childrenOf(
  r: Reader,
  from: number,
  to: number,
  budget: { left: number },
  enough?: (boxes: Box[]) => boolean,
): Promise<Box[] | null> {
  const out: Box[] = [];
  let at = from;
  while (to - at >= 8 && !enough?.(out)) {
    if (--budget.left < 0) return null;
    const b = await boxAt(r, at, to);
    if (!b) return null;
    out.push(b);
    at = endOf(b);
  }
  return out;
}

/** The first `want` bytes of a box's payload (fewer when it is
 *  smaller), or null. */
async function payload(r: Reader, b: Box | undefined, want: number): Promise<Uint8Array | null> {
  if (!b) return null;
  return r.bytes(payloadOf(b), Math.min(want, b.size - b.header));
}

/** A whole number of degrees clockwise from tkhd's display matrix
 *  (a, b of its first row, 16.16): 0 / 90 / 180 / 270, the nearest. */
export function rotationOf(a: number, b: number): Rotation {
  if (!Number.isFinite(a) || !Number.isFinite(b) || (a === 0 && b === 0)) return 0;
  const deg = Math.round((Math.atan2(b, a) * 180) / Math.PI / 90) * 90;
  return (((deg % 360) + 360) % 360) as Rotation;
}

type Tkhd = { width: number; height: number; rotation: Rotation };

/** tkhd: the display matrix and the presentation size (16.16). */
function parseTkhd(p: Uint8Array | null): Tkhd | null {
  if (!p || p.length < 4) return null;
  // version + flags, then the times, track id, a reserved word and the
  // duration (32-bit fields in version 0, 64-bit times and duration in 1);
  // then 8 reserved bytes, layer, alternate group, volume, 2 reserved.
  const base = p[0] === 0 ? 24 : p[0] === 1 ? 36 : -1;
  const matrix = base + 16;
  if (base < 0 || p.length < matrix + 44) return null;
  const dv = view(p);
  return {
    rotation: rotationOf(dv.getInt32(matrix) / 65536, dv.getInt32(matrix + 4) / 65536),
    width: dv.getUint32(matrix + 36) / 65536,
    height: dv.getUint32(matrix + 40) / 65536,
  };
}

/** mdhd's timescale (units per second), or null. */
function parseTimescale(p: Uint8Array | null): number | null {
  if (!p || p.length < 4) return null;
  const at = p[0] === 0 ? 12 : p[0] === 1 ? 20 : -1;
  if (at < 0 || p.length < at + 4) return null;
  return view(p).getUint32(at) || null;
}

/** mvhd's duration in seconds; null when it has none (0, or all ones:
 *  "unknown"). */
function parseMvhd(p: Uint8Array | null): number | null {
  if (!p || p.length < 4) return null;
  const dv = view(p);
  if (p[0] === 0 && p.length >= 20) {
    const scale = dv.getUint32(12);
    const d = dv.getUint32(16);
    return scale && d && d !== 0xffffffff ? d / scale : null;
  }
  if (p[0] === 1 && p.length >= 32) {
    const scale = dv.getUint32(20);
    const hi = dv.getUint32(24);
    const lo = dv.getUint32(28);
    if (!scale || (hi === 0xffffffff && lo === 0xffffffff) || hi >= 0x200000) return null;
    const d = hi * 0x100000000 + lo;
    return d ? d / scale : null;
  }
  return null;
}

/** The stored picture size of a visual sample entry (the first in stsd),
 *  or null. */
function parseStsd(p: Uint8Array | null): { width: number; height: number } | null {
  // version + flags, entry count; the entry: size, format, 6 reserved,
  // data reference index, 16 bytes (pre-defined / reserved), width,
  // height (16-bit each).
  if (!p || p.length < 44 || view(p).getUint32(4) < 1) return null;
  const dv = view(p);
  const width = dv.getUint16(40);
  const height = dv.getUint16(42);
  return width && height ? { width, height } : null;
}

/** The average frame rate from stts (samples over their duration) in
 *  `timescale` units, or null. */
function parseStts(p: Uint8Array | null, timescale: number | null): number | null {
  if (!p || p.length < 8 || !timescale) return null;
  const dv = view(p);
  const n = dv.getUint32(4);
  if (8 + 8 * n > p.length) return null;
  let samples = 0;
  let ticks = 0;
  for (let i = 0; i < n; i++) {
    const count = dv.getUint32(8 + 8 * i);
    samples += count;
    ticks += count * dv.getUint32(12 + 8 * i);
  }
  if (!samples || !ticks) return null;
  const fps = (timescale * samples) / ticks;
  return Number.isFinite(fps) && fps > 0 && fps <= MAX_FPS ? fps : null;
}

const sane = (n: number) => Number.isFinite(n) && n >= 1 && n <= MAX_SIDE;

type Track = { video: boolean; sound: boolean; width: number | null; height: number | null; rotation: Rotation; fps: number | null };

/** One trak: is it video (hdlr "vide") or sound ("soun"), a video's picture
 *  as shown and rate. */
async function readTrak(r: Reader, trak: Box, budget: { left: number }): Promise<Track | null> {
  const kids = await childrenOf(r, payloadOf(trak), endOf(trak), budget);
  const mdia = kids?.find((b) => b.type === "mdia");
  if (!kids || !mdia) return null;
  const inMdia = await childrenOf(r, payloadOf(mdia), endOf(mdia), budget);
  if (!inMdia) return null;
  const hdlr = await payload(r, inMdia.find((b) => b.type === "hdlr"), 12);
  if (!hdlr || hdlr.length < 12) return null;
  const kind = typeAt(hdlr, 8);
  if (kind !== "vide") return { video: false, sound: kind === "soun", width: null, height: null, rotation: 0, fps: null };

  const tkhd = parseTkhd(await payload(r, kids.find((b) => b.type === "tkhd"), 96));
  const timescale = parseTimescale(await payload(r, inMdia.find((b) => b.type === "mdhd"), 32));
  const minf = inMdia.find((b) => b.type === "minf");
  const inMinf = minf ? await childrenOf(r, payloadOf(minf), endOf(minf), budget) : null;
  const stbl = inMinf?.find((b) => b.type === "stbl");
  const found = (types: string[]) => (boxes: Box[]) => types.every((t) => boxes.some((b) => b.type === t));
  const inStbl = stbl ? await childrenOf(r, payloadOf(stbl), endOf(stbl), budget, found(["stsd", "stts"])) : null;
  const stts = inStbl?.find((b) => b.type === "stts");
  const stsd = parseStsd(await payload(r, inStbl?.find((b) => b.type === "stsd"), 44));
  const fps = stts && stts.size - stts.header <= MAX_STTS_BYTES ? parseStts(await payload(r, stts, MAX_STTS_BYTES), timescale) : null;

  // The stored size: the sample entry's (what the server's probe reads
  // for most files; see the top of this file for H.264 / HEVC cropping),
  // else tkhd's presentation size.
  const stored = stsd ?? (tkhd && sane(tkhd.width) && sane(tkhd.height) ? { width: Math.round(tkhd.width), height: Math.round(tkhd.height) } : null);
  const rotation = tkhd?.rotation ?? 0;
  const turned = rotation === 90 || rotation === 270;
  return {
    video: true,
    sound: false,
    width: stored ? (turned ? stored.height : stored.width) : null,
    height: stored ? (turned ? stored.width : stored.height) : null,
    rotation,
    fps,
  };
}

/** The moov box of the file (wherever it is), or null: none before the
 *  end, a moof before it (fragmented), or boxes that don't add up. */
async function findMoov(r: Reader): Promise<Box | null> {
  let at = 0;
  for (let n = 0; n < MAX_TOP_BOXES && r.size - at >= 8; n++) {
    const b = await boxAt(r, at, r.size);
    if (!b || b.type === "moof") return null;
    if (b.type === "moov") return b;
    at = endOf(b);
  }
  return null;
}

async function read(file: Readable): Promise<VideoHeader | null> {
  const r = new Reader(file);
  const moov = await findMoov(r);
  if (!moov) return null;
  const budget = { left: MAX_BOXES };
  const kids = await childrenOf(r, payloadOf(moov), endOf(moov), budget);
  // A fragmented file (mvex) keeps its samples in moof boxes: not this.
  if (!kids || kids.some((b) => b.type === "mvex")) return null;
  const mvhd = kids.find((b) => b.type === "mvhd");
  if (!mvhd) return null;
  const duration = parseMvhd(await payload(r, mvhd, 32));
  const tracks: Track[] = [];
  for (const b of kids) {
    if (b.type !== "trak") continue;
    const t = await readTrak(r, b, budget);
    if (!t) return null;
    tracks.push(t);
  }
  const video = tracks.filter((t) => t.video);
  const sized = video.every((t) => t.width !== null && t.height !== null);
  const short = (t: Track) => Math.min(t.width ?? 0, t.height ?? 0);
  const main = video.reduce<Track | null>((best, t) => (!best || short(t) > short(best) ? t : best), null);
  const rated = video.length > 0 && video.every((t) => t.fps !== null);
  return {
    duration,
    width: sized && main ? main.width : null,
    height: sized && main ? main.height : null,
    rotation: main?.rotation ?? 0,
    fps: rated ? Math.max(...video.map((t) => t.fps as number)) : null,
    videoTracks: video.length,
    soundTracks: tracks.filter((t) => t.sound).length,
  };
}

/** The header of an MP4 / QuickTime `file`, or null (see the top of this
 *  file). */
export async function readVideoHeader(file: Readable): Promise<VideoHeader | null> {
  try {
    return await read(file);
  } catch {
    // The file can't be read (any more): the <video> element decides.
    return null;
  }
}

/** readVideoHeader, or null once `ms` passed without an answer. */
export function readVideoHeaderWithin(file: Readable, ms: number): Promise<VideoHeader | null> {
  return new Promise((resolve) => {
    const t = setTimeout(() => resolve(null), ms);
    void readVideoHeader(file).then((h) => {
      clearTimeout(t);
      resolve(h);
    });
  });
}
