import { useMemo } from "react";
import { random } from "remotion";
import { AdditiveBlending, BufferAttribute, BufferGeometry, Color, MeshBasicMaterial } from "three";
import { glow, NIGHT } from "../palette";
import { Builder, Glowing } from "./build";

let silhouette: MeshBasicMaterial | null = null;
/** Flat and unlit: the far town is only shapes in the haze. */
const getSilhouette = (): MeshBasicMaterial => {
  silhouette ??= new MeshBasicMaterial({ vertexColors: true });
  return silhouette;
};

let afterglow: MeshBasicMaterial | null = null;
/** Light in the sky itself, behind everything: no haze lies in front of it. */
const getAfterglow = (): MeshBasicMaterial => {
  afterglow ??= new MeshBasicMaterial({
    vertexColors: true,
    transparent: true,
    blending: AdditiveBlending,
    depthWrite: false,
    fog: false,
    toneMapped: false,
  });
  return afterglow;
};

/**
 * The glow of the town on the haze behind it: half an ellipse standing
 * beyond the far end, brightest low in the middle, gone at its rim. The
 * roofs and towers stand out against it.
 */
const buildGlow = (z: number, width: number, height: number, tint: Color): BufferGeometry => {
  const position: number[] = [0, 0, z];
  const color: number[] = [tint.r, tint.g, tint.b];
  const index: number[] = [];
  const steps = 18;
  const rings = [
    { at: 0.3, power: 0.62 },
    { at: 0.62, power: 0.26 },
    { at: 1, power: 0 },
  ];
  for (const ring of rings) {
    for (let i = 0; i <= steps; i++) {
      const a = (Math.PI * i) / steps;
      position.push(Math.cos(a) * width * ring.at, Math.sin(a) * height * ring.at, z);
      color.push(tint.r * ring.power, tint.g * ring.power, tint.b * ring.power);
    }
  }
  for (let i = 0; i < steps; i++) {
    index.push(0, 1 + i, 2 + i);
    for (let ring = 0; ring < rings.length - 1; ring++) {
      const inner = 1 + ring * (steps + 1) + i;
      const outer = inner + steps + 1;
      index.push(inner, outer, outer + 1, inner, outer + 1, inner + 1);
    }
  }
  const g = new BufferGeometry();
  g.setAttribute("position", new BufferAttribute(new Float32Array(position), 3));
  g.setAttribute("color", new BufferAttribute(new Float32Array(color), 3));
  g.setIndex(index);
  g.computeBoundingSphere();
  return g;
};

// From the nearest row to the farthest: each a little paler, as haze does it.
const SHADES = ["#120e30", "#17123a", "#1b1644"] as const;

type Row = {
  /** Middle line of the row and the direction it runs in. */
  readonly along: "x" | "z";
  readonly at: number;
  readonly from: number;
  readonly to: number;
  /** Which way its lit windows look, towards the street: +1 or -1 on the other axis. */
  readonly faces: 1 | -1;
  readonly low: number;
  readonly high: number;
  readonly shade: number;
  /** Share of plots that carry a tower instead of a house. */
  readonly towers: number;
};

