import { Video } from "@remotion/media";
import {
  AbsoluteFill,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Background } from "../components/Background";
import { Phone, PHONE } from "../components/Phone";
import { C, CAPTION_FONT, FONT, LINEAR, OUT, SAFE } from "../theme";

// Caption line in the phone + the matching benefit under it, one at a time.
const BEATS = [
  { from: 12, caption: ["THREE", "THINGS"], benefit: "Bad takes: gone" },
  { from: 50, caption: ["I WISH", "I KNEW"], benefit: "Pauses: gone" },
  { from: 88, caption: ["BEFORE", "POSTING"], benefit: "Captions: on" },
] as const;
const BEAT_LENGTH = 38;
const PHONE_TOP = 330;

export const Result: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();

  return (
    <AbsoluteFill style={{ fontFamily: FONT, fontWeight: 700 }}>
      <Background />

      <div
        style={{
          position: "absolute",
          top: SAFE.top,
          left: SAFE.side,
          right: SAFE.side,
          textAlign: "center",
          color: C.textStrong,
          fontSize: 88,
          lineHeight: 1.05,
          letterSpacing: "-0.03em",
          opacity: interpolate(frame, [6, 16], [0, 1], OUT),
        }}
      >
        Upload. Get this back.
      </div>

      <Phone style={{ top: PHONE_TOP }}>
        <Video
          name="Finished video"
          src={staticFile("video/hero.mp4")}
          muted
          premountFor={fps}
          objectFit="cover"
          style={{ position: "absolute", width: "100%", height: "100%" }}
        />
        {BEATS.map((b, bi) => {
          const last = bi === BEATS.length - 1;
          const end = last ? durationInFrames : b.from + BEAT_LENGTH;
          return (
            <AbsoluteFill
              key={b.from}
              style={{
                display: frame >= b.from && frame < end ? "flex" : "none",
                flexDirection: "row",
                flexWrap: "wrap",
                alignContent: "flex-end",
                justifyContent: "center",
                gap: "0px 22px",
                // A line that is too wide for the phone wraps to two.
                padding: "0 36px 190px",
                fontFamily: CAPTION_FONT,
                fontWeight: 400,
                fontSize: 104,
                lineHeight: 1,
                WebkitTextStroke: "10px #000",
                paintOrder: "stroke fill",
              }}
            >
              {b.caption.map((word, wi) => (
                <span
                  key={word}
                  style={{
                    color: frame >= b.from + wi * 14 + 14 || wi === 0 ? "#ffe14d" : "#fff",
                    opacity: frame >= b.from + wi * 14 ? 1 : 0,
                    rotate: wi === 0 ? "-3deg" : "2deg",
                    // Caption pop is video content, not UI motion.
                    scale: interpolate(
                      frame,
                      [b.from + wi * 14, b.from + wi * 14 + 4, b.from + wi * 14 + 8],
                      [0.7, 1.12, 1],
                      LINEAR,
                    ),
                  }}
                >
                  {word}
                </span>
              ))}
            </AbsoluteFill>
          );
        })}
      </Phone>

      {BEATS.map((b, bi) => {
        const last = bi === BEATS.length - 1;
        return (
          <div
            key={b.benefit}
            style={{
              position: "absolute",
              top: PHONE_TOP + PHONE.height + 48,
              left: 0,
              right: 0,
              display: "flex",
              justifyContent: "center",
              opacity:
                interpolate(frame, [b.from, b.from + 8], [0, 1], OUT) *
                (last
                  ? 1
                  : interpolate(
                      frame,
                      [b.from + BEAT_LENGTH - 5, b.from + BEAT_LENGTH],
                      [1, 0],
                      LINEAR,
                    )),
              translate: interpolate(
                frame,
                [b.from, b.from + 8],
                ["0px 12px", "0px 0px"],
                OUT,
              ),
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 20,
                padding: "22px 44px",
                borderRadius: 999,
                backgroundColor: C.surface1,
                border: `2px solid ${C.borderStrong}`,
                color: C.textStrong,
                fontSize: 56,
                letterSpacing: "-0.02em",
              }}
            >
              <svg width="48" height="48" viewBox="0 0 24 24" fill="none">
                <circle cx="12" cy="12" r="11" fill={C.cmdKeep} />
                <path
                  d="M7 12.5l3.2 3.2L17 9"
                  stroke={C.surface0}
                  strokeWidth="2.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              {b.benefit}
            </div>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};
