import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { C, CONTENT_BOTTOM, FONT, SAFE, VIDEO } from "../../theme";
import { Bed, Cue, type CueName, CUES } from "../Sound";
import { Foundations } from "./Foundations";

const frames = (seconds: number): number => Math.round(seconds * VIDEO.fps);

const HIT = frames(7.5);
/** Seconds of the tension left out, so that it ends on the hit. */
const TENSION_SKIP = 5;
/**
 * Every cue once in 12 s, in the order of a story: a cut, the unease, the
 * rise into the reveal, and what comes after it. The tension and the riser
 * both stop on the frame of the hit.
 */
const PLAN: readonly {
  readonly name: CueName;
  readonly at: number;
  readonly skip?: number;
}[] = [
  { name: "whoosh-soft", at: frames(0.3) },
  {
    name: "tension",
    at: HIT - frames(CUES.tension.accent - TENSION_SKIP),
    skip: TENSION_SKIP,
  },
  { name: "riser", at: HIT - frames(CUES.riser.accent) },
  { name: "hit", at: HIT },
  { name: "sparkle", at: HIT + frames(0.4) },
  { name: "relief", at: HIT + frames(0.5) },
];

const LABEL = 250;
const ROW = 58;

/** One line of the plan: a name, and a bar from the start to the end of the sound that fills as it plays. */
const Track: React.FC<{
  readonly label: string;
  readonly from: number;
  readonly length: number;
  /** Frame inside the sound that a cut belongs on; drawn as a tick. */
  readonly accent?: number;
}> = ({ label, from, length, accent }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const share = (f: number): string => `${(100 * f) / durationInFrames}%`;
  const played = Math.min(Math.max(frame - from, 0), length);
  const sounding = frame >= from && frame < from + length;

  return (
    <div style={{ display: "flex", alignItems: "center", height: ROW }}>
      <div
        style={{ width: LABEL, color: sounding ? C.textStrong : C.textMuted }}
      >
        {label}
      </div>
      <div style={{ position: "relative", flex: 1, height: 22 }}>
        <div
          style={{
            position: "absolute",
            left: share(from),
            width: share(length),
            height: "100%",
            borderRadius: 6,
            backgroundColor: C.borderStrong,
          }}
        />
        <div
          style={{
            position: "absolute",
            left: share(from),
            width: share(played),
            height: "100%",
            borderRadius: 6,
            backgroundColor: C.brandHover,
          }}
        />
        {accent === undefined ? null : (
          <div
            style={{
              position: "absolute",
              left: share(from + accent),
              top: -7,
              width: 4,
              marginLeft: -2,
              height: 36,
              borderRadius: 2,
              backgroundColor: C.textStrong,
            }}
          />
        )}
      </div>
    </div>
  );
};

/**
 * The sound of the demo alone, with no picture. As the composition
 * SoundCheck it runs past the bed's loop point (60 s) and renders to a WAV
 * in seconds, to measure what the renderer makes of the tracks.
 */
export const SoundTracks: React.FC = () => (
  <>
    <Bed />
    {PLAN.map(({ name, at, skip }) => (
      <Cue key={name} name={name} at={at} skip={skip} />
    ))}
  </>
);

/** Test scene for the sound: the bed and every cue once, with the plan drawn on top so a still frame shows what is sounding. */
export const SoundDemo: React.FC = () => {
  const frame = useCurrentFrame();
  const { durationInFrames, fps } = useVideoConfig();

  return (
    <AbsoluteFill>
      <Foundations />
      <SoundTracks />
      <div
        style={{
          position: "absolute",
          left: SAFE.side,
          right: SAFE.side,
          bottom: VIDEO.height - CONTENT_BOTTOM,
          padding: "26px 32px 30px",
          borderRadius: 28,
          backgroundColor: `${C.surface0}d9`,
          border: `2px solid ${C.border}`,
          fontFamily: FONT,
          fontWeight: 700,
          fontSize: 30,
          fontVariantNumeric: "tabular-nums",
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            height: ROW,
            color: C.textBody,
          }}
        >
          <span>Sound kit</span>
          <span>
            {(frame / fps).toFixed(1)} s of {durationInFrames / fps}
          </span>
        </div>
        <div style={{ position: "relative" }}>
          <Track label="bed-night" from={0} length={durationInFrames} />
          {PLAN.map(({ name, at, skip = 0 }) => (
            <Track
              key={name}
              label={name}
              from={at}
              length={frames(CUES[name].seconds - skip)}
              accent={frames(CUES[name].accent - skip)}
            />
          ))}
          <div
            style={{
              position: "absolute",
              left: LABEL,
              right: 0,
              top: 0,
              bottom: 0,
            }}
          >
            <div
              style={{
                position: "absolute",
                left: `${(100 * frame) / durationInFrames}%`,
                top: 0,
                bottom: 0,
                width: 3,
                marginLeft: -1.5,
                backgroundColor: C.accent,
              }}
            />
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
