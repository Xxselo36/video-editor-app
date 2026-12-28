import { useMemo } from "react";
import { random } from "remotion";
import { BackSide, BufferAttribute, BufferGeometry, Color, SphereGeometry } from "three";
import { glow, NIGHT } from "./palette";

/**
 * The night itself: sky, stars, moon, fog and the base light. Put one in
 * every outdoor shot. `tint` pushes the whole scene towards a colour
 * (a red alley, a green glade); `fog` is the density (0.02 clear, 0.05 misty).
 */
export const Night: React.FC<{
  readonly fog?: number;
  readonly tint?: string;
  /** 0 = pitch dark, 1 = normal night, 1.5 = bright moonlit night. */
  readonly light?: number;
  readonly moon?: readonly [number, number, number] | null;
  readonly stars?: boolean;
}> = ({ fog = 0.028, tint, light = 1, moon = [-30, 62, -120], stars = true }) => {
  const fogColor = useMemo(() => {
    const c = new Color(NIGHT.fog);
    if (tint) c.lerp(new Color(tint), 0.35);
    return c;
  }, [tint]);

  const dome = useMemo(() => {
    const g = new SphereGeometry(300, 24, 16);
    const top = new Color(NIGHT.skyTop);
    const horizon = fogColor.clone().lerp(new Color(NIGHT.skyHorizon), 0.6);
    const pos = g.attributes.position;
    const colors = new Float32Array(pos.count * 3);
    const c = new Color();
    for (let i = 0; i < pos.count; i++) {
      const h = Math.max(0, pos.getY(i) / 300);
      c.copy(horizon).lerp(top, Math.min(1, Math.pow(h, 0.55) * 1.25));
      colors.set([c.r, c.g, c.b], i * 3);
    }
    g.setAttribute("color", new BufferAttribute(colors, 3));
    return g;
  }, [fogColor]);

  const starGeometry = useMemo(() => {
    const g = new BufferGeometry();
    const n = 420;
    const p = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      const a = random(`star-a-${i}`) * Math.PI * 2;
      const h = 0.12 + random(`star-h-${i}`) * 0.88;
      const r = 280;
      const y = h * r;
      const k = Math.sqrt(r * r - y * y);
      p.set([Math.cos(a) * k, y, Math.sin(a) * k], i * 3);
    }
    g.setAttribute("position", new BufferAttribute(p, 3));
    return g;
  }, []);

  return (
    <>
      <color attach="background" args={[fogColor]} />
      <fogExp2 attach="fog" args={[fogColor, fog]} />
      <hemisphereLight args={["#7f8cff", "#2a1a55", 1.5 * light]} />
      <directionalLight position={[-12, 20, 6]} color="#9fb0ff" intensity={1.1 * light} />
      <mesh geometry={dome}>
        <meshBasicMaterial vertexColors side={BackSide} fog={false} depthWrite={false} />
      </mesh>
      {stars ? (
        <points geometry={starGeometry}>
          <pointsMaterial
            color={glow("#cfd6ff", 1.5)}
            size={1.6}
            sizeAttenuation={false}
            fog={false}
            toneMapped={false}
            depthWrite={false}
          />
        </points>
      ) : null}
      {moon ? (
        <mesh position={[moon[0], moon[1], moon[2]]}>
          <sphereGeometry args={[7, 24, 16]} />
          <meshBasicMaterial color={glow(NIGHT.moon, 1.7)} fog={false} toneMapped={false} />
        </mesh>
      ) : null}
    </>
  );
};
