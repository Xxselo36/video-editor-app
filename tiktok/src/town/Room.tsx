import { useLayoutEffect, useMemo, useRef } from "react";
import { random, useCurrentFrame } from "remotion";
import {
  AdditiveBlending,
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  type CanvasTexture,
  Color,
  DoubleSide,
  type InstancedMesh,
  Line,
  LineBasicMaterial,
  MeshBasicMaterial,
  MeshStandardMaterial,
  Object3D,
  Path,
  PlaneGeometry,
  RepeatWrapping,
  Shape,
  ShapeGeometry,
  Vector3,
} from "three";
import type { Vec3 } from "./CameraRig";
import { LightPool } from "./Fx";
import { glow, NIGHT } from "./palette";
import {
  Ball,
  Beam,
  Bed,
  Block,
  Chair,
  Desk,
  drawn,
  FloorLamp,
  Frame,
  Halo,
  INDOOR,
  Laptop,
  paint,
  Plant,
  plate,
  Post,
  Rod,
  shade,
  Shadow,
  Shelf,
} from "./Props";

export type RoomMood = "lamp" | "ringlight" | "dark";

const W = 5;
const H = 2.8;
const D = 4.5;
const X0 = -W / 2;
const X1 = W / 2;
const BACK = -D / 2;
const FRONT = D / 2;
/** Floor, side walls and ceiling run on to here, so a camera in front of the room still stands in it. */
const REACH = 7.5;
/** Thickness of the walls where they are seen cut, from above. */
const WALL = 0.14;
const WINDOW = { x: -0.17, y: 1.65, w: 1.55, h: 1.3 } as const;

/**
 * Places in the room for a scene to use. The room is 5 wide (x), 2.8 high
 * and 4.5 deep (z from -2.25 to 2.25); the camera looks in from +Z.
 */
export const ROOM = {
  /** Where a figure stands, looking towards +Z. The middle of the rug. */
  figure: [0, 0, 0],
  /** Where the tripod stands, turned by π to face the figure. The ring light of mood "ringlight" shines from here. */
  tripod: [0, 0, 1.4],
  /** Middle of the window, to aim a camera at. */
  window: [WINDOW.x, WINDOW.y, BACK],
  /** The shade of the bedside lamp. */
  lamp: [-1.1, 0.92, -2],
  /** Middle of the laptop's screen. */
  laptop: [1.45, 0.92, -2.05],
  /** Floor under the desk chair; its seat is 0.5 high. For a sitter at the laptop give the room `chairTurn={Math.PI}`. */
  chair: [1.42, 0, -1.2],
  /** Floor at the long edge of the bed; the mattress is 0.5 high, a sitter looks towards +X. */
  bedside: [-1.25, 0, -0.9],
} as const satisfies Record<string, Vec3>;

/** What each mood switches on. Light levels: 0 is off, 1 is that light as the main light. */
const MOODS: Record<
  RoomMood,
  {
    /** Background and the light haze in the room. */
    readonly haze: string;
    readonly sky: string;
    readonly ground: string;
    readonly ambient: number;
    readonly lamp: number;
    readonly fairy: boolean;
    /** Moonlight lying on the floor under the window. */
    readonly patch: number;
    readonly dust: string;
  }
> = {
  lamp: { haze: "#2a1a40", sky: "#b79ae8", ground: "#4a2f5a", ambient: 1.25, lamp: 1, fairy: true, patch: 0, dust: NIGHT.lamp },
  ringlight: { haze: "#1e1640", sky: "#9a8fe6", ground: "#3a2a5c", ambient: 0.95, lamp: 0.5, fairy: true, patch: 0.12, dust: "#e9e2ff" },
  dark: { haze: "#0e0c2a", sky: "#6f7df0", ground: "#1e1746", ambient: 0.62, lamp: 0, fairy: false, patch: 0.9, dust: "#9fb4ff" },
};

/** The seed of the room as it was designed; any other seed shuffles the small things. */
const DESIGNED = "room";
const pick = <T,>(list: readonly T[], seed: string): T => list[Math.floor(random(seed) * list.length) % list.length];

/** Direction the moonlight travels: in through the window, down and a little to the right. */
const MOONLIGHT = new Vector3(0.28, -0.82, 1).normalize();

