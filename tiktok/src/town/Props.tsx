import { useLayoutEffect, useMemo, useRef } from "react";
import { random, useCurrentFrame, useVideoConfig } from "remotion";
import {
  AdditiveBlending,
  type BufferGeometry,
  CanvasTexture,
  CircleGeometry,
  Color,
  CylinderGeometry,
  DoubleSide,
  ExtrudeGeometry,
  type InstancedMesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  Object3D,
  Quaternion,
  RingGeometry,
  Shape,
  ShapeGeometry,
  SphereGeometry,
  SpotLight,
  SRGBColorSpace,
  TorusGeometry,
  Vector3,
} from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { Vec3 } from "./CameraRig";
import { LightPool } from "./Fx";
import { glow, NIGHT, SIGNAL } from "./palette";

/**
 * Colours of things indoors: painted wood and soft fabric. Warm under a
 * lamp, violet in the dark, never grey.
 */
export const INDOOR = {
  wall: "#8f6790",
  wallCut: "#2c1f4a",
  floor: "#7d5263",
  ceiling: "#9c80b4",
  trim: "#d8c9f2",
  wood: "#8a5a66",
  woodDark: "#5a3a52",
  woodLight: "#b9848a",
  linen: "#efe6ff",
  metal: "#2a2550",
  joint: "#6f60b8",
  rubber: "#17142e",
  glass: "#0c0a1a",
  keys: "#3a3166",
  laptop: "#c9bdf2",
  pot: "#c97a6a",
  screen: "#cfd0ff",
  ringWhite: "#f3eeff",
  fabric: ["#c4558d", "#7c5ad6", "#e0a04a", "#4f8fd0"],
  books: ["#7c5ad6", "#c4558d", "#e0a04a", "#efe2c8", "#4f6fd0", "#3f9a94", "#a78bfa"],
} as const;

const ORIGIN: Vec3 = [0, 0, 0];
const xyz = (p: Vec3): [number, number, number] => [p[0], p[1], p[2]];
const pick = <T,>(list: readonly T[], seed: string): T => list[Math.floor(random(seed) * list.length) % list.length];
/** The same colour, darker (k below 1) or lighter. */
export const shade = (hex: string, k: number): string => `#${new Color(hex).multiplyScalar(k).getHexString()}`;

// Geometry and paint are made once and shared by every prop that asks for
// the same thing; meshes that use them carry dispose={null}.
const shapes = new Map<string, BufferGeometry>();
const shape = (key: string, make: () => BufferGeometry): BufferGeometry => {
  let g = shapes.get(key);
  if (!g) {
    g = make();
    shapes.set(key, g);
  }
  return g;
};

/** A box with soft edges. */
export const roundedBox = (w: number, h: number, d: number, r = 0.02): BufferGeometry =>
  shape(`box ${w} ${h} ${d} ${r}`, () => new RoundedBoxGeometry(w, h, d, 2, r));

const roundedRect = (w: number, h: number, r: number): Shape => {
  const k = Math.min(r, w / 2, h / 2);
  const x = -w / 2;
  const y = -h / 2;
  const s = new Shape();
  s.moveTo(x + k, y);
  s.lineTo(x + w - k, y);
  s.absarc(x + w - k, y + k, k, -Math.PI / 2, 0, false);
  s.lineTo(x + w, y + h - k);
  s.absarc(x + w - k, y + h - k, k, 0, Math.PI / 2, false);
  s.lineTo(x + k, y + h);
  s.absarc(x + k, y + h - k, k, Math.PI / 2, Math.PI, false);
  s.lineTo(x, y + k);
  s.absarc(x + k, y + k, k, Math.PI, Math.PI * 1.5, false);
  return s;
};

/** A flat piece with round corners (a phone, a lid), `t` thick along Z. */
export const slab = (w: number, h: number, t: number, r: number): BufferGeometry =>
  shape(`slab ${w} ${h} ${t} ${r}`, () => {
    const bevel = Math.min(0.006, t / 3);
    const depth = t - bevel * 2;
    const g = new ExtrudeGeometry(roundedRect(w - bevel * 2, h - bevel * 2, r - bevel), {
      depth,
      bevelEnabled: true,
      bevelThickness: bevel,
      bevelSize: bevel,
      bevelSegments: 2,
      curveSegments: 8,
    });
    g.translate(0, 0, -depth / 2);
    return g;
  });

/** A one-sided sheet with round corners facing +Z; a texture fills it once. */
export const plate = (w: number, h: number, r: number): BufferGeometry =>
  shape(`plate ${w} ${h} ${r}`, () => {
    const g = new ShapeGeometry(roundedRect(w, h, r), 8);
    const uv = g.attributes.uv;
    for (let i = 0; i < uv.count; i++) {
      uv.setXY(i, uv.getX(i) / w + 0.5, uv.getY(i) / h + 0.5);
    }
    return g;
  });

const cylinder = (top: number, open = false): BufferGeometry =>
  shape(`cylinder ${top} ${open}`, () => new CylinderGeometry(top, 1, 1, 20, 1, open));
const sphere = (): BufferGeometry => shape("sphere", () => new SphereGeometry(1, 16, 12));
const disc = (): BufferGeometry => shape("disc", () => new CircleGeometry(1, 28));
const torus = (r: number, tube: number): BufferGeometry =>
  shape(`torus ${r} ${tube}`, () => new TorusGeometry(r, tube, 12, 64));
const UNIT_BOX = roundedBox(1, 1, 1, 0.08);

const paints = new Map<string, MeshStandardMaterial>();
/** Matte paint; one material per colour, shared. */
export const paint = (color: string, roughness = 0.82): MeshStandardMaterial => {
  const key = `${color} ${roughness}`;
  let m = paints.get(key);
  if (!m) {
    m = new MeshStandardMaterial({ color, roughness });
    paints.set(key, m);
  }
  return m;
};

const lights = new Map<string, MeshBasicMaterial>();
/** A colour that shines by itself (see `glow()`); for parts whose glow never changes. */
export const lit = (color: string, power: number): MeshBasicMaterial => {
  const key = `${color} ${power}`;
  let m = lights.get(key);
  if (!m) {
    m = new MeshBasicMaterial({ color: glow(color, power), toneMapped: false });
    lights.set(key, m);
  }
  return m;
};

