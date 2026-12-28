import { Easing, interpolate, useCurrentFrame } from "remotion";
import { LINEAR, MOVE } from "../../theme";
import { CameraRig, lerp3, type Vec3 } from "../CameraRig";
import { Figure, type FigureFace, type FigureLook, type FigurePose, LOOKS } from "../Figure";
import { LightPool, Motes } from "../Fx";
import { Night } from "../Night";
import { glow, NIGHT, SIGNAL } from "../palette";
import { add, blend, blink, FACES, idle, POSES, speak, strideLength, talk, walk } from "../poses";
import { Stage } from "../Stage";

/** A lit patch of street for the figures to stand on: road, motes and, if wanted, a lamp. */
const Patch: React.FC<{
  /** Where the lamp stands and how high its light is; it is a real light. */
  readonly lamp?: Vec3;
}> = ({ lamp }) => (
  <>
    <Night />
    <mesh rotation={[-Math.PI / 2, 0, 0]}>
      <planeGeometry args={[400, 400]} />
      <meshStandardMaterial color={NIGHT.road} roughness={0.7} />
    </mesh>
    <LightPool position={[0, 0.02, 0]} radius={3.2} color={NIGHT.moon} power={0.25} />
    {lamp ? (
      <group position={[lamp[0], 0, lamp[2]]}>
        <mesh position={[0, lamp[1] / 2, 0]}>
          <cylinderGeometry args={[0.05, 0.08, lamp[1], 8]} />
          <meshStandardMaterial color={NIGHT.metal} />
        </mesh>
        <mesh position={[0, lamp[1] + 0.2, 0]}>
          <boxGeometry args={[0.34, 0.44, 0.34]} />
          <meshBasicMaterial color={glow(NIGHT.lamp, 4)} toneMapped={false} />
        </mesh>
        <pointLight position={[0, lamp[1], 0]} color={NIGHT.lamp} intensity={26} distance={14} decay={2} />
        <LightPool position={[0, 0.02, 0]} radius={4.2} color={NIGHT.lamp} power={1.1} />
      </group>
    ) : null}
    <Motes count={40} center={[0, 2.2, -6]} size={[10, 4, 8]} />
  </>
);

/** A face that blinks. */
const alive = (face: FigureFace, frame: number, seed: string): FigureFace => ({
  ...face,
  eyes: (face.eyes ?? 1) * blink(frame, seed),
});

const FRONT = ["kid", "girl", "boy", "elder"] as const;
const BACK = ["woman", "man", "baker", "stranger"] as const;

/** All eight looks: four in front, four on a step behind them, turned three-quarters. */
export const FigureLooks: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 89], [0, 1], MOVE);

  return (
    <Stage>
      <Patch lamp={[-2.7, 3.5, 2.4]} />
      <CameraRig position={lerp3([-0.5, 2.3, 10.4], [0.5, 2.4, 9.8], t)} target={[0, 1.75, -0.4]} fov={40} />
      <mesh position={[0, 0.725, -1.5]}>
        <boxGeometry args={[4.8, 1.45, 1.7]} />
        <meshStandardMaterial color={NIGHT.pavement} roughness={0.8} />
      </mesh>
      {FRONT.map((name, i) => (
        <Figure
          key={name}
          look={LOOKS[name]}
          position={[-1.5 + i, 0, 0.6]}
          rotationY={0.55}
          pose={add(POSES.stand, idle(frame, name))}
          face={alive(FACES.happy, frame, name)}
        />
      ))}
      {BACK.map((name, i) => (
        <Figure
          key={name}
          look={LOOKS[name]}
          position={[-1.5 + i, 1.45, -1.3]}
          rotationY={-0.55}
          pose={add(POSES.stand, idle(frame, name))}
          face={alive(FACES.calm, frame, name)}
        />
      ))}
    </Stage>
  );
};

const HELD = ["stand", "holdPhone", "wave", "slump", "startle", "point", "facepalm", "cheer", "peek", "sit"] as const;
const MOODS: Record<(typeof HELD)[number], FigureFace> = {
  stand: FACES.calm,
  holdPhone: FACES.talking,
  wave: FACES.happy,
  slump: FACES.sad,
  startle: FACES.shocked,
  point: FACES.angry,
  facepalm: FACES.wince,
  cheer: FACES.talking,
  peek: { ...FACES.worried, lookX: 0.9 },
  sit: FACES.happy,
};
const HOLD = 30;
const WALK_IN = 60;
const WALK_OUT = 80;
export const POSES_FRAMES = WALK_IN + HELD.length * HOLD + WALK_OUT;
const POP = { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.bezier(0.34, 1.56, 0.64, 1) } as const;

