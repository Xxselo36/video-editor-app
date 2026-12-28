import { useMemo } from "react";
import { random } from "remotion";
import { BufferAttribute, BufferGeometry, type Color } from "three";
import type { Vec3 } from "../CameraRig";
import { glow, NIGHT } from "../palette";
import { additive, bakeLight, Builder, paint, Painted, seenAs, type Spill, TILE } from "./build";

/** Half the width of the road, the height of the pavement and where the pavement ends. */
export const ROAD = 3;
export const KERB = 0.15;
const EDGE = 5.7;
/** The road goes on this far behind the start of the street, so a camera can stand back. */
export const LEAD = 14;
/** The street that crosses at the far end: how far it reaches beyond `to`, its near pavement, its half length. */
export const CROSSING = 8.4;
const CORNER = 2.4;
const WIDE = 60;
const LAND = 170;

/** A fake light over the street: baked into road and pavements, and mirrored in the wet road if it leaves a streak. */
export type GroundLight = Spill & {
  /** 0 to 1: how much of a streak it leaves in the wet road. */
  readonly streak?: number;
};

type Rgba = readonly [number, number, number, number];

const smooth = (a: number, b: number, x: number): number => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

/** Collects sheets of ground: grids of corners, each with a colour, a place in the texture and, later, baked light. */
class Sheets {
  private readonly position: number[] = [];
  private readonly normal: number[] = [];
  private readonly color: number[] = [];
  private readonly uv: number[] = [];
  private readonly index: number[] = [];

  /** A grid of `nu` by `nv` cells over the surface `point(u, v)`, u and v from 0 to 1, that faces `normal`. */
  add(
    nu: number,
    nv: number,
    point: (u: number, v: number) => Vec3,
    normal: Vec3,
    tint: (p: Vec3) => Rgba,
    layout: (p: Vec3) => readonly [number, number],
  ): this {
    const base = this.position.length / 3;
    for (let j = 0; j <= nv; j++) {
      for (let i = 0; i <= nu; i++) {
        const p = point(i / nu, j / nv);
        this.position.push(p[0], p[1], p[2]);
        this.normal.push(normal[0], normal[1], normal[2]);
        this.color.push(...tint(p));
        this.uv.push(...layout(p));
      }
    }
    // Which way round the corners go, so that the cells face along the normal.
    const a = point(0, 0);
    const b = point(1, 0);
    const c = point(0, 1);
    const ux = b[0] - a[0];
    const uy = b[1] - a[1];
    const uz = b[2] - a[2];
    const vx = c[0] - a[0];
    const vy = c[1] - a[1];
    const vz = c[2] - a[2];
    const along = (uy * vz - uz * vy) * normal[0] + (uz * vx - ux * vz) * normal[1] + (ux * vy - uy * vx) * normal[2];
    for (let j = 0; j < nv; j++) {
      for (let i = 0; i < nu; i++) {
        const p = base + j * (nu + 1) + i;
        const q = p + nu + 1;
        if (along > 0) this.index.push(p, p + 1, q, p + 1, q + 1, q);
        else this.index.push(p, q, p + 1, p + 1, q, q + 1);
      }
    }
    return this;
  }

  /**
   * The finished geometry with the light of `lights` baked in, `gain` times
   * as strong; standing water (alpha 1) gives back `shine` times more of it.
   */
  build(lights: readonly Spill[], gain: number, shine = 0): BufferGeometry {
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(new Float32Array(this.position), 3));
    g.setAttribute("normal", new BufferAttribute(new Float32Array(this.normal), 3));
    g.setAttribute("color", new BufferAttribute(new Float32Array(this.color), 4));
    g.setAttribute("uv", new BufferAttribute(new Float32Array(this.uv), 2));
    g.setIndex(this.index);
    const lit = bakeLight(g, lights).map((v, i) => v * gain * (1 + shine * this.color[Math.floor(i / 3) * 4 + 3] ** 3));
    g.setAttribute("lit", new BufferAttribute(lit, 3));
    g.computeBoundingSphere();
    return g;
  }
}

const UP: Vec3 = [0, 1, 0];
const PLAIN = () => [0.3, 0.3] as const;
const solid = (c: Color): (() => Rgba) => {
  const rgba: Rgba = [c.r, c.g, c.b, 1];
  return () => rgba;
};

