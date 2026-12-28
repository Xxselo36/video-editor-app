import { useEffect, useLayoutEffect, useMemo } from "react";
import {
  BufferAttribute,
  type BufferGeometry,
  CanvasTexture,
  Color,
  CylinderGeometry,
  Euler,
  type Material,
  Matrix4,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PlaneGeometry,
  Quaternion,
  ShaderMaterial,
  SphereGeometry,
  TorusGeometry,
  Vector3,
} from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { LightPool } from "./Fx";
import { glow, NIGHT, SIGNAL } from "./palette";

/**
 * The people of the town: chunky toy figures of our own design. A big soft
 * box of a head with ears, a nose and a face made of 3D parts, a short
 * bell-shaped body, stub legs in big shoes, block arms with mitten hands.
 * A figure stands on y = 0 of its `position` and faces +Z.
 */

export type FigureLook = {
  skin: string;
  hair: string;
  hairStyle: "short" | "bob" | "bun" | "long" | "cap" | "spiky" | "bald";
  top: string;
  bottom: string;
  shoes?: string;
  /** A scarf, collar, stripe or apron (see `accentAs`); also the colour of a cap or hat band. */
  accent?: string;
  glasses?: boolean;
  beard?: boolean;
  /** 1 = adult (about 1.6 m), 0.75 = child. Small figures keep a big head. */
  height?: number;
  /** Where `accent` is worn. Default "collar". */
  accentAs?: "scarf" | "collar" | "stripe" | "apron";
  /** Shape of the clothes: "tee" has short sleeves and shorts. Default "jumper". */
  cut?: "jumper" | "tee" | "dress" | "coat";
  /** A hat over the hair: a baker's hat or a hat with a brim. */
  hat?: "toque" | "brim";
  /** Width of the body, 1 = normal. */
  build?: number;
};

/** Angles in radians, all optional, 0 = standing straight. L is the figure's own left (+X when it faces +Z). */
export type FigurePose = {
  /** Arm swings forward (+) or back (-) at the shoulder; π points straight up. */
  armL?: number;
  armR?: number;
  /** Arm lifts sideways, away from the body. */
  armLOut?: number;
  armROut?: number;
  /** Leg swings forward (+) or back (-) at the hip. */
  legL?: number;
  legR?: number;
  /** Head turns to its left (+), nods down (+), tips to its left (+). */
  headYaw?: number;
  headPitch?: number;
  headTilt?: number;
  /** Body pitches forward (+) from the hips. */
  lean?: number;
  /** Upper body turns to its left (+). */
  twist?: number;
  /** Whole figure up, in metres for an adult. */
  bob?: number;
  /** 0 none; + squashes (anticipation), - stretches. */
  squash?: number;
  /** Body tips to its left (+) from the hips. */
  sway?: number;
  /** A foot is pulled up, in metres for an adult; the walk uses it for the leg that swings. */
  footL?: number;
  footR?: number;
  /** Leg spreads sideways, away from the other one: a wide stance. */
  legLOut?: number;
  legROut?: number;
  /** Arm stretches by this share of its length (0.3 = a third longer), the way a toy's arm does to reach its own face. */
  reachL?: number;
  reachR?: number;
};

export type FigureFace = {
  /** 0 closed, 1 open, 1.3 wide. */
  eyes?: number;
  /** -1 worried, 0 neutral, 1 angry. */
  brows?: number;
  mouth?: "neutral" | "smile" | "open" | "frown" | "o";
  /** Where the eyes look, -1 to 1: X towards its left, Y up. */
  lookX?: number;
  lookY?: number;
};

type Mouth = NonNullable<FigureFace["mouth"]>;
type V3 = readonly [number, number, number];

// Proportions of an adult, in metres.
const ANKLE = 0.085;
/** Hip to ankle: the length of the pendulum a walk swings on. */
export const LEG = 0.315;
/** Height of the hip joint of a standing adult. */
export const HIP = ANKLE + LEG;
const HEEL = 0.1;
const TOE = 0.19;
const SHOULDER = { x: 0.232, y: 0.87 } as const;
const NECK = 0.965;
const ARM = 0.335;
const HEAD = { w: 0.6, h: 0.52, d: 0.53, r: 0.15, y: 0.25, top: 0.95 } as const;
const TORSO = { w: 0.44, h: 0.6, d: 0.29, y: 0.675, top: 0.84 } as const;
const EYE = { x: 0.122, y: 0.226 } as const;
const BROW_Y = EYE.y + 0.092;
const MOUTH_Y = EYE.y - 0.118;
/** +1 is the figure's left (+X when it faces +Z), -1 its right. */
const SIDES = [1, -1] as const;
const O: V3 = [0, 0, 0];

/** Share of its own colour a figure gives off, so that it stays readable in the dark. */
const SELF_LIGHT = 0.2;
/** Moonlight caught on the edges: it lifts a figure off the night behind it. */
const EDGE_LIGHT = "#7d90ff";

/**
 * Scale of body and head for a height. A head shrinks and grows less than
 * a body, so a child reads as a child and a tall figure as tall.
 */
export const proportions = (height = 1): { readonly body: number; readonly head: number } => {
  const head = Math.sqrt(height);
  const full = NECK + HEAD.h + 0.075;
  return { body: (full * height - (HEAD.h + 0.075) * head) / NECK, head };
};

const once = <T,>(make: () => T): (() => T) => {
  let value: T | undefined;
  return () => (value ??= make());
};

