"use client";
/**
 * The v2 editor's edit document (UX8): GET /jobs/{id}/doc
 * (state/docFetch.ts), the store with its undo history, and the
 * autosave (state/docSave.ts).
 *
 *   loading   the request runs (the Text tab shows a skeleton)
 *   none      no doc: a job analysed before UT3 (404 no_doc) or the
 *             request failed — the Text tab falls back to the sentence
 *             transcript of UX7 (v1 semantics, /phrases autosave)
 *   ready     store + autosave; `conflict` after a 409 stale_rev
 *
 * Every doc change hands the caption source (state/doc.ts
 * captionSource: units and sentences without hidden words) to the
 * editor page, which feeds the preview and — until UT4 renders from the
 * doc — the render payload and the legacy /phrases save.
 *
 * Changes the server doesn't have stay on this device
 * (session/unsavedDoc.ts, journeys-2): written with every edit (at most
 * every COPY_MS: a Vorschau in another window holds Fertigstellen while
 * it is on its way), when a save turns retrying, failed or conflict,
 * when the editor closes with some unsent (before reopening or the
 * Vorschau's Fertigstellen go on, pendingSaves) and when the page hides
 * or goes away; dropped once the server has everything. A session only
 * ever drops the copy it wrote (or took over at the open): another
 * tab's stays, whatever this one's state. On load the copy of the last
 * visit is decided against the server's doc (and the v1 sentence edits
 * applied to it, unsavedDoc decideDocCopyOnOpen): back by itself as one
 * undo step ("restored"), or the server moved on and its doc stays
 * ("moved"); the editor says which.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { ApiTime } from "@/lib/account";
import { apiFetch } from "@/lib/api";
import { presetSupport } from "@/lib/captions/scripts";
import { trackSave } from "@/lib/pendingSaves";
import { followCaptionKeys } from "@/features/captions-ui/adjusted";
import {
  applyDocCopy,
  decideDocCopyOnOpen,
  docCopyOf,
  dropDocCopy,
  readDocCopy,
  writeDocCopy,
  type DocCopy,
} from "@/features/editor/session/unsavedDoc";
import {
  captionSource,
  editWord,
  wordTokens,
  type CaptionPhrase,
  type CaptionUnit,
  type EditDoc,
  type IdPool,
} from "@/features/editor/state/doc";
import { fetchDoc, withRenderStyle, type DocCaptions } from "@/features/editor/state/docFetch";
import { DocSaver, rebaseDoc, uniqueRev, type DocSaveState } from "@/features/editor/state/docSave";
import { reconcileV1, type V1Edits } from "@/features/editor/state/reconcile";
import { createDocStore, type DocStore } from "@/features/editor/state/store";
import { takePending, type CaptionStyleDefault } from "@/features/start/captionDefault";

export type CaptionSourceHandler = (phrases: CaptionPhrase[], units: CaptionUnit[], edited: boolean) => void;

export type DocSession =
  | { status: "loading" }
  | { status: "none" }
  | {
      status: "ready";
      store: DocStore;
      pool: IdPool;
      saveState: DocSaveState;
      readOnly: boolean;
      /** Retry a failed save now. */
      retry: () => void;
      /** Load the server's doc (after a conflict); local changes are dropped. */
      reload: () => Promise<void>;
      /** Another tab or device saved (the timeline's 409): bring the doc in line, keeping every local edit (see sync). */
      sync: () => Promise<DocSync>;
      /** Send what's pending now (before an export: the render reads the doc's style). */
      flush: () => Promise<boolean>;
      /** UT5: what the caption layer and the Style panel need (GET /jobs/{id}/doc). */
      captions: DocCaptions;
      /** Backlog #20: transcribe a span the doc has no words for (useSpanFill). */
      transcribeSpan: (start: number, end: number) => Promise<SpanResult>;
      /** What became of the doc changes this device kept from its last
       *  visit (session/unsavedDoc.ts): back as one undo step, or the
       *  server's newer doc stayed; null: none. For the editor to say (once). */
      copy: DocCopyOutcome;
    };

