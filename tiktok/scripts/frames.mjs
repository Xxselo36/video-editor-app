// Renders frames of a composition and tiles them into one contact sheet,
// so a video can be checked without watching it.
//
//   node scripts/frames.mjs <CompositionId> [--count=12 | --frames=0,30,60]
//                           [--from=0 --to=last] [--scale=0.25] [--cols=6] [--out=<dir>]
//                           [--entry=src/index.ts] [--gl=swangle]
//
// --entry takes another file that calls registerRoot(), to render one video
// without bundling the others.
// --gl picks Chrome's OpenGL backend. The default, swangle, renders WebGL
// (the 3D scenes) on a machine without a graphics card.
//
// Prints the path of the sheet and which frame each tile shows.
import { bundle } from "@remotion/bundler";
import { openBrowser, renderStill, selectComposition } from "@remotion/renderer";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { findBrowser } from "./browser.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const [id, ...rest] = process.argv.slice(2);
if (!id) {
  console.error("usage: node scripts/frames.mjs <CompositionId> [--count=12] [--frames=a,b,c] [--from=n] [--to=n] [--scale=0.25] [--cols=6] [--out=dir]");
  process.exit(1);
}
const opt = Object.fromEntries(
  rest.map((a) => {
    const [k, v] = a.replace(/^--/, "").split("=");
    return [k, v ?? "true"];
  }),
);
const scale = Number(opt.scale ?? 0.25);
const cols = Number(opt.cols ?? 6);
const out = path.resolve(opt.out ?? path.join(os.tmpdir(), `frames-${id}-${process.pid}`));
fs.mkdirSync(out, { recursive: true });

const serveUrl = await bundle({
  entryPoint: path.resolve(root, opt.entry ?? "src/index.ts"),
  publicDir: path.join(root, "public"),
});
const browserExecutable = findBrowser();
const chromiumOptions = { gl: opt.gl ?? "swangle" };
const browser = await openBrowser("chrome", { browserExecutable, chromiumOptions });
const composition = await selectComposition({ serveUrl, id, puppeteerInstance: browser, chromiumOptions });

const last = composition.durationInFrames - 1;
let frames;
if (opt.frames) {
  frames = opt.frames.split(",").map(Number);
} else {
  const from = Number(opt.from ?? 0);
  const to = Math.min(last, Number(opt.to ?? last));
  const count = Math.max(2, Number(opt.count ?? 12));
  frames = Array.from({ length: count }, (_, i) => Math.round(from + ((to - from) * i) / (count - 1)));
}
frames = [...new Set(frames.filter((f) => f >= 0 && f <= last))];

const font = path.join(root, "public/fonts/InterDisplay-Bold.ttf").replace(/:/g, "\\:");
const tiles = [];
const started = Date.now();
for (const [i, frame] of frames.entries()) {
  const raw = path.join(out, `raw-${String(i).padStart(3, "0")}.jpg`);
  const tile = path.join(out, `tile-${String(i).padStart(3, "0")}.jpg`);
  await renderStill({
    composition,
    serveUrl,
    frame,
    output: raw,
    imageFormat: "jpeg",
    scale,
    puppeteerInstance: browser,
    chromiumOptions,
  });
  const seconds = (frame / composition.fps).toFixed(1);
  execFileSync("ffmpeg", [
    "-v", "error", "-y", "-i", raw,
    "-vf", `drawtext=fontfile=${font}:text='f${frame}  ${seconds}s':x=8:y=8:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=5`,
    tile,
  ]);
  fs.rmSync(raw);
  tiles.push(tile);
}
const perFrame = (Date.now() - started) / frames.length / 1000;
await browser.close({ silent: true });

const rows = Math.ceil(tiles.length / cols);
const sheet = path.join(out, `${id}-sheet.jpg`);
execFileSync("ffmpeg", [
  "-v", "error", "-y", "-framerate", "1", "-pattern_type", "glob", "-i", path.join(out, "tile-*.jpg"),
  "-vf", `tile=${Math.min(cols, tiles.length)}x${rows}:padding=4:color=0x333333`, "-frames:v", "1", sheet,
]);
for (const t of tiles) fs.rmSync(t);

console.log(`${id}: ${composition.width}x${composition.height}, ${composition.fps} fps, ${composition.durationInFrames} frames (${(composition.durationInFrames / composition.fps).toFixed(1)} s)`);
console.log(`tiles (row by row): ${frames.map((f) => `f${f}`).join(" ")}`);
console.log(`${perFrame.toFixed(1)} s per frame`);
console.log(`sheet: ${sheet}`);
process.exit(0);