const smooth = (from: number, to: number, x: number): number => {
  const t = Math.min(1, Math.max(0, (x - from) / (to - from)));
  return t * t * (3 - 2 * t);
};

// --- Shapes -----------------------------------------------------------

const ball = once(() => new SphereGeometry(1, 18, 12));
const matrix = new Matrix4();
const scratch = new Vector3();

/** A box with soft edges; `top` and `bottom` scale its two ends, which tapers it. */
const rbox = (w: number, h: number, d: number, r: number, top = 1, bottom = 1, segments = 3): BufferGeometry => {
  const g = new RoundedBoxGeometry(w, h, d, segments, r);
  if (top === 1 && bottom === 1) return g;
  const pos = g.attributes.position;
  const nor = g.attributes.normal;
  const slope = (top - bottom) / h;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const s = bottom + (top - bottom) * (y / h + 0.5);
    scratch
      .set(nor.getX(i) / s, nor.getY(i) - (slope * (x * nor.getX(i) + z * nor.getZ(i))) / s, nor.getZ(i) / s)
      .normalize();
    nor.setXYZ(i, scratch.x, scratch.y, scratch.z);
    pos.setXYZ(i, x * s, y, z * s);
  }
  return g;
};

/** One painted part: a shape moved to its place, every vertex in one colour. */
const paint = (shape: BufferGeometry, color: Color, at: V3 = O, turn: V3 = O, size: V3 | number = 1): BufferGeometry => {
  const g = shape.index ? shape.toNonIndexed() : shape.clone();
  g.deleteAttribute("uv");
  const s = typeof size === "number" ? ([size, size, size] as const) : size;
  g.applyMatrix4(matrix.compose(new Vector3(...at), new Quaternion().setFromEuler(new Euler(...turn)), new Vector3(...s)));
  const colors = new Float32Array(g.attributes.position.count * 3);
  for (let i = 0; i < colors.length; i += 3) {
    colors[i] = color.r;
    colors[i + 1] = color.g;
    colors[i + 2] = color.b;
  }
  g.setAttribute("color", new BufferAttribute(colors, 3));
  return g;
};

/** Parts that move together become one mesh. */
const join = (parts: BufferGeometry[]): BufferGeometry => {
  const g = mergeGeometries(parts);
  if (!g) throw new Error("Figure: parts do not fit together");
  return g;
};

/** Turns finished parts as one, about a point: a cap worn askew. */
const askew = (parts: BufferGeometry[], turn: V3, about: V3): BufferGeometry[] => {
  const back = new Matrix4().makeTranslation(-about[0], -about[1], -about[2]);
  const spin = new Matrix4().makeRotationFromEuler(new Euler(...turn));
  const forth = new Matrix4().makeTranslation(about[0], about[1], about[2]);
  const all = forth.multiply(spin).multiply(back);
  for (const p of parts) p.applyMatrix4(all);
  return parts;
};

const mix = (a: Color, hex: string, amount: number): Color => a.clone().lerp(new Color(hex), amount);
const shade = (a: Color, k: number): Color => a.clone().multiplyScalar(k);

/** How far forward the face is at a point of the head, so that features sit on its surface. */
const faceZ = (x: number, y: number): number => {
  const dx = Math.max(Math.abs(x) - (HEAD.w / 2 - HEAD.r), 0);
  const dy = Math.max(Math.abs(y - HEAD.y) - (HEAD.h / 2 - HEAD.r), 0);
  return HEAD.d / 2 - HEAD.r + Math.sqrt(Math.max(HEAD.r * HEAD.r - dx * dx - dy * dy, 0));
};

// --- The head ----------------------------------------------------------