const Lights: React.FC<{ readonly mood: RoomMood }> = ({ mood }) => {
  const m = MOODS[mood];
  return (
    <>
      <color attach="background" args={[m.haze]} />
      <fogExp2 attach="fog" args={[m.haze, 0.03]} />
      <hemisphereLight args={[m.sky, m.ground, m.ambient]} />
      {m.lamp > 0 ? <pointLight position={[-0.85, 1.35, -1.35]} color="#ffc98f" intensity={7 * m.lamp} decay={1.3} /> : null}
      {mood === "lamp" ? <directionalLight position={[1.5, 2.6, 4]} color="#ffbf96" intensity={0.7} /> : null}
      {mood === "ringlight" ? (
        <Beam position={[ROOM.tripod[0], 1.3, ROOM.tripod[2]]} target={[0, 1, -1.2]} color={INDOOR.ringWhite} intensity={3.4} />
      ) : null}
      {mood === "dark" ? (
        <>
          <directionalLight position={[-MOONLIGHT.x * 8, -MOONLIGHT.y * 8, -MOONLIGHT.z * 8]} color="#8fa2ff" intensity={1.3} />
          <pointLight position={[ROOM.laptop[0], 1.05, -1.6]} color="#a9a0ff" intensity={2.6} decay={1.6} />
        </>
      ) : null}
    </>
  );
};

const planks = (): CanvasTexture => {
  const boards = 4;
  const t = drawn("planks", 256, 512, (ctx, w, h) => {
    for (let i = 0; i < boards; i++) {
      const x = (i * w) / boards;
      const joint = h * (0.2 + random(`plank-joint-${i}`) * 0.6);
      [
        [0, joint],
        [joint, h],
      ].forEach(([from, to], j) => {
        const v = Math.round(212 + random(`plank-${i}-${j}`) * 43);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(x, from, w / boards, to - from);
      });
      ctx.fillStyle = "rgba(34,16,44,0.55)";
      ctx.fillRect(x, 0, 2, h);
      ctx.fillRect(x, 0, w / boards, 2);
      ctx.fillRect(x, joint, w / boards, 2);
    }
  });
  t.wrapS = RepeatWrapping;
  t.wrapT = RepeatWrapping;
  t.repeat.set(W / 0.8, (REACH - BACK) / 1.6);
  return t;
};

const BACK_WALL = (() => {
  const s = new Shape();
  s.moveTo(X0, 0);
  s.lineTo(X1, 0);
  s.lineTo(X1, H);
  s.lineTo(X0, H);
  s.closePath();
  const [x0, x1, y0, y1] = [WINDOW.x - WINDOW.w / 2, WINDOW.x + WINDOW.w / 2, WINDOW.y - WINDOW.h / 2, WINDOW.y + WINDOW.h / 2];
  const hole = new Path();
  hole.moveTo(x0, y0);
  hole.lineTo(x0, y1);
  hole.lineTo(x1, y1);
  hole.lineTo(x1, y0);
  hole.closePath();
  s.holes.push(hole);
  return new ShapeGeometry(s);
})();

/**
 * Floor, walls and ceiling. Every face looks into the room and is drawn
 * from that side only: a camera inside sees a closed room, a camera
 * outside (in front, above, beside) looks straight in.
 */
const Shell: React.FC = () => {
  const floor = useMemo(() => new MeshStandardMaterial({ map: planks(), color: INDOOR.floor, roughness: 0.7 }), []);
  const wall = paint(INDOOR.wall, 0.9);
  const cut = paint(INDOOR.wallCut, 0.9);
  const depth = REACH - BACK;
  const middle = (REACH + BACK) / 2;
  const skirting = shade(INDOOR.trim, 0.72);
  return (
    <group dispose={null}>
      <mesh material={floor} position={[0, 0, middle]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[W, depth]} />
      </mesh>
      <mesh geometry={BACK_WALL} material={wall} position={[0, 0, BACK]} />
      <mesh material={wall} position={[X0, H / 2, middle]} rotation={[0, Math.PI / 2, 0]}>
        <planeGeometry args={[depth, H]} />
      </mesh>
      <mesh material={wall} position={[X1, H / 2, middle]} rotation={[0, -Math.PI / 2, 0]}>
        <planeGeometry args={[depth, H]} />
      </mesh>
      <mesh material={wall} position={[0, H / 2, FRONT]} rotation={[0, Math.PI, 0]}>
        <planeGeometry args={[W, H]} />
      </mesh>
      <mesh material={paint(INDOOR.ceiling, 0.9)} position={[0, H, middle]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[W, depth]} />
      </mesh>
      {/* The cut tops of the walls, for a camera that looks in from above. */}
      <mesh material={cut} position={[0, H, BACK - WALL / 2]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[W + WALL * 2, WALL]} />
      </mesh>
      {[X0 - WALL / 2, X1 + WALL / 2].map((x) => (
        <mesh key={x} material={cut} position={[x, H, middle]} rotation={[-Math.PI / 2, 0, 0]}>
          <planeGeometry args={[WALL, depth]} />
        </mesh>
      ))}
      <Block size={[W, 0.09, 0.025]} position={[0, 0.045, BACK + 0.0125]} color={skirting} radius={0.008} />
      {[X0 + 0.0125, X1 - 0.0125].map((x) => (
        <Block key={x} size={[0.025, 0.09, D]} position={[x, 0.045, 0]} color={skirting} radius={0.008} />
      ))}
    </group>
  );
};

