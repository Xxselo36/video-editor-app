import { Composition, registerRoot } from "remotion";
import { StreetAcross, StreetBack, StreetHigh, StreetLevel, StreetLow, StreetOther } from "./StreetDemo";

// Test shots of the street piece of the town kit; not part of any video.
const Root: React.FC = () => (
  <>
    <Composition id="StreetHigh" component={StreetHigh} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="StreetLevel" component={StreetLevel} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="StreetLow" component={StreetLow} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="StreetAcross" component={StreetAcross} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="StreetBack" component={StreetBack} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="StreetOther" component={StreetOther} durationInFrames={90} fps={30} width={1080} height={1920} />
  </>
);
registerRoot(Root);
