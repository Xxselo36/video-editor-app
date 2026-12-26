"use client";
/**
 * Editor shell v2 (UX7a, behind NEXT_PUBLIC_EDITOR_V2): one 100dvh
 * screen, no page scroll.
 *   desktop  top bar 52 · stage + side panel (380, 340 below 1366 px) ·
 *            timeline dock 140; no resizable panels (review G3)
 *   < 900 px top bar 44 · stage (186×330 preview + player row) · dock ·
 *            two bottom tabs opening sheets
 * Same job data and the same session code as the v1 ReviewScreen
 * (useEditSession); the playhead store feeds everything that moves while
 * playing, so the shell itself doesn't re-render per frame.
 */
import { Captions, History, Palette, TriangleAlert, X } from "lucide-react";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useLang, useT } from "@/i18n";
import { apiFetch, useMediaUrl } from "@/lib/api";
import { sentences } from "@/lib/i18n/sentences";
import { unload } from "@/lib/unload";
import { adjustedWordIds, followCaptionKeys } from "@/features/captions-ui/adjusted";
import { useCaptionsV2 } from "@/features/captions-ui/flag";
import { missingText, NOTHING_MISSING, sameMissing, type MissingWord } from "@/features/captions-ui/missing";
import type { Phrase, Subtitle } from "@/features/editor/legacy/buildPhrases";
import { dropOffered } from "@/features/editor/session/unsaved";
import { useEditSession } from "@/features/editor/session/useEditSession";
import { ExportSheet } from "@/features/editor/export/ExportSheet";
import type { ExportFlow } from "@/features/editor/export/useExportFlow";
import { useEditorShortcuts, type ShortcutHandlers } from "@/features/editor/shortcuts/useEditorShortcuts";
import { createPlayheadStore, PlayheadContext } from "@/features/editor/state/playhead";
import { exportCaptionSource } from "@/features/editor/state/cuts";
import type { CaptionPhrase, CaptionUnit, EditDoc } from "@/features/editor/state/doc";
import type { V1Edits } from "@/features/editor/state/reconcile";
import { createDocStore, useDocStore, type DocState } from "@/features/editor/state/store";
import { useTimelineHistory, type TimelineHistory } from "@/features/editor/timeline/history";
import {
  canDelete,
  MIN_CLIP_S,
  playheadCutOf,
  sourceAtCut,
  splitAt,
  splittableIndex,
  type EditorSeg,
} from "@/features/editor/timeline/mechanics";
import type { CutRange, SavedSeg } from "@/features/jobs/types";
import { useEditorRoot, useMediaQuery, useOnline } from "./hooks";
import { EditOrder, type Area } from "./editOrder";
import { cutDuration } from "./model";
import { BottomSheet } from "./panel/BottomSheet";
import { plural } from "./panel/CutsHeader";
import { StylePanel } from "./panel/StylePanel";
import { TranscriptEditor, type TextApi } from "./panel/text/TranscriptEditor";
import { TranscriptPanel } from "./panel/TranscriptPanel";
import { PreviewStage } from "./preview/PreviewStage";
import { ExpiredView } from "./states";
import { removedOf, useCuts, type CutsApi } from "./useCuts";
import { useDocSession, type CaptionSourceHandler } from "./useDocSession";
import { useSpanFill } from "./useSpanFill";
import { TimelineDock, type DockApi } from "./timeline/TimelineDock";
import { useFilmstrip } from "./timeline/Filmstrip";
import type { FilmstripMeta } from "./timeline/filmstrip";
import { TopBar, UndoRedo } from "./topbar/TopBar";
import { useFirstRun } from "./tour/firstRun";
import { Tour } from "./tour/Tour";
import s from "./editor.module.css";

export type EditorShellProps = {
  jobId: string;
  filename: string | null | undefined;
  savedSegments: SavedSeg[];
  /** GET /jobs/{id} edit_rev: the timeline's revision (its saves' base_rev, review F3). */
  editRev?: number;
  previewSegments: [number, number][];
  previewVersion: number;
  hasProxy: boolean | undefined;
  phrases: Phrase[];
  units: { readonly current: Subtitle[] };
  captionPreset: string;
  audioWarnings: string[];
  /** GET /jobs/{id}/poster answers (UT5: the first frame before playback). */
  hasPoster?: boolean;
  cutRanges: CutRange[];
  /** GET /jobs/{id} cut_suggestions: what commands before any "Cleo start" would remove beyond a minute, not cut (the Text tab offers them). */
  cutSuggestions?: CutRange[];
  /** GET /jobs/{id} scene_events: the spoken command phrases (which take chips are botched takes). */
  sceneEvents?: readonly unknown[];
  duration: number;
  /** The frame rate of the video (GET /jobs/{id} fps): the trim frame grid. */
  fps?: number | null;
  /** …and its proxy's own (proxy_fps): what the player joins clips on. */
  proxyFps?: number | null;
  /** UX7b: the timeline sprite's meta (GET /jobs/{id} filmstrip; null: none yet). */
  filmstrip?: FilmstripMeta | null;
  /** UX10: hands over the render payload's builder (the page calls it on export). */
  onExportSource?: (build: ExportSource | null) => void;
  onChange: (p: Phrase[]) => void;
  /** UX8: the caption source of the edit document (preview, render
   *  payload and — after an edit — the legacy /phrases save). */
  onCaptionSource?: CaptionSourceHandler;
  /** v1 sentence edits (/phrases) and their save time: applied to the
   *  doc when newer than it (state/reconcile.ts). */
  v1Edits?: V1Edits;
  onApply: () => void;
  /** The top bar's back: to the Vorschau (D14). */
  onBack: () => void;
  /** Out to Projects: the project is gone (ExpiredView). */
  onExit: () => void;
  /** UX11: Export opens the export sheet (else: apply + leave, as before). */
  exportFlow?: ExportFlow;
  /** UX11: this project was exported before (the re-edit note). */
  reedit?: { captionsKept: boolean } | null;
};

