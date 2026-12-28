import {
  AbsoluteFill,
  interpolate,
  random,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Background } from "../../components/Background";
import { CommandChip } from "../../components/CommandChip";
import { Creator } from "../../components/Creator";
import { Phone } from "../../components/Phone";
import { Sfx } from "../../components/Sfx";
import { C, CONTENT_TOP, FONT, LINEAR, MOVE, OUT, SAFE, VIDEO } from "../../theme";

type Take = {
  readonly from: number; // take starts (frames)
  readonly cmdAt: number; // command is spoken
  readonly end: number; // next take starts
  readonly words: string;
  readonly command: string;
  readonly color: string;
  readonly kept: boolean;
  readonly width: number; // on the tape, px
};

// One source template: the three takes always behave the same way.
const TAKES: readonly Take[] = [
  {
    from: 14,
    cmdAt: 78,
    end: 104,
    words: "Okay so today I wanna, uh… wait",
    command: "Cleo cut",
    color: C.cmdCut,
    kept: false,
    width: 300,
  },
  {
    from: 104,
    cmdAt: 166,
    end: 188,
    words: "Three things I wish I knew before posting.",
    command: "Cleo keep",
    color: C.cmdKeep,
    kept: true,
    width: 320,
  },
  {
    from: 188,
    cmdAt: 232,
    end: 270,
    words: "Number one: just hit record.",
    command: "Cleo finish",
    color: C.cmdFinish,
    kept: true,
    width: 240,
  },
];

const PHONE = { width: 560, height: 996, top: CONTENT_TOP + 140 };
const TAPE = { top: PHONE.top + PHONE.height + 40, height: 104, width: 920 };
const CHIP_HOLD = 24;

const Waveform: React.FC<{ seed: string; color: string }> = ({ seed, color }) => (
  <div
    style={{
      position: "absolute",
      inset: 0,
      display: "flex",
      alignItems: "center",
      gap: 6,
      padding: "0 14px",
    }}
  >
    {new Array(40).fill(0).map((_, i) => (
      <div
        key={i}
        style={{
          flex: "0 0 6px",
          height: 14 + random(`${seed}-${i}`) * 56,
          borderRadius: 3,
          backgroundColor: color,
        }}
      />
    ))}
  </div>
);