const PHOTO = { cols: 5, rows: 3, w: 0.2, h: 0.24, x: 0.27, y: 0.31 } as const;

/**
 * What hangs on the wall behind the camera: the door, a wall of photos and
 * a string of lights over them. All of it flat and drawn from inside only,
 * so it is gone for a camera that looks in from the front. It is the
 * background of every shot from the figure's side towards the tripod.
 */
const FrontWall: React.FC<{ readonly on: boolean; readonly seed: string }> = ({ on, seed }) => {
  const frame = shade(INDOOR.trim, 0.72);
  const top = 1.02 + PHOTO.rows * PHOTO.y;
  return (
    <group position={[0, 0, FRONT]} rotation={[0, Math.PI, 0]} dispose={null}>
      <group position={[-1.5, 0, 0]}>
        <mesh geometry={plate(1.08, 2.14, 0.02)} material={paint(frame, 0.8)} position={[0, 1.07, 0.003]} />
        <mesh geometry={plate(0.94, 2.06, 0.02)} material={paint(INDOOR.woodDark, 0.8)} position={[0, 1.03, 0.006]} />
        <mesh geometry={plate(0.07, 0.07, 0.035)} material={paint(INDOOR.fabric[2], 0.5)} position={[0.36, 1.02, 0.009]} />
      </group>
      {Array.from({ length: PHOTO.cols * PHOTO.rows }, (_, i) => {
        const id = `${seed}-photo-${i}`;
        if (random(`gone-${id}`) < 0.14) return null;
        const [col, row] = [i % PHOTO.cols, Math.floor(i / PHOTO.cols)];
        const x = 0.35 + (col - (PHOTO.cols - 1) / 2) * PHOTO.x + (random(`x-${id}`) - 0.5) * 0.05;
        const y = 1.2 + row * PHOTO.y + (random(`y-${id}`) - 0.5) * 0.05;
        return (
          <group key={i} position={[x, y, 0.004]} rotation={[0, 0, (random(`r-${id}`) - 0.5) * 0.22]}>
            <mesh geometry={plate(PHOTO.w, PHOTO.h, 0.012)} material={paint(INDOOR.linen, 0.9)} />
            <mesh geometry={plate(PHOTO.w - 0.04, PHOTO.h - 0.075, 0.006)} material={paint(pick(INDOOR.books, `c-${id}`), 0.9)} position={[0, 0.018, 0.002]} />
            <mesh geometry={plate(0.05, 0.05, 0.025)} material={paint(pick(INDOOR.fabric, `d-${id}`), 0.9)} position={[(random(`dx-${id}`) - 0.5) * 0.07, 0.03, 0.004]} />
          </group>
        );
      })}
      {Array.from({ length: 13 }, (_, i) => {
        const t = i / 12;
        return (
          <mesh key={i} position={[0.35 + (t - 0.5) * 1.75, top + 0.12 - 0.36 * t * (1 - t) + (i % 2) * 0.012, 0.012]}>
            <circleGeometry args={[0.024, 14]} />
            <meshBasicMaterial color={glow(NIGHT.window, on ? 3.4 : 0.3)} toneMapped={false} />
          </mesh>
        );
      })}
      {on ? <LightPool position={[0.35, top - 0.3, 0.01]} radius={1.5} color={NIGHT.lamp} power={0.5} rotation={[0, 0, 0]} /> : null}
    </group>
  );
};