// UT5: live captions and the Style panel (the caption engine: own chunks).
const CaptionLayer = dynamic(() => import("@/features/captions-ui/CaptionLayer"), { ssr: false });
const LiveStylePanel = dynamic(() => import("@/features/captions-ui/StylePanel"), { ssr: false });
const ZONES_KEY = "cleocuts.editor.zones.v1";

/** The caption source of the render payload (state/cuts.ts exportCaptionSource). */
export type ExportSource = () => { phrases: CaptionPhrase[]; units: CaptionUnit[] };

const selWords = (st: DocState) => st.present.words;
const selCanUndo = (st: DocState) => st.past.length > 0;
const selStyleOverrides = (st: DocState) => st.present.style?.overrides ?? null;
const selCanRedo = (st: DocState) => st.future.length > 0;
const selCaptionsOn = (st: DocState) => (st.present.style?.presetId ?? "none") !== "none";
const NO_DOC_STATE = (): boolean => false;
const NO_OVERRIDES = (): null => null;
/** Read while the doc loads (hooks can't be skipped). */
const EMPTY_STORE = createDocStore({
  v: 2,
  language: null,
  words: [],
  clips: null,
  style: { presetId: "none", overrides: {} },
  format: { aspect: "9:16" },
  rev: 0,
});

/** SE-class phones, upright (568 px in Safari); an iPhone 13 (664) and up keep 54 % so the preview stays visible while picking a style (UX7c). */
const SHORT_PORTRAIT = "(max-height: 600px) and (orientation: portrait)";

const TITLE_KEY = (id: string) => `cleocuts.editor.title.${id}`;

function initialTitle(jobId: string, filename: string | null | undefined): string {
  try {
    const stored = localStorage.getItem(TITLE_KEY(jobId));
    if (stored) return stored;
  } catch {
    /* ignore */
  }
  const base = (filename ?? "").replace(/\.[a-z0-9]{2,4}$/i, "").trim();
  return base || "Video";
}

type ToastState = {
  msg: string;
  action?: { label: string; run: () => void };
  key: number;
  ms?: number;
  /** "Scene deleted": its Undo is the next undo step, so any other edit takes it off. */
  deleted?: { start: number; end: number };
} | null;

