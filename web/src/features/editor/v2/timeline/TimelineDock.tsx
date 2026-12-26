"use client";
/**
 * Timeline dock (UX7a, restyle of the v1 TimelineEditor with its
 * mechanics: timeline/mechanics.ts, useTimelineZoom, the shared undo
 * history). Opens fitted — an edit longer than a minute opens showing
 * its first minute (OPEN_SPAN_S, owner: a 10-min video at Fit is a blur
 * of 2 px clips); uniform clips, violet only when selected;
 * Split / Delete / ⋯ Clip only while a clip is selected; a draggable
 * playhead drawn from the playhead store (no React render per frame).
 * No caption track, no waveform (review G3). Each clip shows the
 * filmstrip frames of its own source range (UX7b, Filmstrip.tsx: GET
 * /jobs/{id}/filmstrip), drawn for the visible window only.
 *
 * UX10 (+ the owner's iPhone feedback):
 *   - cut seams name their reason (pause, filler word, Cleo cut, the
 *     user's own) by colour; a tap (32 px target) opens what was removed,
 *     how long, and Restore — one undo step, shown in the text too;
 *   - the ruler draws 0.1 s / 0.5 s marks once they are ≥ 6 px apart;
 *   - press and hold a clip (350 ms; mouse or touch), then drag: it lifts,
 *     the others make room, release drops it (one undo step). A tap still
 *     selects; a swipe that moves before the hold still scrolls;
 *   - trims move the edge on a 0.01 s grid with a readout ("3,47 s");
 *     holding still while trimming zooms in around the edge (MAGNIFY_MS,
 *     back on release), and from 4 px per frame the frame grid shows
 *     (the v2 export puts edges on the nearest frame).
 *
 * The trim flow round (owner: "Länge anpassen" must feel direct):
 *   - both handles stay under the finger, the magnifier zooms around the
 *     edge (not the pointer), and after release the edge stays where it
 *     was let go (at Fit the strip settles to fill the dock again, F7);
 *   - a hold or a drag that ends where it started commits nothing (no
 *     undo step, no save, no preview rebuild);
 *   - a phone handle reaches at most half into a short clip, so a short
 *     clip's start handle is never under its end handle.
 *
 * The ripple round (owner: a lengthened clip was drawn over its
 * neighbours; zoomed in, a long extension took zooming in again and again):
 *   - a trim is drawn as it will be committed, the clips end to end: the
 *     clips after the trimmed one (and their seams) move by the change of
 *     its length, live (mechanics.trimRipple). An end trim moves them with
 *     the edge; a start trim scrolls the strip along, so the clip's right
 *     edge and the clips after it stay on screen and the clips before it
 *     move with the finger (below scroll 0 the content is offset instead).
 *     The ruler and the playhead read the edited video throughout, and the
 *     release draws what was drawn (only a word / frame snap settles);
 *   - a move renders the trimmed clip only, as before (drag-12): the clips
 *     after it, and their seams, are drawn in a layer each that one
 *     translate moves, culled with the shift (a clip moving into view is
 *     drawn);
 *   - holding still zooms in after 0.9 s, not 0.5 s: a rough cut doesn't;
 *   - near the view's ends (trimView.edgeZonePx) the strip scrolls along,
 *     faster the deeper the pointer is and the longer it stays (up to 3x),
 *     magnified too, until the clip's limit; the magnifier waits meanwhile.
 *     A runway of one zone after an extension lets the last clip grow too.
 */
