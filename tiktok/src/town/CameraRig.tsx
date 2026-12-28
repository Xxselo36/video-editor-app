import { useThree } from "@react-three/fiber";
import { useLayoutEffect } from "react";
import { useCurrentFrame } from "remotion";
import type { PerspectiveCamera } from "three";

export type Vec3 = readonly [number, number, number];

/**
 * Puts the camera where the shot wants it on this frame. The shot computes
 * `position`, `target` and `fov` itself, usually with `interpolate()`.
 * `drift` adds a slow hand-held sway (in metres) so a still shot breathes.
 */
export const CameraRig: React.FC<{
  readonly position: Vec3;
  readonly target: Vec3;
  readonly fov?: number;
  readonly drift?: number;
  /** Roll in radians, for a tilted (dutch) frame. */
  readonly roll?: number;
}> = ({ position, target, fov = 40, drift = 0.03, roll = 0 }) => {
  const camera = useThree((s) => s.camera) as PerspectiveCamera;
  const frame = useCurrentFrame();
  const [px, py, pz] = position;
  const [tx, ty, tz] = target;

  useLayoutEffect(() => {
    const dx = Math.sin(frame / 37) * drift + Math.sin(frame / 61 + 1.3) * drift * 0.5;
    const dy = Math.sin(frame / 43 + 0.7) * drift * 0.7;
    camera.position.set(px + dx, py + dy, pz);
    camera.up.set(0, 1, 0);
    camera.lookAt(tx, ty, tz);
    if (roll !== 0) {
      camera.rotateZ(roll);
    }
    if (camera.fov !== fov) {
      camera.fov = fov;
    }
    camera.updateProjectionMatrix();
    camera.updateMatrixWorld();
  }, [camera, frame, px, py, pz, tx, ty, tz, fov, drift, roll]);

  return null;
};

/** Linear blend of two points; `t` usually comes from `interpolate()`. */
export const lerp3 = (a: Vec3, b: Vec3, t: number): Vec3 => [
  a[0] + (b[0] - a[0]) * t,
  a[1] + (b[1] - a[1]) * t,
  a[2] + (b[2] - a[2]) * t,
];
