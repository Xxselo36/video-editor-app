import { Audio } from "@remotion/media";
import { AbsoluteFill, interpolate, Sequence, staticFile } from "remotion";
import { BrandTag } from "../../components/BrandTag";
import { EndCard } from "../../components/EndCard";
import { Sfx } from "../../components/Sfx";
import { C, LINEAR, MOVE, OUT } from "../../theme";
import { CameraRig, lerp3, type Vec3 } from "../../town/CameraRig";
import { Captions, type CaptionMark } from "../../town/Captions";
import { Figure, LOOKS, type FigureFace, type FigurePose } from "../../town/Figure";
import { LightPool, Motes } from "../../town/Fx";
import { indexOfWord, lineStartFrame, type Narration, toFrame, wordStartFrame } from "../../town/narration";
import { Night } from "../../town/Night";
import { SIGNAL } from "../../town/palette";
import { add, blend, blink, FACES, idle, POSES, speak, talk } from "../../town/poses";
import { Phone, Tripod } from "../../town/Props";
import { ROOM, Room } from "../../town/Room";
import { type Shot, ShotPlayer, type ShotProps } from "../../town/Shots";
import { Cue } from "../../town/Sound";
import { Stage } from "../../town/Stage";
import { Street } from "../../town/Street";
import narrationJson from "./narration.json";

const FPS = 30;
const narration = narrationJson as Narration;
/** Frame on which the voice starts. */
const START = 6;
const at = (line: string): number => START + lineStartFrame(narration, line, FPS);
const word = (line: string, n: number): number => START + wordStartFrame(narration, indexOfWord(narration, line, n), FPS);
const SPEECH_END = START + toFrame(narration.duration, FPS);
const END_CARD = 66;
export const THIS_TOWN_FRAMES = SPEECH_END + END_CARD;

const ME = LOOKS.boy;
const HER = LOOKS.girl;
const BAKER = LOOKS.baker;

const Outside: React.FC<{ readonly children: React.ReactNode; readonly motes?: Vec3 }> = ({ children, motes = [0, 2.5, 0] }) => (
  <>
    <Night fog={0.024} />
    <Street />
    <Motes count={70} center={motes} size={[12, 5, 14]} />
    {children}
  </>
);

type Look = typeof ME;
const talking = (frame: number, seed: string): { pose: FigurePose; face: FigureFace } => ({
  pose: talk(frame, seed),
  face: { ...FACES.happy, mouth: speak(frame, seed), eyes: blink(frame, seed) },
});

/** Someone filming themselves on the pavement: figure, tripod with phone and ring light, a pool of light. */
const Filmer: React.FC<{
  readonly look: Look;
  /** Where the figure stands. */
  readonly spot: Vec3;
  /** -1: on the left pavement facing the road, 1: on the right one. */
  readonly side: -1 | 1;
  readonly pose: FigurePose;
  readonly face: FigureFace;
  readonly screen?: "rec" | `#${string}`;
}> = ({ look, spot, side, pose, face, screen = "rec" }) => (
  <>
    <Tripod position={[spot[0] - side * 1.3, 0, spot[2]]} rotationY={(side * Math.PI) / 2} screen={screen} subject={look} ringPower={1.8} />
    <LightPool position={[spot[0], spot[1] + 0.02, spot[2]]} radius={1.6} color="#fff1dd" power={0.9} />
    <Figure look={look} position={spot} rotationY={(-side * Math.PI) / 2} pose={pose} face={face} />
  </>
);

const TOWNSFOLK: readonly { look: Look; spot: Vec3; side: -1 | 1 }[] = [
  { look: LOOKS.man, spot: [-2.6, 0, 5.5], side: -1 },
  { look: LOOKS.woman, spot: [2.6, 0, 4], side: 1 },
  { look: LOOKS.kid, spot: [-2.6, 0, 1.5], side: -1 },
  { look: LOOKS.elder, spot: [2.6, 0, 0], side: 1 },
  { look: LOOKS.stranger, spot: [-2.6, 0, -3], side: -1 },
  { look: LOOKS.baker, spot: [2.6, 0, -5], side: 1 },
];