import { Ellipsis, Minus, Plus, RotateCcw, Scissors, Trash2, X } from "lucide-react";
import {
  memo,
  startTransition,
  useCallback,
  useDeferredValue,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from "react";
import { flushSync } from "react-dom";
import { useLang, useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import type { PlaybackMode } from "@/features/editor/session/useEditSession";
import { gapKind, ownCuts, seamIsCut, type PieceKind } from "@/features/editor/state/cuts";
import { usePlayhead, usePlayheadEffect, type PlayheadState, type PlayheadStore } from "@/features/editor/state/playhead";
import type { TimelineHistory } from "@/features/editor/timeline/history";
import {
  canDelete,
  dropIndex,
  exactFps,
  frameEdge,
  trimFrameGrid,
  moveSeg,
  patchSeg,
  MIN_CLIP_S,
  playheadCutOf,
  releasedTrim,
  rulerMarks,
  snapRadiusS,
  seamTapClip,
  snapTrimToFrame,
  sourceAtCut,
  splittableIndex,
  stripDuration,
  stripLayout,
  tickShown,
  trimBounds,
  trimRemoves,
  trimRipple,
  trimShift,
  trimStop,
  trimToStep,
  TRIM_STEP_S,
  type EditorSeg,
} from "@/features/editor/timeline/mechanics";
import { useTimelineZoom } from "@/features/editor/timeline/useTimelineZoom";
import { edgeDepth, edgeScrollSpeed, edgeZonePx, pressScroll, splitScroll, trimScroll } from "./trimView";
import { kbd } from "../hooks";
import { cutDuration, decimalSeparator, fmtClock, fmtSeconds } from "../model";
import { Popover } from "../Popover";
import { Filmstrip, type FilmSource } from "./Filmstrip";
import { filmWindow } from "./filmstrip";
import type { CutsApi } from "../useCuts";
import s from "../editor.module.css";

export type DockApi = { zoomIn: () => void; zoomOut: () => void; fit: () => void };

export type TimelineDockProps = {
  phone: boolean;
  store: PlayheadStore;
  segments: EditorSeg[];
  /** UX10: what each seam removed, and its restore. */
  cuts: CutsApi;
  /** A trim / extension of one clip committed (backlog #20: its revealed footage may get text). */
  onTrimmed?: () => void;
  /** The mezz's frame rate (the frame grid; 30 when unknown). */
  fps?: number | null;
  /** UX7b: the loaded filmstrip sprite (null: plain clips). */
  film?: FilmSource | null;
  duration: number;
  history: TimelineHistory;
  selected: string | null;
  setSelected: (id: string | null) => void;
  toSource: (t: number) => number;
  /** The clip the proxy player is in (read per frame, no render). */
  playingSeg: () => string | null;
  mode: PlaybackMode;
  seekOriginal: (t: number, segId?: string) => void;
  /** drag-9: show source time t (a trim edge being dragged); null when let go (`restore`: a cancelled trim). */
  onScrub?: (t: number | null, opts?: { restore?: boolean }) => void;
  onSplit: () => void;
  onDelete: () => void;
  /** This clip was trimmed away to nothing (as onDelete's). */
  onRemoved?: (seg: EditorSeg) => void;
  /** Source seconds of the scene just deleted: its join is marked while "Scene deleted" is up. */
  justDeleted?: { start: number; end: number } | null;
  /** Phone: shown in the tool row's place while no clip is selected ("Scene deleted · Undo"). */
  note?: React.ReactNode;
  apiRef: RefObject<DockApi | null>;
};

/** Press-and-hold before a clip lifts for reordering (ms). */
export const HOLD_MS = 350;
/** Movement that turns a press into a scroll / tap instead (px). */
const HOLD_SLOP_PX = 8;
/** A trim moves the edge only once the pointer moved this far: a tap or
 *  jitter on a handle is no trim (review 5). */
const TRIM_SLOP_PX = { mouse: 3, touch: 6 };
/** Phone: how far a trim handle's hit area reaches outside its clip
 *  (review 5). */
export const PHONE_HANDLE_OUT_PX = 3;

/**
 * How far a seam's hit area reaches to one side (px): 3 px around the line
 * plus at most 13 px into the clip there — only as far as the clip keeps
 * a 24 px body between its two seams (review 6: on the phone at fit zoom
 * a short clip was all seam, it could not be tapped or held). 16 + 16 =
 * the full 32 px target next to clips of 50 px and more.
 */
export function seamReach(clipPx: number): number {
  return 3 + Math.min(13, Math.max(0, (clipPx - 24) / 2));
}

/** Strip seconds of clip `id`'s start or end edge. */
function edgeAt(segs: EditorSeg[], id: string, mode: "start" | "end"): number {
  let acc = 0;
  for (const s of segs) {
    if (s.disabled) continue;
    if (s.id === id) return mode === "start" ? acc : acc + (s.end - s.start);
    acc += s.end - s.start;
  }
  return acc;
}
/** An edit longer than this opens showing only its first OPEN_SPAN_S (owner request). */
export const OPEN_SPAN_S = 60;
/** Test builds (NEXT_PUBLIC_TEST_PAGES=1): the e2e clips are 30 s, so a
 *  suite sets a shorter opening span in localStorage. */
function openSpan(): number {
  if (process.env.NEXT_PUBLIC_TEST_PAGES !== "1") return OPEN_SPAN_S;
  try {
    const v = Number(localStorage.getItem("cleocuts.test.openSpanS"));
    return v > 0 ? v : OPEN_SPAN_S;
  } catch {
    return OPEN_SPAN_S;
  }
}
/** Holding a trim handle still this long zooms in (ms): long enough that a
 *  rough cut, with its short pauses, doesn't (owner). */
export const MAGNIFY_MS = 900;
/** Zoom of the trim magnifier: 0.01 s = 10 px. */
const MAGNIFY_PPS = 1000;
/** Frames after the magnifier's zoom that check the edge is where it was
 *  zoomed to (holdOnEdge). */
const MAGNIFY_SETTLE_FRAMES = 30;
/** The frame grid shows from this many px per frame. */
const FRAME_GRID_PX = 4;
/** The trim readout leans inward within this far of the view's ends (px):
 *  half its widest text ("Clip verwijderen", about 118 px) and some. */
const READOUT_LEAN_PX = 64;
/** A released trim edge inside a word goes to the gap next to it within this far on screen (drag-9/13), at most WORD_SNAP_MAX_S. */
const WORD_SNAP_PX = 12;
const WORD_SNAP_MAX_S = 0.25;
/**
 * A clip drawn narrower than this (px) is "tiny": it has hardly a body left
 * to tap between its seams' hit areas (3 px into it each, seamReach), so a
 * tap on a seam's part over it is for the clip (drag-6). Wider ones are
 * tapped on their body, and a seam tap is Restore (phone-tiny-seam: at 24
 * px, at the phone's opening zoom of a long edit nearly every seam
 * selected a clip). With a mouse, narrower still.
 */
export const TINY_CLIP_PX = 12;
const TINY_CLIP_PX_MOUSE = 10;
/** How far either side of a seam's line a tap is the seam's (Restore)
 *  whatever the clips beside it (seamTapClip): a phone's finger a little
 *  beside it; a mouse, the line itself. */
export const SEAM_CORE_PX = 2.5;
const SEAM_CORE_PX_MOUSE = 1;
/** The settle after a released trim (FLIP from where things were drawn at
 *  the release): a beat with everything where it was let go, then the
 *  brand's ease-out into place. */
const SETTLE_DELAY_MS = 140;
const SETTLE_MS = 240;
const SETTLE_EASE = "cubic-bezier(0.16, 1, 0.3, 1)";
const SETTLE_ID = "ed-settle";
/** Above this many clips only those near the view are drawn (drag-12-rest). */
const CULL_MIN_CLIPS = 40;
/** At most this many clips (and as many seams) settle: the nearest to the released edge. */
const SETTLE_MAX = 24;
/** Runs `fn` once the next frame has been painted. */
function afterPaint(fn: () => void): void {
  requestAnimationFrame(() => setTimeout(fn, 0));
}

/** A dragged trim edge's frame: one seek at most this often (ms). */
const SCRUB_MS = 90;

/** Moves an element `px` along the strip (a translate; 0: back in place). */
function nudge(el: HTMLElement, px: number) {
  el.style.translate = px ? `${px}px 0` : "";
}

/** The seam button under a point whose line (the hit area's --sl px in)
 *  is nearest it: seams of a clip too short to draw overlap. */
function nearestSeam(x: number, y: number): HTMLElement | null {
  let best: HTMLElement | null = null;
  let bestD = Infinity;
  for (const n of document.elementsFromPoint(x, y)) {
    const b = n.closest<HTMLElement>("[data-testid=ed-seam]");
    if (!b || b === best) continue;
    const r = b.getBoundingClientRect();
    const d = Math.abs(x - (r.left + (parseFloat(b.style.getPropertyValue("--sl")) || r.width / 2)));
    if (d < bestD) [best, bestD] = [b, d];
  }
  return best;
}

const KIND_COLOR: Record<PieceKind, string> = {
  silence: "var(--ed-removed)",
  filler: "var(--ed-filler)",
  voice_cmd: "var(--ed-cleo)",
  bad_take: "var(--ed-cleo)",
  user: "var(--brand-hover)", // the mark's own colour (.seam[data-own])
};
export const KIND_NAME: Record<PieceKind, MessageKey> = {
  silence: "editor.cutKind.silence",
  filler: "editor.cutKind.filler",
  voice_cmd: "editor.cutKind.voice_cmd",
  bad_take: "editor.cutKind.bad_take",
  user: "editor.cutKind.user",
};

/** A boundary between two clips that aren't contiguous footage: x in
 *  cut seconds, a–b the source gap, the clips either side. */
type SeamView = { k: number; x: number; a: number; b: number; prev: string; next: string };

type ClipLay = { seg: EditorSeg; i: number; left: number; width: number; padL: number; padR: number };

/** What a clip leaves free at a join (px, each side): a hairline between two
 *  clips. Wider, an edit of many short clips was more gap than picture. */
const JOIN_PX = 1;
const JOIN_PX_PHONE = 0.5;

/** The strip's clips (cut seconds) and seams, end to end (mechanics.stripLayout). */
function layOut(segs: EditorSeg[], join: number): { clips: ClipLay[]; seamViews: SeamView[] } {
  const out: ClipLay[] = [];
  const sv: SeamView[] = [];
  const lay = stripLayout(segs);
  lay.forEach(({ seg, i, left, width }, k) => {
    const prev = k > 0 ? lay[k - 1].seg : null;
    const next = lay[k + 1]?.seg ?? null;
    const cutAfter = !!next && Math.abs(next.start - seg.end) > 0.02;
    out.push({ seg, i, left, width, padL: prev ? join : 0, padR: next ? join : 0 });
    // a ≥ b: a reordered pair (no footage removed between them)
    if (next && cutAfter) sv.push({ k: sv.length, x: left + width, a: seg.end, b: next.start, prev: seg.id, next: next.id });
  });
  return { clips: out, seamViews: sv };
}

/** What the clip and seam elements are drawn from. */
type ElCtx = {
  pps: number;
  selected: string | null;
  reorder: { id: string; left: number } | null;
  trimId: string | null;
  removing: boolean;
  film: FilmSource | null;
  clipH: number;
  /** The window filmstrip tiles are drawn for: around the view, one view
   *  width either side (strip px, filmWindow) — and, on a long edit
   *  (`cull`), the clips and seams drawn at all (drag-12-rest: the owner's
   *  103 clips and seams cost every trim move its layout, paint and
   *  layerize). The trimmed, selected and lifted clip always. */
  lo: number;
  hi: number;
  cull: boolean;
  /** A trim's ripple: the clips after the trimmed one (and the seams after
   *  them) are drawn in its layers, moved by about `shift` px (the ripple
   *  effect): their window is shifted back by as much. `shift` moves in
   *  256 px steps, so a move doesn't re-make every element. */
  after: Set<string> | null;
  shift: number;
  /** Drawn width of every clip (px): how far a seam's hit area may reach into it. */
  clipPx: Map<string, number>;
  /** Where a scene was just deleted (source s). */
  gone: { start: number; end: number } | null;
  t: ReturnType<typeof useT>;
  dec: string;
  stable: {
    onClip: (seg: EditorSeg, fraction: number, timeStamp: number) => void;
    onPress: (e: React.PointerEvent, seg: EditorSeg) => void;
    onTrimStart: (e: React.PointerEvent, id: string, mode: "start" | "end") => void;
    onTrimMove: (e: React.PointerEvent) => void;
    onTrimEnd: (e: React.PointerEvent) => void;
    onSeamDown: () => void;
    onSeamOpen: (
      el: HTMLElement,
      v: { a: number; b: number; kind: PieceKind; prev: string; next: string },
      timeStamp: number,
      clientX: number | null,
      clientY?: number | null,
    ) => void;
  };
};

function clipElement({ seg, i, left, width, padL, padR }: ClipLay, x: ElCtx) {
  const lifted = x.reorder?.id === seg.id;
  const sh = x.after?.has(seg.id) ? x.shift : 0;
  if (x.cull && !lifted && seg.id !== x.selected && seg.id !== x.trimId && !((left + width) * x.pps + sh >= x.lo && left * x.pps + sh <= x.hi)) return null;
  const lp = lifted && x.reorder ? x.reorder.left : left * x.pps + padL;
  const wp = Math.max(2, width * x.pps - padL - padR);
  return (
    <ClipView
      key={seg.id}
      seg={seg}
      index={i}
      selected={seg.id === x.selected}
      lifted={lifted}
      removing={x.removing && seg.id === x.trimId}
      left={lp}
      width={wp}
      title={`${x.t("editor.clipTitle", { n: i + 1, len: fmtSeconds(seg.end - seg.start, x.dec) })} · ${x.t("editor.clip.moveHint")}`}
      film={x.film}
      filmH={x.clipH}
      // the window relative to the clip, clamped to it: a clip the window
      // covers whole keeps its props as the view scrolls (no render)
      filmLo={Math.max(0, x.lo - sh - lp)}
      filmHi={Math.min(wp, x.hi - sh - lp)}
      onClip={x.stable.onClip}
      onPress={x.stable.onPress}
      onTrimStart={x.stable.onTrimStart}
      onTrimMove={x.stable.onTrimMove}
      onTrimEnd={x.stable.onTrimEnd}
    />
  );
}

function seamElement(v: SeamView, kind: PieceKind | null, x: ElCtx) {
  const at = v.x * x.pps;
  const sh = x.after?.has(v.prev) ? x.shift : 0;
  if (x.cull && (at + sh < x.lo || at + sh > x.hi)) return null;
  if (!kind) {
    // a reordered boundary: no footage removed here
    return (
      <span
        key={`m${v.prev}>${v.next}`}
        className={s.seamMoved}
        style={{ left: at }}
        data-seam-key={`${v.prev}>${v.next}`}
        data-prev={v.prev}
        aria-hidden
      />
    );
  }
  return (
    <SeamButton
      // by the clips it joins: a restored seam's button goes (an index
      // key handed it to the next seam)
      key={`${v.prev}>${v.next}`}
      kind={kind}
      own={!!x.gone && v.a <= x.gone.start + 0.02 && v.b >= x.gone.end - 0.02}
      x={at}
      // the hit area reaches into a clip only as far as it leaves that
      // clip a body to tap and hold (review 6)
      extL={seamReach(x.clipPx.get(v.prev) ?? 0)}
      extR={seamReach(x.clipPx.get(v.next) ?? 0)}
      a={v.a}
      b={v.b}
      prev={v.prev}
      next={v.next}
      // next to a selected clip its trim handles win
      nearSel={x.selected === v.prev || x.selected === v.next}
      dec={x.dec}
      onDown={x.stable.onSeamDown}
      onOpen={x.stable.onSeamOpen}
    />
  );
}

export const TimelineDock = memo(function TimelineDock(p: TimelineDockProps) {
  const t = useT();
  const lang = useLang();
  const dec = decimalSeparator(lang);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stripRef = useRef<HTMLDivElement>(null);

  // ── trim drag: a local preview, one commit on release ───────────────
  const [dragSegs, setDragSegs] = useState<EditorSeg[] | null>(null);
  const [dragTotal, setDragTotal] = useState<number | null>(null);
  const dragRef = useRef<{
    id: string;
    mode: "start" | "end";
    startSegs: EditorSeg[];
    total: number;
    bounds: ReturnType<typeof trimBounds>;
    last: EditorSeg[];
    /** Pointer x of the last move that counted (hold-still detection). */
    holdX: number;
    clientX: number;
    timer: ReturnType<typeof setTimeout> | null;
    /** The zoom before the magnifier (0 = fit), while magnified. */
    prevPps: number | null;
    /** Pointer x minus the edge's x at the press: the edge never jumps to the finger. */
    grabPx: number;
    x0: number;
    y0: number;
    /** Moved past TRIM_SLOP_PX (or magnified): a trim, not a tap. */
    started: boolean;
    slop: number;
    /** Removes the trim's window listener. */
    off: () => void;
    /** Geometry read once at the press (drag-12-rest: no layout reads per
     *  move): the strip's client x at scroll 0, the view's box. */
    origin: number;
    view: { left: number; right: number; width: number };
    /** The strip's effective scroll the trim is drawn at (px; below 0 the
     *  content is offset instead, trimView.splitScroll): what the trim
     *  wants, also where a scroll write did not land (it is written again). */
    eff: number;
    /** When the pointer went into an edge zone (performance.now(); 0: not
     *  in one): the edge auto-scroll speeds up the longer it stays. */
    zoneAt: number;
    /** A part of the auto-scroll smaller than the 0.01 s grid, kept for the next frame. */
    panRest: number;
    /** An end trim scrolled toward the strip's end: it may scroll a zone past it (writeExtent). */
    runway: boolean;
  } | null>(null);
  const [trimming, setTrimming] = useState<{
    id: string;
    mode: "start" | "end";
    start0: number;
    end0: number;
    /** The clips at the press: the clips are drawn as laid out from them,
     *  the ones after the trimmed clip moved by the ripple (mechanics.trimRipple). */
    startSegs: EditorSeg[];
    /** A finger holds the handle: the strip has no scroller of the
     *  browser's own meanwhile (data-touch-trim, overflow-x hidden) — iOS Safari
     *  scrolls one in its own process and may keep its position over the
     *  page's scroll writes while a finger is on it; the magnifier's zoom
     *  then showed another second. Scripted scrolls work as before. */
    touch: boolean;
  } | null>(null);
  /** The drag's clips as last laid out (committed): what a release keeps on screen. */
  const drawnDrag = useRef<EditorSeg[] | null>(null);
  useLayoutEffect(() => {
    drawnDrag.current = dragSegs;
  }, [dragSegs]);
  /** After a release: keep the trimmed edge at this client x once the strip closes up. */
  const releaseAnchor = useRef<{ id: string; mode: "start" | "end"; clientX: number } | null>(null);
  const playheadRef = useRef<HTMLDivElement>(null);
  // ── the settle after a committed trim (F7, drag-11; the effect below) ──
  const rulerRef = useRef<HTMLDivElement>(null);
  const flipFrom = useRef<{
    clips: Map<string, DOMRect>;
    seams: Map<string, number>;
    playhead: number | null;
    pps: number;
    /** The trimmed clip and edge: it settles around that edge (under the finger). */
    trim: { id: string; mode: "start" | "end" };
  } | null>(null);
  /** Ends a running settle at once (a new gesture starts from where things are). */
  const settleNow = () => {
    const inner = stripRef.current?.parentElement;
    if (!inner || typeof inner.getAnimations !== "function") return;
    for (const a of inner.getAnimations({ subtree: true })) if (a.id === SETTLE_ID) a.finish();
  };
  /** Where clips and seams are drawn (strip px), set with each layout: the settle measures only what is in view. */
  const drawnRef = useRef<{ clips: { id: string; x0: number; x1: number; padL: number; padR: number }[]; seams: { key: string; x: number }[] }>({
    clips: [],
    seams: [],
  });
  const snapFlip = (pxs: number, trim: { id: string; mode: "start" | "end" }) => {
    const el = stripRef.current;
    const sc = scrollRef.current;
    if (!el || !sc) return null;
    // the view and a margin: what is off screen settles off screen (drag-12)
    const lo = sc.scrollLeft - sc.clientWidth / 2;
    const hi = sc.scrollLeft + sc.clientWidth * 1.5;
    const clips = new Map<string, DOMRect>();
    for (const c of drawnRef.current.clips) {
      if (c.x1 < lo || c.x0 > hi) continue;
      const n = el.querySelector<HTMLElement>(`[data-seg="${CSS.escape(c.id)}"]`);
      if (n) clips.set(c.id, n.getBoundingClientRect());
    }
    const seams = new Map<string, number>();
    for (const x of drawnRef.current.seams) {
      if (x.x < lo || x.x > hi) continue;
      const n = el.querySelector<HTMLElement>(`[data-seam-key="${CSS.escape(x.key)}"]`);
      if (n) seams.set(x.key, n.getBoundingClientRect().left);
    }
    const ph = playheadRef.current;
    return {
      clips,
      seams,
      playhead: ph && ph.style.visibility !== "hidden" ? ph.getBoundingClientRect().left : null,
      pps: pxs,
      trim,
    };
  };
  /** The auto-scroll loop of a trim at the view's edge. */
  const edgeScroll = useRef(0);
  const [boost, setBoost] = useState<number | undefined>(undefined);
  const dragEndedAt = useRef(0);
  // ── seam popover: what was removed, and Restore (state; the view below) ──
  const [seamOpen, setSeamOpen] = useState<{ kind: PieceKind; len: number; ranges: { start: number; end: number }[] } | null>(null);
  const seamAnchor = useRef<HTMLElement | null>(null);
  /** What had focus before a seam was pressed (focus goes back there after Restore). */
  const seamPrevFocus = useRef<HTMLElement | null>(null);
  /** Drawn width of every clip (px), for the seam handlers (set with the layout below). */
  const clipPxRef = useRef<Map<string, number>>(new Map());

  // ── reorder: press and hold, then drag ──────────────────────────────
  // The press is followed on the window (the pointer leaves the clip
  // while it moves): a move over HOLD_SLOP_PX before HOLD_MS is a tap
  // that slid or a swipe (the strip scrolls natively), never a drag.
  const holdRef = useRef<{ pointerId: number; timer: ReturnType<typeof setTimeout> } | null>(null);
  /** Removes the window listeners of the press / drag in progress. */
  const pressOff = useRef<(() => void) | null>(null);
  const [reorder, setReorder] = useState<{
    id: string;
    startSegs: EditorSeg[];
    /** Pointer x minus the clip's left edge, px. */
    grab: number;
    /** The dragged clip's left edge, px in the strip. */
    left: number;
    order: EditorSeg[];
  } | null>(null);
  const reorderRef = useRef(reorder);
  // the handlers read the latest without waiting for a render
  const putReorder = (r: typeof reorder) => {
    reorderRef.current = r;
    setReorder(r);
  };

  // A released trim, shown at once while the editor takes it in (a
  // transition): its clips until p.segments has moved on (drag-12-rest).
  const [held, setHeld] = useState<{ base: EditorSeg[]; segs: EditorSeg[] } | null>(null);
  const shown = held && held.base === p.segments ? held.segs : p.segments;
  /** The same for the handlers, set at the release (before `held` renders). */
  const releasing = useRef<{ base: EditorSeg[]; segs: EditorSeg[] } | null>(null);
  /** A released trim waiting for the next paint to be taken in (committed). */
  const pendingTake = useRef<(() => void) | null>(null);
  // the page hidden (an app switch) or left before that paint: at once, so
  // the save on leaving has it (window capture: before the session's own)
  useEffect(() => {
    const now = () => {
      if (document.visibilityState === "hidden") pendingTake.current?.();
    };
    const leave = () => pendingTake.current?.();
    window.addEventListener("visibilitychange", now, true);
    window.addEventListener("pagehide", leave, true);
    return () => {
      window.removeEventListener("visibilitychange", now, true);
      window.removeEventListener("pagehide", leave, true);
    };
  }, []);
  /** The clips a new gesture starts from: a release still being taken in counts. */
  const liveSegs = () => {
    const r = releasing.current;
    return r && r.base === p.segments ? r.segs : shown;
  };
  const segs = reorder?.order ?? dragSegs ?? shown;
  const totalDur = dragTotal ?? stripDuration(reorder ? reorder.startSegs : segs);

  // a trim's ripple (mechanics.trimRipple): the clips after the trimmed one
  // move by the change of its length, drawn as it will be committed
  const rippleAfter = useMemo(() => (trimming ? trimRipple(trimming.startSegs, trimming.startSegs, trimming.id).after : null), [trimming]);
  const ripple = rippleAfter && trimming ? { after: rippleAfter, shift: trimShift(trimming.startSegs, segs, trimming.id) } : null;

  /** The strip's scrollLeft as of its last scroll event or own scroll (no layout read). */
  const scrollLeftRef = useRef(0);

  // ── the trim's view: scroll, content offset, extent (trimView) ──────
  const innerRef = useRef<HTMLDivElement>(null);
  /** An invisible mark at the end of an extended edit (plus a runway of one
   *  edge zone): the strip can scroll that far while the trim draws it. */
  const extentRef = useRef<HTMLSpanElement>(null);
  /** The content offset (px) and the extent mark's x (px) as written. */
  const offsetRef = useRef(0);
  const extentAt = useRef(0);
  /** The last scroll this dock wrote (an external scroll differs: adopted). */
  const wroteScroll = useRef<number | null>(null);
  /** The trimmed clip's change of length (s), the ripple's shift. */
  const shiftOf = (d: { id: string; startSegs: EditorSeg[]; last: EditorSeg[] }) => trimShift(d.startSegs, d.last, d.id);
  /** Puts the extent mark where an extension needs it (before a scroll that goes there). */
  const writeExtent = (d: NonNullable<typeof dragRef.current>, k: number) => {
    const sh = shiftOf(d);
    // never short of the view drawn now: pulled back with the edge (an end
    // dragged back after the runway), the mark let the browser clamp the
    // scroll, the strip slid back and the clip shrank far past the finger
    // (final review); the release lays the strip out again (its FLIP)
    const x =
      sh > 0 || d.runway ? Math.max((d.total + sh) * k + edgeZonePx(d.view.width), Math.max(0, d.eff) + d.view.width) : 0;
    const m = extentRef.current;
    if (m && Math.abs(x - extentAt.current) > 0.5) {
      m.style.left = `${x}px`;
      extentAt.current = x;
    }
    return x;
  };
  /** Draws the strip at the trim's effective scroll `d.eff` (k: px per s):
   *  the scroll, and below 0 the content offset instead. `check`: read the
   *  scroll back (a write may not have landed: the magnifier's checks). */
  const writeView = (d: NonNullable<typeof dragRef.current>, k: number, check = false) => {
    const sc = scrollRef.current;
    const inner = innerRef.current;
    if (!sc || !inner) return;
    writeExtent(d, k);
    const { scroll, offset } = splitScroll(d.eff);
    const at = check ? sc.scrollLeft : (wroteScroll.current ?? sc.scrollLeft);
    if (Math.abs(at - scroll) > 0.5) {
      sc.scrollLeft = scroll;
      wroteScroll.current = sc.scrollLeft;
    }
    scrollLeftRef.current = wroteScroll.current ?? sc.scrollLeft;
    if (Math.abs(offset - offsetRef.current) > 0.01) {
      nudge(inner, offset);
      offsetRef.current = offset;
    }
  };
  /** An anchored zoom's scroll (useTimelineZoom): a trim's own view while one is dragged. */
  const zoomScroll = (x: number, k: number) => {
    const d = dragRef.current;
    const sc = scrollRef.current;
    if (d) {
      d.eff = x;
      writeView(d, k);
    } else if (sc) sc.scrollLeft = Math.max(0, x);
  };

  const [span] = useState(openSpan);
  // an anchored zoom's scroll goes through the trim's view while one is
  // dragged (the magnifier: it may be below 0, zoomScroll)
  const zoom = useTimelineZoom(scrollRef, totalDur, p.phone, p.phone ? 358 : 1400, boost, span, zoomScroll);
  const { contentW, viewW, effPps, fitPps, maxPps, zoomTo, canZoomOut, lastUserScrollRef } = zoom;
  const pps = contentW / totalDur;

  /** Zoom in / out around `anchorX` (px from the view's left; its middle by default). */
  const zoomIn = (anchorX = viewW / 2) => zoomTo(effPps * 1.5, anchorX);
  const zoomOut = (anchorX = viewW / 2) => {
    // reaching Fit is Fit (it stays Fit as the edit's length changes, F7)
    if (effPps / 1.5 <= fitPps * 1.001) zoom.fit();
    else zoomTo(effPps / 1.5, anchorX);
  };
  useImperativeHandle(p.apiRef, () => ({ zoomIn: () => zoomIn(), zoomOut: () => zoomOut(), fit: () => zoom.fit() }));

  // the visible part of the strip (ruler marks and the frame grid are drawn there only)
  const [scrollX, setScrollX] = useState(0);
  const scrollRaf = useRef(0);
  /** The strip as last laid out (the playhead, and trims between renders):
   *  `endW` where its clips end (px; during a trim past contentW too). */
  const layout = useRef({ segs, pps, contentW, endW: contentW, canZoomOut, dragging: false });

  // ── the trim magnifier ──────────────────────────────────────────────
  const zoomAnim = useRef(0);
  /** Zoom to `to` px/s over 180 ms around client x `anchorClientX`. With
   *  `anchorSec` every frame puts that strip second there — an absolute
   *  target: a scroll write that didn't land (a busy page, or iOS Safari
   *  keeping its own position of a strip a finger holds) no longer sends
   *  the view to another second (owner: "auf eine andere Sekunde
   *  gezoomt"; read from the scroll each frame, two lost writes put it
   *  6–22 s off). */
  const animateZoom = useCallback(
    (to: number, anchorClientX: number, done?: () => void, anchorSec?: number) => {
      cancelAnimationFrame(zoomAnim.current);
      const sc = scrollRef.current;
      const from = Math.max(1e-6, (sc?.scrollWidth ?? contentW) / totalDur);
      const target = Math.max(1e-6, to);
      const t0 = performance.now();
      const step = () => {
        const k = Math.min(1, (performance.now() - t0) / 180);
        const e = 1 - (1 - k) * (1 - k);
        const rect = scrollRef.current?.getBoundingClientRect();
        zoomTo(from * Math.pow(target / from, e), anchorClientX - (rect?.left ?? 0), anchorSec);
        if (k < 1) zoomAnim.current = requestAnimationFrame(step);
        else done?.();
      };
      zoomAnim.current = requestAnimationFrame(step);
    },
    [contentW, totalDur, zoomTo],
  );
  /** After the magnifier's zoom, while the finger holds still: the edge's
   *  second at its x, checked for a few frames and written again where a
   *  write did not land (MAGNIFY_SETTLE_FRAMES; a no-op when it did). A
   *  move, an edge scroll or the release ends it. */
  const holdOnEdge = (d: NonNullable<typeof dragRef.current>, sec: number, anchorClientX: number) => {
    const x0 = d.clientX;
    let frames = 0;
    let steady = 0;
    const check = () => {
      const el = scrollRef.current;
      const L = layout.current;
      if (!el || dragRef.current !== d || d.clientX !== x0 || edgeScroll.current || !(L.contentW > 0)) return;
      const k = L.contentW / d.total;
      const want = sec * k - (anchorClientX - el.getBoundingClientRect().left);
      const { scroll, offset } = splitScroll(want);
      if (Math.abs(d.eff - want) > 1 || Math.abs(el.scrollLeft - scroll) > 1 || Math.abs(offsetRef.current - offset) > 1) {
        d.eff = want;
        writeView(d, k, true);
        steady = 0;
      } else steady++;
      if (steady < 2 && ++frames < MAGNIFY_SETTLE_FRAMES) zoomAnim.current = requestAnimationFrame(check);
    };
    zoomAnim.current = requestAnimationFrame(check);
  };
  /** Strip seconds where the strip draws the trimmed edge now: the trim
   *  as it will be committed (stripLayout of the dragged clips). */
  const drawnEdgeSec = (d: NonNullable<typeof dragRef.current>): number | null =>
    d.last.some((x) => x.id === d.id && !x.disabled) ? edgeAt(d.last, d.id, d.mode) : null;
  /** Client x where the strip draws the trimmed edge now (the press's
   *  geometry, the trim's view and the zoom: no layout read). */
  const drawnEdgeX = (d: NonNullable<typeof dragRef.current>): number => {
    const sec = drawnEdgeSec(d);
    if (sec === null) return d.clientX - d.grabPx;
    return d.origin - d.eff + (sec * layout.current.contentW) / d.total;
  };
  /** Client x of the trimmed edge as on screen (one read, at the release):
   *  where it stays. A busy page draws behind the drag's state (a move or
   *  a magnifier frame not rendered yet): anchored on that state, the
   *  edge jumped 10–40 px at the release (F7, CPU-starved). */
  const shownEdgeX = (d: NonNullable<typeof dragRef.current>): number => {
    const n = stripRef.current?.querySelector<HTMLElement>(`[data-seg="${CSS.escape(d.id)}"]`);
    const c = drawnRef.current.clips.find((x) => x.id === d.id);
    if (!n || !c) return drawnEdgeX(d);
    const r = n.getBoundingClientRect();
    return d.mode === "start" ? r.left - c.padL : r.right + c.padR;
  };
  const magnify = () => {
    const d = dragRef.current;
    if (!d || d.prevPps !== null) return;
    d.prevPps = zoom.pps;
    setBoost(MAGNIFY_PPS);
    // the next frame has the raised cap; zoom around the EDGE, so it stays
    // put (around the pointer it jumped 140–750 px, review drag-8) — onto
    // the edge's own second, frame by frame (animateZoom)
    requestAnimationFrame(() => {
      const cur = dragRef.current;
      if (cur !== d) return;
      const sec = drawnEdgeSec(d);
      const x = drawnEdgeX(d);
      animateZoom(Math.max(effPps, MAGNIFY_PPS), x, sec === null ? undefined : () => holdOnEdge(d, sec, x), sec ?? undefined);
    });
  };
  const armMagnify = (d: NonNullable<typeof dragRef.current>) => {
    if (d.timer) clearTimeout(d.timer);
    d.timer = d.prevPps === null ? setTimeout(magnify, MAGNIFY_MS) : null;
  };

  const startTrim = (e: React.PointerEvent, id: string, mode: "start" | "end") => {
    e.stopPropagation();
    e.preventDefault();
    const el = stripRef.current;
    // a second finger (a pinch) never trims (review 7)
    if (!el || !e.isPrimary || dragRef.current) return;
    // a settle still running (a trim just before): everything at rest now
    settleNow();
    e.currentTarget.setPointerCapture(e.pointerId);
    // another finger going down during the trim (a pinch starting) ends
    // it with nothing committed
    const pid = e.pointerId;
    const onOther = (ev: PointerEvent) => {
      if (ev.pointerId !== pid) endTrim({ type: "pointercancel", clientX: ev.clientX, clientY: ev.clientY, timeStamp: ev.timeStamp });
    };
    window.addEventListener("pointerdown", onOther, true);
    const off = () => window.removeEventListener("pointerdown", onOther, true);
    const startSegs = liveSegs().map((x) => ({ ...x }));
    // every read now, none per move (drag-12-rest)
    const rect = el.getBoundingClientRect();
    const sc = scrollRef.current;
    const vr = sc ? sc.getBoundingClientRect() : rect;
    scrollLeftRef.current = sc ? sc.scrollLeft : 0;
    wroteScroll.current = scrollLeftRef.current;
    const edgeX = rect.left + (edgeAt(startSegs, id, mode) * rect.width) / totalDur;
    // (an offset a trim before left on is still drawn: counted in its view)
    const eff = scrollLeftRef.current - offsetRef.current;
    const d = {
      id,
      mode,
      startSegs,
      total: totalDur,
      bounds: trimBounds(startSegs, id, p.duration),
      last: startSegs,
      holdX: e.clientX,
      clientX: e.clientX,
      timer: null,
      prevPps: null,
      grabPx: e.clientX - edgeX,
      x0: e.clientX,
      y0: e.clientY,
      started: false,
      slop: e.pointerType === "mouse" ? TRIM_SLOP_PX.mouse : TRIM_SLOP_PX.touch,
      off,
      origin: rect.left + eff,
      view: { left: vr.left, right: vr.left + (sc?.clientWidth ?? vr.width), width: sc?.clientWidth ?? vr.width },
      eff,
      zoneAt: 0,
      panRest: 0,
      runway: false,
    };
    dragRef.current = d;
    armMagnify(d);
    setDragTotal(totalDur);
    setDragSegs(startSegs);
    const s0 = startSegs.find((x) => x.id === id);
    setTrimming({ id, mode, start0: s0?.start ?? 0, end0: s0?.end ?? 0, startSegs, touch: e.pointerType === "touch" });
  };
  /**
   * The trim at pointer x, the strip scrolled `pan` px further (the edge
   * auto-scroll): from the strip as laid out at the press, scrolled to
   * where it is now (trimView.pressScroll; the magnifier changes the zoom
   * mid-drag, the edge keeps its distance to the finger). The neighbour
   * snap is a few px on screen (drag-13); the clip may shrink to nothing
   * (it goes on release, state-3), at most to `minLen` (the edge scroll).
   * The edge doesn't leave the view: a finger past its ends (the last
   * clip's end grown through the edge zone) keeps the edge, its readout
   * and the release in sight at the view's end (an edge pressed outside
   * it stays where it was: no jump). Drawn in this frame (flushSync): the
   * trimmed clip, the clips after it (the ripple effect) and a start
   * trim's scroll together. The video shows the edge (drag-9).
   */
  const trimAt = (d: NonNullable<typeof dragRef.current>, clientX: number, pan = 0, minLen = 0) => {
    const k = layout.current.contentW / d.total;
    const press = pressScroll(d.mode, d.eff, shiftOf(d) * k) + pan;
    // the view's ends (or where the edge was pressed, outside them)
    const edge0 = d.x0 - d.grabPx;
    const lo = Math.min(d.view.left, edge0);
    const hi = Math.max(d.view.right, edge0);
    const seconds = (Math.min(hi, Math.max(lo, clientX - d.grabPx)) - d.origin + press) / k;
    const next = trimToStep(d.startSegs, d.id, d.mode, seconds, d.bounds, { snapS: snapRadiusS(k), minLen });
    const was = d.last.find((x) => x.id === d.id);
    d.last = next;
    // (the scroll is written with the render's DOM, the ripple effect)
    d.eff = trimScroll(d.mode, press, shiftOf(d) * k);
    // a snap onto a bound there (a few px on, drag-13) doesn't take the
    // edge out of the view either: the strip scrolls those px instead
    const sec = drawnEdgeSec(d);
    const ex = sec === null ? lo : d.origin - d.eff + sec * k;
    if (ex > hi) d.eff += ex - hi;
    else if (ex < lo) d.eff -= lo - ex;
    flushSync(() => {
      setDragSegs(next);
      setScrollX(d.eff);
    });
    const cur = next.find((x) => x.id === d.id);
    if (!cur || (was && was.start === cur.start && was.end === cur.end)) return;
    // the frame at the edge: a start's first frame, an end's last one
    scrubTo(d.mode === "start" ? cur.start : Math.max(cur.start, cur.end - 0.001));
  };
  /** The video shows a dragged edge: a seek at most every SCRUB_MS (each
   *  one redraws the frame, the captions, the clock: drag-12), the last
   *  position always. */
  const scrubState = useRef<{ at: number; timer: ReturnType<typeof setTimeout> | null; want: number | null }>({
    at: 0,
    timer: null,
    want: null,
  });
  const scrubTo = (t: number | null, opts?: { restore?: boolean }) => {
    const st = scrubState.current;
    if (t === null) {
      if (st.timer) clearTimeout(st.timer);
      st.timer = null;
      st.want = null;
      st.at = 0;
      p.onScrub?.(null, opts);
      return;
    }
    st.want = t;
    if (st.timer) return;
    const wait = SCRUB_MS - (performance.now() - st.at);
    const go = () => {
      st.timer = null;
      st.at = performance.now();
      if (st.want !== null) p.onScrub?.(st.want);
    };
    if (wait <= 0) go();
    else st.timer = setTimeout(go, wait);
  };
  /**
   * Near the view's ends the strip scrolls along while the pointer stays in
   * the zone (trimView.edgeDepth): faster the deeper it is and the longer
   * it stays (edgeScrollSpeed), magnified too, until the clip's limit; the
   * magnifier waits meanwhile. Reduced motion keeps it: it follows the
   * pointer, it is no decoration. An end trim scrolls the strip (past an
   * extended end by a runway of one zone: the last clip grows too); a
   * start trim's view holds and the clips after it move instead
   * (trimScroll), so it never runs out of strip.
   */
  const runEdgeScroll = () => {
    cancelAnimationFrame(edgeScroll.current);
    let last = 0;
    const step = (now: number) => {
      const d = dragRef.current;
      if (!d) {
        edgeScroll.current = 0;
        return;
      }
      const { dir, depth } = edgeDepth(d.clientX, d.view, d.x0);
      const k = layout.current.contentW / d.total;
      // the edge at its limit that way (a neighbour's footage, or the
      // shortest clip the release keeps after its frame snap: scrolled
      // shorter, the clip stays — only a drag by hand trims it away,
      // state-3): no further. Shorter, the limit is where the trim itself
      // stops (trimStop: the 0.01 s grid can round it away from the clip),
      // else the strip scrolled on without the edge, which then sat apart
      // from the finger (final review)
      const cur = d.last.find((x) => x.id === d.id);
      const shrink = d.mode === "end" ? dir < 0 : dir > 0;
      const fr = p.fps && p.fps > 0 ? exactFps(p.fps) : 0;
      const keep = MIN_CLIP_S + (fr ? 0.5 / fr : 0);
      const stop = shrink ? trimStop(d.startSegs, d.id, d.mode, d.bounds, { snapS: snapRadiusS(k), minLen: keep }) : null;
      const atLimit =
        !!cur &&
        (d.mode === "end"
          ? dir > 0
            ? cur.end >= d.bounds.next - 1e-6
            : cur.end <= (stop ?? cur.start + keep) + 1e-6
          : dir < 0
            ? cur.start <= d.bounds.prev + 1e-6
            : cur.start >= (stop ?? cur.end - keep) - 1e-6);
      if (d.mode === "end" && dir > 0 && !atLimit && !d.runway) {
        d.runway = true;
        writeExtent(d, k);
      }
      const max = Math.max(layout.current.contentW, extentAt.current) - d.view.width;
      const stuck = d.mode === "end" && ((dir < 0 && d.eff <= 0) || (dir > 0 && d.eff >= max - 0.5));
      if (!dir || atLimit || stuck) {
        edgeScroll.current = 0;
        d.zoneAt = 0;
        d.panRest = 0;
        return;
      }
      if (d.timer) {
        clearTimeout(d.timer);
        d.timer = null;
      }
      if (!d.zoneAt) d.zoneAt = now;
      const dt = last ? Math.min(50, now - last) : 1000 / 60;
      last = now;
      let pan = (dir * edgeScrollSpeed(depth, now - d.zoneAt) * dt) / 1000 + d.panRest;
      // zoomed in so far that the 0.01 s grid is a few px: whole steps of
      // it, the rest kept — the edge holds its place under the finger
      // instead of jittering half a step
      const grid = TRIM_STEP_S * k;
      if (grid >= 2) {
        const q = Math.trunc(pan / grid) * grid;
        d.panRest = pan - q;
        pan = q;
      } else d.panRest = 0;
      // no further than the edge can still go (else the strip scrolled on
      // without it: a jump of a frame's scroll at its limit)
      const room = !cur
        ? 0
        : d.mode === "end"
          ? dir > 0
            ? d.bounds.next - cur.end
            : cur.end - (stop ?? cur.start + keep)
          : dir < 0
            ? cur.start - d.bounds.prev
            : (stop ?? cur.end - keep) - cur.start;
      if (Math.abs(pan) > room * k) {
        pan = dir * Math.max(0, room * k);
        d.panRest = 0;
      }
      if (d.mode === "end") pan = Math.max(-d.eff, Math.min(max - d.eff, pan));
      // (shorter: never below that, whatever the 0.01 s grid rounds to)
      if (pan) trimAt(d, d.clientX, pan, shrink ? keep : 0);
      edgeScroll.current = requestAnimationFrame(step);
    };
    edgeScroll.current = requestAnimationFrame(step);
  };
  const moveTrim = (e: React.PointerEvent) => {
    const d = dragRef.current;
    if (!d) return;
    if (!d.started) {
      // magnified (held still): every move counts, it is a precise trim
      if (d.prevPps === null && Math.abs(e.clientX - d.x0) < d.slop) return;
      d.started = true;
    }
    d.clientX = e.clientX;
    trimAt(d, e.clientX);
    // a move re-arms the magnifier, in an edge zone too: moving, it never
    // zooms in (owner: not during a rough cut), also where the strip can't
    // scroll on (the clip's limit, the strip's start); while it scrolls,
    // the edge scroll holds the magnifier off (runEdgeScroll)
    if (Math.abs(e.clientX - d.holdX) > 3) {
      d.holdX = e.clientX;
      armMagnify(d);
    }
    if (edgeDepth(d.clientX, d.view, d.x0).dir !== 0) {
      if (!edgeScroll.current) runEdgeScroll();
    } else {
      d.zoneAt = 0;
      d.panRest = 0;
    }
  };
  const endTrim = (e: { type: string; clientX: number; clientY: number; timeStamp: number }) => {
    const d = dragRef.current;
    if (!d) return;
    const edgeX = shownEdgeX(d);
    const pxs = layout.current.contentW / d.total;
    dragRef.current = null;
    d.off();
    if (d.timer) clearTimeout(d.timer);
    cancelAnimationFrame(edgeScroll.current);
    edgeScroll.current = 0;
    const tap = !d.started && d.prevPps === null;
    // the edge where it started (a hold, a drag back, a drag against a
    // bound): a look, not an edit — no undo step, no save (state-5)
    const a0 = d.startSegs.find((x) => x.id === d.id);
    const a1 = d.last.find((x) => x.id === d.id);
    const moved = !!a0 && !!a1 && (d.mode === "start" ? a1.start !== a0.start : a1.end !== a0.end);
    const commit = !tap && e.type !== "pointercancel" && moved;
    // where everything is drawn now: the strip settles from there (FLIP)
    if (commit && d.prevPps === null) flipFrom.current = snapFlip(pxs, { id: d.id, mode: d.mode });
    // a commit: the strip keeps the drag's layout until the released one is
    // laid out, as a transition (below) — the release itself does no render
    const endDrag = () => {
      setDragSegs(null);
      setDragTotal(null);
      setTrimming(null);
    };
    if (!commit) {
      // nothing committed: the strip as at the press (a start trim had
      // scrolled along with its ripple; the render below drops the rest)
      const back = pressScroll(d.mode, d.eff, shiftOf(d) * pxs);
      const sc = scrollRef.current;
      if (sc && Math.abs(back - d.eff) > 0.5) sc.scrollLeft = Math.max(0, back);
      endDrag();
    }
    if (tap) {
      // no trim: no undo step; a tap on the part of the handle outside
      // the clip is a tap on what is there (the neighbour) (review 5)
      if (e.type === "pointerup") tapThrough(e.clientX, e.clientY, e.timeStamp);
    } else {
      dragEndedAt.current = e.timeStamp;
      // the system took the gesture (a scroll): nothing is committed, the video goes back
      if (!commit) scrubTo(null, { restore: true });
      else {
        // the edge stays where it was let go: the strip closes up around it
        // (and at Fit fills the dock again, F7), settling from the release
        releaseAnchor.current = { id: d.id, mode: d.mode, clientX: edgeX };
        const next = releaseTrim(d, pxs);
        scrubTo(null);
        // The strip lays out the released clips as a transition (the
        // drag's layout stays on screen meanwhile); the rest of the editor
        // (captions, text, video, save) takes them in once that is on
        // screen, also as a transition (drag-12-rest: one long task of the
        // whole editor was the release — 200–300 ms at CPU x4 for the
        // strip alone). Still one undo step.
        // Magnified, the zoom back (below) is anchored on the released
        // layout from its first frame: the strip lays it out at once
        // (there, few clips are in view to draw).
        const now = d.prevPps !== null;
        const base = p.segments;
        const fit = d.prevPps === null && !canZoomOut;
        releasing.current = { base, segs: next };
        if (!now) {
          // what is drawn stays drawn until then: a move not rendered yet
          // (a busy page) never shows after the release — the edge jumped
          // to it and back under the finger (F7)
          setDragSegs(drawnDrag.current);
          startTransition(() => {
            endDrag();
            if (fit) zoom.fit();
            setHeld({ base, segs: next });
          });
        } else {
          endDrag();
          setHeld({ base, segs: next });
        }
        const take = () => {
          if (pendingTake.current !== take) return;
          pendingTake.current = null;
          let added = false;
          const commit = () => {
            added = p.history.commit(next);
            if (added && !next.some((x) => x.id === d.id)) {
              p.setSelected(null);
              const gone = d.startSegs.find((x) => x.id === d.id);
              if (gone) p.onRemoved?.(gone);
            }
            // taken in, in the same render: done — an undo back to the very
            // clip list the release started from must not bring it back
            setHeld((h) => (h?.segs === next ? null : h));
          };
          startTransition(commit);
          if (releasing.current?.segs === next) releasing.current = null;
          if (added) p.onTrimmed?.();
        };
        pendingTake.current = take;
        // (a page going to the background paints no more: then at once —
        // the edit is saved before the app switch, never lost)
        if (document.visibilityState === "hidden") take();
        else afterPaint(take);
      }
    }
    if (d.prevPps !== null) {
      // back to the zoom before the magnifier, around the edge (Fit stays Fit)
      const prev = d.prevPps;
      animateZoom(prev > 0 ? prev : fitPps, edgeX, () => {
        setBoost(undefined);
        if (!(prev > 0)) zoom.fit();
      });
    }
  };
  /**
   * The clip list a released trim commits: the edge out of a word's sound
   * into the gap next to it when one is within WORD_SNAP_PX (drag-9; an
   * edge between words, at a bound or on a neighbour's footage stays
   * exact), then on the frame both exports cut at (≤ half a frame), and
   * the clip gone when it is shorter than MIN_CLIP_S (state-3).
   * What the trim showed is what it commits: a clip the drag left shorter
   * than MIN_CLIP_S (the readout said "Remove clip") goes as it is; one it
   * kept stays, since the frame snap never takes it under MIN_CLIP_S.
   */
  const releaseTrim = (d: { id: string; mode: "start" | "end"; last: EditorSeg[]; bounds: ReturnType<typeof trimBounds> }, pxs: number) => {
    if (trimRemoves(d.last, d.id)) return releasedTrim(d.last, d.id, d.mode);
    let next = d.last;
    const cur = next.find((x) => x.id === d.id);
    if (cur) {
      const edge = d.mode === "start" ? cur.start : cur.end;
      const atBound = d.mode === "start" ? edge === d.bounds.prev : edge === d.bounds.next;
      if (!atBound) {
        const safe = p.cuts.safeEdge(edge, snapRadiusS(pxs, WORD_SNAP_PX, WORD_SNAP_MAX_S));
        if (safe !== edge) {
          const v =
            d.mode === "start"
              ? Math.max(d.bounds.prev, Math.min(cur.end - MIN_CLIP_S, safe))
              : Math.min(d.bounds.next, Math.max(cur.start + MIN_CLIP_S, safe));
          next = next.map((x) => (x.id !== d.id ? x : d.mode === "start" ? { ...x, start: v } : { ...x, end: v }));
        }
      }
    }
    next = snapTrimToFrame(next, d.id, d.mode, d.bounds, p.fps, MIN_CLIP_S);
    return releasedTrim(next, d.id, d.mode);
  };
  useEffect(
    () => () => {
      cancelAnimationFrame(zoomAnim.current);
      cancelAnimationFrame(scrollRaf.current);
      cancelAnimationFrame(edgeScroll.current);
      if (dragRef.current?.timer) clearTimeout(dragRef.current.timer);
      dragRef.current?.off();
      if (holdRef.current) clearTimeout(holdRef.current.timer);
      if (scrubState.current.timer) clearTimeout(scrubState.current.timer);
      pressOff.current?.();
    },
    [],
  );

  // ── reorder handlers ────────────────────────────────────────────────
  const cancelHold = () => {
    const h = holdRef.current;
    if (h) clearTimeout(h.timer);
    holdRef.current = null;
  };
  const moveReorder = (clientX: number) => {
    const r = reorderRef.current;
    const strip = stripRef.current;
    const sc = scrollRef.current;
    if (!r || !strip || !sc) return;
    // near an edge of the view: scroll along
    const vr = sc.getBoundingClientRect();
    if (clientX < vr.left + 24) sc.scrollLeft -= 8;
    else if (clientX > vr.right - 24) sc.scrollLeft += 8;
    const rect = strip.getBoundingClientRect();
    const left = clientX - rect.left - r.grab;
    const pxs = rect.width / totalDur;
    const seg = r.startSegs.find((x) => x.id === r.id);
    if (!seg) return;
    const center = (left + ((seg.end - seg.start) * pxs) / 2) / pxs;
    const order = moveSeg(r.startSegs, r.id, dropIndex(r.startSegs, r.id, center));
    putReorder({ ...r, left, order: order === r.startSegs ? r.startSegs : order });
  };
  const dropReorder = (timeStamp: number, cancelled: boolean) => {
    const r = reorderRef.current;
    if (!r) return;
    putReorder(null);
    dragEndedAt.current = timeStamp;
    // one undo step; a cancelled gesture (the system took it) drops nothing
    if (!cancelled && r.order !== r.startSegs) p.history.commit(r.order);
    p.setSelected(r.id);
  };
  const clipPointerDown = (e: React.PointerEvent, seg: EditorSeg) => {
    // a second finger (a pinch) never arms a hold of its own (review 7)
    if (e.button !== 0 || reorderRef.current || !e.isPrimary) return;
    settleNow();
    cancelHold();
    pressOff.current?.();
    const el = e.currentTarget as HTMLElement;
    const { pointerId, clientX: x0, clientY: y0 } = e;
    const touch = e.pointerType !== "mouse";
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      if (reorderRef.current) moveReorder(ev.clientX);
      else if (holdRef.current && Math.hypot(ev.clientX - x0, ev.clientY - y0) > HOLD_SLOP_PX) {
        cancelHold();
        off();
      }
    };
    const onEnd = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      cancelHold();
      off();
      dropReorder(ev.timeStamp, ev.type === "pointercancel");
    };
    // Another finger down anywhere (a pinch-zoom starting): no hold, no
    // lift; a lifted clip goes back, nothing is committed (review 7).
    const onOther = (ev: PointerEvent) => {
      if (ev.pointerId === pointerId) return;
      cancelHold();
      off();
      if (reorderRef.current) dropReorder(ev.timeStamp, true);
    };
    const off = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onEnd);
      window.removeEventListener("pointercancel", onEnd);
      window.removeEventListener("pointerdown", onOther, true);
      if (pressOff.current === off) pressOff.current = null;
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onEnd);
    window.addEventListener("pointercancel", onEnd);
    window.addEventListener("pointerdown", onOther, true);
    pressOff.current = off;
    const timer = setTimeout(() => {
      holdRef.current = null;
      const strip = stripRef.current;
      if (!strip || !el.isConnected) {
        off();
        return;
      }
      const rect = strip.getBoundingClientRect();
      const box = el.getBoundingClientRect();
      if (touch) navigator.vibrate?.(10);
      const from = liveSegs();
      putReorder({ id: seg.id, startSegs: from, grab: x0 - box.left, left: box.left - rect.left, order: from });
    }, HOLD_MS);
    holdRef.current = { pointerId, timer };
  };
  // While a clip is lifted, a touch move drags it instead of scrolling.
  // Registered for good (not when the lift starts): a touch sequence
  // only stays cancelable if a blocking listener was there at its start.
  useEffect(() => {
    const sc = scrollRef.current;
    if (!sc) return;
    const stop = (ev: TouchEvent) => {
      if (reorderRef.current && ev.cancelable) ev.preventDefault();
    };
    sc.addEventListener("touchmove", stop, { passive: false });
    return () => sc.removeEventListener("touchmove", stop);
  }, []);

  /** A click on a clip selects it and seeks to the clicked point (not its
   *  start), so Split right after works there — not right after a trim. */
  const onClip = (seg: EditorSeg, fraction: number, timeStamp: number) => {
    p.setSelected(seg.id);
    if (timeStamp - dragEndedAt.current < 300) return;
    const d = seg.end - seg.start;
    p.seekOriginal(Math.max(seg.start, Math.min(seg.end - 0.05, seg.start + fraction * d)), seg.id);
  };

  /** A tap on a trim handle that didn't trim: what lies under the point
   *  besides the handle gets it — the selected clip (a seek there), the
   *  neighbour clip (select + seek) or a seam (review 5). */
  const tapThrough = (x: number, y: number, timeStamp: number) => {
    for (const el of document.elementsFromPoint(x, y)) {
      if (el.closest("[data-testid^='clip-trim-']")) continue;
      const seam = el.closest<HTMLElement>("[data-testid=ed-seam]");
      if (seam) {
        // the tap's point goes along: over a tiny clip it is for the clip
        seam.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, clientX: x, clientY: y, detail: 1 }));
        return;
      }
      const clipEl = el.closest<HTMLElement>("[data-seg]");
      if (!clipEl) continue;
      const seg = shown.find((s) => s.id === clipEl.dataset.seg);
      if (!seg) return;
      const r = clipEl.getBoundingClientRect();
      onClip(seg, r.width > 0 ? Math.min(1, Math.max(0, (x - r.left) / r.width)) : 0, timeStamp);
      return;
    }
  };

  // the clips get stable handlers that call the latest ones, so a trim
  // re-renders only the clips whose place changes (memo ClipView)
  /** A seam pressed: what had focus (it goes back there after Restore). */
  const seamDown = () => {
    seamPrevFocus.current = document.activeElement as HTMLElement | null;
  };
  /**
   * A seam tapped: what it removed, and Restore — as on the desktop. Only a
   * tap on the part of the seam that lies over a tiny clip (under
   * TINY_CLIP_PX: at Fit a 2 px clip is all seam, drag-6), outside the
   * seam's core (SEAM_CORE_PX around its line), is for that clip
   * (phone-tiny-seam: at the phone's opening zoom most clips are tiny, and
   * every seam next to one selected it — Restore was out of reach).
   * `clientX` null: no point (a key, a synthetic click) — the popover.
   */
  const openSeam = (
    el: HTMLElement,
    v: { a: number; b: number; kind: PieceKind; prev: string; next: string },
    timeStamp: number,
    clientX: number | null,
    clientY: number | null = null,
  ) => {
    if (clientX !== null && clientY !== null) {
      // seams closer than their hit areas (a clip of a px or two between
      // two cuts, at Fit): the later one in the strip covers the earlier
      // one's line — the tap is for the seam whose line is nearest
      const near = nearestSeam(clientX, clientY);
      if (near && near !== el) {
        near.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, clientX, clientY, detail: 1 }));
        return;
      }
    }
    if (clientX !== null) {
      // the seam line: the hit area reaches extL px to its left (--sl)
      const r = el.getBoundingClientRect();
      const line = r.left + (parseFloat(el.style.getPropertyValue("--sl")) || r.width / 2);
      const px = (id: string) => clipPxRef.current.get(id) ?? Infinity;
      const side = p.phone
        ? seamTapClip(clientX, line, px(v.prev), px(v.next), TINY_CLIP_PX, SEAM_CORE_PX)
        : seamTapClip(clientX, line, px(v.prev), px(v.next), TINY_CLIP_PX_MOUSE, SEAM_CORE_PX_MOUSE);
      const seg = side ? shown.find((x) => x.id === (side === "prev" ? v.prev : v.next)) : undefined;
      if (seg) {
        onClip(seg, 0.5, timeStamp);
        return;
      }
    }
    seamAnchor.current = el;
    // a scene the user deleted comes back alone: the pauses around it stay cut
    const own = ownCuts(p.cuts.pieces, v.a, v.b);
    setSeamOpen(
      own.length
        ? { kind: "user", len: own.reduce((n, r) => n + r.end - r.start, 0), ranges: own }
        : { kind: v.kind, len: v.b - v.a, ranges: [{ start: v.a, end: v.b }] },
    );
  };
  /**
   * A finger's own point at its last press on the strip. A phone moves the
   * click that follows a tap onto a small target near the finger (touch
   * adjustment, Chrome and Safari; the press's own target too, its point
   * is the finger's): at the opening zoom a tap on a seam's glyph went to
   * the 2–5 px clip beside it (phone-tiny-seam). The click goes to what is
   * at the finger's point, and the seam's own rule (seamTapClip) decides
   * from there.
   * A mouse (or pen) press likewise: a press during the settle after a
   * released trim (F7) ends the settle at once (settleNow), so the clip
   * pressed — where it was drawn — moves out from under a pointer that
   * doesn't; the click then went to the strip and selected nothing (CI,
   * pixel7: a clip clicked right after a trim at Fit stayed unselected).
   * It goes to what was pressed, unless the pointer itself moved off it.
   */
  const pressAt = useRef<{ x: number; y: number; seam: HTMLElement | null; clip: HTMLElement | null; touch: boolean } | null>(null);
  const stripPointerDown = (e: React.PointerEvent) => {
    pressAt.current = null;
    if (!e.isPrimary) return;
    const top = document.elementFromPoint(e.clientX, e.clientY);
    if (!top || top.closest("[data-testid^='clip-trim-']")) return;
    pressAt.current = {
      x: e.clientX,
      y: e.clientY,
      seam: top.closest<HTMLElement>("[data-testid=ed-seam]"),
      clip: top.closest<HTMLElement>("[data-seg]"),
      touch: e.pointerType === "touch",
    };
  };
  const stripClick = (e: React.MouseEvent) => {
    const at = pressAt.current;
    pressAt.current = null;
    if (!at || e.detail === 0) return;
    const t = e.target as Element;
    const own = at.seam ?? at.clip;
    if (!own || own.contains(t) || !own.isConnected) return;
    // a mouse that moved off what it pressed: no click there (as anywhere)
    if (!at.touch && Math.hypot(e.clientX - at.x, e.clientY - at.y) > HOLD_SLOP_PX) return;
    if (!at.seam && t.closest("[data-testid^='clip-trim-']")) return;
    // moved off what the finger was on: to it, at the finger's point
    e.stopPropagation();
    e.preventDefault();
    own.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, clientX: at.x, clientY: at.y, detail: 1 }));
  };
  const handlers = useRef({ onClip, clipPointerDown, startTrim, moveTrim, endTrim, seamDown, openSeam });
  useLayoutEffect(() => {
    handlers.current = { onClip, clipPointerDown, startTrim, moveTrim, endTrim, seamDown, openSeam };
  });
  const [stable] = useState(() => ({
    onClip: (seg: EditorSeg, fraction: number, timeStamp: number) => handlers.current.onClip(seg, fraction, timeStamp),
    onPress: (e: React.PointerEvent, seg: EditorSeg) => handlers.current.clipPointerDown(e, seg),
    onTrimStart: (e: React.PointerEvent, id: string, mode: "start" | "end") => handlers.current.startTrim(e, id, mode),
    onTrimMove: (e: React.PointerEvent) => handlers.current.moveTrim(e),
    onTrimEnd: (e: React.PointerEvent) => handlers.current.endTrim(e),
    onSeamDown: () => handlers.current.seamDown(),
    onSeamOpen: (
      el: HTMLElement,
      v: { a: number; b: number; kind: PieceKind; prev: string; next: string },
      timeStamp: number,
      clientX: number | null,
      clientY?: number | null,
    ) => handlers.current.openSeam(el, v, timeStamp, clientX, clientY ?? null),
  }));

  // ── seeking ─────────────────────────────────────────────────────────
  const scrubbing = useRef(false);
  const seekAtX = (clientX: number) => {
    const el = stripRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const cut = Math.max(0, Math.min(totalDur, ((clientX - rect.left) / rect.width) * totalDur));
    const at = sourceAtCut(p.segments, cut);
    if (at) p.seekOriginal(at.t, at.segId);
  };
  const scrubHandlers = {
    onPointerDown: (e: React.PointerEvent) => {
      e.currentTarget.setPointerCapture(e.pointerId);
      scrubbing.current = true;
      lastUserScrollRef.current = 0;
      seekAtX(e.clientX);
    },
    onPointerMove: (e: React.PointerEvent) => {
      if (scrubbing.current) seekAtX(e.clientX);
    },
    onPointerUp: () => {
      scrubbing.current = false;
    },
    onPointerCancel: () => {
      scrubbing.current = false;
    },
  };

  // ── playhead: DOM writes from the store ─────────────────────────────
  // (a layout effect: the settle below draws the playhead with it)
  useLayoutEffect(() => {
    // a trim is drawn as it will be committed (the ripple): the playhead too
    layout.current = { segs, pps, contentW, endW: stripDuration(segs) * pps, canZoomOut, dragging: dragSegs !== null || reorder !== null };
  });

  // ── the ripple: the clips after a trimmed one, and the seams after
  // them, are drawn in a layer each (below), moved by the change of its
  // length — one translate per move, whatever the number of clips (moved
  // one by one, the ~185 elements of 103 clips at Fit cost 9 ms of style
  // per move at 4x CPU; the layer 0.2 ms, measured). A move renders the
  // trimmed clip only (drag-12). Gone with the trim, before the release
  // anchors and settles (below). ───────────────────────────────────────
  const tailClipsRef = useRef<HTMLDivElement>(null);
  const tailSeamsRef = useRef<HTMLDivElement>(null);
  const tailAt = useRef(new WeakMap<HTMLElement, number>());
  useLayoutEffect(() => {
    // (the layers come and go with the trim: a new one starts in place)
    const px = ripple ? ripple.shift * pps : 0;
    for (const layer of [tailClipsRef.current, tailSeamsRef.current]) {
      if (!layer || tailAt.current.get(layer) === px) continue;
      nudge(layer, px);
      tailAt.current.set(layer, px);
    }
    if (!ripple && !offsetRef.current && !extentAt.current) return;
    // a trim's view (its scroll, offset, extent) with the DOM just rendered:
    // one layout per move, the frame reuses it
    const d = dragRef.current;
    if (d && trimming) writeView(d, pps);
    if (!trimming) {
      // the trim's view goes with it (its scroll stays: the release anchor)
      if (offsetRef.current && innerRef.current) nudge(innerRef.current, 0);
      offsetRef.current = 0;
      if (extentAt.current && extentRef.current) extentRef.current.style.removeProperty("left");
      extentAt.current = 0;
    }
  });
  const { toSource, segments: committed } = p;
  const { playingSeg, mode: playMode } = p;
  const drawPlayhead = useCallback(
    (st: PlayheadState) => {
      const el = playheadRef.current;
      if (!el) return;
      const L = layout.current;
      const cut = playheadCutOf(L.segs, toSource(st.mediaTime), playMode === "proxy" ? playingSeg() : null);
      if (cut === null) {
        el.style.visibility = "hidden";
        return;
      }
      const x = Math.min(Math.max(L.contentW, L.endW), cut * L.pps);
      el.style.visibility = "visible";
      el.style.transform = `translateX(${x}px)`;
      // Keep the playhead in view while it moves — unless the user just
      // scrolled or zoomed by hand.
      const sc = scrollRef.current;
      if (!sc || !L.canZoomOut || L.dragging || !st.playing) return;
      if (Date.now() - lastUserScrollRef.current < 2500) return;
      if (x < sc.scrollLeft + 24 || x > sc.scrollLeft + sc.clientWidth - 24) {
        sc.scrollTo({ left: Math.max(0, x - sc.clientWidth / 3), behavior: "smooth" });
      }
    },
    [toSource, playingSeg, playMode, lastUserScrollRef],
  );
  usePlayheadEffect(p.store, drawPlayhead);

  // ── after a committed trim (F7, drag-11) ────────────────────────────
  // The strip closed up (a start trim) and changed its length (at Fit it
  // fills the dock again): scrolled so the trimmed edge is where it was
  // let go, and everything that moved settles there from where it was
  // drawn at the release (FLIP, compositor-only transforms), so nothing
  // jumps under the finger. Reduced motion: no settle.
  useLayoutEffect(() => {
    const a = releaseAnchor.current;
    const sc = scrollRef.current;
    const el = stripRef.current;
    // (once the drag's layout is gone: all of it, the released clips drawn)
    if (!a || !sc || !el || dragSegs || trimming) return;
    releaseAnchor.current = null;
    const from = flipFrom.current;
    flipFrom.current = null;
    // (the released clips: shown before p.segments has them, see `held`)
    if (segs.some((x) => x.id === a.id)) {
      const sec = edgeAt(segs, a.id, a.mode);
      const vr = sc.getBoundingClientRect();
      sc.scrollLeft = Math.max(0, sec * (contentW / totalDur) - (a.clientX - vr.left));
      scrollLeftRef.current = sc.scrollLeft;
    }
    if (!from || typeof el.animate !== "function" || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const opts: KeyframeAnimationOptions = {
      id: SETTLE_ID,
      duration: SETTLE_MS,
      delay: SETTLE_DELAY_MS,
      easing: SETTLE_EASE,
      fill: "backwards",
    };
    // every read first, then the animations (a read after an animate() recalculates style)
    const moves: { el: HTMLElement; o: DOMRect; n: DOMRect; id: string }[] = [];
    for (const [id, o] of from.clips) {
      const c = el.querySelector<HTMLElement>(`[data-seg="${CSS.escape(id)}"]`);
      if (c) moves.push({ el: c, o, n: c.getBoundingClientRect(), id });
    }
    const seamMoves: { el: HTMLElement; dx: number; o: number }[] = [];
    for (const [key, o] of from.seams) {
      const x = el.querySelector<HTMLElement>(`[data-seam-key="${CSS.escape(key)}"]`);
      if (x) seamMoves.push({ el: x, dx: o - x.getBoundingClientRect().left, o });
    }
    // Only what is near the released edge settles, the rest is in place at
    // once (drag-12-rest: at Fit ~200 clip and seam animations made every
    // hover hit test and pre-paint of the settle slow — a 200 ms release):
    // the SETTLE_MAX nearest that move a pixel or more.
    const near = (x: number) => Math.abs(x - a.clientX);
    const clipAnims = moves
      .map(({ el: c, o, n, id }) => {
        const sx = n.width > 0.5 ? o.width / n.width : 1;
        // the trimmed clip settles around its trimmed edge (it stays exactly
        // under the finger at the release), the others around their left
        const right = from.trim.id === id && from.trim.mode === "end";
        const dx = right ? o.right - n.right : o.left - n.left;
        return { c, sx, dx, right, d: Math.min(near(o.left), near(o.right)) };
      })
      .filter((m) => Math.abs(m.dx) >= 1 || Math.abs(m.sx - 1) >= 0.01)
      .sort((x, y) => x.d - y.d)
      .slice(0, SETTLE_MAX);
    for (const { c, sx, dx, right } of clipAnims) {
      const origin = right ? "100% 50%" : "0 50%";
      c.animate(
        [
          { transform: `translateX(${dx}px) scaleX(${sx})`, transformOrigin: origin },
          { transform: "none", transformOrigin: origin },
        ],
        opts,
      );
    }
    const seamAnims = seamMoves
      .filter((m) => Math.abs(m.dx) >= 1)
      .sort((x, y) => near(x.o) - near(y.o))
      .slice(0, SETTLE_MAX);
    for (const { el: x, dx } of seamAnims) x.animate([{ translate: `${dx}px 0` }, { translate: "0 0" }], opts);
    const r = rulerRef.current;
    const k = from.pps / (contentW / totalDur);
    if (r && Math.abs(k - 1) > 0.002) {
      r.animate([{ transform: `scaleX(${k})`, transformOrigin: "0 0" }, { transform: "none", transformOrigin: "0 0" }], opts);
    }
    const ph = playheadRef.current;
    if (ph && from.playhead !== null) {
      drawPlayhead(p.store.getState());
      if (ph.style.visibility !== "hidden") {
        const dx = from.playhead - ph.getBoundingClientRect().left;
        if (Math.abs(dx) >= 0.5) ph.animate([{ translate: `${dx}px 0` }, { translate: "0 0" }], opts);
      }
    }
  }, [segs, contentW, totalDur, dragSegs, trimming, drawPlayhead, p.store]);

  // A zoom moved the strip under the view (useTimelineZoom keeps its
  // anchor): the scroll it set, and the window of clips drawn, before the
  // frame is painted — never a frame with the clips in view left out.
  useLayoutEffect(() => {
    const sc = scrollRef.current;
    if (!sc) return;
    scrollLeftRef.current = sc.scrollLeft;
    // (a trim's view: its own scroll, below 0 too — zoomScroll set it)
    const x = dragRef.current ? dragRef.current.eff : sc.scrollLeft;
    setScrollX((was) => (Math.abs(was - x) > 1 ? x : was));
  }, [contentW]);

  // re-place after a layout change (zoom, edit) without a new frame
  useEffect(() => {
    drawPlayhead(p.store.getState());
  }, [contentW, segs, drawPlayhead, p.store]);

  // ── selection tools ─────────────────────────────────────────────────
  const selSeg = p.selected ? shown.find((x) => x.id === p.selected && !x.disabled) : undefined;
  /** The selected clip's middle in the view (px from its left), clamped into it: the phone's zoom anchor. */
  const selAnchor = () => {
    const sc = scrollRef.current;
    const c = selSeg && stripRef.current?.querySelector<HTMLElement>(`[data-seg="${CSS.escape(selSeg.id)}"]`);
    if (!sc || !c) return viewW / 2;
    const r = c.getBoundingClientRect();
    const v = sc.getBoundingClientRect();
    return Math.min(v.width, Math.max(0, r.left + r.width / 2 - v.left));
  };
  const canSplitSel = useMemo(
    () => (st: PlayheadState) => splittableIndex(committed, toSource(st.mediaTime)) !== -1,
    [committed, toSource],
  );
  const canSplit = usePlayhead(p.store, canSplitSel);
  const clipBtn = useRef<HTMLButtonElement>(null);
  const [clipMenuFor, setClipMenuFor] = useState<string | null>(null);
  const clipMenu = !!selSeg && clipMenuFor === selSeg.id;
  const setClipMenu = (open: boolean | ((o: boolean) => boolean)) =>
    setClipMenuFor(() => {
      const next = typeof open === "function" ? open(clipMenu) : open;
      return next && selSeg ? selSeg.id : null;
    });

  // each tool in a box of its own: where one ends and the next begins
  const btn = `${p.phone ? s.mb : s.gb} ${s.tool}`;
  const icon = 16;
  const tools = selSeg ? (
    <>
      <button
        type="button"
        className={btn}
        aria-disabled={!canSplit}
        title={canSplit ? t("editor.splitTip") : t("app.timeline.splitUnavailable")}
        aria-label={t("editor.split")}
        onClick={p.onSplit}
        data-testid="ed-split"
      >
        <Scissors size={icon} strokeWidth={1.75} aria-hidden />
        <span className={s.toolLabel}>{t("editor.split")}</span>
      </button>
      <button
        ref={clipBtn}
        type="button"
        className={btn}
        aria-haspopup="dialog"
        aria-expanded={clipMenu}
        title={t("editor.clipTip")}
        aria-label={t("editor.clip")}
        onClick={() => setClipMenu((m) => !m)}
        data-testid="ed-clip-menu"
      >
        <Ellipsis size={icon} strokeWidth={1.75} aria-hidden />
        <span className={s.toolLabel}>{t("editor.clip")}</span>
      </button>
      {clipMenu && (
        <Popover
          anchor={clipBtn}
          onClose={() => setClipMenu(false)}
          label={t("editor.clipTip")}
          placement="above"
          width={352}
          testId="ed-clip-popover"
        >
          <ClipControls seg={selSeg} segments={p.segments} history={p.history} />
        </Popover>
      )}
    </>
  ) : null;

  // Delete stands apart from the others, at the row's end: next to Split it
  // was hit by mistake, again and again (owner, Dec 26)
  const deleteTool = selSeg ? (
      <button
        type="button"
        className={`${btn} ${s.toolDelete} ${p.phone ? s.ico : ""}`}
        title={t("editor.deleteTip")}
        aria-label={t("editor.delete")}
        onClick={p.onDelete}
        disabled={!canDelete(p.segments, selSeg.id)}
        data-testid="ed-delete"
      >
        <Trash2 size={icon} strokeWidth={1.75} aria-hidden />
        {!p.phone && <span>{t("editor.delete")}</span>}
      </button>
  ) : null;

  // zoom slider: log scale between fit and max
  const zoomRange = Math.log(Math.max(maxPps / fitPps, 1.0001));
  const zoomVal = Math.round((Math.log(effPps / fitPps) / zoomRange) * 100) || 0;

  const joinPx = p.phone ? JOIN_PX_PHONE : JOIN_PX;
  // the clips end to end, a trim as it will be committed (stripLayout) ...
  const { clips, seamViews } = useMemo(() => layOut(segs, joinPx), [segs, joinPx]);
  // ... drawn during a trim as one element per move: everything but the
  // trimmed clip (and its seams) is made once, from the clips at the press
  // (drag-12-rest: one element per move, not 200), the clips after it in
  // the ripple's layers (moved by the ripple effect above)
  const rest = useMemo(() => (trimming ? layOut(trimming.startSegs, joinPx) : null), [trimming, joinPx]);
  // Between trims the ripple's layers split after the selected clip, made
  // in the background (deferred): a trim starts on the selected clip, so
  // its press finds the clips after it in their layer and moves none to
  // another parent (moved, React makes each anew: the press of a clip's
  // first trim was a 140 ms task at CPU x4 on 103 clips, measured, and
  // selecting another clip as much again). A reorder keeps the order it
  // started from meanwhile: a clip that crosses the split stays in its
  // layer (both draw alike at rest), none is made anew under the finger.
  const splitSrc = reorder ? reorder.startSegs : shown;
  const splitOrder = useMemo(
    () =>
      splitSrc
        .filter((x) => !x.disabled)
        .map((x) => x.id)
        .join("\n"),
    [splitSrc],
  );
  const splitSel = useDeferredValue(p.selected);
  const splitIds = useDeferredValue(splitOrder);
  const splitTail = useMemo(() => {
    const ids = splitIds.split("\n");
    const k = splitSel ? ids.indexOf(splitSel) : -1;
    return k >= 0 && k < ids.length - 1 ? new Set(ids.slice(k + 1)) : null;
  }, [splitSel, splitIds]);
  // drawn width of every clip (px): how far a seam's hit area may reach into it
  const clipPx = useMemo(() => new Map(clips.map((c) => [c.seg.id, c.width * pps - c.padL - c.padR])), [clips, pps]);
  useLayoutEffect(() => {
    clipPxRef.current = clipPx;
    drawnRef.current = {
      clips: clips.map((c) => ({ id: c.seg.id, x0: c.left * pps, x1: (c.left + c.width) * pps, padL: c.padL, padR: c.padR })),
      seams: seamViews.map((v) => ({ key: `${v.prev}>${v.next}`, x: v.x * pps })),
    };
  }, [clipPx, clips, seamViews, pps]);
  const pieces = p.cuts.pieces;
  // The seams' kinds of the clips at rest, once per edit; a trim's moves
  // look them up and work out only the trimmed clip's own seam (a trim
  // never grows into footage another clip plays — trimBounds) —
  // drag-12-rest: every move ran ~100 × gapKind over all pieces.
  const restKinds = useMemo(() => {
    const m = new Map<string, PieceKind | null>();
    const live = shown.filter((x) => !x.disabled);
    for (let k = 0; k + 1 < live.length; k++) {
      const a = live[k].end;
      const b = live[k + 1].start;
      if (Math.abs(b - a) > 0.02) m.set(`${a}|${b}`, seamIsCut(shown, a, b) ? gapKind(pieces, a, b) : null);
    }
    return m;
  }, [shown, pieces]);
  const seamKinds = useMemo(
    // a seam that jumps across a clip playing elsewhere (a reorder) is a
    // move, not a cut: drawn as one, no kind, no Restore (review 2/8)
    () =>
      seamViews.map((v) => {
        const k = restKinds.get(`${v.a}|${v.b}`);
        return k !== undefined ? k : seamIsCut(segs, v.a, v.b) ? gapKind(pieces, v.a, v.b) : null;
      }),
    [seamViews, restKinds, pieces, segs],
  );

  // ── seam popover: what was removed, and Restore ─────────────────────
  const restoreSeam = () => {
    if (!seamOpen) return;
    p.cuts.restore(seamOpen.ranges);
    setSeamOpen(null);
    // The restored seam is gone; never leave focus on another seam button
    // (Space would open its popover, single-key shortcuts would stop):
    // back to what had it before, else nowhere (review 9).
    setTimeout(() => {
      const isSeam = (el: Element | null) => !!el?.closest?.("[data-testid=ed-seam]");
      const ae = document.activeElement;
      if (ae && ae !== document.body && !isSeam(ae)) return;
      const prev = seamPrevFocus.current;
      seamPrevFocus.current = null;
      if (prev && prev.isConnected && prev !== document.body && !isSeam(prev)) prev.focus({ preventScroll: true });
      else (ae as HTMLElement | null)?.blur?.();
    }, 0);
  };

  // the filmstrip: tiles at the clips' height, for the window around the view
  const [clipH, setClipH] = useState(p.phone ? 80 : 52);
  useEffect(() => {
    const el = stripRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      const h = el.clientHeight;
      if (h > 0) setClipH(h);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const film = p.film ?? null;
  const filmWin = filmWindow(scrollX, viewW);

  // (during a trim to where its clips end: the edit may have grown past the strip)
  const rulerDur = ripple ? stripDuration(segs) : totalDur;
  const rulerW = ripple ? rulerDur * pps : contentW;
  const { marks, labelStep } = rulerMarks(scrollX, rulerW, rulerDur, viewW, p.phone ? 48 : 64);

  // the frame grid: while trimming, around the visible part of the trimmed clip
  const fps = p.fps && p.fps > 0 ? exactFps(p.fps) : 0;
  const frameLines = useMemo(() => {
    if (!trimming || !fps || pps / fps < FRAME_GRID_PX) return [];
    const c = clips.find((x) => x.seg.id === trimming.id);
    if (!c) return [];
    const lo = (scrollX - 40) / pps;
    const hi = (scrollX + viewW + 40) / pps;
    // the clip's own footage plus what a trim can grow into on the moving
    // side, counted from the visible window (mechanics.trimFrameGrid)
    return trimFrameGrid({ left: c.left, start: c.seg.start, end: c.seg.end }, trimming.mode, lo, hi, fps).map(
      (x) => x * pps,
    );
  }, [trimming, pps, fps, clips, scrollX, viewW]);
  // the trimmed clip's bounds as at the press (the readout's frame snap)
  const trimBnds = useMemo(
    () => (trimming ? trimBounds(trimming.startSegs, trimming.id, p.duration) : null),
    [trimming, p.duration],
  );
  // the trimmed clip got shorter than MIN_CLIP_S: it goes on release (state-3)
  const removing = !!trimming && trimRemoves(segs, trimming.id);
  const readout = (() => {
    if (!trimming) return null;
    const c = clips.find((x) => x.seg.id === trimming.id);
    if (!c) return null;
    const edge = trimming.mode === "start" ? c.seg.start : c.seg.end;
    const at = trimming.mode === "start" ? c.left : c.left + c.width;
    const x = at * pps;
    // centred on the edge; near an end of the view it leans inward, whole
    // on screen up to the edge at the view's end (trimAt keeps it there)
    const inward = (room: number) => Math.min(1, Math.max(0, 1 - room / READOUT_LEAN_PX));
    const lean = -50 * (1 + inward(scrollX + viewW - x) - inward(x - scrollX));
    if (removing) return { x, lean, text: t("editor.trim.remove"), removing: true, edge: undefined };
    // the frame the export cuts at (the handle itself moves in 0.01 s): the
    // nearest frame of the edge the release commits — releaseTrim's frame
    // snap, which keeps a kept clip at MIN_CLIP_S or more (a frame on,
    // then) and a bound exact; an edge not moved commits nothing ...
    const moved = edge !== (trimming.mode === "start" ? trimming.start0 : trimming.end0);
    const snapped =
      moved && trimBnds
        ? snapTrimToFrame(segs, trimming.id, trimming.mode, trimBnds, fps, MIN_CLIP_S).find((x) => x.id === trimming.id)
        : undefined;
    const used = frameEdge(snapped ? (trimming.mode === "start" ? snapped.start : snapped.end) : edge, fps);
    // ... read on the ruler's clock: the edited video's time where the strip
    // draws the edge. The source time read as another second (owner: "29,30 s"
    // above a ruler at 24,0). data-edge keeps the source second.
    const shown = Math.max(0, at + (used - edge));
    return { x, lean, text: `${shown.toFixed(2).replace(".", dec)} s`, removing: false, edge: used };
  })();
  const magnified = boost !== undefined;

  // ── the phone's tool row: icons only where the tools and the zoom
  // buttons don't fit with their names (measured, any language) ────────
  const ctxRef = useRef<HTMLDivElement>(null);
  const [compact, setCompact] = useState(false);
  const needW = useRef(0);
  const hasTools = !!selSeg;
  useLayoutEffect(() => {
    const el = ctxRef.current;
    if (!el || compact) return;
    if (el.scrollWidth > el.clientWidth + 1) {
      needW.current = el.scrollWidth;
      setCompact(true);
    }
  }, [compact, hasTools, lang, p.phone]);
  useEffect(() => {
    const el = ctxRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth >= needW.current) setCompact(false);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [p.phone]);

  // ── the clips and seams as elements (made once per trim for all but
  // the trimmed clip: `rest`) ────────────────────────────────────────
  const { lo: filmLo, hi: filmHi } = filmWin;
  const selId = p.selected;
  const gone = p.justDeleted ?? null;
  const trimId = trimming?.id ?? null;
  const restPx = useMemo(
    () => (rest ? new Map(rest.clips.map((c) => [c.seg.id, c.width * pps - c.padL - c.padR])) : new Map<string, number>()),
    [rest, pps],
  );
  // (a primitive copy: the compiler can't tell decimalSeparator's result is one)
  const decStr = `${dec}`;
  // a short edit draws every clip (cheap); a long one only those near the view
  const cull = clips.length > CULL_MIN_CLIPS;
  // where the ripple draws the clips after a trimmed one, in 256 px steps:
  // the window they are culled and tiled for (filmWindow reaches a view
  // width past the view, so a step behind still covers it)
  const cullShift = ripple ? Math.round((ripple.shift * pps) / 256) * 256 : 0;
  const restCtx = useMemo<ElCtx>(
    () => ({
      pps,
      selected: selId,
      reorder: null,
      trimId,
      removing: false,
      film,
      clipH,
      lo: filmLo,
      hi: filmHi,
      cull,
      after: rippleAfter,
      shift: cullShift,
      clipPx: restPx,
      gone,
      t,
      dec: decStr,
      stable,
    }),
    [pps, selId, trimId, film, clipH, filmLo, filmHi, cull, rippleAfter, cullShift, restPx, gone, t, decStr, stable],
  );
  const restClipEls = useMemo(() => (rest ? rest.clips.map((c) => clipElement(c, restCtx)) : null), [rest, restCtx]);
  const restSeamEls = useMemo(
    () => (rest && !reorder ? rest.seamViews.map((v) => seamElement(v, restKinds.get(`${v.a}|${v.b}`) ?? null, restCtx)) : null),
    [rest, restCtx, restKinds, reorder],
  );
  const ctx: ElCtx = {
    ...restCtx,
    reorder: reorder ? { id: reorder.id, left: reorder.left } : null,
    removing,
    clipPx,
  };
  const clipEl = (c: ClipLay | undefined) => (c ? clipElement(c, ctx) : null);
  const seamEl = (v: SeamView, kind: PieceKind | null) => seamElement(v, kind, ctx);
  // during a trim: the clips up to the trimmed one (it drawn live) and the
  // seams before it, then the ripple's layers — the clips after it, the
  // seams after them (all seams still over all clips). Between trims split
  // the same way after the selected clip (splitTail), the clips as laid
  // out now.
  let headClips: React.ReactNode[] | null = null;
  let tailClips: React.ReactNode[] | null = null;
  let headSeams: React.ReactNode[] | null = null;
  let tailSeams: React.ReactNode[] | null = null;
  if (!trimming && splitTail) {
    headClips = [];
    tailClips = [];
    const inTail = new Set<string>();
    for (const c of clips) {
      // the selected clip never in the moving layer, the split not made
      // yet for it either: a trim of it would make it anew there, and its
      // handle would lose the pointer it captured
      const tail = splitTail.has(c.seg.id) && c.seg.id !== p.selected;
      (tail ? tailClips : headClips).push(clipEl(c));
      if (tail) inTail.add(c.seg.id);
    }
    if (!reorder) {
      headSeams = [];
      tailSeams = [];
      for (const v of seamViews) (inTail.has(v.prev) ? tailSeams : headSeams).push(seamEl(v, seamKinds[v.k]));
    }
  } else if (rest && restClipEls && trimming && rippleAfter) {
    headClips = [];
    tailClips = [];
    restClipEls.forEach((el, k) => {
      const id = rest.clips[k].seg.id;
      if (id === trimming.id) headClips!.push(clipEl(clips.find((c) => c.seg.id === trimming.id)));
      else (rippleAfter.has(id) ? tailClips! : headClips!).push(el);
    });
    if (restSeamEls) {
      headSeams = [];
      tailSeams = [];
      restSeamEls.forEach((el, k) => {
        const v = rest.seamViews[k];
        if (v.prev === trimming.id || v.next === trimming.id) {
          // the trimmed clip's own seams, where the trim has them now
          const live = seamViews.find((x) => x.prev === v.prev && x.next === v.next);
          if (live) headSeams!.push(seamEl(live, seamKinds[live.k]));
        } else (rippleAfter.has(v.prev) ? tailSeams! : headSeams!).push(el);
      });
      // a cut the trim opens next to its clip (the footage touched at the press)
      for (const v of seamViews) {
        if ((v.prev === trimming.id || v.next === trimming.id) && !rest.seamViews.some((r) => r.prev === v.prev && r.next === v.next)) {
          headSeams.push(seamEl(v, seamKinds[v.k]));
        }
      }
    }
  }

  const strip = (
    <div
      ref={scrollRef}
      className={s.strip}
      data-testid="timeline-scroll"
      data-magnified={magnified || undefined}
      data-touch-trim={trimming?.touch || undefined}
      onPointerDownCapture={stripPointerDown}
      onClickCapture={stripClick}
      onScroll={(e) => {
        if (!scrubbing.current) lastUserScrollRef.current = Date.now();
        const x = e.currentTarget.scrollLeft;
        scrollLeftRef.current = x;
        // during a trim: a scroll this dock didn't write (a wheel) moves the
        // trim's view with it — the edge follows the finger from there
        const d = dragRef.current;
        if (d && Math.abs(x - (wroteScroll.current ?? Math.max(0, d.eff))) > 1) {
          d.eff = x - offsetRef.current;
          wroteScroll.current = x;
        }
        const at = d ? d.eff : x;
        cancelAnimationFrame(scrollRaf.current);
        scrollRaf.current = requestAnimationFrame(() => setScrollX(at));
      }}
    >
      <div ref={innerRef} className={s.stripInner} style={{ width: contentW }}>
        <div ref={rulerRef} className={s.ruler} data-testid="timeline-ruler" {...scrubHandlers}>
          {marks.map((m) =>
            !tickShown(m.kind, pps) ? null : (
              <span
                key={m.t}
                className={s.tick}
                data-kind={m.kind}
                style={{
                  left: m.x,
                  height: m.kind === "major" ? 7 : m.kind === "second" ? 4 : m.kind === "half" ? 3 : 2,
                  background:
                    m.kind === "major"
                      ? "rgba(255,255,255,.26)"
                      : m.kind === "second"
                        ? "rgba(255,255,255,.12)"
                        : "rgba(255,255,255,.09)",
                }}
              />
            ),
          )}
          {marks
            .filter((m) => m.kind === "major" && m.x < rulerW - 24)
            .map((m) => (
              <span key={`l${m.t}`} className={`${s.mono} ${s.tickLabel}`} style={{ left: m.x }}>
                {labelStep < 1 ? m.t.toFixed(1).replace(".", dec) : fmtClock(m.t)}
              </span>
            ))}
        </div>
        <div ref={stripRef} className={s.clips} data-reordering={reorder ? true : undefined}>
          {headClips ?? clips.map((c) => clipEl(c))}
          {tailClips && (
            <div ref={tailClipsRef} className={s.rippleTail} data-moving={trimming ? true : undefined}>
              {tailClips}
            </div>
          )}
          {frameLines.map((x) => (
            <span key={x} className={s.frameLine} style={{ left: x }} aria-hidden />
          ))}
          {!reorder && (headSeams ?? seamViews.map((v) => seamEl(v, seamKinds[v.k])))}
          {!reorder && tailSeams && (
            <div ref={tailSeamsRef} className={s.rippleTail} data-moving={trimming ? true : undefined}>
              {tailSeams}
            </div>
          )}
        </div>
        <div
          ref={playheadRef}
          className={s.playhead}
          aria-hidden
          data-testid="ed-playhead"
          data-trim={readout ? true : undefined}
        >
          <div className={s.playheadLine} />
          <div className={s.playheadGrab} {...scrubHandlers}>
            <svg viewBox="0 0 12 14" width="12" height="14">
              <path
                d="M1.5 0.5 H10.5 A1 1 0 0 1 11.5 1.5 V8.4 L6 13.4 L0.5 8.4 V1.5 A1 1 0 0 1 1.5 0.5 Z"
                fill="#FFFFFF"
                stroke="#0D0D10"
                strokeOpacity={0.6}
              />
            </svg>
          </div>
        </div>
        {/* over the playhead, which stands on the trimmed edge (in the
            clips' layer it was under it: its line crossed the digits) */}
        {readout && (
          <span
            className={`${s.mono} ${s.trimReadout}`}
            style={{ left: readout.x, transform: `translateX(${readout.lean}%)` }}
            data-removing={readout.removing || undefined}
            data-edge={readout.edge}
            data-testid="ed-trim-readout"
          >
            {readout.text}
          </span>
        )}
        <span ref={extentRef} className={s.stripExtent} aria-hidden />
      </div>
      {seamOpen && (
        <Popover
          anchor={seamAnchor}
          onClose={() => setSeamOpen(null)}
          label={t(KIND_NAME[seamOpen.kind])}
          placement="above"
          width={260}
          testId="ed-seam-popover"
        >
          <div className={s.seamPop}>
            <div className={s.seamPopHead}>
              <span className={s.kindDot} style={{ background: KIND_COLOR[seamOpen.kind] }} aria-hidden />
              <span>{t(KIND_NAME[seamOpen.kind])}</span>
            </div>
            <div className={s.seamPopText}>
              {t("editor.seam.removed", { len: fmtSeconds(seamOpen.len, dec) })}
            </div>
            <button type="button" className={s.mi} onClick={restoreSeam} data-testid="ed-seam-restore">
              <RotateCcw size={14} strokeWidth={1.75} aria-hidden />
              <span>{t("editor.seam.restore")}</span>
            </button>
          </div>
        </Popover>
      )}
    </div>
  );

  if (p.phone) {
    return (
      <section className={s.dock} aria-label={t("editor.timeline")} data-testid="ed-timeline">
        <div ref={ctxRef} className={s.phoneCtx} data-compact={compact || undefined}>
          {tools}
          {/* drag-6: zoom without a pinch (44 px targets), next to a selected
              clip's tools — around that clip (the default state keeps the
              phone's ten-control budget) */}
          {selSeg && (
            <>
              <button
                type="button"
                className={`${btn} ${s.ico}`}
                aria-label={t("app.timeline.zoomOutAria")}
                title={t("app.timeline.zoomOutTitle")}
                disabled={!canZoomOut}
                onClick={() => zoomOut(selAnchor())}
                data-testid="timeline-zoom-out"
              >
                <Minus size={16} strokeWidth={1.75} aria-hidden />
              </button>
              <button
                type="button"
                className={`${btn} ${s.ico}`}
                aria-label={t("app.timeline.zoomInAria")}
                title={t("app.timeline.zoomInTitle")}
                disabled={!zoom.canZoomIn}
                onClick={() => zoomIn(selAnchor())}
                data-testid="timeline-zoom-in"
              >
                <Plus size={16} strokeWidth={1.75} aria-hidden />
              </button>
              <span className={s.flex1} />
              {deleteTool}
            </>
          )}
          {!selSeg && p.note}
        </div>
        {strip}
        <div className={s.phoneLegend}>
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className={`${s.mono} ${s.cutsFrom}`}>{fmtClock(p.duration)}</span>
            <span aria-hidden style={{ color: "var(--ed-text-3)" }}>→</span>
            <span className={`${s.mono} ${s.cutsTo}`}>{fmtClock(cutDuration(shown))}</span>
          </span>
        </div>
      </section>
    );
  }
  return (
    <section className={s.dock} aria-label={t("editor.timeline")} data-testid="ed-timeline">
      <div className={s.dockBar}>
        {tools}
        {deleteTool}
        <span className={s.flex1} />
        {canZoomOut && (
          <button
            type="button"
            className={s.gb}
            title={t("editor.fitTip").replace("⇧Z", kbd("⇧Z"))}
            onClick={() => zoom.fit()}
            data-testid="timeline-zoom-fit"
          >
            {t("app.timeline.fit")}
          </button>
        )}
        <div className={s.zoomBox}>
          <Minus size={14} strokeWidth={1.75} aria-hidden />
          <input
            type="range"
            className={`${s.range} ${s.zoom}`}
            min={0}
            max={100}
            step={1}
            value={Math.max(0, Math.min(100, zoomVal))}
            aria-label={t("editor.zoom")}
            title={t("editor.zoomTip")}
            data-testid="ed-zoom"
            onChange={(e) => {
              const v = Number(e.target.value);
              if (v <= 0) zoom.fit();
              else zoomTo(fitPps * Math.exp((v / 100) * zoomRange), viewW / 2);
            }}
          />
          <Plus size={14} strokeWidth={1.75} aria-hidden />
        </div>
      </div>
      {strip}
    </section>
  );
});

/** A cut seam's button (memo: a trim re-draws only the seams that move, drag-12). */
const SeamButton = memo(function SeamButton({
  kind,
  own,
  x,
  extL,
  extR,
  a,
  b,
  prev,
  next,
  nearSel,
  dec,
  onDown,
  onOpen,
}: {
  kind: PieceKind;
  /** A scene was just deleted here: the one join that is marked. */
  own: boolean;
  /** The boundary, px in the strip. */
  x: number;
  extL: number;
  extR: number;
  a: number;
  b: number;
  prev: string;
  next: string;
  nearSel: boolean;
  dec: string;
  onDown: () => void;
  onOpen: (
    el: HTMLElement,
    v: { a: number; b: number; kind: PieceKind; prev: string; next: string },
    timeStamp: number,
    clientX: number | null,
    clientY?: number | null,
  ) => void;
}) {
  const t = useT();
  const label = t("editor.seam.label", { kind: t(KIND_NAME[kind]), len: fmtSeconds(b - a, dec) });
  // the press's own x: a click's is whole px (the line is fractional)
  const downX = useRef<number | null>(null);
  return (
    <button
      type="button"
      className={s.seam}
      data-seam={kind}
      data-own={own || undefined}
      data-seam-key={`${prev}>${next}`}
      data-prev={prev}
      data-testid="ed-seam"
      tabIndex={-1}
      style={{
        left: x - extL,
        width: extL + extR,
        pointerEvents: nearSel ? "none" : undefined,
        ["--sl" as string]: `${extL}px`,
      }}
      title={label}
      aria-label={label}
      aria-haspopup="dialog"
      onPointerDown={(e) => {
        downX.current = e.clientX;
        onDown();
      }}
      // a key or a synthetic click (detail 0): no point to go by
      onClick={(e) => {
        const x = e.detail > 0 ? (downX.current !== null && Math.abs(downX.current - e.clientX) < 2 ? downX.current : e.clientX) : null;
        downX.current = null;
        onOpen(e.currentTarget, { a, b, kind, prev, next }, e.timeStamp, x, x === null ? null : e.clientY);
      }}
    >
      <span className={s.seamLine} />
    </button>
  );
});

const ClipView = memo(function ClipView({
  seg,
  index,
  selected,
  lifted,
  removing,
  left,
  width,
  title,
  film,
  filmH,
  filmLo,
  filmHi,
  onClip,
  onPress,
  onTrimStart,
  onTrimMove,
  onTrimEnd,
}: {
  seg: EditorSeg;
  index: number;
  selected: boolean;
  lifted: boolean;
  /** Being trimmed away: it goes on release. */
  removing: boolean;
  left: number;
  width: number;
  title: string;
  film: FilmSource | null;
  filmH: number;
  /** The part of the clip filmstrip tiles are drawn for (px from its left
   *  edge, clamped to it: clipElement). */
  filmLo: number;
  filmHi: number;
  onClip: (seg: EditorSeg, fraction: number, timeStamp: number) => void;
  onPress: (e: React.PointerEvent, seg: EditorSeg) => void;
  onTrimStart: (e: React.PointerEvent, id: string, mode: "start" | "end") => void;
  onTrimMove: (e: React.PointerEvent) => void;
  onTrimEnd: (e: React.PointerEvent) => void;
}) {
  const d = seg.end - seg.start;
  const fi = seg.fadeIn ? Math.min(50, (seg.fadeIn / Math.max(d, 0.01)) * 100) : 0;
  const fo = seg.fadeOut ? Math.min(50, (seg.fadeOut / Math.max(d, 0.01)) * 100) : 0;
  const speed = seg.speed ?? 1;
  const volume = seg.volume ?? 1;
  return (
    <div
      className={s.clip}
      data-selected={selected}
      data-lifted={lifted || undefined}
      data-removing={removing || undefined}
      data-testid={`clip-${index}`}
      data-seg={seg.id}
      title={title}
      // --hin: how far a phone trim handle reaches into the clip: 41 px (the
      // 44 px target with the 3 px outside), never past the clip's middle —
      // on a short clip the end handle (on top) covered the start handle,
      // so dragging the start trimmed the end (drag-5); a tap on it that
      // doesn't trim reaches the clip below (review 5)
      style={{ left, width, ["--hin" as string]: `${Math.max(2, Math.min(41, width / 2))}px` }}
      onPointerDown={(e) => onPress(e, seg)}
      onContextMenu={(e) => e.preventDefault()}
      onClick={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        onClip(seg, r.width > 0 ? Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) : 0, e.timeStamp);
      }}
    >
      <div className={s.clipBody} data-film={film ? true : undefined}>
        {film && (
          <Filmstrip
            film={film}
            start={seg.start}
            end={seg.end}
            // the window relative to the clip, clamped to it: a clip that
            // an edit only shifts (inside the window) keeps its tiles as is
            left={0}
            width={width}
            h={filmH}
            lo={filmLo}
            hi={filmHi}
          />
        )}
        {fi > 0 && (
          <div
            className={s.fadeRamp}
            style={{ left: 0, width: `${fi}%`, background: "linear-gradient(90deg, rgba(0,0,0,.6), transparent)" }}
          />
        )}
        {fo > 0 && (
          <div
            className={s.fadeRamp}
            style={{ right: 0, width: `${fo}%`, background: "linear-gradient(270deg, rgba(0,0,0,.6), transparent)" }}
          />
        )}
        {width > 56 && (speed !== 1 || volume !== 1) && (
          <span className={s.clipBadge}>
            {speed !== 1 && <span className={`${s.badge} ${s.mono}`}>{speed}×</span>}
            {volume !== 1 && <span className={`${s.badge} ${s.mono}`}>{Math.round(volume * 100)}%</span>}
          </span>
        )}
      </div>
      <div className={s.clipRing} />
      {selected &&
        (["start", "end"] as const).map((m) => (
          <div
            key={m}
            className={s.handle}
            style={m === "start" ? { left: -2 } : { right: -2 }}
            data-testid={`clip-trim-${m}`}
            onPointerDown={(e) => {
              // a finger beside the handle: the browser moves its press onto
              // a small target nearby, and a swipe that began on the next
              // clip trimmed this one away. The handle takes only what is on it.
              if (e.pointerType === "touch") {
                const r = e.currentTarget.getBoundingClientRect();
                if (e.clientX < r.left - 0.5 || e.clientX > r.right + 0.5) return;
              }
              onTrimStart(e, seg.id, m);
            }}
            onPointerMove={onTrimMove}
            onPointerUp={onTrimEnd}
            onPointerCancel={onTrimEnd}
            onClick={(e) => e.stopPropagation()}
          >
            <span />
          </div>
        ))}
    </div>
  );
});

