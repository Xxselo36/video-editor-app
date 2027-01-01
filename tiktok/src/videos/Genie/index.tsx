import { Audio } from "@remotion/media";
import { AbsoluteFill, interpolate, Sequence, staticFile, useCurrentFrame } from "remotion";
import { EndCard } from "../../components/EndCard";
import { Sfx } from "../../components/Sfx";
import { C, LINEAR, OUT } from "../../theme";
import { CameraRig, lerp3, type Vec3 } from "../../town/CameraRig";
import { Captions, type CaptionMark } from "../../town/Captions";
import { Figure, LOOKS, proportions, type FigureFace, type FigurePose } from "../../town/Figure";
import { LightPool, Motes } from "../../town/Fx";
import { indexOfWord, lineStartFrame, type Narration, toFrame, wordStartFrame } from "../../town/narration";
import { Night } from "../../town/Night";
import { add, blend, blink, FACES, idle, POSES, speak, talk } from "../../town/poses";
import { Ball, Halo, Tripod } from "../../town/Props";
import { type Shot, ShotPlayer, type ShotProps } from "../../town/Shots";
import { Cue } from "../../town/Sound";
import { Stage } from "../../town/Stage";
import { Street } from "../../town/Street";
import narrationJson from "./narration.json";
import {
  BakerStuff,
  BakeryStall,
  Bolt,
  BreadTable,
  Castle,
  Empire,
  Eruption,
  Genie as GenieFigure,
  GENIE_VIOLET,
  GoldHeap,
  KeepOut,
  KING_HEAD,
  LampInside,
  OilLamp,
  Poof,
  Shine,
  spoutOf,
  StarLoaf,
  tableTop,
  ThroneRoom,
} from "./parts";

const FPS = 30;
const narration = narrationJson as Narration;
/** Frame on which the voice starts. */
const START = 4;
const at = (line: string): number => START + lineStartFrame(narration, line, FPS);
const w = (line: string, n: number): number => START + wordStartFrame(narration, indexOfWord(narration, line, n), FPS);
const endOf = (line: string): number => START + toFrame(narration.lines.find((l) => l.id === line)?.end ?? 0, FPS);
const SPEECH_END = START + toFrame(narration.duration, FPS);
const END_CARD = 60;
export const GENIE_FRAMES = SPEECH_END + END_CARD;

// The set: the baker stands at his stall on the right pavement and films across a small table
// (tonight's loaf, and the lamp he put next to it) into a phone on a tripod. Everything is laid
// out along the line he looks along; the viewer stands on his left.
const BAKER = LOOKS.baker;
const TURN = -Math.PI / 2 + 0.35;
const FWD: readonly [number, number] = [Math.sin(TURN), Math.cos(TURN)];
const LEFT: readonly [number, number] = [Math.cos(TURN), -Math.sin(TURN)];
/** A point `f` metres in front of `base` and `l` metres to the baker's left (towards the viewer). */
const on = (base: Vec3, f: number, l: number, y = base[1]): Vec3 => [base[0] + FWD[0] * f + LEFT[0] * l, y, base[2] + FWD[1] * f + LEFT[1] * l];
const SPOT: Vec3 = [4.1, 0.15, 3.6];
const TABLE = on(SPOT, 0.62, 0);
const TRIPOD = on(SPOT, 1.3, 0, 0);
const PHONE: Vec3 = [TRIPOD[0], 1.32, TRIPOD[2]];
/** The stall stands across the pavement behind him and faces up the street, towards the viewer. */
const STALL: Vec3 = [4.2, 0.15, 2.0];
const STUFF: Vec3 = [5.45, 0.15, 4.2];
const LAMP_AT: readonly [number, number] = [LEFT[0] * 0.18 - FWD[0] * 0.22, LEFT[1] * 0.18 - FWD[1] * 0.22];
const LOAF_AT: readonly [number, number] = [FWD[0] * 0.12 - LEFT[0] * 0.14, FWD[1] * 0.12 - LEFT[1] * 0.14];
const LAMP = tableTop(TABLE, LAMP_AT[0], LAMP_AT[1]);
const LOAF = tableTop(TABLE, LOAF_AT[0], LOAF_AT[1]);
const LAMP_TURN = Math.PI + 0.35;
const SPOUT = spoutOf(LAMP, LAMP_TURN);
/** Where the cloth polishes: the flank of the lamp that faces the viewer. */
const CLOTH: Vec3 = [LAMP[0] + LEFT[0] * 0.13, LAMP[1] + 0.2, LAMP[2] + LEFT[1] * 0.13];
/** The sign stands in front of the lamp's handle and faces the camera of the lamp shots. */
const SIGN: Vec3 = [LAMP[0] + LEFT[0] * 0.24 - FWD[0] * 0.16, LAMP[1], LAMP[2] + LEFT[1] * 0.24 - FWD[1] * 0.16];
const SIGN_TURN = Math.atan2(FWD[0] * 1.15 + LEFT[0] * 1.55, FWD[1] * 1.15 + LEFT[1] * 1.55);
/** Where the genie's hips float when he towers over the street: in front of the baker, on his right. */
const HOVER = on(SPOT, 1.0, -0.9, 2.55);
/** He is turned towards the viewer more than towards the baker: it is his story. */
const FACING = 0.15;
const BIG = 1.6;

