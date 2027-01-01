import { useLayoutEffect, useMemo, useRef } from "react";
import { random } from "remotion";
import {
  BackSide,
  ConeGeometry,
  CylinderGeometry,
  DoubleSide,
  type InstancedMesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  Object3D,
  Quaternion,
  SphereGeometry,
  Vector3,
} from "three";
import type { Vec3 } from "../../town/CameraRig";
import { Figure, type FigureFace, type FigureLook, type FigurePose, LOOKS } from "../../town/Figure";
import { LightPool } from "../../town/Fx";
import { glow } from "../../town/palette";
import { FACES, POSES } from "../../town/poses";
import { Ball, Bed, Block, Frame, Halo, lit, paint, Plant, Post, Rod, Shelf } from "../../town/Props";

const SPHERE = new SphereGeometry(1, 18, 12);
const BAR = new CylinderGeometry(1, 1, 1, 8);
const PYRAMID = new ConeGeometry(1, 1, 4);
const CONE = new ConeGeometry(1, 1, 14);
const COIN = new CylinderGeometry(1, 1, 0.22, 12);
const GOLD = "#f0b44a";
const GOLD_DARK = "#b8742e";
export const GENIE_VIOLET = "#8f7bff";

const GENIE_LOOK: FigureLook = {
  skin: "#8f7bff",
  hair: "#2a1a6a",
  hairStyle: "bald",
  top: "#f0b44a",
  bottom: "#8f7bff",
  shoes: "#8f7bff",
  accent: "#ff5fa8",
  accentAs: "collar",
  beard: true,
  cut: "tee",
  build: 1.18,
};

/** A shape that shines by itself. */
export const Shine: React.FC<{ readonly position: Vec3; readonly size: number | Vec3; readonly color: string; readonly power: number }> = ({ position, size, color, power }) => (
  <mesh geometry={SPHERE} material={lit(color, power)} position={[position[0], position[1], position[2]]} scale={typeof size === "number" ? size : [size[0], size[1], size[2]]} dispose={null} />
);

/**
 * The genie: a broad violet figure whose legs are a trail of glowing smoke
 * that ends at `tail` (the spout of his lamp). `position` is where his hips float.
 */
export const Genie: React.FC<{
  readonly position: Vec3;
  readonly rotationY?: number;
  readonly scale?: number;
  readonly pose?: FigurePose;
  readonly face?: FigureFace;
  readonly tail?: Vec3;
  readonly frame: number;
  /** 0 to 1: how much of him has come out of the lamp. */
  readonly out?: number;
}> = ({ position, rotationY = 0, scale = 1, pose, face, tail, frame, out = 1 }) => {
  const s = scale * (0.25 + 0.75 * out);
  const float = Math.sin(frame / 9) * 0.05 * scale;
  const hip: Vec3 = tail ? [tail[0] + (position[0] - tail[0]) * out, tail[1] + (position[1] - tail[1]) * out + float, tail[2] + (position[2] - tail[2]) * out] : [position[0], position[1] + float, position[2]];
  const end: Vec3 = tail ?? [hip[0] + 0.5 * s, hip[1] - 1.6 * s, hip[2] + 0.3 * s];
  const puffs = 9;
  return (
    <>
      <group position={[hip[0], hip[1] - 0.52 * s, hip[2]]} scale={s}>
        <Figure look={GENIE_LOOK} rotationY={rotationY} pose={pose} face={face} />
      </group>
      {Array.from({ length: puffs }, (_, i) => {
        const t = i / (puffs - 1);
        const bend = Math.sin(t * Math.PI) * 0.35 * s;
        const wob = Math.sin(frame / 7 + i * 1.3) * 0.05 * s * t;
        const r = (0.46 - 0.38 * Math.pow(t, 0.8)) * s;
        return (
          <Shine
            key={i}
            position={[hip[0] + (end[0] - hip[0]) * t - bend * 0.6 + wob, hip[1] - 0.22 * s + (end[1] - hip[1] + 0.22 * s) * t, hip[2] + (end[2] - hip[2]) * t + bend * 0.3]}
            size={r}
            color={i % 2 ? "#a78bfa" : GENIE_VIOLET}
            power={1.25 + 0.5 * t}
          />
        );
      })}
      <Halo position={[hip[0], hip[1] + 0.5 * s, hip[2] - 0.3]} radius={1.9 * s} color={GENIE_VIOLET} power={0.32} />
    </>
  );
};

/** The oil lamp. It lies along +X of its own space: the spout points there; `position` is the middle of its foot. */
export const OilLamp: React.FC<{ readonly position: Vec3; readonly rotationY?: number; readonly scale?: number; readonly shine?: number }> = ({ position, rotationY = 0, scale = 1, shine = 0 }) => (
  <group position={[position[0], position[1], position[2]]} rotation={[0, rotationY, 0]} scale={scale}>
    <Post radius={0.1} height={0.05} position={[0, 0.025, 0]} color={GOLD_DARK} top={0.7} roughness={0.45} />
    <Post radius={0.035} height={0.06} position={[0, 0.07, 0]} color={GOLD_DARK} roughness={0.45} />
    <Ball size={[0.24, 0.115, 0.15]} position={[0, 0.19, 0]} color={GOLD} roughness={0.35} />
    <Rod from={[0.14, 0.19, 0]} to={[0.46, 0.3, 0]} radius={0.055} color={GOLD} taper={0.45} />
    <Ball size={[0.09, 0.05, 0.09]} position={[0, 0.3, 0]} color={GOLD_DARK} roughness={0.4} />
    <Ball size={0.03} position={[0, 0.36, 0]} color="#ff5fa8" roughness={0.4} />
    <Rod from={[-0.2, 0.24, 0]} to={[-0.36, 0.3, 0]} radius={0.022} color={GOLD_DARK} />
    <Rod from={[-0.36, 0.3, 0]} to={[-0.34, 0.14, 0]} radius={0.022} color={GOLD_DARK} />
    <Rod from={[-0.34, 0.14, 0]} to={[-0.2, 0.14, 0]} radius={0.022} color={GOLD_DARK} />
    {shine > 0 ? (
      <>
        <Shine position={[0.47, 0.31, 0]} size={0.035} color="#ffffff" power={3 * shine} />
        <Halo position={[0.5, 0.33, 0]} radius={0.3} color={GENIE_VIOLET} power={0.55 * shine} />
      </>
    ) : null}
  </group>
);
/** Where the spout of a lamp at `position` (turned by `rotationY`, scaled) ends. */
export const spoutOf = (position: Vec3, rotationY = 0, scale = 1): Vec3 => [position[0] + Math.cos(rotationY) * 0.47 * scale, position[1] + 0.31 * scale, position[2] - Math.sin(rotationY) * 0.47 * scale];