/** Hair in chunks: `crown` is what a hat would cover, `rest` shows under it. */
const hair = (style: FigureLook["hairStyle"], c: Color): { crown: BufferGeometry[]; rest: BufferGeometry[] } => {
  const deep = shade(c, 0.86);
  const scalp = (): BufferGeometry => paint(rbox(0.634, 0.22, 0.58, 0.11), c, [0, 0.458, -0.02], [-0.13, 0, 0]);
  const nape = (low: number): BufferGeometry =>
    paint(rbox(0.612, 0.46 - low, 0.22, 0.09), deep, [0, (0.46 + low) / 2, -0.192]);
  const tufts = (): BufferGeometry[] =>
    SIDES.map((s) => paint(ball(), deep, [s * 0.296, 0.35, 0.03], O, [0.022, 0.075, 0.06]));

  switch (style) {
    case "bald":
      return {
        crown: [],
        rest: SIDES.map((s) => paint(ball(), c, [s * 0.288, 0.3, -0.09], O, [0.05, 0.09, 0.16])),
      };
    case "short":
      return {
        crown: [
          scalp(),
          paint(rbox(0.52, 0.14, 0.15, 0.065), c, [0.03, 0.47, 0.232], [0.1, 0, -0.13]),
        ],
        rest: [nape(0.17), ...tufts()],
      };
    case "spiky":
      return {
        crown: [
          scalp(),
          ...(
            [
              [-0.19, 0.58, 0.17, 0.5, 0.35, 0.23],
              [0.01, 0.6, 0.2, 0.6, -0.05, 0.27],
              [0.2, 0.575, 0.16, 0.45, -0.4, 0.22],
              [-0.23, 0.6, -0.02, 0.05, 0.55, 0.24],
              [0.0, 0.64, 0.0, 0.1, 0.1, 0.3],
              [0.23, 0.6, -0.04, 0.0, -0.6, 0.25],
              [-0.11, 0.59, -0.2, -0.5, 0.25, 0.24],
              [0.13, 0.58, -0.21, -0.55, -0.3, 0.23],
            ] as const
          ).map(([x, y, z, rx, rz, h]) => paint(rbox(0.25, h, 0.23, 0.075, 0.32), c, [x, y, z], [rx, 0, rz])),
        ],
        rest: [nape(0.17), ...tufts()],
      };
    case "bob":
      return {
        crown: [scalp(), paint(rbox(0.52, 0.12, 0.1, 0.05), c, [0, 0.458, 0.243], [0.12, 0, 0])],
        rest: [
          nape(0.0),
          ...SIDES.map((s) => paint(rbox(0.11, 0.46, 0.44, 0.05), c, [s * 0.292, 0.215, -0.045], [0, 0, s * 0.05])),
        ],
      };
    case "bun":
      return {
        crown: [
          scalp(),
          paint(ball(), c, [0.02, 0.672, -0.1], O, [0.165, 0.15, 0.165]),
          paint(rbox(0.5, 0.14, 0.13, 0.06), c, [-0.04, 0.462, 0.236], [0.1, 0, 0.17]),
          paint(rbox(0.2, 0.11, 0.11, 0.05), c, [0.21, 0.44, 0.232], [0.1, 0, -0.55]),
        ],
        rest: [nape(0.14), ...tufts()],
      };
    case "long":
      return {
        crown: [
          scalp(),
          ...SIDES.map((s) => paint(rbox(0.3, 0.11, 0.1, 0.05), c, [s * 0.15, 0.435, 0.245], [0.1, 0, s * -0.3])),
        ],
        rest: [
          paint(rbox(0.62, 0.74, 0.16, 0.075, 1, 0.88), deep, [0, 0.09, -0.235]),
          ...SIDES.map((s) => paint(rbox(0.1, 0.52, 0.16, 0.045), c, [s * 0.292, 0.17, 0.07], [0, 0, s * 0.04])),
        ],
      };
    case "cap":
      return { crown: [], rest: [nape(0.17), ...tufts()] };
  }
};

/** A cap, a baker's hat or a hat with a brim. */
const hat = (kind: "cap" | "toque" | "brim", main: Color, band: Color): BufferGeometry[] => {
  switch (kind) {
    case "cap":
      return askew(
        [
          paint(rbox(0.646, 0.25, 0.6, 0.122), main, [0, 0.478, -0.012], [-0.1, 0, 0]),
          paint(rbox(0.46, 0.042, 0.3, 0.021), shade(main, 0.8), [0, 0.412, 0.37], [0.12, 0, 0]),
          paint(ball(), shade(main, 0.8), [0, 0.602, -0.03], O, [0.035, 0.022, 0.035]),
        ],
        [0, 0.3, 0.07],
        [0, 0.4, 0],
      );
    case "toque":
      return [
        paint(rbox(0.6, 0.13, 0.57, 0.06), main, [0, 0.5, -0.012]),
        paint(rbox(0.66, 0.32, 0.62, 0.15, 1, 0.74), main, [0.015, 0.71, -0.02], [-0.05, 0, -0.07]),
      ];
    case "brim":
      return askew(
        [
          paint(new CylinderGeometry(0.47, 0.49, 0.036, 28), main, [0, 0.445, 0]),
          paint(rbox(0.58, 0.26, 0.56, 0.1, 0.88), main, [0, 0.575, 0]),
          paint(rbox(0.594, 0.07, 0.574, 0.03), band, [0, 0.492, 0]),
        ],
        [0.1, 0, -0.04],
        [0, 0.44, 0],
      );
  }
};

/** Everything on the head that does not move within it. */
const buildHead = (look: FigureLook): BufferGeometry => {
  const skin = new Color(look.skin);
  const hairColor = new Color(look.hair);
  const top = new Color(look.top);
  const accent = look.accent ? new Color(look.accent) : top;
  const locks = hair(look.hairStyle, hairColor);
  const parts = [
    paint(rbox(HEAD.w, HEAD.h, HEAD.d, HEAD.r, HEAD.top, 1, 5), skin, [0, HEAD.y, 0]),
    ...SIDES.map((s) => paint(ball(), skin, [s * 0.298, EYE.y - 0.012, -0.02], O, [0.042, 0.066, 0.054])),
    paint(ball(), mix(skin, "#e8546a", 0.2), [0, EYE.y - 0.05, faceZ(0, EYE.y) + 0.004], O, [0.032, 0.025, 0.028]),
    ...SIDES.map((s) =>
      paint(
        ball(),
        mix(skin, "#ff4d6d", 0.34),
        [s * 0.192, EYE.y - 0.082, faceZ(0.192, EYE.y - 0.082) - 0.004],
        [0, s * 0.3, 0],
        [0.05, 0.032, 0.012],
      ),
    ),
    ...locks.rest,
  ];
  if (look.hat) {
    parts.push(...hat(look.hat, look.hat === "toque" ? accent : shade(top, 0.72), accent));
  } else if (look.hairStyle === "cap") {
    parts.push(...hat("cap", accent, accent));
  } else {
    parts.push(...locks.crown);
  }
  if (look.beard) {
    const z = faceZ(0, MOUTH_Y - 0.07);
    parts.push(
      paint(rbox(0.46, 0.22, 0.17, 0.085, 1, 0.7), hairColor, [0, MOUTH_Y - 0.135, z - 0.04]),
      paint(rbox(0.63, 0.17, 0.3, 0.08, 1, 0.8), hairColor, [0, 0.045, 0.1]),
      ...SIDES.map((s) => paint(rbox(0.036, 0.26, 0.13, 0.018, 0.8), hairColor, [s * 0.296, 0.21, 0.06])),
      ...SIDES.map((s) =>
        paint(ball(), hairColor, [s * 0.05, MOUTH_Y + 0.038, faceZ(0, MOUTH_Y) + 0.006], [0, 0, s * -0.3], [0.058, 0.024, 0.022]),
      ),
    );
  }
  if (look.glasses) {
    const frame = new Color("#241a3d");
    const z = faceZ(EYE.x, EYE.y) + 0.03;
    parts.push(
      ...SIDES.map((s) => paint(new TorusGeometry(0.07, 0.0115, 6, 22), frame, [s * EYE.x, EYE.y, z])),
      paint(rbox(0.07, 0.016, 0.016, 0.007), frame, [0, EYE.y + 0.012, z]),
      ...SIDES.map((s) => paint(rbox(0.014, 0.016, 0.3, 0.006), frame, [s * 0.304, EYE.y + 0.012, z - 0.15])),
      ...SIDES.map((s) => paint(rbox(0.13, 0.016, 0.014, 0.006), frame, [s * 0.248, EYE.y + 0.012, z - 0.012], [0, s * 0.42, 0])),
    );
  }
  return join(parts);
};

