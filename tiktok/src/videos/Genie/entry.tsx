import { Composition, registerRoot } from "remotion";
import { VIDEO } from "../../theme";
import { Genie, GENIE_FRAMES } from "./index";

const Root: React.FC = () => <Composition id="Genie" component={Genie} durationInFrames={GENIE_FRAMES} {...VIDEO} />;
registerRoot(Root);
