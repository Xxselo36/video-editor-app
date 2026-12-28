import { Audio } from "@remotion/media";
import { AbsoluteFill, interpolate, Sequence, staticFile } from "remotion";
import { BrandTag } from "../../components/BrandTag";
import { EndCard } from "../../components/EndCard";
import { C, LINEAR, MOVE, OUT } from "../../theme";
import { CameraRig, lerp3, type Vec3 } from "../../town/CameraRig";
import { Captions, type CaptionMark } from "../../town/Captions";
import { Figure, LOOKS, type FigureFace, type FigurePose } from "../../town/Figure";
import { LightPool, Motes } from "../../town/Fx";
import { indexOfWord, lineStartFrame, type Narration, toFrame, wordStartFrame } from "../../town/narration";
import { Night } from "../../town/Night";
import { SIGNAL } from "../../town/palette";
import { add, blend, blink, FACES, idle, POSES, speak, strideLength, talk, walk } from "../../town/poses";
import { Tripod } from "../../town/Props";
import { ROOM, Room } from "../../town/Room";
import { type Shot, ShotPlayer, type ShotProps } from "../../town/Shots";
import { Bed, Cue } from "../../town/Sound";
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
export const RED_ONES_FRAMES = SPEECH_END + END_CARD;

const ME = LOOKS.boy;
const HER = LOOKS.girl;
const RED = { color: SIGNAL.cut } as const;

/** A frozen red copy: a bad take left standing, stuck in its pose. */
const Copy: React.FC<{
  readonly look?: typeof ME;
  readonly position: Vec3;
  readonly rotationY?: number;
  readonly pose?: FigurePose;
  readonly face?: FigureFace;
  readonly opacity?: number;
  readonly power?: number;
}> = ({ look = ME, position, rotationY = 0, pose = POSES.wave, face = FACES.shocked, opacity = 1, power = 1 }) => (
  <Figure look={look} position={position} rotationY={rotationY} pose={pose} face={face} spectral={{ ...RED, opacity, power }} />
);

const FLUBS: readonly FigurePose[] = [POSES.wave, POSES.facepalm, POSES.startle, POSES.slump, POSES.point, POSES.cheer];

const Outside: React.FC<{ readonly children: React.ReactNode; readonly motes?: Vec3 }> = ({ children, motes = [0, 2.5, 0] }) => (
  <>
    <Night fog={0.024} />
    <Street />
    <Motes count={70} center={motes} size={[12, 5, 14]} />
    {children}
  </>
);

// ---------------------------------------------------------------- shots

/** a1: he stumbles over his line at the tripod, steps away, and a red copy stays where he stood. */
const Rule: React.FC<ShotProps> = ({ frame }) => {
  const flub = 34;
  const away = interpolate(frame, [flub + 8, flub + 30], [0, 1], MOVE);
  const born = interpolate(frame, [flub + 6, flub + 16], [0, 1], LINEAR);
  const pose = frame < flub ? talk(frame, "me") : blend(POSES.facepalm, add(POSES.slump, idle(frame, "me")), away);
  const t = interpolate(frame, [0, 94], [0, 1], LINEAR);
  return (
    <>
      <Room mood="ringlight" />
      <Tripod position={ROOM.tripod} rotationY={Math.PI} screen="rec" subject={ME} />
      <CameraRig position={lerp3([1.9, 1.75, 4.9], [1.6, 1.65, 4.3], t)} target={[0.2, 1.05, -0.3]} fov={44} />
      {born > 0 ? <Copy position={ROOM.figure} pose={POSES.facepalm} face={FACES.wince} opacity={born} /> : null}
      <Figure
        look={ME}
        position={[away * 1.05, 0, away * -0.25]}
        rotationY={away * 0.9}
        pose={pose}
        face={frame < flub ? { ...FACES.talking, mouth: speak(frame, "me"), eyes: blink(frame, "me") } : FACES.wince}
      />
    </>
  );
};

