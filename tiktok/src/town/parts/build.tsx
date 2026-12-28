import { random } from "remotion";
import {
  AdditiveBlending,
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  CircleGeometry,
  Color,
  CylinderGeometry,
  Euler,
  IcosahedronGeometry,
  Matrix4,
  MeshBasicMaterial,
  MeshStandardMaterial,
  NoColorSpace,
  PlaneGeometry,
  Quaternion,
  RepeatWrapping,
  SRGBColorSpace,
  Vector3,
} from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Vec3 } from "../CameraRig";

/**
 * The workshop of the town's parts. A part (a house, a lamp, a tree) is made
 * of many small solids. `Builder` merges them into ONE geometry with a colour
 * per vertex, so a whole house is a single draw call, and bakes the light of
 * the lamps around it into the vertices, so that light costs nothing per
 * frame. Three materials are shared by everything: matte paint, glow and
 * additive light.
 *
 * Without a graphics card every triangle costs about 3 millionths of a
 * second per frame, whatever its size: a part is built from as few as
 * will do (a plain box has 12, a box with softened edges 44).
 */

export type Tint = Color | string;

/** A fake lamp: it warms the surfaces around it. Baked in when a part is built. */
export type Spill = {
  readonly at: Vec3;
  readonly color: string;
  /** Brightness right next to it; 1 is a street lamp. */
  readonly power?: number;
  /** Metres until its light has faded to nothing. */
  readonly reach?: number;
};

/** How one solid is turned, shaped and coloured. */
export type Piece = {
  /** Turn as XYZ angles, radians. */
  readonly rot?: Vec3;
  readonly scale?: Vec3;
  /** Boxes: how far the edges are cut back. Smooth shading makes the cut read as rounding. */
  readonly round?: number;
  /** Cuts the faces of a box (or a plane: x and y) into a grid, so that baked light falls off smoothly. */
  readonly seg?: Vec3;
  /** Brightness at the bottom and at the top. */
  readonly fade?: readonly [number, number];
  /** Take the texture of the finish (planks, tiles); other pieces stay plain. */
  readonly map?: boolean;
  /** Sides of a cylinder or disc, subdivisions of a ball. */
  readonly detail?: number;
  /** Cylinders: leave both ends open, where they are hidden anyway. */
  readonly open?: boolean;
};

const M = new Matrix4();
const P = new Vector3();
const Q = new Quaternion();
const S = new Vector3();
const E = new Euler();
const ZERO: Vec3 = [0, 0, 0];
const ONE: Vec3 = [1, 1, 1];

const AXES: readonly Vec3[] = [
  [1, 0, 0],
  [0, 1, 0],
  [0, 0, 1],
];

/**
 * A box with its edges cut off: six faces, twelve edge strips, eight corner
 * triangles. Every corner keeps the normal of its face, so the strips shade
 * from one face into the next like a rounded edge.
 */