const pictures = new Map<string, CanvasTexture>();
/** A picture drawn in code, made once per key. */
export const drawn = (
  key: string,
  width: number,
  height: number,
  draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void,
): CanvasTexture => {
  let t = pictures.get(key);
  if (!t) {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("no 2d context");
    draw(ctx, width, height);
    t = new CanvasTexture(canvas);
    t.colorSpace = SRGBColorSpace;
    t.anisotropy = 4;
    pictures.set(key, t);
  }
  return t;
};

const screens = new Map<CanvasTexture, MeshBasicMaterial>();
/** A picture that shines, as on a screen. */
const shown = (picture: CanvasTexture, power: number): MeshBasicMaterial => {
  let m = screens.get(picture);
  if (!m) {
    m = new MeshBasicMaterial({ map: picture, color: glow("#ffffff", power), toneMapped: false });
    screens.set(picture, m);
  }
  return m;
};

const prints = new Map<CanvasTexture, MeshStandardMaterial>();
/** A picture on paper, lit by the room. */
const printed = (picture: CanvasTexture): MeshStandardMaterial => {
  let m = prints.get(picture);
  if (!m) {
    m = new MeshStandardMaterial({ map: picture, roughness: 0.85 });
    prints.set(picture, m);
  }
  return m;
};

const fade = (stops: readonly (readonly [number, number])[]) => (ctx: CanvasRenderingContext2D, w: number, h: number) => {
  const g = ctx.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, w / 2);
  for (const [at, alpha] of stops) g.addColorStop(at, `rgba(255,255,255,${alpha})`);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, w, h);
};
const hazeTexture = (): CanvasTexture =>
  drawn("haze", 128, 128, fade([[0, 1], [0.2, 0.5], [0.5, 0.14], [1, 0]]));
/** Brightest on a circle at 0.48 of the half width: the haze of a ring of light. */
const ringHazeTexture = (): CanvasTexture =>
  drawn("ring-haze", 256, 256, fade([[0, 0.06], [0.3, 0.16], [0.43, 0.8], [0.48, 1], [0.54, 0.7], [0.7, 0.16], [1, 0]]));

/** A matte block with soft edges, the brick most props are built from. */
export const Block: React.FC<{
  readonly size: Vec3;
  readonly position?: Vec3;
  readonly rotation?: Vec3;
  readonly color: string;
  /** Radius of the edges in metres. */
  readonly radius?: number;
  readonly roughness?: number;
}> = ({ size, position = ORIGIN, rotation = ORIGIN, color, radius = 0.02, roughness }) => (
  <mesh
    geometry={roundedBox(size[0], size[1], size[2], radius)}
    material={paint(color, roughness)}
    position={xyz(position)}
    rotation={xyz(rotation)}
    dispose={null}
  />
);

/** A matte cylinder standing on Y, centred on `position`. `top` below 1 narrows its upper end. */
export const Post: React.FC<{
  readonly radius: number;
  readonly height: number;
  readonly position?: Vec3;
  readonly rotation?: Vec3;
  readonly color: string;
  readonly top?: number;
  readonly roughness?: number;
}> = ({ radius, height, position = ORIGIN, rotation = ORIGIN, color, top = 1, roughness }) => (
  <mesh
    geometry={cylinder(top)}
    material={paint(color, roughness)}
    position={xyz(position)}
    rotation={xyz(rotation)}
    scale={[radius, height, radius]}
    dispose={null}
  />
);

/** A matte ball or, with three radii, an egg or a cushion. */
export const Ball: React.FC<{
  readonly size: number | Vec3;
  readonly position?: Vec3;
  readonly rotation?: Vec3;
  readonly color: string;
  readonly roughness?: number;
}> = ({ size, position = ORIGIN, rotation = ORIGIN, color, roughness }) => (
  <mesh
    geometry={sphere()}
    material={paint(color, roughness)}
    position={xyz(position)}
    rotation={xyz(rotation)}
    scale={typeof size === "number" ? size : xyz(size)}
    dispose={null}
  />
);

const UP = new Vector3(0, 1, 0);
/** A round bar from one point to another (a tripod leg, a curtain rod). */
export const Rod: React.FC<{
  readonly from: Vec3;
  readonly to: Vec3;
  readonly radius: number;
  readonly color: string;
  /** Radius at the `to` end as a share of `radius`. */
  readonly taper?: number;
}> = ({ from, to, radius, color, taper = 1 }) => {
  const [ax, ay, az] = from;
  const [bx, by, bz] = to;
  const { middle, turn, length } = useMemo(() => {
    const a = new Vector3(ax, ay, az);
    const b = new Vector3(bx, by, bz);
    const along = b.clone().sub(a);
    return {
      middle: a.clone().add(b).multiplyScalar(0.5),
      turn: new Quaternion().setFromUnitVectors(UP, along.clone().normalize()),
      length: along.length(),
    };
  }, [ax, ay, az, bx, by, bz]);
  return (
    <mesh
      geometry={cylinder(taper)}
      material={paint(color, 0.6)}
      position={middle}
      quaternion={turn}
      scale={[radius, length, radius]}
      dispose={null}
    />
  );
};

/** Soft round haze around a light; always faces the camera. */
export const Halo: React.FC<{
  readonly position?: Vec3;
  readonly radius?: number;
  readonly color: string;
  /** 0.2 a hint of haze, 1 a bright lamp. */
  readonly power?: number;
}> = ({ position = ORIGIN, radius = 0.6, color, power = 0.4 }) => (
  <sprite position={xyz(position)} scale={[radius * 2, radius * 2, 1]} renderOrder={3}>
    <spriteMaterial
      map={hazeTexture()}
      color={glow(color, power)}
      transparent
      blending={AdditiveBlending}
      depthWrite={false}
      toneMapped={false}
      fog={false}
    />
  </sprite>
);

/**
 * A soft dark patch on the floor under a thing, so it stands instead of
 * floating. Stands in for the shadows the kit does not render.
 */
export const Shadow: React.FC<{
  /** Middle of the patch; y just above the floor. */
  readonly position?: Vec3;
  /** Width along X and along Z, metres. */
  readonly size: readonly [number, number];
  readonly opacity?: number;
}> = ({ position = [0, 0.006, 0], size, opacity = 0.5 }) => (
  <mesh position={xyz(position)} rotation={[-Math.PI / 2, 0, 0]} scale={[size[0], size[1], 1]} renderOrder={1}>
    <planeGeometry args={[1, 1]} />
    <meshBasicMaterial map={hazeTexture()} color="#0b0618" transparent opacity={opacity} depthWrite={false} toneMapped={false} />
  </mesh>
);

/**
 * A real spot light with a very soft edge, from `position` towards `target`.
 * Counts towards the few real lights a scene may have.
 */
