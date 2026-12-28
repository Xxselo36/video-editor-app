import { useLayoutEffect, useMemo, useRef } from "react";
import { random, useCurrentFrame } from "remotion";
import {
  AdditiveBlending,
  CanvasTexture,
  type InstancedMesh,
  Object3D,
} from "three";
import { glow } from "./palette";

let poolTexture: CanvasTexture | null = null;
const getPoolTexture = (): CanvasTexture => {
  if (poolTexture) return poolTexture;
  const size = 128;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("no 2d context");
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  g.addColorStop(0, "rgba(255,255,255,1)");
  g.addColorStop(0.25, "rgba(255,255,255,0.55)");
  g.addColorStop(0.6, "rgba(255,255,255,0.14)");
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  poolTexture = new CanvasTexture(canvas);
  return poolTexture;
};

/**
 * Fake light spilling on the ground (or on a wall): a soft additive disc.
 * Far cheaper than a real light. Lies flat at `y` by default; pass
 * `rotation` to stand it against a wall.
 */
export const LightPool: React.FC<{
  readonly position: readonly [number, number, number];
  readonly radius?: number;
  readonly color: string;
  /** 0.3 faint, 1 a lamp, 2 very bright. */
  readonly power?: number;
  readonly rotation?: readonly [number, number, number];
}> = ({ position, radius = 3, color, power = 1, rotation = [-Math.PI / 2, 0, 0] }) => {
  const map = useMemo(() => getPoolTexture(), []);
  return (
    <mesh position={[position[0], position[1], position[2]]} rotation={[rotation[0], rotation[1], rotation[2]]} renderOrder={2}>
      <planeGeometry args={[radius * 2, radius * 2]} />
      <meshBasicMaterial
        map={map}
        color={glow(color, 0.55 * power)}
        transparent
        blending={AdditiveBlending}
        depthWrite={false}
        toneMapped={false}
      />
    </mesh>
  );
};

/**
 * Light motes drifting in the air, the dust of the genre. Deterministic:
 * the same frame always gives the same picture.
 */
export const Motes: React.FC<{
  readonly count?: number;
  /** Centre and size of the box they float in. */
  readonly center?: readonly [number, number, number];
  readonly size?: readonly [number, number, number];
  readonly color?: string;
  readonly power?: number;
  readonly seed?: string;
  /** Metres per second they rise. */
  readonly rise?: number;
}> = ({
  count = 90,
  center = [0, 2.5, 0],
  size = [14, 5, 30],
  color = "#9fb4ff",
  power = 2.4,
  seed = "motes",
  rise = 0.12,
}) => {
  const ref = useRef<InstancedMesh>(null);
  const frame = useCurrentFrame();
  const dummy = useMemo(() => new Object3D(), []);
  const [cx, cy, cz] = center;
  const [sx, sy, sz] = size;

  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const t = frame / 30;
    for (let i = 0; i < count; i++) {
      const rx = random(`${seed}-x-${i}`);
      const ry = random(`${seed}-y-${i}`);
      const rz = random(`${seed}-z-${i}`);
      const ph = random(`${seed}-p-${i}`) * Math.PI * 2;
      const y = (((ry * sy + t * rise * (0.5 + rx)) % sy) + sy) % sy;
      dummy.position.set(
        cx + (rx - 0.5) * sx + Math.sin(t * 0.4 + ph) * 0.25,
        cy - sy / 2 + y,
        cz + (rz - 0.5) * sz + Math.cos(t * 0.3 + ph) * 0.25,
      );
      const s = 0.012 + random(`${seed}-s-${i}`) * 0.02;
      const tw = 0.7 + 0.3 * Math.sin(t * 1.7 + ph * 3);
      dummy.scale.setScalar(s * tw);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    }
    mesh.instanceMatrix.needsUpdate = true;
  }, [count, cx, cy, cz, dummy, frame, rise, seed, sx, sy, sz]);

  return (
    <instancedMesh ref={ref} args={[undefined, undefined, count]} frustumCulled={false}>
      <sphereGeometry args={[1, 8, 6]} />
      <meshBasicMaterial color={glow(color, power)} toneMapped={false} />
    </instancedMesh>
  );
};
