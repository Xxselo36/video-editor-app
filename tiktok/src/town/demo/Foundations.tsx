import { interpolate, useCurrentFrame } from "remotion";
import { MOVE } from "../../theme";
import { CameraRig, lerp3 } from "../CameraRig";
import { LightPool, Motes } from "../Fx";
import { Night } from "../Night";
import { glow, NIGHT, SIGNAL } from "../palette";
import { Stage } from "../Stage";

/** Test scene for the foundations: sky, fog, glow, pools, motes, camera. */
export const Foundations: React.FC = () => {
  const frame = useCurrentFrame();
  const t = interpolate(frame, [0, 89], [0, 1], MOVE);

  return (
    <Stage>
      <Night />
      <CameraRig position={lerp3([0, 1.7, 11], [0.6, 2.4, 7], t)} target={[0, 1.4, 0]} fov={42} />
      <mesh rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[400, 400]} />
        <meshStandardMaterial color={NIGHT.road} roughness={0.55} />
      </mesh>
      {[-1, 1].map((side) => (
        <group key={side}>
          <mesh position={[side * 5, 0.08, -10]}>
            <boxGeometry args={[2.4, 0.16, 80]} />
            <meshStandardMaterial color={NIGHT.pavement} roughness={0.8} />
          </mesh>
          {[2, -8, -18, -28].map((z, i) => (
            <group key={z} position={[side * 4.2, 0, z]}>
              <mesh position={[0, 1.7, 0]}>
                <cylinderGeometry args={[0.05, 0.08, 3.4, 8]} />
                <meshStandardMaterial color={NIGHT.metal} />
              </mesh>
              <mesh position={[0, 3.5, 0]}>
                <boxGeometry args={[0.34, 0.44, 0.34]} />
                <meshBasicMaterial color={glow(NIGHT.lamp, 4)} toneMapped={false} />
              </mesh>
              <LightPool position={[0, 0.2, 0]} radius={3.4} color={NIGHT.lamp} />
              <mesh position={[side * 3.2, 2.6 + i * 0.4, -2]}>
                <boxGeometry args={[4, 5.2 + i * 0.8, 6]} />
                <meshStandardMaterial color={NIGHT.wall[i % NIGHT.wall.length]} roughness={0.9} />
              </mesh>
              <mesh position={[side * 1.18, 2.2, -2]}>
                <boxGeometry args={[0.06, 1.1, 0.9]} />
                <meshBasicMaterial color={glow(NIGHT.window, 1.6)} toneMapped={false} />
              </mesh>
            </group>
          ))}
        </group>
      ))}
      {[SIGNAL.cut, SIGNAL.keep, SIGNAL.start, SIGNAL.finish, SIGNAL.pause].map((c, i) => (
        <group key={c} position={[-2.4 + i * 1.2, 0, 1.5 - i * 0.6]}>
          <mesh position={[0, 0.9, 0]}>
            <boxGeometry args={[0.6, 1.8, 0.4]} />
            <meshBasicMaterial color={glow(c, 1.5)} transparent opacity={0.6} toneMapped={false} />
          </mesh>
          <LightPool position={[0, 0.02, 0]} radius={1.6} color={c} power={1.2} />
        </group>
      ))}
      <Motes />
    </Stage>
  );
};
