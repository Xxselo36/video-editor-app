import { useMemo } from "react";
import type { BufferGeometry } from "three";
import type { Vec3 } from "../CameraRig";
import { LightPool } from "../Fx";
import { glow, NIGHT } from "../palette";
import { additive, Builder, Glowing, Painted, seenAs } from "./build";

/** Where the bulb hangs, seen from the foot of the post: the arm reaches 0.75 m towards +X. */
export const LAMP_BULB: Vec3 = [0.75, 3.12, 0];

const posts = new Map<boolean, BufferGeometry>();

/** The post with its crook and shade. Lit from below by its own bulb when the lamp is on. */
const getPost = (on: boolean): BufferGeometry => {
  const cached = posts.get(on);
  if (cached) return cached;
  const metal = seenAs(NIGHT.metal, "wall", 2.4);
  const b = new Builder();
  b.cyl(0.2, 0.22, 0.07, [0, 0.035, 0], metal);
  b.cyl(0.12, 0.17, 0.5, [0, 0.32, 0], metal, { open: true });
  b.cyl(0.095, 0.095, 0.07, [0, 0.6, 0], metal);
  b.cyl(0.045, 0.062, 2.95, [0, 2.07, 0], metal, { detail: 6, open: true });
  // The crook: half a circle from the top of the post over to the bulb.
  const radius = LAMP_BULB[0] / 2;
  const steps = 6;
  for (let i = 0; i < steps; i++) {
    const a0 = (Math.PI * i) / steps;
    const a1 = (Math.PI * (i + 1)) / steps;
    const x0 = radius - radius * Math.cos(a0);
    const y0 = 3.54 + radius * Math.sin(a0);
    const x1 = radius - radius * Math.cos(a1);
    const y1 = 3.54 + radius * Math.sin(a1);
    b.cyl(0.04, 0.04, Math.hypot(x1 - x0, y1 - y0) + 0.03, [(x0 + x1) / 2, (y0 + y1) / 2, 0], metal, {
      rot: [0, 0, Math.atan2(x0 - x1, y1 - y0)],
      detail: 5,
      open: true,
    });
  }
  b.ball(0.07, [0, 3.56, 0], metal, { detail: 0 });
  b.cyl(0.02, 0.02, 0.14, [LAMP_BULB[0], 3.47, 0], metal, { detail: 4, open: true });
  b.cyl(0.07, 0.3, 0.2, [LAMP_BULB[0], 3.32, 0], metal, { detail: 10 });
  b.cyl(0.32, 0.32, 0.035, [LAMP_BULB[0], 3.21, 0], metal, { detail: 10 });
  const g = b.build(on ? [{ at: [LAMP_BULB[0], 3, 0], color: NIGHT.lamp, power: 1.1, reach: 2.6 }] : []);
  posts.set(on, g);
  return g;
};

const bulbs = new Map<number, BufferGeometry>();

const getBulb = (power: number): BufferGeometry => {
  const cached = bulbs.get(power);
  if (cached) return cached;
  const g =
    power > 0
      ? new Builder()
          .ball(0.15, LAMP_BULB, glow(NIGHT.lamp, 5 * power), { scale: [1, 0.9, 1] })
          .ball(0.085, LAMP_BULB, glow("#fff1d6", 9 * power), { detail: 0 })
          .build()
      : new Builder().ball(0.15, LAMP_BULB, seenAs("#2a2456"), { scale: [1, 0.9, 1] }).build();
  bulbs.set(power, g);
  return g;
};

const beams = new Map<number, BufferGeometry>();

/** The light in the haze under the shade: a cone that is brightest at the bulb and gone at the ground. */
const getBeam = (power: number): BufferGeometry => {
  const cached = beams.get(power);
  if (cached) return cached;
  const top = LAMP_BULB[1] - 0.05;
  const g = new Builder()
    .cyl(0.16, 2.3, top - 0.04, [LAMP_BULB[0], (top + 0.04) / 2, 0], glow(NIGHT.lamp, 0.27 * power), {
      detail: 18,
      open: true,
      fade: [0, 1],
    })
    .build();
  beams.set(power, g);
  return g;
};

/**
 * A street lamp: a post bent into a crook, a bulb hanging under a shade,
 * its light in the haze and its pool on the ground.
 */
export const Lamp: React.FC<{
  /** The foot of the post. */
  readonly position?: Vec3;
  /** At 0 the arm reaches towards +X. */
  readonly rotationY?: number;
  readonly on?: boolean;
  /** Brightness of the bulb and of its pool; 1 is normal. */
  readonly power?: number;
  /** Tilt in radians, so that no two lamps stand alike. */
  readonly lean?: number;
  /** Its own flat pool of light on the ground; off where the ground does that itself. */
  readonly pool?: boolean;
  /** Draw the bulb mirrored under the ground too, for a wet road. */
  readonly mirror?: boolean;
}> = ({ position = [0, 0, 0], rotationY = 0, on = true, power = 1, lean = 0, pool = true, mirror = false }) => {
  const level = on ? power : 0;
  const bulb = useMemo(() => getBulb(level), [level]);
  const post = useMemo(() => getPost(level > 0), [level]);
  const beam = useMemo(() => (level > 0 ? getBeam(level) : null), [level]);

  return (
    <group position={[position[0], position[1], position[2]]} rotation={[0, rotationY, 0]}>
      <group rotation={[lean, 0, lean * 0.6]}>
        <Painted geometry={post} />
        {level > 0 ? <Glowing geometry={bulb} mirror={mirror ? 1 : undefined} /> : <Painted geometry={bulb} />}
      </group>
      {beam ? <mesh geometry={beam} material={additive("shaft")} renderOrder={3} /> : null}
      {pool && level > 0 ? (
        <LightPool position={[LAMP_BULB[0], 0.03, 0]} radius={3.8} color={NIGHT.lamp} power={level} />
      ) : null}
    </group>
  );
};
