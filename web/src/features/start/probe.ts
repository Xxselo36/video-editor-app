/**
 * What the browser can tell about a picked video without uploading it:
 * its frame (rotation applied, as the <video> element shows it), its
 * length and its picture for the length cap. The length comes from the
 * file's MP4 / MOV header (lib/mp4Header: a few small reads, also when
 * this browser can't decode the video), else from the <video> element;
 * the picture (size and frame rate: GET /config's light rule) from the
 * header only, as are the tracks (a video without sound is refused before
 * its upload). Null fields when it can't tell (a codec it doesn't decode
 * — ProRes, 10-bit HEVC — in a file that isn't MP4 / MOV); the server
 * decides anyway (UX6: it picks SmartCam from the real video). And whether
 * it is a photo under a video's name, by its first bytes.
 */
import { pictureOf, readVideoHeaderWithin, type VideoPicture } from "@/lib/mp4Header";

export type VideoProbe = {
  /** The frame as the <video> element shows it (the portrait check). */
  width: number | null;
  height: number | null;
  /** Seconds: the header's, else the <video> element's. */
  duration: number | null;
  /** The header's picture (size as shown, average frame rate); none
   *  when the header can't be read. */
  picture?: VideoPicture | null;
  /** How many picture and sound tracks the header lists; none when it
   *  can't be read. */
  tracks?: { video: number; sound: number } | null;
  /** A photo, whatever it is called. */
  photo?: boolean;
};

/** The <video> element's reading of `file` (frame and length). */
function probeElement(file: File, timeoutMs: number): Promise<VideoProbe> {
  return new Promise((resolve) => {
    let url: string;
    try {
      url = URL.createObjectURL(file);
    } catch {
      resolve({ width: null, height: null, duration: null });
      return;
    }
    const v = document.createElement("video");
    let settled = false;
    const done = (p: VideoProbe) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      v.removeAttribute("src");
      v.load();
      URL.revokeObjectURL(url);
      resolve(p);
    };
    const timer = setTimeout(() => done({ width: null, height: null, duration: null }), timeoutMs);
    v.preload = "metadata";
    v.muted = true;
    v.onloadedmetadata = () => {
      const d = v.duration;
      done({
        width: v.videoWidth || null,
        height: v.videoHeight || null,
        duration: isFinite(d) && d > 0 ? d : null,
      });
    };
    v.onerror = () => done({ width: null, height: null, duration: null });
    v.src = url;
  });
}

/** Do a file's first 12 bytes say it is a photo: JPEG, PNG, GIF, WebP, or
 *  a still in an MP4's clothes (HEIC, AVIF)? */
export function isPhoto(head: Uint8Array): boolean {
  const text = String.fromCharCode(...head.subarray(0, 12));
  if (text.startsWith("\u00ff\u00d8\u00ff") || text.startsWith("\u0089PNG") || text.startsWith("GIF8")) return true;
  if (text.startsWith("RIFF") && text.slice(8) === "WEBP") return true;
  return text.slice(4, 8) === "ftyp" && /^(hei[cxms]|mif1|avif)$/.test(text.slice(8));
}

/** isPhoto of `file`; false when it can't be read within `timeoutMs`. */
function sniffPhoto(file: File, timeoutMs: number): Promise<boolean> {
  return new Promise((resolve) => {
    const timer = setTimeout(() => resolve(false), timeoutMs);
    const done = (photo: boolean) => {
      clearTimeout(timer);
      resolve(photo);
    };
    file
      .slice(0, 12)
      .arrayBuffer()
      .then(
        (b) => done(isPhoto(new Uint8Array(b))),
        () => done(false),
      );
  });
}

/** The header, the first bytes and the <video> element read `file` side by
 *  side, each within `timeoutMs`. */
export async function probeVideo(file: File, timeoutMs = 4000): Promise<VideoProbe> {
  const [header, element, photo] = await Promise.all([
    readVideoHeaderWithin(file, timeoutMs),
    probeElement(file, timeoutMs),
    sniffPhoto(file, timeoutMs),
  ]);
  return {
    width: element.width,
    height: element.height,
    duration: header?.duration ?? element.duration,
    picture: pictureOf(header),
    tracks: header && { video: header.videoTracks, sound: header.soundTracks },
    photo,
  };
}

/** A frame taller than wide: 16:9 would only add bars. */
export function isPortrait(p: VideoProbe | null): boolean {
  return Boolean(p?.width && p?.height && p.height > p.width * 1.05);
}