export function EditorShell(props: EditorShellProps & { phone: boolean; onSheetChange: (open: boolean) => void }) {
  const t = useT();
  const lang = useLang();
  const { phone } = props;
  const root = useEditorRoot();
  // 409 on a timeline save (another tab or device): set below, once the doc and the histories exist
  const onTimelineConflict = useRef<(mine: EditorSeg[] | null) => void>(() => {});
  const session = useEditSession({
    jobId: props.jobId,
    savedSegments: props.savedSegments,
    editRev: props.editRev,
    fps: props.fps,
    proxyFps: props.proxyFps,
    onConflict: (mine) => onTimelineConflict.current(mine),
    previewSegments: props.previewSegments,
    previewVersion: props.previewVersion,
    hasProxy: props.hasProxy,
    cutRanges: props.cutRanges,
    duration: props.duration,
    onApply: props.onApply,
    // UX10 (review C9): no click at a cut's jump (not iOS: fixed volume)
    seekRampMs: 15,
    // read through session.playingSeg(): no render at every join
    playingSegState: false,
  });
  const { editSegs, toSource, videoRef } = session;
  const { mode: playMode, playingSeg } = session;
  /** The clip the proxy player is in (null in preview mode), read per frame. */
  const proxySeg = useCallback(() => (playMode === "proxy" ? playingSeg() : null), [playMode, playingSeg]);
  const posterUrl = useMediaUrl(props.jobId, "poster");

  // ── playhead store, fed by the video's presented frames ─────────────
  const store = useMemo(() => createPlayheadStore(), []);
  const { heldTime } = session;
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    return store.attach(v, { held: heldTime });
  }, [store, videoRef, heldTime]);

  // ── toast ───────────────────────────────────────────────────────────
  const [toast, setToast] = useState<ToastState>(null);
  // The toast on screen (set with it: a new one may replace it), and the
  // key of the next one.
  const toastNow = useRef<ToastState>(null);
  const toastSeq = useRef(0);
  // The offer of a timeline change left on this device (save-11): its
  // toast's key, and whether another toast took its place before it ran
  // out (then it was hardly seen: the change stays offered, see below).
  const offerKey = useRef<number | null>(null);
  const offerCut = useRef(false);
  const putToast = useCallback((next: ToastState) => {
    const cur = toastNow.current;
    if (next && cur && cur.key === offerKey.current) offerCut.current = true;
    toastNow.current = next;
    setToast(next);
  }, []);
  /** Show a toast (it replaces the one on screen); its key. */
  const showToast = useCallback(
    (msg: string, action?: { label: string; run: () => void }, ms?: number) => {
      const key = ++toastSeq.current;
      putToast({ msg, action, key, ms });
      return key;
    },
    [putToast],
  );
  const dropDeleted = () => {
    if (toastNow.current?.deleted) putToast(null);
  };
  const tlHistory = useTimelineHistory(editSegs, session.commitEditSegs);
  // UX10: what the clips leave out — struck in the text, not exported.
  const removed = useMemo(() => removedOf(editSegs, props.duration), [editSegs, props.duration]);
  const doc = useDocSession(
    props.jobId,
    props.onCaptionSource,
    (word) => showToast(t("editor.save.wordFixed", { word })),
    props.v1Edits ?? null,
  );
  const docStore = doc.status === "ready" ? doc.store : null;
  // UT5: the preview shows the export's captions live (and the Style tab
  // switches them) when the export draws v2 captions: the server's
  // engine for this job, or this browser's ?captions=v2 opt-in.
  const captionsOptIn = useCaptionsV2();
  const liveCaptions =
    doc.status === "ready" && (doc.captions.engine === "v2" || (doc.captions.engine === "optin" && captionsOptIn));
  const [zones, setZonesState] = useState(() => {
    try {
      return localStorage.getItem(ZONES_KEY) === "1";
    } catch {
      return false;
    }
  });
  const setZones = useCallback((on: boolean) => {
    setZonesState(on);
    try {
      localStorage.setItem(ZONES_KEY, on ? "1" : "0");
    } catch {
      /* ignore */
    }
  }, []);
  // The render payload, built when the export starts (state/cuts.ts).
  const { onExportSource } = props;
  useEffect(() => {
    if (!onExportSource) return;
    onExportSource(docStore ? () => exportCaptionSource(docStore.getState().present.words, removed, editSegs) : null);
    return () => onExportSource(null);
  }, [onExportSource, docStore, removed, editSegs]);

  // ── one undo for text and timeline: ⌘Z undoes the latest edit of
  // either, in the order they were made. UX10's cuts in the text are
  // clip edits, so they are timeline steps in that same order (the two
  // histories stay apart: the doc's is shared with the Style tab).
  const order = useMemo(() => new EditOrder(), []);
  const docCanUndo = useDocStore(docStore ?? EMPTY_STORE, docStore ? selCanUndo : NO_DOC_STATE);
  const docCanRedo = useDocStore(docStore ?? EMPTY_STORE, docStore ? selCanRedo : NO_DOC_STATE);
  // UT5: rows whose caption has its own size / position get a dot in the Text tab
  const styleOverrides = useDocStore(docStore ?? EMPTY_STORE, docStore ? selStyleOverrides : NO_OVERRIDES);
  const adjusted = useMemo(() => adjustedWordIds(styleOverrides), [styleOverrides]);
  const captionsOn = useDocStore(docStore ?? EMPTY_STORE, docStore ? selCaptionsOn : NO_DOC_STATE);
  const history: TimelineHistory = {
    ...tlHistory,
    commit: (next, coalesce) => {
      // a coalesced slider drag is one step: recorded once
      dropDeleted();
      const added = tlHistory.commit(next, coalesce);
      if (added) order.record("tl");
      return added;
    },
    undo: () => stepHistory("undo"),
    redo: () => stepHistory("redo"),
    canUndo: tlHistory.canUndo || docCanUndo,
    canRedo: tlHistory.canRedo || docCanRedo,
  };
  // the newest one, for actions that run later (a toast's button): its
  // commit diffs against the clips on screen then, not when it was made
  const historyRef = useRef(history);
  useLayoutEffect(() => {
    historyRef.current = history;
  });
  const applyDoc = useCallback(
    (op: (d: EditDoc) => EditDoc) => {
      // a caption's own position / size stays with the caption when its
      // first word is hidden, deleted or merged (UT5)
      const withKeys = (d: EditDoc) => {
        const n = op(d);
        return n === d ? d : followCaptionKeys(d, n);
      };
      if (!docStore?.apply(withKeys)) return false;
      if (toastNow.current?.deleted) putToast(null);
      order.record("doc");
      return true;
    },
    [docStore, order, putToast],
  );
  function stepHistory(kind: "undo" | "redo") {
    dropDeleted();
    const can = (a: Area) =>
      a === "doc"
        ? !!docStore && (kind === "undo" ? docStore.getState().past.length : docStore.getState().future.length) > 0
        : kind === "undo"
          ? tlHistory.canUndo
          : tlHistory.canRedo;
    const area = order.take(kind, can);
    if (!area) return;
    if (area === "tl") (kind === "undo" ? tlHistory.undo : tlHistory.redo)();
    else if (kind === "undo") docStore!.undo();
    else docStore!.redo();
  }
  // UX10: cuts in the text and the AI's cuts — timeline commits, so one
  // undo order with every other edit.
  const docWords = useDocStore(docStore ?? EMPTY_STORE, selWords);
  const rawCuts = useCuts({
    jobId: props.jobId,
    segs: editSegs,
    duration: props.duration,
    cutRanges: props.cutRanges,
    cutSuggestions: props.cutSuggestions,
    sceneEvents: props.sceneEvents,
    words: docWords,
    removed,
    commit: (next) => history.commit(next),
  });
  // Backlog #20: footage brought back without words gets its text — after
  // one deliberate action (a chip, a seam, a word, a trim), never after a
  // bulk restore, an undo or a redo (useSpanFill)
  const spanFill = useSpanFill({
    segs: editSegs,
    pieces: rawCuts.pieces,
    words: docWords,
    ready: doc.status === "ready" && !doc.readOnly,
    transcribe: doc.status === "ready" ? doc.transcribeSpan : null,
  });
  const noteReveal = spanFill.note;
  const cuts: CutsApi = {
    ...rawCuts,
    restore: (ranges) => {
      const ok = rawCuts.restore(ranges);
      if (ok) noteReveal();
      return ok;
    },
    restoreWord: (w, span) => {
      const ok = rawCuts.restoreWord(w, span);
      if (ok) noteReveal();
      return ok;
    },
  };
  // the suggested cuts the Text tab offers (its word-level view only)
  const openSuggestions = doc.status === "ready" ? cuts.suggestions.length : 0;
  const [selected, setSelected] = useState<string | null>(null);
  const selectedLive = selected && editSegs.some((x) => x.id === selected) ? selected : null;

  // ── title: kept in localStorage per job, and the project's name on the
  // server (PATCH /jobs/{id} {title}, UX12 — Projects shows it) ────────
  const [title, setTitle] = useState(() => initialTitle(props.jobId, props.filename));
  const rename = (v: string) => {
    setTitle(v);
    try {
      localStorage.setItem(TITLE_KEY(props.jobId), v);
    } catch {
      /* ignore */
    }
    void import("@/features/jobs/jobsStore").then((m) => m.renameProject(props.jobId, v));
  };

  // ── panels ──────────────────────────────────────────────────────────
  const [tab, setTab] = useState<"text" | "style">("text");
  const [sheetState, setSheetState] = useState<"text" | "style" | null>(null);
  const shortPortrait = useMediaQuery(SHORT_PORTRAIT);
  // Sheets exist on the phone layout only (a resize to desktop drops one).
  const sheet = phone ? sheetState : null;
  const { onSheetChange } = props;
  const setSheet = useCallback(
    (v: "text" | "style" | null) => {
      setSheetState(v);
      onSheetChange(v !== null);
    },
    [onSheetChange],
  );
  const [findOpen, setFindOpen] = useState(false);
  const textTabRef = useRef<HTMLButtonElement>(null);
  const styleTabRef = useRef<HTMLButtonElement>(null);
  const exportRef = useRef<HTMLButtonElement>(null);
  const dockApi = useRef<DockApi | null>(null);
  const film = useFilmstrip(props.jobId, props.filmstrip);
  const textApi = useRef<TextApi | null>(null);
  const fullscreenRef = useRef<(() => void) | null>(null);

  // A caption's "Show in text" (its adjust bar): the Text tab — the sheet
  // on a phone — opens with that word selected and the playhead on it
  // (out of fullscreen first: the text is under it).
  const [reveal, setReveal] = useState<{ id: string; n: number } | null>(null);
  const revealN = useRef(0);
  const showInText = useCallback(
    (id: string) => {
      revealN.current += 1;
      setReveal({ id, n: revealN.current });
      if (root?.querySelector("[data-testid=ed-fullscreen-wrap]")?.getAttribute("data-fullscreen")) fullscreenRef.current?.();
      if (phone) setSheet("text");
      else setTab("text");
    },
    [phone, root, setSheet],
  );
  const revealDone = useCallback(() => setReveal(null), []);
  // Words no caption font can draw (the caption layer finds them): an export
  // with one can't succeed, so the banner and the export sheet name the first.
  const [missing, setMissing] = useState(NOTHING_MISSING);
  const noteMissing = useCallback(
    (words: readonly MissingWord[]) => setMissing((old) => (sameMissing(old, words) ? old : words)),
    [],
  );

  // ── toast ───────────────────────────────────────────────────────────
  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => putToast(null), toast.ms ?? (toast.action ? 6000 : 4000));
    return () => clearTimeout(id);
  }, [toast, putToast]);

  // ── another tab or device saved the timeline (409 stale_rev, F3): its
  // timeline is on screen again (useEditSession) and the timeline's undo
  // history starts over. Round 3, nothing of this device is lost: its doc
  // edits go to the server first (the doc's own rev rule) — the doc is
  // replaced only if the other device changed it too, and then with this
  // device's edits on top (useDocSession sync) — and the refused timeline
  // change is one tap away in the toast (and offered on the next open:
  // timelineSave keeps it in the backup until the next edit).
  useEffect(() => {
    onTimelineConflict.current = (mine) => {
      tlHistory.reset();
      order.drop("tl");
      const say = () =>
        showToast(
          t("editor.conflict.reloaded"),
          mine ? { label: t("editor.conflict.restoreLast"), run: () => historyRef.current.commit(mine) } : undefined,
          mine ? 15_000 : undefined,
        );
      if (doc.status !== "ready") {
        say();
        return;
      }
      void doc.sync().then((r) => {
        if (r === "merged") order.drop("doc");
        say();
      });
    };
  });

  // ── edits this device left unsaved last time (save-11): nobody saved
  // since → back by themselves, as an undo step; the server moved on →
  // offered, the user decides.
  const unsavedShown = useRef(false);
  useEffect(() => {
    const u = session.unsaved;
    if (unsavedShown.current || u.kind === "none" || !editSegs.length) return;
    // after this commit (the toast and the restore are state of their own)
    const id = setTimeout(() => {
      unsavedShown.current = true;
      if (u.kind === "auto") {
        if (history.commit(u.segs)) showToast(t("editor.unsaved.restored"), { label: t("editor.undo"), run: () => historyRef.current.undo() });
      } else {
        offerKey.current = showToast(t("editor.unsaved.found"), {
          label: t("editor.unsaved.restore"),
          run: () => historyRef.current.commit(u.segs),
        });
      }
    }, 0);
    return () => clearTimeout(id);
  });
  // Offered and left alone until the editor is left (in the app): the
  // user kept the newer timeline, the copy goes (unsaved.ts dropOffered).
  // Kept, it would hold the Vorschau's Fertigstellen on every return.
  // Not when another toast took the offer's place before it ran out: it
  // stays, offered again on the next open.
  const offered = session.unsaved;
  const jobId = props.jobId;
  useEffect(() => {
    if (offered.kind !== "offer") return;
    return () => {
      if (unsavedShown.current && !offerCut.current) dropOffered(jobId, offered.copy);
    };
  }, [offered, jobId]);
  // The doc's twin (journeys-2, session/unsavedDoc.ts): back already, as
  // one undo step of the text (useDocSession), or the server's newer doc
  // stayed: said once, after the timeline's offer (its toast keeps its
  // time). The step counts in the undo order at once.
  const docCopy = doc.status === "ready" ? doc.copy : null;
  const docCopyRecorded = useRef(false);
  useEffect(() => {
    if (docCopy !== "restored" || docCopyRecorded.current) return;
    docCopyRecorded.current = true;
    order.record("doc");
  }, [docCopy, order]);
  const docCopyShown = useRef(false);
  useEffect(() => {
    if (docCopyShown.current || !docCopy) return;
    if (toast && toast.key === offerKey.current) return;
    docCopyShown.current = true;
    if (docCopy === "restored") {
      showToast(t("editor.unsaved.restored"), { label: t("editor.undo"), run: () => historyRef.current.undo() });
    } else showToast(t("editor.conflict.reloaded"));
  }, [docCopy, toast, showToast, t]);

  // ── states: offline, expired ────────────────────────────────────────
  const online = useOnline();
  const [expired, setExpired] = useState(false);
  const [conflictClosed, setConflictClosed] = useState(false);
  const [reeditClosed, setReeditClosed] = useState(false);
  useEffect(() => {
    if (session.saveError !== "failed") return;
    let live = true;
    void apiFetch(`/jobs/${props.jobId}`)
      .then((r) => {
        if (live && (r.status === 404 || r.status === 410)) setExpired(true);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [session.saveError, props.jobId]);

  // Saves failing (offline, refused): closing the tab now would lose the
  // edits since the last stored save — the browser asks first (desktop;
  // iOS ignores it). Not while saves merely wait: leaving flushes those.
  const docSaveNow = doc.status === "ready" ? doc.saveState : "saved";
  const unsafeToLeave = session.saveError !== null || docSaveNow === "retrying" || docSaveNow === "failed";
  useEffect(() => {
    if (!unsafeToLeave) return;
    const warn = (e: BeforeUnloadEvent) => {
      if (!unload.asks) return;
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsafeToLeave]);

  // ── actions ─────────────────────────────────────────────────────────
  const split = () => {
    const at = toSource(store.getState().mediaTime);
    // no piece under MIN_CLIP_S (state-3: no blips)
    const idx = splittableIndex(editSegs, at, MIN_CLIP_S);
    if (idx === -1) {
      showToast(t("app.timeline.splitUnavailable"));
      return;
    }
    history.commit(splitAt(editSegs, idx, at));
  };
  const del = () => {
    if (!selectedLive) return false;
    if (!canDelete(editSegs, selectedLive)) return true;
    const gone = editSegs.find((x) => x.id === selectedLive)!;
    history.commit(editSegs.filter((x) => x !== gone));
    setSelected(null);
    noteDeleted(gone);
  };
  /** A scene is gone: say so, with the way back beside it. */
  const noteDeleted = (gone: EditorSeg) =>
    putToast({
      msg: t("editor.deleted"),
      action: { label: t("editor.undo"), run: () => historyRef.current.undo() },
      key: ++toastSeq.current,
      ms: 8000,
      deleted: { start: gone.start, end: gone.end },
    });
  const stepBy = (d: number) => {
    const segId = session.mode === "proxy" ? session.playingSeg() : null;
    const cut = playheadCutOf(editSegs, toSource(store.getState().mediaTime), segId) ?? 0;
    const at = sourceAtCut(editSegs, Math.max(0, Math.min(cutDuration(editSegs) - 0.001, cut + d)));
    if (at) session.seekOriginal(at.t, at.segId);
  };
  const lineBy = (dir: 1 | -1) => {
    const src = toSource(store.getState().mediaTime);
    const ps = props.phrases;
    if (!ps.length) return;
    const p =
      dir > 0
        ? ps.find((x) => x.original_start > src + 0.05)
        : [...ps].reverse().find((x) => x.original_start < src - 0.3);
    if (p) session.seekToPhrase(p, false);
  };
  const exportNow = () => {
    if (!online || session.applying) return;
    // the render reads the doc's style (UT4/UT5): what is pending goes
    // first, and an export never starts without it (review 14)
    const save = async () => {
      if (doc.status !== "ready") return session.apply();
      const saved = await doc.flush().catch(() => false);
      if (!saved) {
        showToast(t("editor.exportUnsaved"));
        return;
      }
      await session.apply();
    };
    // UX11: the export sheet (confirm, progress; done hands over to the Vorschau) when given
    const flow = props.exportFlow;
    if (flow) {
      if (flow.phase === "closed") flow.open({ save, reset: session.endApply });
      return;
    }
    void save();
  };
  const openFind = () => {
    if (phone) setSheet("text");
    else setTab("text");
    setFindOpen(true);
  };
  const first = useFirstRun();
  const handlers: ShortcutHandlers = {
    playPause: session.togglePlay,
    stepBack: () => stepBy(-0.1),
    stepForward: () => stepBy(0.1),
    stepBackLong: () => stepBy(-1),
    stepForwardLong: () => stepBy(1),
    prevLine: () => lineBy(-1),
    nextLine: () => lineBy(1),
    split,
    // a selected clip goes; else the selected words are cut (UX10)
    delete: () => (selectedLive ? del() : (textApi.current?.cut() ?? false)),
    // UX8: Enter / H act on the selected words (focus outside the list)
    edit: () => textApi.current?.edit() ?? false,
    hide: () => textApi.current?.hide() ?? false,
    escape: () => {
      if (findOpen) setFindOpen(false);
      else if (textApi.current?.escape()) return;
      else if (selectedLive) setSelected(null);
      else return false;
    },
    undo: history.undo,
    redo: history.redo,
    find: openFind,
    zoomIn: () => dockApi.current?.zoomIn(),
    zoomOut: () => dockApi.current?.zoomOut(),
    zoomFit: () => dockApi.current?.fit(),
    export: exportNow,
    mute: session.toggleMute,
    fullscreen: () => fullscreenRef.current?.(),
  };
  // While the find bar is open, single keys belong to it (and to typing),
  // wherever focus went: only ⌘ combos and Escape stay.
  const active: ShortcutHandlers = findOpen
    ? { escape: handlers.escape, undo: handlers.undo, redo: handlers.redo, find: handlers.find, export: handlers.export }
    : handlers;
  useEditorShortcuts(active, first.tourStep === null && !expired);

  const seekCut = (cut: number) => {
    const at = sourceAtCut(editSegs, cut);
    if (at) session.seekOriginal(at.t, at.segId);
  };

  if (expired) return <ExpiredView onExit={props.onExit} />;

  const docSave = doc.status === "ready" ? doc.saveState : "saved";
  // 409 stale_rev (review F3): another tab or device saved this project.
  // The autosave stopped; nothing is overwritten until a reload.
  const conflict =
    docSave === "conflict" && !conflictClosed ? (
      <div className={s.banner} role="alert" data-testid="ed-conflict">
        <TriangleAlert size={16} strokeWidth={1.75} className={s.bannerIcon} aria-hidden />
        <span style={{ flex: 1 }}>{t("editor.conflict.text")}</span>
        <button
          type="button"
          className={`${s.gb} ${s.toastAction}`}
          onClick={() => {
            if (doc.status === "ready") void doc.reload();
          }}
          data-testid="ed-conflict-reload"
        >
          {t("editor.conflict.reload")}
        </button>
        <button type="button" className={`${s.gb} ${s.sm}`} aria-label={t("editor.close")} onClick={() => setConflictClosed(true)}>
          <X size={14} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
    ) : null;
  // One word at a time: the next one comes up once this one is changed.
  const unshown = liveCaptions ? missing[0] : undefined;
  const cantShow = unshown ? missingText(unshown, t) : null;
  const showUnshown = () => {
    if (unshown) showInText(unshown.id);
  };
  const missingNote = cantShow ? (
    <div className={s.banner} role="status" data-testid="ed-missing">
      <TriangleAlert size={16} strokeWidth={1.75} className={s.bannerIcon} aria-hidden />
      <span style={{ flex: 1 }}>{sentences(lang, cantShow, t("app.captions.cantShowWay"))}</span>
      {missing.length > 1 && <span className={`${s.mono} ${s.bannerCount}`}>1/{missing.length}</span>}
      <button type="button" className={`${s.gb} ${s.toastAction}`} onClick={showUnshown} data-testid="ed-missing-show">
        {t("app.captions.showWord")}
      </button>
    </div>
  ) : null;
  // UX11: editing an exported project — its export stays until the next.
  const reedit =
    props.reedit && !reeditClosed ? (
      <div className={s.banner} role="note" data-testid="ed-reedit">
        <History size={16} strokeWidth={1.75} className={s.bannerIcon} aria-hidden />
        <span style={{ flex: 1 }}>
          {t("app.reedit.banner")}
          {props.reedit.captionsKept ? ` ${t("app.reedit.captionsKept")}` : ""}
        </span>
        <button type="button" className={`${s.gb} ${s.sm}`} aria-label={t("editor.close")} onClick={() => setReeditClosed(true)}>
          <X size={14} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
    ) : null;

  // The phone's "Scene deleted" takes the place of the tools it came from;
  // with the next scene selected (its tools are back) it goes below.
  const toastInDock = phone && !!toast?.deleted && !selectedLive;
  const toastEl = toast && (
    <div
      key={toast.key}
      className={`${s.toast} ${toastInDock ? s.toastDock : ""}`}
      role="status"
      data-testid="ed-toast"
      style={toastInDock ? undefined : { bottom: phone ? 72 : 156 }}
    >
      <span>{toast.msg}</span>
      {toast.action && (
        <button
          type="button"
          data-testid="ed-toast-action"
          className={`${s.gb} ${s.toastAction}`}
          onClick={() => {
            toast.action!.run();
            putToast(null);
          }}
        >
          {toast.action.label}
        </button>
      )}
    </div>
  );

  const chooseStyle = () => {
    if (phone) setSheet("style");
    else setTab("style");
  };
  const transcript =
    doc.status === "ready" ? (
      <TranscriptEditor
        phone={phone}
        doc={doc.store}
        pool={doc.pool}
        apply={applyDoc}
        playhead={store}
        editSegs={editSegs}
        cuts={cuts}
        duration={props.duration}
        toSource={toSource}
        seekRange={(start, end) => session.seekToPhrase({ original_start: start, original_end: end }, false)}
        seekCut={seekCut}
        findOpen={findOpen}
        setFindOpen={setFindOpen}
        hint={first.hint}
        onHintClose={first.closeHint}
        onChooseStyle={chooseStyle}
        onPlayPause={session.togglePlay}
        apiRef={textApi}
        toast={showToast}
        adjusted={liveCaptions ? adjusted : undefined}
        reveal={reveal}
        onRevealed={revealDone}
        spans={spanFill.spans}
        onSpanRetry={spanFill.retry}
      />
    ) : doc.status === "loading" ? (
      <div className={s.empty} role="status" data-testid="ed-text-loading">
        {t("editor.text.loading")}
      </div>
    ) : (
      // A job from before the edit document (UT3): the sentence transcript.
      <TranscriptPanel
        phone={phone}
        store={store}
        phrases={props.phrases}
        onChange={props.onChange}
        editSegs={editSegs}
        duration={props.duration}
        toSource={toSource}
        seekToPhrase={session.seekToPhrase}
        seekCut={seekCut}
        findOpen={findOpen}
        setFindOpen={setFindOpen}
        hint={first.hint}
        onHintClose={first.closeHint}
        toast={showToast}
      />
    );
  const style =
    liveCaptions && doc.status === "ready" ? (
      <LiveStylePanel
        doc={doc.store}
        apply={applyDoc}
        videoRef={videoRef}
        presetsLive={doc.captions.presetsLive}
        recommended={doc.captions.recommended}
        phone={phone}
        zones={zones}
        onZones={setZones}
        readOnly={doc.readOnly}
      />
    ) : (
      <StylePanel captionPreset={props.captionPreset} videoRef={videoRef} />
    );
  const captionLayer =
    liveCaptions && doc.status === "ready" ? (
      <CaptionLayer
        videoRef={videoRef}
        doc={doc.store}
        apply={applyDoc}
        editSegs={editSegs}
        toSource={toSource}
        playingSeg={proxySeg}
        removed={removed}
        phone={phone}
        zones={zones}
        readOnly={doc.readOnly}
        onShowInText={showInText}
        onMissing={noteMissing}
        scrubbing={session.isScrubbing}
      />
    ) : undefined;
  const undoRedo = (
    <UndoRedo
      phone={phone}
      canUndo={history.canUndo}
      canRedo={history.canRedo}
      onUndo={history.undo}
      onRedo={history.redo}
    />
  );

  const onTabKey = (e: React.KeyboardEvent) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const next = e.key === "Home" ? "text" : e.key === "End" ? "style" : tab === "text" ? "style" : "text";
    setTab(next);
    (next === "text" ? textTabRef : styleTabRef).current?.focus();
  };

  return (
    <PlayheadContext.Provider value={store}>
      <TopBar
        phone={phone}
        title={title}
        onRename={rename}
        onBack={props.onBack}
        saving={session.editSaving || docSave === "saving"}
        saveError={
          session.saveError ??
          (docSave === "failed" || docSave === "conflict" ? "failed" : docSave === "retrying" ? "retrying" : null)
        }
        onRetrySave={() => {
          if (session.saveError) session.retrySave();
          if (doc.status !== "ready") return;
          if (docSave === "conflict") void doc.reload();
          else doc.retry();
        }}
        canUndo={history.canUndo}
        canRedo={history.canRedo}
        onUndo={history.undo}
        onRedo={history.redo}
        onExport={exportNow}
        exporting={session.applying || Boolean(props.exportFlow?.busy)}
        offline={!online}
        exportRef={exportRef}
      />
      <PreviewStage
        phone={phone}
        sheetOpen={sheet !== null}
        offline={!online}
        warnings={props.audioWarnings}
        phoneExtra={undoRedo}
        fullscreenRef={fullscreenRef}
        session={session}
        store={store}
        phrases={props.phrases}
        units={props.units}
        captionPreset={props.captionPreset}
        duration={props.duration}
        notice={conflict ?? missingNote ?? reedit}
        captionLayer={captionLayer}
        poster={props.hasPoster ? posterUrl : null}
      />
      {!phone && (
        <aside className={s.side} aria-label={t("editor.panel")} data-tour="text" data-testid="ed-sidepanel">
          <div role="tablist" aria-label={t("editor.panel")} className={s.tablist} onKeyDown={onTabKey}>
            <button
              ref={textTabRef}
              type="button"
              role="tab"
              id="ed-tab-text"
              aria-controls="ed-panel"
              aria-selected={tab === "text"}
              tabIndex={tab === "text" ? 0 : -1}
              className={s.tab}
              onClick={() => setTab("text")}
              data-testid="ed-tab-text"
            >
              {t("editor.tab.text")}
              <span className={s.ind} />
            </button>
            <button
              ref={styleTabRef}
              type="button"
              role="tab"
              id="ed-tab-style"
              aria-controls="ed-panel"
              aria-selected={tab === "style"}
              tabIndex={tab === "style" ? 0 : -1}
              className={s.tab}
              onClick={() => setTab("style")}
              data-testid="ed-tab-style"
              data-tour="style"
            >
              {t("editor.tab.style")}
              <span className={s.ind} />
            </button>
          </div>
          <div role="tabpanel" id="ed-panel" aria-labelledby={`ed-tab-${tab}`} className={s.tabpanel}>
            {tab === "text" ? transcript : style}
          </div>
        </aside>
      )}
      <TimelineDock
        phone={phone}
        store={store}
        segments={editSegs}
        cuts={cuts}
        fps={props.fps}
        film={film}
        duration={props.duration}
        history={history}
        selected={selectedLive}
        setSelected={setSelected}
        toSource={toSource}
        playingSeg={session.playingSeg}
        mode={session.mode}
        seekOriginal={session.seekOriginal}
        onScrub={session.scrubTo}
        onSplit={split}
        onDelete={() => void del()}
        onRemoved={noteDeleted}
        justDeleted={toast?.deleted ?? null}
        note={toastInDock ? toastEl : null}
        onTrimmed={noteReveal}
        apiRef={dockApi}
      />
      {phone && (
        <nav className={s.tabbar} aria-label={t("editor.panel")} data-testid="ed-tabbar">
          <button
            ref={textTabRef}
            type="button"
            className={s.mtab}
            aria-haspopup="dialog"
            aria-expanded={sheet === "text"}
            onClick={() => setSheet(sheet === "text" ? null : "text")}
            data-testid="ed-tab-text"
            data-tour="text"
          >
            <span className={s.mtabIcon}>
              <Captions size={20} strokeWidth={1.75} aria-hidden />
              {openSuggestions > 0 && (
                // the suggestions wait in the closed sheet (review F6): a quiet count
                <span className={`${s.badge} ${s.mono}`} aria-hidden data-testid="ed-tab-text-badge">
                  {openSuggestions}
                </span>
              )}
            </span>
            <span>{t("editor.tab.text")}</span>
            {openSuggestions > 0 && (
              <span className={s.sr}>
                {plural(t, lang, "editor.tab.suggestOne", "editor.tab.suggestOther", openSuggestions)}
              </span>
            )}
          </button>
          <button
            ref={styleTabRef}
            type="button"
            className={s.mtab}
            aria-haspopup="dialog"
            aria-expanded={sheet === "style"}
            onClick={() => setSheet(sheet === "style" ? null : "style")}
            data-testid="ed-tab-style"
            data-tour="style"
          >
            <Palette size={20} strokeWidth={1.75} aria-hidden />
            <span>{t("editor.tab.style")}</span>
          </button>
        </nav>
      )}
      {phone && sheet && (
        <BottomSheet
          key={sheet}
          title={sheet === "text" ? t("editor.tab.text") : t("editor.tab.style")}
          onClose={() => setSheet(null)}
          returnFocus={sheet === "text" ? textTabRef : styleTabRef}
          // The player row with undo / redo is hidden under an open sheet:
          // text edits are undone from the sheet itself (UX8).
          headerExtra={sheet === "text" ? undoRedo : undefined}
          testId={`ed-sheet-${sheet}`}
          // UX7c: on SE-class portrait phones (height <= 600) the Stil
          // sheet at 54 % shows barely a row of tiles: it opens at 90 %.
          tall={sheet === "style" && shortPortrait}
        >
          {sheet === "text" ? transcript : style}
        </BottomSheet>
      )}
      {session.applyError && !toast && (
        <div className={s.toast} role="alert" data-testid="apply-error" style={phone ? { bottom: 72 } : { bottom: 156 }}>
          <span>{session.applyError}</span>
        </div>
      )}
      {!toastInDock && toastEl}
      {first.tourStep !== null && (
        <Tour root={root} phone={phone} step={first.tourStep} onStep={first.setTourStep} onDone={first.finishTour} />
      )}
      {props.exportFlow && (
        <ExportSheet
          flow={props.exportFlow}
          phone={phone}
          seconds={cutDuration(editSegs)}
          offline={!online}
          reexport={Boolean(props.reedit)}
          cantShow={cantShow}
          onShowWord={showUnshown}
          noText={captionsOn && spanFill.spans.length > 0}
        />
      )}
    </PlayheadContext.Provider>
  );
}
