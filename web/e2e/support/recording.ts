/**
 * A recording as a phone writes it: its header (length, picture, frame
 * rate; 1080p at 30 fps, held upright), and zeros where the pictures would
 * be. Enough for all the browser reads of a picked video before its upload
 * (lib/mp4Header), at any length; the stub's clips are for what follows.
 */
import { headerMovie, sttsFor } from "../../src/lib/__tests__/mp4Fixtures";

/** 4K at 60 fps: over GET /config's light rule. */
export const UHD60 = { width: 3840, height: 2160, fps: 60 };

export function recording(minutes: number, { width = 1920, height = 1080, fps = 30, media = 4000 } = {}): Buffer {
  const seconds = minutes * 60;
  const video = { kind: "video" as const, width, height, rotation: 90 as const, ...sttsFor(seconds, fps) };
  return Buffer.from(headerMovie({ duration: seconds * 600, tracks: [video, { kind: "sound" }], media }));
}

/** It, as the file chooser hands it over. */
export const mov = (name: string, buffer: Buffer) => ({ name, mimeType: "video/quicktime", buffer });
