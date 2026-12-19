/**
 * What the browser can tell about a picked video without uploading it:
 * its frame (rotation applied, as the <video> element shows it), its
 * length and its picture for the length cap. The length comes from the
 * file's MP4 / MOV header (lib/mp4Header: a few small reads, also when
 * this browser can't decode the video), else from the <video> element;
 * the picture (size and frame rate: GET /config's light rule) from the
 * header only. Null fields when it can't tell (a codec it doesn't decode
 * — ProRes, 10-bit HEVC — in a file that isn't MP4 / MOV); the server
 * decides anyway (UX6: it picks SmartCam from the real video).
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

/** The header and the <video> element read `file` side by side, each
 *  within `timeoutMs`. */
export async function probeVideo(file: File, timeoutMs = 4000): Promise<VideoProbe> {
  const [header, element] = await Promise.all([readVideoHeaderWithin(file, timeoutMs), probeElement(file, timeoutMs)]);
  return {
    width: element.width,
    height: element.height,
    duration: header?.duration ?? element.duration,
    picture: pictureOf(header),
  };
}

/** A frame taller than wide: 16:9 would only add bars. */
export function isPortrait(p: VideoProbe | null): boolean {
  return Boolean(p?.width && p?.height && p.height > p.width * 1.05);
}