export type DocCopyOutcome = "restored" | "moved" | null;

/**
 * words: the span got words; empty: Whisper heard none there; error:
 * failed (a retry chip); { later }: not now, nothing failed — the server
 * said when to ask again (spanRefusal), a save waits for its retry or
 * there is no network: ask again after `later` ms. `until`: from when on
 * it goes again, where the server knows.
 */
export type SpanResult = "words" | "empty" | "error" | { later: number; until?: ApiTime };

/**
 * What the server's no to a span means. Where it names a time to ask again
 * (Retry-After), nothing failed: soon after the rate limit, another span of
 * the job or many saves at once; in hours when the day's requests are
 * nearly used up (503 transcription_unavailable), the beta is full or the
 * account had its share (429 usage_limit, with resets_at).
 */
export function spanRefusal(r: Pick<Response, "status" | "headers">, body: { resets_at?: unknown } | null): SpanResult {
  const wait = Number(r.headers.get("Retry-After"));
  if (![409, 429, 503].includes(r.status) || !(wait > 0)) return "error";
  return { later: wait * 1000, until: typeof body?.resets_at === "string" ? body.resets_at : null };
}

/**
 * POST /jobs/{id}/transcribe-span. An answer that got lost (a phone cuts the
 * connection of an app that goes to the background) is asked for once more
 * with the same request: the server may have stored the words, and says so
 * then without transcribing again. Otherwise the next save would meet a
 * revision nobody here knows, as if another tab had saved.
 */
export function askSpan(
  jobId: string,
  span: { start: number; end: number; base_rev: number; rev: number },
  fetch: (path: string, init: RequestInit) => Promise<Response> = apiFetch,
): Promise<Response> {
  const ask = () =>
    fetch(`/jobs/${jobId}/transcribe-span`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(span),
    });
  return ask().catch(ask);
}

/**
 * After another tab or device saved (round 3): "kept" — this device's doc
 * edits are on the server and nothing else changed there (its rev is
 * ours), so nothing was reloaded; "merged" — the other device changed the
 * doc too: its doc came in with this device's unsaved edits (if any) on
 * top (saved next); "pending" — not through yet (offline, refused): the
 * autosave keeps them and goes on.
 */
export type DocSync = "kept" | "merged" | "pending";

/** A save still waiting for its retry (DocSaver.exclusive "busy"), or no
 *  network (a laptop that just woke up): ask again in this long. */
const SOON_MS = 3000;

const NO_CAPTIONS: DocCaptions = { engine: "v1", presetsLive: null, recommended: [] };

type Loaded = {
  store: DocStore;
  saver: DocSaver;
  pool: IdPool;
  readOnly: boolean;
  captions: DocCaptions;
  copy: DocCopyOutcome;
  device: DeviceCopy;
};

/**
 * `doc` with the saved caption style (start/captionDefault.ts) of a new
 * project: its preset and look; the captions' own positions stay. Not a
 * style that can't caption this language (the server has picked one that can,
 * or none).
 */
function withPendingStyle(doc: EditDoc, style: CaptionStyleDefault, live: string[] | null): EditDoc {
  if (live && !live.includes(style.presetId) && style.presetId !== "none") return doc;
  if (presetSupport(style.presetId, doc.language, doc.v).level === "unavailable") return doc;
  const own = (doc.style.overrides as { captions?: unknown } | undefined)?.captions;
  const next = { presetId: style.presetId, overrides: { ...style.overrides, ...(own ? { captions: own } : {}) } };
  return JSON.stringify(next) === JSON.stringify(doc.style) ? doc : { ...doc, style: next as EditDoc["style"] };
}

/** A word the server refused was adjusted (its old text). */
export type WordFixedHandler = (text: string) => void;

/** The device copy while edits come in: at most this often (it diffs every word). */
const COPY_MS = 500;

