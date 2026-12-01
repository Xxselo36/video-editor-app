/**
 * The ripple round (owner, after the trim flow rounds: "wenn man einen Clip
 * hin oder her verlängert, [muss] die Timeline mitgehen und die
 * Nebensequenzen hin und her rücken … beim Zoom-in beim Gedrückthalten …
 * mit der Anpassung hin und her schieben"; and the magnifier later, so a
 * rough cut doesn't zoom in):
 *   - an end trim moves the clips after it with the edge (the next clip's
 *     left edge follows it, longer or shorter); a start trim moves the clips
 *     before it (the previous clip's right edge follows), its right edge and
 *     the clips after it stay; nothing overlaps; the release draws what was
 *     drawn just before it;
 *   - holding a handle still zooms in after 0.9 s: not at 0.6 s, and never
 *     while the pointer moves, in an edge zone too;
 *   - in the view's edge zone the strip keeps scrolling and the trim with
 *     it — magnified too, past one view width in one gesture — and the
 *     magnifier waits meanwhile; the last clip grows past the strip's end
 *     (its edge and readout in sight at the view's end), the first clip's
 *     start back past the strip's start; shortened there, a clip stops at
 *     the shortest that stays;
 *   - a trim's press makes no clip anew (the clips after it are in their
 *     layer already).
 * Desktop and pixel7 (touch via CDP touch events); a v2 build (E2E_EDITOR_V2=1).
 */
import type { Locator, Page } from "@playwright/test";
import { expect, test, type Stub } from "./support/fixtures";
import { openWithStorage } from "./support/app";

const TAG = { tag: "@editor-v2" };
const TOUR_DONE = { "cleocuts.editor.tourDone.v1": "1" };
const SAVED = { timeout: 15_000 };
/** The magnifier's zoom (TimelineDock MAGNIFY_PPS): 0.01 s = 10 px. */
const MAGNIFY_PPS = 1000;

const isPhone = (page: Page) => page.getByTestId("editor-v2").evaluate((el) => el.getAttribute("data-layout") !== "desktop");
const clipsOf = (page: Page) => page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/);
const strip = (page: Page) => page.getByTestId("timeline-scroll");
const center = (b: { x: number; y: number; width: number; height: number }) => ({ x: b.x + b.width / 2, y: b.y + b.height / 2 });
const box = async (l: Locator) => (await l.boundingBox())!;

async function open(page: Page, jobId: string, storage: Record<string, string> = {}) {
  await openWithStorage(page, `/app/edit/${jobId}`, { ...TOUR_DONE, ...storage });
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
  await expect(clipsOf(page).first()).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => page.getByTestId("editor-video").evaluate((v) => (v as HTMLVideoElement).readyState), { timeout: 30_000 }).toBeGreaterThanOrEqual(1);
}

/** The stored timeline with some clips' ends changed (a seeded edit). */
async function withTimeline(stub: Stub, jobId: string, edit: (segs: { start: number; end: number }[]) => void) {
  const j0 = (await stub.job(jobId))!;
  const segs = j0.edit_segments.map((x) => ({ start: x.start, end: x.end }));
  edit(segs);
  const r = await stub.api.post(`/jobs/${jobId}/edit-segments`, {
    data: { segments: segs, base_rev: j0.edit_rev ?? 0, rev: Math.floor(Date.now() * 1000) },
    timeout: 120_000,
  });
  expect(r.ok(), await r.text()).toBe(true);
  return segs;
}

/** Pointer down at (x, y); `to(x)` moves it; `up()` releases. Mouse on desktop, CDP touch on the phone. */
async function press(page: Page, x: number, y: number) {
  if (await isPhone(page)) {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
    return {
      to: async (nx: number, steps = 8) => {
        for (let i = 1; i <= steps; i++) {
          await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x + ((nx - x) * i) / steps, y }] });
          await page.waitForTimeout(16);
        }
        x = nx;
      },
      up: async () => {
        await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        await cdp.detach();
      },
    };
  }
  await page.mouse.move(x, y);
  await page.mouse.down();
  return {
    to: async (nx: number, steps = 8) => {
      await page.mouse.move(nx, y, { steps });
      x = nx;
    },
    up: () => page.mouse.up(),
  };
}

