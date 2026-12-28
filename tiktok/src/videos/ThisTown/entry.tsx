import { Composition, registerRoot } from "remotion";
import { VIDEO } from "../../theme";
import { THIS_TOWN_FRAMES, ThisTown } from "./index";

const Root: React.FC = () => <Composition id="ThisTown" component={ThisTown} durationInFrames={THIS_TOWN_FRAMES} {...VIDEO} />;
registerRoot(Root);
