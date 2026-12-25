/**
 * The Vorschau plays the proxy along the stored timeline (PreviewVideo,
 * lib/editPlayback): cuts, order, speed, volume, fades and captions as
 * the export has them, and nothing is built on the server for it — so a
 * change made in Fine-tune is there at once. The server's preview is the
 * way out: a proxy that can't be played there. (A job without a proxy, or
 * one whose proxy is too fast: vorschau.spec.ts.) Runs on desktop, pixel7
 * and an iPhone's WebKit. Needs E2E_EDITOR_V2=1.
 */
import type { Page } from "@playwright/test";
import { expect, test, type Stub } from "./support/fixtures";
import { API } from "./support/env";
import { cutWords, lengthOf, openRefine, openVorschau, previewPosts, vorschau } from "./support/vorschau";

const TAG = { tag: ["@editor-v2", "@safari"] };

/** A 60 fps video whose proxy has every second frame; no preview built yet. */
const FAST = { proxy: "on", fps: 60, proxy_fps: 30, first_preview: false } as const;

type Sample = { t: number; rate: number; muted: boolean; fade: number; fill: number; page: string | null; busy: boolean };

/** What the frame shows, at every animation frame while it plays. */
async function sample(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { __p: unknown[]; __captionLayer?: { page: string | null } };
    w.__p = [];
    const v = document.querySelector('[data-testid="preview-video"]') as HTMLVideoElement;
    const frame = document.querySelector('[data-testid="preview-frame"]') as HTMLElement;
    // (the black of the fades: the layer right under the play button)
    const black = document.querySelector('[data-testid="preview-play"]')!.previousElementSibling as HTMLElement;
    const fill = frame.querySelector("span > span[class*=fill]") as HTMLElement;
    const tick = () => {
      if (!v.paused && !v.seeking)
        w.__p.push({
          t: v.currentTime,
          rate: v.playbackRate,
          muted: v.muted,
          fade: Number(black.style.opacity || 0),
          fill: new DOMMatrix(getComputedStyle(fill).transform).a,
          page: w.__captionLayer?.page ?? null,
          busy: frame.getAttribute("aria-busy") === "true",
        });
      requestAnimationFrame(tick);
    };
    tick();
  });
  return () => page.evaluate(() => (window as unknown as { __p: Sample[] }).__p);
}

type Clip = { start: number; end: number; speed?: number; volume?: number; fadeIn?: number; fadeOut?: number };

async function store(stub: Stub, id: string, segments: Clip[]) {
  const rev = (await stub.job(id))!.edit_rev ?? 0;
  const r = await stub.api.post(`/jobs/${id}/edit-segments`, { data: { segments, base_rev: rev, rev: rev + 1 } });
  expect(r.ok(), await r.text()).toBe(true);
}

/** Requests for the server's preview file. */
function previewFiles(page: Page, id: string): string[] {
  const out: string[] = [];
  page.on("request", (r) => {
    if (r.url().startsWith(`${API}/jobs/${id}/preview-video`)) out.push(r.url());
  });
  return out;
}

const video = (page: Page) => page.getByTestId("preview-video");
const paused = (page: Page) => video(page).evaluate((v) => (v as HTMLVideoElement).paused);

