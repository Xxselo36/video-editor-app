/**
 * The editor while its video isn't there (useEditSession, lib/videoRetry):
 * a preview the server still builds, a file that doesn't load. The chip on
 * the picture says so, the editor tries again by itself, and Play is never
 * without an answer. And which video needs no preview at all: one whose
 * proxy has at most 30 frames a second of its own (proxy_fps). Needs
 * E2E_EDITOR_V2=1.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { openWithStorage } from "./support/app";
import { API } from "./support/env";
import { cutWords, holdRequests, previewPosts, TOUR_DONE } from "./support/vorschau";

const TAG = { tag: ["@editor-v2", "@safari"] };
const video = (page: Page) => page.getByTestId("editor-video");
const time = (page: Page) => video(page).evaluate((v) => (v as HTMLVideoElement).currentTime);
const ready = (page: Page) => video(page).evaluate((v) => (v as HTMLVideoElement).readyState);
const playPause = (page: Page) => page.locator('[data-testid="ed-play"]:visible').first();

async function open(page: Page, id: string) {
  await openWithStorage(page, `/app/edit/${id}`, TOUR_DONE);
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
}

test.describe("the editor's video", TAG, () => {
  test("a 60 fps video whose proxy has every second frame: the proxy at once, nothing built for a cut", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { proxy: "on", fps: 60, proxy_fps: 30, first_preview: false });
    const posts = previewPosts(page, job.id);
    const previews: string[] = [];
    page.on("request", (r) => void (r.url().includes("/preview-video") && previews.push(r.url())));
    await open(page, job.id);
    await expect(video(page)).toHaveAttribute("data-playback", "proxy");
    await expect.poll(() => ready(page), { timeout: 30_000 }).toBeGreaterThanOrEqual(1);
    await cutWords(page, "Nobody", "point.");
    await expect.poll(async () => (await stub.timeline(job.id)).some(([a, b]) => a <= 11.5 && b >= 11.5), { timeout: 30_000 }).toBe(false);
    await expect(page.getByTestId("preview-updating")).toHaveCount(0);
    expect([posts, previews]).toEqual([[], []]);
    expect((await stub.job(job.id))!.preview_version ?? 0).toBe(0);
  });

  test("a preview that takes long says so, then plays", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { proxy: "off" });
    const file = await holdRequests(page, `${API}/jobs/${job.id}/preview-video**`);
    await open(page, job.id);
    await file.held;
    await expect(page.getByTestId("preview-updating")).toHaveText("Updating preview…", { timeout: 8_000 });
    await playPause(page).click();
    await file.release();
    await expect(page.getByTestId("preview-updating")).toHaveCount(0, { timeout: 15_000 });
    await expect.poll(() => time(page), { timeout: 15_000 }).toBeGreaterThan(0.5);
  });

  test("a preview the server didn't have in time (its answer an error): says so, tried again by itself, plays where Play was tapped", async ({
    page,
    stub,
  }) => {
    const job = await stub.seed("review_speech", { proxy: "off" });
    let refused = 0;
    let there = false;
    await page.route(`${API}/jobs/${job.id}/preview-video**`, (r) => {
      if (there) return r.fallback();
      refused++;
      return r.fulfill({ status: 409, contentType: "application/json", body: '{"detail":"preview video not ready"}' });
    });
    await open(page, job.id);
    await expect(page.getByTestId("preview-updating")).toHaveText("Updating preview…", { timeout: 15_000 });
    await playPause(page).click();
    // Not a try and then nothing: at least two more by itself.
    await expect.poll(() => refused, { timeout: 30_000 }).toBeGreaterThanOrEqual(3);
    there = true;
    await expect.poll(() => time(page), { timeout: 30_000 }).toBeGreaterThan(0.5);
    await expect(page.getByTestId("preview-updating")).toHaveCount(0);
    await expect(page.getByTestId("preview-failed")).toHaveCount(0);
  });

  test("a preview that never comes: Retry is offered; tapped, it is there", async ({ page, stub }) => {
    test.setTimeout(150_000);
    const job = await stub.seed("review_speech", { proxy: "off" });
    let there = false;
    await page.route(`${API}/jobs/${job.id}/preview-video**`, (r) =>
      there ? r.fallback() : r.fulfill({ status: 409, contentType: "application/json", body: '{"detail":"preview video not ready"}' }),
    );
    await open(page, job.id);
    const retry = page.getByTestId("preview-failed");
    await expect(retry).toHaveText("Preview couldn't update · Retry", { timeout: 60_000 });
    there = true;
    await retry.click();
    await expect.poll(() => ready(page), { timeout: 10_000 }).toBeGreaterThanOrEqual(1);
    await expect(retry).toHaveCount(0);
    await expect(page.getByTestId("preview-updating")).toHaveCount(0);
  });

  test("the proxy fails once (a restart of the server): loaded again, no preview", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { proxy: "on" });
    let broken = 1;
    await page.route("**/proxy-video*", (r) => (broken-- > 0 ? r.fulfill({ status: 503, body: "" }) : r.fallback()));
    await open(page, job.id);
    await expect.poll(() => ready(page), { timeout: 20_000 }).toBeGreaterThanOrEqual(1);
    await expect(video(page)).toHaveAttribute("data-playback", "proxy");
    await expect(page.getByTestId("preview-updating")).toHaveCount(0);
  });

  test("the connection is gone for a while and the browser doesn't know: the proxy again, no preview built", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { proxy: "on", fps: 60, proxy_fps: 30, first_preview: false });
    const posts = previewPosts(page, job.id);
    let tries = 0;
    let gone = true;
    await page.route("**/proxy-video*", (r) => {
      if (!gone) return r.fallback();
      if (r.request().resourceType() !== "fetch") tries++;
      return r.abort("connectionfailed");
    });
    await open(page, job.id);
    await expect.poll(() => tries, { timeout: 30_000 }).toBeGreaterThanOrEqual(3);
    await expect(page.getByTestId("preview-updating")).toBeVisible();
    await expect(video(page)).toHaveAttribute("data-playback", "proxy");
    gone = false;
    await expect.poll(() => ready(page), { timeout: 30_000 }).toBeGreaterThanOrEqual(1);
    await expect(video(page)).toHaveAttribute("data-playback", "proxy");
    await expect(page.getByTestId("preview-updating")).toHaveCount(0);
    expect(posts).toEqual([]);
  });

  test("the proxy is gone: the server's preview, asked for once", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { proxy: "on", fps: 60, proxy_fps: 30, first_preview: false });
    await page.route("**/proxy-video*", (r) => r.fulfill({ status: 404, contentType: "application/json", body: '{"detail":"proxy_not_ready"}' }));
    await open(page, job.id);
    await expect(video(page)).toHaveAttribute("data-playback", "preview", { timeout: 15_000 });
    await expect.poll(() => ready(page), { timeout: 45_000 }).toBeGreaterThanOrEqual(1);
    await expect(page.getByTestId("preview-updating")).toHaveCount(0, { timeout: 15_000 });
    await playPause(page).click();
    await expect.poll(() => time(page), { timeout: 15_000 }).toBeGreaterThan(0.5);
  });
});