// --- The body ----------------------------------------------------------

/** Width of the body at a height, against its width at the hem. */
const girth = (y: number): number => 1 + (TORSO.top - 1) * ((y - TORSO.y) / TORSO.h + 0.5);

/** Body, hips and what is worn on them; its origin is the hip joint. */
const buildTorso = (look: FigureLook): BufferGeometry => {
  const skin = new Color(look.skin);
  const top = new Color(look.top);
  const bottom = new Color(look.bottom);
  const cut = look.cut ?? "jumper";
  const up = (y: number): number => y - HIP;
  const parts = [paint(rbox(0.2, 0.14, 0.19, 0.065), skin, [0, up(0.95), 0])];

  if (cut === "dress") {
    parts.push(
      paint(rbox(0.42, 0.5, 0.28, 0.11, 0.86), top, [0, up(0.73), 0]),
      paint(rbox(0.52, 0.42, 0.4, 0.1, 0.74, 1.1), top, [0, up(0.41), 0]),
    );
  } else if (cut === "coat") {
    parts.push(
      paint(rbox(0.46, 0.8, 0.3, 0.1, 0.8, 1.08), top, [0, up(0.575), 0]),
      paint(rbox(0.014, 0.6, 0.014, 0.006), shade(top, 0.6), [0, up(0.5), 0.156], [-0.05, 0, 0]),
      ...[0.66, 0.5].map((y) => paint(ball(), shade(top, 1.5), [0.045, up(y), 0.15], O, [0.018, 0.018, 0.012])),
    );
  } else {
    parts.push(
      paint(rbox(TORSO.w, TORSO.h, TORSO.d, 0.11, TORSO.top), top, [0, up(TORSO.y), 0]),
      paint(rbox(0.4, 0.17, 0.262, 0.07), bottom, [0, up(0.385), 0]),
    );
  }

  if (look.accent) {
    const accent = new Color(look.accent);
    const as = look.accentAs ?? "collar";
    if (as === "scarf") {
      parts.push(
        paint(rbox(0.43, 0.125, 0.37, 0.06), accent, [0, up(0.945), 0.005]),
        paint(rbox(0.12, 0.27, 0.055, 0.025), shade(accent, 0.88), [0.105, up(0.79), 0.165], [-0.06, 0, -0.14]),
      );
    } else if (as === "stripe") {
      const y = SHOULDER.y - 0.13;
      // As tall as the body and then pressed flat, so that it has the body's corners and slope.
      const band = rbox(TORSO.w * girth(y) + 0.014, 0.6, TORSO.d * girth(y) + 0.014, 0.115, girth(y + 0.0435) / girth(y), girth(y - 0.0435) / girth(y));
      parts.push(paint(band, accent, [0, up(y), 0], O, [1, 0.145, 1]));
    } else if (as === "apron") {
      parts.push(
        paint(rbox(0.33, 0.56, 0.03, 0.014, 0.66), accent, [0, up(0.57), 0.2], [-0.07, 0, 0]),
        paint(rbox(0.3, 0.05, 0.27, 0.024), accent, [0, up(0.945), 0]),
        paint(rbox(0.5, 0.05, 0.4, 0.024), shade(accent, 0.86), [0, up(0.64), 0]),
      );
    } else {
      parts.push(paint(rbox(0.34, 0.08, 0.29, 0.038), accent, [0, up(0.945), 0.004]));
    }
  }
  const g = join(parts);
  const build = look.build ?? 1;
  return build === 1 ? g : g.scale(build, 1, 0.5 + build * 0.5);
};