/**
 * The road: wet cobbles. Its alpha is not how solid it is but how wet:
 * damp everywhere, standing water in the puddles. The paint turns that
 * into a mirror (see `paint("wet")`).
 */
const buildRoad = (seed: string, from: number, to: number, lights: readonly Spill[]): BufferGeometry => {
  const tone = seenAs(NIGHT.road, "floor", 1.7);
  const puddles = Array.from({ length: Math.round((from - to) / 5) }, (_, i) => {
    const r = (k: string) => random(`${seed}-puddle-${k}-${i}`);
    const gutter = r("where") < 0.5;
    return {
      x: gutter ? (r("side") < 0.5 ? -1 : 1) * (1.7 + r("x") * 0.8) : (r("x") - 0.5) * 3.4,
      z: to + r("z") * (from - to + 8),
      rx: 0.6 + r("rx") * 0.7,
      rz: 1.3 + r("rz") * 2.4,
      phase: r("phase") * 6.28,
    };
  });
  const water = (x: number, z: number): number => {
    let v = 0;
    for (const p of puddles) {
      if (Math.abs(z - p.z) > p.rz * 1.6) continue;
      const wobble = 0.2 * Math.sin(x * 3.1 + p.phase) * Math.sin(z * 2.3 + p.phase * 1.7);
      v = Math.max(v, smooth(1.05, 0.6, Math.hypot((x - p.x) / p.rx, (z - p.z) / p.rz) + wobble));
    }
    return v;
  };
  const tint = (p: Vec3): Rgba => {
    const puddle = water(p[0], p[2]);
    const gutter = smooth(2.1, 3, Math.abs(p[0]));
    // Darker along the kerbs where the water runs, and in the puddles.
    const k = (1 - 0.3 * gutter) * (1 - 0.36 * puddle);
    return [tone.r * k, tone.g * k, tone.b * k, Math.min(1, 0.3 + 0.12 * gutter + 0.7 * puddle)];
  };
  const dry = (): Rgba => [tone.r, tone.g, tone.b, 0.3];
  const layout = (p: Vec3) => [p[0] / TILE.wet[0], p[2] / TILE.wet[1]] as const;

  const near = from + LEAD;
  const far = to - CORNER;
  return new Sheets()
    .add(18, Math.ceil((near - far) / 0.5), (u, v) => [-ROAD + 2 * ROAD * u, 0, far + (near - far) * v], UP, tint, layout)
    .add(80, 6, (u, v) => [-WIDE + 2 * WIDE * u, 0, to - CROSSING + (CROSSING - CORNER) * v], UP, dry, layout)
    .build(lights, 5, 0.6);
};

/** Pavements and kerbs, as sheets fine enough to take the pools of the lamps. */
const buildPaving = (from: number, to: number, lights: readonly Spill[]): BufferGeometry => {
  const slab = solid(seenAs(NIGHT.pavement, "floor", 1.25));
  const kerb = solid(seenAs(NIGHT.pavement, "floor", 1.9));
  const layout = (p: Vec3) => [p[0] / TILE.slabs[0], p[2] / TILE.slabs[1]] as const;
  const stones = (p: Vec3) => [0.25, p[2] / TILE.slabs[1]] as const;
  const near = from + LEAD;
  const far = to - CORNER;
  const rows = Math.ceil((near - far) / 0.6);
  const sheets = new Sheets();
  for (const side of [-1, 1]) {
    /** A strip beside the road, from (x0, y0) to (x1, y1) and all along the street. */
    const along =
      (x0: number, y0: number, x1: number, y1: number) =>
      (u: number, v: number): Vec3 => [side * (x0 + (x1 - x0) * u), y0 + (y1 - y0) * u, far + (near - far) * v];
    // The face of the kerb, the kerb stones (a joint every metre), the pavement.
    sheets.add(1, rows, along(ROAD, 0, ROAD, KERB), [-side, 0, 0], kerb, stones);
    sheets.add(1, rows, along(ROAD, KERB, ROAD + 0.28, KERB), UP, kerb, stones);
    sheets.add(5, rows, along(ROAD + 0.28, KERB, EDGE, KERB), UP, slab, layout);
    // Round the corner, along the street that crosses.
    sheets.add(28, 2, (u, v) => [side * (EDGE + (WIDE - EDGE) * u), KERB, far + CORNER * v], UP, slab, layout);
    sheets.add(30, 1, (u, v) => [side * (ROAD + (WIDE - ROAD) * u), KERB * v, far], [0, 0, -1], kerb, PLAIN);
  }
  const across = to - CROSSING;
  sheets.add(80, 2, (u, v) => [-WIDE + 2 * WIDE * u, KERB, across - 2.6 + 2.6 * v], UP, slab, layout);
  sheets.add(80, 1, (u, v) => [-WIDE + 2 * WIDE * u, KERB * (1 - v), across], [0, 0, 1], kerb, PLAIN);
  return sheets.build(lights, 1.5);
};