const unit = (v: Vec3): Vec3 => {
  const l = Math.hypot(v[0], v[1], v[2]) || 1;
  return [v[0] / l, v[1] / l, v[2] / l];
};
const along = (p: Vec3, d: Vec3, k: number): Vec3 => [p[0] + d[0] * k, p[1] + d[1] * k, p[2] + d[2] * k];
const rx = (v: Vec3, a: number): Vec3 => [v[0], v[1] * Math.cos(a) - v[2] * Math.sin(a), v[1] * Math.sin(a) + v[2] * Math.cos(a)];
const ry = (v: Vec3, a: number): Vec3 => [v[0] * Math.cos(a) + v[2] * Math.sin(a), v[1], -v[0] * Math.sin(a) + v[2] * Math.cos(a)];
/** A figure as the camera needs to know it: where it stands, how it is turned and how it holds itself. */
type Body = { readonly feet: Vec3; readonly turn: number; readonly scale: number; readonly height?: number; readonly pose: FigurePose };
/** The point between a figure's eyes and the way its face points, from the measures in town/Figure. */
const faceOf = ({ feet, turn, scale, height, pose }: Body): { readonly eyes: Vec3; readonly normal: Vec3 } => {
  const p = proportions(height);
  const k = p.head / p.body;
  const inHead = (v: Vec3): Vec3 => ry(rx(v, pose.headPitch ?? 0), pose.headYaw ?? 0);
  const inTorso = (v: Vec3): Vec3 => rx(ry(v, pose.twist ?? 0), pose.lean ?? 0);
  const e = inHead([0, 0.226 * k, 0.265 * k]);
  const t = inTorso([e[0], e[1] + 0.565, e[2]]);
  const size = scale * p.body;
  const w = ry([t[0] * size, (t[1] + 0.4 + (pose.bob ?? 0)) * size, t[2] * size], turn);
  return { eyes: [feet[0] + w[0], feet[1] + w[1], feet[2] + w[2]], normal: ry(inTorso(inHead([0, 0, 1])), turn) };
};
/** Where the genie is at `size` (1 towering, 0 back in the spout). */
const genieAt = (size: number, frame = 0): { readonly hip: Vec3; readonly scale: number; readonly feet: Vec3 } => {
  const scale = BIG * Math.max(0.03, 0.4 + 0.6 * size);
  const hip = lerp3(SPOUT, HOVER, 0.45 + 0.55 * size);
  return { hip, scale, feet: [hip[0], hip[1] - 0.52 * scale + Math.sin(frame / 9) * 0.05 * scale, hip[2]] };
};

const run = (frame: number, duration: number): number => interpolate(frame, [0, duration], [0, 1], LINEAR);
type Acting = { readonly pose: FigurePose; readonly face: FigureFace };
type Mood = "offer" | "grand" | "idle" | "flat" | "deadpan" | "snap" | "shock" | "beg" | "no" | "curious" | "hurt" | "stare" | "twitch" | "hope" | "roar";
/** Head turned down to the baker, who stands to his left below him. */
const DOWN: FigurePose = { headYaw: 0.6, headPitch: 0.3, twist: 0.2 };
/** ...and the eyes do the rest. */
const EYES_DOWN = { lookX: 0.7, lookY: -0.7 } as const;
const genieActs = (mood: Mood, frame: number): Acting => {
  const base = idle(frame, "genie");
  const k = interpolate(frame, [0, 5], [0.55, 1], OUT);
  const say = speak(frame, "genie");
  switch (mood) {
    case "grand":
      return { pose: blend(base, add(POSES.cheer, { lean: -0.05, legLOut: 0, legROut: 0, headPitch: 0.1 }), k), face: { brows: 1, eyes: 1.25, mouth: "open" } };
    case "offer":
      return { pose: blend(base, { armL: 0.75, armR: 0.75, armLOut: 1.0, armROut: 1.0, reachL: 0.15, reachR: 0.15, lean: 0.08 }, k), face: { brows: -0.2, eyes: 1.25, mouth: frame % 8 < 5 ? "open" : "smile" } };
    case "roar":
      return { pose: blend(base, add(POSES.cheer, { lean: 0.25, legLOut: 0, legROut: 0, ...DOWN }), k), face: { brows: 1, eyes: 1.3, mouth: frame % 6 < 4 ? "open" : "o", ...EYES_DOWN } };
    case "flat":
      return { pose: blend(base, { headPitch: 0.12, lean: 0.06, armL: 0.15, armR: 0.15, squash: 0.06 }, k), face: { brows: -0.5, eyes: frame % 26 < 3 ? 0 : 0.6, mouth: "neutral" } };
    case "deadpan":
      return { pose: add(base, { armLOut: 0.1, armROut: 0.1 }), face: { brows: 0.35, eyes: 0.5, mouth: "neutral" } };
    case "snap":
      return { pose: blend(base, { armR: 2.1, armROut: 0.5, reachR: 0.25, headTilt: 0.12 }, k), face: { brows: 0.35, eyes: 0.42, mouth: "frown" } };
    case "shock":
      return { pose: blend(base, add(POSES.startle, { legLOut: 0, legROut: 0, ...DOWN }), k), face: { ...FACES.shocked, eyes: 1.4, ...EYES_DOWN } };
    case "beg":
      return { pose: blend(base, { armL: 1.5, armR: 1.5, armLOut: 0.35, armROut: 0.35, reachL: 0.3, reachR: 0.3, lean: 0.32, ...DOWN }, k), face: { brows: -1, eyes: 1.25, mouth: say, ...EYES_DOWN } };
    case "hope":
      return { pose: blend(base, { armL: 1.3, armR: 1.3, armLOut: -0.2, armROut: -0.2, reachL: 0.2, reachR: 0.2, lean: 0.3, ...DOWN }, k), face: { brows: -1, eyes: 1.35, mouth: "smile", ...EYES_DOWN } };
    case "no":
      return { pose: blend(base, { armL: 1.0, armR: 1.0, armLOut: -0.55, armROut: -0.55, lean: -0.08, headPitch: -0.1, headYaw: -0.3 }, k), face: { brows: 1, eyes: 0.6, mouth: "frown" } };
    case "curious":
      return { pose: blend(base, { lean: 0.45, headTilt: 0.22, armL: 0.5, armLOut: 0.3, headYaw: 0.6, headPitch: 0.35 }, k), face: { brows: -0.3, eyes: 1.25, mouth: "o" } };
    case "hurt":
      return { pose: blend(base, { lean: -0.16, armR: 1.25, armROut: -0.4, reachR: 0.2, headPitch: -0.06 }, k), face: { brows: 1, eyes: 1.35, mouth: "o" } };
    case "stare":
      return { pose: add(base, { lean: 0.2, ...DOWN }), face: { brows: 1, eyes: 0.8, mouth: "frown", ...EYES_DOWN } };
    case "twitch":
      return { pose: add(base, { headTilt: Math.sin(frame * 2.2) * 0.035 }), face: { brows: 0.7, eyes: frame % 9 < 2 ? 0.25 : 0.8, mouth: "frown" } };
    default:
      return { pose: base, face: { brows: 0.2, eyes: blink(frame, "genie"), mouth: "neutral" } };
  }
};
type BakerMood = "stare" | "talk" | "shh" | "flub" | "ask" | "palm" | "wave" | "um" | "flatly" | "shrug" | "cmd" | "ignore" | "rub" | "look" | "hopeful" | "back";
/** Looking up at the genie, who hovers to his right. */
const UP: FigurePose = { headYaw: -0.73, headPitch: -0.55 };
const bakerActs = (mood: BakerMood, frame: number): Acting => {
  const say: Acting = { pose: talk(frame, "baker"), face: { ...FACES.happy, mouth: speak(frame, "baker"), eyes: blink(frame, "baker") } };
  const k = interpolate(frame, [0, 5], [0.5, 1], OUT);
  const slow = interpolate(frame, [0, 12], [0, 1], OUT);
  const still = idle(frame, "baker");
  switch (mood) {
    case "shh":
      return { pose: blend(say.pose, { armR: 2.5, armROut: 0.5, reachR: 0.3, armL: 0.2 }, k), face: { brows: 0.4, eyes: 0.15, mouth: "o" } };
    case "flub":
      return { pose: blend(say.pose, POSES.startle, k), face: FACES.shocked };
    case "palm":
      return { pose: blend(say.pose, POSES.facepalm, k), face: FACES.wince };
    case "ask":
      return { pose: blend(still, { armR: 2.45, armROut: 0.55, reachR: 0.3, twist: -0.1 }, k), face: { brows: -0.2, eyes: 0.9, mouth: speak(frame, "ask") } };
    case "wave":
      return { pose: blend(say.pose, { armR: 2.2 + Math.sin(frame / 1.5) * 0.25, armROut: 0.6, reachR: 0.25 }, k), face: { ...FACES.happy, eyes: blink(frame, "baker") } };
    case "look":
      return { pose: blend(still, UP, slow), face: { brows: 0.1, eyes: 0.62, mouth: "neutral" } };
    case "stare":
      return { pose: add(still, UP), face: { brows: 0.15, eyes: 0.8, mouth: "neutral" } };
    case "um":
      return { pose: add(still, UP), face: { brows: -0.3, eyes: 0.9, mouth: "o" } };
    case "flatly":
      return { pose: add(still, UP), face: { brows: 0.1, eyes: 0.55, mouth: speak(frame, "flat") } };
    case "hopeful":
      return { pose: blend(still, UP, k), face: { ...FACES.happy, eyes: 1.1 } };
    case "back":
      return { pose: blend(add(still, UP), still, slow), face: { brows: 0, eyes: 0.7, mouth: "neutral" } };
    case "shrug":
      return { pose: blend(still, { armLOut: 0.9, armROut: 0.9, armL: 0.5, armR: 0.5, bob: 0.03, headTilt: 0.15 }, k), face: { brows: -0.3, eyes: 0.7, mouth: "neutral" } };
    case "cmd":
      return { pose: add(still, { armR: 0.4 }), face: { brows: 0, eyes: 1, mouth: frame > 1 && frame < 16 ? speak(frame, "cmd") : "smile" } };
    case "ignore":
      return { pose: say.pose, face: { ...say.face, brows: 0, eyes: 0.55 } };
    case "rub":
      return { pose: add(still, { armL: 1.3, armLOut: -0.1 + Math.sin(frame * 1.5) * 0.12, reachL: 0.25, lean: 0.16, headPitch: 0.34, headYaw: 0.22 }), face: { ...FACES.happy, lookY: -0.5 } };
    default:
      return say;
  }
};