const chamferBox = (size: Vec3, cut: number): BufferGeometry => {
  const half = [size[0] / 2, size[1] / 2, size[2] / 2];
  const r = Math.min(cut, Math.min(half[0], half[1], half[2]) * 0.9);
  const position: number[] = [];
  const normal: number[] = [];
  /** The corner with signs `s` as the face across axis `a` sees it. */
  const corner = (a: number, s: readonly number[]) => a * 8 + (s[0] > 0 ? 4 : 0) + (s[1] > 0 ? 2 : 0) + (s[2] > 0 ? 1 : 0);
  for (let a = 0; a < 3; a++) {
    for (let k = 0; k < 8; k++) {
      const s = [k & 4 ? 1 : -1, k & 2 ? 1 : -1, k & 1 ? 1 : -1];
      for (let i = 0; i < 3; i++) position.push(s[i] * (i === a ? half[i] : half[i] - r));
      normal.push(AXES[a][0] * s[a], AXES[a][1] * s[a], AXES[a][2] * s[a]);
    }
  }
  const index: number[] = [];
  /** Adds a triangle, turned so that it faces away from the middle of the box. */
  const tri = (i: number, j: number, k: number) => {
    const p = (n: number, c: number) => position[n * 3 + c];
    const ux = p(j, 0) - p(i, 0);
    const uy = p(j, 1) - p(i, 1);
    const uz = p(j, 2) - p(i, 2);
    const vx = p(k, 0) - p(i, 0);
    const vy = p(k, 1) - p(i, 1);
    const vz = p(k, 2) - p(i, 2);
    const out =
      (uy * vz - uz * vy) * (p(i, 0) + p(j, 0) + p(k, 0)) +
      (uz * vx - ux * vz) * (p(i, 1) + p(j, 1) + p(k, 1)) +
      (ux * vy - uy * vx) * (p(i, 2) + p(j, 2) + p(k, 2));
    if (out >= 0) index.push(i, j, k);
    else index.push(i, k, j);
  };
  const signs = (a: number, sa: number, b: number, sb: number, c: number, sc: number) => {
    const s = [0, 0, 0];
    s[a] = sa;
    s[b] = sb;
    s[c] = sc;
    return s;
  };
  for (let a = 0; a < 3; a++) {
    const b = (a + 1) % 3;
    const c = (a + 2) % 3;
    for (const sa of [-1, 1]) {
      // The face across axis a.
      const q = [
        corner(a, signs(a, sa, b, -1, c, -1)),
        corner(a, signs(a, sa, b, 1, c, -1)),
        corner(a, signs(a, sa, b, 1, c, 1)),
        corner(a, signs(a, sa, b, -1, c, 1)),
      ];
      tri(q[0], q[1], q[2]);
      tri(q[0], q[2], q[3]);
      // The edges between this face and the faces across axis b; they run along c.
      for (const sb of [-1, 1]) {
        const lo = signs(a, sa, b, sb, c, -1);
        const hi = signs(a, sa, b, sb, c, 1);
        tri(corner(a, lo), corner(a, hi), corner(b, hi));
        tri(corner(a, lo), corner(b, hi), corner(b, lo));
      }
    }
  }
  for (let k = 0; k < 8; k++) {
    const s = [k & 4 ? 1 : -1, k & 2 ? 1 : -1, k & 1 ? 1 : -1];
    tri(corner(0, s), corner(1, s), corner(2, s));
  }
  const g = new BufferGeometry();
  g.setAttribute("position", new BufferAttribute(new Float32Array(position), 3));
  g.setAttribute("normal", new BufferAttribute(new Float32Array(normal), 3));
  g.setIndex(index);
  return g;
};

export class Builder {
  private readonly pieces: BufferGeometry[] = [];
  private readonly base = new Matrix4();
  private readonly tile: readonly [number, number];

  /** `tile` is the size in metres of one repeat of the finish's texture. */
  constructor(tile: readonly [number, number] = [1, 1]) {
    this.tile = tile;
  }

  get empty(): boolean {
    return this.pieces.length === 0;
  }

  /** Everything added from now on is placed from here: moved to `at`, turned around Y. */
  in(at: Vec3, rotationY = 0): this {
    this.base.makeRotationY(rotationY).setPosition(at[0], at[1], at[2]);
    return this;
  }

  box(size: Vec3, at: Vec3, tint: Tint, o: Piece = {}): this {
    const seg = o.seg ?? ONE;
    const g = o.round ? chamferBox(size, o.round) : new BoxGeometry(size[0], size[1], size[2], seg[0], seg[1], seg[2]);
    return this.add(g, at, tint, o);
  }

  /** An upright cylinder, or a cone: the radius at the top and at the bottom. */
  cyl(top: number, bottom: number, height: number, at: Vec3, tint: Tint, o: Piece = {}): this {
    return this.add(new CylinderGeometry(top, bottom, height, o.detail ?? 8, 1, o.open ?? false), at, tint, o);
  }

  /** A ball of 20 triangles at detail 0, 80 at 1 (the default), 180 at 2. */
  ball(radius: number, at: Vec3, tint: Tint, o: Piece = {}): this {
    const g = new IcosahedronGeometry(radius, o.detail ?? 1);
    // Round shading even where the ball is only a few flat faces.
    const pos = g.attributes.position;
    const nor = g.attributes.normal;
    for (let i = 0; i < pos.count; i++) nor.setXYZ(i, pos.getX(i) / radius, pos.getY(i) / radius, pos.getZ(i) / radius);
    return this.add(g, at, tint, o);
  }

  /** A flat rectangle facing +Z. */
  plane(width: number, height: number, at: Vec3, tint: Tint, o: Piece = {}): this {
    const seg = o.seg ?? ONE;
    return this.add(new PlaneGeometry(width, height, seg[0], seg[1]), at, tint, o);
  }