const BOX = new BoxGeometry(1, 1, 1);
/** A gable roof one unit wide, deep and high, its ridge along X. */
const ROOF = (() => {
  const g = new BufferGeometry();
  const p = [
    [-0.5, 0, 0.5], [0.5, 0, 0.5], [0.5, 1, 0], [-0.5, 0, 0.5], [0.5, 1, 0], [-0.5, 1, 0],
    [0.5, 0, -0.5], [-0.5, 0, -0.5], [-0.5, 1, 0], [0.5, 0, -0.5], [-0.5, 1, 0], [0.5, 1, 0],
    [-0.5, 0, -0.5], [-0.5, 0, 0.5], [-0.5, 1, 0],
    [0.5, 0, 0.5], [0.5, 0, -0.5], [0.5, 1, 0],
  ];
  g.setAttribute("position", new BufferAttribute(new Float32Array(p.flat()), 3));
  return g;
})();

type House = {
  readonly at: Vec3;
  readonly size: Vec3;
  readonly roof: number;
  readonly tone: number;
  readonly lights: readonly Vec3[];
};

/** A row of far houses, three deep, some with a lit window. Heights are measured from the room's floor. */
const town = (seed: string): House[] =>
  Array.from({ length: 27 }, (_, i) => {
    const tower = i === 15;
    const row = i % 3;
    const id = `${seed}-house-${i}`;
    const w = tower ? 0.42 : 0.6 + random(`w-${id}`) * 0.5;
    const eave = tower ? 1.75 : 0.25 + row * 0.3 + random(`e-${id}`) * 0.45;
    const x = -9.9 + i * 0.76 + (random(`x-${id}`) - 0.5) * 0.4;
    const z = -3.6 - row * 1.4 - random(`z-${id}`) * 0.4;
    const deep = tower ? 0.42 : 0.7;
    const lights: Vec3[] = [];
    for (const side of [-1, 1]) {
      for (const floor of [0, 1]) {
        if (!tower && random(`l-${id}-${side}-${floor}`) < 0.42) {
          lights.push([x + side * w * 0.21, eave - 0.17 - floor * 0.27, z + deep / 2 + 0.005]);
        }
      }
    }
    if (tower) lights.push([x, eave - 0.2, z + deep / 2 + 0.005]);
    return {
      at: [x, (eave - 5) / 2, z],
      size: [w, eave + 5, deep],
      roof: tower ? 0.75 : 0.3 + random(`r-${id}`) * 0.32,
      tone: row,
      lights,
    };
  });

const HOUSE_TONES = ["#15123a", "#1b1748", "#231d58"] as const;
const ROOF_TONES = ["#0f0d2c", "#141138", "#1a1646"] as const;

/**
 * The night behind the window: a small town set up close behind the wall,
 * so that from wherever the camera stands the window holds a skyline, lit
 * windows and the moon.
 */
