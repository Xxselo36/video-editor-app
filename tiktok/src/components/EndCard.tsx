import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { C, FONT, OUT } from "../theme";
import { Background } from "./Background";
import { LogoMark } from "./Logo";

type EndCardProps = {
  /** One or two short lines under the logo. */
  readonly tagline?: readonly string[];
};

/**
 * The closing card of every video: logo, one line, cleocuts.com. Complete
 * after 22 frames, so it works at 2 s (60 frames), the length to use after
 * a trend twist; a product demo may hold it for 3 s.
 */
export const EndCard: React.FC<EndCardProps> = ({
  tagline = ["Edit your videos", "by talking."],
}) => {
  const frame = useCurrentFrame();

  return (
    <AbsoluteFill style={{ fontFamily: FONT, fontWeight: 700 }}>
      <Background />
      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          paddingBottom: 160,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 28,
            opacity: interpolate(frame, [0, 10], [0, 1], OUT),
            translate: interpolate(frame, [0, 10], ["0px 12px", "0px 0px"], OUT),
          }}
        >
          <LogoMark size={170} />
          <span
            style={{
              color: C.textStrong,
              fontSize: 150,
              letterSpacing: "-0.02em",
            }}
          >
            CleoCuts
          </span>
        </div>
        <div
          style={{
            marginTop: 48,
            color: C.textBody,
            fontSize: 68,
            lineHeight: 1.15,
            letterSpacing: "-0.02em",
            textAlign: "center",
            opacity: interpolate(frame, [6, 16], [0, 1], OUT),
          }}
        >
          {tagline.map((line) => (
            <div key={line}>{line}</div>
          ))}
        </div>
        <div
          style={{
            marginTop: 72,
            padding: "30px 64px",
            borderRadius: 999,
            backgroundColor: C.brandSolid,
            boxShadow: "0 0 0 2px rgba(139,92,246,0.5), 0 0 80px rgba(139,92,246,0.4)",
            color: "#fff",
            fontSize: 72,
            letterSpacing: "-0.02em",
            opacity: interpolate(frame, [12, 22], [0, 1], OUT),
            translate: interpolate(frame, [12, 22], ["0px 12px", "0px 0px"], OUT),
          }}
        >
          cleocuts.com
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
