import { Composition, registerRoot } from "remotion";
import { CaptionsDemo, CaptionsType, DEMO_FRAMES } from "./CaptionsDemo";

// Test scenes of the captions piece; not part of any video.
const Root: React.FC = () => (
  <>
    <Composition id="CaptionsDemo" component={CaptionsDemo} durationInFrames={DEMO_FRAMES} fps={30} width={1080} height={1920} />
    <Composition id="CaptionsType" component={CaptionsType} durationInFrames={30} fps={30} width={1080} height={1920} />
  </>
);
registerRoot(Root);
