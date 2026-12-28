import { useMemo } from "react";
import { random } from "remotion";
import { Color } from "three";
import type { Vec3 } from "../CameraRig";
import { glow, NIGHT } from "../palette";
import { Builder, Glowing, nearby, Painted, Pools, seenAs, type Spill, TILE } from "./build";

export type RoofKind = "gable" | "hip" | "flat";

/** What a house is, apart from where it stands. */
export type HouseSpec = {
  /** Along the front, metres. */
  readonly width: number;
  readonly depth: number;
  /** Height of the walls; the roof comes on top. */
  readonly height: number;
  readonly roof: RoofKind;
  /** Wall colour: index into NIGHT.wall. */
  readonly color: number;
  /** Share of lit windows, 0 to 1. */
  readonly lit: number;
  readonly door: boolean;
  readonly chimney: boolean;
  /** Changes the details: window rhythm, shutters, which windows are lit. */
  readonly seed: string;
};

/** A window, door or shop window of the front; `x` (from the middle of the house) and `y` (from its ground) are the centre. */
export type Opening = {
  readonly kind: "window" | "door" | "shop";
  readonly x: number;
  readonly y: number;
  readonly w: number;
  readonly h: number;
  readonly lit: boolean;
};

const PLINTH = 0.34;
const STOREY = 2.75;
const OVERHANG = 0.3;
const SLAB = 0.16;

// What doors, shutters and awnings look like at night.
const ACCENTS = ["#7c3f9e", "#9a4a90", "#4d5cb6", "#8a4fb8", "#a8559f"] as const;
const BRASS = "#ffd9a0";

/** Storeys and the rhythm of the windows along the front. */
const rhythm = (s: HouseSpec) => {
  const floors = Math.max(1, Math.round(s.height / STOREY));
  const cols = Math.max(2, Math.round((s.width - 0.4) / 1.8));
  const pitch = (s.width - 0.6) / cols;
  return {
    floors,
    storey: s.height / floors,
    cols,
    pitch,
    ww: Math.min(1.1, Math.max(0.75, pitch - 0.95)),
    wh: Math.min(1.5, s.height / floors - 1.3),
  };
};

/** Where the windows and the door of a house's front are, and which are lit. */
export const houseFront = (s: HouseSpec): Opening[] => {
  const r = (k: string) => random(`${s.seed}-${k}`);
  const { floors, storey, cols, pitch, ww, wh } = rhythm(s);
  const shop = s.door && cols >= 3 && r("shop") < 0.3;
  const doorCol = s.door ? (shop ? (r("door") < 0.5 ? 0 : cols - 1) : Math.floor(r("door") * cols)) : -1;
  const column = (c: number) => -s.width / 2 + 0.3 + pitch * (c + 0.5);
  const out: Opening[] = [];
  for (let f = 0; f < floors; f++) {
    for (let c = 0; c < cols; c++) {
      if (f === 0 && c === doorCol) {
        out.push({ kind: "door", x: column(c), y: PLINTH + 1, w: 0.95, h: 2, lit: r("porch") < 0.2 + s.lit });
      } else if (f === 0 && shop) {
        if (c !== (doorCol === 0 ? 1 : 0)) continue;
        const first = doorCol === 0 ? 1 : 0;
        const x = (column(first) + column(first + cols - 2)) / 2;
        out.push({ kind: "shop", x, y: 1.72, w: pitch * (cols - 1) - 0.7, h: 1.6, lit: r("w-shop") < s.lit * 1.8 });
      } else {
        out.push({
          kind: "window",
          x: column(c),
          y: f * storey + 1 + wh / 2,
          w: ww,
          h: wh,
          lit: r(`w-${f}-${c}`) < s.lit,
        });
      }
    }
  }
  return out;
};

type Face = { readonly at: Vec3; readonly turn: number };

const onFace = (f: Face, x: number, y: number, z: number): Vec3 => [
  f.at[0] + x * Math.cos(f.turn) + z * Math.sin(f.turn),
  f.at[1] + y,
  f.at[2] - x * Math.sin(f.turn) + z * Math.cos(f.turn),
];

