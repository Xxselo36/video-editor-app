import { Audio } from "@remotion/media";
import {
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { LINEAR } from "../theme";

// Our own sound design, synthesised by scripts/soundbed.py; nothing here is
// a sample. public/sfx/town/README.md says how each file is made and how
// loud it is. The files are already balanced against a narrator who peaks
// at -3 dB, so `volume` 1 is the mix level. The renderer adds the tracks up
// and limits nothing: check the peak of a finished video once. To hear the
// sound of a video without rendering its pictures, see SoundCheck in
// demo/sound-entry.tsx.

/**
 * The cues. `seconds` is the length of the file; `accent` is the second in
 * it that a cut or an impact belongs on: the tension and the riser stop at
 * their loudest, the whoosh and the relief peak in the middle. With
 * `skip` on the cue, the accent is that much earlier.
 */
export const CUES = {
  tension: { seconds: 12, accent: 12 },
  riser: { seconds: 2, accent: 2 },
  hit: { seconds: 2, accent: 0 },
  sparkle: { seconds: 1.5, accent: 0 },
  "whoosh-soft": { seconds: 0.4, accent: 0.2 },
  relief: { seconds: 4, accent: 2 },
} as const;

export type CueName = keyof typeof CUES;

/**
 * The night ambience, looped for as long as its sequence (or the video)
 * runs. It fades in over half a second and out over the last second.
 */
export const Bed: React.FC<{
  /** 1 sits under a narrator. To duck it, change it over 8 frames or more, never in one. */
  readonly volume?: number;
}> = ({ volume = 1 }) => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();
  const last = durationInFrames - 1;
  const fade = Math.min(
    interpolate(frame, [0, fps / 2], [0, 1], LINEAR),
    interpolate(frame, [last - fps, last], [1, 0], LINEAR),
  );

  return (
    <Audio
      name="bed: night"
      src={staticFile("sfx/town/bed-night.wav")}
      loop
      volume={volume * fade}
    />
  );
};

/** Frames over which a cue that starts inside its file fades in. */
const SKIP_FADE = 6;

/** One cue, starting at a frame. For where its accent falls, see `CUES`. */
export const Cue: React.FC<{
  readonly name: CueName;
  readonly at: number;
  /** 1 is the mix level. The hit peaks at -8 dB: keep it at 1 or below over speech. */
  readonly volume?: number;
  /** Seconds of the file to leave out at its start, for a shorter tension or riser; it then fades in. */
  readonly skip?: number;
}> = ({ name, at, volume = 1, skip = 0 }) => {
  const { fps } = useVideoConfig();

  return (
    <Audio
      name={`cue: ${name}`}
      src={staticFile(`sfx/town/${name}.wav`)}
      from={at}
      premountFor={fps}
      trimBefore={Math.round(skip * fps)}
      volume={
        skip > 0
          ? (f) => volume * interpolate(f, [0, SKIP_FADE], [0, 1], LINEAR)
          : volume
      }
    />
  );
};
