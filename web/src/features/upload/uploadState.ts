/**
 * The in-memory state of this page's uploads (split out of
 * ./uploadManager in UX12): live progress, which uploads wait for "Let's
 * go", the paywall a refused upload asks for, local thumbnails. Screens
 * that only show cards / tiles / the paywall import this — not the upload
 * code and its stores.
 */
import { useSyncExternalStore } from "react";
import type { Paywall } from "@/lib/account";
import type { SentBytes } from "@/lib/chunkedUpload";
import type { VideoPicture } from "@/lib/mp4Header";
import type { LastUsedPrefs } from "@/features/start/lastUsed";
import type { PresetId } from "@/features/start/presets.legacy";
import type { Gate } from "./gate";
import type { SettingsSource } from "./settings";

/** How an upload ended: its job exists (also when a cancel came too
 *  late), it was cancelled before POST /jobs, or it failed (its record
 *  says why). */
export type EndHow = "created" | "failed" | "cancelled";

/** The start screen's part of an upload (uploadManager StartOpts): its
 *  gate, the length and picture read at the pick and its callbacks. */
export type StartPart = {
  gate: Gate;
  duration?: number | null;
  picture?: VideoPicture | null;
  onCard?(tempId: string): void;
  onSettingsRead?(): void;
  onStarting?(): void;
  onCreated?(jobId: string): void;
  onEnd?(jobId: string | null, how: EndHow): void;
};

/** What a failed upload of this page needs to go again without asking
 *  for the file ("Try again", UX12). */
export type Retry = {
  file: File;
  settings: SettingsSource;
  preset: PresetId | null;
  /** "any": picked with the unfiltered iOS input (lib/uploadResume). */
  source?: "any";
  /** Started on the start screen: "Try again" on its Projects tile goes
   *  on with the same gate and callbacks (the last used choices are
   *  written when its POST /jobs goes out) and keeps the frame. */
  start?: StartPart;
  /** The start screen's choices, gone on without it (uploadManager
   *  StartOpts.lastUsed): remembered when its POST /jobs goes out. */
  lastUsed?: LastUsedPrefs;
  /** The File can't be read any more ("file_gone"): nothing to try again
   *  with. Kept for what it is known by (its fingerprint was read). */
  gone?: boolean;
  /** Failed before "Let's go": its start holds the record's lock and the
   *  bytes (no other tab takes them on) until this is called — when it is
   *  tried again or given up (uploadControls). */
  release?: () => void;
};

/** Does the browser ask before it leaves a page that uploads (uploadManager)?
 *  Not once the account is gone (features/settings/leaveAccount): its uploads
 *  need a moment to stop, and whoever then stays is stuck. */
export const unload = { asks: true };

export const retries = new Map<string, Retry>();
/** Cancel (UX12): the abort of each running upload of this page. */
export const controllers = new Map<string, AbortController>();

export type LiveUpload = {
  /** The upload's temporary id (upl-…). */
  id: string;
  /** 0–100. */
  pct: number;
  /** Continues an interrupted upload of the same file. */
  resuming: boolean;
  /** The file is stored and POST /jobs went out: no cancel any more. */
  starting?: boolean;
  /** Waiting for the connection: it continues by itself. */
  paused?: boolean;
  /** Waiting for the file itself: it is still in the cloud. */
  slowRead?: boolean;
  /** The bytes are stored (R2): POST /jobs waits for the gate, or went
   *  out (`starting`). */
  uploaded?: boolean;
};

export const live = new Map<string, LiveUpload>();
// Uploads whose POST /jobs waits for "Let's go" (./gate, D1): from the
// pick until the gate opens or the upload is given up (cancelled, or a
// failed one removed or tried again). A failure keeps the mark: Projects
// still sends the user back to the start screen, not to "Try again".
// A new set per change (useAwaitingGoIds hands it out as a snapshot).
let awaitingGo: ReadonlySet<string> = new Set<string>();
const NONE_AWAITING: ReadonlySet<string> = new Set<string>();
const subs = new Set<() => void>();
let paywall: Paywall | null = null;
// A new object per change (useSyncExternalStore compares snapshots).
let version = 0;

export function emit(): void {
  version++;
  subs.forEach((f) => f());
}

export function subscribe(cb: () => void): () => void {
  subs.add(cb);
  return () => {
    subs.delete(cb);
  };
}

/** The live state of an upload, or null (not uploading in this page). */
export function getLiveUpload(id: string): LiveUpload | null {
  return live.get(id) ?? null;
}

// What each running upload reported last, up to five times a second. Apart
// from `live`, whose readers draw anew with every change of it: only the
// time left reads the bytes, once a second (./useUploadLeft).
const bytes = new Map<string, SentBytes>();

export function noteBytes(id: string, b: SentBytes | null): void {
  if (b) bytes.set(id, b);
  else bytes.delete(id);
}

/** The bytes upload `id` reported last, or null (none on their way yet, or
 *  not uploading in this page). */
export function sentBytes(id: string): SentBytes | null {
  return bytes.get(id) ?? null;
}

