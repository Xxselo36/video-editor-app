import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { AbsoluteFill, useVideoConfig } from "remotion";
import { BrandTag } from "../../components/BrandTag";
import { EndCard } from "../../components/EndCard";
import { Demo } from "./Demo";
import { Hook } from "./Hook";
import { Result } from "./Result";

/** Product demo: "Messed up a take? Just say “Cleo cut”." */
export const CleoCutDemo: React.FC = () => {
  const { fps } = useVideoConfig();

  return (
    <AbsoluteFill>
      <TransitionSeries>
        <TransitionSeries.Sequence name="Hook" durationInFrames={72} premountFor={fps}>
          <Hook />
        </TransitionSeries.Sequence>
        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: 8 })}
        />
        <TransitionSeries.Sequence name="Demo" durationInFrames={270} premountFor={fps}>
          <Demo />
        </TransitionSeries.Sequence>
        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: 8 })}
        />
        <TransitionSeries.Sequence name="Result" durationInFrames={140} premountFor={fps}>
          <Result />
        </TransitionSeries.Sequence>
        <TransitionSeries.Transition
          presentation={fade()}
          timing={linearTiming({ durationInFrames: 8 })}
        />
        <TransitionSeries.Sequence name="End card" durationInFrames={75} premountFor={fps}>
          <EndCard />
        </TransitionSeries.Sequence>
      </TransitionSeries>
      {/* The end card starts at 72 + 270 + 140 - 3 * 8 = 458. */}
      <BrandTag hideFrom={460} />
    </AbsoluteFill>
  );
};
