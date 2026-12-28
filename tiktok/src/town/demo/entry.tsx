import { Composition, registerRoot } from "remotion";
import { Foundations } from "./Foundations";

// Test scenes of the town kit; not part of any video.
const Root: React.FC = () => (
  <Composition id="Foundations" component={Foundations} durationInFrames={90} fps={30} width={1080} height={1920} />
);
registerRoot(Root);