/**
 * This session's copy on the device (session/unsavedDoc.ts). `keep`:
 * what the server may not have (nothing pending: as `drop`); `drop`: the
 * server has everything, the copy this session wrote goes, unless one
 * was written since (another tab's stays); `adopt`: the copy of the last
 * visit, taken over at the open (it goes once saved).
 */
type DeviceCopy = { keep: (saver: DocSaver) => void; drop: () => void; adopt: (c: DocCopy) => void };

function deviceCopy(jobId: string): DeviceCopy {
  let mine: DocCopy | null = null;
  const drop = () => {
    if (mine) dropDocCopy(jobId, mine);
    mine = null;
  };
  return {
    keep: (saver) => {
      const c = docCopyOf(saver);
      if (!c) return drop();
      writeDocCopy(jobId, c);
      mine = c;
    },
    drop,
    adopt: (c) => {
      mine = c;
    },
  };
}

/** `fn` now, then at most every `ms` while it is asked for again (the last ask always runs). */
function throttled(fn: () => void, ms: number): { (): void; cancel(): void } {
  let last = Number.NEGATIVE_INFINITY;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const run = () => {
    timer = null;
    last = Date.now();
    fn();
  };
  const ask = () => {
    if (timer) return;
    const wait = last + ms - Date.now();
    if (wait <= 0) run();
    else timer = setTimeout(run, wait);
  };
  ask.cancel = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };
  return ask;
}