const LAMP_R = 3.2;
/** Tally marks scratched into the round wall: one for every day of three thousand years, or as many as fit. */
const Tally: React.FC<{ readonly extra?: boolean }> = ({ extra = false }) => {
  const ref = useRef<InstancedMesh>(null);
  const marks = useMemo(() => {
    const list: { a: number; y: number; tilt: number }[] = [];
    for (let row = 0; row < 9; row++) {
      for (let g = 0; g < 17; g++) {
        const a0 = -1.28 + g * 0.16 + (random(`tally-${row}-${g}`) - 0.5) * 0.02;
        const y = 0.75 + row * 0.27 + (random(`tally-y-${row}-${g}`) - 0.5) * 0.04;
        for (let k = 0; k < 4; k++) list.push({ a: a0 + k * 0.022, y, tilt: (random(`tally-t-${row}-${g}-${k}`) - 0.5) * 0.2 });
        list.push({ a: a0 + 0.033, y, tilt: 1.05 });
      }
    }
    return list;
  }, []);
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const d = new Object3D();
    marks.forEach((m, i) => {
      d.position.set(Math.sin(m.a) * (LAMP_R - 0.04), m.y, -Math.cos(m.a) * (LAMP_R - 0.04));
      d.rotation.set(0, -m.a, m.tilt);
      d.scale.set(0.014, m.tilt > 1 ? 0.24 : 0.17, 0.01);
      d.updateMatrix();
      mesh.setMatrixAt(i, d.matrix);
    });
    mesh.instanceMatrix.needsUpdate = true;
  }, [marks]);
  return (
    <>
      <instancedMesh ref={ref} args={[undefined, undefined, marks.length]} material={lit("#ffe9c4", 1.25)} frustumCulled={false}>
        <boxGeometry args={[1, 1, 1]} />
      </instancedMesh>
      {extra ? <mesh position={[Math.sin(1.47) * (LAMP_R - 0.04), 0.75, -Math.cos(1.47) * (LAMP_R - 0.04)]} rotation={[0, -1.47, 0.1]} scale={[0.02, 0.2, 0.01]} material={lit(C_RED, 2.4)}><boxGeometry args={[1, 1, 1]} /></mesh> : null}
    </>
  );
};
const C_RED = "#ff5a5f";

/**
 * Inside the lamp: a round brass room someone has lived in for far too long.
 * The floor is y = 0, the wall 3.2 from the middle, the camera looks in from +Z.
 */
export const LampInside: React.FC<{ readonly extraMark?: boolean; readonly dim?: boolean }> = ({ extraMark = false, dim = false }) => {
  const wall = useMemo(() => new MeshStandardMaterial({ color: "#b06a3a", roughness: 0.55, side: BackSide }), []);
  const roof = useMemo(() => new MeshStandardMaterial({ color: "#8a4a3a", roughness: 0.6, side: BackSide }), []);
  const k = dim ? 0.55 : 1;
  return (
    <>
      <color attach="background" args={["#2a1230"]} />
      <fogExp2 attach="fog" args={["#3a1a30", 0.02]} />
      <hemisphereLight args={["#ffd9a0", "#5a2f6a", 1.5 * k]} />
      <pointLight position={[0, 3.6, 0.4]} color="#ffcf8a" intensity={26 * k} distance={9} decay={1.6} />
      <pointLight position={[-2.2, 1.3, -1.2]} color="#ff8fc0" intensity={5 * k} distance={5} decay={1.6} />
      <mesh position={[0, 2, 0]} scale={[LAMP_R, 4, LAMP_R]} material={wall}>
        <cylinderGeometry args={[1, 1, 1, 40, 1, true]} />
      </mesh>
      <mesh position={[0, 4, 0]} scale={[LAMP_R, 1.5, LAMP_R]} material={roof}>
        <sphereGeometry args={[1, 32, 12, 0, Math.PI * 2, 0, Math.PI / 2]} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} scale={LAMP_R} material={paint("#7d3f4a")}>
        <circleGeometry args={[1, 40]} />
      </mesh>
      {/* brass bands round the wall */}
      {[0.5, 3.25].map((y) => (
        <mesh key={y} position={[0, y, 0]} rotation={[Math.PI / 2, 0, 0]} material={paint(GOLD_DARK, 0.4)}>
          <torusGeometry args={[LAMP_R - 0.03, 0.06, 8, 48]} />
        </mesh>
      ))}
      {/* the way out, far up */}
      <Shine position={[0.9, 4.9, -0.6]} size={[0.45, 0.12, 0.45]} color="#fff1c8" power={3.2 * k} />
      <Halo position={[0.9, 4.7, -0.6]} radius={1.6} color="#ffd9a0" power={0.5 * k} />
      <LightPool position={[0.4, 0.02, 0.2]} radius={2.4} color="#ffcf8a" power={0.8 * k} />
      {/* rug */}
      <mesh position={[0.2, 0.012, 0.3]} rotation={[-Math.PI / 2, 0, 0]} scale={1.45} material={paint("#7c5ad6")}>
        <circleGeometry args={[1, 32]} />
      </mesh>
      <mesh position={[0.2, 0.016, 0.3]} rotation={[-Math.PI / 2, 0, 0]} scale={1.0} material={paint("#c4558d")}>
        <ringGeometry args={[0.8, 1, 32]} />
      </mesh>
      <Tally extra={extraMark} />
      <Bed position={[-1.55, 0, -1.55]} rotationY={0.5} cover="#c4558d" />
      <Shelf position={[1.75, 0, -2.45]} rotationY={-0.6} levels={4} seed="genie" />
      <Plant position={[2.35, 0, -0.9]} scale={1.1} seed="lamp-plant" />
      <Plant position={[-2.55, 0, 0.3]} scale={0.7} seed="lamp-plant-2" pot="#7c5ad6" />
      <Frame position={[-0.1, 3.45, -3.14]} art={1} size={[0.5, 0.62]} />
      <Frame position={[0.62, 3.5, -3.1]} rotation={[0, -0.2, 0.06]} art={2} size={[0.4, 0.4]} />
      {/* a small table with a cup and a stack of plates: dinner for one, again */}
      <Post radius={0.32} height={0.05} position={[1.35, 0.5, 0.15]} color="#b9848a" />
      <Post radius={0.05} height={0.5} position={[1.35, 0.25, 0.15]} color="#5a3a52" />
      <Post radius={0.07} height={0.11} position={[1.28, 0.58, 0.2]} color="#efe6ff" top={1.15} />
      <Post radius={0.13} height={0.03} position={[1.47, 0.54, 0.06]} color="#efe6ff" />
      <Post radius={0.13} height={0.03} position={[1.47, 0.57, 0.06]} color="#d8c9f2" />
      {/* a stack of cushions and a dumbbell nobody has lifted in centuries */}
      <Ball size={[0.34, 0.13, 0.34]} position={[-0.95, 0.13, 1.15]} color="#e0a04a" />
      <Ball size={[0.31, 0.12, 0.31]} position={[-0.93, 0.35, 1.13]} color="#4f8fd0" />
      <Rod from={[0.75, 0.09, 1.45]} to={[1.15, 0.09, 1.3]} radius={0.025} color="#2a2550" />
      <Ball size={0.09} position={[0.75, 0.09, 1.45]} color="#3a3166" />
      <Ball size={0.09} position={[1.15, 0.09, 1.3]} color="#3a3166" />
      {/* a hanging lantern */}
      <Rod from={[-1.7, 4.2, -0.4]} to={[-1.7, 2.75, -0.4]} radius={0.012} color="#5a3a52" />
      <Shine position={[-1.7, 2.6, -0.4]} size={[0.14, 0.18, 0.14]} color="#ff9fd0" power={2.6 * k} />
      <Halo position={[-1.7, 2.6, -0.4]} radius={0.7} color="#ff8fc0" power={0.5 * k} />
    </>
  );
};