export const Beam: React.FC<{
  readonly position: Vec3;
  readonly target: Vec3;
  readonly color: string;
  readonly intensity: number;
  /** Half of the cone, radians. */
  readonly angle?: number;
}> = ({ position, target, color, intensity, angle = 1 }) => {
  const light = useMemo(() => new SpotLight(), []);
  return (
    <>
      <primitive
        object={light}
        position={xyz(position)}
        color={color}
        intensity={intensity}
        angle={angle}
        penumbra={1}
        decay={1.2}
      />
      <primitive object={light.target} position={xyz(target)} />
    </>
  );
};

export type PhoneScreen = "off" | "camera" | "rec" | `#${string}`;
/** Who the phone's camera sees; the colours of a figure's look fit. */
export type PhoneSubject = { readonly skin: string; readonly hair: string; readonly top: string };

const PHONE = { w: 0.19, h: 0.39, t: 0.03 } as const;

/** What the phone's camera shows: the warm room, its cold window, and whoever stands in front. */
const drawCameraView = (subject: PhoneSubject | undefined) => (ctx: CanvasRenderingContext2D, w: number, h: number) => {
  const wall = ctx.createLinearGradient(0, 0, 0, h);
  wall.addColorStop(0, "#2c1a4a");
  wall.addColorStop(0.5, "#7a4470");
  wall.addColorStop(0.62, "#8a4f74");
  wall.addColorStop(0.63, "#3c2440");
  wall.addColorStop(1, "#21142e");
  ctx.fillStyle = wall;
  ctx.fillRect(0, 0, w, h);
  // The window with its moon, the curtains beside it.
  ctx.fillStyle = "#e2d6ff";
  ctx.fillRect(w * 0.3, h * 0.14, w * 0.48, h * 0.26);
  ctx.fillStyle = "#2a2f96";
  ctx.fillRect(w * 0.32, h * 0.15, w * 0.21, h * 0.24);
  ctx.fillRect(w * 0.55, h * 0.15, w * 0.21, h * 0.24);
  ctx.fillStyle = "#f4f1ff";
  ctx.beginPath();
  ctx.arc(w * 0.64, h * 0.215, w * 0.055, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#d9825f";
  ctx.fillRect(w * 0.2, h * 0.12, w * 0.1, h * 0.46);
  ctx.fillRect(w * 0.78, h * 0.12, w * 0.1, h * 0.46);
  // Fairy lights, the bed, the rug.
  ctx.fillStyle = "#ffd591";
  for (let i = 0; i < 9; i++) {
    ctx.beginPath();
    ctx.arc(w * (0.06 + i * 0.11), h * (0.075 + 0.02 * Math.sin(i * 1.9)), w * 0.016, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.fillStyle = "#c4558d";
  ctx.beginPath();
  ctx.roundRect(-w * 0.1, h * 0.56, w * 0.3, h * 0.1, w * 0.03);
  ctx.fill();
  ctx.fillStyle = "#7c5ad6";
  ctx.beginPath();
  ctx.ellipse(w * 0.5, h * 0.8, w * 0.52, h * 0.085, 0, 0, Math.PI * 2);
  ctx.fill();
  const lamp = ctx.createRadialGradient(w * 0.12, h * 0.47, 0, w * 0.12, h * 0.47, w * 0.42);
  lamp.addColorStop(0, "rgba(255,226,170,1)");
  lamp.addColorStop(0.14, "rgba(255,190,110,0.6)");
  lamp.addColorStop(1, "rgba(255,184,105,0)");
  ctx.fillStyle = lamp;
  ctx.fillRect(0, 0, w, h);
  if (subject) {
    ctx.fillStyle = subject.top;
    ctx.beginPath();
    ctx.roundRect(w * 0.14, h * 0.63, w * 0.72, h * 0.5, w * 0.16);
    ctx.fill();
    ctx.fillStyle = subject.skin;
    ctx.beginPath();
    ctx.roundRect(w * 0.26, h * 0.36, w * 0.48, h * 0.26, w * 0.1);
    ctx.fill();
    ctx.fillStyle = subject.hair;
    ctx.beginPath();
    ctx.roundRect(w * 0.23, h * 0.33, w * 0.54, h * 0.1, w * 0.08);
    ctx.fill();
    ctx.fillStyle = "#1a1226";
    for (const x of [0.4, 0.6]) {
      ctx.beginPath();
      ctx.ellipse(w * x, h * 0.5, w * 0.028, w * 0.036, 0, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  // Four corners of a focus frame.
  ctx.strokeStyle = "rgba(255,255,255,0.9)";
  ctx.lineWidth = w * 0.014;
  const [fx, fy, fw, fh, arm] = [w * 0.2, h * 0.3, w * 0.6, h * 0.36, w * 0.08];
  for (const [cx, cy, sx, sy] of [[fx, fy, 1, 1], [fx + fw, fy, -1, 1], [fx, fy + fh, 1, -1], [fx + fw, fy + fh, -1, -1]]) {
    ctx.beginPath();
    ctx.moveTo(cx + sx * arm, cy);
    ctx.lineTo(cx, cy);
    ctx.lineTo(cx, cy + sy * arm);
    ctx.stroke();
  }
};

const cameraView = (subject: PhoneSubject | undefined): MeshBasicMaterial => {
  const key = subject ? `${subject.skin} ${subject.hair} ${subject.top}` : "room";
  return shown(drawn(`view ${key}`, 256, 512, drawCameraView(subject)), 1.1);
};

/** True for the first 0.6 s of every second: the pulse of a recording light. */
const useRecPulse = (): boolean => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return frame % fps < fps * 0.6;
};

/**
 * A phone of our own design: violet case, two lenses and a small red
 * recording light on the back. Stands upright, screen towards +Z.
 */
export const Phone: React.FC<{
  readonly position?: Vec3;
  readonly rotation?: Vec3;
  readonly scale?: number;
  /** Dark, the camera's view, the view while recording (red dot, pulsing once a second) or one glowing colour. */
  readonly screen?: PhoneScreen;
  /** Who the camera view shows; without it, the empty room. */
  readonly subject?: PhoneSubject;
  /** Colour of the case. */
  readonly color?: string;
}> = ({ position = ORIGIN, rotation = ORIGIN, scale = 1, screen = "camera", subject, color = SIGNAL.brand }) => {
  const pulse = useRecPulse();
  const rec = screen === "rec";
  const view = screen === "camera" || rec;
  const face =
    screen === "off" ? paint(INDOOR.glass, 0.25) : view ? cameraView(subject) : lit(screen, 1.9);
  const [w, h, t] = [PHONE.w, PHONE.h, PHONE.t];
  const back = -t / 2;
  const island: Vec3 = [w / 2 - 0.052, h / 2 - 0.078, back - 0.004];

  return (
    <group position={xyz(position)} rotation={xyz(rotation)} scale={scale} dispose={null}>
      <mesh geometry={slab(w, h, t, 0.036)} material={paint(color, 0.5)} />
      <group position={[0, 0, t / 2 + 0.0015]}>
        <mesh geometry={plate(w - 0.02, h - 0.02, 0.028)} material={face} />
        {view ? (
          <group position={[0, 0, 0.001]}>
            <mesh geometry={shape("shutter", () => new RingGeometry(0.021, 0.026, 32))} material={lit("#ffffff", 1.3)} position={[0, -h / 2 + 0.052, 0]} />
            {rec ? (
              <>
                <mesh geometry={plate(0.022, 0.022, 0.006)} material={lit(SIGNAL.cut, 1.5)} position={[0, -h / 2 + 0.052, 0]} />
                <mesh geometry={disc()} material={pulse ? lit(SIGNAL.cut, 1.6) : lit(SIGNAL.cut, 0.45)} position={[-0.05, h / 2 - 0.05, 0]} scale={0.017} />
                <mesh geometry={plate(0.06, 0.016, 0.008)} material={lit("#ffffff", 1.2)} position={[0.014, h / 2 - 0.05, 0]} />
              </>
            ) : (
              <mesh geometry={disc()} material={lit("#ffffff", 1.3)} position={[0, -h / 2 + 0.052, 0]} scale={0.016} />
            )}
          </group>
        ) : null}
      </group>
      <mesh geometry={slab(0.078, 0.128, 0.012, 0.026)} material={paint(shade(color, 0.6), 0.5)} position={xyz(island)} />
      {[0.03, -0.03].map((y) => (
        <group key={y} position={[island[0], island[1] + y, back - 0.01]} rotation={[Math.PI / 2, 0, 0]}>
          <Post radius={0.025} height={0.01} color={INDOOR.joint} roughness={0.4} />
          <Post radius={0.018} height={0.014} color={INDOOR.glass} roughness={0.2} />
          <mesh geometry={sphere()} material={lit("#ffffff", 1.2)} position={[-0.006, -0.0075, -0.006]} scale={0.004} />
        </group>
      ))}
      <mesh
        geometry={disc()}
        material={rec && pulse ? lit(SIGNAL.cut, 4) : paint(shade(SIGNAL.cut, 0.45), 0.5)}
        position={[island[0] - 0.066, island[1] + 0.03, back - 0.0015]}
        rotation={[0, Math.PI, 0]}
        scale={0.011}
      />
    </group>
  );
};

const RING = 0.31;

/**
 * A ring light, facing +Z. From behind it is a dark ring in a rim of its
 * own haze. It only glows; `cast` adds a real light (see `Beam`).
 */
export const RingLight: React.FC<{
  readonly position?: Vec3;
  readonly rotation?: Vec3;
  /** Radius of the ring's middle line, metres. */
  readonly radius?: number;
  readonly on?: boolean;
  readonly color?: string;
  /** Glow of the ring: 1.6 for a close-up, 2.2 normal, 4 blinding. */
  readonly power?: number;
  /** Also light what stands in front with a real spot light. */
  readonly cast?: boolean;
}> = ({ position = ORIGIN, rotation = ORIGIN, radius = RING, on = true, color = INDOOR.ringWhite, power = 2.2, cast = false }) => {
  const tube = radius * 0.16;
  return (
    <group position={xyz(position)} rotation={xyz(rotation)} dispose={null}>
      <mesh geometry={torus(radius, tube * 1.16)} material={paint(INDOOR.metal, 0.6)} position={[0, 0, -tube * 0.3]} scale={[1, 1, 0.6]} />
      <mesh geometry={torus(radius, tube)} position={[0, 0, tube * 0.12]} scale={[1, 1, 0.5]}>
        {on ? (
          <meshBasicMaterial color={glow(color, power * 0.62)} toneMapped={false} />
        ) : (
          <meshStandardMaterial color={INDOOR.linen} roughness={0.6} />
        )}
      </mesh>
      {/* The line of LEDs under the diffuser: the part that burns out, so the ring keeps its form. */}
      {on ? (
        <mesh geometry={torus(radius, tube * 0.42)} position={[0, 0, tube * 0.46]} scale={[1, 1, 0.5]}>
          <meshBasicMaterial color={glow(color, power * 1.25)} toneMapped={false} />
        </mesh>
      ) : null}
      {on ? (
        <>
          {/* Its haze, faint from the front and strong from behind, where the ring itself is dark. */}
          {[0.09, 0.16].map((share, i) => (
            <mesh key={share} position={[0, 0, tube * 0.9]} rotation={[0, i * Math.PI, 0]} renderOrder={3}>
              <planeGeometry args={[radius / 0.24, radius / 0.24]} />
              <meshBasicMaterial
                map={ringHazeTexture()}
                color={glow(color, power * share)}
                transparent
                blending={AdditiveBlending}
                depthWrite={false}
                toneMapped={false}
              />
            </mesh>
          ))}
          <Halo position={[0, 0, radius]} radius={radius * 3.4} color={color} power={power * 0.045} />
        </>
      ) : null}
      {on && cast ? <Beam position={[0, 0, 0.05]} target={[0, -0.3, 3]} color={color} intensity={6} /> : null}
    </group>
  );
};

const LEGS = [Math.PI / 2, Math.PI / 2 + (Math.PI * 2) / 3, Math.PI / 2 + (Math.PI * 4) / 3] as const;

/**
 * A tripod with a phone in a clamp and a ring light around it. Faces +Z
 * like a figure: in front of a figure that looks towards +Z, turn it by π.
 */
export const Tripod: React.FC<{
  readonly position?: Vec3;
  readonly rotationY?: number;
  /** Height of the phone's middle above the floor; 1.3 is eye level of an adult figure. */
  readonly height?: number;
  /** With a phone in the clamp. */
  readonly phone?: boolean;
  /** With a ring light around the phone. */
  readonly ringLight?: boolean;
  /** The ring light shines. */
  readonly on?: boolean;
  readonly screen?: PhoneScreen;
  readonly subject?: PhoneSubject;
  readonly ringColor?: string;
  readonly ringPower?: number;
  /** The ring light also lights what it faces with a real light. */
  readonly cast?: boolean;
}> = ({
  position = ORIGIN,
  rotationY = 0,
  height = 1.3,
  phone = true,
  ringLight = true,
  on = true,
  screen = "camera",
  subject,
  ringColor = INDOOR.ringWhite,
  ringPower = 2.2,
  cast = false,
}) => {
  const hub = height * 0.5;
  const spread = Math.min(0.46, height * 0.33);
  const top = height - (ringLight ? RING + 0.085 : 0.25);

  return (
    <group position={xyz(position)} rotation={[0, rotationY, 0]} dispose={null}>
      <Shadow position={[0, 0.026, 0]} size={[spread * 3.2, spread * 3.2]} opacity={0.45} />
      {LEGS.map((a) => {
        const [dx, dz] = [Math.cos(a), Math.sin(a)];
        const head: Vec3 = [dx * 0.04, hub, dz * 0.04];
        const foot: Vec3 = [dx * spread, 0.028, dz * spread];
        const knee: Vec3 = [(head[0] + foot[0]) / 2, (head[1] + foot[1]) / 2, (head[2] + foot[2]) / 2];
        return (
          <group key={a}>
            <Rod from={head} to={knee} radius={0.025} color={INDOOR.metal} />
            <Rod from={knee} to={foot} radius={0.018} color={INDOOR.metal} />
            <Ball size={0.031} position={knee} color={INDOOR.joint} roughness={0.5} />
            <Ball size={[0.036, 0.028, 0.036]} position={foot} color={INDOOR.rubber} />
          </group>
        );
      })}
      <Post radius={0.055} height={0.08} position={[0, hub, 0]} color={INDOOR.joint} roughness={0.5} />
      <Post radius={0.02} height={top - hub + 0.12} position={[0, (top + hub) / 2 - 0.06, 0]} color={INDOOR.metal} roughness={0.6} />
      <Post radius={0.03} height={0.05} position={[0, top - 0.06, 0]} color={INDOOR.joint} roughness={0.5} />
      <Ball size={0.036} position={[0, top, 0]} color={INDOOR.metal} roughness={0.5} />
      {ringLight ? (
        <>
          <RingLight position={[0, height, 0]} on={on} color={ringColor} power={ringPower} cast={cast} />
          <Rod from={[0, height - RING + 0.03, -0.012]} to={[0, height - PHONE.h / 2 - 0.02, -0.022]} radius={0.012} color={INDOOR.metal} />
          {on ? <LightPool position={[0, 0.014, 1]} radius={1.3} color={ringColor} power={0.3} /> : null}
        </>
      ) : (
        <Rod from={[0, top, 0]} to={[0, height - PHONE.h / 2 - 0.02, -0.022]} radius={0.014} color={INDOOR.metal} />
      )}
      <Block size={[0.13, 0.034, 0.06]} position={[0, height - PHONE.h / 2 - 0.012, -0.004]} color={INDOOR.metal} radius={0.012} roughness={0.6} />
      <Block size={[0.07, 0.2, 0.014]} position={[0, height - PHONE.h / 2 + 0.09, -0.024]} color={INDOOR.metal} radius={0.006} roughness={0.6} />
      {[-1, 1].map((side) => (
        <Block key={side} size={[0.024, 0.075, 0.052]} position={[side * (PHONE.w / 2 + 0.008), height, 0]} color={INDOOR.joint} radius={0.01} roughness={0.5} />
      ))}
      {phone ? <Phone position={[0, height, 0]} screen={screen} subject={subject} /> : null}
    </group>
  );
};

/**
 * A lamp with a glowing shade, its haze and its pool of light. 1.5 high it
 * stands on the floor, 0.5 high on a table.
 */
export const FloorLamp: React.FC<{
  readonly position?: Vec3;
  /** To the top of the shade, metres. */
  readonly height?: number;
  readonly on?: boolean;
  readonly color?: string;
  /** Glow of the shade: 2 dim, 3 normal. */
  readonly power?: number;
}> = ({ position = ORIGIN, height = 1.5, on = true, color = NIGHT.lamp, power = 3 }) => {
  const base = height > 0.9 ? 0.16 : 0.1;
  const shadeY = height - 0.11;
  return (
    <group position={xyz(position)} dispose={null}>
      <Post radius={base} height={0.035} position={[0, 0.0175, 0]} color={INDOOR.metal} top={0.85} roughness={0.6} />
      <Post radius={0.015} height={height - 0.2} position={[0, (height - 0.2) / 2 + 0.03, 0]} color={INDOOR.metal} roughness={0.6} />
      <mesh geometry={cylinder(0.62, true)} position={[0, shadeY, 0]} scale={[0.17, 0.22, 0.17]}>
        {on ? (
          <meshBasicMaterial color={glow(color, power)} toneMapped={false} side={DoubleSide} />
        ) : (
          <meshStandardMaterial color={INDOOR.linen} roughness={0.8} side={DoubleSide} />
        )}
      </mesh>
      {on ? (
        <>
          <mesh geometry={sphere()} material={lit(color, 6)} position={[0, shadeY - 0.02, 0]} scale={0.045} />
          <Halo position={[0, shadeY, 0]} radius={0.8} color={color} power={power * 0.13} />
          <LightPool position={[0, 0.04, 0]} radius={0.75} color={color} power={0.6} />
        </>
      ) : null}
    </group>
  );
};

export type LaptopScreen = "off" | "edit" | `#${string}`;

/** A cutting timeline without a word on it: a preview, two rows of clips, some of them red, a playhead. */
const drawTimeline = (ctx: CanvasRenderingContext2D, w: number, h: number) => {
  ctx.fillStyle = "#1b1538";
  ctx.fillRect(0, 0, w, h);
  const view = ctx.createLinearGradient(0, 0, 0, h * 0.56);
  view.addColorStop(0, "#5a3a78");
  view.addColorStop(1, "#b0688a");
  ctx.fillStyle = view;
  ctx.beginPath();
  ctx.roundRect(w * 0.05, h * 0.07, w * 0.56, h * 0.5, 6);
  ctx.fill();
  ctx.fillStyle = "#3a2f6e";
  for (let i = 0; i < 3; i++) {
    ctx.beginPath();
    ctx.roundRect(w * 0.66, h * (0.07 + i * 0.18), w * 0.29, h * 0.13, 5);
    ctx.fill();
  }
  let x = w * 0.05;
  for (let i = 0; x < w * 0.9; i++) {
    const width = w * (0.07 + random(`clip-w-${i}`) * 0.13);
    const bad = random(`clip-bad-${i}`) < 0.42;
    ctx.fillStyle = bad ? SIGNAL.cut : i % 2 ? "#8b7bf0" : "#a99cff";
    ctx.beginPath();
    ctx.roundRect(x, h * 0.66, Math.min(width, w * 0.95 - x), h * 0.11, 4);
    ctx.fill();
    x += width + w * 0.012;
  }
  ctx.fillStyle = "#4b3f8f";
  ctx.beginPath();
  ctx.roundRect(w * 0.05, h * 0.82, w * 0.9, h * 0.07, 4);
  ctx.fill();
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(w * 0.43, h * 0.61, w * 0.012, h * 0.31);
};

/** A laptop, open towards +Z. Its screen glows; `screen="edit"` shows a cutting timeline. */
export const Laptop: React.FC<{
  readonly position?: Vec3;
  readonly rotationY?: number;
  readonly screen?: LaptopScreen;
  /** How far the lid is open, radians from shut; 1.9 is how one works at it. */
  readonly open?: number;
}> = ({ position = ORIGIN, rotationY = 0, screen = "edit", open = 1.9 }) => {
  const face =
    screen === "off"
      ? paint(INDOOR.glass, 0.25)
      : screen === "edit"
        ? shown(drawn("timeline", 256, 160, drawTimeline), 1.45)
        : lit(screen, 1.8);
  const shine = screen === "off" ? null : screen === "edit" ? INDOOR.screen : screen;

  return (
    <group position={xyz(position)} rotation={[0, rotationY, 0]} dispose={null}>
      <Block size={[0.44, 0.022, 0.3]} position={[0, 0.011, 0]} color={INDOOR.laptop} radius={0.009} roughness={0.5} />
      <mesh geometry={plate(0.37, 0.13, 0.012)} material={paint(INDOOR.keys, 0.6)} position={[0, 0.0228, -0.045]} rotation={[-Math.PI / 2, 0, 0]} />
      <mesh geometry={plate(0.13, 0.075, 0.01)} material={paint(shade(INDOOR.laptop, 0.8), 0.5)} position={[0, 0.0228, 0.085]} rotation={[-Math.PI / 2, 0, 0]} />
      <group position={[0, 0.02, -0.145]} rotation={[Math.PI / 2 - open, 0, 0]}>
        <Block size={[0.44, 0.29, 0.014]} position={[0, 0.145, 0]} color={INDOOR.laptop} radius={0.006} roughness={0.5} />
        <mesh geometry={plate(0.405, 0.255, 0.01)} material={face} position={[0, 0.148, 0.0082]} />
        {shine ? <Halo position={[0, 0.15, 0.06]} radius={0.55} color={shine} power={0.2} /> : null}
      </group>
      {shine ? <LightPool position={[0, 0.025, 0.12]} radius={0.5} color={shine} power={0.45} /> : null}
    </group>
  );
};

/** A writing desk with a drawer box on its right; the top is at `height`. Front towards +Z. */
export const Desk: React.FC<{
  readonly position?: Vec3;
  readonly rotationY?: number;
  readonly width?: number;
  readonly depth?: number;
  readonly height?: number;
  readonly color?: string;
}> = ({ position = ORIGIN, rotationY = 0, width = 1.4, depth = 0.62, height = 0.74, color = INDOOR.wood }) => {
  const leg = height - 0.05;
  return (
    <group position={xyz(position)} rotation={[0, rotationY, 0]} dispose={null}>
      <Shadow size={[width * 1.5, depth * 2.6]} opacity={0.6} />
      <Block size={[width, 0.055, depth]} position={[0, height - 0.0275, 0]} color={shade(color, 1.25)} radius={0.018} />
      <Block size={[0.055, leg, depth - 0.1]} position={[-width / 2 + 0.07, leg / 2, 0]} color={color} radius={0.015} />
      <Block size={[0.055, leg, depth - 0.1]} position={[width / 2 - 0.06, leg / 2, 0]} color={color} radius={0.015} />
      <Block size={[0.4, 0.46, depth - 0.1]} position={[width / 2 - 0.28, leg - 0.23, 0]} color={color} radius={0.015} />
      {[0.11, -0.11].map((y) => (
        <group key={y} position={[width / 2 - 0.28, leg - 0.23 + y, depth / 2 - 0.05]}>
          <Block size={[0.34, 0.19, 0.02]} color={shade(color, 1.12)} radius={0.008} />
          <Ball size={0.017} position={[0, 0, 0.018]} color={INDOOR.trim} roughness={0.5} />
        </group>
      ))}
      <Block size={[width - 0.2, 0.22, 0.03]} position={[0, height - 0.2, -depth / 2 + 0.07]} color={shade(color, 0.8)} radius={0.01} />
    </group>
  );
};

/** A desk chair on a cross foot. The sitter looks towards +Z; the seat is 0.5 high. */
export const Chair: React.FC<{
  readonly position?: Vec3;
  readonly rotationY?: number;
  /** Colour of the cushions. */
  readonly color?: string;
}> = ({ position = ORIGIN, rotationY = 0, color = INDOOR.fabric[1] }) => (
  <group position={xyz(position)} rotation={[0, rotationY, 0]} dispose={null}>
    <Shadow size={[1.05, 1.05]} opacity={0.55} />
    {[0, Math.PI / 2].map((turn) => (
      <Block key={turn} size={[0.52, 0.04, 0.065]} position={[0, 0.07, 0]} rotation={[0, turn + Math.PI / 4, 0]} color={INDOOR.metal} radius={0.015} roughness={0.6} />
    ))}
    {[0, 1, 2, 3].map((i) => {
      const a = Math.PI / 4 + (i * Math.PI) / 2;
      return <Ball key={i} size={0.036} position={[Math.cos(a) * 0.25, 0.036, Math.sin(a) * 0.25]} color={INDOOR.rubber} />;
    })}
    <Post radius={0.03} height={0.36} position={[0, 0.26, 0]} color={INDOOR.metal} roughness={0.6} />
    <Block size={[0.48, 0.1, 0.46]} position={[0, 0.45, 0]} color={color} radius={0.045} />
    <Block size={[0.46, 0.5, 0.09]} position={[0, 0.79, -0.22]} rotation={[-0.14, 0, 0]} color={color} radius={0.042} />
    <Block size={[0.07, 0.2, 0.04]} position={[0, 0.56, -0.235]} rotation={[-0.14, 0, 0]} color={INDOOR.metal} radius={0.012} roughness={0.6} />
  </group>
);

/**
 * A bed with a rumpled cover, two pillows and a soft toy. The head is
 * towards -Z; the top of the mattress is 0.5 high.
 */
export const Bed: React.FC<{
  readonly position?: Vec3;
  readonly rotationY?: number;
  readonly width?: number;
  readonly length?: number;
  /** Colour of the cover. */
  readonly cover?: string;
  readonly color?: string;
}> = ({ position = ORIGIN, rotationY = 0, width = 1.15, length = 2.05, cover = INDOOR.fabric[0], color = INDOOR.woodDark }) => {
  const head = -length / 2;
  return (
    <group position={xyz(position)} rotation={[0, rotationY, 0]} dispose={null}>
      <Shadow size={[width * 1.7, length * 1.45]} opacity={0.65} />
      <Block size={[width, 0.24, length]} position={[0, 0.18, 0]} color={color} radius={0.035} />
      <Block size={[width + 0.02, 0.86, 0.09]} position={[0, 0.43, head + 0.045]} color={shade(color, 1.2)} radius={0.04} />
      <Block size={[width - 0.07, 0.22, length - 0.12]} position={[0, 0.39, 0.02]} color={INDOOR.linen} radius={0.075} />
      <Block size={[width + 0.03, 0.13, length * 0.6]} position={[0, 0.5, length * 0.2 - 0.03]} rotation={[0, 0.025, 0]} color={cover} radius={0.06} />
      <Block size={[width + 0.03, 0.09, 0.26]} position={[0.01, 0.555, -length * 0.1 + 0.06]} rotation={[0.05, -0.04, 0.012]} color={shade(cover, 1.35)} radius={0.042} />
      <Block size={[0.5, 0.14, 0.36]} position={[-0.25, 0.56, head + 0.36]} rotation={[0.1, 0.12, 0]} color={INDOOR.linen} radius={0.065} />
      <Block size={[0.5, 0.14, 0.36]} position={[0.26, 0.61, head + 0.26]} rotation={[0.75, -0.1, 0]} color={shade(INDOOR.linen, 0.9)} radius={0.065} />
      <group position={[-0.24, 0.63, head + 0.42]} rotation={[0, 0.5, 0]}>
        <Ball size={[0.1, 0.11, 0.09]} position={[0, 0.09, 0]} color={INDOOR.woodLight} />
        <Ball size={0.082} position={[0, 0.24, 0.01]} color={INDOOR.woodLight} />
        <Ball size={0.032} position={[-0.06, 0.31, 0]} color={INDOOR.woodLight} />
        <Ball size={0.032} position={[0.06, 0.31, 0]} color={INDOOR.woodLight} />
        <Ball size={0.03} position={[0, 0.225, 0.075]} color={INDOOR.linen} />
      </group>
    </group>
  );
};

type Book = { readonly at: Vec3; readonly size: Vec3; readonly lean: number; readonly color: string };

const BAY = 0.36;

/** Rows of books for `levels` boards, with a gap here and there. */
const stock = (seed: string, width: number, depth: number, levels: number): { books: Book[]; gaps: Vec3[] } => {
  const books: Book[] = [];
  const gaps: Vec3[] = [];
  for (let level = 0; level < levels; level++) {
    const floor = 0.08 + level * BAY;
    let x = -width / 2 + 0.05;
    for (let i = 0; x < width / 2 - 0.1; i++) {
      const id = `${seed}-${level}-${i}`;
      if (i > 0 && random(`gap-${id}`) < 0.16) {
        gaps.push([x + 0.08, floor, 0]);
        x += 0.17;
        continue;
      }
      const thick = 0.03 + random(`t-${id}`) * 0.034;
      const tall = 0.18 + random(`h-${id}`) * 0.1;
      const deep = 0.17 + random(`d-${id}`) * 0.05;
      const lean = random(`l-${id}`) < 0.12 ? 0.16 : 0;
      books.push({
        at: [x + thick / 2 + lean * tall * 0.5, floor + tall / 2, depth / 2 - 0.035 - deep / 2],
        size: [thick, tall, deep],
        lean,
        color: pick(INDOOR.books, `c-${id}`),
      });
      x += thick + 0.005 + lean * tall;
    }
  }
  return { books, gaps };
};

const Books: React.FC<{ readonly books: readonly Book[] }> = ({ books }) => {
  const ref = useRef<InstancedMesh>(null);
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const dummy = new Object3D();
    const color = new Color();
    books.forEach((book, i) => {
      dummy.position.set(book.at[0], book.at[1], book.at[2]);
      dummy.rotation.set(0, 0, -book.lean);
      dummy.scale.set(book.size[0], book.size[1], book.size[2]);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
      mesh.setColorAt(i, color.set(book.color));
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, [books]);
  return <instancedMesh ref={ref} args={[UNIT_BOX, paint("#ffffff"), books.length]} dispose={null} />;
};

/**
 * A bookcase standing on the floor, open towards +Z, `levels` boards high
 * (0.36 each), filled with books and a few small things by `seed`.
 */
export const Shelf: React.FC<{
  readonly position?: Vec3;
  readonly rotationY?: number;
  readonly width?: number;
  readonly levels?: number;
  readonly depth?: number;
  readonly color?: string;
  readonly seed?: string;
}> = ({ position = ORIGIN, rotationY = 0, width = 0.9, levels = 4, depth = 0.3, color = INDOOR.wood, seed = "shelf" }) => {
  const height = levels * BAY + 0.1;
  const { books, gaps } = useMemo(() => stock(seed, width, depth, levels), [seed, width, depth, levels]);
  return (
    <group position={xyz(position)} rotation={[0, rotationY, 0]} dispose={null}>
      <Shadow size={[width * 1.5, depth * 3.4]} opacity={0.55} />
      <Block size={[width, height, 0.02]} position={[0, height / 2, -depth / 2 + 0.01]} color={shade(color, 0.62)} radius={0.008} />
      {[-1, 1].map((side) => (
        <Block key={side} size={[0.04, height, depth]} position={[side * (width / 2 - 0.02), height / 2, 0]} color={color} radius={0.012} />
      ))}
      {Array.from({ length: levels + 1 }, (_, i) => (
        <Block key={i} size={[width - 0.04, 0.035, depth - 0.01]} position={[0, 0.0625 + i * BAY, 0]} color={shade(color, 1.15)} radius={0.01} />
      ))}
      <Books books={books} />
      {gaps.map((gap, i) => {
        const kind = Math.floor(random(`${seed}-thing-${i}`) * 3);
        const tint = pick(INDOOR.fabric, `${seed}-tint-${i}`);
        return (
          <group key={i} position={[gap[0], gap[1], 0.02]}>
            {kind === 0 ? <Ball size={0.058} position={[0, 0.058, 0]} color={tint} /> : null}
            {kind === 1 ? <Block size={[0.09, 0.09, 0.09]} position={[0, 0.045, 0]} rotation={[0, 0.5, 0]} color={tint} radius={0.015} /> : null}
            {kind === 2 ? <Plant scale={0.2} seed={`${seed}-plant-${i}`} /> : null}
          </group>
        );
      })}
    </group>
  );
};

/**
 * A house plant in a pot, 1.25 high at scale 1: a stem with big leaves in
 * the violets and pinks of the town's trees.
 */
export const Plant: React.FC<{
  readonly position?: Vec3;
  readonly scale?: number;
  readonly seed?: string;
  readonly pot?: string;
}> = ({ position = ORIGIN, scale = 1, seed = "plant", pot = INDOOR.pot }) => {
  const leaves = useMemo(
    () =>
      Array.from({ length: 11 }, (_, i) => {
        const turn = i * 2.4 + random(`${seed}-a-${i}`) * 0.6;
        const y = 0.44 + i * 0.075 + random(`${seed}-y-${i}`) * 0.03;
        const reach = 0.2 - i * 0.008 + random(`${seed}-r-${i}`) * 0.05;
        const size = 0.17 - i * 0.006 + random(`${seed}-s-${i}`) * 0.04;
        return { turn, y, reach, size, tilt: 0.5 + random(`${seed}-t-${i}`) * 0.5, color: NIGHT.foliage[i % NIGHT.foliage.length] };
      }),
    [seed],
  );
  return (
    <group position={xyz(position)} scale={scale} dispose={null}>
      <Shadow size={[0.95, 0.95]} opacity={0.5} />
      <Post radius={0.13} height={0.3} position={[0, 0.15, 0]} color={pot} top={1.3} />
      <Post radius={0.18} height={0.05} position={[0, 0.3, 0]} color={shade(pot, 1.15)} />
      <Post radius={0.15} height={0.02} position={[0, 0.318, 0]} color={INDOOR.woodDark} />
      <Post radius={0.022} height={0.9} position={[0, 0.75, 0]} color={INDOOR.woodDark} top={0.5} />
      {leaves.map((leaf, i) => (
        <group key={i} position={[0, leaf.y, 0]} rotation={[0, leaf.turn, 0]}>
          <Ball size={[leaf.size * 0.55, 0.018, leaf.size]} position={[0, Math.sin(leaf.tilt) * 0.06, leaf.reach]} rotation={[-leaf.tilt * 0.6, 0, 0]} color={leaf.color} />
        </group>
      ))}
      <Ball size={[0.07, 0.02, 0.12]} position={[0, 1.24, 0.02]} rotation={[-1.1, 0.4, 0]} color={NIGHT.foliage[2]} />
    </group>
  );
};

type Art = (ctx: CanvasRenderingContext2D, w: number, h: number) => void;

/** Pictures without a word: a moon over hills, a rainbow, a sun, a mountain. */
const ARTS: readonly Art[] = [
  (ctx, w, h) => {
    ctx.fillStyle = "#2d2a7a";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#f6e7b8";
    ctx.beginPath();
    ctx.arc(w * 0.64, h * 0.32, w * 0.17, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#6b4bc0";
    ctx.beginPath();
    ctx.ellipse(w * 0.2, h * 1.02, w * 0.6, h * 0.4, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#c4558d";
    ctx.beginPath();
    ctx.ellipse(w * 0.85, h * 1.06, w * 0.6, h * 0.34, 0, 0, Math.PI * 2);
    ctx.fill();
  },
  (ctx, w, h) => {
    ctx.fillStyle = "#f3e4d2";
    ctx.fillRect(0, 0, w, h);
    ["#c4558d", "#e0a04a", "#7c5ad6", "#4f8fd0"].forEach((c, i) => {
      ctx.strokeStyle = c;
      ctx.lineWidth = w * 0.09;
      ctx.beginPath();
      ctx.arc(w * 0.5, h * 0.74, w * (0.42 - i * 0.1), Math.PI, 0);
      ctx.stroke();
    });
  },
  (ctx, w, h) => {
    ctx.fillStyle = "#e0a04a";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#f7d9a0";
    ctx.beginPath();
    ctx.arc(w * 0.5, h * 0.45, w * 0.26, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#c4558d";
    ctx.fillRect(0, h * 0.66, w, h * 0.34);
    ctx.fillStyle = "#7c5ad6";
    ctx.fillRect(0, h * 0.82, w, h * 0.18);
  },
  (ctx, w, h) => {
    ctx.fillStyle = "#b9a6f2";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#4b3a9a";
    ctx.beginPath();
    ctx.moveTo(-w * 0.1, h);
    ctx.lineTo(w * 0.4, h * 0.3);
    ctx.lineTo(w * 0.72, h * 0.72);
    ctx.lineTo(w * 0.86, h * 0.56);
    ctx.lineTo(w * 1.1, h);
    ctx.fill();
    ctx.fillStyle = "#f3e4d2";
    ctx.beginPath();
    ctx.moveTo(w * 0.4, h * 0.3);
    ctx.lineTo(w * 0.52, h * 0.46);
    ctx.lineTo(w * 0.4, h * 0.42);
    ctx.lineTo(w * 0.3, h * 0.46);
    ctx.fill();
  },
];

/** A framed picture for a wall, facing +Z. `art` picks the picture (0 to 3). */
export const Frame: React.FC<{
  readonly position?: Vec3;
  readonly rotation?: Vec3;
  readonly size?: readonly [number, number];
  readonly art?: number;
  readonly color?: string;
}> = ({ position = ORIGIN, rotation = ORIGIN, size = [0.42, 0.54], art = 0, color = INDOOR.trim }) => {
  const index = ((Math.round(art) % ARTS.length) + ARTS.length) % ARTS.length;
  const picture = printed(drawn(`art ${index}`, 96, 128, ARTS[index]));
  return (
    <group position={xyz(position)} rotation={xyz(rotation)} dispose={null}>
      <mesh geometry={slab(size[0], size[1], 0.035, 0.014)} material={paint(color, 0.7)} position={[0, 0, 0.0175]} />
      <mesh geometry={plate(size[0] - 0.07, size[1] - 0.07, 0.004)} material={picture} position={[0, 0, 0.0365]} />
    </group>
  );
};
