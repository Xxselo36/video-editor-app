/**
 * Cancel and "Try again" of an upload (UX12, v2 Projects tiles; the start
 * screen's X and "Try again", D2). Its own module: only screens with
 * those controls import it.
 */
import { recordUploadWaiting, removeUploadRecord } from "./records";
import type { SettingsSource } from "./settings";
import { startUpload, type StartOpts } from "./uploadManager";
import { controllers, live, retries, setAwaitingGo, setThumb, takeThumb } from "./uploadState";
import type { LastUsedPrefs } from "@/features/start/lastUsed";
import type { PresetId } from "@/features/start/presets.legacy";
import { runningUploads } from "@/lib/uploadLock";

/** The upload of record `id` runs in another tab, or that tab's start
 *  keeps it after a failure before "Let's go" (its Web Lock): its record
 *  is not this tab's to remove or to upload again. */
export async function runsElsewhere(id: string): Promise<boolean> {
  if (controllers.has(id) || live.has(id) || retries.has(id)) return false;
  return Boolean((await runningUploads())?.has(id));
}

/** This page still has the File of the failed upload `id` ("Try again"
 *  goes at once; else the file is picked again: also one that can't be
 *  read any more). */
export function canRetryInPlace(id: string): boolean {
  return retries.has(id) && !retries.get(id)!.gone;
}

/**
 * Cancel an upload: the request stops, the multipart upload is aborted on
 * the server (abortResumable) and its record goes. A failed upload is
 * just removed (its resume record too: the user gave it up). Also one
 * waiting for "Let's go": no job, and the server deletes the stored file.
 * False when it wasn't cancelled: its POST /jobs is out, or it runs in
 * another tab.
 */
export async function cancelUpload(id: string): Promise<boolean> {
  // POST /jobs went out: the job may exist and can't be stopped — the
  // record stays (the tile no longer offers Cancel) — unless it waits
  // for the connection: then Cancel stops the waiting.
  const cur = live.get(id);
  if (cur?.starting && !cur.paused) return false;
  const ctl = controllers.get(id);
  const retry = retries.get(id);
  if (!ctl && !retry && (await runsElsewhere(id))) return false;
  retries.delete(id);
  retry?.release?.();
  setThumb(id, null);
  removeUploadRecord(id);
  setAwaitingGo(id, false);
  if (ctl) {
    // uploadJob sees the abort, aborts the multipart upload and forgets
    // the record itself.
    ctl.abort();
    return true;
  }
  if (retry) {
    try {
      const { abortResumable } = await import("@/lib/chunkedUpload");
      await abortResumable({ file: retry.file });
    } catch {
      /* the bucket's lifecycle rule aborts it anyway */
    }
  }
  return true;
}

/** "Try again" with the File this page still has: a new upload of the
 *  same file, which resumes where the failed one stopped. With `opts`
 *  (the start screen's gate, length and callbacks), or without them for
 *  an upload the start screen started (its Projects tile: the same gate
 *  and callbacks go on), the new upload keeps the thumbnail too, unless
 *  `opts.thumb` brings another. False when the file isn't here any more
 *  (the caller asks for it). */
export function retryUpload(id: string, opts?: StartOpts): boolean {
  const r = retries.get(id);
  if (!r || r.gone) return false;
  retries.delete(id);
  r.release?.();
  removeUploadRecord(id);
  setAwaitingGo(id, false);
  const o: StartOpts | undefined = opts ?? r.start;
  if (!o) {
    setThumb(id, null);
    void startUpload(r.file, r.settings, r.preset, { source: r.source, lastUsed: r.lastUsed });
    return true;
  }
  // (The start screen draws its tiles with that frame: not revoked.)
  const thumb = o.thumb ?? takeThumb(id);
  if (o.thumb) setThumb(id, null);
  void startUpload(r.file, r.settings, r.preset, { ...o, source: r.source, thumb });
  return true;
}

/**
 * The start screen lets go of failed upload `id`, whose File can't be read
 * any more, so that the same video picked again goes on with it: like an
 * upload a reload stopped, its record stays (the choices, the tile) and so
 * do the parts stored. One of which nothing was stored just goes. "any"
 * when it was picked with the unfiltered iOS input: that one again.
 */
export function leaveForRepick(id: string): "any" | undefined {
  const r = retries.get(id);
  retries.delete(id);
  r?.release?.();
  setAwaitingGo(id, false);
  recordUploadWaiting(id, false);
  void import("@/lib/uploadResume")
    .then((m) => (r ? m.findRecord(r.file) : null))
    .catch(() => null)
    .then((stored) => {
      if (!stored) removeUploadRecord(id);
    });
  return r?.source;
}

/** "Try again" after a reload: the user picked `file` again (`source`
 *  "any": with the unfiltered iOS input). `lastUsed`: the start screen's
 *  choices of a video picked there (its record's), remembered when POST
 *  /jobs goes out. False (and nothing happens) while the upload still
 *  runs in another tab, or that tab's start keeps it (runsElsewhere). */
export async function retryUploadWith(
  id: string,
  file: File,
  settings: SettingsSource,
  preset: PresetId | null,
  source?: "any",
  lastUsed?: LastUsedPrefs,
): Promise<boolean> {
  if (await runsElsewhere(id)) return false;
  retries.get(id)?.release?.();
  retries.delete(id);
  removeUploadRecord(id);
  setThumb(id, null);
  void startUpload(file, settings, preset, { source, lastUsed });
  return true;
}