const buildHouse = (s: HouseSpec, open: readonly [boolean, boolean], lamps: readonly Spill[]) => {
  const r = (k: string) => random(`${s.seed}-${k}`);
  const { width: w, depth: d, height: h } = s;
  const hw = w / 2;
  const hd = d / 2;
  const { floors, storey, pitch: colPitch, ww, wh } = rhythm(s);

  const walls = NIGHT.wall.length;
  const wall = seenAs(NIGHT.wall[((s.color % walls) + walls) % walls], "wall", 0.95);
  const trim = seenAs(NIGHT.trim, "wall", 1.2);
  const shade = trim.clone().multiplyScalar(0.4);
  const stone = seenAs(NIGHT.pavement, "wall", 1.1);
  const tiles = seenAs(NIGHT.roof[Math.floor(r("roof") * NIGHT.roof.length)], "floor", 1.7);
  const ridge = tiles.clone().multiplyScalar(1.5);
  const accent = seenAs(ACCENTS[Math.floor(r("accent") * ACCENTS.length)]);
  const panel = accent.clone().multiplyScalar(0.65);
  const glass = seenAs("#131136");
  const wood = seenAs(NIGHT.wood, "wall", 1.6);
  const shutters = r("shutters") < 0.45;
  const shutter = Math.min(0.36, (colPitch - ww - 0.22) / 2 - 0.04);

  const body = new Builder(TILE.planks);
  const roof = new Builder(TILE.tiles);
  const lights = new Builder();
  const pools = new Builder();
  const spills: Spill[] = [...lamps];
  const onto = (f: Face) => {
    for (const b of [body, roof, lights, pools]) b.in(f.at, f.turn);
  };

  const warmGlass = (key: string): Color => {
    const warm = r(`${key}-warm`);
    return new Color(NIGHT.window)
      .lerp(new Color(warm < 0.5 ? "#ff9a55" : "#ffe0a0"), Math.abs(warm - 0.5) * 0.9)
      .multiplyScalar(1.2 + r(`${key}-power`) * 0.5);
  };

  /** What shows of the room behind a lit pane: curtains, a blind, or the lamp that lights it. */
  const roomBehind = (x: number, y: number, ow: number, oh: number, tint: Color, key: string) => {
    const cloth = tint.clone().multiply(new Color("#ff8f52")).multiplyScalar(0.55);
    const kind = r(`${key}-drape`);
    if (kind < 0.35) {
      for (const side of [-1, 1]) lights.plane(ow * 0.24, oh, [x + side * ow * 0.38, y, 0.026], cloth);
    } else if (kind < 0.55) {
      lights.plane(ow, oh * 0.34, [x, y + oh * 0.33, 0.026], cloth);
    } else if (kind < 0.75) {
      lights.plane(ow, oh * 0.42, [x, y - oh * 0.29, 0.026], cloth, { fade: [0.8, 1.15] });
    } else {
      const lamp = tint.clone().multiplyScalar(1.3);
      lights.plane(ow * 0.42, oh * 0.3, [x + (r(`${key}-lamp`) - 0.5) * ow * 0.4, y - oh * 0.12, 0.026], lamp);
    }
  };

  const windowAt = (f: Face, o: Opening, key: string, plain = false) => {
    const { x, y, w: ow, h: oh } = o;
    body.frame(ow, oh, 0.11, 0.1, [x, y, 0], trim);
    body.box([ow + 0.36, 0.09, 0.24], [x, y - oh / 2 - 0.155, 0.12], trim);
    body.plane(0.06, oh, [x, y, 0.045], shade);
    body.plane(ow, 0.06, [x, y + oh * 0.16, 0.046], shade);
    if (shutters && !plain) {
      for (const side of [-1, 1]) {
        body.box([shutter, oh + 0.1, 0.05], [x + side * (ow / 2 + 0.13 + shutter / 2), y, 0.04], accent, {
          fade: [0.85, 1.1],
        });
      }
    } else if (!plain && r(`${key}-box`) < 0.28) {
      body.box([ow + 0.1, 0.17, 0.2], [x, y - oh / 2 - 0.29, 0.34], wood);
      for (let i = 0; i < 3; i++) {
        const leaf = seenAs(NIGHT.foliage[Math.floor(r(`${key}-leaf-${i}`) * NIGHT.foliage.length)], "floor", 2);
        body.ball(0.13, [x + (i - 1) * (ow / 3), y - oh / 2 - 0.16, 0.34], leaf, { detail: 0 });
      }
    }
    if (!o.lit) {
      body.plane(ow, oh, [x, y, 0.02], glass, { fade: [0.6, 1.6] });
      return;
    }
    const tint = warmGlass(key);
    lights.plane(ow, oh, [x, y, 0.02], tint, { fade: [1.15, 0.8] });
    roomBehind(x, y, ow, oh, tint, key);
    spills.push({ at: onFace(f, x, y, 0.5), color: NIGHT.window, power: 0.8, reach: 2.6 });
    if (y < storey) pools.pool(ow + 2, 2.6, [x, 0.03, 1.05], glow(NIGHT.window, 0.3));
  };

  const doorAt = (f: Face, o: Opening) => {
    const { x, w: dw, h: dh } = o;
    const top = PLINTH + dh;
    body.box([dw + 0.8, PLINTH / 2, 0.7], [x, PLINTH / 4, 0.35], stone, { round: 0.03 });
    body.box([dw + 0.44, PLINTH / 2, 0.4], [x, PLINTH * 0.75, 0.2], stone, { round: 0.03 });
    // The bottom bar of the frame disappears in the step.
    body.frame(dw, dh, 0.16, 0.13, [x, o.y, 0], trim);
    body.plane(dw, dh, [x, o.y, 0.06], accent, { fade: [0.8, 1.05] });
    body.plane(dw * 0.62, dh * 0.3, [x, PLINTH + dh * 0.72, 0.066], panel);
    body.plane(dw * 0.62, dh * 0.36, [x, PLINTH + dh * 0.28, 0.066], panel);
    body.ball(0.05, [x + dw * 0.34, PLINTH + dh * 0.5, 0.1], BRASS, { detail: 0 });
    if (!o.lit) return;
    // A lantern beside the door, on the side with more wall.
    const lx = x + (x > 0 ? -1 : 1) * (dw / 2 + 0.48);
    const ly = top - 0.12;
    body.box([0.05, 0.05, 0.26], [lx, ly + 0.26, 0.13], shade);
    body.cyl(0.02, 0.15, 0.12, [lx, ly + 0.19, 0.24], shade, { detail: 4, rot: [0, Math.PI / 4, 0] });
    body.box([0.19, 0.03, 0.19], [lx, ly - 0.115, 0.24], shade);
    lights.box([0.15, 0.23, 0.15], [lx, ly + 0.015, 0.24], glow(NIGHT.lamp, 3.2));
    spills.push({ at: onFace(f, lx, ly, 0.55), color: NIGHT.lamp, power: 0.85, reach: 3.4 });
    pools.pool(3.4, 3, [lx, 0.03, 1.15], glow(NIGHT.lamp, 0.4));
  };

  const shopAt = (f: Face, o: Opening) => {
    const { x, y, w: ow, h: oh } = o;
    const bottom = y - oh / 2;
    const top = y + oh / 2;
    body.box([ow + 0.26, bottom - PLINTH, 0.09], [x, (bottom + PLINTH) / 2, 0.045], panel);
    body.frame(ow, oh, 0.13, 0.12, [x, y, 0], trim);
    const panes = Math.max(2, Math.round(ow / 1.3));
    for (let i = 1; i < panes; i++) body.plane(0.07, oh, [x - ow / 2 + (ow * i) / panes, y, 0.05], shade);
    // The awning: stripes that slope down from the wall, each with a flap hanging from its edge.
    const span = ow + 0.5;
    const stripes = Math.max(3, Math.round(span / 0.42));
    const back: readonly [number, number] = [top + 0.72, 0.02];
    const edge: readonly [number, number] = [top + 0.33, 1.04];
    for (let i = 0; i < stripes; i++) {
      const x0 = x - span / 2 + (span / stripes) * i;
      const x1 = x0 + span / stripes;
      const flap = edge[0] - 0.17 - (i % 2) * 0.03;
      const cloth: Vec3[][] = [
        [
          [x0, edge[0], edge[1]],
          [x1, edge[0], edge[1]],
          [x1, back[0], back[1]],
          [x0, back[0], back[1]],
        ],
        [
          [x0, flap, edge[1]],
          [x1, flap, edge[1]],
          [x1, edge[0], edge[1]],
          [x0, edge[0], edge[1]],
        ],
      ];
      // Seen from below too: every face once more, the other way round.
      body.faces([...cloth, ...cloth.map((c) => [...c].reverse())], i % 2 ? trim : accent);
    }
    if (!o.lit) {
      body.plane(ow, oh, [x, y, 0.02], glass, { fade: [0.6, 1.6] });
      return;
    }
    const tint = warmGlass("shop");
    lights.plane(ow, oh, [x, y, 0.02], tint, { fade: [1.15, 0.85] });
    // Shelves with goods, as darker shapes against the light.
    const dim = tint.clone().multiply(new Color("#ff8f52")).multiplyScalar(0.5);
    for (const level of [0.3, 0.62]) {
      const sy = bottom + oh * level;
      lights.plane(ow * 0.92, 0.05, [x, sy, 0.026], dim);
      const goods = Math.round(ow / 0.34);
      for (let i = 0; i < goods; i++) {
        if (r(`goods-${level}-${i}`) < 0.3) continue;
        const gh = 0.14 + r(`goods-h-${level}-${i}`) * 0.2;
        const gx = x - ow * 0.42 + ((ow * 0.84) / (goods - 1)) * i;
        lights.plane(0.13 + r(`goods-w-${level}-${i}`) * 0.1, gh, [gx, sy + 0.025 + gh / 2, 0.026], dim);
      }
    }
    spills.push({ at: onFace(f, x, y, 0.9), color: NIGHT.window, power: 0.8, reach: 3.4 });
    pools.pool(ow + 3, 4, [x, 0.03, 1.3], glow(NIGHT.window, 0.55));
  };

  // The block itself: plinth, four walls, a band at every floor, a cornice.
  // Walls that can be seen are cut into a grid, so that lamp light falls off smoothly over them.
  const wallHeight = h - PLINTH;
  const wallAt = (h + PLINTH) / 2;
  const rows = Math.ceil(wallHeight / 1.2);
  const look = { map: true, fade: [1.05, 0.85] } as const;
  body.box([w + 0.12, PLINTH, d + 0.12], [0, PLINTH / 2, 0], stone);
  body.plane(w, wallHeight, [0, wallAt, hd], wall, { ...look, seg: [Math.ceil(w / 1.2), rows, 1] });
  body.plane(w, wallHeight, [0, wallAt, -hd], wall, { ...look, rot: [0, Math.PI, 0] });
  for (const side of [-1, 1]) {
    body.plane(d, wallHeight, [side * hw, wallAt, 0], wall, {
      ...look,
      rot: [0, (side * Math.PI) / 2, 0],
      seg: open[side < 0 ? 0 : 1] ? [Math.ceil(d / 1.6), rows, 1] : [1, 1, 1],
    });
  }
  for (let f = 1; f < floors; f++) body.box([w + 0.1, 0.12, d + 0.1], [0, f * storey, 0], trim);
  body.box([w + 0.16, 0.18, d + 0.16], [0, h - 0.09, 0], trim);

  // The front.
  const front: Face = { at: [0, 0, hd], turn: 0 };
  onto(front);
  for (const [i, o] of houseFront(s).entries()) {
    if (o.kind === "door") doorAt(front, o);
    else if (o.kind === "shop") shopAt(front, o);
    else windowAt(front, o, `f${i}`);
  }
  if (r("pipe") < 0.5) {
    const px = (r("pipe-side") < 0.5 ? -1 : 1) * (hw - 0.12);
    body.cyl(0.05, 0.05, h - 0.2, [px, h / 2 - 0.1, 0.09], shade, { detail: 5, open: true });
  }

  // The side walls that can be seen: fewer windows, no shutters.
  const sideCols = Math.max(1, Math.round(d / 3.4));
  for (const side of [-1, 1]) {
    if (!open[side < 0 ? 0 : 1]) continue;
    const face: Face = { at: [side * hw, 0, 0], turn: (side * Math.PI) / 2 };
    onto(face);
    for (let f = 0; f < floors; f++) {
      for (let c = 0; c < sideCols; c++) {
        const key = `s${side}-${f}-${c}`;
        if (r(key) < 0.3) continue;
        const x = -d / 2 + (d / sideCols) * (c + 0.5);
        windowAt(face, { kind: "window", x, y: f * storey + 1 + wh / 2, w: 0.85, h: wh, lit: r(`${key}-lit`) < s.lit }, key, true);
      }
    }
  }

  // The roof. A gable roof may turn its gable to the street.
  const pitch = 0.74 + r("pitch") * 0.18;
  const turned = s.roof === "gable" && r("turn") < 0.45;
  const top: Face = { at: [0, h, 0], turn: turned || (s.roof === "hip" && d > w) ? Math.PI / 2 : 0 };
  const rw = top.turn ? d : w;
  const rd = top.turn ? w : d;
  onto(top);
  let rise = 0.55;
  if (s.roof === "gable") {
    rise = (rd / 2) * Math.tan(pitch);
    const run = rd / 2 + OVERHANG;
    const len = run / Math.cos(pitch);
    const mid = rise - (run * Math.tan(pitch)) / 2;
    for (const side of [1, -1]) {
      roof.box(
        [rw + OVERHANG * 2, SLAB, len],
        [0, mid + (Math.cos(pitch) * SLAB) / 2, side * (run / 2 + (Math.sin(pitch) * SLAB) / 2)],
        tiles,
        { rot: [side * pitch, 0, 0], map: true },
      );
      for (const end of [-1, 1]) {
        roof.box([0.08, 0.24, len + 0.04], [end * (rw / 2 + OVERHANG), mid, side * (run / 2)], trim, {
          rot: [side * pitch, 0, 0],
        });
      }
    }
    roof.box([rw + OVERHANG * 2 + 0.08, 0.13, 0.36], [0, rise + SLAB + 0.03, 0], ridge);
    body.faces(
      [
        [
          [rw / 2, 0, rd / 2],
          [rw / 2, 0, -rd / 2],
          [rw / 2, rise, 0],
        ],
        [
          [-rw / 2, 0, -rd / 2],
          [-rw / 2, 0, rd / 2],
          [-rw / 2, rise, 0],
        ],
      ],
      wall,
      { map: true },
    );
  } else if (s.roof === "hip") {
    rise = (rd / 2) * Math.tan(pitch) * 0.9;
    const bx = rw / 2 + OVERHANG;
    const bz = rd / 2 + OVERHANG;
    const rx = (rw - rd) / 2;
    const y0 = 0.07;
    roof.box([bx * 2, 0.14, bz * 2], [0, 0, 0], trim);
    roof.faces(
      [
        [
          [-bx, y0, bz],
          [bx, y0, bz],
          [rx, rise, 0],
          [-rx, rise, 0],
        ],
        [
          [bx, y0, -bz],
          [-bx, y0, -bz],
          [-rx, rise, 0],
          [rx, rise, 0],
        ],
        [
          [bx, y0, bz],
          [bx, y0, -bz],
          [rx, rise, 0],
        ],
        [
          [-bx, y0, -bz],
          [-bx, y0, bz],
          [-rx, rise, 0],
        ],
      ],
      tiles,
      { map: true },
    );
    for (const end of rx > 0.2 ? [-1, 1] : [0]) roof.ball(0.13, [end * rx, rise + 0.07, 0], ridge, { detail: 0 });
  } else {
    // A flat roof behind a low wall, with a hatch.
    for (const side of [-1, 1]) {
      body.box([w + 0.1, rise, 0.24], [0, rise / 2, side * (hd - 0.07)], wall, { map: true });
      body.box([0.24, rise, d - 0.38], [side * (hw - 0.07), rise / 2, 0], wall, { map: true });
      roof.box([w + 0.24, 0.09, 0.38], [0, rise + 0.045, side * (hd - 0.07)], trim);
      roof.box([0.38, 0.09, d - 0.38], [side * (hw - 0.07), rise + 0.045, 0], trim);
    }
    roof.box([w - 0.3, 0.1, d - 0.3], [0, 0.05, 0], tiles, { map: true });
    const hatch = (r("hatch") - 0.5) * (w - 3);
    roof.box([1.3, 0.75, 1.5], [hatch, 0.42, -d * 0.18], wall, { round: 0.04 });
    roof.box([1.5, 0.09, 1.7], [hatch, 0.84, -d * 0.18], ridge);
  }

  // Dormers on a roof that slopes towards the street, a small diamond window in a gable that faces it.
  if (s.roof === "gable" && !turned) {
    const count = r("dormers") < 0.35 ? 0 : w > 7 ? 2 : 1;
    for (let i = 0; i < count; i++) {
      const dx = count === 1 ? (r("dormer-x") - 0.5) * (w - 3.4) : (i - 0.5) * (w * 0.46);
      const dz = hd - 0.85;
      const base = (hd - dz) * Math.tan(pitch);
      const dh = 1.05;
      const half = 0.62;
      body.box([half * 2, dh + 0.3, 1.5], [dx, base + dh / 2 - 0.15, dz - 0.75], wall, { map: true });
      const eave = base + dh;
      const peak = eave + 0.48;
      const hang = half + 0.16;
      roof.faces(
        [
          [
            [dx + hang, eave - 0.1, dz + 0.14],
            [dx + hang, eave - 0.1, dz - 1.7],
            [dx, peak, dz - 1.7],
            [dx, peak, dz + 0.14],
          ],
          [
            [dx - hang, eave - 0.1, dz - 1.7],
            [dx - hang, eave - 0.1, dz + 0.14],
            [dx, peak, dz + 0.14],
            [dx, peak, dz - 1.7],
          ],
        ],
        tiles,
        { map: true },
      );
      body.faces(
        [
          [
            [dx - half, eave, dz],
            [dx + half, eave, dz],
            [dx, peak - 0.1, dz],
          ],
        ],
        trim,
      );
      const lit = r(`dormer-${i}`) < s.lit * 1.2;
      const pane: Vec3 = [dx, base + dh * 0.52, dz + 0.02];
      body.box([0.86, 0.09, 0.1], [dx, base + dh * 0.52 - 0.42, dz + 0.05], trim);
      if (lit) {
        lights.plane(0.74, 0.74, pane, warmGlass(`dormer-${i}`), { fade: [1.2, 0.8] });
        spills.push({ at: onFace(top, dx, pane[1], dz + 0.5), color: NIGHT.window, power: 0.5, reach: 2 });
      } else {
        body.plane(0.74, 0.74, pane, glass, { fade: [0.6, 1.6] });
      }
      body.plane(0.05, 0.74, [dx, pane[1], dz + 0.035], shade);
    }
  } else if (turned) {
    const ay = rise * 0.4;
    const size = Math.min(0.8, rise * 0.26);
    const gable: Face = { at: [0, h, hd], turn: 0 };
    onto(gable);
    body.box([size + 0.2, size + 0.2, 0.08], [0, ay, 0.04], trim, { rot: [0, 0, Math.PI / 4] });
    if (r("attic") < s.lit * 1.3) {
      lights.plane(size, size, [0, ay, 0.085], warmGlass("attic"), { rot: [0, 0, Math.PI / 4] });
      spills.push({ at: onFace(gable, 0, ay, 0.5), color: NIGHT.window, power: 0.5, reach: 2 });
    } else {
      body.plane(size, size, [0, ay, 0.085], glass, { rot: [0, 0, Math.PI / 4] });
    }
    onto(top);
  }

  // The chimney: never quite straight.
  if (s.chimney) {
    const cx = (r("chimney-x") < 0.5 ? -1 : 1) * rw * (0.16 + r("chimney-o") * 0.16);
    const cz = s.roof === "flat" ? -rd * 0.25 : (r("chimney-z") - 0.5) * 0.9;
    const ch = (s.roof === "flat" ? 1.5 : rise * 0.75) + 0.5 + r("chimney-h") * 0.6;
    const cy = s.roof === "flat" ? ch / 2 : rise + 0.5 + r("chimney-h") * 0.5 - ch / 2;
    const lean: Vec3 = [(r("lean-x") - 0.5) * 0.12, r("lean-y") * 0.5, (r("lean-z") - 0.5) * 0.14];
    body.box([0.62, ch, 0.62], [cx, cy, cz], stone, { rot: lean, fade: [1, 0.8] });
    body.box([0.8, 0.12, 0.8], [cx - lean[2] * ch * 0.5, cy + ch / 2, cz + lean[0] * ch * 0.5], trim, { rot: lean });
    body.cyl(0.11, 0.14, 0.34, [cx - lean[2] * ch * 0.6, cy + ch / 2 + 0.2, cz + lean[0] * ch * 0.6], shade, {
      rot: lean,
      detail: 6,
    });
  }

  return {
    body: body.build(spills),
    roof: roof.build(spills),
    lights: lights.empty ? null : lights.build(),
    pools: pools.empty ? null : pools.build(),
  };
};