test.describe("the Vorschau plays the proxy", TAG, () => {
  test("cuts, order, speed, volume, fades and captions of the stored edit; nothing asked of the server; again from the start", async ({
    page,
    stub,
    browserName,
  }) => {
    const job = await stub.seed("review_speech", FAST);
    // The later part first; the frames 121 and 211 of a 60 fps video.
    const clips: Clip[] = [
      { start: 12, end: 14, volume: 0 },
      { start: 2, end: 121 / 60 + 1.5, speed: 2 },
      { start: 5, end: 7, fadeIn: 1 },
    ];
    await store(stub, job.id, clips);
    const posts = previewPosts(page, job.id);
    const files = previewFiles(page, job.id);
    await openVorschau(page, job.id, { query: "?captions=v2" });
    const frame = page.getByTestId("preview-frame");
    await expect(vorschau(page)).toHaveAttribute("data-state", "ready");
    await expect(page.getByTestId("preview-length")).toHaveText(lengthOf(clips));
    await expect(video(page)).toHaveAttribute("src", /\/proxy-video/);
    await expect(frame).not.toHaveAttribute("data-held");
    // The start of the edit is on screen before a tap.
    await expect.poll(() => video(page).evaluate((v) => (v as HTMLVideoElement).currentTime)).toBeCloseTo(12, 1);
    await expect.poll(() => page.evaluate(() => (window as unknown as { __captionLayer?: { ready: boolean } }).__captionLayer?.ready), { timeout: 30_000 }).toBe(true);

    const read = await sample(page);
    await page.getByTestId("preview-play").click();
    await expect(frame).toHaveAttribute("data-playing", "true");
    await expect.poll(() => paused(page), { timeout: 30_000 }).toBe(true);
    const ss = await read();
    const inClip = (s: Sample, c: Clip) => s.t >= c.start - 0.02 && s.t < c.end + 0.04;
    expect(ss.filter((s) => !clips.some((c) => inClip(s, c))), "footage the edit cut").toEqual([]);
    const [a, b, c] = clips.map((x) => ss.filter((s) => inClip(s, x)));
    // (Playwright's WebKit on Linux draws a few frames a second)
    const few = browserName === "webkit" ? 2 : 10;
    for (const x of [a, b, c]) expect(x.length, `${[a, b, c].map((y) => y.length)}`).toBeGreaterThanOrEqual(few);
    // in the edit's order
    expect(ss.indexOf(a.at(-1)!)).toBeLessThan(ss.indexOf(b[0]));
    expect(ss.indexOf(b.at(-1)!)).toBeLessThan(ss.indexOf(c[0]));
    expect([a, b, c].map((x) => x.at(-1)!.rate)).toEqual([1, 2, 1]);
    expect([a, b, c].map((x) => x[x.length >> 1].muted)).toEqual([true, false, false]);
    // the fade from black, over what is drawn on the picture
    expect(c[0].fade).toBeGreaterThan(browserName === "webkit" ? 0.2 : 0.6);
    expect(c.at(-1)!.fade).toBe(0);
    expect(a.every((s) => s.fade === 0)).toBe(true);
    // the line: how much of the edit has played, only ever on
    expect(ss.every((s, i) => i === 0 || s.fill >= ss[i - 1].fill - 0.005)).toBe(true);
    expect(ss.at(-1)!.fill).toBeGreaterThan(browserName === "webkit" ? 0.8 : 0.93);
    expect(ss.some((s) => s.page)).toBe(true);

    // At the end: play again starts the edit over.
    await page.getByTestId("preview-play").click();
    await expect.poll(async () => inClip((await read()).at(-1)!, clips[0]), { timeout: 15_000 }).toBe(true);
    expect([posts, files]).toEqual([[], []]);
  });

  test("a cut made in Fine-tune is there on the way back: no wait, the cut words never play", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", FAST);
    const posts = previewPosts(page, job.id);
    const files = previewFiles(page, job.id);
    await openVorschau(page, job.id);
    await expect(video(page)).toHaveAttribute("src", /\/proxy-video/);
    await openRefine(page, job.id);
    await expect(page.getByTestId("editor-video")).toHaveAttribute("data-playback", "proxy");
    // "Nobody waits ten seconds for you to get to the point." (11 to 14 s)
    await cutWords(page, "Nobody", "point.");
    await page.getByTestId("editor-back").click();
    await expect(vorschau(page)).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
    const frame = page.getByTestId("preview-frame");
    await expect(video(page)).toHaveAttribute("src", /\/proxy-video/);
    await expect(frame).not.toHaveAttribute("data-held");
    const saved = (await stub.job(job.id))!.edit_segments;
    expect(saved.some((x) => x.start <= 11.5 && x.end >= 11.5)).toBe(false);
    await expect(page.getByTestId("preview-length")).toHaveText(lengthOf(saved));
    // Played from shortly before the cut: over it.
    const before = saved.filter((x) => x.end < 11.5).at(-1)!;
    const read = await sample(page);
    await video(page).evaluate((v, t) => {
      (v as HTMLVideoElement).currentTime = t;
    }, before.end - 0.8);
    await page.getByTestId("preview-play").click();
    await expect.poll(async () => (await read()).at(-1)?.t ?? 0, { timeout: 15_000 }).toBeGreaterThan(before.end + 1);
    const cut = (await read()).filter((s) => !saved.some((x) => s.t >= x.start - 0.02 && s.t < x.end + 0.04));
    expect(cut).toEqual([]);
    expect([posts, files]).toEqual([[], []]);
  });

  test("a cut stored on another device meanwhile: the length and the start of the new edit, without a file to wait for", async ({
    page,
    stub,
  }) => {
    const job = await stub.seed("review_speech", FAST);
    await openVorschau(page, job.id);
    await expect(video(page)).toHaveAttribute("src", /\/proxy-video/);
    const src = await video(page).getAttribute("src");
    const clips = [{ start: 8, end: 14 }];
    await store(stub, job.id, clips);
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByTestId("preview-length")).toHaveText(lengthOf(clips));
    await expect.poll(() => video(page).evaluate((v) => (v as HTMLVideoElement).currentTime)).toBeCloseTo(8, 1);
    await expect(page.getByTestId("preview-frame")).not.toHaveAttribute("data-held");
    expect(await video(page).getAttribute("src")).toBe(src);
  });

  test("a proxy that can't be played (gone): the server's preview is asked for and plays; it says so meanwhile", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { ...FAST, slow_rebuild: 6 });
    const posts = previewPosts(page, job.id);
    await page.route("**/proxy-video*", (r) => r.fulfill({ status: 404, contentType: "application/json", body: '{"detail":"proxy_not_ready"}' }));
    await openVorschau(page, job.id);
    const frame = page.getByTestId("preview-frame");
    await expect.poll(() => posts.length, { timeout: 20_000 }).toBeGreaterThan(0);
    await expect(frame).toHaveAttribute("data-held", "building");
    // Play has nothing to play yet: it says why, at once.
    // (force: aria-disabled, which Playwright waits out; a finger doesn't)
    await page.getByTestId("preview-play").click({ force: true });
    await expect(page.getByTestId("preview-preparing")).toHaveText("The preview is still being prepared.", { timeout: 1_000 });
    await expect(video(page)).toHaveAttribute("src", /preview-video\?v=1$/, { timeout: 45_000 });
    await expect(frame).not.toHaveAttribute("data-held", /.*/, { timeout: 15_000 });
    await expect(page.getByTestId("preview-preparing")).toHaveCount(0);
    if (await paused(page)) await page.getByTestId("preview-play").click();
    await expect(frame).toHaveAttribute("data-playing", "true");
    expect(posts).toHaveLength(1);
  });

  test("a file that breaks off (a restart of the server): loaded again by itself, no preview asked for", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", FAST);
    const posts = previewPosts(page, job.id);
    let broken = 1;
    await page.route("**/proxy-video*", (r) => (broken-- > 0 ? r.fulfill({ status: 503, body: "" }) : r.fallback()));
    await openVorschau(page, job.id);
    const frame = page.getByTestId("preview-frame");
    await expect.poll(() => video(page).evaluate((v) => (v as HTMLVideoElement).readyState), { timeout: 20_000 }).toBeGreaterThanOrEqual(1);
    await expect(frame).not.toHaveAttribute("data-held");
    await page.getByTestId("preview-play").click();
    await expect(frame).toHaveAttribute("data-playing", "true");
    await expect.poll(() => video(page).evaluate((v) => (v as HTMLVideoElement).currentTime), { timeout: 15_000 }).toBeGreaterThan(0.5);
    expect(posts).toEqual([]);
  });

  test("the connection is gone for a while and the browser doesn't know: the proxy again, no preview asked for", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", FAST);
    const posts = previewPosts(page, job.id);
    let tries = 0;
    let gone = true;
    await page.route("**/proxy-video*", (r) => {
      if (!gone) return r.fallback();
      if (r.request().resourceType() !== "fetch") tries++;
      return r.abort("connectionfailed");
    });
    await openVorschau(page, job.id);
    const frame = page.getByTestId("preview-frame");
    await expect.poll(() => tries, { timeout: 30_000 }).toBeGreaterThanOrEqual(3);
    await expect(frame).toHaveAttribute("data-held", "building");
    gone = false;
    await expect(frame).not.toHaveAttribute("data-held", /.*/, { timeout: 30_000 });
    await expect(video(page)).toHaveAttribute("src", /\/proxy-video/);
    await page.getByTestId("preview-play").click();
    await expect.poll(() => video(page).evaluate((v) => (v as HTMLVideoElement).currentTime), { timeout: 15_000 }).toBeGreaterThan(0.5);
    expect(posts).toEqual([]);
  });

  test("an iPhone can't turn a video down: an edit with a quieter clip plays as the server's preview there, a muted one doesn't need it", async ({
    page,
    stub,
  }) => {
    await page.addInitScript(() => {
      Object.defineProperty(HTMLMediaElement.prototype, "volume", { configurable: true, get: () => 1, set: () => {} });
    });
    const muted = await stub.seed("review_speech", FAST);
    await store(stub, muted.id, [{ start: 2, end: 4, volume: 0 }, { start: 5, end: 7 }]);
    const posts = previewPosts(page, muted.id);
    await openVorschau(page, muted.id);
    await expect(video(page)).toHaveAttribute("src", /\/proxy-video/);
    await expect.poll(() => video(page).evaluate((v) => (v as HTMLVideoElement).readyState), { timeout: 20_000 }).toBeGreaterThanOrEqual(1);
    expect(posts).toEqual([]);
    const quiet = await stub.seed("review_speech", FAST);
    await store(stub, quiet.id, [{ start: 2, end: 4, volume: 0.3 }, { start: 5, end: 7 }]);
    await openVorschau(page, quiet.id);
    await expect(video(page)).toHaveAttribute("src", /preview-video\?v=\d+$/, { timeout: 45_000 });
    await expect(page.getByTestId("preview-frame")).not.toHaveAttribute("data-held", /.*/, { timeout: 15_000 });
  });
});
