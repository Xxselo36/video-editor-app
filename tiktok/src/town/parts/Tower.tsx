import { useMemo } from "react";
import type { Vec3 } from "../CameraRig";
import { glow, NIGHT } from "../palette";
import { Builder, Glowing, nearby, Painted, Pools, seenAs, type Spill, TILE } from "./build";

const buildTower = (height: number, lamps: readonly Spill[]) => {
  const stone = seenAs(NIGHT.wall[3], "wall", 1.1);
  const trim = seenAs(NIGHT.trim, "wall", 1.2);
  const shade = trim.clone().multiplyScalar(0.4);
  const tiles = seenAs(NIGHT.roof[1], "floor", 1.7);
  const body = new Builder();
  const roof = new Builder(TILE.tiles);
  const lights = new Builder();
  const pools = new Builder();
  const spills: Spill[] = [...lamps];

  // The gate: two piers and a block over the passage, with a lantern hanging in it.
  const gate = 4.3;
  const base = 6.2;
  const half = 3;
  const pier = (half * 2 - 2.7) / 2;
  const foot = seenAs(NIGHT.pavement, "wall", 1.1);
  for (const side of [-1, 1]) {
    const x = side * (half - pier / 2);
    body.box([pier, gate, half * 2], [x, gate / 2, 0], stone, { seg: [1, 4, 4], fade: [1.1, 0.9] });
    body.box([pier + 0.2, 0.5, half * 2 + 0.2], [x, 0.25, 0], foot, { round: 0.05 });
  }
  body.box([half * 2, base - gate + 0.4, half * 2], [0, (base + gate + 0.4) / 2 - 0.2, 0], stone, { seg: [4, 1, 4] });
  body.box([2.7, 0.3, 0.5], [0, gate - 0.15, half - 0.2], trim, { round: 0.05 });
  body.box([half * 2 + 0.3, 0.3, half * 2 + 0.3], [0, base + 0.15, 0], trim, { round: 0.05 });
  body.cyl(0.02, 0.02, 0.7, [0, gate - 0.35, half - 1.4], shade, { detail: 5 });
  lights.box([0.24, 0.34, 0.24], [0, gate - 0.85, half - 1.4], glow(NIGHT.lamp, 4.5));
  spills.push({ at: [0, gate - 0.85, half - 1.4], color: NIGHT.lamp, power: 1.2, reach: 6 });
  pools.pool(7, 9, [0, 0.03, half - 1], glow(NIGHT.lamp, 0.6));

  // The shaft, with narrow windows.
  const shaft = height - base - 3.6;
  const sw = 4.4;
  body.box([sw, shaft, sw], [0, base + shaft / 2, 0], stone, { seg: [3, 6, 3], fade: [1.05, 0.85] });
  const slits = Math.max(1, Math.floor(shaft / 3.4));
  for (let i = 0; i < slits; i++) {
    const y = base + 2 + i * 3.4;
    body.frame(0.56, 1.3, 0.11, 0.1, [0, y, sw / 2], trim);
    if (i % 2 === 0) {
      lights.plane(0.56, 1.3, [0, y, sw / 2 + 0.02], glow(NIGHT.window, 2), { fade: [1.2, 0.8] });
      spills.push({ at: [0, y, sw / 2 + 0.6], color: NIGHT.window, power: 0.5, reach: 2.4 });
    } else {
      body.plane(0.56, 1.3, [0, y, sw / 2 + 0.02], seenAs("#131136"));
    }
  }

  // The clock stage: a glowing face without numbers.
  const stage = base + shaft;
  const cw = 5;
  body.box([cw + 0.3, 0.3, cw + 0.3], [0, stage + 0.15, 0], trim, { round: 0.05 });
  body.box([cw, 3.4, cw], [0, stage + 1.7, 0], stone, { seg: [3, 2, 3] });
  const face: Vec3 = [0, stage + 1.75, cw / 2];
  body.cyl(1.42, 1.42, 0.12, [face[0], face[1], face[2] + 0.02], trim, { rot: [Math.PI / 2, 0, 0], detail: 24 });
  lights.disc(1.24, [face[0], face[1], face[2] + 0.09], glow(NIGHT.window, 2.3), { detail: 24 });
  for (let i = 0; i < 12; i++) {
    const a = (Math.PI * 2 * i) / 12;
    const long = i % 3 === 0;
    const out = long ? 1.03 : 1.1;
    body.plane(0.07, long ? 0.3 : 0.16, [face[0] + Math.sin(a) * out, face[1] + Math.cos(a) * out, face[2] + 0.1], shade, {
      rot: [0, 0, -a],
    });
  }
  body.plane(0.09, 0.95, [face[0] + 0.3, face[1] + 0.33, face[2] + 0.105], shade, { rot: [0, 0, -0.74] });
  body.plane(0.11, 0.62, [face[0] - 0.24, face[1] + 0.14, face[2] + 0.105], shade, { rot: [0, 0, 1.05] });
  spills.push({ at: [0, face[1], face[2] + 1.6], color: NIGHT.window, power: 0.7, reach: 5 });

  // The pointed roof.
  const eave = stage + 3.4;
  const rise = 5.4;
  const reach = cw / 2 + 0.45;
  roof.box([reach * 2, 0.16, reach * 2], [0, eave + 0.02, 0], trim);
  roof.faces(
    [
      [
        [-reach, eave + 0.1, reach],
        [reach, eave + 0.1, reach],
        [0, eave + rise, 0],
      ],
      [
        [reach, eave + 0.1, -reach],
        [-reach, eave + 0.1, -reach],
        [0, eave + rise, 0],
      ],
      [
        [reach, eave + 0.1, reach],
        [reach, eave + 0.1, -reach],
        [0, eave + rise, 0],
      ],
      [
        [-reach, eave + 0.1, -reach],
        [-reach, eave + 0.1, reach],
        [0, eave + rise, 0],
      ],
    ],
    tiles,
    { map: true },
  );
  roof.ball(0.22, [0, eave + rise + 0.1, 0], trim);
  roof.cyl(0.02, 0.05, 1.3, [0, eave + rise + 0.8, 0], trim, { detail: 5 });

  return { body: body.build(spills), roof: roof.build(spills), lights: lights.build(), pools: pools.build() };
};

/**
 * The town's gate tower, to stand where a street ends: a passage with a
 * lantern, lit slits and a glowing clock face without numbers under a
 * pointed roof.
 */
export const Tower: React.FC<{
  /** The middle of its footprint (6 m square), on the ground. */
  readonly position?: Vec3;
  /** At 0 the clock faces +Z. */
  readonly rotationY?: number;
  /** Up to the eaves of the pointed roof. */
  readonly height?: number;
  /** Lamps near it (world coordinates) that warm its walls. */
  readonly lamps?: readonly Spill[];
  /** Draw what glows mirrored under the ground too, for a wet road in front. */
  readonly mirror?: boolean;
}> = ({ position = [0, 0, 0], rotationY = 0, height = 19, lamps, mirror = false }) => {
  const [x, y, z] = position;
  const built = useMemo(
    () => buildTower(height, lamps ? nearby(lamps, [x, y, z], rotationY) : []),
    [height, lamps, x, y, z, rotationY],
  );

  return (
    <group position={[x, y, z]} rotation={[0, rotationY, 0]}>
      <Painted geometry={built.body} />
      <Painted geometry={built.roof} finish="tiles" />
      <Glowing geometry={built.lights} mirror={mirror ? 1.3 : undefined} />
      <Pools geometry={built.pools} />
    </group>
  );
};
