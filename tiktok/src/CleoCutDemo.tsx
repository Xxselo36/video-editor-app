import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { useVideoConfig } from "remotion";
import { Demo } from "./scenes/Demo";
import { EndCard } from "./scenes/EndCard";
import { Hook } from "./scenes/Hook";
import { Result } from "./scenes/Result";

/** Pilot 1: "Messed up a take? Just say Cleo cut." */
export const CleoCutDemo: React.FC = () => {
  const { fps } = useVideoConfig();

  return (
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
      <TransitionSeries.Sequence name="End card" durationInFrames={96} premountFor={fps}>
        <EndCard />
      </TransitionSeries.Sequence>
    </TransitionSeries>
  );
};
