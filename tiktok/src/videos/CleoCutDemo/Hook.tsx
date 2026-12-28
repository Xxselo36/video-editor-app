import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { Background } from "../../components/Background";
import { CommandChip } from "../../components/CommandChip";
import { Sfx } from "../../components/Sfx";
import { C, FONT, OUT } from "../../theme";

export const Hook: React.FC = () => {
  const frame = useCurrentFrame();

  return (
    <AbsoluteFill style={{ fontFamily: FONT, fontWeight: 700 }}>
      <Background />
      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          gap: 56,
          paddingBottom: 160,
        }}
      >
        {/* Readable on the very first frame: it is the thumbnail. */}
        <div
          style={{
            color: C.textStrong,
            fontSize: 132,
            lineHeight: 1.02,
            letterSpacing: "-0.03em",
            textAlign: "center",
            scale: interpolate(frame, [0, 14], [1.06, 1], OUT),
          }}
        >
          Messed up
          <br />
          a take?
        </div>
        <div
          style={{
            color: C.textBody,
            fontSize: 72,
            letterSpacing: "-0.02em",
            opacity: interpolate(frame, [20, 30], [0, 1], OUT),
            translate: interpolate(frame, [20, 30], ["0px 12px", "0px 0px"], OUT),
          }}
        >
          Just say
        </div>
        <CommandChip
          command="Cleo cut"
          color={C.cmdCut}
          fontSize={120}
          style={{
            opacity: interpolate(frame, [30, 38], [0, 1], OUT),
            scale: interpolate(frame, [30, 44], [0.8, 1], OUT),
          }}
        />
      </AbsoluteFill>
      <Sfx name="pop" at={30} />
    </AbsoluteFill>
  );
};
