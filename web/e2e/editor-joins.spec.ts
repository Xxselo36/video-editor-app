/**
 * Proxy mode, frame-exact joins (round 3, wordcuts10-flash-frames): the
 * editor plays the proxy and jumps over every cut itself (lib/editPlayback
 * EditPlayer). Cut footage must never be on screen — dropping one kept
 * frame at a join is fine.
 *
 * The proxy here is a frame-numbered video (ffmpeg drawtext: frame number
 * and time burned in, 30 fps, a keyframe a second, like the real proxy;
 * for the proxy of a 50, 59.94 or 60 fps video, every second frame of it,
 * 25, 29.97 or 30 fps — its clips start and end on odd frames too, which
 * that proxy doesn't have),
 * served for the job's /proxy-video with ranges. The timeline has 60+ clips
 * (0.1–0.8 s, frame-exact and ms edges, splits, one reordered pair), and a
 * probe on requestVideoFrameCallback records every presented frame's
 * mediaTime while the edit plays through: no frame may come from a cut
 * range (the render's frame grid: a clip keeps frames
 * [round(start·30), round(end·30))). A cut frame counts against the
 * player unless the page could not act (no animation frame for > 40 ms
 * while the jump was due) or the media pipeline itself leapt two or more
 * frames past its cadence (one above 1x, and a sped-up clip of two output
 * frames or less: a CPU-starved machine), or dropped the last kept frame
 * by itself far from a landing; those are reported and may be at most two
 * per run. Where the pipeline stood still in a clip after its landing, its
 * join may drop two kept frames (round 11: the frame clock runs ahead of
 * the frames then), and where the page stood still before a clip's jump,
 * what that join drops doesn't count (at most two such joins per run, not
 * counted with the others). A join mostly shows its clip's last kept frame (round
 * 4: the jump is asked on it; the first frames after play or a landing,
 * callbacks running late and seeks that came late go a frame early on
 * purpose; clips of 6 frames or less don't count: the renderer settling
 * after their landing, round 10). Desktop and pixel7, a
 * v2 build (E2E_EDITOR_V2=1); JOINS_DUMP=1 attaches every frame (with the
 * element's clock at its callback), the element's clock at each animation
 * frame, and when the player asked for each jump.
 */
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { openWithStorage } from "./support/app";
import { openVorschau } from "./support/vorschau";

// (@alone: see playwright.config.ts)
const TAG = { tag: ["@editor-v2", "@alone"] };
// A trace screenshots every frame: that load is not what is measured here.
test.use({ trace: "off" });
const TOUR_DONE = { "cleocuts.editor.tourDone.v1": "1" };
/** The proxy's frames: `fps` a second, each the video's `every`-th one. */
type Grid = { fps: number; every: number };
const AT_30: Grid = { fps: 30, every: 1 };

/** The frame-numbered proxy (built once per machine; ~2 MB). */
function frameVideo({ fps }: Grid = AT_30): Buffer {
  const rate = Number.isInteger(fps) ? String(fps) : "30000/1001";
  const dir = join(tmpdir(), "cleocuts-e2e");
  const file = join(dir, fps === 30 ? "frames-v1.webm" : `frames-v1-${rate.replace("/", "x")}.webm`);
  if (!existsSync(file)) {
    mkdirSync(dir, { recursive: true });
    const tmp = join(dir, `frames-v1-${rate.replace("/", "x")}.${process.pid}.tmp.webm`);
    const text =
      "drawtext=text='%{frame_num}':x=(w-tw)/2:y=(h-th)/2:fontsize=96:fontcolor=white," +
      "drawtext=text='%{pts\\:hms}':x=20:y=40:fontsize=28:fontcolor=0xFFD166";
    const run = (vf: string[]) =>
      execFileSync("ffmpeg", [
        "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", `color=c=0x202830:s=360x640:r=${rate}:d=36`,
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=36",
        ...vf,
        "-c:v", "libvpx", "-b:v", "400k", "-g", String(Math.round(fps)), "-deadline", "realtime", "-cpu-used", "16",
        "-c:a", "libvorbis", "-f", "webm", tmp,
      ]);
    try {
      run(["-vf", text]);
    } catch {
      run([]); // an ffmpeg without drawtext / fonts: the frame times still say it all
    }
    renameSync(tmp, file);
  }
  return readFileSync(file);
}