const bar = (a: Vec3, b: Vec3): { middle: Vector3; turn: Quaternion; length: number } => {
  const va = new Vector3(a[0], a[1], a[2]);
  const along = new Vector3(b[0], b[1], b[2]).sub(va);
  return { middle: va.clone().add(along.clone().multiplyScalar(0.5)), turn: new Quaternion().setFromUnitVectors(new Vector3(0, 1, 0), along.clone().normalize()), length: along.length() };
};
/** A bolt of lightning from the sky to `to`. */
export const Bolt: React.FC<{ readonly to: Vec3; readonly seed: string; readonly power?: number }> = ({ to, seed, power = 1 }) => {
  const parts = useMemo(() => {
    const pts: Vec3[] = [];
    const n = 8;
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      const j = i === n ? 0 : 1.5 * (1 - t * 0.4);
      pts.push([to[0] + (1 - t) * 2.5 + (random(`${seed}-x-${i}`) - 0.5) * j, to[1] + (1 - t) * 15, to[2] - (1 - t) * 3 + (random(`${seed}-z-${i}`) - 0.5) * j]);
    }
    return pts.slice(1).map((p, i) => bar(pts[i], p));
  }, [to, seed]);
  const material = useMemo(() => new MeshBasicMaterial({ color: glow("#e9e2ff", 7 * power), toneMapped: false, fog: false }), [power]);
  return (
    <>
      {parts.map((p, i) => (
        <mesh key={i} geometry={BAR} material={material} position={p.middle} quaternion={p.turn} scale={[0.07, p.length, 0.07]} />
      ))}
    </>
  );
};

/** Fire and smoke billowing from `position` up towards `to` (where the genie will be); `t` 0 to 1 is how far it has risen. */
export const Eruption: React.FC<{ readonly position: Vec3; readonly to: Vec3; readonly t: number; readonly frame: number }> = ({ position, to, t, frame }) => (
  <>
    {Array.from({ length: 18 }, (_, i) => {
      const u = (i / 17) * t;
      const a = i * 2.4 + frame / 9;
      const spread = 0.1 + (i / 17) * 1.1 * t;
      return (
        <Shine
          key={i}
          position={[position[0] + (to[0] - position[0]) * u + Math.cos(a) * spread, position[1] + (to[1] + 2.6 - position[1]) * u, position[2] + (to[2] - position[2]) * u + Math.sin(a) * spread * 0.7]}
          size={(0.16 + (i / 17) * 0.8) * (0.4 + 0.6 * t)}
          color={i < 6 ? "#ffb14a" : i < 10 ? "#ff6a4a" : i % 2 ? "#a78bfa" : "#7c5ad6"}
          power={i < 10 ? 2.8 - i * 0.12 : 1.05}
        />
      );
    })}
    <LightPool position={[position[0] - 0.6, 0.03, position[2]]} radius={5} color="#ff9a4a" power={2.2 * t} />
  </>
);

/** A heap of gold with a chest and a crown: what a sensible man would have asked for. */
export const GoldHeap: React.FC<{ readonly frame: number }> = ({ frame }) => {
  const ref = useRef<InstancedMesh>(null);
  const n = 420;
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const d = new Object3D();
    for (let i = 0; i < n; i++) {
      const a = random(`coin-a-${i}`) * Math.PI * 2;
      const r = Math.sqrt(random(`coin-r-${i}`)) * 1.25;
      const x = Math.cos(a) * r * 2.1;
      const z = Math.sin(a) * r * 1.7;
      const inside = 1 - r * r;
      const y = inside > 0 ? 0.1 + 1.3 * Math.sqrt(inside) + 0.04 : 0.03;
      d.position.set(x, y, z);
      d.rotation.set((random(`coin-p-${i}`) - 0.5) * 1.6, a, (random(`coin-q-${i}`) - 0.5) * 1.6);
      d.scale.setScalar(0.12 + random(`coin-s-${i}`) * 0.05);
      d.updateMatrix();
      mesh.setMatrixAt(i, d.matrix);
    }
    mesh.instanceMatrix.needsUpdate = true;
  }, []);
  const twinkle = 1 + Math.sin(frame * 1.3) * 0.15;
  return (
    <>
      <mesh rotation={[-Math.PI / 2, 0, 0]} material={paint("#3a2a5c")} scale={30}>
        <circleGeometry args={[1, 24]} />
      </mesh>
      <mesh geometry={SPHERE} material={lit("#c98a2e", 1.05)} position={[0, 0.1, 0]} scale={[2.1, 1.3, 1.7]} />
      <instancedMesh ref={ref} args={[COIN, undefined, n]} material={lit(GOLD, 1.55)} frustumCulled={false} />
      <Block size={[1.1, 0.6, 0.7]} position={[1.75, 0.3, 1.25]} rotation={[0, -0.4, 0]} color="#7a3f52" radius={0.05} />
      <Block size={[1.16, 0.1, 0.76]} position={[1.75, 0.62, 1.25]} rotation={[0, -0.4, 0]} color={GOLD_DARK} radius={0.03} />
      <Shine position={[1.7, 0.75, 1.22]} size={[0.42, 0.16, 0.24]} color={GOLD} power={2.2} />
      <Post radius={0.3} height={0.22} position={[-0.2, 1.58, 0.2]} color={GOLD} roughness={0.3} top={1.15} />
      {[0, 1, 2, 3, 4].map((i) => (
        <Shine key={i} position={[-0.2 + Math.cos(i * 1.257) * 0.33, 1.76, 0.2 + Math.sin(i * 1.257) * 0.33]} size={0.065} color={i % 2 ? "#ff5fa8" : "#6fd3ff"} power={2.4} />
      ))}
      {[[-1.5, 0.75, 1.0, "#6fd3ff"], [0.95, 1.05, 0.85, "#ff5fa8"], [-0.7, 1.2, 1.05, "#7dffb0"], [0.3, 1.45, 0.75, "#6fd3ff"], [-1.9, 0.14, 1.5, "#ff5fa8"]].map(([x, y, z, c], i) => (
        <Shine key={`gem-${i}`} position={[x as number, y as number, z as number]} size={0.13} color={c as string} power={2.2 * twinkle} />
      ))}
      {/* goblets and a sceptre stuck in the heap */}
      <Post radius={0.12} height={0.28} position={[-1.25, 1.05, 0.7]} rotation={[0.2, 0, 0.35]} color={GOLD} roughness={0.3} top={1.5} />
      <Rod from={[0.9, 1.0, 0.3]} to={[1.5, 2.1, 0.1]} radius={0.04} color={GOLD} />
      <Shine position={[1.5, 2.15, 0.1]} size={0.12} color="#ff5fa8" power={2.6} />
      <Halo position={[0, 1.2, 0.4]} radius={4.2} color={GOLD} power={0.5 * twinkle} />
      <LightPool position={[0, 0.03, 0.6]} radius={5} color={GOLD} power={1.5} />
    </>
  );
};

