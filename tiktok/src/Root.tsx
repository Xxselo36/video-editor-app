import { Composition, Folder } from "remotion";
import { EndCard } from "./components/EndCard";
import { CleoCutDemo } from "./videos/CleoCutDemo";
import { Demo } from "./videos/CleoCutDemo/Demo";
import { Hook } from "./videos/CleoCutDemo/Hook";
import { Result } from "./videos/CleoCutDemo/Result";

// TikTok: 9:16, 1080x1920, 30 fps.
export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="CleoCutDemo"
        component={CleoCutDemo}
        durationInFrames={533}
        fps={30}
        width={1080}
        height={1920}
      />
      <Folder name="Scenes">
        <Composition id="Hook" component={Hook} durationInFrames={72} fps={30} width={1080} height={1920} />
        <Composition id="Demo" component={Demo} durationInFrames={270} fps={30} width={1080} height={1920} />
        <Composition id="Result" component={Result} durationInFrames={140} fps={30} width={1080} height={1920} />
        <Composition
          id="EndCard"
          component={EndCard}
          durationInFrames={60}
          fps={30}
          width={1080}
          height={1920}
          defaultProps={{ tagline: ["Edit your videos", "by talking."] }}
        />
      </Folder>
    </>
  );
};