export function useDocSession(
  jobId: string,
  onCaptionSource?: CaptionSourceHandler,
  onWordFixed?: WordFixedHandler,
  v1Edits: V1Edits = null,
): DocSession {
  const [loaded, setLoaded] = useState<Loaded | "none" | null>(null);
  const [saveState, setSaveState] = useState<DocSaveState>("saved");
  const captionRef = useRef(onCaptionSource);
  const fixedRef = useRef(onWordFixed);
  // read once, when the doc arrives
  const v1Ref = useRef(v1Edits);
  useEffect(() => {
    captionRef.current = onCaptionSource;
    fixedRef.current = onWordFixed;
  });

  useEffect(() => {
    let live = true;
    let made: Loaded | null = null;
    const device = deviceCopy(jobId);
    let keepSoon: ReturnType<typeof throttled> | null = null;
    void fetchDoc(jobId)
      .catch(() => null)
      .then((res) => {
        if (!live) return;
        if (!res) {
          setLoaded("none");
          return;
        }
        const pool: IdPool = new Set(res.doc.words.map((w) => w.id));
        // Newer v1 sentence edits go into the doc (saved below), so
        // opening v2 never reverts or overwrites them (state/reconcile.ts).
        // A caption's own position / size follows its first word (UT5), as after any text edit.
        const fromV1 = reconcileV1(res.doc, res.rev, v1Ref.current, pool);
        const reconciled = fromV1 === res.doc ? res.doc : followCaptionKeys(res.doc, fromV1);
        // A new project made with the saved caption style whose PATCH
        // didn't get through: the style now, unless someone edited it.
        const shown = withRenderStyle(reconciled, res.renderStyle);
        const pending = takePending(jobId);
        const start = res.rev === 0 && pending ? withPendingStyle(shown, pending, res.captions.presetsLive) : shown;
        const store = createDocStore(start);
        const saver: DocSaver = new DocSaver(res.doc, res.rev, {
          jobId,
          fetch: apiFetch,
          pool,
          onState: (s) => {
            setSaveState(s);
            // the device copy when a save didn't get through; gone once all is saved
            if (s === "retrying" || s === "failed" || s === "conflict") device.keep(saver);
            else if (s === "saved" && !saver.dirty) device.drop();
          },
          onRename: (map) => store.rename(map),
          // The server refused a word: cut it to what it accepts (or drop
          // it when it already looks valid) and tell the user.
          onRejected: (id) => {
            const w = store.getState().present.words.find((x) => x.id === id);
            if (!w) return;
            const fixed = wordTokens(w.text).join(" ");
            store.apply((d) => editWord(d, id, fixed === w.text ? "" : fixed, pool));
            fixedRef.current?.(w.text.length > 40 ? `${[...w.text].slice(0, 40).join("")}…` : w.text);
          },
          track: (p) => trackSave(jobId, p),
        });
        // Kept on the device from the edit on, not only once a save
        // failed: another window's Vorschau renders nothing without it.
        const keep = throttled(() => device.keep(saver), COPY_MS);
        keepSoon = keep;
        store.onEdit = (doc) => {
          saver.schedule(doc);
          keep();
          const src = captionSource(doc.words);
          captionRef.current?.(src.phrases, src.units, true);
        };
        if (reconciled !== res.doc || start !== shown) saver.schedule(store.getState().present);
        const src = captionSource(start.words);
        captionRef.current?.(src.phrases, src.units, false);
        // Changes this device kept from its last visit (session/unsavedDoc.ts):
        // the server has them (the copy goes), nobody saved since (back by
        // themselves, one undo step, saved with the next save), or the
        // server moved on, newer v1 sentence edits included (its doc
        // stays; the copy goes).
        let copy: DocCopyOutcome = null;
        const kept = res.read_only ? null : readDocCopy(jobId);
        if (kept) {
          const sentencesAt = fromV1 !== res.doc ? (v1Ref.current?.rev ?? null) : null;
          const decided = decideDocCopyOnOpen(kept, { doc: res.doc, rev: res.rev }, reconciled, sentencesAt);
          if (decided.kind !== "auto") writeDocCopy(jobId, null);
          if (decided.kind === "moved") copy = "moved";
          else if (decided.kind === "auto") {
            device.adopt(decided.copy);
            const restore = (d: EditDoc) => {
              const n = applyDocCopy(d, decided.copy);
              return n === d ? d : followCaptionKeys(d, n);
            };
            if (store.apply(restore)) copy = "restored";
            // already in the doc shown (a v1 sentence save, its style):
            // saved as it is, then the copy goes
            else saver.schedule(store.getState().present);
          }
        }
        made = { store, saver, pool, readOnly: res.read_only, captions: res.captions, copy, device };
        setLoaded(made);
      });
    return () => {
      live = false;
      keepSoon?.cancel();
      // Leaving the editor (back, a link): the last edit goes now, with
      // a few retries, then this saver stops; re-entering the job waits
      // for it (pendingSaves), so no stale saver races the next session.
      // What still didn't get through stays on this device before that
      // wait ends (the Vorschau's Fertigstellen reads it then).
      if (made) {
        const { saver } = made;
        made.store.onEdit = null;
        trackSave(jobId, saver.close().finally(() => device.keep(saver)));
      }
    };
  }, [jobId]);

  // The page goes away: one keepalive PATCH. Hidden (iOS fires no
  // pagehide on an app switch, and may discard the tab): send now. Back
  // online: send now.
  // Either may never be answered (a closed tab, a discarded one): what it
  // carries stays on this device until the next open finds it stored.
  useEffect(() => {
    if (!loaded || loaded === "none") return;
    const { saver, device } = loaded;
    const onHide = () => {
      saver.flushUnload();
      device.keep(saver);
    };
    const onHidden = () => {
      if (document.visibilityState !== "hidden") return;
      saver.flushHidden();
      device.keep(saver);
    };
    const onOnline = () => void saver.flush();
    window.addEventListener("pagehide", onHide);
    document.addEventListener("visibilitychange", onHidden);
    document.addEventListener("freeze", onHidden);
    window.addEventListener("online", onOnline);
    return () => {
      window.removeEventListener("pagehide", onHide);
      document.removeEventListener("visibilitychange", onHidden);
      document.removeEventListener("freeze", onHidden);
      window.removeEventListener("online", onOnline);
    };
  }, [jobId, loaded]);

  const retry = useCallback(() => {
    if (loaded && loaded !== "none") void loaded.saver.flush();
  }, [loaded]);

  const reload = useCallback(async () => {
    if (!loaded || loaded === "none") return;
    const res = await fetchDoc(jobId).catch(() => null);
    if (!res) return;
    loaded.store.reset(withRenderStyle(res.doc, res.renderStyle));
    loaded.saver.reset(res.doc, res.rev);
    for (const w of res.doc.words) loaded.pool.add(w.id);
    const src = captionSource(res.doc.words);
    captionRef.current?.(src.phrases, src.units, false);
  }, [jobId, loaded]);

  const sync = useCallback(async (): Promise<DocSync> => {
    if (!loaded || loaded === "none" || loaded.readOnly) return "kept";
    const { saver, store, pool } = loaded;
    // this device's edits first, on the doc's own rev rule
    const saved = await saver.settle(2);
    if (!saved && saver.status !== "conflict") return "pending";
    // The server's doc now. Saved with nothing of ours pending, nothing
    // was sent: the other device may have changed the doc too, and only
    // this device's next text edit would find out (a 409 — that edit
    // lost on the reload it offers). Its rev tells.
    const res = await fetchDoc(jobId).catch(() => null);
    if (!res) return saved ? "kept" : "pending";
    if (saved && (res.rev === saver.rev || saver.before.includes(res.rev))) return "kept";
    // the other device changed the doc too: theirs, with ours on top
    const merged = rebaseDoc(saver.known, store.getState().present, res.doc, pool);
    for (const w of res.doc.words) pool.add(w.id);
    // (the undo steps were made on a doc the server no longer has)
    store.reset(merged);
    saver.reset(res.doc, res.rev);
    saver.schedule(merged);
    const src = captionSource(merged.words);
    captionRef.current?.(src.phrases, src.units, true);
    return "merged";
  }, [jobId, loaded]);

  const transcribeSpan = useCallback(
    async (start: number, end: number): Promise<SpanResult> => {
      if (!loaded || loaded === "none" || loaded.readOnly) return "error";
      if (navigator.onLine === false) return { later: SOON_MS };
      const { saver, store, pool } = loaded;
      const out = await saver
        .exclusive(async (base): Promise<SpanResult> => {
          const r = await askSpan(jobId, { start, end, base_rev: base, rev: uniqueRev(base) });
          if (!r.ok) {
            const no = (await r.json().catch(() => null)) as { detail?: unknown; rev?: unknown; resets_at?: unknown } | null;
            // at a rev the saver knows: once more, on top of that one
            if (no?.detail === "stale_rev" && typeof no.rev === "number" && saver.goOnFrom(no.rev)) return { later: 0 };
            return spanRefusal(r, no);
          }
          const j = (await r.json()) as { words?: unknown; rev?: unknown; changed?: unknown };
          const words = (Array.isArray(j.words) ? j.words : []).filter(
            (w): w is EditDoc["words"][number] =>
              !!w && typeof w === "object" && typeof (w as { id?: unknown }).id === "string",
          );
          const rev = j.changed === true && typeof j.rev === "number" ? j.rev : null;
          saver.adopt(words, rev);
          for (const w of words) pool.add(w.id);
          store.addWords(words);
          if (words.length) {
            const src = captionSource(store.getState().present.words);
            captionRef.current?.(src.phrases, src.units, true);
          }
          return words.length ? "words" : "empty";
        })
        .catch((): SpanResult => "error");
      if (out === "busy") return { later: SOON_MS };
      return out ?? "error";
    },
    [jobId, loaded],
  );

  /** True when the server has every change (DocSaver.settle). */
  const flush = useCallback(async () => {
    if (!loaded || loaded === "none") return true;
    return loaded.saver.settle();
  }, [loaded]);

  if (loaded === null) return { status: "loading" };
  if (loaded === "none") return { status: "none" };
  return {
    status: "ready",
    store: loaded.store,
    pool: loaded.pool,
    saveState,
    readOnly: loaded.readOnly,
    retry,
    reload,
    sync,
    flush,
    captions: loaded.captions ?? NO_CAPTIONS,
    transcribeSpan,
    copy: loaded.copy,
  };
}