/** Select clip i, scrolled so that its `edge` handle is in the middle of the view. */
async function select(page: Page, i: number, edge: "start" | "end") {
  const clip = clipsOf(page).nth(i);
  await clip.scrollIntoViewIfNeeded();
  const view = await box(strip(page));
  const b0 = await box(clip);
  const at = edge === "start" ? b0.x : b0.x + b0.width;
  await strip(page).evaluate((el, d) => (el.scrollLeft += d), at - (view.x + view.width / 2));
  await page.waitForTimeout(300);
  const b = await box(clip);
  await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
  await expect(clip).toHaveAttribute("data-selected", "true");
  return clip;
}

/** px per second of the strip as laid out now. */
async function ppsOf(page: Page, stub: Stub, jobId: string) {
  const total = (await stub.timeline(jobId)).reduce((a, [s0, e0]) => a + e0 - s0, 0);
  return (await strip(page).evaluate((el) => (el.firstElementChild as HTMLElement).getBoundingClientRect().width)) / total;
}

/** Every drawn clip's left and right edge (client px), by its data-seg. */
const edges = (page: Page) =>
  page.getByTestId("ed-timeline").evaluate((el) =>
    Object.fromEntries(
      [...el.querySelectorAll<HTMLElement>("[data-seg]")].map((c) => {
        const r = c.getBoundingClientRect();
        return [c.dataset.seg!, [r.left, r.right]];
      }),
    ),
  );

/** The trimmed edge's source second (the readout's data-edge). */
const readoutEdge = async (page: Page) => Number(await page.getByTestId("ed-trim-readout").getAttribute("data-edge"));

/** No drawn clip overlaps the next one. */
async function noOverlap(page: Page) {
  const e = Object.values(await edges(page)).sort((a, b) => a[0] - b[0]);
  for (let k = 1; k < e.length; k++) expect(e[k][0], `clip ${k} starts before clip ${k - 1} ends`).toBeGreaterThanOrEqual(e[k - 1][1] - 0.5);
}