/** /proxy-video of every job answers with `media`, ranges included. */
async function routeProxy(page: Page, media: Buffer) {
  await page.route("**/proxy-video*", async (route) => {
    const total = media.length;
    const m = /bytes=(\d*)-(\d*)/.exec(route.request().headers()["range"] ?? "");
    const a = m?.[1] ? Number(m[1]) : 0;
    const b = m?.[2] ? Math.min(total - 1, Number(m[2])) : total - 1;
    await route.fulfill({
      status: m ? 206 : 200,
      headers: {
        "content-type": "video/webm",
        "accept-ranges": "bytes",
        "content-length": String(b - a + 1),
        ...(m ? { "content-range": `bytes ${a}-${b}/${total}` } : {}),
      },
      body: media.subarray(a, b + 1),
    });
  });
}

type Seg = { start: number; end: number; speed?: number };

/** 60+ short clips over the 35 s clip: frame-exact edges (trims) and ms
 *  edges (text cuts) by turns, every 9th a split, one reordered pair. */
function manyClips(speedAt?: (i: number) => number, { fps, every }: Grid = AT_30): Seg[] {
  // (a fast video's cuts, as the editor's trims store them: on its own
  // frames, a start and an end on an odd one by turns)
  const onFrame = (x: number, odd: number) => (Math.round(x * fps) * every + (odd % every)) / (fps * every);
  const lens = [0.1, 0.37, 0.2, 0.5, 0.8, 0.133, 0.3];
  const gaps = [0.1, 0.3, 0.15, 0.2];
  const out: Seg[] = [];
  let t = 0.5;
  for (let i = 0; t < 33.5; i++) {
    const snap = (x: number, odd: number) =>
      every > 1 ? onFrame(x, odd) : i % 2 ? Math.round(x * fps) / fps : Math.round(x * 1000) / 1000;
    // (a split starts on the frame the clip before it ends on)
    const start = every > 1 && i % 9 === 5 ? out[i - 1].end : snap(t, i);
    const end = snap(t + lens[i % lens.length], i >> 1);
    out.push({ start, end, ...(speedAt ? { speed: speedAt(i) } : {}) });
    t = i % 9 === 4 ? end : end + gaps[i % gaps.length];
  }
  const a = out.length - 3;
  [out[a], out[a + 1]] = [out[a + 1], out[a]];
  return out;
}

type Frame = [mediaTime: number, presented: number, presentationTime: number, expectedDisplayTime?: number, callbackAt?: number, clock?: number];
type Run = { frames: Frame[]; raf: number[]; seeks?: [at: number, to: number][]; rafClock?: number[] };

/** The editor's player, and the project page's (the same EditPlayer). */
const EDITOR = { video: "editor-video", play: "ed-play" };
const VORSCHAU = { video: "preview-video", play: "preview-play" };