type Cam = { readonly from: Vec3; readonly to: Vec3; readonly target: Vec3; readonly fov: number };
const fovFor = (height: number, dist: number): number => (2 * Math.atan(height / 2 / dist) * 180) / Math.PI;
/**
 * A camera `dist` away from a face along `dir`, showing `height` metres of the
 * world there, with the eyes `above` (a share of the frame) over its middle so
 * that the caption sits under the face. It pushes in by `push` over the shot.
 */
const closeUp = (eyes: Vec3, dir: Vec3, dist: number, height: number, above = 0.1, push = 0.05): Cam => {
  const from = along(eyes, unit(dir), dist);
  const target: Vec3 = [eyes[0], eyes[1] - above * height, eyes[2]];
  return { from, to: lerp3(from, target, push), target, fov: fovFor(height, dist) };
};
/** From where the viewer stands: up the street, on the baker's left. */
const VIEW: Vec3 = unit([-1.9, 0.05, 3.8]);
/** From beside the genie's head, down on the baker. */
const POV: Vec3 = unit([(HOVER[0] - SPOT[0]) * 0.645, 0.5, (HOVER[2] - SPOT[2]) * 0.645]);
/** In front of the genie's face, a little below it and between where he looks and where he is turned. */
const genieDir = (g: Body): Vec3 => {
  const n = faceOf(g).normal;
  return unit([n[0] * 0.3 + Math.sin(g.turn) * 0.7, n[1] * 0.45 - 0.04, n[2] * 0.3 + Math.cos(g.turn) * 0.7]);
};
const CAMS = {
  street: () => ({ from: [0.6, 1.6, 10.8], to: [0.75, 1.6, 10.4], target: [3.7, 1.7, 3.2], fov: 40 }),
  wide: () => ({ from: [1.5, 1.35, 9.6], to: [1.58, 1.35, 9.35], target: [3.15, 2.62, 3.5], fov: 46 }),
  high: () => ({ from: [-3.5, 8.5, 11.5], to: [-3.1, 8.0, 10.9], target: [3.0, 2.2, 3.2], fov: 46 }),
  bakerFull: () => ({ from: [2.2, 1.6, 7.4], to: [2.3, 1.58, 7.2], target: [3.95, 1.3, 3.65], fov: 40 }),
  bakerMed: (_g, b) => closeUp(faceOf(b).eyes, VIEW, 4.0, 2.0, 0.12),
  bakerFace: (_g, b) => closeUp(faceOf(b).eyes, VIEW, 3.6, 1.25, 0.09),
  pov: (_g, b) => closeUp(faceOf(b).eyes, POV, 3.2, 2.2, 0.12),
  povTight: (_g, b) => closeUp(faceOf(b).eyes, POV, 3.2, 1.25, 0.09),
  /** Over the baker's hat, up at the genie. */
  ots: (g) => {
    const from: Vec3 = [5.1, 1.78, 4.12];
    const target: Vec3 = [g.feet[0], g.feet[1] + 1.0 * g.scale, g.feet[2]];
    return { from, to: lerp3(from, target, 0.04), target, fov: 52 };
  },
  genie: (g) => closeUp(faceOf({ ...g, pose: {} }).eyes, [Math.sin(g.turn), -0.1, Math.cos(g.turn)], 3.2 * g.scale, 2.4 * g.scale, 0.17),
  genieFace: (g) => closeUp(faceOf(g).eyes, genieDir(g), 2.6 * g.scale, 2.0 * g.scale, 0.12),
  genieEyes: (g) => closeUp(faceOf(g).eyes, genieDir(g), 2.2 * g.scale, 1.3 * g.scale, 0.07, 0.03),
  genieLow: (g) => {
    const from: Vec3 = [g.feet[0] + 0.35, 0.5, g.feet[2] + 2.1 * g.scale];
    return { from, to: [from[0], from[1] + 0.05, from[2] - 0.2], target: [g.feet[0], g.feet[1] + 0.95 * g.scale, g.feet[2]], fov: 52 };
  },
  lamp: () => ({ from: on(TABLE, 1.15, 1.55, 1.5), to: on(TABLE, 1.05, 1.42, 1.47), target: [LAMP[0], LAMP[1] + 0.22, LAMP[2]], fov: 38 }),
  phone: () => ({ from: on(SPOT, 0.3, 0.28, 1.55), to: on(SPOT, 0.36, 0.26, 1.53), target: PHONE, fov: 34 }),
  phoneTight: () => ({ from: on(SPOT, 0.62, 0.12, 1.42), to: on(SPOT, 0.7, 0.1, 1.4), target: PHONE, fov: 26 }),
  /** The loaf from the side the lamp is not on. */
  bread: () => ({ from: on(TABLE, 1.0, -0.8, LOAF[1] + 0.85), to: on(TABLE, 0.9, -0.72, LOAF[1] + 0.78), target: [LOAF[0], LOAF[1] + 0.1, LOAF[2]], fov: 40 }),
  /** The lamp and the hand on it. */
  rub: () => ({ from: on(TABLE, 1.25, 2.0, 1.05), to: on(TABLE, 1.15, 1.85, 1.04), target: [LAMP[0], LAMP[1] + 0.14, LAMP[2]], fov: 33 }),
  /** The lamp below and the genie above it, for his way back in. */
  zip: () => ({ from: on(TABLE, 1.3, 2.7, 1.6), to: on(TABLE, 1.25, 2.55, 1.55), target: [SPOUT[0] - 0.12, 1.72, SPOUT[2] - 0.25], fov: 44 }),
} as const satisfies Record<string, (genie: Body, baker: Body) => Cam>;
type CamName = keyof typeof CAMS;

