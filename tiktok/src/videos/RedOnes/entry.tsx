import { Composition, registerRoot } from "remotion";
import { VIDEO } from "../../theme";
import { RED_ONES_FRAMES, RedOnes } from "./index";

const Root: React.FC = () => <Composition id="RedOnes" component={RedOnes} durationInFrames={RED_ONES_FRAMES} {...VIDEO} />;
registerRoot(Root);