const Tower: React.FC<{ readonly position: Vec3; readonly radius: number; readonly height: number; readonly roof?: string }> = ({ position, radius, height, roof = "#c4558d" }) => (
  <>
    <Post radius={radius} height={height} position={[position[0], position[1] + height / 2, position[2]]} color="#9a8fe6" />
    <Post radius={radius * 1.18} height={0.25} position={[position[0], position[1] + height, position[2]]} color="#b8aef2" />
    <mesh geometry={CONE} material={paint(roof)} position={[position[0], position[1] + height + 0.12 + radius * 1.1, position[2]]} scale={[radius * 1.25, radius * 2.2, radius * 1.25]} />
    <Shine position={[position[0], position[1] + height * 0.72, position[2] + radius]} size={[radius * 0.22, radius * 0.38, 0.03]} color="#ffcf8a" power={3} />
    <Shine position={[position[0], position[1] + height * 0.38, position[2] + radius]} size={[radius * 0.22, radius * 0.38, 0.03]} color="#ffcf8a" power={3} />
  </>
);
/** A castle on a hill under a huge moon: the other thing a sensible man would have asked for. */
export const Castle: React.FC = () => (
  <>
    <Ball size={[9, 2.6, 6]} position={[0, -0.6, 0]} color="#4a3a8a" />
    <Ball size={[5, 1.5, 4]} position={[-6.5, -0.4, 2]} color="#3f2f7a" />
    <Block size={[4.6, 2.6, 2.6]} position={[0, 3, 0]} color="#8a7fe0" radius={0.06} />
    {[-2, -1, 0, 1, 2].map((i) => (
      <Block key={i} size={[0.5, 0.4, 2.7]} position={[i * 0.98, 4.45, 0]} color="#9a8fe6" radius={0.04} />
    ))}
    <Tower position={[-2.5, 1.7, 0.6]} radius={0.75} height={4.4} />
    <Tower position={[2.5, 1.7, 0.6]} radius={0.75} height={3.8} roof="#7c5ad6" />
    <Tower position={[0.3, 4.2, -0.4]} radius={0.62} height={3.4} roof="#e0a04a" />
    <Block size={[1.0, 1.5, 0.1]} position={[0, 2.45, 1.32]} color="#3a2166" radius={0.04} />
    <Shine position={[0, 2.5, 1.36]} size={[0.36, 0.6, 0.03]} color="#ffcf8a" power={2.6} />
    {[-1.4, 1.4].map((x) => (
      <Shine key={x} position={[x, 3.5, 1.32]} size={[0.16, 0.28, 0.03]} color="#ffcf8a" power={3} />
    ))}
    <Rod from={[0.3, 9.1, -0.4]} to={[0.3, 10.1, -0.4]} radius={0.03} color="#efe6ff" />
    <Block size={[0.7, 0.36, 0.03]} position={[0.68, 9.9, -0.4]} color="#ff5fa8" radius={0.01} />
    <mesh position={[3.5, 9.5, -22]} material={lit("#fff1c8", 1.9)}>
      <sphereGeometry args={[6.5, 28, 18]} />
    </mesh>
    <Halo position={[3.5, 9.5, -21]} radius={13} color="#ffd9a0" power={0.5} />
    <LightPool position={[0, 2.0, 2]} radius={4} color="#ffcf8a" power={1} />
  </>
);