type SceneProps = {
  readonly cam: CamName;
  readonly baker?: BakerMood;
  readonly genie?: Mood | null;
  /** 1 = towering, smaller once he has nothing left to give; two numbers animate over the shot. */
  readonly size?: number | readonly [number, number];
  /** The change of size waits a moment and then speeds up: sucked back into the lamp. */
  readonly zip?: boolean;
  readonly shake?: number;
  /** How far he is out of the lamp at the start and at the end of the shot (0 to 1). */
  readonly rising?: readonly [number, number];
  readonly storm?: boolean;
  readonly lampShine?: number;
  /** Frame of the shot on which a wish goes off at the phone. */
  readonly poof?: number;
  readonly keepOut?: boolean;
  /** A cloth is polishing the lamp. */
  readonly rub?: boolean;
  /** The loaf gets the light it deserves. */
  readonly holy?: boolean;
};
/** The street outside the bakery: the stall, the baker at his tripod, the loaf and the lamp, and the genie if he is out. */
const Scene: React.FC<ShotProps & SceneProps> = ({ frame, duration, cam, baker = "talk", genie = "idle", size = 1, shake = 0, rising, storm = false, lampShine = 0, poof, keepOut = false, rub = false, holy = false, zip = false }) => {
  const t = run(frame, duration);
  const sz = typeof size === "number" ? size : zip ? size[0] + (size[1] - size[0]) * interpolate(frame, [3, 13], [0, 1], LINEAR) ** 2.4 : interpolate(frame, [0, Math.min(16, duration)], [size[0], size[1]], OUT);
  const jolt = shake ? Math.sin(frame * 2.7) * 0.03 * shake : 0;
  const b = bakerActs(baker, frame);
  const g = genie ? genieActs(genie, frame) : null;
  const place = genieAt(sz);
  const out = rising ? interpolate(frame, [0, Math.max(1, duration - 1)], [rising[0], rising[1]], OUT) : 1;
  // The camera is set for how they hold themselves once they have settled into the shot.
  const still = genieAt(typeof size === "number" ? size : zip ? size[0] : size[1], frame);
  const c = CAMS[cam]({ feet: still.feet, turn: FACING, scale: still.scale, pose: genie ? genieActs(genie, 12).pose : {} }, { feet: SPOT, turn: TURN, scale: 1, height: BAKER.height, pose: bakerActs(baker, 14).pose });
  const flash = storm && (frame % 11 < 2 || (frame + 5) % 17 < 2);
  const hero = cam === "genieLow";
  return (
    <>
      <Night fog={0.02} light={flash ? 2.6 : storm ? 1.35 : 1} tint={storm ? "#ff7a4a" : undefined} moon={hero ? [c.from[0] - 3.5, c.from[1] + 50, c.from[2] - 40] : undefined} />
      <Street />
      <Motes count={70} center={[2, 2.5, 3]} size={[12, 5, 14]} />
      <CameraRig position={lerp3(c.from, c.to, t)} target={[c.target[0], c.target[1] + jolt, c.target[2]]} fov={c.fov} roll={jolt} />
      <BakeryStall position={STALL} rotationY={Math.PI / 2} scale={0.85} frame={frame} />
      <BakerStuff position={STUFF} />
      <Tripod position={TRIPOD} rotationY={TURN + Math.PI} screen="rec" subject={BAKER} ringPower={1.3} />
      <LightPool position={[SPOT[0], SPOT[1] + 0.02, SPOT[2]]} radius={1.7} color="#fff1dd" power={0.9} />
      <Figure look={BAKER} position={SPOT} rotationY={TURN} pose={b.pose} face={b.face} />
      <BreadTable position={TABLE}>
        <StarLoaf at={LOAF_AT} />
      </BreadTable>
      <OilLamp position={LAMP} rotationY={LAMP_TURN} shine={g ? 1 : lampShine} />
      {rub ? (
        <>
          <Ball size={[0.085, 0.07, 0.04]} position={[CLOTH[0] + FWD[0] * Math.sin(frame * 1.5) * 0.1, CLOTH[1], CLOTH[2] + FWD[1] * Math.sin(frame * 1.5) * 0.1]} color="#ff8fb8" />
          {[0, 1, 2, 3].map((i) => {
            const on = (frame + i * 3) % 8 < 4;
            return on ? <Shine key={i} position={[LAMP[0] + FWD[0] * (i * 0.16 - 0.24), LAMP[1] + 0.36 + (i % 2) * 0.16, LAMP[2] + FWD[1] * (i * 0.16 - 0.24)]} size={0.022 + (i % 2) * 0.012} color="#fff6d8" power={3.5} /> : null;
          })}
        </>
      ) : null}
      {holy ? (
        <>
          <pointLight position={[LOAF[0] + FWD[0] * 0.5, LOAF[1] + 0.9, LOAF[2] + FWD[1] * 0.5]} color="#ffe2b0" intensity={2.2} distance={3.5} decay={1.6} />
          <Halo position={[LOAF[0], LOAF[1] + 0.2, LOAF[2]]} radius={0.9 + Math.sin(frame / 3) * 0.05} color="#ffe9a8" power={0.45} />
          {[0, 1, 2, 3, 4, 5].map((i) => {
            const a = i * 1.047 + frame / 14;
            return <Shine key={i} position={[LOAF[0] + Math.cos(a) * 0.42, LOAF[1] + 0.25 + Math.sin(a * 2 + i) * 0.16, LOAF[2] + Math.sin(a) * 0.42]} size={0.018 + (i % 2) * 0.01} color="#fff6d8" power={3} />;
          })}
        </>
      ) : null}
      {keepOut ? <KeepOut position={SIGN} rotationY={SIGN_TURN} swing={Math.sin(frame / 2.2) * 0.16 * Math.max(0, 1 - frame / 26)} /> : null}
      {g ? (
        <>
          <GenieFigure position={place.hip} rotationY={FACING} scale={place.scale} pose={g.pose} face={g.face} tail={SPOUT} frame={frame} out={out} />
          <LightPool position={[place.hip[0] + 0.3, 0.03, place.hip[2] + 0.5]} radius={3.2} color={GENIE_VIOLET} power={0.9 * out * (0.3 + 0.7 * sz)} />
        </>
      ) : null}
      {storm ? (
        <>
          <Eruption position={SPOUT} to={[HOVER[0] - 0.9, HOVER[1], HOVER[2] - 2.2]} t={interpolate(frame, [0, 10], [0.3, 1], OUT) * (rising ? Math.max(0.3, rising[1]) : 1)} frame={frame} />
          {flash ? <Bolt to={[frame % 2 ? -2.5 : 0.5, 0, frame % 3 ? -5 : -1]} seed={`bolt-${Math.floor(frame / 3)}`} /> : null}
        </>
      ) : null}
      {poof !== undefined ? <Poof position={PHONE} t={(frame - poof) / 12} /> : null}
    </>
  );
};