/** An arm hanging from its shoulder joint, with a mitten hand. */
const buildArm = (look: FigureLook): BufferGeometry => {
  const skin = new Color(look.skin);
  const top = new Color(look.top);
  const parts =
    look.cut === "tee"
      ? [
          paint(rbox(0.13, 0.18, 0.14, 0.06), top, [0, -0.062, 0]),
          paint(rbox(0.108, 0.25, 0.118, 0.05), skin, [0, -0.2, 0]),
        ]
      : [paint(rbox(0.126, 0.33, 0.136, 0.06), top, [0, -0.138, 0])];
  parts.push(
    paint(ball(), skin, [0, -ARM, 0.004], O, [0.066, 0.07, 0.072]),
    paint(ball(), skin, [0, -ARM + 0.014, 0.06], O, [0.027, 0.034, 0.03]),
  );
  if (look.accent && look.accentAs === "stripe") {
    parts.push(paint(rbox(0.138, 0.4, 0.148, 0.064), new Color(look.accent), [0, -0.13, 0], O, [1, 0.215, 1]));
  }
  return join(parts);
};

/** A leg hanging from its hip joint, down to the ankle. */
const buildLeg = (look: FigureLook): BufferGeometry => {
  const bottom = new Color(look.bottom);
  if (look.cut !== "tee") return join([paint(rbox(0.168, 0.35, 0.178, 0.06), bottom, [0, -0.145, 0])]);
  return join([
    paint(rbox(0.176, 0.2, 0.186, 0.06), bottom, [0, -0.07, 0]),
    paint(rbox(0.146, 0.24, 0.156, 0.06), new Color(look.skin), [0, -0.2, 0]),
    paint(rbox(0.156, 0.07, 0.166, 0.03), new Color("#f4efe6"), [0, -0.275, 0]),
  ]);
};

/** A shoe; its origin is the ankle, its sole lies ANKLE below. */
const buildShoe = (look: FigureLook): BufferGeometry => {
  const c = look.shoes ? new Color(look.shoes) : shade(new Color(look.bottom), 0.55);
  return join([
    paint(rbox(0.192, 0.1, 0.29, 0.046, 0.86), c, [0, 0.05 - ANKLE + 0.012, 0.045]),
    paint(rbox(0.204, 0.034, 0.302, 0.016), mix(c, "#ffffff", 0.6), [0, 0.017 - ANKLE, 0.045]),
  ]);
};

// --- The face ----------------------------------------------------------

const EYE_SHAPE = once(() =>
  join([
    paint(ball(), new Color("#150d2b"), O, O, [0.04, 0.053, 0.024]),
    paint(ball(), new Color("#6a59b8"), [0.008, -0.022, 0.017], O, [0.02, 0.016, 0.008]),
    paint(ball(), new Color("#ffffff").multiplyScalar(1.6), [-0.013, 0.021, 0.015], O, [0.0125, 0.0125, 0.006]),
  ]),
);

/** A closed eye: only the line of the lid. */
const LID_SHAPE = once(() => join([paint(rbox(0.088, 0.017, 0.02, 0.008), new Color("#150d2b"), O)]));

const buildBrow = (look: FigureLook): BufferGeometry =>
  join([paint(rbox(0.112, 0.034, 0.03, 0.015), shade(new Color(look.hair), 0.7), O)]);

/** The five mouths: bars, arcs and holes that stand out of the face. */
const buildMouths = (look: FigureLook): Record<Mouth, BufferGeometry> => {
  const line = mix(shade(new Color(look.skin), 0.2), "#5a1230", 0.4);
  const inside = new Color("#3a0f24");
  const arc = (bend: 1 | -1): BufferGeometry => {
    const r = 0.06;
    const half = 0.85;
    const centre = bend * (r - 0.012);
    const mid = -bend * (Math.PI / 2);
    return join([
      paint(new TorusGeometry(r, 0.013, 6, 14, half * 2), line, [0, centre, 0], [0, 0, mid - half]),
      ...SIDES.map((s) =>
        paint(ball(), line, [Math.cos(mid + s * half) * r, centre + Math.sin(mid + s * half) * r, 0], O, 0.013),
      ),
    ]);
  };
  return {
    neutral: join([paint(rbox(0.088, 0.026, 0.022, 0.011), line, O)]),
    smile: arc(1),
    frown: arc(-1),
    open: join([
      paint(ball(), inside, [0, -0.006, 0], O, [0.05, 0.04, 0.012]),
      paint(ball(), new Color("#e0607a"), [0, -0.024, 0.004], O, [0.03, 0.017, 0.012]),
    ]),
    o: join([paint(ball(), inside, O, O, [0.026, 0.03, 0.012])]),
  };
};

// --- A figure's parts, built once per look -----------------------------

type Kit = {
  readonly head: BufferGeometry;
  readonly torso: BufferGeometry;
  readonly arm: BufferGeometry;
  readonly leg: BufferGeometry;
  readonly shoe: BufferGeometry;
  readonly brow: BufferGeometry;
  readonly mouths: Record<Mouth, BufferGeometry>;
  readonly scale: { readonly body: number; readonly head: number };
  readonly shoulder: number;
};

const kits = new Map<string, Kit>();

const kitFor = (look: FigureLook): Kit => {
  const key = JSON.stringify(look);
  const known = kits.get(key);
  if (known) return known;
  const kit: Kit = {
    head: buildHead(look),
    torso: buildTorso(look),
    arm: buildArm(look),
    leg: buildLeg(look),
    shoe: buildShoe(look),
    brow: buildBrow(look),
    mouths: buildMouths(look),
    scale: proportions(look.height),
    shoulder: SHOULDER.x + (TORSO.w / 2) * girth(SHOULDER.y) * ((look.build ?? 1) - 1),
  };
  kits.set(key, kit);
  return kit;
};

// --- Materials ---------------------------------------------------------

