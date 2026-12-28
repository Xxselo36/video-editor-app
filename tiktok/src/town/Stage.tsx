import { Bloom, EffectComposer, Vignette } from "@react-three/postprocessing";
import { ThreeCanvas } from "@remotion/three";
import { AbsoluteFill, useVideoConfig } from "remotion";
import { NIGHT } from "./palette";

/**
 * The one 3D canvas of a town video. Everything inside is React Three
 * Fiber. Rules that hold for every child:
 *
 * - Drive all motion from Remotion's `useCurrentFrame()`. Never use
 *   `useFrame`, clocks or timers: frames are rendered out of order.
 * - No `Math.random()`: use `random(seed)` from remotion.
 * - Glow comes from colours brighter than 1 (see `glow()` in palette.ts)
 *   on materials with `toneMapped={false}`; the bloom pass does the rest.
 * - No shadow maps and few real lights (they are slow without a graphics
 *   card): fake light on the ground with `LightPool`.
 */
export const Stage: React.FC<{
  readonly children: React.ReactNode;
  /** Strength of the glow around bright things. */
  readonly bloom?: number;
  /** How far the corners darken, 0 to 1. */
  readonly vignette?: number;
}> = ({ children, bloom = 1.6, vignette = 0.6 }) => {
  const { width, height } = useVideoConfig();

  return (
    <AbsoluteFill style={{ backgroundColor: NIGHT.skyTop }}>
      <ThreeCanvas
        width={width}
        height={height}
        dpr={1}
        gl={{ antialias: false, powerPreference: "high-performance" }}
        camera={{ fov: 40, near: 0.1, far: 400, position: [0, 2, 10] }}
      >
        {children}
        <EffectComposer multisampling={4}>
          <Bloom
            mipmapBlur
            intensity={bloom}
            luminanceThreshold={1}
            luminanceSmoothing={0.08}
            radius={0.82}
          />
          <Vignette offset={0.28} darkness={vignette} />
        </EffectComposer>
      </ThreeCanvas>
    </AbsoluteFill>
  );
};
