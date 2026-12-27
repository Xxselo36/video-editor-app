"use client";
/**
 * The export's files (the Vorschau's done state, also right after the
 * editor's export) and sharing the main one through the share sheet
 * (../share.ts): "Teilen" and the platform tiles (plan D21).
 *
 * iOS opens the share sheet only from a tap with no await before
 * navigator.share(): the file is fetched ahead and shared from the tap.
 *
 *   off        this device doesn't save through the share sheet, or the
 *              file is too big for it (share.ts shareCap): the caller
 *              offers Download
 *   idle       nothing fetched yet, or the fetch ahead waits while the
 *              video plays: a tap fetches it (on from where it stopped)
 *   preparing  fetching ("Preparing… 42 %": `progress`, null while the
 *              size is unknown); a failed try is followed by two more
 *              (2 s, then 6 s later), each going on from where the last
 *              one stopped (FileFetch). A try only starts while the page
 *              is in view (iOS cuts a hidden page's requests), and one
 *              that brought part of the file, or that the page went out
 *              of view in, isn't counted: it goes on
 *   ready      fetched: a tap opens the share sheet
 *   failed     the fetch failed three times, or the browser can't share
 *              this file: the caller offers Download with a note
 *
 * `prefetch`: fetch ahead (the Vorschau as prefetchAhead says: an export
 * finished during the visit or handed over by the editor's export), once
 * its frame has its picture, and not while its video plays (a fetch ahead
 * that started holds then, the
 * video comes first). A tap on "idle" or "preparing" asks for the file,
 * then shares it if it is in while the browser still counts that tap
 * (TAP_COUNTS_MS; else the next tap shares, and `late` says so until
 * then: the Vorschau says "tap again"). Nothing
 * downloads by itself (the owner's
 * iPhone, 2026-11: the download landed in Files instead of Photos): a
 * share the user closed, or one while a sheet is open, leaves the file
 * ready for the next tap;
 * one the browser refused although it counted the tap (Chromium over
 * its 50 MiB), or couldn't read, fails; a tap while a share is still
 * open does nothing.
 */
import { useEffect, useRef, useState } from "react";
import type { TFn } from "@/i18n";
import { track } from "@/lib/analytics";
import { fileUrl, useMediaReady } from "@/lib/api";
import { formatPct } from "@/lib/percent";
import type { JobStatus } from "@/features/jobs/types";
import { FileFetch, RETRY_WAITS_MS, shareFile, shareMode, waitToRetry, type OnProgress, type PageVisibility } from "../share";

export type ExportFile = { format: string; bytes: number | null };

/** One file per distinct format (the bonus clips are job.hook_clips);
 *  `primary` the main one. A server before UX11 lists outputs only. */
export function exportFiles(job: Pick<JobStatus, "downloads" | "outputs">): {
  all: ExportFile[];
  primary: ExportFile | undefined;
} {
  const all = job.downloads?.length
    ? job.downloads
    : (job.outputs ?? ["primary"]).filter((f) => !f.startsWith("hook_")).map((f) => ({ format: f, bytes: null }));
  return { all, primary: all.find((d) => d.format === "primary") ?? all[0] };
}

/** GET /download of one of the export's files; name=v2: the backend
 *  names it after the project (UX11). v: the export's generation
 *  (renders_ok, as /watch?v=): every export's link is its own, so no
 *  browser answers it with an earlier export's from its cache (the
 *  backend ignores it). */
export function downloadHref(job: Pick<JobStatus, "id" | "renders_ok" | "download_token">, format: string): string {
  return fileUrl(job.id, "download", job.download_token, { format, name: "v2", v: job.renders_ok ?? 0 });
}

/** navigator.connection's hints (Chromium only). */
export type Connection = { saveData?: boolean; type?: string };

/** Whether the Vorschau fetches the export before the tap (D21): only one
 *  that finished while the page was open (or that the editor's export
 *  just handed over), and not on a connection that
 *  says it is metered (Data Saver, mobile data: Chromium on Android says
 *  so): the file can be large. A browser that says nothing about its
 *  connection still fetches it: Safari and every iOS browser have no
 *  navigator.connection. The share sheet must open inside the tap with
 *  the file ready, and the creator just exported this video to share it.
 *  (The Vorschau also waits for its frame's picture and holds the fetch
 *  while its video plays: PreviewScreen.) */
export function prefetchAhead(finishedHere: boolean, connection: Connection | undefined): boolean {
  return finishedHere && !connection?.saveData && connection?.type !== "cellular";
}

export type ShareState = "off" | "idle" | "preparing" | "ready" | "failed";