/** a1 and g1: the street at night, someone filming at every door. At the end they all say it and cheer. */
const Town: React.FC<ShotProps & { readonly finale?: boolean }> = ({ frame, duration, finale = false }) => {
  const t = interpolate(frame, [0, duration], [0, 1], LINEAR);
  return (
    <Outside>
      <CameraRig position={lerp3([0.3, 3.0, 11.5], [0.1, 2.6, 10.2], t)} target={[0, 1.0, 1]} fov={44} />
      {TOWNSFOLK.map((f, i) => {
        const cheer = finale ? interpolate(frame, [10 + i * 4, 22 + i * 4], [0, 1], OUT) : 0;
        const say = talking(frame + i * 17, f.look.hair + i);
        return <Filmer key={i} {...f} pose={blend(say.pose, POSES.cheer, cheer)} face={say.face} screen={cheer > 0.5 ? (C.cmdKeep as `#${string}`) : "rec"} />;
      })}
    </Outside>
  );
};

const BAKER_SPOT: Vec3 = [3.9, 0.15, 3];

/** b1 to b3: the baker films, trips over his words, and starts again. And again. */
const BakerFilms: React.FC<ShotProps & { readonly flub?: number; readonly close?: boolean; readonly rage?: number }> = ({ frame, duration, flub, close = false, rage = 0 }) => {
  const t = interpolate(frame, [0, duration], [0, 1], LINEAR);
  const k = flub === undefined ? 0 : interpolate(frame, [flub, flub + 6], [0, 1], OUT);
  const say = talking(frame, "baker");
  const flubPose = rage === 2 ? add(POSES.cheer, { lean: -0.1, headPitch: -0.2 }) : rage === 1 ? POSES.facepalm : POSES.startle;
  const flubFace: FigureFace = rage === 2 ? { ...FACES.angry, mouth: "open" } : rage === 1 ? FACES.wince : FACES.shocked;
  const shake = rage === 2 ? Math.sin(frame * 2.3) * 0.03 * k : 0;
  return (
    <Outside motes={[2, 2.5, 3]}>
      {close ? (
        <CameraRig position={lerp3([0.2 + rage * 0.5, 1.6, 5.9 - rage * 0.4], [0.4 + rage * 0.5, 1.55, 5.6 - rage * 0.4], t)} target={[3.7, 1.05 + shake, 3]} fov={36 - rage * 3} roll={shake} />
      ) : (
        <CameraRig position={lerp3([-1.4, 1.9, 6.6], [-1.0, 1.8, 6.0], t)} target={[3.4, 1.0, 3]} fov={42} />
      )}
      <Filmer look={BAKER} spot={BAKER_SPOT} side={1} pose={blend(say.pose, flubPose, k)} face={k > 0.4 ? flubFace : say.face} />
    </Outside>
  );
};

/** b4: all night at the laptop, cutting by hand. */
const AllNight: React.FC<ShotProps> = ({ frame, duration }) => {
  const t = interpolate(frame, [0, duration], [0, 1], MOVE);
  return (
    <>
      <Room mood="dark" chairTurn={Math.PI} />
      <CameraRig position={lerp3([-0.9, 1.6, 0.3], [-0.5, 1.45, -0.2], t)} target={[1.45, 0.95, -1.9]} fov={42} />
      <Figure
        look={BAKER}
        position={[ROOM.chair[0], 0.5, ROOM.chair[2]]}
        rotationY={Math.PI}
        pose={add(POSES.sit, { armL: 0.9, armR: 0.9 + Math.sin(frame / 3) * 0.08, lean: 0.2, headPitch: 0.15 + Math.sin(frame / 25) * 0.05 })}
        face={{ ...FACES.sad, eyes: 0.45, brows: -1 }}
      />
    </>
  );
};

const HER_SPOT: Vec3 = [-3.9, 0.15, 2];
const WIDE: readonly [Vec3, Vec3] = [[1.6, 1.9, 6.4], [1.1, 1.75, 5.6]];

/** Her doorstep, with or without her, and with the narrator next to her when he asks. */
const Doorstep: React.FC<{
  readonly camera: readonly [Vec3, Vec3];
  readonly target: Vec3;
  readonly t: number;
  readonly fov?: number;
  readonly her?: { pose: FigurePose; face: FigureFace };
  readonly me?: { pose: FigurePose; face: FigureFace };
  readonly screen?: "rec" | `#${string}`;
  readonly children?: React.ReactNode;
}> = ({ camera, target, t, fov = 40, her, me, screen = "rec", children }) => (
  <Outside motes={[-2, 2.5, 2]}>
    <CameraRig position={lerp3(camera[0], camera[1], t)} target={target} fov={fov} />
    {her ? <Filmer look={HER} spot={HER_SPOT} side={-1} pose={her.pose} face={her.face} screen={screen} /> : null}
    {me ? <Figure look={ME} position={[-3.3, 0.15, 3.5]} rotationY={Math.PI * 0.9} pose={me.pose} face={me.face} /> : null}
    {children}
  </Outside>
);
const run = (frame: number, duration: number): number => interpolate(frame, [0, duration], [0, 1], LINEAR);
const meIdle = (frame: number, face: FigureFace) => ({ pose: add(idle(frame, "me"), { headYaw: -0.3 }), face });

