import { random } from "remotion";
import { VIDEO } from "../theme";
import { type FigureFace, type FigurePose, HIP, LEG, proportions } from "./Figure";

/**
 * Poses and motion for `Figure`. Everything here is a pure function of the
 * frame (or of a phase), so a shot can ask for any frame in any order.
 */

const TAU = Math.PI * 2;
type Seed = string | number;

const ZERO: Required<FigurePose> = {
  armL: 0,
  armR: 0,
  armLOut: 0,
  armROut: 0,
  legL: 0,
  legR: 0,
  headYaw: 0,
  headPitch: 0,
  headTilt: 0,
  lean: 0,
  twist: 0,
  bob: 0,
  squash: 0,
  sway: 0,
  footL: 0,
  footR: 0,
  legLOut: 0,
  legROut: 0,
  reachL: 0,
  reachR: 0,
};
const KEYS = Object.keys(ZERO) as (keyof FigurePose)[];

/** A pose between two poses: `t` 0 gives `a`, 1 gives `b`; it may overshoot. */
export const blend = (a: FigurePose, b: FigurePose, t: number): FigurePose => {
  const out: FigurePose = {};
  for (const k of KEYS) {
    const from = a[k] ?? 0;
    out[k] = from + ((b[k] ?? 0) - from) * t;
  }
  return out;
};

/** One pose laid over another, for example breathing over a held pose. */
export const add = (a: FigurePose, b: FigurePose, amount = 1): FigurePose => {
  const out: FigurePose = {};
  for (const k of KEYS) {
    out[k] = (a[k] ?? 0) + (b[k] ?? 0) * amount;
  }
  return out;
};

// --- Walking -------------------------------------------------------------

/** Half the angle between the legs when a foot lands, at energy 1. */
const STEP = 0.5;

const stepAngle = (energy: number): number => STEP * Math.min(2, Math.max(0.2, energy));

/**
 * Metres a figure travels in one full stride (2π of phase). Move a walking
 * figure by exactly this much per stride and its feet do not slide:
 * `phase = (distance / strideLength(energy, look.height)) * 2π`.
 */
export const strideLength = (energy = 1, height = 1): number =>
  4 * LEG * Math.sin(stepAngle(energy)) * proportions(height).body;

/** One leg of the walk; `q` is its own phase, 0 when its foot lands. */
const stride = (q: number, a: number, energy: number): { angle: number; lift: number; planted: boolean } => {
  const heel = 0.016;
  if (q < Math.PI) {
    // Standing leg: the foot stays where it landed while the body travels over it.
    const u = q / Math.PI;
    return { angle: Math.asin(Math.sin(a) * (1 - 2 * u)), lift: heel * Math.max(0, 1 - u / 0.12) ** 2, planted: true };
  }
  // Swinging leg: peels off the ground, passes low and reaches forward, heel first.
  const u = (q - Math.PI) / Math.PI;
  const reach = u * u * (3 - 2 * u);
  return {
    angle: a * (2 * reach - 1) + 0.12 * a * Math.sin(Math.PI * u) ** 2,
    lift: (0.045 + 0.035 * energy) * Math.sin(Math.PI * Math.min(1, u * 1.08)) ** 1.3 + heel * u ** 4,
    planted: false,
  };
};

/**
 * A walk with weight. `phase` runs 2π per full stride (two steps); the left
 * foot lands at 0, the right at π. `energy` 0.6 is a stroll, 1 a walk,
 * 1.6 a hurry. The body rides over the standing leg, drops into each step
 * and gives a little as the foot lands.
 */
export const walk = (phase: number, energy = 1): FigurePose => {
  const a = stepAngle(energy);
  const p = ((phase % TAU) + TAU) % TAU;
  const left = stride(p, a, energy);
  const right = stride((p + Math.PI) % TAU, a, energy);
  const standing = left.planted ? left : right;
  const u = (p % Math.PI) / Math.PI;
  const thud = (u / 0.1) * Math.exp(1 - u / 0.1);
  const arms = Math.cos(p - 0.35);

  return {
    legL: left.angle,
    legR: right.angle,
    footL: left.lift,
    footR: right.lift,
    bob: LEG * (Math.cos(standing.angle) - 1),
    squash: energy * (0.045 * thud - 0.014 * Math.sin(u * Math.PI)),
    lean: 0.04 + 0.05 * energy,
    sway: 0.05 * energy * Math.sin(p),
    twist: 0.15 * energy * Math.cos(p - 0.2),
    armL: -0.52 * energy * arms,
    armR: 0.52 * energy * arms,
    armLOut: 0.1 + 0.03 * arms,
    armROut: 0.1 - 0.03 * arms,
    headYaw: -0.11 * energy * Math.cos(p - 0.5),
    headPitch: 0.02 + 0.05 * energy * thud,
    headTilt: -0.025 * energy * Math.sin(p - 0.4),
  };
};