/** A ShareSession's state: how much of the file is here while it is
 *  fetched (whole percent / 100; null: unknown). `late`: ready after a
 *  tap asked for it, too late to share from that tap (needsSecondTap). */
export type Prepared = { state: "preparing" | "ready" | "failed"; progress: number | null; late?: boolean };

export type ShareSessionOptions = {
  /** One try at the file, on from where the last one stopped (FileFetch.next of the export's link). */
  load: (signal: AbortSignal, onProgress: OnProgress) => Promise<File>;
  /** Bytes of the file kept for the next try (FileFetch.progress.loaded). */
  kept?: () => number;
  /** Ends the session and its tries (the export changed, the page went). */
  signal: AbortSignal;
  onChange: (p: Prepared) => void;
  /** navigator (share, userActivation); tests pass their own. */
  nav?: Partial<Pick<Navigator, "share" | "userActivation">>;
  /** document's visibility (waitToRetry); tests pass their own. */
  page?: PageVisibility;
  /** The share sheet handed the file on (saved, or sent to an app). */
  onShared?: () => void;
  /** The waits before the second and third try. */
  waits?: readonly number[];
  /** The clock of ask() (performance.now()); tests pass their own. */
  now?: () => number;
};

/** How long after a tap the browser still counts it (transient user
 *  activation: 5 s in WebKit and Chromium): a tap's fetch shares the
 *  file by itself only when it is in by then. */
export const TAP_COUNTS_MS = 5_000;

/** The file a tap asked for at `askedAt` came in `now`: too late to share
 *  from that tap (the browser counts it no more, or says nothing about
 *  it: Safari before 16.4), so the next tap shares. */
export function needsSecondTap(askedAt: number, now: number, active: boolean | undefined): boolean {
  return now - askedAt >= TAP_COUNTS_MS || !active;
}

/** Why a try was stopped by hold(): a pause, not a failure. */
const HELD = "held";

/**
 * One export's file for the share sheet (useShareFile, plain TS so the
 * tests drive it): fetched by `load` in tries, three failed ones at most
 * (not counted: a try stopped by hold(), which goes on when the hold
 * ends, and one cut short — it brought part of the file, or the page
 * went out of view — which goes on once the page is in view), its
 * progress told in whole percent (onChange at most once each); then
 * shared from a tap. While a share is open a tap does nothing: a second
 * navigator.share() would cancel the first one's reading of the file in
 * WebKit, and neither sheet would open.
 */
export class ShareSession {
  private readonly o: ShareSessionOptions;
  private file: File | null = null;
  private sharing = false;
  private now: Prepared = { state: "preparing", progress: null };
  /** When a tap asked for the file (ask), by the clock; null: none did. */
  private askedAt: number | null = null;
  private held = false;
  private attempt: AbortController | null = null;
  private resume: (() => void) | null = null;

  constructor(o: ShareSessionOptions) {
    this.o = o;
  }

  /** Ready or failed: nothing more to fetch for this export. */
  get settled(): boolean {
    return this.now.state !== "preparing";
  }

  private set(p: Prepared) {
    // An ended session tells nothing more (a share still open as it ended
    // settles later): the page may run a new one for the same export.
    if (this.o.signal.aborted) return;
    if (p.state === this.now.state && p.progress === this.now.progress) return;
    this.now = p;
    this.o.onChange(p);
  }

  /** Stop the fetch where it is (`on`: the video plays) or go on from
   *  there (a try stopped meanwhile is not a failure). */
  hold(on: boolean): void {
    if (this.held === on) return;
    this.held = on;
    if (on) this.attempt?.abort(HELD);
    else {
      this.resume?.();
      this.resume = null;
    }
  }

  /** A tap asked for the file at `at` (it fetches): shared at once if it
   *  is in within TAP_COUNTS_MS of that tap and the browser still counts
   *  it (a quick fetch; a later gesture, a play or a key, doesn't). */
  ask(at: number = this.clock()): void {
    this.askedAt = at;
  }

  private clock(): number {
    return (this.o.now ?? (() => performance.now()))();
  }

  /** Until the page is in view (iOS cuts the requests of a page in the
   *  background); rejects when the session ends. */
  private visible(): Promise<void> {
    const page = this.o.page ?? globalThis.document;
    if (!page?.hidden) return Promise.resolve();
    return waitToRetry(0, this.o.signal, page);
  }

