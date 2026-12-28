import { Composition, registerRoot } from "remotion";
import { FACES_FRAMES, FigureFaces, FigureLooks, FigurePoses, FigureSpectral, POSES_FRAMES } from "./FigureDemo";

// Test scenes of the figure; not part of any video.
const Root: React.FC = () => (
  <>
    <Composition id="FigureLooks" component={FigureLooks} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="FigurePoses" component={FigurePoses} durationInFrames={POSES_FRAMES} fps={30} width={1080} height={1920} />
    <Composition id="FigureFaces" component={FigureFaces} durationInFrames={FACES_FRAMES} fps={30} width={1080} height={1920} />
    <Composition id="FigureSpectral" component={FigureSpectral} durationInFrames={120} fps={30} width={1080} height={1920} />
  </>
);
registerRoot(Root);