const Palm: React.FC<{ readonly position: Vec3; readonly height: number }> = ({ position, height }) => (
  <>
    <Rod from={position} to={[position[0] + 0.3, position[1] + height, position[2]]} radius={0.12} color="#8a5a66" taper={0.6} />
    {[0, 1, 2, 3, 4].map((i) => (
      <Ball key={i} size={[0.95, 0.12, 0.3]} position={[position[0] + 0.3 + Math.cos(i * 1.257) * 0.7, position[1] + height - 0.1, position[2] + Math.sin(i * 1.257) * 0.7]} rotation={[0, -i * 1.257, -0.35]} color="#3f9a94" />
    ))}
  </>
);
/** "I have raised empires": pyramids shoot out of the sand while a crowd cheers. `t` 0 to 1 raises them. The camera stands at about z = 3 and looks towards -Z. */
export const Empire: React.FC<{ readonly t: number; readonly frame: number }> = ({ t, frame }) => {
  const sand = "#d99a6a";
  const rise = (delay: number): number => -1 + Math.min(1, Math.max(0, (t - delay) / 0.55));
  const crowd = [LOOKS.woman, LOOKS.man, LOOKS.kid, LOOKS.elder, LOOKS.girl, LOOKS.boy, LOOKS.stranger, LOOKS.woman, LOOKS.kid];
  return (
    <>
      <color attach="background" args={["#f08a5a"]} />
      <fogExp2 attach="fog" args={["#e8745a", 0.014]} />
      <hemisphereLight args={["#ffd9a0", "#8a3f6a", 2.1]} />
      <directionalLight position={[-8, 10, 6]} color="#ffe2b0" intensity={1.6} />
      <mesh rotation={[-Math.PI / 2, 0, 0]} material={paint(sand)} scale={140}>
        <circleGeometry args={[1, 32]} />
      </mesh>
      <mesh position={[11, 6.5, -70]} material={lit("#fff1c8", 2.2)}>
        <sphereGeometry args={[8, 28, 18]} />
      </mesh>
      <Halo position={[11, 6.5, -68]} radius={20} color="#ffd9a0" power={0.6} />
      {[
        { x: 1.6, z: -16, w: 9, h: 9, d: 0 },
        { x: -6.5, z: -27, w: 8, h: 7.5, d: 0.15 },
        { x: 8, z: -30, w: 9, h: 8.5, d: 0.3 },
      ].map((p, i) => (
        <group key={i} position={[p.x + Math.sin(frame * 2.1 + i) * 0.05 * (t < 0.9 ? 1 : 0), rise(p.d) * p.h, p.z]}>
          <mesh geometry={PYRAMID} material={paint(i === 0 ? "#e8b07a" : "#d99a6a")} position={[0, p.h / 2, 0]} rotation={[0, Math.PI / 4, 0]} scale={[p.w * 0.72, p.h, p.w * 0.72]} />
          <mesh geometry={PYRAMID} material={lit(GOLD, 2.4)} position={[0, p.h * 0.93, 0]} rotation={[0, Math.PI / 4, 0]} scale={[p.w * 0.105, p.h * 0.15, p.w * 0.105]} />
        </group>
      ))}
      {[-2.6, 3.4].map((x, i) => (
        <group key={x} position={[x, rise(0.1 + i * 0.1) * 4.6, -8.5]}>
          <Post radius={0.32} height={4.2} position={[0, 2.1, 0]} color="#e8b07a" top={0.6} />
          <mesh geometry={PYRAMID} material={lit(GOLD, 2.2)} position={[0, 4.4, 0]} rotation={[0, Math.PI / 4, 0]} scale={[0.26, 0.5, 0.26]} />
        </group>
      ))}
      <Palm position={[-3.4, 0, -3.2]} height={3.4} />
      <Palm position={[3.7, 0, -4.4]} height={3.9} />
      <Palm position={[-4.6, 0, -9]} height={2.8} />
      <Ball size={[5, 0.7, 3]} position={[6, -0.2, -2]} color="#e8a878" />
      <Ball size={[6, 0.8, 3]} position={[-6.5, -0.25, -1.5]} color="#cf8a60" />
      {/* tents of the builders */}
      {[[-1.9, -10.5, "#c4558d"], [2.3, -11.5, "#7c5ad6"], [0.4, -12.5, "#3f9a94"]].map(([x, z, c], i) => (
        <mesh key={i} geometry={PYRAMID} material={paint(c as string)} position={[x as number, 0.6, z as number]} rotation={[0, 0.5 + i, 0]} scale={[1.0, 1.2, 1.0]} />
      ))}
      {crowd.map((look, i) => {
        const x = -2.4 + i * 0.6 + (i % 2) * 0.1;
        const hop = Math.abs(Math.sin(frame / 2.6 + i * 1.7)) * 0.16;
        const turn = i === 2 ? 0.5 : i === 6 ? -0.6 : Math.PI + (i - 4) * 0.1;
        return <Figure key={i} look={look} position={[x, 0, -4.6 - (i % 3) * 0.75]} rotationY={turn} pose={{ ...POSES.cheer, bob: hop }} face={FACES.happy} />;
      })}
    </>
  );
};

const Column: React.FC<{ readonly x: number; readonly z: number }> = ({ x, z }) => (
  <>
    <Post radius={0.3} height={5.6} position={[x, 2.8, z]} color="#9a8fe6" />
    <Block size={[0.85, 0.3, 0.85]} position={[x, 0.15, z]} color="#7a6fd0" radius={0.04} />
    <Block size={[0.85, 0.3, 0.85]} position={[x, 5.55, z]} color="#7a6fd0" radius={0.04} />
    <Rod from={[x, 3.0, z + 0.3]} to={[x, 3.35, z + 0.5]} radius={0.04} color={GOLD_DARK} />
    <Shine position={[x, 3.5, z + 0.52]} size={[0.1, 0.17, 0.1]} color="#ffb14a" power={3.4} />
    <Halo position={[x, 3.5, z + 0.6]} radius={0.8} color="#ff9a4a" power={0.6} />
  </>
);
/** Where the king's head is in the throne room. */
export const KING_HEAD: Vec3 = [0, 2.5, -5.75];
/**
 * "I have drowned kings": a throne room filling with water. `level` is the
 * height of the water in metres (2.1 is the king's chin); he sits on his throne at the back.
 */