// --- Standing and talking ------------------------------------------------

/** Breathing and a tiny sway; `seed` gives every figure its own clock. */
export const idle = (frame: number, seed: Seed = 0): FigurePose => {
  const t = frame / VIDEO.fps + random(`idle-${seed}`) * 40;
  const breath = Math.sin((t * TAU) / 3.4);
  return {
    squash: -0.009 * breath,
    armLOut: 0.075 + 0.018 * breath,
    armROut: 0.075 + 0.018 * breath,
    armL: 0.03 * Math.sin((t * TAU) / 5.1 + 1),
    armR: 0.03 * Math.sin((t * TAU) / 4.7),
    sway: 0.018 * Math.sin((t * TAU) / 6.3 + 2),
    twist: 0.03 * Math.sin((t * TAU) / 8.9),
    headYaw: 0.05 * Math.sin((t * TAU) / 7.3 + 0.5),
    headTilt: 0.025 * Math.sin((t * TAU) / 5.9 + 1.4),
    headPitch: 0.012 * breath,
  };
};

/** Ease with a little overshoot: a gesture arrives and settles. */
const settle = (t: number): number => {
  const u = Math.min(1, Math.max(0, t)) - 1;
  return 1 + 2.7 * u * u * u + 1.7 * u * u;
};

/** A value between -1 and 1 that jumps to a new place every `period` frames and settles there. */
const beat = (frame: number, period: number, seed: string, shift = 0): number => {
  const f = frame + shift + period * 256;
  const k = Math.floor(f / period);
  const from = random(`${seed}-${k - 1}`) * 2 - 1;
  const to = random(`${seed}-${k}`) * 2 - 1;
  return from + (to - from) * settle((f - k * period) / (period * 0.5));
};

/**
 * Someone talking to a camera: each hand makes its own points, the head
 * nods and tilts along, the whole body bounces a little with the words.
 */
export const talk = (frame: number, seed: Seed = 0): FigurePose => {
  const s = `talk-${seed}`;
  const words = Math.sin((frame / VIDEO.fps) * TAU * 2.4);
  const head = beat(frame, 29, `${s}-h`, 4);
  return {
    armL: 0.62 + 0.5 * beat(frame, 17, `${s}-l`),
    armLOut: 0.3 + 0.24 * beat(frame, 17, `${s}-lo`),
    armR: 0.62 + 0.5 * beat(frame, 23, `${s}-r`, 9),
    armROut: 0.3 + 0.24 * beat(frame, 23, `${s}-ro`, 9),
    headYaw: 0.13 * head,
    headTilt: 0.09 * beat(frame, 29, `${s}-t`, 4),
    headPitch: 0.03 + 0.035 * words,
    twist: 0.09 * head,
    sway: 0.03 * beat(frame, 41, `${s}-s`),
    lean: 0.04 + 0.03 * beat(frame, 37, `${s}-n`),
    squash: 0.012 * words,
  };
};

const BLINK = [0.5, 0.06, 0, 0.12, 0.55, 0.88] as const;

/** Eye openness with a blink every few seconds, now and then a double one. */
export const blink = (frame: number, seed: Seed = 0): number => {
  const span = 100;
  const f = Math.floor(frame) + Math.floor(random(`blink-${seed}`) * span) + span;
  const k = Math.floor(f / span);
  const at = k * span + 6 + Math.floor(random(`blink-${seed}-${k}`) * (span - 26));
  const twice = random(`blink-twice-${seed}-${k}`) < 0.22;
  const lid = (d: number): number => (d >= 0 && d < BLINK.length ? BLINK[d] : 1);
  return Math.min(lid(f - at), twice ? lid(f - at - 9) : 1);
};