const STREET_COPIES: readonly { p: Vec3; r: number; look: typeof ME }[] = [
  { p: [-3.7, 0.15, 5.5], r: 0.9, look: LOOKS.man },
  { p: [3.6, 0.15, 4.2], r: -0.8, look: LOOKS.woman },
  { p: [-1.2, 0, 1.5], r: 0.3, look: LOOKS.kid },
  { p: [3.9, 0.15, -1.5], r: -1.1, look: LOOKS.elder },
  { p: [-3.8, 0.15, -3], r: 1.2, look: LOOKS.stranger },
  { p: [1.4, 0, -6], r: -0.2, look: LOOKS.man },
  { p: [-3.6, 0.15, -9.5], r: 0.8, look: LOOKS.woman },
  { p: [3.7, 0.15, -11], r: -0.9, look: LOOKS.boy },
];

/** a2: the street at night, red copies standing all along it; someone walks around one. */
const Town: React.FC<ShotProps> = ({ frame, duration }) => {
  const t = interpolate(frame, [0, duration], [0, 1], LINEAR);
  const z = 9 - (frame / FPS) * 1.1;
  return (
    <Outside motes={[0, 2.5, 0]}>
      <CameraRig position={lerp3([0.6, 4.6, 13.5], [0.2, 3.4, 11.5], t)} target={[0, 1.1, 0]} fov={42} />
      {STREET_COPIES.map((c, i) => (
        <Copy key={i} look={c.look} position={c.p} rotationY={c.r} pose={FLUBS[i % FLUBS.length]} />
      ))}
      <Figure
        look={LOOKS.elder}
        position={[-0.4 + Math.sin(frame / 22) * 0.5, 0, z]}
        rotationY={Math.PI}
        pose={walk(((9 - z) / strideLength(1, LOOKS.elder.height)) * Math.PI * 2)}
        face={FACES.worried}
      />
    </Outside>
  );
};

const BAKERY: Vec3 = [4.1, 0.15, 3];
const CROWD: readonly Vec3[] = [
  [-0.9, 0, 0.5], [-0.3, 0, 0.9], [0.5, 0, 0.6], [1.0, 0, 1.0], [-0.6, 0, -0.2], [0.2, 0, -0.1], [0.9, 0, -0.3], [-1.3, 0, -0.5], [1.5, 0, 0.2],
];

/** b1 and b2: the baker among his forty, then asleep outside with them looming behind. */
const Baker: React.FC<ShotProps & { readonly asleep?: boolean }> = ({ frame, duration, asleep = false }) => {
  const t = interpolate(frame, [0, duration], [0, 1], LINEAR);
  return (
    <Outside motes={[2, 2.5, 3]}>
      {asleep ? (
        <CameraRig position={lerp3([-0.6, 1.3, 5.6], [-0.3, 1.2, 5.2], t)} target={[3.2, 0.8, 3.2]} fov={38} />
      ) : (
        <CameraRig position={lerp3([-1.6, 1.9, 6.2], [-1.2, 1.8, 5.7], t)} target={[3.6, 1.0, 3]} fov={44} />
      )}
      {CROWD.map((c, i) => (
        <Copy
          key={i}
          look={LOOKS.baker}
          position={[BAKERY[0] + c[2] * 0.9, 0.15, BAKERY[2] + c[0]]}
          rotationY={-Math.PI / 2 + (i % 3) * 0.3 - 0.3}
          pose={FLUBS[(i * 5) % FLUBS.length]}
        />
      ))}
      {asleep ? (
        <Figure look={LOOKS.baker} position={[2.75, 0.02, 3.2]} rotationY={-1.0} pose={add(POSES.sit, { headPitch: 0.35, headTilt: 0.2 + Math.sin(frame / 14) * 0.04 })} face={FACES.asleep} />
      ) : (
        <Figure look={LOOKS.baker} position={[2.9, 0, 3.6]} rotationY={-1.9} pose={add(POSES.slump, idle(frame, "baker"))} face={FACES.sad} />
      )}
    </Outside>
  );
};