export const ThroneRoom: React.FC<{ readonly level: number; readonly frame: number }> = ({ level, frame }) => {
  const water = useMemo(() => new MeshStandardMaterial({ color: "#3f8ff0", roughness: 0.25, transparent: true, opacity: 0.72, side: DoubleSide }), []);
  const drift = Math.sin(frame / 8) * 0.12;
  return (
    <>
      <color attach="background" args={["#1a1444"]} />
      <fogExp2 attach="fog" args={["#241a5a", 0.03]} />
      <hemisphereLight args={["#b6c2ff", "#4a2f7a", 2.2]} />
      <pointLight position={[0.5, 4.2, -2.5]} color="#ffcf8a" intensity={42} distance={14} decay={1.5} />
      <Block size={[9, 0.2, 14]} position={[0, -0.1, -2]} color="#5a4aa8" radius={0.02} />
      <Block size={[9, 7, 0.3]} position={[0, 3.5, -7]} color="#6a5ac0" radius={0.02} />
      {[-4.4, 4.4].map((x) => (
        <Block key={x} size={[0.3, 7, 14]} position={[x, 3.5, -2]} color="#5f50b4" radius={0.02} />
      ))}
      <Block size={[1.7, 0.05, 12]} position={[0, 0.02, -1]} color="#c4558d" radius={0.01} />
      {[-2.05, 2.05].map((x) => [-6.3, -3.9].map((z) => <Column key={`${x}-${z}`} x={x} z={z} />))}
      {[-1.28, 1.28].map((x) => (
        <group key={x}>
          <Shine position={[x, 4.5, -6.83]} size={[0.2, 0.75, 0.02]} color="#9fb4ff" power={2.1} />
          <Block size={[0.5, 0.1, 0.16]} position={[x, 3.68, -6.8]} color="#8a7fe0" radius={0.02} />
        </group>
      ))}
      {[-3.15, 3.15].map((x) => (
        <group key={x}>
          <Block size={[1.0, 2.8, 0.06]} position={[x, 3.7, -6.8]} color="#c4558d" radius={0.02} />
          <Block size={[1.0, 0.12, 0.08]} position={[x, 5.1, -6.78]} color={GOLD_DARK} radius={0.02} />
          <Shine position={[x, 3.9, -6.75]} size={[0.2, 0.2, 0.02]} color={GOLD} power={2} />
        </group>
      ))}
      {/* steps and throne */}
      <Block size={[3.4, 0.3, 2.6]} position={[0, 0.15, -5.4]} color="#7a6fd0" radius={0.04} />
      <Block size={[2.6, 0.3, 2]} position={[0, 0.45, -5.6]} color="#8a7fe0" radius={0.04} />
      <Block size={[1.5, 0.55, 1.2]} position={[0, 0.88, -5.8]} color={GOLD_DARK} radius={0.06} />
      <Block size={[1.5, 2.7, 0.3]} position={[0, 2.2, -6.35]} color={GOLD} radius={0.08} />
      <Block size={[1.1, 1.8, 0.1]} position={[0, 2.3, -6.18]} color="#c4558d" radius={0.05} />
      {[-0.78, 0.78].map((x) => (
        <group key={x}>
          <Block size={[0.24, 0.75, 1.1]} position={[x, 1.4, -5.85]} color={GOLD} radius={0.06} />
          <Ball size={0.13} position={[x, 3.62, -6.35]} color={GOLD} roughness={0.3} />
        </group>
      ))}
      <Shine position={[0, 3.72, -6.3]} size={0.14} color="#ff5fa8" power={2.6} />
      {/* the king */}
      <Figure look={{ ...LOOKS.elder, top: "#c4558d", accent: GOLD, accentAs: "collar" }} position={[0, 1.16, -5.75]} pose={{ ...POSES.sit, armLOut: 1.5, armROut: 1.4, armL: 1.6, armR: 1.7, headPitch: -0.28 }} face={{ ...FACES.shocked, eyes: 1.35, brows: -1 }} />
      {/* his crown has floated off */}
      <group position={[-0.95 + drift, level + 0.02, -4.6]} rotation={[0.25, drift, 0.3]}>
        <Post radius={0.24} height={0.16} position={[0, 0.06, 0]} color={GOLD} roughness={0.3} top={1.2} />
        {[0, 1, 2, 3, 4].map((i) => (
          <Shine key={i} position={[Math.cos(i * 1.257) * 0.27, 0.19, Math.sin(i * 1.257) * 0.27]} size={0.045} color={GOLD} power={2.4} />
        ))}
      </group>
      {/* water, and what floats on it */}
      <mesh position={[0, level, -1]} rotation={[-Math.PI / 2, 0, 0]} material={water}>
        <planeGeometry args={[9, 14]} />
      </mesh>
      <LightPool position={[0, level + 0.02, -4.2]} radius={3.6} color="#bfe0ff" power={0.8} />
      <Post radius={0.13} height={0.2} position={[1.25 - drift, level + 0.05, -3.9]} rotation={[0.2, 0, 0.3]} color={GOLD} top={1.5} />
      <Block size={[0.8, 0.1, 0.5]} position={[1.6 - drift, level + 0.02, -2.4]} rotation={[0, 0.5 + drift, 0.05]} color="#b9848a" radius={0.03} />
      {/* a rubber duck, because of course */}
      <group position={[0.75 + drift * 0.6, level + 0.07, -4.75]} rotation={[0, -0.6 + drift, 0]}>
        <Ball size={[0.17, 0.12, 0.13]} color="#ffd76a" />
        <Ball size={0.085} position={[0.1, 0.13, 0]} color="#ffd76a" />
        <Ball size={[0.05, 0.02, 0.04]} position={[0.19, 0.12, 0]} color="#ff8a4a" />
      </group>
      {Array.from({ length: 14 }, (_, i) => {
        const up = ((frame * 0.04 + i * 0.21) % 1) * 0.9;
        return <Shine key={i} position={[Math.sin(i * 2.1) * 0.32, 1.75 + up, -5.32 + Math.cos(i * 1.7) * 0.12]} size={0.025 + (i % 3) * 0.014} color="#e6f3ff" power={2} />;
      })}
    </>
  );
};

const BREAD = "#d98a4a";
const Loaf: React.FC<{ readonly position: Vec3; readonly turn?: number; readonly scale?: number; readonly round?: boolean }> = ({ position, turn = 0, scale = 1, round = false }) => (
  <group position={[position[0], position[1], position[2]]} rotation={[0, turn, 0]} scale={scale}>
    <Ball size={round ? [0.17, 0.11, 0.17] : [0.24, 0.12, 0.13]} position={[0, 0.1, 0]} color={BREAD} roughness={0.7} />
    {(round ? [0] : [-0.09, 0, 0.09]).map((o) => (
      <Ball key={o} size={[0.014, 0.018, round ? 0.12 : 0.085]} position={[o, 0.205, 0]} rotation={[0, 0.5, 0]} color="#f3d2a0" />
    ))}
  </group>
);
const BULBS = ["#ffcf8a", "#ff8fc0", "#8fd0ff", "#9dffb8"] as const;

/**
 * The baker's stall: counter, shelves of bread, a striped awning with a
 * string of lights, lanterns, a sign and a cat. `position` is the middle of
 * the counter on the ground. In its own space the stall is 3.2 long (Z) and
 * its front faces -X; `rotationY` of a quarter turn makes it face +Z.
 */