const NightView: React.FC<{ readonly seed: string }> = ({ seed }) => {
  const walls = useRef<InstancedMesh>(null);
  const roofs = useRef<InstancedMesh>(null);
  const panes = useRef<InstancedMesh>(null);
  const houses = useMemo(() => town(seed), [seed]);
  const lights = useMemo(() => houses.flatMap((house) => house.lights), [houses]);

  const sky = useMemo(() => {
    const g = new PlaneGeometry(46, 22, 1, 22);
    const stops: readonly (readonly [number, string])[] = [
      [-8, "#0c0a26"],
      [-1, "#1a1650"],
      [0.9, "#3a33a0"],
      [2.4, "#262280"],
      [5, "#141242"],
      [14, "#090820"],
    ];
    const pos = g.attributes.position;
    const colors = new Float32Array(pos.count * 3);
    const a = new Color();
    const b = new Color();
    for (let i = 0; i < pos.count; i++) {
      const y = pos.getY(i) + 3;
      const next = Math.max(1, stops.findIndex(([at]) => at >= y));
      const [y0, c0] = stops[next - 1];
      const [y1, c1] = stops[next];
      a.set(c0).lerp(b.set(c1), Math.min(1, Math.max(0, (y - y0) / (y1 - y0))));
      colors.set([a.r, a.g, a.b], i * 3);
    }
    g.setAttribute("color", new BufferAttribute(colors, 3));
    return g;
  }, []);

  const stars = useMemo(() => {
    const n = 70;
    const p = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      p.set([(random(`${seed}-star-x-${i}`) - 0.5) * 22, 2 + random(`${seed}-star-y-${i}`) * 8, -8.9], i * 3);
    }
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(p, 3));
    return g;
  }, [seed]);

  useLayoutEffect(() => {
    const dummy = new Object3D();
    const color = new Color();
    houses.forEach((house, i) => {
      dummy.position.set(house.at[0], house.at[1], house.at[2]);
      dummy.scale.set(house.size[0], house.size[1], house.size[2]);
      dummy.updateMatrix();
      walls.current?.setMatrixAt(i, dummy.matrix);
      walls.current?.setColorAt(i, color.set(HOUSE_TONES[house.tone]));
      dummy.position.set(house.at[0], house.at[1] + house.size[1] / 2, house.at[2]);
      dummy.scale.set(house.size[0] + 0.1, house.roof, house.size[2] + 0.1);
      dummy.updateMatrix();
      roofs.current?.setMatrixAt(i, dummy.matrix);
      roofs.current?.setColorAt(i, color.set(ROOF_TONES[house.tone]));
    });
    lights.forEach((at, i) => {
      dummy.position.set(at[0], at[1], at[2]);
      dummy.scale.set(0.085, 0.115, 0.01);
      dummy.updateMatrix();
      panes.current?.setMatrixAt(i, dummy.matrix);
    });
    for (const mesh of [walls.current, roofs.current, panes.current]) {
      if (!mesh) continue;
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    }
  }, [houses, lights]);

  const flat = useMemo(() => new MeshBasicMaterial({ fog: false, toneMapped: false }), []);
  const lamp = useMemo(() => new MeshBasicMaterial({ color: glow(NIGHT.window, 2.6), fog: false, toneMapped: false }), []);

  return (
    <group position={[0, 0, BACK]} dispose={null}>
      <mesh geometry={sky} position={[0, 3, -9]}>
        <meshBasicMaterial vertexColors fog={false} toneMapped={false} />
      </mesh>
      <points geometry={stars}>
        <pointsMaterial color={glow("#cfd6ff", 1.5)} size={2.2} sizeAttenuation={false} fog={false} toneMapped={false} />
      </points>
      <mesh position={[-0.55, 2.45, -8.6]}>
        <sphereGeometry args={[0.42, 24, 16]} />
        <meshBasicMaterial color={glow(NIGHT.moon, 1.9)} fog={false} toneMapped={false} />
      </mesh>
      <Halo position={[-0.55, 2.45, -8.5]} radius={1.8} color="#8fa2ff" power={0.3} />
      <instancedMesh ref={walls} args={[BOX, flat, houses.length]} frustumCulled={false} />
      <instancedMesh ref={roofs} args={[ROOF, flat, houses.length]} frustumCulled={false} />
      <instancedMesh ref={panes} args={[BOX, lamp, lights.length]} frustumCulled={false} />
    </group>
  );
};

const CURTAIN = "#c8795f";
/** The window's woodwork: the trim, held back so that lamp light on it does not burn out. */
const SASH = shade(INDOOR.trim, 0.8);

/** One half of the curtains: a few hanging folds from the rod to just above the floor. */
const Curtain: React.FC<{ readonly x: number; readonly seed: string }> = ({ x, seed }) => {
  const top = WINDOW.y + WINDOW.h / 2 + 0.1;
  return (
    <>
      {Array.from({ length: 5 }, (_, i) => {
        const length = top - 0.12 - random(`${seed}-len-${i}`) * 0.03;
        return (
          <Post
            key={i}
            radius={0.052 + random(`${seed}-r-${i}`) * 0.012}
            height={length}
            position={[x + (i - 2) * 0.082, top - length / 2, BACK + 0.1 + (i % 2) * 0.03]}
            color={i % 2 ? shade(CURTAIN, 0.86) : CURTAIN}
          />
        );
      })}
    </>
  );
};

const Window: React.FC<{ readonly seed: string }> = ({ seed }) => {
  const { x, y, w, h } = WINDOW;
  const rod = y + h / 2 + 0.11;
  return (
    <group dispose={null}>
      {[-1, 1].map((side) => (
        <Block key={side} size={[0.09, h + 0.09, 0.14]} position={[x + (side * w) / 2, y, BACK - 0.03]} color={SASH} radius={0.015} />
      ))}
      {[-1, 1].map((side) => (
        <Block key={side} size={[w + 0.09, 0.09, 0.14]} position={[x, y + (side * h) / 2, BACK - 0.03]} color={SASH} radius={0.015} />
      ))}
      <Block size={[0.045, h, 0.05]} position={[x, y, BACK - 0.05]} color={SASH} radius={0.01} />
      <Block size={[w, 0.045, 0.05]} position={[x, y + 0.12, BACK - 0.05]} color={SASH} radius={0.01} />
      <Block size={[w + 0.36, 0.05, 0.25]} position={[x, y - h / 2 - 0.05, BACK + 0.1]} color={SASH} radius={0.018} />
      <Rod from={[x - w / 2 - 0.4, rod, BACK + 0.12]} to={[x + w / 2 + 0.4, rod, BACK + 0.12]} radius={0.016} color={INDOOR.woodDark} />
      {[-1, 1].map((side) => (
        <Ball key={side} size={0.034} position={[x + side * (w / 2 + 0.4), rod, BACK + 0.12]} color={INDOOR.woodDark} />
      ))}
      <Curtain x={x - w / 2 - 0.12} seed={`${seed}-left`} />
      <Curtain x={x + w / 2 + 0.12} seed={`${seed}-right`} />
    </group>
  );
};