  /** A flat disc facing +Z. */
  disc(radius: number, at: Vec3, tint: Tint, o: Piece = {}): this {
    return this.add(new CircleGeometry(radius, o.detail ?? 20), at, tint, o);
  }

  /** A quad lying on the ground that keeps its own 0 to 1 layout: a pool of light for the `additive("soft")` material. */
  pool(width: number, depth: number, at: Vec3, tint: Tint): this {
    return this.add(new PlaneGeometry(width, depth), at, tint, { rot: [-Math.PI / 2, 0, 0] }, true);
  }

  /**
   * A frame around an opening `width` wide and `height` high that faces +Z:
   * bars `bar` wide that stand `depth` out from the wall at z = 0. `at` is
   * the middle of the opening.
   */
  frame(width: number, height: number, bar: number, depth: number, at: Vec3, tint: Tint, o: Piece = {}): this {
    const [x, y, z] = at;
    const ix = width / 2;
    const iy = height / 2;
    const ox = ix + bar;
    const oy = iy + bar;
    const polygons: Vec3[][] = [];
    // Going round the four corners; each side gets its front, its outer and its inner face.
    const ring = [
      [-1, -1],
      [1, -1],
      [1, 1],
      [-1, 1],
    ];
    for (let i = 0; i < 4; i++) {
      const [ax, ay] = ring[i];
      const [bx, by] = ring[(i + 1) % 4];
      const front = z + depth;
      polygons.push(
        [
          [x + ax * ox, y + ay * oy, front],
          [x + bx * ox, y + by * oy, front],
          [x + bx * ix, y + by * iy, front],
          [x + ax * ix, y + ay * iy, front],
        ],
        [
          [x + ax * ox, y + ay * oy, z],
          [x + bx * ox, y + by * oy, z],
          [x + bx * ox, y + by * oy, front],
          [x + ax * ox, y + ay * oy, front],
        ],
        [
          [x + ax * ix, y + ay * iy, front],
          [x + bx * ix, y + by * iy, front],
          [x + bx * ix, y + by * iy, z],
          [x + ax * ix, y + ay * iy, z],
        ],
      );
    }
    return this.faces(polygons, tint, o);
  }