/** Everything that is neither road nor pavement: yards and the land beyond both ends; and the manholes. */
const buildEarth = (seed: string, from: number, to: number): BufferGeometry => {
  const b = new Builder();
  const soil = seenAs(NIGHT.ground, "floor", 1.3);
  const near = from + LEAD;
  const land = (x0: number, x1: number, z0: number, z1: number) =>
    b.plane(x1 - x0, z1 - z0, [(x0 + x1) / 2, KERB, (z0 + z1) / 2], soil, { rot: [-Math.PI / 2, 0, 0] });
  land(EDGE, LAND, to, near);
  land(-LAND, -EDGE, to, near);
  land(WIDE, LAND, to - CROSSING - 2.6, to);
  land(-LAND, -WIDE, to - CROSSING - 2.6, to);
  land(-LAND, LAND, to - CROSSING - 2.6 - LAND, to - CROSSING - 2.6);
  land(-LAND, LAND, near, near + 120);
  const iron = seenAs(NIGHT.metal, "floor", 1.5);
  for (let i = 0; i < Math.round((from - to) / 28); i++) {
    const x = (random(`${seed}-manhole-x-${i}`) - 0.5) * 3;
    const z = from - 9 - i * 28 - random(`${seed}-manhole-z-${i}`) * 8;
    b.cyl(0.4, 0.4, 0.016, [x, 0.008, z], iron, { detail: 14 });
    b.cyl(0.3, 0.3, 0.022, [x, 0.011, z], iron.clone().multiplyScalar(1.5), { detail: 14 });
  }
  return b.build();
};

/**
 * What the wet road shows of a light: a soft streak under the ground that is
 * brightest where a mirror would show the light itself and runs out
 * towards the viewer.
 */
const buildStreaks = (lights: readonly GroundLight[]): BufferGeometry | null => {
  const b = new Builder();
  for (const light of lights) {
    const streak = light.streak ?? 0;
    if (streak <= 0) continue;
    const [x, y, z] = light.at;
    const tint = glow(light.color, 1.15 * (light.power ?? 1) * streak);
    b.cyl(0.05, 0.3, y * 0.8, [x, -y * 0.6, z], tint, { fade: [1, 0], detail: 8, open: true });
    b.cyl(0.3, 0.04, y * 2.2, [x, -y * 2.1, z], tint, { fade: [0, 1], detail: 8, open: true });
  }
  return b.empty ? null : b.build();
};

const NONE: readonly GroundLight[] = [];

/**
 * The ground of a street that runs along Z from `from` down to `to`: a wet
 * cobbled road 6 m wide, pavements with kerbs on both sides, yards behind
 * them, and a street crossing at the far end.
 */
export const Ground: React.FC<{
  readonly from?: number;
  readonly to?: number;
  /** Changes where the puddles lie. */
  readonly seed?: string;
  /** The lights over the street: lamps, lit windows, lanterns (world coordinates). */
  readonly lights?: readonly GroundLight[];
}> = ({ from = 12, to = -78, seed = "ground", lights = NONE }) => {
  const built = useMemo(
    () => ({
      road: buildRoad(seed, from, to, lights),
      paving: buildPaving(from, to, lights),
      earth: buildEarth(seed, from, to),
      streaks: buildStreaks(lights),
    }),
    [seed, from, to, lights],
  );

  return (
    <>
      <mesh geometry={built.road} material={paint("wet")} renderOrder={-1} />
      <Painted geometry={built.paving} finish="slabs" />
      <Painted geometry={built.earth} />
      {built.streaks ? <mesh geometry={built.streaks} material={additive("shaft")} renderOrder={-2} /> : null}
    </>
  );
};