  /** Until no hold is on; rejects when the session ends. */
  private unheld(): Promise<void> {
    const { signal } = this.o;
    if (signal.aborted) return Promise.reject(signal.reason);
    if (!this.held) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const end = () => reject(signal.reason);
      signal.addEventListener("abort", end, { once: true });
      this.resume = () => {
        signal.removeEventListener("abort", end);
        resolve();
      };
    });
  }

  /** Fetch the file. `byTap`: a tap asked for it (ask()). */
  async start(byTap = false): Promise<void> {
    if (byTap) this.ask();
    const { load, signal, nav = globalThis.navigator, waits = RETRY_WAITS_MS, kept = () => 0 } = this.o;
    const page = this.o.page ?? globalThis.document;
    const onProgress: OnProgress = (loaded, total) => {
      const pct = total ? Math.min(100, Math.floor((loaded / total) * 100)) : null;
      this.set({ state: "preparing", progress: pct === null ? null : pct / 100 });
    };
    for (let failures = 0; ; ) {
      try {
        await this.unheld();
        await this.visible();
      } catch {
        return;
      }
      if (signal.aborted) return;
      if (this.held) continue;
      const ctrl = new AbortController();
      const end = () => ctrl.abort(signal.reason);
      signal.addEventListener("abort", end, { once: true });
      this.attempt = ctrl;
      // Cut short: the page went out of view during the try (iOS cuts its
      // requests), or the try brought part of the file (kept for the next).
      let hid = false;
      const seen = () => {
        if (page?.hidden) hid = true;
      };
      page?.addEventListener("visibilitychange", seen);
      const before = kept();
      let cut = false;
      try {
        this.file = await load(ctrl.signal, onProgress);
        const at = this.askedAt;
        const late = at !== null && needsSecondTap(at, this.clock(), nav?.userActivation?.isActive);
        this.set({ state: "ready", progress: null, ...(late ? { late } : {}) });
        if (at !== null && !late) this.tap();
        return;
      } catch {
        if (signal.aborted) return;
        if (ctrl.signal.reason === HELD) continue;
        cut = hid || !!page?.hidden || kept() > before;
        if (!cut) failures++;
      } finally {
        signal.removeEventListener("abort", end);
        page?.removeEventListener("visibilitychange", seen);
        this.attempt = null;
      }
      if (failures > waits.length) {
        track("share_failed", { step: "fetch" });
        this.set({ state: "failed", progress: null });
        return;
      }
      try {
        await waitToRetry(cut ? waits[0] ?? 0 : waits[failures - 1], signal, this.o.page);
      } catch {
        return;
      }
    }
  }

  /** A tap on "ready": the share sheet, synchronously (iOS opens it only
   *  from the tap itself). A refusal of the file itself fails it. */
  tap(): void {
    const f = this.file;
    if (!f || this.now.state !== "ready" || this.sharing) return;
    this.sharing = true;
    const nav = this.o.nav ?? globalThis.navigator;
    // Read before share() uses the activation up. A browser without
    // userActivation (Safari before 16.4) is in the tap itself here.
    const counted = nav?.userActivation ? nav.userActivation.isActive : true;
    void shareFile(f, nav).then((outcome) => {
      this.sharing = false;
      if (outcome === "shared") {
        track("share_used", { bytes: f.size });
        if (!this.o.signal.aborted) this.o.onShared?.();
      }
      if (outcome !== "failed" && !(outcome === "denied" && counted)) return;
      track("share_failed", { step: "share" });
      this.file = null;
      this.set({ state: "failed", progress: null });
    });
  }
}

/** Up to this size an export is fetched before the tap; a bigger one only
 *  when asked for (it is held in the page's memory). */
export const PREFETCH_MAX_BYTES = 250 * 1024 * 1024;

const BIG_TRY = "cleocuts.share.big";
/** The big export this tab was holding when its page went down, if any. */
export function readBigTry(): string | null {
  try {
    const key = sessionStorage.getItem(BIG_TRY);
    sessionStorage.removeItem(BIG_TRY);
    return key;
  } catch {
    return null;
  }
}
/** Noted while a big file is held: a page iOS ends for its memory is
 *  loaded again and finds the note (readBigTry), one that is left or
 *  reloaded takes it back. Returns the taking back. */
export function noteBigTry(key: string): () => void {
  const back = () => {
    window.removeEventListener("pagehide", back);
    try {
      sessionStorage.removeItem(BIG_TRY);
    } catch {
      /* no storage: nothing noted */
    }
  };
  try {
    sessionStorage.setItem(BIG_TRY, key);
  } catch {
    /* as above */
  }
  window.addEventListener("pagehide", back);
  return back;
}

/** The share button's label while the file comes in: "Preparing… 42 %"
 *  (`progress` 0..1), "Preparing…" while its size is unknown. */
