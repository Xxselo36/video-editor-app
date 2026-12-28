import { useMemo } from "react";
import { random } from "remotion";
import type { Vec3 } from "../CameraRig";
import { glow, NIGHT } from "../palette";
import { Builder, Glowing, nearby, Painted, seenAs, type Spill } from "./build";

/** Where a piece of street furniture stands, and what lights it. */
type Placed = {
  /** The middle of its footprint, on the ground. */
  readonly position?: Vec3;
  /** At 0 it faces +Z. */
  readonly rotationY?: number;
  /** Lamps near it (world coordinates) that warm it. */
  readonly lamps?: readonly Spill[];
};

const ORIGIN: Vec3 = [0, 0, 0];

/** The lamps as the piece sees them; recomputed only when it moves. */
const useLamps = ({ position = ORIGIN, rotationY = 0, lamps }: Placed): Spill[] => {
  const [x, y, z] = position;
  return useMemo(() => (lamps ? nearby(lamps, [x, y, z], rotationY, 1, 3) : []), [lamps, x, y, z, rotationY]);
};

const Stand: React.FC<Placed & { readonly children: React.ReactNode }> = ({
  position = ORIGIN,
  rotationY = 0,
  children,
}) => (
  <group position={[position[0], position[1], position[2]]} rotation={[0, rotationY, 0]}>
    {children}
  </group>
);

/** A park bench of wooden slats, 1.6 m long. */
export const Bench: React.FC<Placed> = (placed) => {
  const lamps = useLamps(placed);
  const geometry = useMemo(() => {
    const wood = seenAs(NIGHT.wood, "wall", 2.2);
    const metal = seenAs(NIGHT.metal, "wall", 2.2);
    const b = new Builder();
    for (const side of [-1, 1]) {
      b.box([0.07, 0.44, 0.07], [side * 0.68, 0.22, 0.2], metal);
      b.box([0.07, 0.9, 0.07], [side * 0.68, 0.45, -0.21], metal, { rot: [-0.13, 0, 0] });
      b.box([0.08, 0.05, 0.52], [side * 0.68, 0.63, 0.02], metal, { round: 0.02 });
    }
    for (const z of [-0.13, 0.03, 0.19]) b.box([1.6, 0.05, 0.14], [0, 0.45, z], wood, { round: 0.02 });
    for (const y of [0.64, 0.82]) {
      b.box([1.6, 0.14, 0.045], [0, y, -0.2 - (y - 0.45) * 0.14], wood, { round: 0.02, rot: [-0.13, 0, 0] });
    }
    return b.build(lamps);
  }, [lamps]);

  return (
    <Stand {...placed}>
      <Painted geometry={geometry} />
    </Stand>
  );
};

/** A litter bin with a domed lid. */
export const Bin: React.FC<Placed> = (placed) => {
  const lamps = useLamps(placed);
  const geometry = useMemo(() => {
    const body = seenAs("#3c4690", "wall", 1.1);
    const metal = seenAs(NIGHT.metal, "wall", 2.2);
    const b = new Builder();
    b.cyl(0.23, 0.23, 0.05, [0, 0.025, 0], metal, { detail: 10, open: true });
    b.cyl(0.27, 0.22, 0.72, [0, 0.41, 0], body, { detail: 10, open: true, fade: [0.8, 1.05] });
    b.cyl(0.3, 0.3, 0.06, [0, 0.78, 0], metal, { detail: 10 });
    b.ball(0.27, [0, 0.8, 0], body, { scale: [1, 0.45, 1] });
    b.ball(0.05, [0, 0.94, 0], metal, { detail: 0 });
    return b.build(lamps);
  }, [lamps]);

  return (
    <Stand {...placed}>
      <Painted geometry={geometry} />
    </Stand>
  );
};

/** A stone tub with a shrub and a few blossoms that glow faintly. */
export const Planter: React.FC<Placed & { readonly seed?: string }> = ({ seed = "planter", ...placed }) => {
  const lamps = useLamps(placed);
  const built = useMemo(() => {
    const r = (k: string) => random(`${seed}-${k}`);
    const stone = seenAs(NIGHT.pavement, "wall", 1.5);
    const b = new Builder();
    const blossoms = new Builder();
    b.box([0.62, 0.46, 0.62], [0, 0.23, 0], stone, { round: 0.05, fade: [0.85, 1.05] });
    b.box([0.7, 0.08, 0.7], [0, 0.46, 0], stone, { round: 0.03 });
    for (let i = 0; i < 3; i++) {
      const a = r(`a-${i}`) * Math.PI * 2;
      const s = 0.24 + r(`s-${i}`) * 0.1;
      const at: Vec3 = [Math.cos(a) * 0.13, 0.6 + i * 0.12, Math.sin(a) * 0.13];
      const leaf = seenAs(NIGHT.foliage[Math.floor(r(`leaf-${i}`) * NIGHT.foliage.length)], "floor", 2.4);
      b.ball(s, at, leaf, { scale: [1, 0.85, 1], fade: [0.7, 1.15], detail: i === 0 ? 1 : 0 });
      for (let k = 0; k < 2; k++) {
        const p = r(`p-${i}-${k}`) * Math.PI * 2;
        const q = 0.3 + r(`q-${i}-${k}`) * 0.9;
        blossoms.ball(
          0.03,
          [at[0] + Math.cos(p) * Math.sin(q) * s, at[1] + Math.cos(q) * s * 0.85, at[2] + Math.sin(p) * Math.sin(q) * s],
          glow("#ffa8e4", 1.7),
          { detail: 0 },
        );
      }
    }
    return { tub: b.build(lamps), blossoms: blossoms.build() };
  }, [lamps, seed]);

  return (
    <Stand {...placed}>
      <Painted geometry={built.tub} />
      <Glowing geometry={built.blossoms} />
    </Stand>
  );
};

/** A picket fence along X, none of its pickets quite like the next. */
export const Fence: React.FC<Placed & { readonly length?: number; readonly seed?: string }> = ({
  length = 4,
  seed = "fence",
  ...placed
}) => {
  const lamps = useLamps(placed);
  const geometry = useMemo(() => {
    const r = (k: string) => random(`${seed}-${k}`);
    const paint = seenAs(NIGHT.trim, "wall", 1.1);
    const b = new Builder();
    const posts = Math.max(2, Math.ceil(length / 1.5) + 1);
    for (let i = 0; i < posts; i++) {
      const x = -length / 2 + (length * i) / (posts - 1);
      b.box([0.11, 1.02, 0.11], [x, 0.51, 0], paint);
      b.ball(0.08, [x, 1.06, 0], paint, { detail: 0 });
    }
    for (const y of [0.3, 0.72]) b.box([length, 0.07, 0.04], [0, y, -0.03], paint);
    const pickets = Math.max(2, Math.round(length / 0.21));
    for (let i = 0; i < pickets; i++) {
      const h = 0.74 + r(`h-${i}`) * 0.12;
      b.box([0.1, h, 0.03], [-length / 2 + (length * (i + 0.5)) / pickets, 0.1 + h / 2, 0.01], paint, {
        rot: [0, 0, (r(`t-${i}`) - 0.5) * 0.07],
      });
    }
    return b.build(lamps);
  }, [lamps, length, seed]);

  return (
    <Stand {...placed}>
      <Painted geometry={geometry} />
    </Stand>
  );
};