/** b3: his bedroom, dark, eleven of him stuck in a wave. */
const Eleven: React.FC<ShotProps> = ({ frame, duration }) => {
  const t = interpolate(frame, [0, duration], [0, 1], MOVE);
  const spots: Vec3[] = [];
  for (let i = 0; i < 11; i++) {
    spots.push([-1.5 + (i % 4) * 0.95 + (Math.floor(i / 4) % 2) * 0.45, 0, -1.3 + Math.floor(i / 4) * 0.85]);
  }
  return (
    <>
      <Room mood="dark" />
      <CameraRig position={lerp3([2.2, 2.1, 5.2], [1.7, 1.75, 4.2], t)} target={[-0.1, 1.0, -0.4]} fov={46} />
      {spots.map((p, i) => (
        <Copy key={i} position={p} rotationY={0.15 - (i % 3) * 0.15} pose={add(POSES.wave, { headTilt: (i % 2) * 0.12 })} face={{ ...FACES.happy, mouth: "o" }} />
      ))}
      <Figure look={ME} position={[2.15, 0, 1.5]} rotationY={-2.3} pose={add(POSES.slump, idle(frame, "me"))} face={FACES.sad} />
    </>
  );
};

const HER_SPOT: Vec3 = [-3.9, 0.15, 2];
const HER_TRIPOD: Vec3 = [-2.6, 0, 2];

/** Her doorstep: she films herself on the pavement, facing the road. `copy` is the red one of the turn. */
const Doorstep: React.FC<{
  readonly frame: number;
  readonly camera: readonly [Vec3, Vec3];
  readonly target: Vec3;
  readonly t: number;
  readonly fov?: number;
  readonly her: { pose: FigurePose; face: FigureFace; shift?: number };
  readonly copy?: { opacity: number; power: number };
  readonly me?: { position: Vec3; rotationY: number; pose: FigurePose; face: FigureFace };
  readonly screen?: "rec" | `#${string}`;
  readonly children?: React.ReactNode;
}> = ({ camera, target, t, fov = 40, her, copy, me, screen = "rec", children }) => (
  <Outside motes={[-2, 2.5, 2]}>
    <CameraRig position={lerp3(camera[0], camera[1], t)} target={target} fov={fov} />
    <Tripod position={HER_TRIPOD} rotationY={-Math.PI / 2} screen={screen} subject={HER} ringPower={1.8} />
    <LightPool position={[HER_SPOT[0], 0.17, HER_SPOT[2]]} radius={1.6} color="#fff1dd" power={0.9} />
    <pointLight position={[-2.7, 1.5, 2]} color="#fff3e2" intensity={5} distance={5} />
    <Figure look={HER} position={[HER_SPOT[0], HER_SPOT[1], HER_SPOT[2] + (her.shift ?? 0)]} rotationY={Math.PI / 2} pose={her.pose} face={her.face} />
    {copy && copy.opacity > 0 ? (
      <Copy look={HER} position={HER_SPOT} rotationY={Math.PI / 2} pose={POSES.startle} face={FACES.shocked} opacity={copy.opacity} power={copy.power} />
    ) : null}
    {me ? <Figure look={ME} {...me} /> : null}
    {children}
  </Outside>
);

const herTalking = (frame: number) => ({
  pose: talk(frame, "her"),
  face: { ...FACES.happy, mouth: speak(frame, "her"), eyes: blink(frame, "her") } satisfies FigureFace,
});
const WIDE: readonly [Vec3, Vec3] = [[1.6, 1.9, 6.4], [1.1, 1.75, 5.6]];
const CLOSE: readonly [Vec3, Vec3] = [[-1.1, 1.45, 3.9], [-1.3, 1.42, 3.6]];

/** c1: she films every day; her step is empty. */
const Empty: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep frame={frame} camera={WIDE} target={[-3.4, 1.0, 2]} t={interpolate(frame, [0, duration], [0, 1], LINEAR)} her={herTalking(frame)} />
);

/** c2: two neighbours talk about her. */
const Gossip: React.FC<ShotProps> = ({ frame, duration }) => {
  const t = interpolate(frame, [0, duration], [0, 1], LINEAR);
  return (
    <Outside motes={[3, 2.5, 6]}>
      <CameraRig position={lerp3([0.2, 1.5, 9.8], [0.5, 1.45, 9.4], t)} target={[3.7, 0.95, 6.6]} fov={38} />
      <Figure look={LOOKS.elder} position={[3.2, 0.15, 6.8]} rotationY={-0.9} pose={add(POSES.point, talk(frame, "elder"), 0.3)} face={{ ...FACES.worried, mouth: speak(frame, "elder") }} />
      <Figure look={LOOKS.kid} position={[4.0, 0.15, 6.2]} rotationY={-1.6} pose={add(idle(frame, "kid"), { headPitch: -0.25 })} face={FACES.shocked} />
      <Copy look={LOOKS.elder} position={[4.4, 0.15, 7.6]} rotationY={-2.2} pose={POSES.facepalm} />
    </Outside>
  );
};

