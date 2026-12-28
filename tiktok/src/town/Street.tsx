import { useMemo } from "react";
import { random } from "remotion";
import type { Vec3 } from "./CameraRig";
import { glow, NIGHT } from "./palette";
import { Builder, Glowing, Painted, seenAs, type Spill } from "./parts/build";
import { Bench, Bin, Fence, Planter } from "./parts/Furniture";
import { CROSSING, Ground, type GroundLight, KERB, LEAD } from "./parts/Ground";
import { House, houseFront, type HouseSpec, type Opening, type RoofKind } from "./parts/House";
import { Lamp, LAMP_BULB } from "./parts/Lamp";
import { Skyline } from "./parts/Skyline";
import { Tower } from "./parts/Tower";
import { Tree } from "./parts/Tree";

// The light of the lamps as it lies on the ground: redder than the bulb, so that it turns the violet stone rose instead of grey.
const POOL = "#ff86a4";

/** The street starts here and runs towards negative Z. */
export const STREET_START = 12;
/** Distance of the house fronts from the middle of the road. */
const FRONT = 5.3;

export type PlannedHouse = HouseSpec & {
  readonly position: Vec3;
  readonly rotationY: number;
  /** -1: left of the road (x < 0), 1: right of it, 0: across the far end or behind the start. */
  readonly side: -1 | 0 | 1;
  /** Whether its left and right side wall (seen from its front) stand free. */
  readonly open: readonly [boolean, boolean];
  /** The windows and the door of its front, with their centres in world coordinates. */
  readonly openings: readonly (Opening & { readonly at: Vec3 })[];
};

export type PlannedLamp = {
  readonly position: Vec3;
  readonly rotationY: number;
  readonly lean: number;
  /** Where its bulb hangs. */
  readonly bulb: Vec3;
};

type Spot = { readonly position: Vec3; readonly rotationY: number; readonly seed: string };

/** Where everything in a street stands. Shots use it to find a lamp, a door or a lit window. */
export type StreetPlan = {
  readonly houses: readonly PlannedHouse[];
  readonly lamps: readonly PlannedLamp[];
  readonly trees: readonly (Spot & { readonly scale: number })[];
  readonly benches: readonly Spot[];
  readonly bins: readonly Spot[];
  readonly planters: readonly Spot[];
  readonly fences: readonly (Spot & { readonly length: number })[];
  /** Strings of small lights across the street, from one house front to the other. */
  readonly garlands: readonly { readonly from: Vec3; readonly to: Vec3; readonly sag: number }[];
  /** The foot of the gate tower that closes the far end. */
  readonly tower: Vec3;
};

const plannedHouse = (
  spec: HouseSpec,
  side: -1 | 0 | 1,
  position: Vec3,
  rotationY: number,
  open: readonly [boolean, boolean],
): PlannedHouse => ({
  ...spec,
  side,
  position,
  rotationY,
  open,
  openings: houseFront(spec).map((o) => ({
    ...o,
    at: [
      position[0] + o.x * Math.cos(rotationY) + (spec.depth / 2) * Math.sin(rotationY),
      position[1] + o.y,
      position[2] - o.x * Math.sin(rotationY) + (spec.depth / 2) * Math.cos(rotationY),
    ],
  })),
});