/** Moonlight on the floor, in the shape of the window with its cross. */
const MoonPatch: React.FC<{ readonly power: number }> = ({ power }) => {
  const geometry = useMemo(() => {
    const fall = (x: number, y: number): number[] => {
      const t = (y - 0.03) / -MOONLIGHT.y;
      return [x + MOONLIGHT.x * t, 0.03, BACK + MOONLIGHT.z * t];
    };
    const [x0, x1, y0, y1] = [WINDOW.x - WINDOW.w / 2, WINDOW.x + WINDOW.w / 2, WINDOW.y - WINDOW.h / 2, WINDOW.y + WINDOW.h / 2];
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(new Float32Array([...fall(x0, y0), ...fall(x1, y0), ...fall(x1, y1), ...fall(x0, y1)]), 3));
    g.setAttribute("uv", new BufferAttribute(new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]), 2));
    g.setIndex([0, 1, 2, 0, 2, 3]);
    return g;
  }, []);
  const panes = drawn("moon-patch", 128, 128, (ctx, w, h) => {
    ctx.filter = "blur(5px)";
    ctx.fillStyle = "#ffffff";
    const bar = h * 0.41;
    ctx.fillRect(w * 0.08, h * 0.08, w * 0.38, bar - h * 0.11);
    ctx.fillRect(w * 0.54, h * 0.08, w * 0.38, bar - h * 0.11);
    ctx.fillRect(w * 0.08, bar + h * 0.03, w * 0.38, h * 0.89 - bar);
    ctx.fillRect(w * 0.54, bar + h * 0.03, w * 0.38, h * 0.89 - bar);
  });
  return (
    <mesh geometry={geometry} renderOrder={2} dispose={null}>
      <meshBasicMaterial
        map={panes}
        color={glow("#7f93ff", power)}
        transparent
        blending={AdditiveBlending}
        depthWrite={false}
        toneMapped={false}
        side={DoubleSide}
      />
    </mesh>
  );
};

const HOOKS: readonly Vec3[] = [
  [X0 + 0.1, 2.6, BACK + 0.07],
  [-1.35, 2.72, BACK + 0.07],
  [-0.1, 2.7, BACK + 0.07],
  [1.05, 2.72, BACK + 0.07],
  [X1 - 0.1, 2.58, BACK + 0.07],
];

/** A string of small warm lights along the top of the back wall. */
const FairyLights: React.FC<{ readonly on: boolean; readonly seed: string }> = ({ on, seed }) => {
  const ref = useRef<InstancedMesh>(null);
  const points = useMemo(() => {
    const list: Vector3[] = [];
    for (let s = 0; s < HOOKS.length - 1; s++) {
      const [a, b] = [HOOKS[s], HOOKS[s + 1]];
      const sag = 0.14 + random(`${seed}-sag-${s}`) * 0.08;
      for (let i = 0; i < 8; i++) {
        const t = i / 8;
        list.push(new Vector3(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t - sag * 4 * t * (1 - t), a[2]));
      }
    }
    const last = HOOKS[HOOKS.length - 1];
    list.push(new Vector3(last[0], last[1], last[2]));
    return list;
  }, [seed]);
  const wire = useMemo(
    () => new Line(new BufferGeometry().setFromPoints(points), new LineBasicMaterial({ color: INDOOR.wallCut })),
    [points],
  );

  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const dummy = new Object3D();
    points.forEach((p, i) => {
      dummy.position.set(p.x, p.y - 0.03, p.z);
      dummy.scale.setScalar(0.021 + random(`${seed}-bulb-${i}`) * 0.006);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    });
    mesh.instanceMatrix.needsUpdate = true;
  }, [points, seed]);

  return (
    <group dispose={null}>
      <primitive object={wire} />
      <instancedMesh ref={ref} args={[undefined, undefined, points.length]} frustumCulled={false}>
        <sphereGeometry args={[1, 10, 8]} />
        <meshBasicMaterial color={glow(NIGHT.window, on ? 3.4 : 0.3)} toneMapped={false} />
      </instancedMesh>
    </group>
  );
};