type Mats = {
  /** Everything painted. */
  readonly body: Material;
  /** Spectral only: fills the depth first, so that a ghost never shows its own insides. */
  readonly depth: Material | null;
  readonly eye: Material;
  /** Brows and mouth. */
  readonly mark: Material;
  readonly screen: Material;
};

const solid = once((): Mats => {
  const edge = new Color(EDGE_LIGHT);
  const body = new MeshStandardMaterial({ vertexColors: true, roughness: 0.8 });
  body.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace(
      "#include <emissivemap_fragment>",
      `#include <emissivemap_fragment>
      float toyEdge = pow(1.0 - saturate(dot(normal, normalize(vViewPosition))), 3.0);
      totalEmissiveRadiance += diffuseColor.rgb * ${SELF_LIGHT.toFixed(3)}
        + vec3(${edge.r.toFixed(3)}, ${edge.g.toFixed(3)}, ${edge.b.toFixed(3)}) * toyEdge * (0.25 + 0.75 * saturate(normal.y + 0.4));`,
    );
  };
  return {
    body,
    depth: null,
    eye: new MeshBasicMaterial({ vertexColors: true, toneMapped: false }),
    mark: body,
    screen: new MeshBasicMaterial({ color: glow("#bcd0ff", 1.7), toneMapped: false }),
  };
});

const SPECTRAL_VERTEX = /* glsl */ `
#include <common>
#include <fog_pars_vertex>
varying vec3 vNormal;
varying vec3 vView;
varying float vTone;
void main() {
  vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
  vNormal = normalize(normalMatrix * normal);
  vView = normalize(-mvPosition.xyz);
  vTone = dot(color, vec3(0.3, 0.59, 0.11));
  gl_Position = projectionMatrix * mvPosition;
  #include <fog_vertex>
}`;

// The shell of an apparition: thin where it faces the eye, bright where it
// turns away, so the outline and every part's edge glow. What was light on
// the figure (a face, a white apron) stays denser than what was dark.
const SPECTRAL_FRAGMENT = /* glsl */ `
uniform vec3 uColor;
uniform float uOpacity;
uniform float uPower;
uniform float uDepthOnly;
varying vec3 vNormal;
varying vec3 vView;
varying float vTone;
#include <common>
#include <fog_pars_fragment>
void main() {
  if (uDepthOnly > 0.5) {
    // While it fades, it lets what stands behind it through, grain by grain.
    if (fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) >= uOpacity) discard;
    gl_FragColor = vec4(0.0);
    return;
  }
  float edge = pow(1.0 - saturate(dot(normalize(vNormal), normalize(vView))), 2.0);
  float tone = smoothstep(0.0, 0.55, vTone);
  float alpha = (0.1 + 0.2 * tone + 0.9 * edge) * uOpacity;
  #ifdef USE_FOG
    #ifdef FOG_EXP2
      alpha *= exp(-fogDensity * fogDensity * vFogDepth * vFogDepth);
    #else
      alpha *= 1.0 - smoothstep(fogNear, fogFar, vFogDepth);
    #endif
  #endif
  gl_FragColor = vec4(uColor * uPower * (0.55 + 0.4 * tone + 2.2 * edge), saturate(alpha));
  #include <colorspace_fragment>
}`;

type Spectre = { readonly mats: Mats; readonly set: (opacity: number, power: number) => void; readonly dispose: () => void };

const spectre = (hex: string): Spectre => {
  // Every colour glows alike: a white ghost is turned down, a blue one up.
  const tint = new Color(hex);
  const luma = 0.3 * tint.r + 0.59 * tint.g + 0.11 * tint.b;
  const color = tint.clone().multiplyScalar(Math.min(1.5, Math.max(0.72, 0.3 / Math.max(luma, 0.01))));
  const body = new ShaderMaterial({
    vertexShader: SPECTRAL_VERTEX,
    fragmentShader: SPECTRAL_FRAGMENT,
    uniforms: {
      uColor: { value: color },
      uOpacity: { value: 1 },
      uPower: { value: 1 },
      uDepthOnly: { value: 0 },
      fogColor: { value: new Color() },
      fogDensity: { value: 0 },
      fogNear: { value: 0 },
      fogFar: { value: 0 },
    },
    vertexColors: true,
    transparent: true,
    depthWrite: false,
    fog: true,
  });
  const depth = body.clone();
  depth.uniforms.uDepthOnly.value = 1;
  depth.colorWrite = false;
  depth.depthWrite = true;
  const hot = mix(tint, "#ffffff", 0.3);
  const mark = new MeshBasicMaterial({ transparent: true, depthWrite: false, toneMapped: false });
  return {
    mats: { body, depth, eye: mark, mark, screen: mark },
    set: (opacity, power) => {
      body.uniforms.uOpacity.value = opacity;
      body.uniforms.uPower.value = power;
      depth.uniforms.uOpacity.value = opacity;
      mark.color.copy(hot).multiplyScalar(1.6 * power);
      mark.opacity = opacity;
    },
    dispose: () => {
      body.dispose();
      depth.dispose();
      mark.dispose();
    },
  };
};

const useMats = (spectral: { readonly color: string; readonly opacity?: number; readonly power?: number } | undefined): Mats => {
  const color = spectral?.color;
  const opacity = spectral?.opacity ?? 1;
  const power = spectral?.power ?? 1;
  const ghost = useMemo(() => (color ? spectre(color) : null), [color]);
  useLayoutEffect(() => ghost?.set(opacity, power), [ghost, opacity, power]);
  useEffect(() => () => ghost?.dispose(), [ghost]);
  return ghost ? ghost.mats : solid();
};