test.describe("editor v2: the ripple round", TAG, () => {
  test("an end trim moves the clips after it with the edge, longer or shorter; the release keeps what was drawn", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await open(page, job.id, { "cleocuts.test.openSpanS": "10" });
    const before = await stub.timeline(job.id);
    const pps = await ppsOf(page, stub, job.id);
    // clip 1 (7.322–13.656), a 1.5 s pause after it, then clip 2
    const clip = await select(page, 1, "end");
    const next = clipsOf(page).nth(2);
    const right0 = (await box(clip)).x + (await box(clip)).width;
    const gap0 = (await box(next)).x - right0;
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    const p = await press(page, h.x, h.y);
    for (const s of [0.5, 1.1, -0.4, -1.5]) {
      await p.to(h.x + Math.round(s * pps), 6);
      await page.waitForTimeout(80);
      const c = await box(clip);
      const n = await box(next);
      // the edge with the pointer (the 0.01 s grid: a px or two) ...
      expect(Math.abs(c.x + c.width - (right0 + Math.round(s * pps))), `edge at ${s} s`).toBeLessThanOrEqual(3);
      // ... and the next clip right after it, moved along: no overlap, no gap
      expect(Math.abs(n.x - (c.x + c.width) - gap0), `next clip at ${s} s`).toBeLessThanOrEqual(1);
    }
    await noOverlap(page);
    // let go against clip 2's footage (a bound: no word or frame snap moves
    // it): what is drawn stays (the cut between them goes: 2 px of its gap)
    await p.to(h.x + Math.round(2.2 * pps), 8);
    await page.waitForTimeout(150);
    const held = await edges(page);
    await p.up();
    await page.waitForTimeout(800);
    const after = await edges(page);
    for (const [id, [l, r]] of Object.entries(held)) {
      if (!after[id]) continue;
      expect(Math.abs(after[id][0] - l), `${id} left`).toBeLessThanOrEqual(2.5);
      expect(Math.abs(after[id][1] - r), `${id} right`).toBeLessThanOrEqual(2.5);
    }
    await expect.poll(async () => (await stub.timeline(job.id))[1][1], SAVED).toBe(before[2][0]);
    expect((await stub.timeline(job.id))[2]).toEqual(before[2]);
  });

  test("a start trim moves the clips before it with the edge; its right edge and the clips after it stay", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await open(page, job.id, { "cleocuts.test.openSpanS": "10" });
    const before = await stub.timeline(job.id);
    const pps = await ppsOf(page, stub, job.id);
    // clip 3 (17.063–20.84), 0.5 s cut before it, clip 2 before that, clip 4 after
    const clip = await select(page, 3, "start");
    const prev = clipsOf(page).nth(2);
    const nextC = clipsOf(page).nth(4);
    const c0 = await box(clip);
    const prevRight0 = (await box(prev)).x + (await box(prev)).width;
    const gapPrev = c0.x - prevRight0;
    const next0 = (await box(nextC)).x;
    const h = center(await box(clip.getByTestId("clip-trim-start")));
    const p = await press(page, h.x, h.y);
    for (const s of [0.6, 1.4, -0.2]) {
      await p.to(h.x + Math.round(s * pps), 6);
      await page.waitForTimeout(80);
      const c = await box(clip);
      const pr = await box(prev);
      // the start edge with the pointer, the right edge where it was
      expect(Math.abs(c.x - (c0.x + Math.round(s * pps))), `start at ${s} s`).toBeLessThanOrEqual(3);
      expect(Math.abs(c.x + c.width - (c0.x + c0.width)), `end at ${s} s`).toBeLessThanOrEqual(1.5);
      // the clip after it stays; the one before it follows the edge
      expect(Math.abs((await box(nextC)).x - next0), `clip 4 at ${s} s`).toBeLessThanOrEqual(1.5);
      expect(Math.abs(c.x - (pr.x + pr.width) - gapPrev), `clip 2 at ${s} s`).toBeLessThanOrEqual(1);
    }
    await noOverlap(page);
    // let go against clip 2's footage (a bound: no word or frame snap):
    // what is drawn stays (the cut between them goes: 2 px of its gap)
    await p.to(h.x - Math.round(1.2 * pps), 8);
    await page.waitForTimeout(150);
    const held = await edges(page);
    await p.up();
    await page.waitForTimeout(800);
    const after = await edges(page);
    for (const [id, [l, r]] of Object.entries(held)) {
      if (!after[id]) continue;
      expect(Math.abs(after[id][0] - l), `${id} left`).toBeLessThanOrEqual(2.5);
      expect(Math.abs(after[id][1] - r), `${id} right`).toBeLessThanOrEqual(2.5);
    }
    await expect.poll(async () => (await stub.timeline(job.id))[3][0], SAVED).toBe(before[2][1]);
  });

  test("trims of two clips in a row: each moves the clips after it, both land", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await open(page, job.id, { "cleocuts.test.openSpanS": "10" });
    const before = await stub.timeline(job.id);
    const pps = await ppsOf(page, stub, job.id);
    const trimEnd = async (i: number, s: number) => {
      const clip = await select(page, i, "end");
      const next = clipsOf(page).nth(i + 1);
      const b = await box(clip);
      const gap0 = (await box(next)).x - (b.x + b.width);
      const h = center(await box(clip.getByTestId("clip-trim-end")));
      const p = await press(page, h.x, h.y);
      await p.to(h.x + Math.round(s * pps), 6);
      await page.waitForTimeout(100);
      const c = await box(clip);
      expect(Math.abs(c.x + c.width - (b.x + b.width + Math.round(s * pps))), `clip ${i}'s edge`).toBeLessThanOrEqual(3);
      expect(Math.abs((await box(next)).x - (c.x + c.width) - gap0), `clip ${i + 1}`).toBeLessThanOrEqual(1);
      await p.up();
    };
    // clip 1 longer, then clip 3 (after it) shorter
    await trimEnd(1, 0.6);
    await expect.poll(async () => (await stub.timeline(job.id))[1][1], SAVED).toBeGreaterThan(before[1][1] + 0.4);
    await page.waitForTimeout(500);
    await trimEnd(3, -0.8);
    await expect.poll(async () => (await stub.timeline(job.id))[3][1], SAVED).toBeLessThan(before[3][1] - 0.5);
    expect((await stub.timeline(job.id))[1][1]).toBeGreaterThan(before[1][1] + 0.4);
  });

  test("held still, a trim zooms in after 0.9 s — not at 0.6 s", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await open(page, job.id);
    const clip = await select(page, 1, "end");
    // when the last move went out, and when the magnifier came
    await page.evaluate(() => {
      const w = window as unknown as { __lastMove: number; __magAt: number | null };
      w.__magAt = null;
      window.addEventListener("pointermove", () => (w.__lastMove = performance.now()), true);
      const sc = document.querySelector("[data-testid=timeline-scroll]")!;
      new MutationObserver(() => {
        if (w.__magAt === null && sc.getAttribute("data-magnified")) w.__magAt = performance.now();
      }).observe(sc, { attributes: true, attributeFilter: ["data-magnified"] });
    });
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    const p = await press(page, h.x, h.y);
    await p.to(h.x - 14, 4);
    await page.waitForTimeout(600);
    await expect(strip(page)).not.toHaveAttribute("data-magnified", "true");
    await expect(strip(page)).toHaveAttribute("data-magnified", "true", { timeout: 3_000 });
    const { last, mag } = await page.evaluate(() => {
      const w = window as unknown as { __lastMove: number; __magAt: number };
      return { last: w.__lastMove, mag: w.__magAt };
    });
    expect(mag - last, "held still this long before it zoomed").toBeGreaterThanOrEqual(850);
    await p.up();
    await expect(strip(page)).not.toHaveAttribute("data-magnified", "true", { timeout: 3_000 });
  });

  test("magnified, the edge zone carries an extension past one view width in one gesture", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    // clip 1 ends at 9 s: 6 s of footage to bring back before clip 2 (15.156)
    await withTimeline(stub, job.id, (segs) => (segs[1].end = 9));
    await open(page, job.id, { "cleocuts.test.openSpanS": "10" });
    const clip = await select(page, 1, "end");
    const view = await box(strip(page));
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    const p = await press(page, h.x, h.y);
    await p.to(h.x + 12, 3);
    await expect(strip(page)).toHaveAttribute("data-magnified", "true", { timeout: 3_000 });
    await page.waitForTimeout(500); // the zoom (180 ms) and its checks
    // to the right edge zone, then held there
    await p.to(view.x + view.width - 6, 12);
    const atZone = await readoutEdge(page);
    const sl0 = await strip(page).evaluate((el) => el.scrollLeft);
    await page.waitForTimeout(2500);
    const held = await readoutEdge(page);
    // the edge went on while the pointer rested: more footage than the view shows
    expect(held - atZone, `${atZone} → ${held}`).toBeGreaterThan(view.width / MAGNIFY_PPS);
    expect((await strip(page).evaluate((el) => el.scrollLeft)) - sl0).toBeGreaterThan(view.width);
    // still the one zoomed-in gesture, the clip after it moved along
    await expect(strip(page)).toHaveAttribute("data-magnified", "true");
    await noOverlap(page);
    await p.up();
    await expect.poll(async () => (await stub.timeline(job.id))[1][1], SAVED).toBeGreaterThan(atZone + view.width / MAGNIFY_PPS);
  });

  test("in the edge zone the strip scrolls along and the magnifier waits; the last clip grows past the strip's end", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    // the last clip ends at 31 s: room to the end of the recording
    const segs = await withTimeline(stub, job.id, (s) => (s[s.length - 1].end = 31));
    const last = segs.length - 1;
    await open(page, job.id, { "cleocuts.test.openSpanS": "8" });
    const clip = await select(page, last, "end");
    const view = await box(strip(page));
    const max0 = await strip(page).evaluate((el) => el.scrollWidth - el.clientWidth);
    const viewRight = await strip(page).evaluate((el) => el.getBoundingClientRect().left + el.clientWidth);
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    const p = await press(page, h.x, h.y);
    // (its end is at the strip's end, by the view's edge: on, past it)
    await p.to(Math.max(h.x + 12, view.x + view.width + 16), 10);
    const atZone = await readoutEdge(page);
    await page.waitForTimeout(1600);
    // past the strip's end as it was at the press, the edge with it; no zoom-in meanwhile
    expect(await strip(page).evaluate((el) => el.scrollLeft)).toBeGreaterThan(max0 + 20);
    expect(await readoutEdge(page)).toBeGreaterThan(atZone + 0.3);
    await expect(strip(page)).not.toHaveAttribute("data-magnified", "true");
    // the finger past the view's end: the edge stays in sight at the view's
    // end, its readout whole beside it
    const c = await box(clip);
    expect(c.x + c.width, "the edge").toBeLessThanOrEqual(viewRight + 0.5);
    expect(c.x + c.width, "the edge").toBeGreaterThan(viewRight - 4);
    const ro = await box(page.getByTestId("ed-trim-readout"));
    expect(ro.x + ro.width, "the readout").toBeLessThanOrEqual(viewRight + 0.5);
    await p.up();
    await expect.poll(async () => (await stub.timeline(job.id))[last][1], SAVED).toBeGreaterThan(atZone + 0.25);
    // let go there, the clip's new end is on screen
    const after = await box(clip);
    expect(after.x + after.width).toBeLessThanOrEqual(viewRight + 0.5);
  });

  test("the last clip grown past the strip's end and pulled back: the strip stays, the edge under the finger", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    const segs = await withTimeline(stub, job.id, (s) => (s[s.length - 1].end = 31));
    const last = segs.length - 1;
    await open(page, job.id, { "cleocuts.test.openSpanS": "8" });
    const clip = await select(page, last, "end");
    const view = await box(strip(page));
    const zone = Math.min(96, Math.max(40, view.width * 0.12));
    const max0 = await strip(page).evaluate((el) => el.scrollWidth - el.clientWidth);
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    const c0 = await box(clip);
    const grab = h.x - (c0.x + c0.width);
    const p = await press(page, h.x, h.y);
    await p.to(Math.max(h.x + 12, view.x + view.width + 16), 10);
    await page.waitForTimeout(1600);
    const sl0 = await strip(page).evaluate((el) => el.scrollLeft);
    expect(sl0).toBeGreaterThan(max0 + 20);
    // back into the view, two and a half zones in ("hin und her"): the
    // strip stays where the zone took it and the edge comes back under the
    // finger (the runway mark went back with the edge, the browser pulled
    // the scroll back, and the clip shrank far past the finger)
    const back = view.x + view.width - 2.5 * zone;
    await p.to(back, 10);
    await page.waitForTimeout(400);
    expect(await strip(page).evaluate((el) => el.scrollLeft)).toBeGreaterThan(sl0 - 2);
    const c1 = await box(clip);
    expect(Math.abs(c1.x + c1.width - (back - grab))).toBeLessThan(6);
    await expect(page.getByTestId("ed-trim-readout")).not.toHaveAttribute("data-removing", "true");
    const shown = await readoutEdge(page);
    await p.up();
    // kept where it was let go (give or take the release's word snap, at
    // most 0.25 s), still longer than at the press — nothing collapsed
    await expect.poll(async () => (await stub.timeline(job.id))[last][1], SAVED).toBeGreaterThan(31);
    expect(Math.abs((await stub.timeline(job.id))[last][1] - shown)).toBeLessThanOrEqual(0.25 + 1e-6);
    expect(await stub.timeline(job.id)).toHaveLength(segs.length);
  });

  test("moving in an edge zone never zooms in, also where the strip can't scroll on; held still there it does", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await open(page, job.id, { "cleocuts.test.openSpanS": "10" });
    const pps = await ppsOf(page, stub, job.id);
    const view = await box(strip(page));
    // (the edge zone: 12 % of the view, 40 to 96 px — trimView.edgeZonePx)
    const zone = Math.min(96, Math.max(40, view.width * 0.12));
    // whether the magnifier came
    await page.evaluate(() => {
      const w = window as unknown as { __mag: boolean };
      w.__mag = false;
      const sc = document.querySelector("[data-testid=timeline-scroll]")!;
      new MutationObserver(() => {
        if (sc.getAttribute("data-magnified")) w.__mag = true;
      }).observe(sc, { attributes: true, attributeFilter: ["data-magnified"] });
    });
    const magnified = () => page.evaluate(() => (window as unknown as { __mag: boolean }).__mag);
    // a rough cut: 12 px back and forth every 80 ms for 2.4 s, never still for long
    const jiggle = async (p: Awaited<ReturnType<typeof press>>, x: number) => {
      for (let i = 0; i < 30; i++) {
        await p.to(x + (i % 2 ? 12 : -12), 1);
        await page.waitForTimeout(80);
      }
    };
    // clip 1's end at its limit (clip 2's footage, 1.5 s on), then on into the right zone
    const clip = await select(page, 1, "end");
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    const p = await press(page, h.x, h.y);
    await p.to(h.x + Math.round(1.8 * pps), 8);
    const right = view.x + view.width - zone / 2;
    await p.to(right, 4);
    await jiggle(p, right);
    expect(await magnified(), "at its limit in the right zone").toBe(false);
    // held still there, it zooms in as anywhere
    await expect(strip(page)).toHaveAttribute("data-magnified", "true", { timeout: 3_000 });
    await p.up();
    await expect(strip(page)).not.toHaveAttribute("data-magnified", "true", { timeout: 3_000 });

    // clip 0's end shortened into the left zone, the strip at its start: nothing to scroll that way
    const first = clipsOf(page).nth(0);
    await strip(page).evaluate((el) => (el.scrollLeft = 0));
    await page.waitForTimeout(300);
    const fb = await box(first);
    await page.mouse.click(fb.x + fb.width / 2, fb.y + fb.height / 2);
    await expect(first).toHaveAttribute("data-selected", "true");
    await page.evaluate(() => ((window as unknown as { __mag: boolean }).__mag = false));
    const h0 = center(await box(first.getByTestId("clip-trim-end")));
    const left = view.x + zone / 2;
    const p0 = await press(page, h0.x, h0.y);
    await p0.to(left, 10);
    await jiggle(p0, left);
    expect(await magnified(), "shortened into the left zone at the strip's start").toBe(false);
    await p0.up();
  });

  test("a trim's press makes no clip anew: the clips after the selected one wait in their layer", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await open(page, job.id, { "cleocuts.test.openSpanS": "10" });
    const clip = await select(page, 1, "end");
    // (the layers split after the selected clip in the background)
    await page.waitForTimeout(400);
    // a clip and the last seam after it, as drawn now
    const tagged = await page.getByTestId("ed-timeline").evaluate((tl) => {
      const w = window as unknown as { __nodes: (Element | null)[] };
      w.__nodes = [tl.querySelector("[data-testid=clip-3]"), [...tl.querySelectorAll("[data-testid=ed-seam]")].pop() ?? null];
      return w.__nodes.every(Boolean);
    });
    expect(tagged).toBe(true);
    const kept = () => page.evaluate(() => (window as unknown as { __nodes: Element[] }).__nodes.map((n) => n.isConnected));
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    const p = await press(page, h.x, h.y);
    expect(await kept(), "at the press").toEqual([true, true]);
    await p.to(h.x + 30, 6);
    await page.waitForTimeout(100);
    expect(await kept(), "while it moves").toEqual([true, true]);
    await p.up();
    await page.waitForTimeout(600);
    expect(await kept(), "after the release").toEqual([true, true]);
  });

  test("the edge zone shortens a clip to the shortest that stays, never away", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    await open(page, job.id, { "cleocuts.test.openSpanS": "10" });
    const before = await stub.timeline(job.id);
    // clip 4 (21.74–29.304) shortened through the left zone, held there long past its limit
    const clip = await select(page, 4, "end");
    const view = await box(strip(page));
    const zone = Math.min(96, Math.max(40, view.width * 0.12));
    const h = center(await box(clip.getByTestId("clip-trim-end")));
    // where the finger holds the edge: its offset from the clip's right side
    const c0 = await box(clip);
    const grab = h.x - (c0.x + c0.width);
    const p = await press(page, h.x, h.y);
    await p.to(view.x + zone / 2, 10);
    await page.waitForTimeout(3000);
    // at its limit the readout names the edge, not "Remove clip"
    await expect(page.getByTestId("ed-trim-readout")).not.toHaveAttribute("data-removing", "true");
    // and the strip stopped with it: the edge still under the finger, the
    // strip still (its start + keep rounds up to 21.91 on the 0.01 s grid,
    // where the trim stops; the scroll went on there, the edge sliding away
    // from the finger, until a small move by hand trimmed the clip away).
    // (The clip's side, not its handle: a clip this short draws a narrower one.)
    const c1 = await box(clip);
    expect(Math.abs(c1.x + c1.width - (view.x + zone / 2 - grab))).toBeLessThan(6);
    const sl = await strip(page).evaluate((el) => el.scrollLeft);
    await page.waitForTimeout(800);
    expect(Math.abs((await strip(page).evaluate((el) => el.scrollLeft)) - sl)).toBeLessThan(1);
    await p.up();
    await expect.poll(async () => (await stub.timeline(job.id))[4][1], SAVED).toBeLessThan(before[4][0] + 0.25);
    const after = await stub.timeline(job.id);
    expect(after).toHaveLength(before.length);
    expect(after[4][1] - after[4][0]).toBeGreaterThanOrEqual(0.15 - 1e-6);
  });

  test("a start trim brings back footage before the first clip through the edge zone", async ({ page, stub }) => {
    const job = await stub.seed("review_speech");
    // the first clip starts at 3 s: 3 s before it to bring back
    await withTimeline(stub, job.id, (s) => (s[0].start = 3));
    await open(page, job.id, { "cleocuts.test.openSpanS": "8" });
    const pps = await ppsOf(page, stub, job.id);
    const clip = clipsOf(page).nth(0);
    const b = await box(clip);
    await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
    await expect(clip).toHaveAttribute("data-selected", "true");
    expect(await strip(page).evaluate((el) => el.scrollLeft)).toBe(0);
    const b0 = await box(clip);
    const gap0 = (await box(clipsOf(page).nth(1))).x - (b0.x + b0.width);
    const h = center(await box(clip.getByTestId("clip-trim-start")));
    const p = await press(page, h.x, h.y);
    // toward the strip's start, then held in the zone
    await p.to(h.x - 12, 4);
    await page.waitForTimeout(1600);
    // (one read: the strip may still be scrolling)
    const now = await page.getByTestId("ed-timeline").evaluate((el) => {
      const [c0, c1] = [...el.querySelectorAll<HTMLElement>("[data-testid=clip-0], [data-testid=clip-1]")].map((c) => c.getBoundingClientRect());
      return { edge: Number(el.querySelector("[data-testid=ed-trim-readout]")!.getAttribute("data-edge")), left: c0.left, right: c0.right, next: c1.left };
    });
    expect(now.edge, "footage before the clip came back").toBeLessThan(2.4);
    // its left edge in sight at the view's start, where the clip started
    // (the pointer is past it: the edge stays in the view; or snapped onto
    // the recording's start, a few px on), the clip as long as what it has
    // now, grown to the right on screen, and the clip after it moved along
    expect(now.left - b0.x, "its left edge").toBeGreaterThanOrEqual(-1);
    expect(now.left - b0.x, "its left edge").toBeLessThanOrEqual(10);
    // (3 px of the clip's end are its half of the cut's gap; the readout
    // names the edge's frame, up to half a frame off the 0.01 s grid)
    expect(Math.abs(now.right - now.left - ((5.23 - now.edge) * pps - 3))).toBeLessThanOrEqual(pps / 60 + 1.5);
    expect(Math.abs(now.next - now.right - gap0)).toBeLessThanOrEqual(1);
    await noOverlap(page);
    await p.up();
    await expect.poll(async () => (await stub.timeline(job.id))[0][0], SAVED).toBeLessThan(2.5);
  });
});