/**
 * Dust in the light, a few fine specks that drift up. Like `Motes` in
 * Fx.tsx, but a tenth of the size: motes are for a street, this is for a room.
 */
const Dust: React.FC<{ readonly color: string; readonly seed: string }> = ({ color, seed }) => {
  const ref = useRef<InstancedMesh>(null);
  const frame = useCurrentFrame();
  const count = 44;
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const dummy = new Object3D();
    const t = frame / 30;
    for (let i = 0; i < count; i++) {
      const [rx, ry, rz] = [random(`${seed}-dust-x-${i}`), random(`${seed}-dust-y-${i}`), random(`${seed}-dust-z-${i}`)];
      const phase = random(`${seed}-dust-p-${i}`) * Math.PI * 2;
      dummy.position.set(
        (rx - 0.5) * 3.8 + Math.sin(t * 0.5 + phase) * 0.06,
        0.4 + ((ry * 2.1 + t * 0.035 * (0.5 + rx)) % 2.1),
        -1.9 + rz * 3.4 + Math.cos(t * 0.4 + phase) * 0.06,
      );
      dummy.scale.setScalar((0.002 + random(`${seed}-dust-s-${i}`) * 0.003) * (0.75 + 0.25 * Math.sin(t * 1.9 + phase * 3)));
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    }
    mesh.instanceMatrix.needsUpdate = true;
  }, [frame, seed]);
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, count]} frustumCulled={false}>
      <sphereGeometry args={[1, 6, 4]} />
      <meshBasicMaterial color={glow(color, 1.5)} toneMapped={false} />
    </instancedMesh>
  );
};

const Rug: React.FC<{ readonly color: string }> = ({ color }) => (
  <group position={[0, 0, 0.15]} dispose={null}>
    <Post radius={1.22} height={0.016} position={[0, 0.008, 0]} color={shade(color, 0.6)} />
    <mesh material={paint(color, 0.95)} position={[0, 0.019, 0]} rotation={[-Math.PI / 2, 0, 0]}>
      <circleGeometry args={[1.1, 48]} />
    </mesh>
    <mesh material={paint(shade(color, 1.5), 0.95)} position={[0, 0.022, 0]} rotation={[-Math.PI / 2, 0, 0]}>
      <ringGeometry args={[0.66, 0.74, 48]} />
    </mesh>
  </group>
);

/** The small things that say someone lives here. */
const Clutter: React.FC<{ readonly seed: string }> = ({ seed }) => {
  const mug = pick(INDOOR.fabric, `${seed}-mug`);
  return (
    <group dispose={null}>
      {/* Bedside table with a book on it. */}
      <Shadow position={[-1.06, 0.006, -1.95]} size={[0.9, 0.95]} opacity={0.55} />
      <Block size={[0.46, 0.5, 0.4]} position={[-1.06, 0.25, -2.03]} color={INDOOR.wood} radius={0.03} />
      <Block size={[0.38, 0.17, 0.02]} position={[-1.06, 0.36, -1.825]} color={shade(INDOOR.wood, 1.15)} radius={0.008} />
      <Ball size={0.017} position={[-1.06, 0.36, -1.808]} color={INDOOR.trim} roughness={0.5} />
      <Block size={[0.15, 0.03, 0.2]} position={[-0.93, 0.515, -1.93]} rotation={[0, 0.35, 0]} color={INDOOR.books[4]} radius={0.008} />
      {/* On the desk: a mug and a pile of books. */}
      <Post radius={0.042} height={0.095} position={[1.93, 0.7875, -1.84]} color={mug} roughness={0.5} />
      <Block size={[0.24, 0.045, 0.17]} position={[0.98, 0.7625, -1.95]} rotation={[0, 0.2, 0]} color={INDOOR.books[1]} radius={0.01} />
      <Block size={[0.21, 0.04, 0.16]} position={[0.99, 0.805, -1.95]} rotation={[0, -0.15, 0]} color={INDOOR.books[2]} radius={0.01} />
      {/* Slippers by the bed. */}
      {[0, 1].map((i) => (
        <Block key={i} size={[0.1, 0.06, 0.24]} position={[-1.12 + i * 0.15, 0.03, -0.62 - i * 0.07]} rotation={[0, 0.3 - i * 0.5, 0]} color={INDOOR.fabric[3]} radius={0.028} />
      ))}
    </group>
  );
};