/** Plays the whole edit from its start; every presented frame's mediaTime. */
async function playThrough(page: Page, segs: Seg[], on = EDITOR): Promise<Run> {
  const v = page.getByTestId(on.video);
  await v.evaluate((el) => {
    const video = el as HTMLVideoElement;
    const w = window as unknown as { __frames: Frame[] };
    w.__frames = [];
    const cb: VideoFrameRequestCallback = (now, md) => {
      w.__frames.push([md.mediaTime, md.presentedFrames, md.presentationTime, md.expectedDisplayTime, now, video.currentTime]);
      video.requestVideoFrameCallback(cb);
    };
    // the jumps (seeks) the player made: when it asked, and to where
    const sk = window as unknown as { __seeks: [number, number][] };
    sk.__seeks = [];
    const ct = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, "currentTime")!;
    Object.defineProperty(video, "currentTime", {
      configurable: true,
      get() {
        return ct.get!.call(this);
      },
      set(x: number) {
        sk.__seeks.push([performance.now(), x]);
        ct.set!.call(this, x);
      },
    });
    video.requestVideoFrameCallback(cb);
    // the page's own animation frames: when the main thread ran at all
    const r = window as unknown as { __raf: number[]; __rafClock: number[] };
    r.__raf = [];
    r.__rafClock = [];
    const tick = (now: number) => {
      r.__raf.push(now);
      // (the element's clock at each animation frame, as the player reads it)
      r.__rafClock.push(video.currentTime);
      if (r.__raf.length < 20_000) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
  const outDur = segs.reduce((a, s) => a + (s.end - s.start) / (s.speed ?? 1), 0);
  await page.locator(`[data-testid="${on.play}"]:visible`).first().click();
  // EditPlayer pauses at the end of the timeline
  await expect
    .poll(() => v.evaluate((el) => (el as HTMLVideoElement).paused), { timeout: (outDur + 20) * 1000, intervals: [500] })
    .toBe(true);
  const run = await page.evaluate(() => {
    const w = window as unknown as { __frames: Frame[]; __raf: number[]; __seeks: [number, number][]; __rafClock: number[] };
    return { frames: w.__frames, raf: w.__raf, seeks: w.__seeks, rafClock: w.__rafClock };
  });
  if (process.env.JOINS_DUMP) await test.info().attach("joins.json", { body: JSON.stringify(run), contentType: "application/json" });
  return run;
}

/** The frames' grid offset (a container's start offset, under half a frame). */
const phaseOf = (frames: Frame[], fps: number) => {
  const ph = frames.map(([m]) => m - Math.round(m * fps) / fps).sort((a, b) => a - b);
  return ph[Math.floor(ph.length / 2)] ?? 0;
};

/** The main thread stood still (no animation frame for over 40 ms) in
 *  the refreshes before wall time `at`, while the jump away from a frame
 *  shown at `at` was due: nothing on the page could act then — the
 *  machine (a parallel run), not the player. */
function stalled(raf: number[], at: number): boolean {
  let prev = -Infinity;
  for (const t of raf) {
    if (t > at) return at - prev > 40;
    if (t - prev > 40 && t > at - 70) return true;
    prev = t;
  }
  return at - prev > 40;
}

/** `leapBy`: how many frames past the steps before it a frame must come to
 *  count as the pipeline's leap (2 at 1x; above 1x, where the time-stretched
 *  clock moves in uneven steps, 1). */
function check({ frames, raf, seeks = [] }: Run, segs: Seg[], leapBy = 2, { fps: FPS, every }: Grid = AT_30) {
  const ph = phaseOf(frames, FPS);
  const kOf = (m: number) => Math.round((m - ph) * FPS);
  // The clips' frames of the file: the video's kept ones that it has.
  const range = segs.map((s) => {
    const video = [Math.round(s.start * FPS * every + 1e-6), Math.round(s.end * FPS * every - 1e-6)];
    return [Math.ceil(video[0] / every), Math.ceil(video[1] / every)] as const;
  });
  const isCut = (m: number) => !range.some(([a, b]) => kOf(m) >= a && kOf(m) < b);
  // A cut frame is the player's unless the main thread stood still when
  // the jump was due, or the media pipeline leapt: the frame came two or
  // more frames further on than any step of the few frames before it, the
  // ones between never shown (a CPU-starved machine — a parallel run — at
  // a speed above 1: the time-stretched clock catching up in a jump).
  // Above 1x a clip of two output frames or less (a 0.13 s clip at 2x)
  // is over before a landing's clock has settled on a starved machine:
  // counted with those, never at 1x.
  // The landing frames: the first near each jump's target after it was asked.
  const lands = seeks.map(([at, to]) => frames.findIndex(([x, , pt]) => pt > at && Math.abs(x - to) <= 1.5 / FPS)).filter((j) => j >= 0);
  const sinceLand = (i: number) => {
    const j = Math.max(-1, ...lands.filter((x) => x <= i));
    return j < 0 ? Infinity : i - j;
  };
  const cut: number[] = [];
  let cutInStall = 0;
  let cutShort = 0;
  frames.forEach(([m, , at], i) => {
    if (!isCut(m)) return;
    const k = kOf(m);
    const prev = frames.slice(Math.max(0, i - 6), i).map(([x]) => kOf(x));
    // (inside the clips: a jump over a cut is the player's step)
    const inOne = (x: number, y: number) => range.some(([a, b]) => x >= a && y < b);
    const steps = prev.slice(1).flatMap((x, j) => (x > prev[j] && inOne(prev[j], x) ? [x - prev[j]] : []));
    const p = prev[prev.length - 1];
    const leap = p !== undefined && !isCut(frames[i - 1][0]) && steps.length >= 3 && k - p >= Math.max(...steps) + leapBy;
    const from = p === undefined ? -1 : range.findIndex(([a, b]) => p >= a && p < b);
    const speed = from >= 0 ? (segs[from].speed ?? 1) : 1;
    const short = from >= 0 && speed > 1 && (range[from][1] - range[from][0]) / speed <= 2;
    // …or the pipeline dropped the frame before it (a kept one) by itself,
    // far from a landing: the cut frame presented in its slot (presentedFrames
    // one on) after steady steps of one, the 6th frame after the landing or
    // later — no clock or callback sees that coming (round 10's idle run:
    // 812 → 814, the 14th). Not sooner: there the renderer settles, and the
    // player goes a frame early on purpose (LAND_WARM_FRAMES).
    const steady = prev.length >= 4 && prev.slice(-4).every((x, j, a) => j === 0 || x === a[j - 1] + 1);
    const lastKept = range.some(([a, b]) => k - 1 >= a && k - 1 < b);
    const dropped = p !== undefined && k - p === 2 && lastKept && steady && frames[i][1] - frames[i - 1][1] === 1 && sinceLand(i) > 5;
    if (stalled(raf, at) || leap || dropped) cutInStall++;
    else if (short) cutShort++;
    else cut.push(k);
  });
  let joins = 0;
  for (let i = 1; i < frames.length; i++) if (kOf(frames[i][0]) !== kOf(frames[i - 1][0]) + 1) joins++;
  const shown = new Set(frames.map(([m]) => kOf(m)));
  // (frames presented while the page stood still — their callbacks never
  // ran, presentedFrames went on as far as the media frames did — were on
  // screen too: round 10's run, 873 → 877 with three presentations
  // between, 150 ms without a callback, read as two kept frames dropped)
  for (let i = 1; i < frames.length; i++) {
    const [a, b] = [kOf(frames[i - 1][0]), kOf(frames[i][0])];
    if (b - a > 1 && frames[i][1] - frames[i - 1][1] === b - a) for (let k = a + 1; k < b; k++) shown.add(k);
  }
  // clip ends that jump (not a split, not the timeline's end): how many of
  // their last kept frames never showed
  const endAt = range.map((_, i) => i).filter((i) => i + 1 < range.length && range[i + 1][0] !== range[i][1]);
  const ends = endAt.map((i) => range[i]);
  const dropsAt = ends.map(([a, b]) => {
    let n = 0;
    for (let k = b - 1; k >= a && !shown.has(k); k--) n++;
    return n;
  });
  // (a clip of 6 frames or less ends on a landing's first frames, where
  // the clock starts again and the renderer settles — it drops a frame
  // there now and then, round 10: the player jumps a frame early on
  // purpose, its last frame may go)
  const early = (i: number) => ends[i][1] - ends[i][0] <= 6;
  const longer = dropsAt.filter((_, i) => !early(i));
  const lastShown = longer.filter((n) => n === 0).length;
  // Clips at 1x whose frames the media pipeline held up: two presentations
  // one after the other (presentedFrames one on), after the clip's landing
  // frame, two and a half frame slots apart or more (round 11's pixel7 run:
  // 788 → 789 100 ms after a landing, the element's clock 787.83 → 789.03 —
  // the player's frame clock then runs ahead of the frames, its seam two
  // frames early at that clip's end; 21 of 142 dumped 1x runs had such a
  // stand, about 100 ms, all but one right after a landing's first step,
  // and 3 of them dropped two kept frames there). A join there may drop two
  // kept frames, at most two such joins per run; three or more count as at
  // any other join.
  const stalledClips = new Set<number>();
  for (let i = 1; i < frames.length; i++) {
    const [a, b] = [kOf(frames[i - 1][0]), kOf(frames[i][0])];
    const c = range.findIndex(([s, e]) => a >= s && a < e);
    if (c < 0 || (segs[c].speed ?? 1) !== 1 || b <= a || b >= range[c][1] || frames[i][1] - frames[i - 1][1] !== 1 || sinceLand(i - 1) < 1) continue;
    if (frames[i][2] - frames[i - 1][2] >= (2.5 * 1000) / FPS) stalledClips.add(c);
  }
  // …and clips whose end the page could not act on: no animation frame for
  // over 40 ms between the clip's last frame with a callback and the jump
  // asked at its end (round 11's pixel7 run: 267 ms — the video stood still
  // too, presentedFrames up 2 in 300 ms, while its clock ran on: eight kept
  // frames never presented; 4 of 13136 dumped 1x joins had such a stand).
  // That join's loss doesn't count either, within the same two per run.
  const pageStalled = (c: number) => {
    const last = frames.filter(([m]) => kOf(m) >= range[c][0] && kOf(m) < range[c][1]).at(-1);
    const jump = last && seeks.find(([at]) => at > last[2]);
    if (!last || !jump) return false;
    const ticks = [last[2], ...raf.filter((t) => t > last[2] && t < jump[0]), jump[0]];
    return ticks.some((t, j) => j > 0 && t - ticks[j - 1] > 40);
  };
  const stallDrop = (n: number, i: number) => (n === 2 && stalledClips.has(endAt[i])) || (n >= 2 && pageStalled(endAt[i]));
  const drop2 = (n: number, i: number) => n >= 2 && ends[i][1] - ends[i][0] > 2 && !stallDrop(n, i);
  const dropped2 = dropsAt.filter(drop2).length;
  const stallDrops = dropsAt.filter((n, i) => ends[i][1] - ends[i][0] > 2 && stallDrop(n, i)).length;
  // the same at the clips playing at 1x (all of them in a 1x edit)
  const at1x = (i: number) => (segs[endAt[i]].speed ?? 1) === 1;
  const longer1x = dropsAt.filter((_, i) => at1x(i) && !early(i));
  const lastShown1x = longer1x.filter((n) => n === 0).length;
  const dropped2at1x = dropsAt.filter((n, i) => at1x(i) && drop2(n, i)).length;
  // frames the pipeline itself skipped inside a clip (a busy machine); and
  // inside the 1x clips only (a sped-up clip steps unevenly, idle: 60–100
  // "skips" in the 1.5x test — no sign of a busy machine)
  let skipped = 0;
  let skipped1x = 0;
  for (let i = 1; i < frames.length; i++) {
    const a = kOf(frames[i - 1][0]);
    const b = kOf(frames[i][0]);
    const at = b - a >= 2 ? range.findIndex(([s, e]) => a >= s && b < e) : -1;
    if (at < 0) continue;
    skipped++;
    if ((segs[at].speed ?? 1) === 1) skipped1x++;
  }
  // jumps that reached the pipeline late (a busy machine): a frame of the
  // old position presented more than REACH_MS (4 ms) after the jump was
  // asked — the player then jumps up to two frames early for the next
  // REACH_JOINS (8) joins, as its seeks take (lib/editPlayback reachMs)
  let slowSeeks = 0;
  seeks.forEach(([at, to], s) => {
    const next = seeks[s + 1]?.[0] ?? Infinity;
    for (const [m, , pt] of frames) {
      if (!(pt > at && pt < next)) continue;
      if (Math.abs(m - to) <= 1.5 / FPS) break; // landed
      if (pt - at > 4) {
        slowSeeks++;
        break;
      }
    }
  });
  return { cut, cutInStall, cutShort, joins, lastShown, ends: longer.length, dropped2, stallDrops, skipped, skipped1x, lastShown1x, ends1x: longer1x.length, dropped2at1x, slowSeeks };
}

async function seedMany(stub: import("./support/fixtures").Stub, segs: Seg[], { fps, every }: Grid = AT_30) {
  const rates = every > 1 ? { fps: Math.round(fps * every * 1e4) / 1e4, proxy_fps: Math.round(fps * 1e4) / 1e4 } : {};
  const job = await stub.seed("review_speech", { proxy: "on", ...rates });
  const j0 = (await stub.job(job.id))!;
  const r = await stub.api.post(`/jobs/${job.id}/edit-segments`, {
    data: { segments: segs, base_rev: j0.edit_rev ?? 0, rev: Math.floor(Date.now() * 1000) },
    timeout: 120_000,
  });
  expect(r.ok(), await r.text()).toBe(true);
  return job;
}

async function open(page: Page, jobId: string, n: number) {
  await openWithStorage(page, `/app/edit/${jobId}`, TOUR_DONE);
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/)).toHaveCount(n, { timeout: 30_000 });
  await expect
    .poll(() => page.getByTestId("editor-video").evaluate((v) => (v as HTMLVideoElement).readyState), { timeout: 30_000 })
    .toBeGreaterThanOrEqual(2);
  expect(await page.getByTestId("editor-video").getAttribute("src")).toMatch(/proxy-video/);
}