// --- Pieces of the scene graph -----------------------------------------

/** One painted part; an apparition draws it twice, depth first. */
const Part: React.FC<{ readonly geometry: BufferGeometry; readonly mats: Mats }> = ({ geometry, mats }) =>
  mats.depth ? (
    <>
      <mesh geometry={geometry} material={mats.depth} renderOrder={10} />
      <mesh geometry={geometry} material={mats.body} renderOrder={11} />
    </>
  ) : (
    <mesh geometry={geometry} material={mats.body} />
  );

/** Eyes, brows and mouth: the parts of the head that move. */
const Face: React.FC<{ readonly kit: Kit; readonly mats: Mats; readonly face: FigureFace }> = ({ kit, mats, face }) => {
  const open = face.eyes ?? 1;
  const mood = face.brows ?? 0;
  const wide = Math.max(0, open - 1);
  const dx = (face.lookX ?? 0) * 0.026;
  const dy = (face.lookY ?? 0) * 0.02;
  const z = faceZ(EYE.x, EYE.y);

  return (
    <>
      {SIDES.map((side) => (
        <group key={side}>
          <mesh
            geometry={open < 0.2 ? LID_SHAPE() : EYE_SHAPE()}
            material={mats.eye}
            position={[side * EYE.x + dx, EYE.y + dy - (open < 0.2 ? 0.012 : 0), z - 0.006]}
            scale={[1 + wide * 0.4, open < 0.2 ? 1 : open, 1]}
            renderOrder={12}
          />
          <mesh
            geometry={kit.brow}
            material={mats.mark}
            position={[side * (EYE.x + 0.004), BROW_Y + wide * 0.07 - mood * 0.012 + dy * 0.3, z + 0.004]}
            rotation={[0, 0, side * mood * 0.42]}
            renderOrder={12}
          />
        </group>
      ))}
      <mesh
        geometry={kit.mouths[face.mouth ?? "neutral"]}
        material={mats.mark}
        position={[dx * 0.2, MOUTH_Y, faceZ(0, MOUTH_Y) + 0.002]}
        renderOrder={12}
      />
    </>
  );
};

const PHONE_SHAPE = once(() =>
  join([
    paint(rbox(0.105, 0.016, 0.2, 0.008), new Color(SIGNAL.brand)),
    paint(ball(), new Color("#150d2b"), [0.026, -0.009, 0.066], O, [0.015, 0.005, 0.015]),
  ]),
);
const SCREEN_SHAPE = once(() => new PlaneGeometry(0.088, 0.18).rotateX(-Math.PI / 2));

/** A phone in a hand: it stands up when the arm points forward, screen towards the face. */
const HeldPhone: React.FC<{ readonly mats: Mats; readonly reach: number }> = ({ mats, reach }) => (
  <group position={[0, -ARM * (1 + reach) - 0.06, 0.085]} rotation={[0.5, 0, 0]} scale={1.3}>
    <Part geometry={PHONE_SHAPE()} mats={mats} />
    <mesh geometry={SCREEN_SHAPE()} material={mats.screen} position={[0, 0.0085, 0]} renderOrder={12} />
  </group>
);

const shadowMaterial = once(() => {
  const size = 64;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("no 2d context");
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  g.addColorStop(0, "rgba(255,255,255,1)");
  g.addColorStop(0.45, "rgba(255,255,255,0.7)");
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  return new MeshBasicMaterial({
    map: new CanvasTexture(canvas),
    color: NIGHT.skyTop,
    transparent: true,
    opacity: 0.78,
    depthWrite: false,
    toneMapped: false,
  });
});
const SHADOW_SHAPE = once(() => new PlaneGeometry(1, 1).rotateX(-Math.PI / 2));

/**
 * How far a shoe turns against its leg. A shoe stays flat on the ground and
 * follows the leg only as far as there is room under it: the heel lifts
 * before the toe leaves, the toe points up before the heel lands.
 */
const ankle = (angle: number, room: number): number => {
  const clear = Math.max(0, room + LEG * (1 - Math.cos(angle)));
  const follow = Math.min(Math.abs(angle), Math.asin(Math.min(1, clear / (angle > 0 ? HEEL : TOE))));
  const stiff = smooth(0.7, 1.1, Math.abs(angle));
  return Math.sign(angle) * (Math.abs(angle) - follow) * (1 - stiff);
};

// --- The figure --------------------------------------------------------

