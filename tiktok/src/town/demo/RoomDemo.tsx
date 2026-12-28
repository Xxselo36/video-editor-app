import { interpolate, useCurrentFrame } from "remotion";
import { LINEAR } from "../../theme";
import { CameraRig, lerp3 } from "../CameraRig";
import { Figure, LOOKS } from "../Figure";
import { add, blink, FACES, idle, POSES, speak, talk } from "../poses";
import { Tripod } from "../Props";
import { ROOM, Room, type RoomMood } from "../Room";
import { Stage } from "../Stage";

const WHO = LOOKS.girl;

/** The creator on her mark, talking to the phone, or just standing when the light is off. */
const Creator: React.FC<{ readonly talking: boolean }> = ({ talking }) => {
  const frame = useCurrentFrame();
  return (
    <Figure
      look={WHO}
      position={ROOM.figure}
      pose={talking ? talk(frame, "room") : idle(frame, "room")}
      face={{ ...FACES.happy, mouth: talking ? speak(frame, "room") : "neutral", eyes: blink(frame, "room") }}
    />
  );
};

/** The room with the tripod where a creator would put it, and the creator in front of it. */
const Set: React.FC<{ readonly mood: RoomMood; readonly ringPower?: number; readonly creator?: boolean }> = ({ mood, ringPower, creator = true }) => (
  <>
    <Room mood={mood} />
    <Tripod
      position={ROOM.tripod}
      rotationY={Math.PI}
      on={mood === "ringlight"}
      screen={mood === "dark" ? "off" : "rec"}
      subject={WHO}
      ringPower={ringPower}
    />
    {creator ? <Creator talking={mood === "ringlight"} /> : null}
  </>
);

/** The whole room, the tripod with phone and ring light in front; slow push-in from a three-quarter angle. */
export const RoomWide: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 89], [0, 1], LINEAR);
  return (
    <Stage>
      <CameraRig position={lerp3([1.75, 1.8, 5.2], [1.55, 1.7, 4.5], t)} target={[-0.1, 1.05, -0.4]} fov={46} />
      <Set mood="ringlight" />
    </Stage>
  );
};

/** Close on the phone on the tripod, as the creator sees it; the red dot pulses. */
export const RoomTripod: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 89], [0, 1], LINEAR);
  return (
    <Stage bloom={0.9}>
      <CameraRig position={lerp3([0.6, 1.42, -0.95], [0.48, 1.4, -0.5], t)} target={[0, 1.27, 1.4]} fov={40} />
      <Set mood="ringlight" ringPower={1.6} creator={false} />
    </Stage>
  );
};

/** Towards the window: the warm room against the cold night. */
export const RoomWindow: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 89], [0, 1], LINEAR);
  return (
    <Stage>
      <CameraRig position={lerp3([0.5, 1.5, 2.6], [0.3, 1.55, 1.7], t)} target={[ROOM.window[0] - 0.15, 1.5, ROOM.window[2]]} fov={42} />
      <Room mood="lamp" />
    </Stage>
  );
};

const MOODS: readonly RoomMood[] = ["lamp", "ringlight", "dark"];

/** The three moods, one second each, from one place. */
export const RoomMoods: React.FC = () => {
  const frame = useCurrentFrame();
  const mood = MOODS[Math.min(2, Math.floor(frame / 30))];
  return (
    <Stage>
      <CameraRig position={[1.5, 1.7, 4.6]} target={[-0.1, 1.1, -0.6]} fov={46} />
      <Set mood={mood} />
    </Stage>
  );
};

/** Late at the desk: the dark room, the creator at the laptop's timeline. */
export const RoomDesk: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 89], [0, 1], LINEAR);
  return (
    <Stage>
      <CameraRig position={lerp3([-0.5, 1.62, 0.9], [-0.25, 1.52, 0.5], t)} target={[ROOM.laptop[0] - 0.25, 0.98, ROOM.laptop[2]]} fov={38} />
      <Room mood="dark" chairTurn={Math.PI} />
      <Figure
        look={WHO}
        position={[ROOM.chair[0], 0.5, ROOM.chair[2]]}
        rotationY={Math.PI}
        pose={add(POSES.sit, idle(frame, "desk"))}
        face={{ eyes: blink(frame, "desk") }}
      />
    </Stage>
  );
};

/** From above, like a doll's house, with another seed: the whole floor plan and the side walls. */
export const RoomAbove: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 89], [0, 1], LINEAR);
  return (
    <Stage>
      <CameraRig position={lerp3([-1.2, 6.6, 5.6], [-0.9, 6.2, 5.1], t)} target={[0, 0.6, -0.2]} fov={40} />
      <Room mood="lamp" seed="other" />
      <Tripod position={ROOM.tripod} rotationY={Math.PI} on={false} screen="off" />
    </Stage>
  );
};
