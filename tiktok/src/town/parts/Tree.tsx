import { useMemo } from "react";
import { random } from "remotion";
import { Color } from "three";
import type { Vec3 } from "../CameraRig";
import { NIGHT } from "../palette";
import { Builder, nearby, Painted, seenAs, type Spill } from "./build";

// Crowns in two families of NIGHT.foliage: the main lump takes the first colour.
// Lamp light is orange and would turn every crown salmon; `light` is what it
// is bent towards on the leaves, so a violet tree stays violet under a lamp.
const VIOLET = { leaves: [NIGHT.foliage[3], NIGHT.foliage[0], NIGHT.foliage[3], NIGHT.foliage[1]], light: "#a996ff" } as const;
const PINK = { leaves: [NIGHT.foliage[2], NIGHT.foliage[1], NIGHT.foliage[2], NIGHT.foliage[0]], light: "#ff9fd4" } as const;

const buildTree = (seed: string, lamps: readonly Spill[]) => {
  const r = (k: string) => random(`${seed}-${k}`);
  const b = new Builder();
  const bark = seenAs(NIGHT.wood, "wall", 1.5);

  // A trunk in two pieces that lean against each other.
  const height = 2.3 + r("height") * 0.8;
  const lean = 0.05 + r("lean") * 0.09;
  const turn = r("turn") * Math.PI * 2;
  // Turning by [a, 0, c] tips an upright stick towards [-c, 1, a].
  const bend: Vec3 = [Math.cos(turn) * lean, 0, Math.sin(turn) * lean];
  const back: Vec3 = [-bend[0] * 1.3, 0, -bend[2] * 1.3];
  const knee = height * 0.55;
  const rest = height - knee;
  const kneeAt: Vec3 = [-bend[2] * knee, knee, bend[0] * knee];
  const top: Vec3 = [kneeAt[0] - back[2] * rest, height, kneeAt[2] + back[0] * rest];
  b.cyl(0.13, 0.19, knee + 0.08, [kneeAt[0] / 2, knee / 2, kneeAt[2] / 2], bark, { rot: bend, detail: 6, open: true });
  b.cyl(0.09, 0.13, rest + 0.2, [(kneeAt[0] + top[0]) / 2, (knee + height) / 2, (kneeAt[2] + top[2]) / 2], bark, {
    rot: back,
    detail: 6,
    open: true,
  });

  // The crown: one big lump and a ring of smaller ones. A tree is violet or pink, with a lump or two of the other.
  const family = r("hue") < 0.45 ? VIOLET : PINK;
  const leaf = (i: number) => seenAs(family.leaves[i % family.leaves.length], "floor", 2.6);
  const trunk = b.build(lamps);
  const size = 1.2 + r("size") * 0.3;
  b.ball(size, [top[0], top[1] + size * 0.62, top[2]], leaf(0), { scale: [1, 0.84, 1], fade: [0.7, 1.15], detail: 3 });
  const lumps = 4 + Math.floor(r("lumps") * 2);
  for (let i = 0; i < lumps; i++) {
    const a = turn + (Math.PI * 2 * i) / lumps + (r(`a-${i}`) - 0.5) * 0.7;
    const reach = size * (0.62 + r(`d-${i}`) * 0.22);
    const s = size * (0.5 + r(`s-${i}`) * 0.22);
    b.ball(
      s,
      [top[0] + Math.cos(a) * reach, top[1] + size * (0.2 + r(`y-${i}`) * 0.55), top[2] + Math.sin(a) * reach],
      leaf(1 + (i % 2)),
      { scale: [1, 0.86, 1], fade: [0.7, 1.15], detail: 2 },
    );
  }
  const tinted = lamps.map((s) => ({
    ...s,
    color: `#${new Color(s.color).lerp(new Color(family.light), 0.7).getHexString()}`,
  }));
  return { trunk, crown: b.build(tinted) };
};

/** A street tree: a crooked trunk under a lumpy violet and pink crown. */
export const Tree: React.FC<{
  /** The foot of the trunk. */
  readonly position?: Vec3;
  /** 1 is about 5 m tall. */
  readonly scale?: number;
  /** Changes its shape and colours. */
  readonly seed?: string;
  /** Lamps near it (world coordinates) that warm its crown. */
  readonly lamps?: readonly Spill[];
}> = ({ position = [0, 0, 0], scale = 1, seed = "tree", lamps }) => {
  const [x, y, z] = position;
  const built = useMemo(
    () => buildTree(seed, lamps ? nearby(lamps, [x, y, z], 0, scale) : []),
    [seed, lamps, x, y, z, scale],
  );

  return (
    <group position={[x, y, z]} scale={scale}>
      <Painted geometry={built.trunk} />
      <Painted geometry={built.crown} />
    </group>
  );
};
