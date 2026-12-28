import { Color } from "three";
import { C } from "../theme";

/**
 * Colours of the night town. The world is the brand's dark violet turned
 * into a place; what glows uses the voice-command colours with their
 * meaning (red = a take gone wrong / “Cleo cut”, green = kept, and so on).
 */
export const NIGHT = {
  skyTop: "#070616",
  skyHorizon: "#2b1f63",
  fog: "#1f1852",
  ground: "#1c1840",
  road: "#191536",
  pavement: "#2d2760",
  wall: ["#3b3378", "#463a86", "#51408a", "#3d3b80", "#573b82"],
  roof: ["#221c4a", "#2a2256", "#31234f"],
  trim: "#6455a8",
  wood: "#3a2a4a",
  metal: "#1d1a33",
  foliage: ["#6b3fa0", "#8a4fb8", "#b05cc4", "#5a3a9a"],
  window: "#ffc36b",
  lamp: "#ffb869",
  moon: "#dfe6ff",
} as const;

export const SIGNAL = {
  cut: C.cmdCut,
  keep: C.cmdKeep,
  start: C.cmdStart,
  finish: C.cmdFinish,
  pause: C.cmdStopGo,
  brand: C.brand,
  white: "#eef0ff",
} as const;

/**
 * A colour brighter than white. The bloom pass only picks up what is
 * brighter than 1, so this is how a thing is made to glow: use the result
 * on a material with `toneMapped={false}`. `power` 1 does not glow, 2 glows
 * softly, 4 is a lamp, 8 burns out to white in its centre.
 */
export const glow = (hex: string, power: number): Color => {
  return new Color(hex).multiplyScalar(power);
};