export const BakeryStall: React.FC<{ readonly position: Vec3; readonly frame: number; readonly rotationY?: number; readonly scale?: number }> = ({ position, frame, rotationY = 0, scale = 1 }) => (
  <group position={[position[0], position[1], position[2]]} rotation={[0, rotationY, 0]} scale={scale}>
    {/* counter */}
    <Block size={[0.7, 0.9, 3.2]} position={[0, 0.45, 0]} color="#8a5a66" radius={0.03} />
    <Block size={[0.76, 0.05, 3.26]} position={[0, 0.92, 0]} color="#b9848a" radius={0.02} />
    <Block size={[0.5, 0.02, 2.9]} position={[-0.02, 0.955, 0]} color="#efe6ff" radius={0.005} />
    {[-1.2, -0.6, 0, 0.6, 1.2].map((z) => (
      <Block key={z} size={[0.03, 0.72, 0.3]} position={[-0.355, 0.45, z]} color="#ff8fb8" radius={0.01} />
    ))}
    {/* back board and shelves */}
    <Block size={[0.08, 1.45, 3.2]} position={[0.34, 1.72, 0]} color="#5a3a52" radius={0.02} />
    {[1.42, 1.95].map((y) => (
      <Block key={y} size={[0.34, 0.04, 3.0]} position={[0.16, y, 0]} color="#b9848a" radius={0.01} />
    ))}
    {[-1.25, -0.8, -0.35, 0.15, 0.6, 1.1].map((z, i) => (
      <Loaf key={`a${z}`} position={[0.14, 1.44, z]} turn={Math.PI / 2 + (i % 2 ? 0.2 : -0.15)} round={i % 3 === 1} />
    ))}
    {[-1.1, -0.55, 0.0, 0.5, 1.0].map((z, i) => (
      <Loaf key={`b${z}`} position={[0.14, 1.97, z]} turn={Math.PI / 2 + (i % 2 ? -0.2 : 0.1)} round={i % 2 === 0} scale={0.95} />
    ))}
    {/* on the counter: loaves, a tray of buns, a jar, a small scale */}
    <Loaf position={[-0.08, 0.96, -1.2]} turn={0.3} scale={1.1} />
    <Loaf position={[-0.05, 0.96, -0.75]} turn={-0.4} round />
    <Loaf position={[0.12, 0.96, -0.95]} turn={1.2} />
    <Block size={[0.42, 0.03, 0.6]} position={[-0.05, 0.98, 0.25]} color="#5a3a52" radius={0.01} />
    {[0, 1, 2, 3, 4, 5].map((i) => (
      <Ball key={i} size={[0.075, 0.06, 0.075]} position={[-0.14 + (i % 2) * 0.17, 1.04, 0.05 + Math.floor(i / 2) * 0.19]} color="#e8a05a" />
    ))}
    <Post radius={0.08} height={0.2} position={[0.1, 1.06, 0.85]} color="#9fd0ff" roughness={0.2} />
    <Post radius={0.085} height={0.03} position={[0.1, 1.17, 0.85]} color="#c4558d" />
    <Block size={[0.26, 0.05, 0.2]} position={[-0.1, 0.98, 1.3]} color={GOLD_DARK} radius={0.01} />
    <Rod from={[-0.1, 1.0, 1.3]} to={[-0.1, 1.22, 1.3]} radius={0.012} color={GOLD_DARK} />
    <Post radius={0.1} height={0.02} position={[-0.1, 1.23, 1.3]} color={GOLD} />
    {/* the cat, asleep on the end of the counter like a loaf */}
    <Ball size={[0.13, 0.085, 0.19]} position={[-0.02, 1.03, -1.42]} color="#3a2a6a" />
    <Ball size={0.075} position={[-0.04, 1.08, -1.24]} color="#3a2a6a" />
    {[-0.04, 0.04].map((o) => (
      <mesh key={o} geometry={CONE} material={paint("#3a2a6a")} position={[-0.04 + o, 1.16, -1.24]} scale={[0.028, 0.06, 0.028]} />
    ))}
    <Rod from={[-0.02, 1.0, -1.6]} to={[-0.2, 1.0, -1.5]} radius={0.018} color="#3a2a6a" />
    {/* posts and awning */}
    {[-1.6, 1.6].map((z) => (
      <Post key={z} radius={0.045} height={2.42} position={[-0.42, 1.21, z]} color="#efe6ff" />
    ))}
    {[-4, -3, -2, -1, 0, 1, 2, 3, 4].map((i) => (
      <group key={i}>
        <Block size={[1.1, 0.045, 0.385]} position={[-0.03, 2.62, i * 0.385]} rotation={[0, 0, 0.36]} color={i % 2 ? "#fff1dd" : "#ff7fb0"} radius={0.01} />
        <Ball size={[0.02, 0.11, 0.19]} position={[-0.56, 2.36, i * 0.385]} color={i % 2 ? "#fff1dd" : "#ff7fb0"} />
      </group>
    ))}
    {Array.from({ length: 13 }, (_, i) => {
      const z = -1.68 + i * 0.28;
      const on = 0.75 + 0.25 * Math.sin(frame / 5 + i * 1.9);
      return <Shine key={i} position={[-0.6, 2.2 - Math.sin((i / 12) * Math.PI) * 0.1, z]} size={0.045} color={BULBS[i % 4]} power={3.2 * on} />;
    })}
    {[-0.85, 0.75].map((z) => (
      <group key={z}>
        <Rod from={[-0.1, 2.58, z]} to={[-0.1, 2.24, z]} radius={0.01} color="#5a3a52" />
        <Post radius={0.085} height={0.04} position={[-0.1, 2.24, z]} color={GOLD_DARK} />
        <Shine position={[-0.1, 2.12, z]} size={[0.085, 0.11, 0.085]} color="#ffcf8a" power={3.6} />
        <Halo position={[-0.1, 2.12, z]} radius={0.75} color="#ffb86a" power={0.55} />
      </group>
    ))}
    <LightPool position={[-0.1, 0.975, 0]} radius={1.5} color="#ffcf8a" power={0.55} />
    <LightPool position={[-1.1, 0.03, 0]} radius={2.6} color="#ffcf8a" power={0.6} />
    {/* the sign: a loaf on a round board, hanging from a bracket on the far corner */}
    <Rod from={[0.35, 3.3, -1.75]} to={[-0.75, 3.3, -1.75]} radius={0.025} color="#2a2550" />
    <Rod from={[-0.45, 3.3, -1.75]} to={[-0.45, 3.02, -1.75]} radius={0.01} color="#2a2550" />
    <Post radius={0.34} height={0.05} position={[-0.45, 2.68, -1.75]} rotation={[Math.PI / 2, 0, 0]} color="#efe6ff" />
    <Post radius={0.36} height={0.03} position={[-0.45, 2.68, -1.75]} rotation={[Math.PI / 2, 0, 0]} color="#c4558d" />
    <Ball size={[0.21, 0.12, 0.04]} position={[-0.45, 2.67, -1.71]} color={BREAD} />
    {[-0.08, 0, 0.08].map((o) => (
      <Ball key={o} size={[0.012, 0.07, 0.012]} position={[-0.45 + o, 2.7, -1.67]} rotation={[0, 0, 0.5]} color="#f3d2a0" />
    ))}
  </group>
);

/**
 * What a baker keeps by the wall behind him: a basket of long loaves, sacks
 * of flour, a churn, crates, a broom and a board with today's loaf on it.
 * `position` is on the ground at the wall; things spread along Z and towards -X.
 */