/** Lays out a street: the same seed, length and share of lit windows always give the same street. */
export const planStreet = (seed = "street", length = 90, lit = 0.4): StreetPlan => {
  const r = (k: string) => random(`${seed}-${k}`);
  const end = STREET_START - length;
  const colours = NIGHT.wall.length;
  const houses: PlannedHouse[] = [];
  const fences: (Spot & { length: number })[] = [];
  const trees: (Spot & { scale: number })[] = [];
  const planters: Spot[] = [];
  const benches: Spot[] = [];
  const bins: Spot[] = [];

  const spec = (k: string, width: number, colour: number, share: number): HouseSpec => {
    const floors = r(`floors-${k}`) < 0.45 ? 2 : 3;
    const kind = r(`roof-${k}`);
    const roof: RoofKind = kind < 0.58 ? "gable" : kind < 0.82 ? "hip" : "flat";
    return {
      width,
      depth: 7 + r(`depth-${k}`) * 2.5,
      height: floors * (2.7 + r(`height-${k}`) * 0.3),
      roof,
      color: colour,
      lit: Math.min(1, share * (0.35 + r(`lit-${k}`) * 1.5)),
      door: true,
      chimney: r(`chimney-${k}`) < 0.8,
      seed: `${seed}-house-${k}`,
    };
  };

  // Two rows of houses, each facing the road. Some stand wall to wall,
  // some leave an alley, some a garden with a fence and a tree.
  for (const side of [-1, 1] as const) {
    let z = STREET_START + 1 + r(`start-${side}`) * 2;
    let colour = Math.floor(r(`colour-${side}`) * colours);
    // Whether the wall towards the start of the street stands free.
    let free = true;
    for (let i = 0; z > end + 2.5; i++) {
      const k = `${side}-${i}`;
      const room = z - end;
      const wish = 5.6 + r(`width-${k}`) * 3.2;
      const width = room - wish < 4.5 ? room : wish;
      colour = (colour + 1 + Math.floor(r(`colour-${k}`) * (colours - 1))) % colours;
      const s = spec(k, width, colour, lit);
      const front = FRONT + r(`setback-${k}`) * 0.4;
      const gap = r(`gap-${k}`);
      const last = z - width < end + 10;
      const garden = !last && gap > 0.8;
      // Its far wall is seen across a garden and where the row ends.
      const far = garden || z - width <= end + 2.5;
      houses.push(
        plannedHouse(
          s,
          side,
          [side * (front + s.depth / 2), KERB, z - width / 2],
          (-side * Math.PI) / 2,
          side < 0 ? [free, far] : [far, free],
        ),
      );
      z -= width;
      free = garden;
      if (last) continue;
      if (garden) {
        const plot = 3.4 + r(`garden-${k}`) * 1.6;
        fences.push({
          position: [side * (FRONT + 0.15), KERB, z - plot / 2],
          rotationY: (-side * Math.PI) / 2,
          length: plot,
          seed: `${seed}-fence-${k}`,
        });
        trees.push({
          position: [side * (FRONT + 2.4 + r(`garden-x-${k}`) * 1.4), KERB, z - plot / 2],
          rotationY: 0,
          scale: 1.15 + r(`garden-s-${k}`) * 0.3,
          seed: `${seed}-garden-${k}`,
        });
        z -= plot;
      } else if (gap > 0.58) {
        z -= 0.9 + r(`alley-${k}`) * 0.5;
      } else {
        z -= 0.04;
      }
    }
  }

  // Across the far end, beyond the crossing street: the gate tower between two houses on either side.
  const across = end - CROSSING - 2.6;
  const tower: Vec3 = [0.4, KERB, across - 3];
  for (const side of [-1, 1] as const) {
    let x = tower[0] + side * 3.25;
    for (let i = 0; i < 2; i++) {
      const k = `end-${side}-${i}`;
      const width = 7 + r(`width-${k}`) * 3;
      const s = spec(k, width, (i * 2 + (side > 0 ? 1 : 3)) % colours, lit);
      const outer = i === 1;
      houses.push(
        plannedHouse(
          s,
          0,
          [x + (side * width) / 2, KERB, across - s.depth / 2 - r(`setback-${k}`) * 0.5],
          0,
          side < 0 ? [outer, false] : [false, outer],
        ),
      );
      x += side * (width + 0.05);
    }
  }

  // Behind the start, where the road ends: a row of houses that looks down the street, so a shot back that way is closed too.
  const behind = STREET_START + LEAD + 0.6;
  for (let i = 0, x = -17 - r("back-start") * 2; x < 16; i++) {
    const k = `back-${i}`;
    const width = 6.5 + r(`width-${k}`) * 3;
    const s = spec(k, width, (i * 2 + 1) % colours, lit);
    houses.push(
      plannedHouse(
        s,
        0,
        [x + width / 2, KERB, behind + s.depth / 2 + r(`setback-${k}`) * 0.5],
        Math.PI,
        [x + width >= 16, i === 0],
      ),
    );
    x += width + 0.05;
  }

  const doorNear = (side: number, z: number, within: number): boolean =>
    houses.some(
      (h) => h.side === side && h.openings.some((o) => o.kind !== "window" && Math.abs(o.at[2] - z) < within + o.w / 2),
    );

  // Lamps on both pavements, the two sides out of step; trees between them; a bench or a bin by some.
  const lamps: PlannedLamp[] = [];
  for (const side of [-1, 1] as const) {
    for (let i = 0, z0 = STREET_START - (side < 0 ? 5 : 11); z0 > end + 3; i++, z0 -= 12) {
      const k = `${side}-${i}`;
      const z = z0 + (r(`lamp-z-${k}`) - 0.5) * 1.4;
      const x = side * 3.62;
      lamps.push({
        position: [x, KERB, z],
        rotationY: side < 0 ? 0 : Math.PI,
        lean: (r(`lamp-lean-${k}`) - 0.5) * 0.07,
        bulb: [x - side * LAMP_BULB[0], KERB + LAMP_BULB[1], z],
      });
      const what = r(`lamp-extra-${k}`);
      if (what < 0.4 && !doorNear(side, z + 2.3, 1.2)) {
        benches.push({ position: [side * 4.82, KERB, z + 2.3], rotationY: (-side * Math.PI) / 2, seed: k });
      } else if (what > 0.62) {
        bins.push({ position: [side * 4.0, KERB, z - 1.1], rotationY: r(`bin-${k}`) * 6, seed: k });
      }
      if (r(`tree-${k}`) < 0.72 && z - 6 > end + 4) {
        trees.push({
          position: [side * 3.58, KERB, z - 6 + (r(`tree-z-${k}`) - 0.5) * 2.4],
          rotationY: 0,
          scale: 0.82 + r(`tree-s-${k}`) * 0.14,
          seed: `${seed}-tree-${k}`,
        });
      }
    }
  }

  // A tub of flowers beside some doors.
  for (const h of houses) {
    const door = h.openings.find((o) => o.kind === "door");
    if (!door || h.side === 0 || r(`tub-${h.seed}`) > 0.55) continue;
    const along = r(`tub-side-${h.seed}`) < 0.5 ? -1.32 : 1.32;
    planters.push({
      position: [door.at[0] - h.side * 0.42, KERB, door.at[2] + along],
      rotationY: r(`tub-turn-${h.seed}`),
      seed: `${h.seed}-tub`,
    });
  }

  // Strings of lights from house to house, every 20 m or so.
  const garlands: { from: Vec3; to: Vec3; sag: number }[] = [];
  const hook = (side: -1 | 1, z: number, k: string): Vec3 | null => {
    const row = houses.filter((h) => h.side === side);
    if (row.length === 0) return null;
    const reach = (h: PlannedHouse) => Math.max(0, Math.abs(h.position[2] - z) - h.width / 2);
    const h = row.reduce((best, cur) => (reach(cur) < reach(best) ? cur : best));
    const at = Math.min(h.position[2] + h.width / 2 - 0.5, Math.max(h.position[2] - h.width / 2 + 0.5, z));
    return [h.position[0] - side * (h.depth / 2 + 0.05), KERB + Math.min(h.height - 0.45, 5.3 + r(`hook-${k}`) * 0.9), at];
  };
  for (let i = 0, z = STREET_START - 21; z > end + 6; i++, z -= 19 + r(`garland-${i}`) * 4) {
    const skew = (r(`garland-skew-${i}`) - 0.5) * 5;
    const from = hook(-1, z + skew, `l-${i}`);
    const to = hook(1, z - skew, `r-${i}`);
    if (from && to) garlands.push({ from, to, sag: 0.7 + r(`garland-sag-${i}`) * 0.5 });
  }

  return { houses, lamps, trees, benches, bins, planters, fences, garlands, tower };
};

