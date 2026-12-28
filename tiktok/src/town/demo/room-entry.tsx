import { Composition, registerRoot } from "remotion";
import { RoomAbove, RoomDesk, RoomMoods, RoomTripod, RoomWide, RoomWindow } from "./RoomDemo";

// Test scenes of the room and its props; not part of any video.
const Root: React.FC = () => (
  <>
    <Composition id="RoomWide" component={RoomWide} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="RoomTripod" component={RoomTripod} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="RoomWindow" component={RoomWindow} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="RoomMoods" component={RoomMoods} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="RoomDesk" component={RoomDesk} durationInFrames={90} fps={30} width={1080} height={1920} />
    <Composition id="RoomAbove" component={RoomAbove} durationInFrames={90} fps={30} width={1080} height={1920} />
  </>
);
registerRoot(Root);