/** Inside the lamp. */
type InsideView = "face" | "wall" | "room" | "bed" | "top";
const Inside: React.FC<ShotProps & { readonly view: InsideView; readonly mark?: boolean }> = ({ frame, duration, view, mark = false }) => {
  const t = run(frame, duration);
  const bored: Acting = { pose: add(idle(frame, "in"), { headTilt: 0.18, armR: 2.0, armROut: -0.45, reachR: 0.3, lean: 0.1 }), face: { brows: 0.2, eyes: blink(frame, "in") * 0.5, mouth: "frown", lookY: 0.3 } };
  const sulk: Acting = { pose: add(idle(frame, "in"), { armL: 1.0, armR: 1.0, armLOut: -0.55, armROut: -0.55, headPitch: 0.1 }), face: { brows: 1, eyes: 0.55, mouth: "frown" } };
  const up: Acting = { pose: add(idle(frame, "in"), { headPitch: -0.85, armLOut: 0.12, armROut: 0.12 }), face: { brows: mark ? 1 : 0.3, eyes: mark ? 0.6 : blink(frame, "in") * 0.7, mouth: "frown" } };
  const cams: Record<InsideView, Cam> = {
    top: { from: [0.2, 4.6, 1.9], to: [0.2, 4.2, 1.7], target: [0.2, 0.7, 0.15], fov: 62 },
    face: { from: [0.5, 1.75, 3.0], to: [0.45, 1.75, 2.7], target: [0.2, 1.72, 0.3], fov: 26 },
    wall: { from: [-1.4, 1.9, 0.6], to: [1.0, 1.9, 0.6], target: [-0.2, 1.95, -3.2], fov: 44 },
    room: { from: [0.3, 2.6, 5.4], to: [0.3, 2.3, 4.8], target: [0.1, 1.5, -0.4], fov: 52 },
    bed: { from: [0.6, 1.7, 3.6], to: [0.5, 1.65, 3.3], target: [0.1, 1.45, 0.2], fov: 36 },
  };
  const c = cams[view];
  const a = view === "bed" ? sulk : view === "top" ? up : bored;
  return (
    <>
      <LampInside extraMark={mark} dim={view === "bed"} />
      <CameraRig position={lerp3(c.from, c.to, t)} target={c.target} fov={c.fov} />
      {view === "wall" ? null : <GenieFigure position={[0.2, 1.0, 0.3]} rotationY={0.15} scale={1} pose={a.pose} face={a.face} tail={[0.9, 0.08, 0.9]} frame={frame} />}
    </>
  );
};

/** A flash of what he could have had. */
const Dream: React.FC<ShotProps & { readonly of: "gold" | "castle" }> = ({ frame, duration, of }) => {
  const t = run(frame, duration);
  return (
    <>
      <Night fog={0.012} light={1.2} moon={null} />
      {of === "gold" ? (
        <>
          <CameraRig position={lerp3([0.8, 2.2, 7.4], [0.6, 2.0, 6.6], t)} target={[0, 1.0, 0]} fov={42} />
          <GoldHeap frame={frame} />
        </>
      ) : (
        <>
          <CameraRig position={lerp3([-1.5, 1.2, 17], [-1.2, 1.4, 15.5], t)} target={[0.4, 5.0, 0]} fov={46} />
          <Castle />
        </>
      )}
    </>
  );
};