const meWalking = (frame: number, from: number) => {
  const z = from - (frame / FPS) * 0.9;
  return {
    position: [0.6, 0, z] as Vec3,
    rotationY: Math.PI,
    pose: add(walk(((from - z) / strideLength(1, ME.height)) * Math.PI * 2), { headYaw: 0.7 }),
    face: FACES.calm,
  };
};
const ME_WATCHING = (frame: number, face: FigureFace) => ({
  position: [0.4, 0, 3.4] as Vec3,
  rotationY: -1.9,
  pose: add(idle(frame, "me"), { headYaw: 0.1 }),
  face,
});

/** d1: last night, I walked past. */
const WalkPast: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep
    frame={frame}
    camera={[[3.4, 1.6, 9.6], [3.1, 1.6, 9.0]]}
    target={[-1.4, 0.9, 3]}
    t={interpolate(frame, [0, duration], [0, 1], LINEAR)}
    fov={44}
    her={herTalking(frame)}
    me={meWalking(frame, 6.4)}
  />
);

/** d2: she got it wrong. */
const Wrong: React.FC<ShotProps> = ({ frame, duration }) => {
  const k = interpolate(frame, [4, 12], [0, 1], OUT);
  return (
    <Doorstep
      frame={frame}
      camera={CLOSE}
      target={[-3.9, 1.2, 2]}
      t={interpolate(frame, [0, duration], [0, 1], LINEAR)}
      fov={34}
      her={{ pose: blend(talk(frame, "her"), POSES.startle, k), face: k > 0.3 ? FACES.shocked : FACES.talking }}
    />
  );
};

/** d3: a red one stood up. She has stepped aside; the copy glows where she flubbed. */
const StoodUp: React.FC<ShotProps> = ({ frame, duration }) => {
  const born = interpolate(frame, [2, 14], [0, 1], LINEAR);
  const side = interpolate(frame, [0, 16], [0, 1], MOVE);
  return (
    <Doorstep
      frame={frame}
      camera={[[0.2, 1.6, 4.9], [0, 1.55, 4.5]]}
      target={[-3.8, 1.05, 2.5]}
      t={interpolate(frame, [0, duration], [0, 1], LINEAR)}
      fov={38}
      her={{ pose: blend(POSES.startle, idle(frame, "her"), side), face: FACES.worried, shift: side * 1.1 }}
      copy={{ opacity: born, power: 1.15 }}
    />
  );
};

/** d4 and d5: she does not turn; he watches from the road. */
const NoTurn: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep
    frame={frame}
    camera={[[-1.5, 1.4, 4.6], [-1.6, 1.4, 4.4]]}
    target={[-3.9, 1.2, 2.7]}
    t={interpolate(frame, [0, duration], [0, 1], LINEAR)}
    fov={32}
    her={{ pose: idle(frame, "her"), face: { ...FACES.calm, eyes: blink(frame, "her") }, shift: 1.1 }}
    copy={{ opacity: 1, power: 1.15 }}
  />
);
const Watching: React.FC<ShotProps> = ({ frame, duration }) => (
  <Doorstep
    frame={frame}
    camera={[[-2.6, 1.35, 5.4], [-2.4, 1.35, 5.2]]}
    target={[0.3, 1.15, 3.4]}
    t={interpolate(frame, [0, duration], [0, 1], LINEAR)}
    fov={30}
    her={{ pose: idle(frame, "her"), face: FACES.calm, shift: 1.1 }}
    copy={{ opacity: 1, power: 1.15 }}
    me={ME_WATCHING(frame, FACES.shocked)}
  />
);