const BULBS = 15;

/** A point on a string of lights; `t` runs from 0 to 1 along it. */
const onGarland = (g: StreetPlan["garlands"][number], t: number): Vec3 => [
  g.from[0] + (g.to[0] - g.from[0]) * t,
  g.from[1] + (g.to[1] - g.from[1]) * t - g.sag * 4 * t * (1 - t),
  g.from[2] + (g.to[2] - g.from[2]) * t,
];

const buildGarlands = (garlands: StreetPlan["garlands"], seed: string) => {
  const wire = new Builder();
  const bulbs = new Builder();
  const cord = seenAs(NIGHT.metal, "wall", 2);
  garlands.forEach((g, index) => {
    for (let i = 0; i <= BULBS; i++) {
      const a = onGarland(g, i / (BULBS + 1));
      const b = onGarland(g, (i + 1) / (BULBS + 1));
      const dx = b[0] - a[0];
      const dy = b[1] - a[1];
      const dz = b[2] - a[2];
      const len = Math.hypot(dx, dy, dz);
      // A thin box laid from a to b: turned around Y into its direction, then tipped up.
      wire.box([len + 0.02, 0.025, 0.025], [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2], cord, {
        rot: [0, Math.atan2(-dz, dx), Math.asin(dy / len)],
      });
      if (i === BULBS) continue;
      const warm = random(`${seed}-bulb-${index}-${i}`);
      bulbs.ball(0.075, [b[0], b[1] - 0.09, b[2]], glow(warm < 0.7 ? NIGHT.lamp : "#ffe9c4", 3.2 + warm * 1.6), {
        detail: 0,
      });
    }
  });
  return { wire: wire.build(), bulbs: bulbs.build() };
};

/**
 * The street of the town, running along Z from z = 12 away from the camera:
 * a wet cobbled road, two rows of houses, lamps, trees and street furniture,
 * a gate tower across its far end and the dark town all around. Uses no
 * real light: the lamps are baked into the walls and laid on the ground as
 * pools. Add `Night` yourself.
 */