const BOTH: readonly [boolean, boolean] = [true, true];

/**
 * A toy house: painted walls, a tiled roof, framed windows, some of them
 * lit. One draw call each for the walls, the roof and the lit panes.
 */
export const House: React.FC<
  Partial<HouseSpec> & {
    /** The middle of its footprint, on the ground. */
    readonly position?: Vec3;
    /** At 0 the front faces +Z. */
    readonly rotationY?: number;
    /** Whether the left and the right side wall (seen from the front) can be seen; a hidden one gets no windows. */
    readonly open?: readonly [boolean, boolean];
    /** Lamps near it (world coordinates) that warm its walls. */
    readonly lamps?: readonly Spill[];
    /** Its own pools of light on the ground before lit windows and the door; off where the ground does that itself. */
    readonly pool?: boolean;
    /** Draw the lit windows mirrored under the ground too, for a wet road in front. */
    readonly mirror?: boolean;
  }
> = ({
  position = [0, 0, 0],
  rotationY = 0,
  width = 6.5,
  depth = 8,
  height = 5.6,
  roof = "gable",
  color = 0,
  lit = 0.4,
  door = true,
  chimney = true,
  seed = "house",
  open = BOTH,
  lamps,
  pool = true,
  mirror = false,
}) => {
  const [x, y, z] = position;
  const [left, right] = open;
  const built = useMemo(
    () =>
      buildHouse(
        { width, depth, height, roof, color, lit, door, chimney, seed },
        [left, right],
        lamps ? nearby(lamps, [x, y, z], rotationY) : [],
      ),
    [width, depth, height, roof, color, lit, door, chimney, seed, left, right, lamps, x, y, z, rotationY],
  );

  return (
    <group position={[x, y, z]} rotation={[0, rotationY, 0]}>
      <Painted geometry={built.body} finish="planks" />
      <Painted geometry={built.roof} finish="tiles" />
      {built.lights ? <Glowing geometry={built.lights} mirror={mirror ? 2.6 : undefined} /> : null}
      {pool && built.pools ? <Pools geometry={built.pools} /> : null}
    </group>
  );
};