export const BakerStuff: React.FC<{ readonly position: Vec3 }> = ({ position }) => (
  <group position={[position[0], position[1], position[2]]}>
    <Post radius={0.24} height={0.5} position={[-0.3, 0.25, 0.1]} color="#e0a04a" top={1.2} />
    {[0, 1, 2, 3, 4].map((i) => (
      <Rod key={i} from={[-0.3 + Math.cos(i * 1.3) * 0.08, 0.3, 0.1 + Math.sin(i * 1.3) * 0.08]} to={[-0.3 + Math.cos(i * 1.3) * 0.24, 1.18 + (i % 2) * 0.1, 0.1 + Math.sin(i * 1.3) * 0.24]} radius={0.05} color={BREAD} taper={0.8} />
    ))}
    <Ball size={[0.3, 0.36, 0.26]} position={[-0.12, 0.33, 0.75]} color="#efe2c8" />
    <Ball size={[0.28, 0.32, 0.25]} position={[-0.5, 0.3, 1.05]} color="#e6d6b8" />
    <Ball size={[0.3, 0.2, 0.26]} position={[-0.14, 0.74, 0.8]} rotation={[0, 0, 0.3]} color="#efe2c8" />
    <Ball size={[0.5, 0.015, 0.42]} position={[-0.75, 0.02, 0.85]} color="#fff6e6" />
    <Post radius={0.2} height={0.62} position={[-0.25, 0.31, -0.7]} color="#9fb0e6" roughness={0.4} top={0.75} />
    <Post radius={0.12} height={0.14} position={[-0.25, 0.68, -0.7]} color="#b8c6f2" roughness={0.4} />
    <Block size={[0.6, 0.5, 0.6]} position={[-0.3, 0.25, 1.75]} rotation={[0, 0.2, 0]} color="#8a5a66" radius={0.03} />
    <Block size={[0.46, 0.38, 0.46]} position={[-0.28, 0.69, 1.77]} rotation={[0, -0.3, 0]} color="#b9848a" radius={0.03} />
    <Loaf position={[-0.28, 0.88, 1.77]} turn={0.7} />
    <Rod from={[-0.05, 0, -1.25]} to={[-0.12, 1.5, -1.2]} radius={0.022} color="#b9848a" />
    <Ball size={[0.09, 0.16, 0.16]} position={[-0.05, 0.13, -1.25]} color="#e0a04a" />
    {/* the board leans against the crates and faces up the street */}
    <group position={[-0.95, 0, 2.35]} rotation={[-0.2, 0.25, 0]}>
      <Block size={[0.7, 1.0, 0.05]} position={[0, 0.52, 0]} color="#b9848a" radius={0.02} />
      <Block size={[0.6, 0.86, 0.02]} position={[0, 0.53, 0.03]} color="#2a2550" radius={0.01} />
      <Ball size={[0.17, 0.09, 0.012]} position={[0, 0.72, 0.045]} color={BREAD} />
      {[-0.07, 0, 0.07].map((o) => (
        <Ball key={o} size={[0.01, 0.05, 0.008]} position={[o, 0.74, 0.056]} rotation={[0, 0, 0.5]} color="#f3d2a0" />
      ))}
      {[0.5, 0.41, 0.32].map((y, i) => (
        <Shine key={y} position={[i === 2 ? -0.06 : 0, y, 0.045]} size={[i === 2 ? 0.13 : 0.19, 0.012, 0.004]} color="#fff6e6" power={1.25} />
      ))}
    </group>
  </group>
);

/** Height of the top of the bread table above its foot. */
const TABLE_TOP = 0.56;
/**
 * The little round table in front of the baker: tonight's loaf on a plate,
 * and the old lamp he put next to it because it looked nice.
 * `side` is the unit vector (x, z) towards the viewer; the lamp stands on that side.
 */
export const BreadTable: React.FC<{ readonly position: Vec3; readonly children?: React.ReactNode }> = ({ position, children }) => (
  <group position={[position[0], position[1], position[2]]}>
    <Post radius={0.24} height={0.04} position={[0, 0.02, 0]} color="#5a3a52" />
    <Post radius={0.045} height={TABLE_TOP} position={[0, TABLE_TOP / 2, 0]} color="#5a3a52" />
    <Post radius={0.44} height={0.04} position={[0, TABLE_TOP, 0]} color="#b9848a" />
    <Post radius={0.455} height={0.13} position={[0, TABLE_TOP - 0.06, 0]} color="#ff8fb8" top={0.97} />
    <Post radius={0.445} height={0.012} position={[0, TABLE_TOP + 0.022, 0]} color="#fff1dd" />
    {children}
  </group>
);
/** What stands on the bread table, in its own space: the loaf on its plate. */
export const StarLoaf: React.FC<{ readonly at: readonly [number, number] }> = ({ at }) => (
  <>
    <Post radius={0.2} height={0.025} position={[at[0], TABLE_TOP + 0.04, at[1]]} color="#efe6ff" />
    <Loaf position={[at[0], TABLE_TOP + 0.05, at[1]]} turn={0.5} scale={1.1} />
  </>
);
export const tableTop = (position: Vec3, dx = 0, dz = 0): Vec3 => [position[0] + dx, position[1] + TABLE_TOP + 0.028, position[2] + dz];

/** A round "no entry" sign on a little stand, put in front of the lamp. */
export const KeepOut: React.FC<{ readonly position: Vec3; readonly rotationY?: number; readonly swing?: number }> = ({ position, rotationY = 0, swing = 0 }) => (
  <group position={[position[0], position[1], position[2]]} rotation={[0, rotationY, swing]}>
    <Post radius={0.07} height={0.02} position={[0, 0.01, 0]} color="#efe6ff" />
    <Rod from={[0, 0, 0]} to={[0, 0.2, 0]} radius={0.012} color="#efe6ff" />
    <Post radius={0.15} height={0.02} position={[0, 0.33, 0]} rotation={[Math.PI / 2, 0, 0]} color="#efe6ff" />
    <Post radius={0.128} height={0.024} position={[0, 0.33, 0.002]} rotation={[Math.PI / 2, 0, 0]} color={C_RED} />
    <Shine position={[0, 0.33, 0.016]} size={[0.088, 0.024, 0.004]} color="#ffffff" power={1.5} />
  </group>
);

/** A burst of sparks: a wish being granted. `t` 0 to 1. */
export const Poof: React.FC<{ readonly position: Vec3; readonly t: number; readonly color?: string }> = ({ position, t, color = "#ffe9a8" }) => {
  if (t <= 0 || t >= 1) return null;
  const fade = 1 - t;
  return (
    <>
      {Array.from({ length: 12 }, (_, i) => {
        const a = (i / 12) * Math.PI * 2;
        const r = 0.12 + t * (0.5 + (i % 3) * 0.12);
        return <Shine key={i} position={[position[0] + Math.cos(a) * r * 0.5, position[1] + Math.sin(a) * r, position[2] + Math.cos(a) * r * 0.5]} size={0.03 + fade * 0.03} color={i % 2 ? color : GENIE_VIOLET} power={1 + 3.5 * fade} />;
      })}
      <Halo position={position} radius={0.5 + t * 0.9} color={color} power={1.2 * fade} />
    </>
  );
};