export const Street: React.FC<{
  /** Changes the row of houses. */
  readonly seed?: string;
  /** Metres; the street runs from z = 12 down to z = 12 - length. */
  readonly length?: number;
  /** Share of lit windows, 0 to 1. */
  readonly lit?: number;
  /** Street lamps, burning. */
  readonly lamps?: boolean;
  readonly trees?: boolean;
  /** Benches, bins, tubs of flowers and garden fences. */
  readonly furniture?: boolean;
  /** Strings of small lights across the street. */
  readonly garlands?: boolean;
}> = ({ seed = "street", length = 90, lit = 0.4, lamps = true, trees = true, furniture = true, garlands = true }) => {
  const end = STREET_START - length;
  const plan = useMemo(() => planStreet(seed, length, lit), [seed, length, lit]);

  // The fake lights: `walls` warm the houses, `all` (those and every lit
  // window, door lantern and shop) the trees and the furniture, `ground`
  // road and pavements.
  const light = useMemo(() => {
    const walls: Spill[] = [];
    const ground: GroundLight[] = [];
    if (lamps) {
      for (const l of plan.lamps) {
        walls.push({ at: l.bulb, color: NIGHT.lamp, power: 1, reach: 9.5 });
        ground.push({ at: l.bulb, color: POOL, power: 2, reach: 5.6, streak: 1 });
      }
    }
    if (garlands) {
      for (const g of plan.garlands) {
        for (const t of [0.2, 0.5, 0.8]) {
          walls.push({ at: onGarland(g, t), color: NIGHT.lamp, power: 0.3, reach: 5.5 });
          ground.push({ at: onGarland(g, t), color: POOL, power: 0.12, reach: 8.5 });
        }
      }
    }
    const fronts: Spill[] = [];
    for (const h of plan.houses) {
      const out = (o: PlannedHouse["openings"][number], by: number, y: number): Vec3 => [
        o.at[0] + Math.sin(h.rotationY) * by,
        y,
        o.at[2] + Math.cos(h.rotationY) * by,
      ];
      for (const o of h.openings) {
        if (!o.lit) continue;
        if (o.kind === "door") {
          fronts.push({ at: out(o, 0.6, o.at[1] + o.h / 2 - 0.1), color: POOL, power: 0.75, reach: 3.8 });
        } else if (o.kind === "shop") {
          fronts.push({ at: out(o, 1, o.at[1]), color: NIGHT.window, power: 1.1, reach: 5 });
        } else if (o.y < 2.6) {
          fronts.push({ at: out(o, 0.8, o.at[1]), color: NIGHT.window, power: 0.6, reach: 3.4 });
        }
      }
    }
    return { walls, all: [...walls, ...fronts], ground: [...ground, ...fronts] };
  }, [plan, lamps, garlands]);

  const strings = useMemo(
    () => (garlands && plan.garlands.length > 0 ? buildGarlands(plan.garlands, seed) : null),
    [plan, garlands, seed],
  );

  return (
    <>
      <Ground from={STREET_START} to={end} seed={seed} lights={light.ground} />
      <Skyline from={STREET_START} to={end - CROSSING - 4} seed={seed} />
      <Tower position={plan.tower} lamps={light.walls} mirror />
      {plan.houses.map((h) => (
        <House
          key={h.seed}
          position={h.position}
          rotationY={h.rotationY}
          width={h.width}
          depth={h.depth}
          height={h.height}
          roof={h.roof}
          color={h.color}
          lit={h.lit}
          door={h.door}
          chimney={h.chimney}
          seed={h.seed}
          open={h.open}
          lamps={light.walls}
          pool={false}
          mirror
        />
      ))}
      {lamps
        ? plan.lamps.map((l) => (
            <Lamp key={`${l.position[0]}:${l.position[2]}`} position={l.position} rotationY={l.rotationY} lean={l.lean} pool={false} mirror />
          ))
        : null}
      {trees
        ? plan.trees.map((t) => (
            <Tree key={t.seed} position={t.position} scale={t.scale} seed={t.seed} lamps={light.all} />
          ))
        : null}
      {furniture ? (
        <>
          {plan.benches.map((b) => (
            <Bench key={b.seed} position={b.position} rotationY={b.rotationY} lamps={light.all} />
          ))}
          {plan.bins.map((b) => (
            <Bin key={b.seed} position={b.position} rotationY={b.rotationY} lamps={light.all} />
          ))}
          {plan.planters.map((p) => (
            <Planter key={p.seed} position={p.position} rotationY={p.rotationY} seed={p.seed} lamps={light.all} />
          ))}
          {plan.fences.map((f) => (
            <Fence
              key={f.seed}
              position={f.position}
              rotationY={f.rotationY}
              length={f.length}
              seed={f.seed}
              lamps={light.all}
            />
          ))}
        </>
      ) : null}
      {strings ? (
        <>
          <Painted geometry={strings.wire} />
          <Glowing geometry={strings.bulbs} mirror={1} />
        </>
      ) : null}
    </>
  );
};