/** c1: she posts every single day. */
const Posts: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep camera={WIDE} target={[-3.4, 1.0, 2]} t={run(frame, duration)} her={talking(frame, "her")} />
);
/** c2: and her lights go out early: the same doorstep, empty and dark. */
const LightsOut: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep camera={[[0.6, 2.2, 6.2], [0.9, 2.5, 6.8]]} target={[-4.6, 1.8, 2]} t={run(frame, duration)} />
);
/** d1: I asked her how. */
const Asked: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep
    camera={[[0.9, 1.6, 6.2], [0.6, 1.55, 5.8]]}
    target={[-3.5, 1.05, 2.9]}
    t={run(frame, duration)}
    fov={36}
    her={{ pose: add(idle(frame, "her"), { headYaw: -0.6 }), face: FACES.happy }}
    me={{ pose: add(talk(frame, "me"), { headYaw: -0.3 }), face: { ...FACES.worried, mouth: speak(frame, "me") } }}
  />
);
/** d2: she showed me. */
const Showed: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep
    camera={[[0.6, 1.55, 5.8], [0.4, 1.5, 5.5]]}
    target={[-3.5, 1.05, 2.8]}
    t={run(frame, duration)}
    fov={36}
    her={{ pose: blend(idle(frame, "her"), POSES.point, interpolate(frame, [2, 10], [0, 1], OUT)), face: FACES.happy }}
    me={meIdle(frame, FACES.calm)}
  />
);
const CLOSE: readonly [Vec3, Vec3] = [[-1.1, 1.45, 3.9], [-1.3, 1.42, 3.6]];
/** d3: she messed up a line. */
const MessedUp: React.FC<ShotProps> = ({ frame, duration }) => {
  const k = interpolate(frame, [14, 22], [0, 1], OUT) * interpolate(frame, [44, 56], [1, 0], MOVE);
  const say = talking(frame, "her");
  return <Doorstep camera={CLOSE} target={[-3.9, 1.2, 2]} t={run(frame, duration)} fov={34} her={{ pose: blend(say.pose, POSES.startle, k), face: k > 0.3 ? FACES.wince : say.face }} />;
};
/** e1: “Cleo cut”, said calmly into the phone. */
const Command: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep
    camera={[[-1.7, 1.42, 3.3], [-1.9, 1.4, 3.1]]}
    target={[-3.9, 1.25, 2]}
    t={run(frame, duration)}
    fov={30}
    her={{ pose: add(idle(frame, "her"), { armR: 0.4 }), face: { ...FACES.calm, mouth: frame > 1 && frame < 20 ? speak(frame, "cmd") : "smile" } }}
  />
);
/** f1: she says the line again and keeps filming; he watches. */
const Again: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep camera={WIDE} target={[-3.4, 1.0, 2.4]} t={run(frame, duration)} her={talking(frame + 40, "her")} me={meIdle(frame, FACES.shocked)} />
);
/** f2: she uploads it; then the finished video plays on her phone, and the bad take is not in it. */
const Uploaded: React.FC<ShotProps> = ({ frame, duration }) => {
  const done = word("f2", 6) - at("f2");
  const t = run(frame, duration);
  if (frame < done) {
    return (
      <Outside motes={[-2, 2.5, 2]}>
        <CameraRig position={lerp3([-1.4, 1.5, 4.4], [-1.6, 1.45, 4.1], t)} target={[-3.7, 1.15, 2.6]} fov={34} />
        <LightPool position={[HER_SPOT[0], 0.17, HER_SPOT[2]]} radius={1.6} color={SIGNAL.brand} power={1} />
        <Figure look={HER} position={HER_SPOT} rotationY={0.9} pose={add(POSES.holdPhone, idle(frame, "her"))} face={{ ...FACES.calm, lookY: -0.4 }} holding="phone" />
      </Outside>
    );
  }
  const pop = interpolate(frame, [done, done + 8], [0.8, 1], OUT);
  return (
    <Outside motes={[-2, 2.5, 2]}>
      <CameraRig position={[-2.6, 1.5, 4.2]} target={[-2.6, 1.42, 3]} fov={30} drift={0.01} />
      <Phone position={[-2.6, 1.45, 3]} scale={1.5 * pop} screen="camera" subject={HER} />
      <LightPool position={[-2.6, 1.45, 2.9]} rotation={[0, 0, 0]} radius={1.5} color={SIGNAL.keep} power={1.1} />
      <Figure look={HER} position={[-3.6, 0.15, 2.2]} rotationY={0.5} pose={blend(idle(frame, "her"), POSES.cheer, 0.7)} face={FACES.happy} />
    </Outside>
  );
};

