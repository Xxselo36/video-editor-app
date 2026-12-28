import { loadFont } from "@remotion/fonts";
import { useEffect, useMemo, useState } from "react";
import {
  AbsoluteFill,
  continueRender,
  delayRender,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { LINEAR, OUT } from "../theme";
import { type Narration, toFrame } from "./narration";

const FAMILY = "Baloo2Caption";
const WEIGHT = 800;
/** Type size, px. A caption wider than `MAX_WIDTH` is set smaller until it fits. */
const SIZE = 132;
const MAX_WIDTH = 860;
/** Black edge around the letters at full size, px. */
const OUTLINE = 14;
const YELLOW = "#FFE600";
/** Added to every space of a caption of several words, in em: the outlines eat most of the font's own. */
const WORD_GAP = 0.12;
/** Seconds a caption stays after its last sound when nothing is said. */
const HOLD = 0.5;
/** A word on screen for less than this, in seconds (3 frames at 30 fps), is a flicker and not a caption. */
const FLICKER = 0.1;
/** Names that keep their spelling in a caption. */
const NAMES: Record<string, string> = { cleocuts: "CleoCuts" };
/** Half the x-height of Baloo 2, in em: lower-case letters are centred on `y`. */
const MIDDLE = 0.23;

// Baloo 2 ExtraBold, SIL Open Font License 1.1 (assets/caption-fonts/LICENSES).
const fontLoaded = loadFont({
  family: FAMILY,
  url: staticFile("fonts/Baloo2-ExtraBold.ttf"),
  weight: String(WEIGHT),
});

let ruler: CanvasRenderingContext2D | null = null;
/** Width of a caption at full size, px. Right only once the font has loaded. */
const widthOf = (text: string): number => {
  ruler ??= document.createElement("canvas").getContext("2d");
  if (!ruler) throw new Error("no 2d context");
  ruler.font = `${WEIGHT} ${SIZE}px ${FAMILY}`;
  return ruler.measureText(text).width + (text.split(" ").length - 1) * WORD_GAP * SIZE;
};

/** True once the caption font can be measured; no frame is rendered before. */
const useCaptionFont = (): boolean => {
  const [handle] = useState(() => delayRender("Loading the caption font"));
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    fontLoaded.then(() => setLoaded(true));
  }, []);
  // Also released when the caption is unmounted first, so a render never waits for a caption that is gone.
  useEffect(() => {
    if (loaded) continueRender(handle);
    return () => continueRender(handle);
  }, [loaded, handle]);
  return loaded;
};

export type CaptionMark = {
  /** Fill instead of yellow, for example a voice command's colour. */
  color?: string;
  /** Shown as given instead of the spoken word(s). */
  text?: string;
  /** Show this word and the next `join` words as one caption. */
  join?: number;
};

/** One caption: what is shown from which frame, and the frame it is gone. */
type Cue = { text: string; color: string; from: number; until: number; replaced: boolean };

/** A word as shown: lower case, no punctuation except apostrophes and hyphens inside it; names keep their spelling. */
const shown = (word: string): string => {
  const clean = word
    .toLowerCase()
    .replace(/['‘]/g, "’")
    .replace(/[^\p{L}\p{N}’-]/gu, "")
    .replace(/^[’-]+|[’-]+$/g, "");
  return NAMES[clean] ?? clean;
};

const toCues = (narration: Narration, marks: Record<number, CaptionMark>, fps: number): Cue[] => {
  const { words } = narration;
  const from = words.map((w) => toFrame(w.start, fps));
  const flicker = Math.ceil(FLICKER * fps);
  const cues: Cue[] = [];
  for (let i = 0; i < words.length; ) {
    const mark = marks[i];
    let last = Math.min(words.length - 1, i + Math.max(0, mark?.join ?? 0));
    // A word the next one would replace before it can be read ("a" in "as a
    // ghost" lasts one frame) shares its caption with that word. Marked words are left alone.
    while (!mark && last + 1 < words.length && !marks[last + 1] && from[last + 1] - from[last] < flicker) {
      last++;
    }
    cues.push({
      text:
        mark?.text ??
        words
          .slice(i, last + 1)
          .map((w) => shown(w.text))
          .join(" "),
      color: mark?.color ?? YELLOW,
      from: from[i],
      until: toFrame(words[last].end + HOLD, fps),
      replaced: false,
    });
    i = last + 1;
  }
  return cues.map((cue, k) => {
    const next = cues[k + 1];
    return next && next.from <= cue.until ? { ...cue, until: next.from, replaced: true } : cue;
  });
};

const NO_MARKS: Record<number, CaptionMark> = {};

/**
 * The narrator's words on screen, one at a time, each from the frame in
 * which it starts to sound. A word pops in and is replaced by the next; half
 * a second after the voice stops the caption is gone. Lay it over the
 * picture, outside the 3D canvas.
 */
export const Captions: React.FC<{
  readonly narration: Narration;
  /** Frame at which the narration (its audio) starts. */
  readonly offset?: number;
  /** Where the middle of the letters sits, 0 (top of the frame) to 1 (bottom). */
  readonly y?: number;
  /** By word index: another colour, other text, or several words as one caption. */
  readonly marks?: Record<number, CaptionMark>;
}> = ({ narration, offset = 0, y = 0.64, marks = NO_MARKS }) => {
  const frame = useCurrentFrame() - offset;
  const { fps, width, height } = useVideoConfig();
  const loaded = useCaptionFont();
  const cues = useMemo(() => toCues(narration, marks, fps), [narration, marks, fps]);

  let cue: Cue | undefined;
  for (const candidate of cues) {
    if (candidate.from > frame) break;
    cue = candidate;
  }
  if (!loaded || !cue || cue.text === "" || frame >= cue.until) {
    return null;
  }

  const size = Math.min(SIZE, (SIZE * MAX_WIDTH) / widthOf(cue.text));
  const box = 3 * SIZE;

  return (
    <AbsoluteFill>
      <svg
        width={width}
        height={box}
        style={{
          position: "absolute",
          top: y * height - box / 2,
          overflow: "visible",
          filter: `drop-shadow(0 ${0.07 * SIZE}px ${0.09 * SIZE}px rgba(4, 3, 14, 0.62))`,
          scale: interpolate(frame - cue.from, [0, 2, 4], [0.72, 1.06, 1], OUT),
          opacity: cue.replaced ? 1 : interpolate(frame, [cue.until - 3, cue.until], [1, 0], LINEAR),
        }}
      >
        <text
          x={width / 2}
          y={box / 2 + MIDDLE * size}
          textAnchor="middle"
          fontFamily={FAMILY}
          fontWeight={WEIGHT}
          fontSize={size}
          fill={cue.color}
          stroke="#000"
          strokeWidth={(2 * OUTLINE * size) / SIZE}
          strokeLinejoin="round"
          paintOrder="stroke"
          wordSpacing={WORD_GAP * size}
        >
          {cue.text}
        </text>
      </svg>
    </AbsoluteFill>
  );
};