const buildSkyline = (seed: string, rows: readonly Row[]): { shapes: BufferGeometry; windows: BufferGeometry } => {
  const shapes = new Builder();
  const windows = new Builder();

  rows.forEach((row, index) => {
    const r = (k: string) => random(`${seed}-${index}-${k}`);
    const tint = SHADES[row.shade];
    let cursor = row.from;
    for (let i = 0; cursor < row.to; i++) {
      const wide = 5 + r(`w-${i}`) * 6;
      const deep = 6 + r(`d-${i}`) * 4;
      const tower = r(`t-${i}`) < row.towers;
      const tall = tower ? row.high * (1.15 + r(`h-${i}`) * 0.5) : row.low + r(`h-${i}`) * (row.high - row.low);
      const footprint = tower ? Math.min(wide, 4.2) : wide;
      const mid = cursor + wide / 2;
      const off = row.at + (r(`o-${i}`) - 0.5) * 4;
      cursor += wide + (r(`g-${i}`) < 0.3 ? 1.5 + r(`gg-${i}`) * 5 : 0.2);

      // Rows that run along X are built as they are; rows along Z are turned a quarter.
      const turn = row.along === "x" ? 0 : Math.PI / 2;
      const x = row.along === "x" ? mid : off;
      const z = row.along === "x" ? off : mid;
      shapes.in([x, 0, z], turn);
      windows.in([x, 0, z], turn);
      shapes.box([footprint, tall, deep], [0, tall / 2, 0], tint, { fade: [1.5, 0.85] });
      const hx = footprint / 2 + 0.3;
      const hz = deep / 2 + 0.3;
      if (tower) {
        const spire = footprint * (0.9 + r(`s-${i}`) * 0.9);
        shapes.cyl(0, hx * 1.3, spire, [0, tall + spire / 2, 0], tint, { detail: 4, open: true, rot: [0, Math.PI / 4, 0] });
      } else if (r(`f-${i}`) < 0.3) {
        // A hall under a steep pyramid.
        const peak = tall + Math.min(footprint, deep) * (0.5 + r(`p-${i}`) * 0.4);
        shapes.faces(
          [
            [
              [-hx, tall, hz],
              [hx, tall, hz],
              [0, peak, 0],
            ],
            [
              [hx, tall, -hz],
              [-hx, tall, -hz],
              [0, peak, 0],
            ],
            [
              [hx, tall, hz],
              [hx, tall, -hz],
              [0, peak, 0],
            ],
            [
              [-hx, tall, -hz],
              [-hx, tall, hz],
              [0, peak, 0],
            ],
          ],
          tint,
        );
      } else {
        const rise = (deep / 2) * (0.7 + r(`p-${i}`) * 0.5);
        shapes.faces(
          [
            [
              [-hx, tall, hz],
              [hx, tall, hz],
              [hx, tall + rise, 0],
              [-hx, tall + rise, 0],
            ],
            [
              [hx, tall, -hz],
              [-hx, tall, -hz],
              [-hx, tall + rise, 0],
              [hx, tall + rise, 0],
            ],
            [
              [hx, tall, hz],
              [hx, tall, -hz],
              [hx, tall + rise, 0],
            ],
            [
              [-hx, tall, -hz],
              [-hx, tall, hz],
              [-hx, tall + rise, 0],
            ],
          ],
          tint,
        );
        if (r(`c-${i}`) < 0.5) {
          shapes.box([0.7, 1.6, 0.7], [(r(`cx-${i}`) - 0.5) * footprint * 0.6, tall + rise * 0.8, 0], tint);
        }
      }

      // A few tiny lit windows on the side that looks at the street.
      const facing = row.faces;
      const lit = Math.floor(r(`n-${i}`) * (tower ? 3 : 4.4));
      for (let k = 0; k < lit; k++) {
        const wx = (r(`wx-${i}-${k}`) - 0.5) * (footprint - 1.4);
        const wy = 1.6 + r(`wy-${i}-${k}`) * (tall - 2.6);
        const warm = glow(r(`wc-${i}-${k}`) < 0.75 ? NIGHT.window : "#ffe2b0", 1.3 + r(`wp-${i}-${k}`) * 0.9);
        windows.plane(0.55, 0.75, [wx, wy, facing * (deep / 2 + 0.12)], warm, {
          rot: [0, facing > 0 ? 0 : Math.PI, 0],
        });
      }
    }
  });
  return { shapes: shapes.build(), windows: windows.build() };
};

/**
 * The town beyond the street: dark shapes of houses and towers with a few
 * tiny lit windows, and the glow of the town on the sky behind the far
 * end. Closes both ends of a street and the gaps between its houses. The
 * street it surrounds runs along Z from `from` down to `to`.
 */
export const Skyline: React.FC<{
  readonly from?: number;
  readonly to?: number;
  /** Changes the shapes. */
  readonly seed?: string;
  /** How far the first row stands from the middle of the street. */
  readonly near?: number;
  /** Colour of the glow on the sky beyond the far end; null for a plain sky. */
  readonly glowColor?: string | null;
}> = ({ from = 12, to = -78, seed = "skyline", near = 21, glowColor = "#c4459c" }) => {
  const built = useMemo(() => {
    const rows: Row[] = [];
    for (const side of [-1, 1] as const) {
      const faces = side === 1 ? -1 : 1;
      rows.push({ along: "z", at: side * near, from: to - 30, to: from + 46, faces, low: 7, high: 12, shade: 0, towers: 0.06 });
      rows.push({ along: "z", at: side * (near + 17), from: to - 30, to: from + 46, faces, low: 11, high: 19, shade: 1, towers: 0.14 });
    }
    rows.push({ along: "x", at: to - 32, from: -near - 26, to: near + 26, faces: 1, low: 8, high: 13, shade: 1, towers: 0.1 });
    rows.push({ along: "x", at: to - 50, from: -near - 26, to: near + 26, faces: 1, low: 12, high: 22, shade: 2, towers: 0.22 });
    rows.push({ along: "x", at: from + 52, from: -near - 26, to: near + 26, faces: -1, low: 8, high: 14, shade: 1, towers: 0.12 });
    return buildSkyline(seed, rows);
  }, [from, to, seed, near]);
  const haze = useMemo(
    () => (glowColor ? buildGlow(to - 66, 130, 64, glow(glowColor, 0.62)) : null),
    [glowColor, to],
  );

  return (
    <>
      <mesh geometry={built.shapes} material={getSilhouette()} />
      <Glowing geometry={built.windows} />
      {haze ? <mesh geometry={haze} material={getAfterglow()} renderOrder={-3} /> : null}
    </>
  );
};