/** c3: "I have raised empires." */
const Raised: React.FC<ShotProps & { readonly close?: boolean; readonly crowd?: boolean }> = ({ frame, duration, close = false, crowd = false }) => {
  const t = run(frame, duration);
  const g = genieActs("grand", frame + 20);
  const grown = close || crowd ? 1 : interpolate(frame, [0, Math.max(8, duration - 2)], [0, 1], OUT);
  return (
    <>
      <Empire t={grown} frame={frame} />
      {crowd ? (
        <CameraRig position={lerp3([0.5, 1.0, -8.6], [0.4, 1.05, -8.2], t)} target={[-0.2, 1.0, -5]} fov={48} />
      ) : close ? (
        <CameraRig position={lerp3([1.5, 2.0, 0], [1.2, 2.2, -0.8], t)} target={[-2.4, 5.6, -14]} fov={40} />
      ) : (
        <CameraRig position={lerp3([0.2, 1.5, 3.4], [0.1, 1.6, 2.8], t)} target={[0, 2.4, -16]} fov={58} roll={Math.sin(frame * 2.3) * 0.012 * (1 - grown)} />
      )}
      <GenieFigure position={[-3.0, 3.6, -14]} rotationY={0.25} scale={3.0} pose={g.pose} face={g.face} tail={[-6, 0, -12]} frame={frame} />
    </>
  );
};
/** c4: "I have drowned kings." */
const Drowned: React.FC<ShotProps & { readonly close?: boolean }> = ({ frame, duration, close = false }) => {
  const t = run(frame, duration);
  const level = interpolate(frame, [0, duration], close ? [2.12, 2.3] : [1.75, 2.12], LINEAR);
  const g: Acting = { pose: add(idle(frame, "flood"), { armL: 1.0, armR: 1.0, armLOut: -0.55, armROut: -0.55, headYaw: 0.5, headPitch: 0.3 }), face: { brows: 0.4, eyes: 0.5, mouth: "smile" } };
  return (
    <>
      <ThroneRoom level={level} frame={frame} />
      {close ? (
        <CameraRig position={lerp3([0.45, 2.62, -3.3], [0.4, 2.6, -3.55], t)} target={[KING_HEAD[0], KING_HEAD[1] - 0.12, KING_HEAD[2]]} fov={30} />
      ) : (
        <CameraRig position={lerp3([0.9, 2.75, 0.9], [0.8, 2.7, 0.3], t)} target={[0, 2.5, -5.75]} fov={60} />
      )}
      <GenieFigure position={[-1.15, 3.2, -4.6]} rotationY={0.35} scale={1.05} pose={g.pose} face={g.face} tail={[-2.2, level, -4.2]} frame={frame} />
    </>
  );
};

const scene = (cam: CamName, baker: BakerMood, genie: Mood | null, extra: Partial<SceneProps> = {}): React.FC<ShotProps> => {
  const S: React.FC<ShotProps> = (p) => <Scene {...p} cam={cam} baker={baker} genie={genie} {...extra} />;
  return S;
};
const inside = (view: InsideView, mark = false): React.FC<ShotProps> => {
  const S: React.FC<ShotProps> = (p) => <Inside {...p} view={view} mark={mark} />;
  return S;
};
const dream = (of: "gold" | "castle"): React.FC<ShotProps> => {
  const S: React.FC<ShotProps> = (p) => <Dream {...p} of={of} />;
  return S;
};
/** His size once there are no wishes left. */
const SMALL = 0.3;
const small = { size: SMALL } as const;
/** Frames after the start of "I cut it out" and of "That too" at which the wish goes off. */
const GRANT1 = 16;
const GRANT2 = 14;

