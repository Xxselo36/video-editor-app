import { Composition, registerRoot } from "remotion";
import { SoundDemo, SoundTracks } from "./SoundDemo";

// Test scenes of the sound kit; not part of any video. SoundCheck has no
// picture, for measuring the mix:
//   npx remotion render src/town/demo/sound-entry.tsx SoundCheck <file>.wav
const Root: React.FC = () => (
  <>
    <Composition
      id="SoundDemo"
      component={SoundDemo}
      durationInFrames={360}
      fps={30}
      width={1080}
      height={1920}
    />
    <Composition
      id="SoundCheck"
      component={SoundTracks}
      durationInFrames={1950}
      fps={30}
      width={1080}
      height={1920}
    />
  </>
);
registerRoot(Root);
