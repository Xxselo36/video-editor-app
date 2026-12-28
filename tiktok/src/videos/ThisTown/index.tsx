import { Audio } from "@remotion/media";
import { AbsoluteFill, interpolate, Sequence, staticFile, useCurrentFrame } from "remotion";
import { EndCard } from "../../components/EndCard";
import { LogoMark } from "../../components/Logo";
import { Sfx } from "../../components/Sfx";
import { C, FONT, LINEAR, MOVE, OUT } from "../../theme";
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
const AllNight: React.FC<ShotProps & { readonly close?: boolean }> = ({ frame, duration, close = false }) => {
  const t = interpolate(frame, [0, duration], [0, 1], MOVE);
  return (
    <>
      <Room mood="dark" chairTurn={Math.PI} />
      {close ? (
        <CameraRig position={lerp3([0.5, 1.3, -0.9], [0.65, 1.25, -1.1], t)} target={[1.45, 0.95, -2.0]} fov={34} />
      ) : (
        <CameraRig position={lerp3([-0.9, 1.6, 0.3], [-0.5, 1.45, -0.2], t)} target={[1.45, 0.95, -1.9]} fov={42} />
      )}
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

type Mood = "talk" | "facepalm" | "slump" | "angry" | "cheer";
const moodOf = (mood: Mood, frame: number, seed: string): { pose: FigurePose; face: FigureFace } => {
  const say = talking(frame, seed);
  const k = interpolate(frame, [0, 5], [0.5, 1], OUT);
  if (mood === "facepalm") return { pose: blend(say.pose, POSES.facepalm, k), face: FACES.wince };
  if (mood === "slump") return { pose: blend(say.pose, POSES.slump, k), face: FACES.sad };
  if (mood === "angry") return { pose: blend(say.pose, add(POSES.cheer, { lean: -0.1, headPitch: -0.2 }), k), face: { ...FACES.angry, mouth: "open" } };
  if (mood === "cheer") return { pose: blend(say.pose, POSES.cheer, k), face: FACES.happy };
  return say;
};

/** One neighbour filming at their own door, close: the quick cuts of the opening and the ending. */
const Solo: React.FC<ShotProps & { readonly look: Look; readonly z: number; readonly mood: Mood; readonly done?: boolean }> = ({ frame, duration, look, z, mood, done = false }) => {
  const t = run(frame, duration);
  const m = moodOf(mood, frame, look.hair + z);
  return (
    <Outside motes={[-2, 2.5, z]}>
      <CameraRig position={lerp3([-1.0, 1.55, z + 2.6], [-1.2, 1.5, z + 2.3], t)} target={[-3.7, 1.05, z]} fov={36} />
      <Filmer look={look} spot={[-3.9, 0.15, z]} side={-1} pose={m.pose} face={m.face} screen={done ? (C.cmdKeep as `#${string}`) : "rec"} />
    </Outside>
  );
};

/** c1: the woman across the street. */
const Posts: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep camera={WIDE} target={[-3.4, 1.0, 2]} t={run(frame, duration)} her={talking(frame, "her")} />
);
const CLOSE: readonly [Vec3, Vec3] = [[-1.1, 1.45, 3.9], [-1.3, 1.42, 3.6]];
const FRONT: readonly [Vec3, Vec3] = [[-1.5, 1.45, 0.1], [-1.7, 1.42, 0.3]];
/** A close shot of her at her tripod, in one mood. */
const HerClose: React.FC<ShotProps & { readonly mood: Mood | "calm" | "laugh" | "point"; readonly front?: boolean; readonly tight?: boolean }> = ({ frame, duration, mood, front = false, tight = false }) => {
  const her =
    mood === "calm"
      ? { pose: add(idle(frame, "her"), { armR: 0.4 }), face: { ...FACES.calm, mouth: frame > 1 && frame < 18 ? speak(frame, "cmd") : "smile" } satisfies FigureFace }
      : mood === "laugh"
        ? { pose: add(idle(frame, "her"), { headPitch: -0.2, bob: Math.abs(Math.sin(frame / 2.2)) * 0.04 }), face: { ...FACES.happy, mouth: "open", eyes: 0.3 } satisfies FigureFace }
        : mood === "point"
          ? { pose: blend(idle(frame, "her"), POSES.point, interpolate(frame, [0, 6], [0.3, 1], OUT)), face: { ...FACES.happy, mouth: speak(frame, "her") } satisfies FigureFace }
          : moodOf(mood, frame, "her");
  return <Doorstep camera={front ? FRONT : CLOSE} target={[-3.9, 1.2, 2]} t={run(frame, duration)} fov={tight ? 28 : 34} her={her} />;
};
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
/** d3, on “Cleo”: her phone on the tripod, recording. */
const HerPhone: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep camera={[[-3.3, 1.4, 2.3], [-3.2, 1.38, 2.25]]} target={[-2.6, 1.3, 2]} t={run(frame, duration)} fov={34} her={{ pose: idle(frame, "her"), face: FACES.happy }} />
);
/** f1: she says the line again and keeps going. */
const Again: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep camera={WIDE} target={[-3.4, 1.0, 2.4]} t={run(frame, duration)} her={talking(frame + 40, "her")} me={meIdle(frame, FACES.shocked)} />
);
/** The narrator, astonished. */
const Me: React.FC<ShotProps> = ({ frame, duration }) => (
  <Outside motes={[-2, 2.5, 4]}>
    <CameraRig position={lerp3([-2.6, 1.5, 6.4], [-2.7, 1.48, 6.1], run(frame, duration))} target={[-3.3, 1.25, 4]} fov={30} />
    <Figure look={ME} position={[-3.3, 0.15, 4]} rotationY={0.2} pose={add(idle(frame, "me"), { headTilt: 0.12 })} face={{ ...FACES.shocked, eyes: 1.3 }} />
  </Outside>
);
/** f2: she uploads it … */
const Uploading: React.FC<ShotProps> = ({ frame, duration }) => (
  <Outside motes={[-2, 2.5, 2]}>
    <CameraRig position={lerp3([-1.4, 1.5, 4.4], [-1.6, 1.45, 4.1], run(frame, duration))} target={[-3.7, 1.15, 2.6]} fov={34} />
    <LightPool position={[HER_SPOT[0], 0.17, HER_SPOT[2]]} radius={1.6} color={SIGNAL.brand} power={1} />
    <Figure look={HER} position={HER_SPOT} rotationY={0.9} pose={add(POSES.holdPhone, idle(frame, "her"))} face={{ ...FACES.calm, lookY: -0.4 }} holding="phone" />
  </Outside>
);
/** … and the video comes back without the bad take. */
const Result: React.FC<ShotProps> = ({ frame }) => {
  const pop = interpolate(frame, [0, 8], [0.8, 1], OUT);
  return (
    <Outside motes={[-2, 2.5, 2]}>
      <CameraRig position={[-2.6, 1.5, 4.2]} target={[-2.6, 1.42, 3]} fov={30} drift={0.01} />
      <Phone position={[-2.6, 1.45, 3]} scale={1.5 * pop} screen="camera" subject={HER} />
      <LightPool position={[-2.6, 1.45, 2.9]} rotation={[0, 0, 0]} radius={1.5} color={SIGNAL.keep} power={1.1} />
    </Outside>
  );
};

