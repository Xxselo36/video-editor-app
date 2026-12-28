import { Composition, Folder } from "remotion";
import { CleoCutDemo } from "./CleoCutDemo";
import { Demo } from "./scenes/Demo";
import { EndCard } from "./scenes/EndCard";
import { Hook } from "./scenes/Hook";
import { Result } from "./scenes/Result";

// TikTok: 9:16, 1080x1920, 30 fps.
export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="CleoCutDemo"
        component={CleoCutDemo}
        durationInFrames={554}
        fps={30}
        width={1080}
        height={1920}
      />
      <Folder name="Scenes">
        <Composition id="Hook" component={Hook} durationInFrames={72} fps={30} width={1080} height={1920} />
        <Composition id="Demo" component={Demo} durationInFrames={270} fps={30} width={1080} height={1920} />
        <Composition id="Result" component={Result} durationInFrames={140} fps={30} width={1080} height={1920} />
        <Composition id="EndCard" component={EndCard} durationInFrames={96} fps={30} width={1080} height={1920} />
      </Folder>
    </>
  );
};