export const Demo: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const active = TAKES.find((t) => frame >= t.from && frame < t.end) ?? TAKES[2];
  const chipOn = frame >= active.cmdAt && frame < active.cmdAt + CHIP_HOLD;
  const words = active.words.split(" ");
  const perWord = (active.cmdAt - 10 - active.from) / words.length;
  const seconds = Math.floor(frame / fps);

  return (
    <AbsoluteFill style={{ fontFamily: FONT, fontWeight: 700 }}>
      <Background />

      <div
        style={{
          position: "absolute",
          top: CONTENT_TOP,
          left: SAFE.side,
          right: SAFE.side,
          textAlign: "center",
          color: C.textStrong,
          fontSize: 88,
          lineHeight: 1.05,
          letterSpacing: "-0.03em",
          // Gone before the next scene's headline fades in at the same place.
          opacity:
            interpolate(frame, [0, 10], [0, 1], OUT) *
            interpolate(frame, [252, 262], [1, 0], LINEAR),
        }}
      >
        Say it while you film.
      </div>

      <Phone
        width={PHONE.width}
        top={PHONE.top}
        glow={chipOn ? active.color : undefined}
        style={{
          translate: interpolate(frame, [0, 14], ["0px 40px", "0px 0px"], OUT),
        }}
      >
        <Creator talking={!chipOn} />

        {/* Camera chrome */}
        <div
          style={{
            position: "absolute",
            top: 34,
            left: 34,
            display: "flex",
            alignItems: "center",
            gap: 14,
            padding: "10px 22px",
            borderRadius: 999,
            backgroundColor: "rgba(0,0,0,0.55)",
            color: "#fff",
            fontSize: 34,
            fontVariantNumeric: "tabular-nums",
          }}
        >
          <span
            style={{
              width: 20,
              height: 20,
              borderRadius: 999,
              backgroundColor: "#ff4b4b",
              opacity: frame % fps < fps / 2 ? 1 : 0.35,
            }}
          />
          REC 0:{String(seconds).padStart(2, "0")}
        </div>

        {/* What the creator is saying */}
        <div
          style={{
            position: "absolute",
            left: 30,
            right: 30,
            bottom: 56,
            minHeight: 180,
            display: "flex",
            flexWrap: "wrap",
            alignContent: "flex-end",
            justifyContent: "center",
            gap: "4px 13px",
            color: "#fff",
            fontSize: 47,
            lineHeight: 1.15,
            textShadow: "0 3px 16px rgba(0,0,0,0.9)",
            opacity: interpolate(
              frame,
              [active.cmdAt - 4, active.cmdAt + 2],
              [1, 0],
              LINEAR,
            ),
          }}
        >
          {words.map((w, i) => (
            <span
              key={`${active.from}-${i}`}
              style={{
                opacity: interpolate(
                  frame,
                  [active.from + i * perWord, active.from + i * perWord + 4],
                  [0, 1],
                  LINEAR,
                ),
              }}
            >
              {w}
            </span>
          ))}
        </div>

        {/* The spoken command */}
        <AbsoluteFill
          style={{
            alignItems: "center",
            justifyContent: "flex-end",
            paddingBottom: 84,
          }}
        >
          <CommandChip
            command={active.command}
            color={active.color}
            fontSize={62}
            style={{
              opacity:
                interpolate(frame, [active.cmdAt, active.cmdAt + 5], [0, 1], OUT) *
                interpolate(
                  frame,
                  [active.cmdAt + CHIP_HOLD - 5, active.cmdAt + CHIP_HOLD],
                  [1, 0],
                  LINEAR,
                ),
              scale: interpolate(
                frame,
                [active.cmdAt, active.cmdAt + 10],
                [0.8, 1],
                OUT,
              ),
            }}
          />
        </AbsoluteFill>
      </Phone>

      {/* The tape: every take lands here; cut ones close up. */}
      <div
        style={{
          position: "absolute",
          top: TAPE.top,
          left: (VIDEO.width - TAPE.width) / 2,
          width: TAPE.width,
          height: TAPE.height,
          borderRadius: 28,
          backgroundColor: C.surface1,
          border: `2px solid ${C.border}`,
          display: "flex",
          alignItems: "center",
          padding: 12,
          boxSizing: "border-box",
          opacity: interpolate(frame, [6, 16], [0, 1], OUT),
        }}
      >
        {TAKES.map((t) => {
          const decided = interpolate(frame, [t.cmdAt, t.cmdAt + 6], [0, 1], OUT);
          return (
            <div
              key={t.from}
              style={{
                position: "relative",
                flex: "0 0 auto",
                height: "100%",
                overflow: "hidden",
                borderRadius: 18,
                backgroundColor: C.surface2,
                width:
                  interpolate(frame, [t.from, t.cmdAt], [0, t.width], LINEAR) *
                  (t.kept
                    ? 1
                    : interpolate(frame, [t.cmdAt + 12, t.end - 2], [1, 0], MOVE)),
                marginRight:
                  frame < t.from
                    ? 0
                    : t.kept
                      ? 10
                      : interpolate(frame, [t.cmdAt + 12, t.end - 2], [10, 0], MOVE),
              }}
            >
              <Waveform seed={t.words} color={C.borderStrong} />
              <div
                style={{
                  position: "absolute",
                  inset: 0,
                  opacity: decided,
                  backgroundColor: `${t.kept ? C.cmdKeep : C.cmdCut}33`,
                  border: `3px solid ${t.kept ? C.cmdKeep : C.cmdCut}`,
                  borderRadius: 18,
                  boxSizing: "border-box",
                }}
              >
                <Waveform seed={t.words} color={t.kept ? C.cmdKeep : C.cmdCut} />
              </div>
            </div>
          );
        })}
        {/* "Cleo finish" closes the tape. */}
        <div
          style={{
            flex: "0 0 10px",
            height: "100%",
            borderRadius: 5,
            backgroundColor: C.cmdFinish,
            boxShadow: `0 0 30px ${C.cmdFinish}`,
            opacity: interpolate(frame, [232, 238], [0, 1], OUT),
          }}
        />
      </div>

      <Sfx name="pop" at={78} />
      <Sfx name="close" at={90} volume={0.4} />
      <Sfx name="pop" at={166} />
      <Sfx name="confirm" at={172} volume={0.35} />
      <Sfx name="pop" at={232} />
    </AbsoluteFill>
  );
};