const SHOTS: readonly Shot[] = [
  { id: "town", from: 0, component: Town },
  { id: "baker", from: at("b1"), component: BakerFilms },
  { id: "trips", from: at("b2"), component: (p) => <BakerFilms {...p} flub={16} /> },
  { id: "again", from: at("b3"), component: (p) => <BakerFilms {...p} flub={2} /> },
  { id: "again2", from: at("b3b"), component: (p) => <BakerFilms {...p} flub={0} close rage={1} /> },
  { id: "again3", from: at("b3c"), component: (p) => <BakerFilms {...p} flub={0} close rage={2} /> },
  { id: "night", from: at("b4"), component: AllNight },
  { id: "posts", from: at("c1"), component: Posts },
  { id: "lights", from: at("c2"), component: LightsOut },
  { id: "asked", from: at("d1"), component: Asked },
  { id: "showed", from: at("d2"), component: Showed },
  { id: "messed", from: at("d3"), component: MessedUp },
  { id: "command", from: at("e1"), component: Command },
  { id: "retake", from: at("f1"), component: Again },
  { id: "uploaded", from: at("f2"), component: Uploaded },
  { id: "finale", from: at("g1"), component: (p) => <Town {...p} finale /> },
];

const cmd = indexOfWord(narration, "e1", 0);
const brand = indexOfWord(narration, "f2", 4);
const MARKS: Record<number, CaptionMark> = {
  [cmd]: { color: C.cmdCut, text: "“Cleo cut”", join: 1 },
  [brand]: { text: "CleoCuts", join: 1, color: "#ffffff" },
};

/** “In this town, everyone makes videos”: a story in the night town about how people there use the app. */
export const ThisTown: React.FC = () => (
  <AbsoluteFill style={{ backgroundColor: C.surface0 }}>
    <Sequence durationInFrames={SPEECH_END + 8}>
      <Stage>
        <ShotPlayer shots={SHOTS} end={SPEECH_END + 8} />
      </Stage>
      <Captions narration={narration} offset={START} marks={MARKS} />
    </Sequence>
    <Sequence from={SPEECH_END} durationInFrames={END_CARD}>
      <EndCard tagline={["Say “Cleo cut”.", "Upload. Gone."]} />
    </Sequence>
    <BrandTag hideFrom={SPEECH_END} />
    <Audio src={staticFile("voice/ThisTown/narration.wav")} from={START} />
    {/* Sound effects only; music is added when the video is posted. */}
    {(["b1", "b4", "c1", "d1", "f1", "g1"] as const).map((l) => (
      <Cue key={l} name="whoosh-soft" at={at(l) - 3} volume={0.8} />
    ))}
    <Sfx name="error" at={at("b2") + 18} volume={0.45} />
    <Sfx name="error" at={at("b3") + 3} volume={0.5} />
    <Sfx name="error" at={at("b3b") + 1} volume={0.55} />
    <Sfx name="error" at={at("b3c") + 1} volume={0.65} />
    <Sfx name="tick" at={at("b4") + 20} volume={0.4} />
    <Sfx name="tick" at={at("b4") + 50} volume={0.4} />
    <Sfx name="switch-off" at={at("c2") + 4} volume={0.5} />
    <Sfx name="error" at={at("d3") + 15} volume={0.45} />
    <Cue name="riser" at={at("e1") - 62} volume={0.45} />
    <Sfx name="pop" at={at("e1")} volume={0.6} />
    <Sfx name="swipe" at={at("f2") + 6} volume={0.5} />
    <Cue name="sparkle" at={word("f2", 6)} volume={0.9} />
    <Sfx name="confirm" at={word("f2", 6) + 4} volume={0.6} />
    <Sfx name="confirm" at={at("g1") + 18} volume={0.5} />
  </AbsoluteFill>
);