const solo = (look: Look, z: number, mood: Mood, done = false): React.FC<ShotProps> => {
  const S: React.FC<ShotProps> = (p) => <Solo {...p} look={look} z={z} mood={mood} done={done} />;
  return S;
};
const w = word;
const SHOTS: readonly Shot[] = [
  { id: "town", from: 0, component: Town },
  { id: "s1", from: w("a1", 3), component: solo(LOOKS.kid, 8, "talk") },
  { id: "s2", from: w("a1", 3) + 10, component: solo(LOOKS.elder, -4, "talk") },
  { id: "s3", from: w("a1", 3) + 20, component: solo(LOOKS.man, -16, "talk") },
  { id: "h1", from: at("a2"), component: solo(LOOKS.man, -16, "facepalm") },
  { id: "h2", from: w("a2", 2), component: solo(LOOKS.elder, -4, "slump") },
  { id: "h3", from: w("a2", 3), component: solo(LOOKS.kid, 8, "angry") },
  { id: "baker", from: at("b1"), component: BakerFilms },
  { id: "baker2", from: w("b1", 3), component: (p) => <BakerFilms {...p} close /> },
  { id: "trips", from: at("b2"), component: (p) => <BakerFilms {...p} flub={8} close /> },
  { id: "starts", from: at("b2b"), component: BakerFilms },
  { id: "again", from: at("b3"), component: (p) => <BakerFilms {...p} flub={2} /> },
  { id: "again2", from: at("b3b"), component: (p) => <BakerFilms {...p} flub={0} close rage={1} /> },
  { id: "again3", from: at("b3c"), component: (p) => <BakerFilms {...p} flub={0} close rage={2} /> },
  { id: "night", from: at("b4"), component: AllNight },
  { id: "night2", from: w("b4", 5), component: (p) => <AllNight {...p} close /> },
  { id: "night3", from: w("b4", 9), component: AllNight },
  { id: "posts", from: at("c1"), component: Posts },
  { id: "posts2", from: at("c2"), component: (p) => <HerClose {...p} mood="talk" /> },
  { id: "posts3", from: w("c2", 3), component: (p) => <HerClose {...p} mood="cheer" front /> },
  { id: "asked", from: at("d1"), component: Asked },
  { id: "laughed", from: at("d2"), component: (p) => <HerClose {...p} mood="laugh" /> },
  { id: "talk", from: at("d3"), component: (p) => <HerClose {...p} mood="point" front /> },
  { id: "phone", from: w("d3", 4), component: HerPhone },
  { id: "messed", from: at("d4"), component: (p) => <HerClose {...p} mood="facepalm" /> },
  { id: "two", from: w("d4", 5), component: (p) => <HerClose {...p} mood="calm" front /> },
  { id: "command", from: at("e1"), component: (p) => <HerClose {...p} mood="calm" front tight /> },
  { id: "retake", from: at("f1"), component: Again },
  { id: "me", from: w("f1", 6), component: Me },
  { id: "upload", from: at("f2"), component: Uploading },
  { id: "result", from: w("f2", 6), component: Result },
  { id: "happy", from: w("f2", 10), component: (p) => <HerClose {...p} mood="cheer" /> },
  { id: "e1", from: at("g1"), component: solo(LOOKS.kid, 8, "cheer", true) },
  { id: "e2", from: at("g1") + 9, component: solo(LOOKS.elder, -4, "cheer", true) },
  { id: "e3", from: at("g1") + 18, component: solo(BAKER, -16, "cheer", true) },
  { id: "finale", from: w("g1", 3), component: (p) => <Town {...p} finale /> },
];