  /** Flat polygons, corners counter-clockwise seen from outside: gables, hipped roofs. */
  faces(polygons: readonly (readonly Vec3[])[], tint: Tint, o: Piece = {}): this {
    const position: number[] = [];
    const normal: number[] = [];
    const a = new Vector3();
    const b = new Vector3();
    const n = new Vector3();
    for (const corners of polygons) {
      a.set(corners[1][0] - corners[0][0], corners[1][1] - corners[0][1], corners[1][2] - corners[0][2]);
      b.set(corners[2][0] - corners[0][0], corners[2][1] - corners[0][1], corners[2][2] - corners[0][2]);
      n.crossVectors(a, b).normalize();
      for (let i = 1; i < corners.length - 1; i++) {
        position.push(...corners[0], ...corners[i], ...corners[i + 1]);
        normal.push(n.x, n.y, n.z, n.x, n.y, n.z, n.x, n.y, n.z);
      }
    }
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(new Float32Array(position), 3));
    g.setAttribute("normal", new BufferAttribute(new Float32Array(normal), 3));
    return this.add(g, ZERO, tint, o);
  }

  /** Merges everything added so far into one geometry and bakes the light of `spills` into it. */
  build(spills: readonly Spill[] = []): BufferGeometry {
    const g = mergeGeometries(this.pieces);
    for (const p of this.pieces) p.dispose();
    this.pieces.length = 0;
    if (spills.length > 0) g.setAttribute("lit", new BufferAttribute(bakeLight(g, spills), 3));
    g.computeBoundingSphere();
    return g;
  }

  private add(source: BufferGeometry, at: Vec3, tint: Tint, o: Piece, ownLayout = false): this {
    const g = source.index ? source.toNonIndexed() : source;
    if (g !== source) source.dispose();
    const count = g.attributes.position.count;

    g.computeBoundingBox();
    const y0 = g.boundingBox ? g.boundingBox.min.y : 0;
    const span = g.boundingBox ? Math.max(1e-6, g.boundingBox.max.y - y0) : 1;
    const c = new Color(tint);
    const [f0, f1] = o.fade ?? [1, 1];
    const colors = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      const k = f0 + ((f1 - f0) * (g.attributes.position.getY(i) - y0)) / span;
      colors[i * 3] = c.r * k;
      colors[i * 3 + 1] = c.g * k;
      colors[i * 3 + 2] = c.b * k;
    }
    g.setAttribute("color", new BufferAttribute(colors, 3));

    const rot = o.rot ?? ZERO;
    const scale = o.scale ?? ONE;
    M.compose(
      P.set(at[0], at[1], at[2]),
      Q.setFromEuler(E.set(rot[0], rot[1], rot[2])),
      S.set(scale[0], scale[1], scale[2]),
    ).premultiply(this.base);
    g.applyMatrix4(M);

    if (!ownLayout) {
      // Plain pieces all read the same clean spot of the texture.
      const uv = o.map ? this.lay(g) : new Float32Array(count * 2).fill(0.3);
      g.setAttribute("uv", new BufferAttribute(uv, 2));
    }
    this.pieces.push(g);
    return this;
  }

  /** Texture layout in metres: u runs level along the surface, v up its slope. */
  private lay(g: BufferGeometry): Float32Array {
    const pos = g.attributes.position;
    const nor = g.attributes.normal;
    const uv = new Float32Array(pos.count * 2);
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i);
      const y = pos.getY(i);
      const z = pos.getZ(i);
      const nx = nor.getX(i);
      const ny = nor.getY(i);
      const nz = nor.getZ(i);
      const level = Math.hypot(nx, nz);
      let u = x;
      let v = -z;
      if (level > 0.05) {
        const ex = nz / level;
        const ez = -nx / level;
        u = x * ex + z * ez;
        v = x * ny * ez + y * (nz * ex - nx * ez) - z * ny * ex;
      }
      uv[i * 2] = u / this.tile[0];
      uv[i * 2 + 1] = v / this.tile[1];
    }
    return uv;
  }
}

/**
 * The light of fake lamps on every vertex of a geometry: nearer and facing
 * means brighter; dark paint takes less. Give the result to the geometry as
 * its `lit` attribute.
 */
export const bakeLight = (g: BufferGeometry, spills: readonly Spill[]): Float32Array => {
  const pos = g.attributes.position;
  const nor = g.attributes.normal;
  const col = g.attributes.color;
  const lit = new Float32Array(pos.count * 3);
  const c = new Color();
  for (const s of spills) {
    const reach = s.reach ?? 9;
    c.set(s.color).multiplyScalar(s.power ?? 1);
    for (let i = 0; i < pos.count; i++) {
      const dx = s.at[0] - pos.getX(i);
      const dy = s.at[1] - pos.getY(i);
      const dz = s.at[2] - pos.getZ(i);
      const dist = Math.hypot(dx, dy, dz);
      if (dist >= reach) continue;
      const facing = dist > 1e-4 ? Math.max(0, (nor.getX(i) * dx + nor.getY(i) * dy + nor.getZ(i) * dz) / dist) : 1;
      const r = col.getX(i);
      const gr = col.getY(i);
      const b = col.getZ(i);
      const top = Math.max(r, gr, b, 1e-4);
      const k = ((1 - dist / reach) ** 2 * (0.2 + 0.8 * facing) * Math.min(1, top * 2.5)) / top;
      lit[i * 3] += c.r * k * (top + r) * 0.5;
      lit[i * 3 + 1] += c.g * k * (top + gr) * 0.5;
      lit[i * 3 + 2] += c.b * k * (top + b) * 0.5;
    }
  }
  return lit;
};

// What the night's own light (see Night.tsx) leaves of a white wall and of a white floor.
const NIGHT_ON_WALL = [0.0562, 0.0651, 0.2604] as const;
const NIGHT_ON_FLOOR = [0.202, 0.251, 0.768] as const;

/**
 * The paint that LOOKS like `hex` at night. The night's light is deep blue
 * and swallows most of the red of a colour, so a wall painted in a palette
 * colour would come out almost black; this gives the lighter, pinker paint
 * that ends up as the palette colour. `on` says how the surface lies.
 */