/** e1: “Cleo cut”. The copy is marked (it dims) but stays standing. f1: she says the line again. */
const Command: React.FC<ShotProps & { readonly retake?: boolean }> = ({ frame, duration, retake = false }) => {
  const dim = retake ? 0.35 : interpolate(frame, [8, 22], [1.15, 0.35], MOVE);
  return (
    <Doorstep
      frame={frame}
      camera={retake ? WIDE : [[-0.6, 1.5, 4.8], [-0.9, 1.48, 4.4]]}
      target={retake ? [-3.4, 1.0, 2.4] : [-3.9, 1.15, 2.6]}
      t={interpolate(frame, [0, duration], [0, 1], LINEAR)}
      fov={retake ? 40 : 34}
      her={
        retake
          ? { ...herTalking(frame), shift: 1.1 }
          : { pose: add(idle(frame, "her"), { armR: 0.5, headPitch: -0.05 }), face: { ...FACES.calm, mouth: frame > 2 && frame < 20 ? speak(frame, "cmd") : "smile" }, shift: 1.1 }
      }
      copy={{ opacity: 1, power: dim }}
      me={retake ? ME_WATCHING(frame, FACES.worried) : undefined}
    />
  );
};

/** f2: after the upload the bad take is gone: the copy dissolves, the phone turns green. */
const Gone: React.FC<ShotProps> = ({ frame, duration }) => {
  const gone = word("f2", 9) - at("f2");
  const fade = interpolate(frame, [gone - 10, gone + 8], [1, 0], LINEAR);
  const done = frame >= gone - 4;
  return (
    <Doorstep
      frame={frame}
      camera={[[0.4, 1.7, 5.4], [0.1, 1.6, 4.9]]}
      target={[-3.6, 1.05, 2.6]}
      t={interpolate(frame, [0, duration], [0, 1], LINEAR)}
      fov={38}
      screen={done ? (C.cmdKeep as `#${string}`) : (C.brand as `#${string}`)}
      her={{ pose: done ? blend(idle(frame, "her"), POSES.cheer, interpolate(frame, [gone, gone + 10], [0, 0.7], OUT)) : add(idle(frame, "her"), { armR: 0.9, reachR: 0.3 }), face: done ? FACES.happy : FACES.calm, shift: 1.1 }}
      copy={{ opacity: fade, power: 0.35 }}
    >
      {done ? <LightPool position={[HER_TRIPOD[0], 0.03, HER_TRIPOD[2]]} radius={2.2} color={SIGNAL.keep} power={1.3} /> : null}
      {fade < 1 && fade > 0 ? (
        <Motes count={40} center={[HER_SPOT[0], 1.2 + (1 - fade) * 1.2, HER_SPOT[2]]} size={[0.9, 1.8, 0.9]} color={SIGNAL.cut} power={3} rise={1.2} seed="gone" />
      ) : null}
    </Doorstep>
  );
};

const SHOTS: readonly Shot[] = [
  { id: "rule", from: 0, component: Rule },
  { id: "town", from: at("a2"), component: Town },
  { id: "baker", from: at("b1"), component: Baker },
  { id: "hall", from: at("b2"), component: (p) => <Baker {...p} asleep /> },
  { id: "eleven", from: at("b3"), component: Eleven },
  { id: "empty", from: at("c1"), component: Empty },
  { id: "gossip", from: at("c2"), component: Gossip },
  { id: "walk", from: at("d1"), component: WalkPast },
  { id: "wrong", from: at("d2"), component: Wrong },
  { id: "stood", from: at("d3"), component: StoodUp },
  { id: "noturn", from: at("d4"), component: NoTurn },
  { id: "watching", from: at("d5"), component: Watching },
  { id: "command", from: at("e1"), component: Command },
  { id: "retake", from: at("f1"), component: (p) => <Command {...p} retake /> },
  { id: "gone", from: at("f2"), component: Gone },
];

const cmd = indexOfWord(narration, "e1", 0);
const brand = indexOfWord(narration, "f2", 2);
const MARKS: Record<number, CaptionMark> = {
  [cmd]: { color: C.cmdCut, text: "“Cleo cut”", join: 1 },
  [brand]: { text: "CleoCuts", join: 1, color: "#ffffff" },
};

/** “In this town, your bad takes stay standing”: the story video whose ending is the product. */
export const RedOnes: React.FC = () => (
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
    <Audio src={staticFile("voice/RedOnes/narration.wav")} from={START} />
    <Bed volume={1.4} />
    <Cue name="tension" at={at("e1") - 150} skip={7} volume={0.7} />
    <Cue name="sparkle" at={word("f2", 9)} volume={0.9} />
    <Cue name="relief" at={word("f2", 9) - 20} volume={0.9} />
  </AbsoluteFill>
);
