import { interpolate, useCurrentFrame } from "remotion";
import { LINEAR } from "../../theme";
import { CameraRig, lerp3, type Vec3 } from "../CameraRig";
import { Motes } from "../Fx";
import { Night } from "../Night";
import { Stage } from "../Stage";
import { Street } from "../Street";

const LAST = 89;

/** 0 to 1 over the three seconds of a test shot, at an even pace like a dolly. */
const useTravel = (): number => interpolate(useCurrentFrame(), [0, LAST], [0, 1], LINEAR);

/** High over the start of the street, looking down its length: the opening picture. */
export const StreetHigh: React.FC = () => {
  const t = useTravel();
  return (
    <Stage>
      <Night fog={0.016} moon={[50, 66, -300]} />
      <CameraRig position={lerp3([0.9, 11.8, 21.5], [0.7, 10.6, 17.5], t)} target={[-0.5, 1.5, -46]} fov={48} />
      <Street />
      <Motes count={150} center={[0, 4.5, -10]} size={[18, 9, 50]} />
    </Stage>
  );
};

/** At eye level on the road beside a lamp, looking down the row of lamps to the gate tower. */
export const StreetLevel: React.FC = () => {
  const t = useTravel();
  return (
    <Stage>
      <Night fog={0.02} moon={[-24, 87, -277]} />
      <CameraRig position={lerp3([1.5, 1.6, 10.6], [1.75, 1.62, 8.8], t)} target={[1.86, 3.96, -20.5]} fov={48} />
      <Street />
      <Motes count={110} center={[0, 3, -6]} size={[12, 6, 26]} />
    </Stage>
  );
};

/** 30 cm above the pavement at its kerb, looking along it: the wet road mirrors the street. */
export const StreetLow: React.FC = () => {
  const t = useTravel();
  return (
    <Stage>
      <Night fog={0.022} moon={[57, 78, -270]} />
      <CameraRig position={lerp3([-3.1, 0.45, 14.4], [-3.2, 0.45, 12.8], t)} target={[-0.54, 3.07, -16.5]} fov={46} drift={0.012} />
      <Street />
      <Motes count={90} center={[-1, 1.8, 1]} size={[9, 3.6, 20]} />
    </Stage>
  );
};

// The front the last shot looks at: a house on the right with a lit window on its first floor.
const WINDOW: Vec3 = [5.6, 4.4, 7.7];

/** From the opposite pavement, across the street and up at one house front: the shot for a window scene. */
export const StreetAcross: React.FC = () => {
  const t = useTravel();
  return (
    <Stage>
      <Night fog={0.022} moon={null} />
      <CameraRig position={lerp3([-4.7, 1.65, 13.4], [-3.9, 1.7, 12.8], t)} target={WINDOW} fov={48} />
      <Street />
      <Motes count={70} center={[1.5, 3, 8.5]} size={[8, 6, 7]} />
    </Stage>
  );
};

/** Standing in the street and looking back to where it starts: the reverse angle of the other shots. */
export const StreetBack: React.FC = () => {
  const t = useTravel();
  return (
    <Stage>
      <Night fog={0.02} moon={[40, 80, 270]} />
      <CameraRig position={lerp3([0.8, 1.7, -24], [0.6, 1.75, -22.4], t)} target={[-0.6, 3.4, 6]} fov={48} />
      <Street />
      <Motes count={110} center={[0, 3, -10]} size={[12, 6, 26]} />
    </Stage>
  );
};

/** Another street: a different seed, shorter, most windows lit, no garlands. Checks that the options hold up. */
export const StreetOther: React.FC = () => {
  const t = useTravel();
  return (
    <Stage>
      <Night fog={0.018} moon={[-46, 70, -300]} />
      <CameraRig position={lerp3([-0.8, 7.4, 19], [-0.6, 6.6, 16], t)} target={[0.4, 1.8, -30]} fov={48} />
      <Street seed="mill-lane" length={60} lit={0.8} garlands={false} />
      <Motes count={120} center={[0, 4, -8]} size={[16, 8, 40]} />
    </Stage>
  );
};