export const seenAs = (hex: string, on: "wall" | "floor" = "wall", gain = 1): Color => {
  const night = on === "wall" ? NIGHT_ON_WALL : NIGHT_ON_FLOOR;
  const c = new Color(hex);
  c.setRGB((c.r / night[0]) * gain, (c.g / night[1]) * gain, (c.b / night[2]) * gain);
  const top = Math.max(c.r, c.g, c.b);
  return top > 2.2 ? c.multiplyScalar(2.2 / top) : c;
};

const canvasTexture = (
  width: number,
  height: number,
  draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void,
): CanvasTexture => {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("no 2d context");
  draw(ctx, width, height);
  const t = new CanvasTexture(canvas);
  t.wrapS = RepeatWrapping;
  t.wrapT = RepeatWrapping;
  t.colorSpace = SRGBColorSpace;
  t.anisotropy = 4;
  return t;
};

const grey = (v: number): string => {
  const n = Math.round(Math.min(1, Math.max(0, v)) * 255);
  return `rgb(${n},${n},${Math.min(255, n + 6)})`;
};

/** Surfaces of the matte paint. All but "plain" lay a faint texture over the vertex colours. */
export type Finish = "plain" | "planks" | "tiles" | "slabs" | "cobbles" | "wet";

/** Metres covered by one repeat of each finish's texture; give it to the `Builder`. */
export const TILE: Record<Finish, readonly [number, number]> = {
  plain: [1, 1],
  planks: [2.4, 0.3],
  tiles: [0.84, 0.84],
  slabs: [2, 2],
  cobbles: [1.6, 1.6],
  wet: [1.6, 1.6],
};

const drawPlanks = (ctx: CanvasRenderingContext2D, w: number, h: number) => {
  ctx.fillStyle = grey(1);
  ctx.fillRect(0, 0, w, h);
  const shade = ctx.createLinearGradient(0, h - 7, 0, h);
  shade.addColorStop(0, "rgba(70,55,110,0)");
  shade.addColorStop(1, "rgba(70,55,110,0.5)");
  ctx.fillStyle = shade;
  ctx.fillRect(0, h - 7, w, 7);
};

const drawTiles = (ctx: CanvasRenderingContext2D, w: number, h: number) => {
  ctx.fillStyle = grey(0.5);
  ctx.fillRect(0, 0, w, h);
  const rows = 2;
  const perRow = 2;
  const tw = w / perRow;
  const th = h / rows;
  for (let row = 0; row < rows; row++) {
    for (let k = -1; k <= perRow; k++) {
      const x = k * tw + (row % 2) * (tw / 2);
      const y = row * th;
      ctx.fillStyle = grey(0.84 + 0.16 * random(`tile-${row}-${(k + perRow) % perRow}`));
      ctx.beginPath();
      ctx.moveTo(x + 1, y);
      ctx.lineTo(x + tw - 1, y);
      ctx.lineTo(x + tw - 1, y + th * 0.5);
      ctx.quadraticCurveTo(x + tw - 1, y + th - 1, x + tw / 2, y + th - 1);
      ctx.quadraticCurveTo(x + 1, y + th - 1, x + 1, y + th * 0.5);
      ctx.closePath();
      ctx.fill();
    }
    const shade = ctx.createLinearGradient(0, row * th, 0, row * th + th * 0.4);
    shade.addColorStop(0, "rgba(50,40,90,0.55)");
    shade.addColorStop(1, "rgba(50,40,90,0)");
    ctx.fillStyle = shade;
    ctx.fillRect(0, row * th, w, th * 0.4);
  }
};

const drawSlabs = (ctx: CanvasRenderingContext2D, w: number, h: number) => {
  ctx.fillStyle = grey(0.62);
  ctx.fillRect(0, 0, w, h);
  for (let i = 0; i < 2; i++) {
    for (let j = 0; j < 2; j++) {
      ctx.fillStyle = grey(0.86 + 0.14 * random(`slab-${i}-${j}`));
      ctx.fillRect((i * w) / 2 + 1.5, (j * h) / 2 + 1.5, w / 2 - 3, h / 2 - 3);
    }
  }
};