const SHOTS: readonly Shot[] = [
  // Three thousand years. Three thousand years inside a lamp.
  { id: "in-face", from: 0, component: inside("face") },
  { id: "in-wall", from: w("a1", 1) + 8, component: inside("wall") },
  { id: "in-top", from: w("a1", 2) + 6, component: inside("top") },
  { id: "in-room", from: at("a2"), component: inside("room") },
  { id: "in-bed", from: w("a2", 2) + 1, component: inside("bed") },
  { id: "lamp", from: w("a2", 4), component: scene("lamp", "talk", null) },
  // Then someone finally rubbed it.
  { id: "street", from: at("a3"), component: scene("street", "talk", null) },
  { id: "rub", from: w("a3", 3) - 1, component: scene("rub", "rub", null, { lampShine: 1, rub: true }) },
  // I rose in fire and thunder.
  { id: "rise", from: at("b1"), component: scene("lamp", "flub", "grand", { rising: [0.05, 0.4], storm: true, shake: 1 }) },
  { id: "rise2", from: at("b1") + 7, component: scene("high", "ignore", "grand", { rising: [0.4, 1], storm: true, shake: 1 }) },
  { id: "rise3", from: w("b1", 3), component: scene("genieLow", "ignore", "grand", { storm: true, shake: 0.6 }) },
  { id: "rise4", from: w("b1", 5), component: scene("wide", "ignore", "grand", { storm: true, shake: 0.6 }) },
  // Mortal! Three wishes! Anything!
  { id: "mortal", from: at("b2"), component: scene("genieFace", "ignore", "roar", { shake: 0.8 }) },
  { id: "three", from: w("b2", 1), component: scene("genie", "ignore", "offer") },
  { id: "gold", from: w("b2", 3), component: dream("gold") },
  { id: "castle", from: w("b2", 3) + 9, component: dream("castle") },
  { id: "grin", from: w("b2", 3) + 18, component: scene("genieFace", "ignore", "hope") },
  // He said, shh, I'm filming.
  { id: "said", from: at("b3"), component: scene("wide", "talk", "hope") },
  { id: "shh", from: w("b3", 2), component: scene("bakerMed", "shh", null) },
  { id: "filming", from: w("b3", 3), component: scene("phone", "shh", null) },
  { id: "blink", from: w("b3", 4) + 7, component: scene("genieFace", "ignore", "flat") },
  // Then he messed up a line. Can you cut that out?
  { id: "flub1", from: at("c1"), component: scene("bakerFull", "talk", "idle") },
  { id: "flub1b", from: w("c1", 3) + 2, component: scene("bakerMed", "flub", null) },
  { id: "ask1", from: at("c2"), component: scene("pov", "ask", null) },
  { id: "ask1g", from: w("c2", 4), component: scene("genieFace", "ignore", "hurt") },
  // I have raised empires. I have drowned kings. ... I cut it out.
  { id: "empire", from: at("c3"), component: Raised },
  { id: "crowd", from: w("c3", 2) + 8, component: (p) => <Raised {...p} crowd /> },
  { id: "empire2", from: w("c3", 3) + 11, component: (p) => <Raised {...p} close /> },
  { id: "kings", from: at("c4"), component: Drowned },
  { id: "kings2", from: w("c4", 3), component: (p) => <Drowned {...p} close /> },
  { id: "pause", from: endOf("c4"), component: scene("genieEyes", "ignore", "twitch") },
  { id: "cut1", from: at("c5"), component: scene("genie", "ignore", "snap") },
  { id: "cut1b", from: at("c5") + GRANT1, component: scene("phone", "ignore", null, { poof: 0 }) },
  { id: "cut1c", from: endOf("c5") + 1, component: scene("genieFace", "ignore", "flat") },
  // He messed up again. That too.
  { id: "flub2", from: at("d1"), component: scene("bakerFull", "talk", "idle") },
  { id: "flub2b", from: w("d1", 2) + 2, component: scene("bakerFace", "flub", null) },
  { id: "too", from: at("d2"), component: scene("pov", "wave", null) },
  { id: "too2", from: at("d2") + GRANT2, component: scene("wide", "wave", "stare", { poof: 0 }) },
  // Two wishes. On a video about bread.
  { id: "two", from: at("d3"), component: scene("genieEyes", "ignore", "twitch") },
  { id: "bread", from: at("d4"), component: scene("genie", "ignore", "deadpan") },
  { id: "bread1", from: w("d4", 3), component: scene("bakerFull", "talk", null) },
  { id: "bread2", from: w("d4", 4), component: scene("bread", "talk", null, { holy: true }) },
  // Last wish, mortal. Choose wisely.
  { id: "last", from: at("e1"), component: scene("ots", "ignore", "beg") },
  { id: "last2", from: w("e1", 2), component: scene("genieFace", "ignore", "beg") },
  { id: "wisely", from: at("e2"), component: dream("gold") },
  { id: "wisely2", from: at("e2") + 7, component: dream("castle") },
  { id: "wisely3", from: at("e2") + 14, component: scene("genieFace", "ignore", "hope") },
  // He looked me dead in the eyes. Um. DON'T. Cut the um.
  { id: "eyes", from: at("e3"), component: scene("pov", "look", null) },
  { id: "eyes2", from: w("e3", 3), component: scene("povTight", "stare", null) },
  { id: "eyes3", from: w("e3", 6), component: scene("genieEyes", "ignore", "hope") },
  { id: "um", from: at("e4"), component: scene("povTight", "um", null) },
  { id: "dont", from: at("e5"), component: scene("genieFace", "ignore", "shock", { shake: 1 }) },
  { id: "cutum", from: at("e6"), component: scene("povTight", "flatly", null) },
  { id: "frozen", from: w("e6", 2) + 5, component: scene("genieEyes", "ignore", "shock") },
  { id: "cutum2", from: endOf("e6") + 1, component: scene("wide", "back", "shock", { poof: 0 }) },
  // Zero. He didn't even notice.
  { id: "zero", from: at("e7"), component: scene("genie", "ignore", "flat", { size: [1, SMALL] }) },
  { id: "zero2", from: endOf("e7") + 1, component: scene("wide", "talk", "flat", small) },
  { id: "notice", from: at("f1"), component: scene("bakerMed", "talk", null) },
  { id: "notice2", from: w("f1", 3), component: scene("genieFace", "ignore", "flat", small) },
  { id: "notice3", from: endOf("f1") - 5, component: scene("bakerFull", "talk", "flat", small) },
  // He messed up again, and looked at me. No. Fine.
  { id: "flub3", from: at("f2"), component: scene("bakerFull", "flub", "flat", small) },
  { id: "looked", from: w("f2", 4), component: scene("pov", "hopeful", null) },
  { id: "looked2", from: w("f2", 7) + 1, component: scene("povTight", "hopeful", null) },
  { id: "no", from: at("f3"), component: scene("genieFace", "ignore", "no", small) },
  { id: "no2", from: endOf("f3"), component: scene("povTight", "stare", null) },
  { id: "fine", from: at("f4"), component: scene("bakerMed", "shrug", null) },
  // He said two words to his phone. Cleo cut. And kept going.
  { id: "phone", from: at("f5"), component: scene("bakerFull", "cmd", "flat", small) },
  { id: "phone2", from: w("f5", 3), component: scene("phone", "cmd", null) },
  { id: "phone3", from: w("f5", 6) + 2, component: scene("phoneTight", "cmd", null) },
  { id: "cmd", from: at("f6"), component: scene("bakerFace", "cmd", null) },
  { id: "cmd2", from: endOf("f6") + 1, component: scene("genieFace", "ignore", "curious", small) },
  { id: "going", from: at("f7"), component: scene("bakerMed", "talk", null) },
  { id: "going2", from: endOf("f7") - 4, component: scene("wide", "talk", "curious", small) },
  // I asked what that was. Does what you do. Talks less.
  { id: "asked", from: at("g1"), component: scene("genieFace", "ignore", "curious", small) },
  { id: "asked2", from: w("g1", 2), component: scene("genie", "ignore", "curious", small) },
  { id: "asked3", from: endOf("g1") - 10, component: scene("pov", "look", null) },
  { id: "does", from: at("g2"), component: scene("pov", "flatly", null) },
  { id: "does2", from: w("g2", 3), component: scene("povTight", "flatly", null) },
  { id: "less", from: at("g3"), component: scene("bakerFace", "ignore", null) },
  { id: "less2", from: w("g3", 1) + 6, component: scene("genieFace", "ignore", "hurt", small) },
  { id: "less3", from: endOf("g3") + 2, component: scene("wide", "talk", "flat", small) },
  // Anyway. I'm back in the lamp. Don't rub it.
  { id: "anyway", from: at("h1"), component: scene("zip", "talk", "flat", { size: [SMALL, -0.7], zip: true }) },
  { id: "back", from: at("h2"), component: inside("bed", true) },
  { id: "back2", from: w("h2", 3), component: inside("wall", true) },
  { id: "back3", from: endOf("h2") + 1, component: inside("top", true) },
  { id: "dont-rub", from: at("h3"), component: scene("lamp", "talk", null, { keepOut: true }) },
  { id: "again", from: endOf("h3") - 2, component: scene("rub", "rub", null, { keepOut: true, rub: true, lampShine: 1 }) },
];

