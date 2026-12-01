/**
 * A video picked outside "Neues Video" for a new start: "Anderes Video
 * wählen" on the Projects tile of a video the server refused (no sound
 * track, too long, unreadable …) opens the chooser right there (within
 * the tap, which a browser requires), then goes to /app/new, where the
 * start screen takes the file as if it had been picked there (the checks,
 * then "Untertitel wählen" for it). No imports: Projects stays light.
 */

/** How long a handed-over file waits for the start screen (a navigation
 *  that didn't happen must not start an upload much later). */
const KEEP_MS = 60_000;

let handed: { file: File; at: number } | null = null;

/** Hand `file` to the start screen that opens next. */
export function handOver(file: File, now = Date.now()): void {
  handed = { file, at: now };
}

/** The handed-over file, once (null when none, or it waited too long). */
export function takeHandedOver(now = Date.now()): File | null {
  const h = handed;
  handed = null;
  return h && now - h.at <= KEEP_MS ? h.file : null;
}
