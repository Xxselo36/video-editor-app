/**
 * A picked file that is gone: deleted, moved, saved again, its card or
 * drive pulled out. The page keeps the File all the same, and a request
 * that sends it fails like one whose connection dropped, which an upload
 * waits out for as long as the page lives. So an upload that keeps failing
 * without an answer asks the file itself.
 *
 * What browsers say (tried Dec 2026): Chromium reads 0 bytes of a deleted
 * file and refuses a changed one (NotReadableError); WebKit answers
 * NotFoundError, but NotReadableError also while the device is offline, so
 * nobody is asked then.
 */
import { ApiError } from "@/lib/api";

/** The second look, a moment later: a drive that wakes up, an app that has
 *  the file open. */
export const LOOK_AGAIN_MS = 3_000;
/** A read without an answer (a hanging network drive, a file that comes
 *  from the cloud): not known to be gone. */
export const READ_WITHIN_MS = 10_000;

const offline = () => typeof navigator !== "undefined" && navigator.onLine === false;

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const end = () => {
      clearTimeout(t);
      signal?.removeEventListener("abort", end);
      resolve();
    };
    const t = setTimeout(end, ms);
    signal?.addEventListener("abort", end, { once: true });
  });
}

/** One byte of `file` at `at` can't be read now. */
async function unreadable(file: Blob, at: number): Promise<boolean> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const read = file.slice(at, at + 1).arrayBuffer();
    const late = new Promise<null>((r) => (timer = setTimeout(r, READ_WITHIN_MS, null)));
    const got = await Promise.race([read, late]);
    return got !== null && got.byteLength === 0;
  } catch {
    return true;
  } finally {
    clearTimeout(timer);
  }
}

/** `file` can't be read at `at` (an offset inside it), neither now nor a
 *  moment later. False while offline, for an answer that doesn't come, and
 *  once `signal` is aborted. */
export async function fileIsGone(file: Blob, at = 0, signal?: AbortSignal): Promise<boolean> {
  if (offline() || !(await unreadable(file, at)) || offline()) return false;
  await wait(LOOK_AGAIN_MS, signal);
  return !signal?.aborted && !offline() && (await unreadable(file, at)) && !offline() && !signal?.aborted;
}

/** Why the upload ends then: the way on is the same video, picked again. */
export const fileGoneError = (): ApiError => new ApiError(0, "file_gone", { code: "file_gone", params: {} });