const SPEEDS = [0.75, 1, 1.25, 1.5, 2];

/** ⋯ Clip: speed, volume + mute, fades, reset (plan ClipPopover). */
function ClipControls({ seg, segments, history }: { seg: EditorSeg; segments: EditorSeg[]; history: TimelineHistory }) {
  const t = useT();
  const patch = (x: Partial<EditorSeg>) =>
    history.commit(patchSeg(segments, seg.id, x), `${seg.id}:${Object.keys(x).sort().join(",")}`);
  const vol = seg.volume ?? 1;
  return (
    <div style={{ padding: "4px 0" }}>
      <div className={s.popRow}>
        <span className={s.popRowLabel}>{t("app.timeline.speed")}</span>
        <div className={s.seg} role="group" aria-label={t("app.timeline.speed")}>
          {SPEEDS.map((v) => (
            <button
              key={v}
              type="button"
              className={`${s.segBtn} ${s.mono}`}
              aria-pressed={(seg.speed ?? 1) === v}
              onClick={() => patch({ speed: v })}
            >
              {v}×
            </button>
          ))}
        </div>
      </div>
      <div className={s.popRow}>
        <span className={s.popRowLabel}>{t("app.timeline.volume")}</span>
        <input
          type="range"
          className={s.range}
          min={0}
          max={2.5}
          step={0.05}
          value={vol}
          aria-label={t("app.timeline.volume")}
          onChange={(e) => patch({ volume: Number(e.target.value) })}
        />
        <span className={`${s.popValue} ${s.mono}`}>{Math.round(vol * 100)}%</span>
        <button
          type="button"
          className={`${s.gb} ${s.sm}`}
          aria-label={t("editor.clip.mute")}
          aria-pressed={vol === 0}
          title={t("editor.clip.mute")}
          onClick={() => patch({ volume: vol === 0 ? 1 : 0 })}
        >
          <X size={12} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
      {(["fadeIn", "fadeOut"] as const).map((k) => (
        <div className={s.popRow} key={k}>
          <span className={s.popRowLabel}>{t(k === "fadeIn" ? "app.timeline.fadeIn" : "app.timeline.fadeOut")}</span>
          <input
            type="range"
            className={s.range}
            min={0}
            max={2}
            step={0.1}
            value={seg[k] ?? 0}
            aria-label={t(k === "fadeIn" ? "app.timeline.fadeIn" : "app.timeline.fadeOut")}
            onChange={(e) => patch({ [k]: Number(e.target.value) })}
          />
          <span className={`${s.popValue} ${s.mono}`}>{(seg[k] ?? 0).toFixed(1)} s</span>
        </div>
      ))}
      <div className={s.msep} />
      <button type="button" className={s.mi} onClick={() => patch({ speed: 1, volume: 1, fadeIn: 0, fadeOut: 0 })}>
        {t("app.timeline.resetEffects")}
      </button>
    </div>
  );
}