/** Uploads running in this page. */
export function getLiveUploads(): LiveUpload[] {
  return [...live.values()];
}

export function useLiveUpload(id: string): LiveUpload | null {
  return useSyncExternalStore(
    subscribe,
    () => live.get(id) ?? null,
    () => null,
  );
}

/** Any upload running in this page: closing it would stop them. */
export function useUploadsRunning(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => live.size > 0,
    () => false,
  );
}

/** Does upload `id` wait for "Let's go"? (Also after it failed.) */
export function isAwaitingGo(id: string): boolean {
  return awaitingGo.has(id);
}

export function useAwaitingGo(id: string): boolean {
  return useSyncExternalStore(subscribe, () => awaitingGo.has(id), () => false);
}

/** The uploads of this page that wait for "Let's go" (Projects: nothing
 *  is processed until then). */
export function useAwaitingGoIds(): ReadonlySet<string> {
  return useSyncExternalStore(subscribe, () => awaitingGo, () => NONE_AWAITING);
}

export function setAwaitingGo(id: string, on: boolean): void {
  if (awaitingGo.has(id) === on) return;
  const next = new Set(awaitingGo);
  if (on) next.add(id);
  else next.delete(id);
  awaitingGo = next;
  emit();
}

export function getPaywall(): Paywall | null {
  return paywall;
}

export function setPaywall(pw: Paywall | null): void {
  paywall = pw;
  emit();
}

export function dismissPaywall(): void {
  paywall = null;
  emit();
}

export function usePaywall(): Paywall | null {
  return useSyncExternalStore(subscribe, () => paywall, () => null);
}

/** For tests: how often the state changed. */
export function _version(): number {
  return version;
}

// ── local thumbnails ─────────────────────────────────────────────────
// A frame of the picked file (a <video> frame drawn to a canvas), shown
// on the tile while it uploads and until the server has its own. Memory
// only (object URLs); none when the browser can't decode the file (a
// generic tile then, §1.7 row 5).
const thumbs = new Map<string, string>();
// Frames still being grabbed, by the upload they are for. The id follows
// the upload to its job (moveThumb) or to its retry (takeThumb); a frame
// whose upload went meanwhile (setThumb) is let go when it comes.
type Coming = { id: string; url: Promise<string | null> };
const coming = new Map<string, Coming>();
// Each frame's shape, by its URL (grabFrame notes it before it hands the
// URL out): wider than high. The Vorschau of a landscape original takes
// its frame from it before the analysis made the filmstrip.
const wideFrames = new Map<string, boolean>();

export function useLocalThumb(id: string): string | null {
  return useSyncExternalStore(subscribe, () => thumbs.get(id) ?? null, () => null);
}

/** Frame `url` (an object URL of grabFrame) is `w` × `h` px. */
export function noteFrameSize(url: string, w: number, h: number): void {
  if (w > 0 && h > 0) wideFrames.set(url, w > h);
}

/** Whether `url`'s frame is wider than high (null: not known). */
export function frameIsWide(url: string | null): boolean | null {
  return url ? (wideFrames.get(url) ?? null) : null;
}

/** Whether `id`'s local frame is wider than high (null: no frame here,
 *  or its shape unknown). */
export function useLocalWide(id: string): boolean | null {
  return frameIsWide(useLocalThumb(id));
}

function revoke(url: string): void {
  URL.revokeObjectURL(url);
  wideFrames.delete(url);
}

/** The thumbnail of `id` once the frame being grabbed comes. */
export function setThumbWhenReady(id: string, url: Promise<string | null>): void {
  const c: Coming = { id, url };
  coming.set(id, c);
  void url.then(
    (u) => {
      if (coming.get(c.id) !== c) return;
      coming.delete(c.id);
      if (u) setThumb(c.id, u);
    },
    () => {
      if (coming.get(c.id) === c) coming.delete(c.id);
    },
  );
}

export function setThumb(id: string, url: string | null): void {
  // (A frame still on its way for this upload is let go when it comes.)
  const c = coming.get(id);
  if (c) {
    coming.delete(id);
    void c.url.then((u) => u && revoke(u), () => {});
  }
  const old = thumbs.get(id);
  if (old && old !== url) revoke(old);
  if (url) thumbs.set(id, url);
  else thumbs.delete(id);
  emit();
}

/** The job was created: its tile keeps the upload's thumbnail. */
export function moveThumb(from: string, to: string): void {
  const c = coming.get(from);
  if (c) {
    coming.delete(from);
    c.id = to;
    coming.set(to, c);
  }
  const url = thumbs.get(from);
  if (!url) return;
  thumbs.delete(from);
  thumbs.set(to, url);
  emit();
}

/** Takes `id`'s thumbnail (or the frame still on its way) without
 *  revoking it: "Try again" hands it to the new upload. */
export function takeThumb(id: string): Promise<string | null> {
  const c = coming.get(id);
  if (c) {
    coming.delete(id);
    return c.url;
  }
  const url = thumbs.get(id) ?? null;
  if (url) {
    thumbs.delete(id);
    emit();
  }
  return Promise.resolve(url);
}