/** One figure walks in, goes through every held pose for a second each and walks off. */
export const FigurePoses: React.FC = () => {
  const frame = useCurrentFrame();
  const look = LOOKS.girl;
  const leave = WALK_IN + HELD.length * HOLD;
  const speed = 1.5 / WALK_IN;
  const x = frame < WALK_IN ? -1.5 + speed * frame : frame < leave ? 0 : speed * (frame - leave);
  const walking = walk((x / strideLength(1, look.height)) * Math.PI * 2);
  const index = Math.min(HELD.length - 1, Math.max(0, Math.floor((frame - WALK_IN) / HOLD)));
  const name = HELD[index];
  const since = frame - WALK_IN - index * HOLD;

  let pose: FigurePose;
  if (frame < WALK_IN) {
    pose = walking;
  } else if (frame >= leave) {
    pose = blend(POSES[HELD[HELD.length - 1]], walking, interpolate(frame, [leave, leave + 8], [0, 1], LINEAR));
  } else {
    const from = index === 0 ? walk(0) : POSES[HELD[index - 1]];
    pose = add(blend(from, POSES[name], interpolate(since, [0, 9], [0, 1], POP)), idle(frame), 0.6);
  }
  const aim = WALK_IN + HELD.indexOf("point") * HOLD;
  const turn =
    frame < leave
      ? interpolate(frame, [WALK_IN - 6, WALK_IN + 8], [Math.PI / 2, 0.3], MOVE) +
        interpolate(frame, [aim, aim + 8, aim + HOLD, aim + HOLD + 8], [0, 0.9, 0.9, 0], MOVE)
      : interpolate(frame, [leave, leave + 10], [0.3, Math.PI / 2], MOVE);

  return (
    <Stage>
      <Patch />
      <CameraRig position={[0.5, 1.5, 5.4]} target={[0, 0.95, 0]} fov={40} />
      <Figure
        look={look}
        position={[x, 0, 0]}
        rotationY={turn}
        pose={pose}
        face={frame < WALK_IN || frame >= leave ? alive(FACES.happy, frame, "p") : alive(MOODS[name], frame, "p")}
        holding={name === "holdPhone" && frame >= WALK_IN && frame < leave ? "phone" : null}
      />
    </Stage>
  );
};

const EXPRESSIONS: readonly FigureFace[] = [
  FACES.calm,
  FACES.happy,
  FACES.talking,
  FACES.worried,
  FACES.sad,
  FACES.angry,
  FACES.shocked,
  FACES.wince,
  FACES.asleep,
  { mouth: "smile", lookX: -1, lookY: 0.4 },
  { mouth: "neutral", lookX: 1, brows: 0.4 },
];
const SHOWN = 18;
const CLOSE_UPS: readonly FigureLook[] = [LOOKS.girl, LOOKS.elder];
export const FACES_FRAMES = EXPRESSIONS.length * SHOWN * CLOSE_UPS.length;

/** A close-up that goes through the expressions, first on the girl, then on the elder. */
export const FigureFaces: React.FC = () => {
  const frame = useCurrentFrame();
  const round = Math.floor(frame / (EXPRESSIONS.length * SHOWN)) % CLOSE_UPS.length;
  const look = CLOSE_UPS[round];
  const face = EXPRESSIONS[Math.floor(frame / SHOWN) % EXPRESSIONS.length];
  const eye = 0.965 + 0.24;

  return (
    <Stage>
      <Patch lamp={[-2.2, 3.2, 2.6]} />
      <CameraRig position={[0.3, eye + 0.14, 2.5]} target={[0, eye + 0.03, 0]} fov={32} drift={0.01} />
      <Figure look={{ ...look, height: 1 }} rotationY={0.25} pose={add(POSES.stand, idle(frame, "f"), 1.5)} face={face} />
    </Stage>
  );
};

const ECHOES: readonly { look: FigureLook; color: string; at: Vec3; turn: number }[] = [
  { look: LOOKS.boy, color: SIGNAL.cut, at: [-1.15, 0, 1.0], turn: 0.5 },
  { look: LOOKS.woman, color: SIGNAL.keep, at: [1.15, 0, 0.6], turn: -0.5 },
  { look: LOOKS.man, color: SIGNAL.start, at: [-0.65, 0, -2.0], turn: 0.3 },
  { look: LOOKS.baker, color: SIGNAL.finish, at: [0.8, 0, -2.2], turn: -0.2 },
  { look: LOOKS.elder, color: SIGNAL.pause, at: [-1.6, 0, -4.4], turn: 0.4 },
  { look: LOOKS.stranger, color: SIGNAL.white, at: [1.75, 0, -4.8], turn: -0.4 },
];

/** A normal figure among six apparitions in the signal colours; the white one fades out and back. */
export const FigureSpectral: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 119], [0, 1], MOVE);
  const moves: readonly FigurePose[] = [
    talk(frame, "a"),
    add(POSES.wave, { armROut: 0.25 * Math.sin(frame / 3) }),
    walk(frame / 5),
    add(POSES.stand, idle(frame, "d")),
    POSES.slump,
    add(POSES.stand, idle(frame, "f")),
  ];

  return (
    <Stage>
      <Patch />
      <CameraRig position={lerp3([0.4, 2.7, 8.6], [-0.3, 2.4, 7.6], t)} target={[0, 1.0, -1.2]} fov={40} />
      <Figure
        look={LOOKS.girl}
        position={[0.05, 0, -0.2]}
        pose={add(POSES.holdPhone, idle(frame, "g"))}
        face={alive({ mouth: speak(frame, "g"), lookX: -0.5 }, frame, "g")}
        holding="phone"
      />
      {ECHOES.map((e, i) => (
        <Figure
          key={e.color}
          look={e.look}
          position={e.at}
          rotationY={e.turn}
          pose={moves[i]}
          face={i === 4 ? FACES.sad : alive(i === 0 ? { mouth: speak(frame, "a") } : FACES.happy, frame, e.color)}
          spectral={{ color: e.color, opacity: i === 5 ? 0.5 + 0.5 * Math.cos((frame / 119) * Math.PI * 2) : 1 }}
        />
      ))}
    </Stage>
  );
};
