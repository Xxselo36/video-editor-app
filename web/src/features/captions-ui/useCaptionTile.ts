"use client";
/**
 * The picture of one style tile (tile.ts), for the start screen and the
 * editor's Style tab. Its still is drawn once the tile is (nearly) on
 * screen, where its fonts load, and again when the sample changes.
 *
 * A tile that was just picked speaks its sample, and so does one a mouse
 * rests on: that is how the style moves. One tile at a time, none by
 * itself, none for someone who wants less motion.
 */
import { useEffect, useRef, useState, type PointerEvent, type RefObject } from "react";
import type { SnapshotEngine } from "./snapshot";
import { drawCaptionTile, playCaptionTile, type CaptionTileInput } from "./tile";

export type TileState = "idle" | "loading" | "done";

/** How long a mouse rests on a tile before it speaks (ms): none does on the way to another. */
const HOVER_MS = 140;

/** The tile that is speaking; the next one to start ends it. */
let speaking: AbortController | null = null;

type Tile = {
  play(): void;
  /** Plays when the mouse is still there in a moment. */
  hover(): void;
  stop(): void;
  dispose(): void;
};

function captionTile(
  canvas: HTMLCanvasElement,
  load: () => Promise<SnapshotEngine>,
  input: Omit<CaptionTileInput, "engine">,
  onState: (next: (now: TileState) => TileState) => void,
): Tile {
  const gone = new AbortController();
  // there once the still is drawn
  let engine: SnapshotEngine | null = null;
  // picked while its fonts were loading
  let waiting = false;
  let voice: AbortController | null = null;
  let timer = 0;

  const stop = () => {
    window.clearTimeout(timer);
    waiting = false;
    voice?.abort();
    voice = null;
  };
  const play = () => {
    stop();
    if (!engine) {
      waiting = true;
      return;
    }
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    speaking?.abort();
    voice = speaking = new AbortController();
    void playCaptionTile(canvas, { engine, ...input }, voice.signal);
  };
  const draw = async () => {
    const loaded = await load().catch(() => null);
    if (!loaded || gone.signal.aborted) return;
    const drawn = await drawCaptionTile(
      canvas,
      { engine: loaded, ...input },
      { signal: gone.signal, onFontsLoading: () => onState((now) => (now === "done" ? now : "loading")) },
    );
    if (gone.signal.aborted) return;
    if (!drawn) {
      // Its fonts didn't load: the stage stays empty, without the sign of loading.
      onState((now) => (now === "loading" ? "idle" : now));
      return;
    }
    canvas.dataset.drawn = "";
    onState(() => "done");
    engine = loaded;
    if (waiting) play();
  };

  const io = new IntersectionObserver(
    (entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      io.disconnect();
      void draw();
    },
    { rootMargin: "120px" },
  );
  io.observe(canvas);
  return {
    play,
    hover() {
      timer = window.setTimeout(play, HOVER_MS);
    },
    stop,
    dispose() {
      stop();
      gone.abort();
      io.disconnect();
    },
  };
}

export function useCaptionTile({
  load,
  selected,
  off = false,
  presetId,
  overrides,
  words,
  lang,
  docVersion,
}: Omit<CaptionTileInput, "engine"> & {
  /** The caption engine (the same function on every render). */
  load: () => Promise<SnapshotEngine>;
  selected: boolean;
  /** Nothing to draw (the style can't write the sample). */
  off?: boolean;
}): {
  canvas: RefObject<HTMLCanvasElement | null>;
  state: TileState;
  /** Speaks the sample once more (a tap on the picked tile). */
  play: () => void;
  /** For the tile's button. */
  hover: Record<"onPointerEnter" | "onPointerLeave", (e: PointerEvent) => void>;
} {
  const canvas = useRef<HTMLCanvasElement>(null);
  const tile = useRef<Tile | null>(null);
  const [state, setState] = useState<TileState>("idle");

  useEffect(() => {
    if (!canvas.current || off) return;
    const made = captionTile(canvas.current, load, { presetId, overrides, words, lang, docVersion }, setState);
    tile.current = made;
    return () => {
      made.dispose();
      tile.current = null;
    };
  }, [load, off, presetId, overrides, words, lang, docVersion]);

  const was = useRef(selected);
  useEffect(() => {
    if (was.current === selected) return;
    was.current = selected;
    if (selected) tile.current?.play();
    else tile.current?.stop();
  }, [selected]);

  return {
    canvas,
    state,
    play: () => tile.current?.play(),
    // (A finger fires these too, around its tap.)
    hover: {
      onPointerEnter: (e) => {
        if (e.pointerType === "mouse") tile.current?.hover();
      },
      onPointerLeave: (e) => {
        if (e.pointerType === "mouse") tile.current?.stop();
      },
    },
  };
}