const drawCobbles = (ctx: CanvasRenderingContext2D, w: number, h: number) => {
  ctx.fillStyle = grey(0.5);
  ctx.fillRect(0, 0, w, h);
  const rows = 12;
  const perRow = 8;
  const sw = w / perRow;
  const sh = h / rows;
  for (let row = 0; row < rows; row++) {
    for (let k = -1; k <= perRow; k++) {
      const x = k * sw + (row % 2) * (sw / 2);
      ctx.fillStyle = grey(0.74 + 0.26 * random(`cobble-${row}-${(k + perRow) % perRow}`));
      ctx.beginPath();
      ctx.roundRect(x + 1.5, row * sh + 1.5, sw - 3, sh - 3, 5);
      ctx.fill();
    }
  }
};

const paints = new Map<Finish, MeshStandardMaterial>();

// A wet road mirrors what glows above it: the more, the flatter one looks
// along it. The road is drawn see-through over an upside-down copy of the
// lights; a vertex's alpha says how wet it is there (1 in a puddle). Every
// cobble mirrors a little differently and the joints hardly at all, so a
// reflection lies in the stones instead of under glass.
const MIRROR = `
#include <color_fragment>
float townCos = abs( dot( normalize( vNormal ), normalize( vViewPosition ) ) );
float townStone = 0.3 + 0.7 * smoothstep( 0.2, 0.9, sampledDiffuseColor.g );
diffuseColor.a = 1.0 - diffuseColor.a * townStone * ( 0.02 + 0.98 * pow( 1.0 - townCos, 4.0 ) );`;

/**
 * The matte paint of the town: colours come from the vertices, and the
 * baked lamp light (the `lit` attribute a `Builder` adds) is put on top.
 */
export const paint = (finish: Finish = "plain"): MeshStandardMaterial => {
  const cached = paints.get(finish);
  if (cached) return cached;
  const wet = finish === "wet";
  const map =
    finish === "planks"
      ? canvasTexture(32, 64, drawPlanks)
      : finish === "tiles"
        ? canvasTexture(64, 64, drawTiles)
        : finish === "slabs"
          ? canvasTexture(128, 128, drawSlabs)
          : finish === "plain"
            ? null
            : canvasTexture(256, 256, drawCobbles);
  const m = new MeshStandardMaterial({ vertexColors: true, roughness: wet ? 0.5 : 0.85, transparent: wet, map });
  m.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nattribute vec3 lit;\nvarying vec3 vLit;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvLit = lit;");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vLit;")
      .replace("#include <color_fragment>", wet ? MIRROR : "#include <color_fragment>")
      .replace(
        "#include <emissivemap_fragment>",
        [
          "#include <emissivemap_fragment>",
          "#ifdef USE_MAP",
          "totalEmissiveRadiance += vLit * sampledDiffuseColor.rgb;",
          "#else",
          "totalEmissiveRadiance += vLit;",
          "#endif",
        ].join("\n"),
      );
  };
  m.customProgramCacheKey = () => (wet ? "town-paint-wet" : "town-paint");
  paints.set(finish, m);
  return m;
};

// Light carries twice as far through the haze as a lit surface does: a far
// lamp is still a warm dot when its post has long gone. `fade` says what the
// haze turns the light into: the fog colour, or (for additive light) nothing.
const lightInHaze = (fade: string): string => `
#ifdef USE_FOG
	#ifdef FOG_EXP2
		float fogFactor = 1.0 - exp( - fogDensity * fogDensity * vFogDepth * vFogDepth * 0.25 );
	#else
		float fogFactor = smoothstep( fogNear, fogFar, vFogDepth * 0.5 );
	#endif
	${fade}
#endif`;

let glowMaterial: MeshBasicMaterial | null = null;

/**
 * Material of everything that glows: the vertex colours, which may be
 * brighter than 1. What lies under the ground is a reflection in the wet
 * road (see `Glowing`) and fades with its depth, so a window high up
 * leaves less of a mirror image than a lamp.
 */
export const glowing = (): MeshBasicMaterial => {
  if (glowMaterial) return glowMaterial;
  const m = new MeshBasicMaterial({ vertexColors: true, toneMapped: false });
  m.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying float vDepth;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvDepth = min( ( modelMatrix * vec4( transformed, 1.0 ) ).y, 0.0 );");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying float vDepth;")
      .replace(
        "#include <fog_fragment>",
        "gl_FragColor.rgb *= exp( vDepth * 0.4 );" + lightInHaze("gl_FragColor.rgb = mix( gl_FragColor.rgb, fogColor, fogFactor );"),
      );
  };
  m.customProgramCacheKey = () => "town-glow";
  glowMaterial = m;
  return m;
};