/**
 * A creator's bedroom at night, open towards the camera (+Z): bed, bedside
 * lamp, window on the night, desk with a laptop, shelves, a rug to stand on.
 * It brings its own background, haze and light; do not put `Night` next to
 * it. A figure stands on `ROOM.figure`, the tripod on `ROOM.tripod`.
 *
 * Moods: "lamp" is the warm bedside lamp, "ringlight" is lit from the
 * tripod's ring light with the lamp low behind, "dark" is moonlight through
 * the window and the laptop's screen.
 */
export const Room: React.FC<{
  readonly mood?: RoomMood;
  /** Changes the small things: the cover, the books, the far houses. */
  readonly seed?: string;
  /** Which way the desk chair looks, radians: by default into the room, as left when its owner got up; `Math.PI` is at the laptop. */
  readonly chairTurn?: number;
}> = ({ mood = "lamp", seed = DESIGNED, chairTurn = -Math.PI / 2 + 0.35 }) => {
  const m = MOODS[mood];
  const cover = seed === DESIGNED ? INDOOR.fabric[0] : pick([INDOOR.fabric[0], INDOOR.fabric[2], INDOOR.fabric[3]], `${seed}-cover`);
  const lampOn = m.lamp > 0;
  return (
    <>
      <Lights mood={mood} />
      <Shell />
      <FrontWall on={m.fairy} seed={seed} />
      <NightView seed={seed} />
      <Window seed={seed} />
      {m.patch > 0 ? <MoonPatch power={m.patch} /> : null}
      <FairyLights on={m.fairy} seed={seed} />
      <Rug color={INDOOR.fabric[1]} />

      <Bed position={[-1.9, 0, -1.17]} cover={cover} />
      <FloorLamp position={[ROOM.lamp[0], 0.5, ROOM.lamp[2]]} height={0.53} on={lampOn} />
      {lampOn ? (
        <>
          <LightPool position={[ROOM.lamp[0], 1.3, BACK + 0.02]} radius={1.15} color={NIGHT.lamp} power={0.75 * m.lamp} rotation={[0, 0, 0]} />
          <LightPool position={[ROOM.lamp[0], 0.5, BACK + 0.022]} radius={0.7} color={NIGHT.lamp} power={0.5 * m.lamp} rotation={[0, 0, 0]} />
        </>
      ) : null}
      <Frame position={[-1.92, 1.72, BACK + 0.004]} rotation={[0, 0, -0.03]} size={[0.6, 0.76]} art={3} />
      <Shelf position={[X0 + 0.16, 1.32, -1.2]} rotationY={Math.PI / 2} width={1.2} levels={1} seed={`${seed}-wall`} />

      <Desk position={[1.55, 0, -1.92]} />
      <Laptop position={[ROOM.laptop[0], 0.74, -1.93]} rotationY={-0.08} />
      {/* The desk chair with a hoodie over its back. */}
      <group position={ROOM.chair} rotation={[0, chairTurn, 0]}>
        <Chair />
        <Block size={[0.5, 0.3, 0.14]} position={[0, 0.93, -0.235]} rotation={[-0.1, 0, 0.04]} color={INDOOR.fabric[2]} radius={0.06} />
      </group>
      <Frame position={[1.2, 1.74, BACK + 0.004]} rotation={[0, 0, 0.03]} art={0} />
      <Frame position={[1.8, 1.56, BACK + 0.004]} rotation={[0, 0, -0.045]} size={[0.5, 0.38]} art={2} />
      <Frame position={[1.84, 2.1, BACK + 0.004]} rotation={[0, 0, 0.02]} size={[0.34, 0.34]} art={1} />
      <Shelf position={[X1 - 0.17, 0, -0.5]} rotationY={-Math.PI / 2} seed={`${seed}-case`} />
      <Plant position={[2.02, 0, 0.55]} seed={`${seed}-plant`} />
      <Plant position={[0.36, 0.985, BACK + 0.11]} scale={0.24} seed={`${seed}-sill`} pot={INDOOR.fabric[2]} />
      <Clutter seed={seed} />
      <Dust color={m.dust} seed={seed} />
    </>
  );
};