const cmd = indexOfWord(narration, "e1", 0);
const CLEO = "#c9b8ff";
const MARKS: Record<number, CaptionMark> = {
  [cmd]: { color: C.cmdCut, text: "“Cleo cut”", join: 1 },
  [indexOfWord(narration, "d3", 4)]: { color: CLEO, text: "Cleo" },
  [indexOfWord(narration, "f2", 4)]: { color: CLEO, text: "CleoCuts", join: 1 },
  [indexOfWord(narration, "f2", 7)]: { color: CLEO, text: "Cleo" },
  [indexOfWord(narration, "g1", 6)]: { color: CLEO, text: "Cleo" },
};

/** The product's name on screen at the moments the story is about it. */
const CleoBadge: React.FC = () => {
  const frame = useCurrentFrame();
  const k = interpolate(frame, [0, 7], [0, 1], OUT);
  return (
    <AbsoluteFill style={{ alignItems: "center", paddingTop: 300 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 20, padding: "22px 40px", borderRadius: 999, backgroundColor: "rgba(11,10,16,0.82)", border: `3px solid ${C.brand}`, opacity: k, transform: `scale(${0.85 + 0.15 * k})` }}>
        <LogoMark size={72} />
        <span style={{ fontFamily: FONT, fontSize: 68, color: C.textStrong }}>CleoCuts</span>
      </div>
    </AbsoluteFill>
  );
};
const FLUBS: readonly (readonly [string, number, number])[] = [["b2", 8, 0.45], ["b3", 3, 0.5], ["b3b", 1, 0.55], ["b3c", 1, 0.65], ["d4", 4, 0.45]];

/** “In this town, everyone makes videos”: a story in the night town about how people there use the app. */
export const ThisTown: React.FC = () => (
  <AbsoluteFill style={{ backgroundColor: C.surface0 }}>
    <Sequence durationInFrames={SPEECH_END + 8}>
      <Stage>
        <ShotPlayer shots={SHOTS} end={SPEECH_END + 8} />
      </Stage>
      <Captions narration={narration} offset={START} marks={MARKS} />
    </Sequence>
    <Sequence from={w("d3", 4)} durationInFrames={at("d4") - w("d3", 4)}>
      <CleoBadge />
    </Sequence>
    <Sequence from={at("f2") + 8} durationInFrames={w("f2", 10) - at("f2") - 8}>
      <CleoBadge />
    </Sequence>
    <Sequence from={w("g1", 3)} durationInFrames={SPEECH_END - w("g1", 3)}>
      <CleoBadge />
    </Sequence>
    <Sequence from={SPEECH_END} durationInFrames={END_CARD}>
      <EndCard tagline={["Say “Cleo cut”.", "Upload. Gone."]} />
    </Sequence>
    <Audio src={staticFile("voice/ThisTown/narration.wav")} from={START} />
    {/* Sound effects only; music is added when the video is posted. */}
    {(["a2", "b1", "b4", "c1", "d1", "f1", "g1"] as const).map((l) => (
      <Cue key={l} name="whoosh-soft" at={at(l) - 3} volume={0.8} />
    ))}
    {[0, 10, 20].map((d) => (
      <Sfx key={d} name="shutter" at={w("a1", 3) + d} volume={0.35} />
    ))}
    {FLUBS.map(([l, d, v]) => (
      <Sfx key={l} name="error" at={at(l) + d} volume={v} />
    ))}
    <Sfx name="tick" at={w("b4", 5)} volume={0.4} />
    <Cue name="riser" at={at("e1") - 62} volume={0.45} />
    <Sfx name="pop" at={at("e1")} volume={0.6} />
    <Sfx name="swipe" at={at("f2") + 6} volume={0.5} />
    <Cue name="sparkle" at={w("f2", 6)} volume={0.9} />
    <Sfx name="confirm" at={w("f2", 6) + 4} volume={0.6} />
    {[0, 9, 18].map((d) => (
      <Sfx key={d} name="pop" at={at("g1") + d} volume={0.45} />
    ))}
  </AbsoluteFill>
);