const MARKS: Record<number, CaptionMark> = {
  [indexOfWord(narration, "f6", 0)]: { color: C.cmdCut, text: "“Cleo cut”", join: 1 },
};

/** How many wishes are left, top of the picture, from the offer to the moment there are none. */
const Wishes: React.FC = () => {
  const frame = useCurrentFrame();
  const steps = [
    { from: w("b2", 1), left: 3 },
    { from: at("c5") + GRANT1, left: 2 },
    { from: at("d2") + GRANT2, left: 1 },
    { from: at("e7"), left: 0 },
  ];
  const end = at("f3");
  if (frame < steps[0].from || frame >= end) return null;
  let i = 0;
  steps.forEach((s, n) => {
    if (frame >= s.from) i = n;
  });
  const since = frame - steps[i].from;
  const pop = interpolate(since, [0, 3, 8], [1.7, 0.92, 1], OUT);
  const color = steps[i].left === 0 ? C.cmdCut : steps[i].left === 1 ? "#ffb14a" : "#ffe600";
  return (
    <AbsoluteFill style={{ alignItems: "center", paddingTop: 150 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 26, padding: "10px 44px 10px 34px", borderRadius: 999, backgroundColor: "rgba(11,10,16,0.78)", border: `5px solid ${color}`, transform: `scale(${pop})` }}>
        <span style={{ fontFamily: "Baloo2Caption", fontWeight: 800, fontSize: 124, lineHeight: 1, color }}>{steps[i].left}</span>
        <span style={{ fontFamily: "Baloo2Caption", fontWeight: 800, fontSize: 56, lineHeight: 1, color: "#ffffff" }}>{steps[i].left === 1 ? "wish left" : "wishes left"}</span>
      </div>
    </AbsoluteFill>
  );
};

/** White over the picture for a frame or two: lightning. */
const Flash: React.FC<{ readonly from: number }> = ({ from }) => {
  const frame = useCurrentFrame();
  const o = interpolate(frame - from, [0, 1, 6], [0, 0.85, 0], OUT);
  return frame >= from && frame < from + 7 ? <AbsoluteFill style={{ backgroundColor: "#f3eeff", opacity: o }} /> : null;
};

const CUTS = ["a2", "a3", "b3", "c1", "c3", "c4", "d1", "d4", "e1", "e3", "f1", "f5", "g1", "h2"] as const;
const FLUBS: readonly (readonly [number, number])[] = [
  [w("c1", 3) + 3, 0.5],
  [w("d1", 2) + 3, 0.55],
  [at("f2") + 3, 0.5],
];

/** A genie gets out of his lamp after three thousand years, and his three wishes go on a video about bread. */
export const Genie: React.FC = () => (
  <AbsoluteFill style={{ backgroundColor: C.surface0 }}>
    <Sequence durationInFrames={SPEECH_END + 8}>
      <Stage>
        <ShotPlayer shots={SHOTS} end={SPEECH_END + 8} />
      </Stage>
      <Flash from={at("b1")} />
      <Flash from={w("b1", 5)} />
      <Flash from={at("b2")} />
      <Flash from={at("e5")} />
      <Captions narration={narration} offset={START} marks={MARKS} />
      <Wishes />
    </Sequence>
    <Sequence from={SPEECH_END} durationInFrames={END_CARD}>
      <EndCard tagline={["Say “Cleo cut”.", "No genie required."]} />
    </Sequence>
    <Audio src={staticFile("voice/Genie/narration.wav")} from={START} />
    {/* Sound effects only; music is added when the video is posted. */}
    {CUTS.map((l) => (
      <Cue key={l} name="whoosh-soft" at={at(l) - 3} volume={0.7} />
    ))}
    <Cue name="riser" at={at("b1") - 58} volume={0.5} />
    <Cue name="hit" at={at("b1")} volume={1} />
    <Cue name="hit" at={at("b2")} volume={0.8} />
    <Sfx name="whoosh" at={w("b2", 3)} volume={0.5} />
    <Sfx name="switch-off" at={w("b3", 2)} volume={0.6} />
    {FLUBS.map(([f, v]) => (
      <Sfx key={f} name="error" at={f} volume={v} />
    ))}
    <Cue name="hit" at={at("c3")} volume={0.7} />
    <Sfx name="whoosh" at={at("c4")} volume={0.45} />
    <Sfx name="pop" at={at("c5") + GRANT1} volume={0.6} />
    <Cue name="sparkle" at={at("c5") + GRANT1} volume={0.7} />
    <Sfx name="pop" at={at("d2") + GRANT2} volume={0.6} />
    <Cue name="sparkle" at={at("d2") + GRANT2} volume={0.7} />
    <Sfx name="bong" at={at("d3")} volume={0.45} />
    <Cue name="riser" at={at("e5") - 60} volume={0.55} />
    <Cue name="hit" at={at("e5")} volume={0.8} />
    <Sfx name="pop" at={endOf("e6") + 1} volume={0.6} />
    <Cue name="sparkle" at={endOf("e6") + 1} volume={0.7} />
    <Sfx name="bong" at={at("e7")} volume={0.8} />
    <Sfx name="switch-off" at={at("f3")} volume={0.6} />
    <Sfx name="pop" at={at("f6")} volume={0.6} />
    <Sfx name="question" at={at("g1") + 4} volume={0.4} />
    <Sfx name="whoosh" at={at("h1") + 4} volume={0.5} />
    <Sfx name="tick" at={w("h2", 3) + 4} volume={0.5} />
    <Sfx name="tick" at={w("a1", 1) + 8} volume={0.4} />
    <Cue name="sparkle" at={w("a3", 3) - 1} volume={0.6} />
    <Sfx name="switch-off" at={at("e7") + 2} volume={0.5} />
    <Cue name="sparkle" at={endOf("h3") - 2} volume={0.6} />
  </AbsoluteFill>
);