let poolTexture: CanvasTexture | null = null;
const getPoolTexture = (): CanvasTexture => {
  if (poolTexture) return poolTexture;
  const t = canvasTexture(128, 128, (ctx, w, h) => {
    const g = ctx.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, w / 2);
    g.addColorStop(0, "rgba(255,255,255,1)");
    g.addColorStop(0.22, "rgba(255,255,255,0.6)");
    g.addColorStop(0.55, "rgba(255,255,255,0.17)");
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, w, h);
  });
  t.anisotropy = 1;
  t.colorSpace = NoColorSpace;
  poolTexture = t;
  return t;
};

/** How added light is shaped: with a round falloff over each quad, or thinning out towards its outline. */
export type Light = "soft" | "shaft";

const additives = new Map<Light, MeshBasicMaterial>();

/**
 * Light added on top of the picture: pools on the ground ("soft") and beams
 * in the haze ("shaft", a cone that fades where one looks along its skin, so
 * it has no outline). Fades to nothing in the haze instead of to the fog
 * colour, which would paint pale discs.
 */
export const additive = (kind: Light): MeshBasicMaterial => {
  const cached = additives.get(kind);
  if (cached) return cached;
  const m = new MeshBasicMaterial({
    vertexColors: true,
    map: kind === "soft" ? getPoolTexture() : null,
    transparent: true,
    blending: AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  m.onBeforeCompile = (shader) => {
    if (kind === "shaft") {
      shader.vertexShader = shader.vertexShader
        .replace("#include <common>", "#include <common>\nvarying float vFacing;")
        .replace(
          "#include <project_vertex>",
          "#include <project_vertex>\nvFacing = abs( dot( normalize( normalMatrix * normal ), normalize( mvPosition.xyz ) ) );",
        );
      shader.fragmentShader = shader.fragmentShader.replace("#include <common>", "#include <common>\nvarying float vFacing;");
    }
    shader.fragmentShader = shader.fragmentShader.replace(
      "#include <fog_fragment>",
      (kind === "shaft" ? "gl_FragColor.rgb *= vFacing * vFacing;" : "") + lightInHaze("gl_FragColor.rgb *= 1.0 - fogFactor;"),
    );
  };
  m.customProgramCacheKey = () => `town-additive-${kind}`;
  additives.set(kind, m);
  return m;
};

/**
 * Lamps given in world coordinates, as a part standing at `position` and
 * turned by `rotationY` sees them; those too far away to matter are dropped.
 */
export const nearby = (
  spills: readonly Spill[],
  position: Vec3,
  rotationY = 0,
  scale = 1,
  range = 16,
): Spill[] => {
  const cos = Math.cos(rotationY);
  const sin = Math.sin(rotationY);
  const out: Spill[] = [];
  for (const s of spills) {
    const dx = s.at[0] - position[0];
    const dz = s.at[2] - position[2];
    if (Math.hypot(dx, dz) > range + (s.reach ?? 9)) continue;
    out.push({
      ...s,
      at: [(dx * cos - dz * sin) / scale, (s.at[1] - position[1]) / scale, (dx * sin + dz * cos) / scale],
      reach: (s.reach ?? 9) / scale,
    });
  }
  return out;
};

/** One painted solid: a built geometry in the matte paint. */
export const Painted: React.FC<{
  readonly geometry: BufferGeometry;
  readonly finish?: Finish;
}> = ({ geometry, finish = "plain" }) => <mesh geometry={geometry} material={paint(finish)} />;

/** The glowing pieces of a part. `mirror` draws them once more upside down under the ground, stretched that much, for a wet road. */
export const Glowing: React.FC<{
  readonly geometry: BufferGeometry;
  readonly mirror?: number;
}> = ({ geometry, mirror }) => (
  <>
    <mesh geometry={geometry} material={glowing()} />
    {mirror ? <mesh geometry={geometry} material={glowing()} scale={[1, -mirror, 1]} /> : null}
  </>
);

/** Soft pools of light a part throws on the ground. */
export const Pools: React.FC<{
  readonly geometry: BufferGeometry;
}> = ({ geometry }) => <mesh geometry={geometry} material={additive("soft")} renderOrder={2} />;