export function preparingLabel(t: TFn, lang: string, progress: number | null): string {
  return progress === null ? t("app.done.preparing") : t("app.done.preparingPct", { pct: formatPct(progress * 100, lang) });
}

export function useShareFile(
  job: Pick<JobStatus, "id" | "renders_ok" | "download_names" | "download_token">,
  file: ExportFile | undefined,
  { on, prefetch, onShared }: { on: boolean; prefetch: boolean; onShared?: () => void },
): {
  state: ShareState;
  progress: number | null;
  /** Ready after a tap asked for it, too late to share from that tap
   *  (needsSecondTap), and not tapped since: the next tap shares. */
  late: boolean;
  /** A tap: shares when ready, else asks for the file. Its time (performance.now()). */
  share: () => number;
} {
  const mediaReady = useMediaReady();
  const jobId = job.id;
  const gen = job.renders_ok ?? 0;
  const format = file?.format ?? "primary";
  const bytes = file?.bytes ?? null;
  const name = job.download_names?.[format] ?? "video.mp4";
  const href = downloadHref(job, format);
  // One fetch per export and format (a new export starts over).
  const key = `${jobId}:${gen}:${format}`;
  // A big file the page went down with (its memory) isn't tried again.
  const big = bytes !== null && bytes > PREFETCH_MAX_BYTES;
  const [gaveOut] = useState(() => (typeof window === "undefined" ? null : readBigTry()));
  const usable = on && file !== undefined && shareMode(file.bytes) === "share" && gaveOut !== key;
  // The export a tap asked to fetch, and when (performance.now(): the
  // share sheet opens by itself only while the browser counts that tap).
  const [tap, setTap] = useState<{ key: string; at: number } | null>(null);
  const askedAt = tap?.key === key ? tap.at : null;
  const asked = askedAt !== null;
  const live = usable && mediaReady;
  // Fetch now; else not yet, or held where it is (`prefetch` turned off
  // again: the Vorschau's video plays). A tap's fetch is never held.
  const go = (prefetch && !big) || asked;
  const want = live && go;
  const [prep, setPrep] = useState<(Prepared & { key: string }) | null>(null);
  const told = useRef(onShared);
  useEffect(() => {
    told.current = onShared;
  });
  useEffect(() => {
    if (!big || !live || !asked) return;
    return noteBigTry(key);
  }, [big, live, asked, key]);
  const session = useRef<{ key: string; s: ShareSession; ctrl: AbortController } | null>(null);
  const mine = prep?.key === key ? prep : null;
  const result = mine && mine.state !== "preparing" ? mine.state : null;
  const state: ShareState = !usable ? "off" : (result ?? (want ? "preparing" : "idle"));
  const progress = state === "preparing" && mine ? mine.progress : null;
  // The late tap a later tap answered (its askedAt): "tap again" is said.
  const [answered, setAnswered] = useState<number | null>(null);
  const late = state === "ready" && !!mine?.late && askedAt !== null && answered !== askedAt;

  // The session ends with its export, when sharing goes off, and with the
  // page; what it fetched goes with it (a new one for the same export
  // starts from "preparing", not from the old one's ready or failed).
  useEffect(() => {
    if (!live) return;
    return () => {
      const cur = session.current;
      if (cur?.key !== key) return;
      cur.ctrl.abort();
      session.current = null;
      setPrep((p) => (p?.key === key ? null : p));
    };
  }, [live, key]);

  // Started when first wanted; held while not, and on again when wanted.
  useEffect(() => {
    if (!live) return;
    const cur = session.current?.key === key ? session.current : null;
    if (!go) {
      cur?.s.hold(true);
      return;
    }
    if (cur) {
      if (askedAt !== null) cur.s.ask(askedAt);
      cur.s.hold(false);
      return;
    }
    const ctrl = new AbortController();
    const fetcher = new FileFetch(href, name, bytes);
    const s = new ShareSession({
      load: (signal, onProgress) => fetcher.next(signal, onProgress),
      kept: () => fetcher.progress.loaded,
      signal: ctrl.signal,
      onChange: (p) => setPrep({ ...p, key }),
      onShared: () => told.current?.(),
    });
    session.current = { key, s, ctrl };
    if (askedAt !== null) s.ask(askedAt);
    void s.start();
  }, [live, go, askedAt, key, href, name, bytes]);

  const share = () => {
    const at = performance.now();
    if (state === "ready") {
      if (late) setAnswered(askedAt);
      if (session.current?.key === key) session.current.s.tap();
    } else if (state === "idle" || state === "preparing") setTap({ key, at });
    return at;
  };

  return { state, progress, late, share };
}