export const Figure: React.FC<{
  /** Who it is: colours, hair, clothes, height. */
  readonly look: FigureLook;
  /** Where its feet stand. */
  readonly position?: readonly [number, number, number];
  /** 0 faces +Z, the usual camera side; positive turns it towards +X. */
  readonly rotationY?: number;
  readonly pose?: FigurePose;
  readonly face?: FigureFace;
  /** Render as a glowing translucent apparition in one colour (a ghost, an echo). */
  readonly spectral?: { readonly color: string; readonly opacity?: number; readonly power?: number };
  /** Something in the right hand. */
  readonly holding?: "phone" | null;
}> = ({ look, position = O, rotationY = 0, pose = {}, face = {}, spectral, holding = null }) => {
  const kit = kitFor(look);
  const mats = useMats(spectral);
  const bob = pose.bob ?? 0;
  const tall = 1 - (pose.squash ?? 0);
  const wide = 1 / Math.sqrt(tall);
  const ground = Math.max(0, 1 - Math.max(0, bob) * 2.5);

  return (
    <group position={[position[0], position[1], position[2]]} rotation={[0, rotationY, 0]} scale={kit.scale.body}>
      {spectral ? (
        <LightPool
          position={[0, 0.03, 0]}
          radius={1.25}
          color={spectral.color}
          power={0.85 * (spectral.opacity ?? 1) * (spectral.power ?? 1)}
        />
      ) : (
        <mesh
          geometry={SHADOW_SHAPE()}
          material={shadowMaterial()}
          position={[0, 0.012, 0.02]}
          scale={[0.95 * ground, 1, 0.8 * ground]}
          renderOrder={1}
        />
      )}
      <group position={[0, bob, 0]} scale={[wide, tall, wide]}>
        {SIDES.map((side) => {
          const angle = (side === 1 ? pose.legL : pose.legR) ?? 0;
          const lift = (side === 1 ? pose.footL : pose.footR) ?? 0;
          const out = side * ((side === 1 ? pose.legLOut : pose.legROut) ?? 0);
          return (
            <group key={side} position={[side * 0.105, HIP + lift, 0]} rotation={[-angle, 0, out]}>
              <Part geometry={kit.leg} mats={mats} />
              <group position={[0, -LEG, 0]} rotation={[ankle(angle, bob + lift), 0, -out, "ZXY"]}>
                <Part geometry={kit.shoe} mats={mats} />
              </group>
            </group>
          );
        })}
        <group position={[0, HIP, 0]} rotation={[pose.lean ?? 0, pose.twist ?? 0, -(pose.sway ?? 0), "XZY"]}>
          <Part geometry={kit.torso} mats={mats} />
          {SIDES.map((side) => {
            const reach = (side === 1 ? pose.reachL : pose.reachR) ?? 0;
            return (
              <group
                key={side}
                position={[side * kit.shoulder, SHOULDER.y - HIP, 0]}
                rotation={[
                  -((side === 1 ? pose.armL : pose.armR) ?? 0),
                  0,
                  side * ((side === 1 ? pose.armLOut : pose.armROut) ?? 0),
                ]}
              >
                <group scale={[1, 1 + reach, 1]}>
                  <Part geometry={kit.arm} mats={mats} />
                </group>
                {side === -1 && holding === "phone" ? <HeldPhone mats={mats} reach={reach} /> : null}
              </group>
            );
          })}
          <group
            position={[0, NECK - HIP, 0]}
            rotation={[pose.headPitch ?? 0, pose.headYaw ?? 0, -(pose.headTilt ?? 0), "YXZ"]}
            scale={kit.scale.head / kit.scale.body}
          >
            <Part geometry={kit.head} mats={mats} />
            <Face kit={kit} mats={mats} face={face} />
          </group>
        </group>
      </group>
    </group>
  );
};

const CREAM = "#f6efe2";

/** The townspeople. Each has its own outline, main colour and height. */
export const LOOKS: Record<"girl" | "boy" | "woman" | "man" | "elder" | "kid" | "baker" | "stranger", FigureLook> = {
  girl: {
    skin: "#f1b792",
    hair: "#b4472b",
    hairStyle: "bun",
    top: "#f4c247",
    bottom: "#3d4aa6",
    shoes: CREAM,
    accent: "#ef6f9a",
    height: 0.95,
  },
  boy: {
    skin: "#96603f",
    hair: "#1d1535",
    hairStyle: "spiky",
    top: "#27a79b",
    bottom: "#2b2f73",
    shoes: "#f0623d",
    accent: CREAM,
    accentAs: "stripe",
  },
  woman: {
    skin: "#75492f",
    hair: "#2a1838",
    hairStyle: "bob",
    top: "#de4a80",
    bottom: "#3a2866",
    shoes: "#2a1838",
    accent: "#f2a93b",
    accentAs: "scarf",
    cut: "dress",
    height: 1.02,
  },
  man: {
    skin: "#e3a67c",
    hair: "#5b3620",
    hairStyle: "short",
    top: "#3f74d1",
    bottom: "#5a3d55",
    shoes: "#33203a",
    accent: CREAM,
    beard: true,
    height: 1.08,
    build: 1.12,
  },
  elder: {
    skin: "#f0c6a6",
    hair: "#f3effb",
    hairStyle: "bald",
    top: "#93405a",
    bottom: "#4d4a86",
    shoes: "#3a2a4a",
    accent: "#ead9a4",
    glasses: true,
    beard: true,
    height: 0.92,
  },
  kid: {
    skin: "#c98b60",
    hair: "#3b2315",
    hairStyle: "cap",
    top: CREAM,
    bottom: "#4072d6",
    shoes: "#ffd23f",
    accent: "#ea5338",
    accentAs: "stripe",
    cut: "tee",
    height: 0.75,
  },
  baker: {
    skin: "#f3bd9d",
    hair: "#c56a2a",
    hairStyle: "short",
    top: "#5e93dd",
    bottom: "#3b3478",
    shoes: "#6a3b2a",
    accent: "#fff4e0",
    accentAs: "apron",
    hat: "toque",
    height: 0.97,
    build: 1.24,
  },
  stranger: {
    skin: "#d9c5d2",
    hair: "#17102c",
    hairStyle: "long",
    top: "#3a2c7a",
    bottom: "#1f1840",
    shoes: "#140f28",
    accent: "#b49cff",
    accentAs: "scarf",
    cut: "coat",
    hat: "brim",
    height: 1.13,
    build: 0.94,
  },
};