/** A mouth that flaps with speech, for a figure that talks without lip-sync. */
export const speak = (frame: number, seed: Seed = 0): NonNullable<FigureFace["mouth"]> => {
  const k = Math.floor(frame / 3);
  const r = random(`speak-${seed}-${k}`);
  return r < 0.42 ? "open" : r < 0.62 ? "o" : r < 0.86 ? "smile" : "neutral";
};

// --- Held poses ----------------------------------------------------------

export const POSES = {
  stand: { armLOut: 0.08, armROut: 0.08 },
  /** Filming oneself: the right arm holds the phone out at arm's length, the head turns to it. */
  holdPhone: { armR: 1.78, armROut: 0.38, reachR: 0.28, armL: 0.1, armLOut: 0.1, headYaw: -0.26, headTilt: 0.07, headPitch: -0.06, twist: -0.14 },
  wave: { armR: 2.85, armROut: 0.72, reachR: 0.22, armL: -0.08, armLOut: 0.14, headTilt: -0.12, sway: -0.06, squash: -0.02 },
  /** Head and shoulders drop. */
  slump: { headPitch: 0.4, lean: 0.2, armL: 0.2, armR: 0.2, armLOut: 0.02, armROut: 0.02, squash: 0.07 },
  /** Hands fly up, the body jerks back on a wide stance. */
  startle: {
    armL: 0.35,
    armR: 0.5,
    armLOut: 2.3,
    armROut: 2.1,
    reachL: 0.15,
    reachR: 0.15,
    legLOut: 0.24,
    legROut: 0.2,
    legL: 0.12,
    legR: -0.08,
    lean: -0.2,
    headPitch: -0.14,
    bob: 0.05,
    squash: -0.09,
  },
  /** Points where it faces; turn the figure to aim. */
  point: {
    armR: 1.52,
    armROut: 0.04,
    reachR: 0.3,
    armL: -0.25,
    armLOut: 0.2,
    lean: 0.12,
    twist: 0.32,
    headYaw: -0.24,
    headPitch: -0.05,
    legL: -0.14,
    legR: 0.16,
    legLOut: 0.06,
    legROut: 0.06,
  },
  /** The right hand lands on the face, the head sinks into it. */
  facepalm: { armR: 2.05, armROut: -0.53, reachR: 0.36, armL: 0.05, armLOut: 0.05, headPitch: 0.35, headTilt: -0.05, lean: 0.12, squash: 0.04 },
  cheer: {
    armL: 2.95,
    armR: 2.85,
    armLOut: 0.72,
    armROut: 0.66,
    reachL: 0.3,
    reachR: 0.3,
    legLOut: 0.14,
    legROut: 0.14,
    headPitch: -0.25,
    lean: -0.07,
    bob: 0.1,
    squash: -0.08,
  },
  /** Leaning to its left to look round a corner; stand it behind the corner. */
  peek: { sway: 0.34, headTilt: -0.12, headYaw: -0.1, twist: 0.12, armL: 0.9, armLOut: 0.4, armR: -0.2, armROut: 0.1, lean: 0.08 },
  /** Sitting, legs out like a doll. Its seat is at the height of `position`: on the ground, or on a bench. */
  sit: { legL: 1.5, legR: 1.44, bob: -(HIP - 0.09), lean: -0.06, armL: 0.55, armR: 0.5, armLOut: 0.1, armROut: 0.1 },
} satisfies Record<string, FigurePose>;

export const FACES = {
  calm: {},
  happy: { mouth: "smile", brows: -0.15 },
  talking: { mouth: "open", brows: -0.1 },
  worried: { mouth: "frown", brows: -1, eyes: 1.1 },
  sad: { mouth: "frown", brows: -0.8, eyes: 0.75, lookY: -0.6 },
  angry: { mouth: "frown", brows: 1, eyes: 0.85 },
  shocked: { mouth: "o", brows: -0.5, eyes: 1.3 },
  wince: { mouth: "frown", brows: -0.6, eyes: 0 },
  asleep: { mouth: "neutral", eyes: 0 },
} satisfies Record<string, FigureFace>;