test.describe("proxy playback: no cut frame at any join (wordcuts10)", TAG, () => {
  test.describe.configure({ timeout: 180_000 });

  test("every presented frame across 50+ joins is a kept frame; at most one kept frame dropped per join", async ({ page, stub }) => {
    const media = frameVideo();
    const segs = manyClips();
    const job = await seedMany(stub, segs);
    await routeProxy(page, media);
    await open(page, job.id, segs.length);
    const run = await playThrough(page, segs);
    const r = check(run, segs);
    test.info().annotations.push({ type: "joins", description: JSON.stringify({ ...r, cut: r.cut.slice(0, 20), frames: run.frames.length }) });
    expect(r.joins).toBeGreaterThanOrEqual(50);
    expect(r.cut, "frames from cut ranges were on screen").toEqual([]);
    expect(r.cutShort).toBe(0);
    expect(r.cutInStall).toBeLessThanOrEqual(2);
    // A join drops at most its last kept frame, and mostly none. A busy
    // machine (the pipeline skipping frames by itself, a jump that reached
    // it late) makes the player jump a frame earlier on purpose: a little
    // slack then — a late jump's for the joins after it (all at 1x here);
    // a clip the pipeline or the page stood still in counts apart
    // (stallDrops).
    const busy = r.skipped > 3 || r.slowSeeks > 0;
    expect(r.dropped2).toBeLessThanOrEqual(busy ? Math.max(4, Math.ceil(r.skipped / 2), 1 + 8 * r.slowSeeks) : 1);
    expect(r.stallDrops).toBeLessThanOrEqual(2);
    expect(r.lastShown / r.ends).toBeGreaterThan(busy ? 0.5 : 0.75);
  });

  test("clips at 1.5x and 2x: still no cut frame", async ({ page, stub }) => {
    const media = frameVideo();
    const segs = manyClips((i) => [1, 1.5, 2][i % 3]);
    const job = await seedMany(stub, segs);
    await routeProxy(page, media);
    await open(page, job.id, segs.length);
    const run = await playThrough(page, segs);
    const r = check(run, segs, 1);
    test.info().annotations.push({ type: "joins", description: JSON.stringify({ ...r, cut: r.cut.slice(0, 20), frames: run.frames.length }) });
    expect(r.joins).toBeGreaterThanOrEqual(50);
    expect(r.cut, "frames from cut ranges were on screen").toEqual([]);
    expect(r.cutInStall + r.cutShort).toBeLessThanOrEqual(2);
    // The 1x clips — each after a sped-up one — as in a 1x edit: at most
    // their last kept frame dropped, mostly none (round 5 dropped two at
    // 15–18 of their 18 joins: the 2x callbacks read as heavy load, the
    // margin held into them), the same slack on a busy machine — judged by
    // the frames skipped inside the 1x clips (round 6 counted the sped-up
    // clips' uneven steps too: the slack always on, the check vacuous) and
    // by jumps that reached the pipeline late (round 10, a run under extra
    // load: one 23 ms late, two kept frames at the three 1x joins after it
    // — a third of the joins after one are at 1x).
    const busy = r.skipped1x > 3 || r.slowSeeks > 0;
    expect(r.dropped2at1x).toBeLessThanOrEqual(busy ? Math.max(4, Math.ceil(r.skipped1x / 2), 1 + 3 * r.slowSeeks) : 1);
    expect(r.stallDrops).toBeLessThanOrEqual(2);
    expect(r.lastShown1x / r.ends1x).toBeGreaterThan(busy ? 0.5 : 0.75);
  });

  // Every second frame of the video (previewSync proxyGrid): the cuts on
  // the video's frames, the proxy's own frame the one that shows.
  for (const [video, grid] of [
    ["50", { fps: 25, every: 2 }],
    ["59.94", { fps: 30000 / 1001, every: 2 }],
    ["60", { fps: 30, every: 2 }],
  ] as const) {
    test(`the proxy of a ${video} fps video (every second frame): cuts on odd frames too, no cut frame at any join`, async ({
      page,
      stub,
    }) => {
      const media = frameVideo(grid);
      const segs = manyClips(undefined, grid);
      const job = await seedMany(stub, segs, grid);
      await routeProxy(page, media);
      await open(page, job.id, segs.length);
      const run = await playThrough(page, segs);
      const r = check(run, segs, 2, grid);
      test.info().annotations.push({ type: "joins", description: JSON.stringify({ ...r, cut: r.cut.slice(0, 20), frames: run.frames.length }) });
      expect(r.joins).toBeGreaterThanOrEqual(50);
      expect(r.cut, "frames from cut ranges were on screen").toEqual([]);
      expect(r.cutShort).toBe(0);
      expect(r.cutInStall).toBeLessThanOrEqual(2);
      const busy = r.skipped > 3 || r.slowSeeks > 0;
      // (where the pipeline leapt over a clip's end, at 25 fps at 1 of 100
      // joins, the kept frames it leapt over are gone too)
      expect(r.dropped2).toBeLessThanOrEqual(busy ? Math.max(4, Math.ceil(r.skipped / 2), 1 + 8 * r.slowSeeks) : Math.max(1, r.cutInStall));
      expect(r.stallDrops).toBeLessThanOrEqual(2);
      expect(r.lastShown / r.ends).toBeGreaterThan(busy ? 0.5 : 0.75);
    });
  }

  test("the proxy of a 60 fps video, clips at 1.5x and 2x: still no cut frame", async ({ page, stub }) => {
    const grid = { fps: 30, every: 2 };
    const media = frameVideo(grid);
    const segs = manyClips((i) => [1, 1.5, 2][i % 3], grid);
    const job = await seedMany(stub, segs, grid);
    await routeProxy(page, media);
    await open(page, job.id, segs.length);
    const run = await playThrough(page, segs);
    const r = check(run, segs, 1, grid);
    test.info().annotations.push({ type: "joins", description: JSON.stringify({ ...r, cut: r.cut.slice(0, 20), frames: run.frames.length }) });
    expect(r.joins).toBeGreaterThanOrEqual(50);
    expect(r.cut, "frames from cut ranges were on screen").toEqual([]);
    expect(r.cutInStall + r.cutShort).toBeLessThanOrEqual(2);
    const busy = r.skipped1x > 3 || r.slowSeeks > 0;
    expect(r.dropped2at1x).toBeLessThanOrEqual(busy ? Math.max(4, Math.ceil(r.skipped1x / 2), 1 + 3 * r.slowSeeks) : 1);
    expect(r.stallDrops).toBeLessThanOrEqual(2);
    expect(r.lastShown1x / r.ends1x).toBeGreaterThan(busy ? 0.5 : 0.75);
  });

  test("the Vorschau plays the same way: no cut frame at any join of a 60 fps video's proxy", async ({ page, stub }) => {
    const grid = { fps: 30, every: 2 };
    const media = frameVideo(grid);
    const segs = manyClips(undefined, grid);
    const job = await seedMany(stub, segs, grid);
    await routeProxy(page, media);
    await openVorschau(page, job.id, { query: "?captions=v2" });
    const video = page.getByTestId("preview-video");
    await expect(video).toHaveAttribute("src", /proxy-video/);
    // (the edit's first frame on screen)
    await expect
      .poll(() => video.evaluate((el) => (el as HTMLVideoElement).readyState >= 2 && !(el as HTMLVideoElement).seeking), { timeout: 30_000 })
      .toBe(true);
    const run = await playThrough(page, segs, VORSCHAU);
    const r = check(run, segs, 2, grid);
    test.info().annotations.push({ type: "joins", description: JSON.stringify({ ...r, cut: r.cut.slice(0, 20), frames: run.frames.length }) });
    expect(r.joins).toBeGreaterThanOrEqual(50);
    expect(r.cut, "frames from cut ranges were on screen").toEqual([]);
    expect(r.cutShort).toBe(0);
    expect(r.cutInStall).toBeLessThanOrEqual(2);
    const busy = r.skipped > 3 || r.slowSeeks > 0;
    expect(r.dropped2).toBeLessThanOrEqual(busy ? Math.max(4, Math.ceil(r.skipped / 2), 1 + 8 * r.slowSeeks) : 1);
    expect(r.stallDrops).toBeLessThanOrEqual(2);
    expect(r.lastShown / r.ends).toBeGreaterThan(busy ? 0.5 : 0.75);
  });
});
