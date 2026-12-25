/**
 * The deployment's upload limits (GET /config, lib/config) read as the
 * server reads them, before any byte is sent: which limit a file breaks,
 * the length cap of its format (backend/length_cap.py), and whether there
 * are two such caps to speak of. The server checks again (init / presign +
 * POST /jobs) and its refusal names its own limit. Also what this browser
 * knows of a refused video, for the refusal's words (lib/errors). (What an
 * upload costs in minutes: lib/minutes.)
 *
 * Pure, and apart from the upload code (lib/chunkedUpload, a chunk of its
 * own): New video's card reads it too. Neither is in a page's first load,
 * and nothing that is should import this.
 */
import type { LightRule, Limits } from "@/lib/config";
import type { ErrorParams } from "@/lib/errors";
import type { VideoPicture } from "@/lib/mp4Header";

export type UploadLimitHit = {
  code: "file_too_large" | "picture_too_large" | "video_too_long" | "video_too_short";
  /** The refusal's params, as the backend sends them. */
  params: Record<string, number>;
};

const plain = (n: number) => Math.round(n * 100) / 100;

const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** GET /config's light rule, when it is one (a backend from before it
 *  sends none; anything malformed counts as none). */
function lightRule(limits: Limits): LightRule | null {
  const r = limits.light as Partial<LightRule> | null | undefined;
  if (!r || typeof r !== "object" || !num(r.max_short_side) || !num(r.max_fps)) return null;
  const max = r.max_seconds === null ? null : num(r.max_seconds) ? r.max_seconds : undefined;
  if (max === undefined) return null;
  return { max_seconds: max, max_short_side: r.max_short_side, max_fps: r.max_fps };
}

/** Did the browser read `picture` (its size and frame rate) at all? */
const known = (picture: VideoPicture | null | undefined): picture is VideoPicture =>
  Boolean(picture && picture.width > 0 && picture.height > 0 && picture.fps > 0);

/** Is `picture` within the light rule (backend/length_cap.py Picture.light:
 *  the short side and the frame rate rounded to a whole number, both
 *  known)? */
export function isLight(picture: VideoPicture | null | undefined, rule: LightRule): boolean {
  if (!known(picture)) return false;
  return Math.min(picture.width, picture.height) <= rule.max_short_side && Math.floor(picture.fps + 0.5) <= rule.max_fps;
}

/** The usual frame rates an export offers (backend/length_cap.py). */
const USUAL_FPS = [240, 120, 60, 30];

/** More pixels than the deployment takes, a frame or a second
 *  (backend/length_cap.py Picture.too_large): the refusal, with the frame
 *  rate that goes (`max_fps`) where one frame is small enough. null for any
 *  other, also for one the browser couldn't read: the server looks. */
function pictureTooLarge(limits: Limits, picture: VideoPicture | null | undefined): UploadLimitHit | null {
  const max = limits.picture;
  if (!max || !known(picture)) return null;
  const pixels = picture.width * picture.height;
  if (pixels <= max.max_pixels && pixels * picture.fps <= max.max_pixels_per_second) return null;
  const goes = pixels <= max.max_pixels ? USUAL_FPS.find((fps) => pixels * fps <= max.max_pixels_per_second) : undefined;
  return { code: "picture_too_large", params: goes ? { max_fps: goes } : {} };
}

/** The length cap (seconds; null: none) of a source with this picture:
 *  the light one when GET /config has the rule and the picture is
 *  within it, else max_seconds — also for every picture the browser
 *  couldn't read (the server's rule: unknown is heavy). */
export function lengthCap(limits: Limits, picture?: VideoPicture | null): number | null {
  const light = lightRule(limits);
  return light && isLight(picture, light) ? light.max_seconds : limits.max_seconds;
}

/** Both length caps in minutes, when a video in 1080p at 30 fps really may
 *  be longer than any other (CLEO_MAX_MINUTES_LIGHT above CLEO_MAX_MINUTES);
 *  null when one cap holds for all, or the deployment has none. */
export function twoLengths(limits: Limits): { light: number; other: number } | null {
  const light = lightRule(limits)?.max_seconds ?? null;
  const other = limits.max_seconds;
  return light !== null && other !== null && light > other ? { light: plain(light / 60), other: plain(other / 60) } : null;
}

/** Which limit a file breaks, if any (same rules as the backend: decimal
 *  GB; the largest picture; one second of slack for how containers round a
 *  length, 0.1 s under the minimum; the length cap of the source's format,
 *  lengthCap). `duration` null = the browser couldn't read it; the
 *  server probes. */
export function uploadLimitHit(
  size: number,
  duration: number | null,
  limits: Limits,
  picture?: VideoPicture | null,
): UploadLimitHit | null {
  if (size > limits.max_upload_bytes) {
    return { code: "file_too_large", params: { max_gb: plain(limits.max_upload_bytes / 1e9) } };
  }
  const tooLarge = pictureTooLarge(limits, picture);
  if (tooLarge) return tooLarge;
  const cap = lengthCap(limits, picture);
  if (duration !== null && cap !== null && duration > cap + 1) {
    return { code: "video_too_long", params: { max_minutes: plain(cap / 60) } };
  }
  if (duration !== null && limits.min_seconds > 0 && duration < limits.min_seconds - 0.1) {
    return { code: "video_too_short", params: { min_seconds: limits.min_seconds } };
  }
  return null;
}

// ── a refusal's words ────────────────────────────────────────────────

/** What the browser read of a video when it was picked. */
export type PickedVideo = { size: number; duration: number | null; picture?: VideoPicture | null };

/** An hour in 1080p at 30 fps as phones record it: up to 130 MB a minute
 *  (an iPhone on "Most Compatible"; half of that by default). */
const HOUR_1080P_BYTES = 7.8e9;

/**
 * The params of a refusal, this browser's own or the server's, with what
 * its words say of the video besides the limit (lib/errors): how long it is
 * (`length_seconds`) or how large (`size_bytes`), that one in 1080p at 30
 * fps may be longer (`light_minutes`: only when the lower of two caps
 * refused it), and that a whole hour of it fits the size cap (`hour_fits`:
 * only for a video known to be above it, and only where an hour is
 * allowed). Any other code's params stay as they are.
 */
export function refusalParams(code: string | null, params: ErrorParams, video: PickedVideo, limits: Limits): ErrorParams {
  if (code === "video_too_long") {
    if (video.duration === null) return params;
    const light = twoLengths(limits)?.light;
    const max = params.max_minutes;
    return {
      ...params,
      length_seconds: Math.round(video.duration),
      ...(light !== undefined && num(max) && max < light ? { light_minutes: light } : {}),
    };
  }
  if (code === "file_too_large") {
    const rule = lightRule(limits);
    const heavy = rule !== null && known(video.picture) && !isLight(video.picture, rule);
    const anHour = rule !== null && (rule.max_seconds === null || rule.max_seconds >= 3600);
    const max = params.max_gb;
    return {
      ...params,
      size_bytes: video.size,
      ...(heavy && anHour && num(max) && max * 1e9 >= HOUR_1080P_BYTES ? { hour_fits: true } : {}),
    };
  }
  return params;
}
