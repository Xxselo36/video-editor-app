/**
 * The start flow (/app/new; PR1, approved mockups 1-video, 2-untertitel,
 * 2b-optionen): "New video" takes the file, its upload starts at once and
 * "Choose captions" follows; the job waits for "Let's go" (D1, D2). POST
 * /jobs carries the choices as they are when it goes out (§4.4); the last
 * used ones come back for the next video and "Your default" wins (D4,
 * D5). Leaving before "Let's go" neither starts nor discards the video
 * (D3); X does. A video the server would refuse is refused before any
 * byte goes up (D9).
 *
 * The start screen is for browsers on the v2 editor only (flag.ts): its
 * suites are @editor-v2 (E2E_EDITOR_V2=1 runs); the v1 run (a build with
 * NEXT_PUBLIC_EDITOR_V2=optin) checks that /app/new keeps the v1 picker
 * flow there.
 */
import fs from "node:fs";
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { API, EDITOR_V2, WEB } from "./support/env";
import { IOS_VIDEO_ACCEPT } from "../src/features/start/videoPicker";
import {
  chooseFile,
  chooserCloses,
  createdJobId,
  horizontalOverflow,
  job,
  jobCard,
  JOBS,
  LANGS,
  libEntry,
  LIBRARY,
  openWithStorage,
  readStorage,
  seedResume,
  startGo,
  storedJobs,
  TIP_SEEN,
  watchJobPosts,
} from "./support/app";

const PREFS = "cleocuts.prefs.v1";

/** The id of the job POST /jobs created for `filename` (its record
 *  swapped the upl- id). */
async function jobOf(page: Page, filename: string): Promise<string> {
  await expect.poll(() => createdJobId(page, filename), { timeout: 30_000 }).not.toBeNull();
  return (await createdJobId(page, filename))!;
}

/** Hold every request of the upload API until `release()`: the upload
 *  is still going (the stub has no R2: its bytes go with POST /jobs). */
async function holdUpload(page: Page): Promise<() => void> {
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/uploads/**", async (r) => {
    await held;
    await r.continue().catch(() => {});
  });
  return release;
}

const screen = (page: Page) => page.getByTestId("start-screen");

test("the defaults are preselected; Let’s go creates the job with them @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  // The card's one caption names the length limits (Dec 2026: no formats
  // and no size cap any more; a file over the cap is refused with it,
  // below), its legal line the terms and the privacy notice.
  await expect(page.getByTestId("start-limits")).toHaveText("1080p at 30 fps: up to 60 min otherwise up to 30 min");
  await expect(page.getByTestId("upload-privacy")).toHaveText("Privacy");

  await chooseFile(page, { name: "eins.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  // Focus goes to the new screen's heading.
  await expect(page.getByRole("heading", { level: 1, name: "Choose captions" })).toBeFocused();
  await expect(page.getByTestId("start-upload")).toContainText("eins.mp4");
  await expect(page.getByTestId("start-style-power")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("start-style-tag")).toHaveCount(0);
  // Nothing starts before Let's go.
  await page.waitForTimeout(1000);
  expect(posts).toEqual([]);

  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  const jobId = await jobOf(page, "eins.mp4");
  // §4.4 row 1: a new browser, nothing touched.
  expect(posts).toEqual([
    {
      target_aspect: "9:16",
      style: "tight",
      remove_fillers: true,
      voice_triggers: true,
      smartcam_enabled: true,
      smartcam_format: "portrait",
      resolution: "1080",
      output_formats: [],
      caption_style_hint: "power",
      caption_style: { presetId: "power", overrides: {} },
    },
  ]);
  const created = (await stub.job(jobId))!;
  expect(created.settings).toMatchObject({
    target_aspect: "9:16",
    style: "tight",
    output_formats: [],
    caption_style_hint: "power",
    caption_style: { presetId: "power", overrides: {} },
  });
  expect(created.settings).not.toHaveProperty("caption_preset");
  expect(created.preset_id).toBeNull();
});

test("the styles stand in sections on a dark stage, not on the video; a picked one speaks, and the arrows go through them @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "stile.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  const styles = page.getByRole("radiogroup", { name: "Choose captions" });
  // The editor's sections and every live style, then "No captions".
  await expect(styles.getByRole("heading")).toHaveText(["Scroll stoppers", "In sync", "Easy to read", "Aesthetic", "Effects"]);
  await expect(styles.getByRole("radio")).toHaveCount(38);
  const tile = (id: string) => page.getByTestId(`start-style-${id}`);
  const canvas = (id: string) => tile(id).locator("canvas");
  const picture = (id: string) => canvas(id).evaluate((c) => (c as HTMLCanvasElement).toDataURL());
  await expect(canvas("power")).toHaveAttribute("data-drawn", "", { timeout: 15_000 });
  // The caption and nothing else: clear in its corners, the dark stage behind it.
  const look = await canvas("power").evaluate((c) => {
    const { width: w, height: h } = c as HTMLCanvasElement;
    const d = (c as HTMLCanvasElement).getContext("2d")!.getImageData(0, 0, w, h).data;
    const alpha = (x: number, y: number) => d[(y * w + x) * 4 + 3];
    const ink = d.filter((a, i) => i % 4 === 3 && a > 128).length / (w * h);
    return { corners: [alpha(0, 0), alpha(w - 1, 0), alpha(0, h - 1), alpha(w - 1, h - 1)], ink, stage: getComputedStyle(c.parentElement!).backgroundImage };
  });
  expect(look.corners).toEqual([0, 0, 0, 0]);
  expect(look.ink).toBeGreaterThan(0.1);
  const tones = [...look.stage.matchAll(/rgb\((\d+), (\d+), (\d+)\)/g)].map((m) => Math.max(...m.slice(1).map(Number)));
  expect(tones.length, look.stage).toBeGreaterThan(1);
  expect(Math.max(...tones), look.stage).toBeLessThan(70);

  // Picked, it speaks twice and ends as it stood there.
  await tile("karaoke").scrollIntoViewIfNeeded();
  await expect(canvas("karaoke")).toHaveAttribute("data-drawn", "", { timeout: 15_000 });
  const still = await picture("karaoke");
  await expect(page.locator("canvas[data-playing]")).toHaveCount(0);
  await tile("karaoke").click();
  await expect(tile("karaoke")).toHaveAttribute("aria-checked", "true");
  await expect(canvas("karaoke")).toHaveAttribute("data-playing", "");
  await expect.poll(() => picture("karaoke")).not.toBe(still);
  await expect(canvas("karaoke")).not.toHaveAttribute("data-playing", "", { timeout: 6_000 });
  expect(await picture("karaoke")).toBe(still);

  // The arrows go along the rows and over a section's end, and pick.
  const columns = await styles.locator("[class*=grid]").first().evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
  const checked = () => styles.locator('[aria-checked="true"]').getAttribute("data-style");
  const ids = await styles.getByRole("radio").evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.style));
  await tile("karaoke").focus();
  await page.keyboard.press("ArrowRight");
  expect(await checked()).toBe(ids[ids.indexOf("karaoke") + 1]);
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowUp");
  // (the nine scroll stoppers' last row, the same column or its last tile)
  expect(await checked()).toBe(ids[Math.floor((9 - 1) / columns) * columns]);
  await page.keyboard.press("End");
  expect(await checked()).toBe("none");
  await page.keyboard.press("Home");
  expect(await checked()).toBe("power");

  // Reduced motion: picked, and still.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await tile("mega").click();
  await expect(tile("mega")).toHaveAttribute("aria-checked", "true");
  await page.waitForTimeout(400);
  await expect(page.locator("canvas[data-playing]")).toHaveCount(0);
});

test("choices made during the upload are what POST /jobs carries @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  const release = await holdUpload(page);
  await chooseFile(page, { name: "zwei.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-upload")).toContainText("zwei.mp4");
  await expect(page.getByTestId("upload-dropzone")).toHaveCount(0);

  await page.getByTestId("start-style-karaoke").click();
  await expect(page.getByTestId("start-style-karaoke")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("start-style-power")).toHaveAttribute("aria-checked", "false");
  await page.getByTestId("start-more").click();
  const only = page.getByTestId("start-captions-only");
  await only.click();
  await expect(only).toHaveAttribute("aria-checked", "true");
  await expect(only).toContainText("“Cleo cut” won't cut anything either. Only silence at the start and end is trimmed.");
  // No cuts: no filler words to cut either (shown off, wanted on).
  const fillers = page.getByTestId("start-fillers");
  await expect(fillers).toHaveAttribute("aria-disabled", "true");
  await expect(fillers).toHaveAttribute("aria-checked", "false");
  await expect(fillers).toContainText("Only works when Cleo cuts.");
  await page.getByTestId("start-format-original").click();
  await expect(page.getByTestId("start-format-original")).toHaveAttribute("aria-checked", "true");
  await page.getByTestId("start-language").selectOption("de");
  // Folded, the row sums up what differs from the defaults.
  await page.getByTestId("start-more").click();
  await expect(page.getByTestId("start-more-summary")).toHaveText("Captions only · Original · German");
  release();

  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  const jobId = await jobOf(page, "zwei.mp4");
  // §4.4 row 2.
  expect(posts).toEqual([
    {
      target_aspect: "original",
      style: "none",
      remove_fillers: false,
      voice_triggers: false,
      spoken_language: "de",
      smartcam_enabled: false,
      smartcam_format: "portrait",
      resolution: "1080",
      output_formats: [],
      caption_style_hint: "karaoke",
      caption_style: { presetId: "karaoke", overrides: {} },
    },
  ]);
  expect((await stub.job(jobId))!.settings).toMatchObject({
    target_aspect: "original",
    style: "none",
    spoken_language: "de",
    caption_style: { presetId: "karaoke", overrides: {} },
  });
});

test("the last used choices come back for the next video, “Captions only” doesn't @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  await chooseFile(page, { name: "drei.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await page.getByTestId("start-style-neon").click();
  await page.getByTestId("start-more").click();
  await page.getByTestId("start-captions-only").click();
  await page.getByTestId("start-format-original").click();
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "drei.mp4");
  expect(posts[0]).toMatchObject({ style: "none", target_aspect: "original", caption_style_hint: "neon" });
  // Written as POST /jobs went out: the format and filler choice as
  // wanted, the language, the style; no pace.
  expect(await readStorage(page, PREFS)).toEqual({
    target_aspect: "original",
    remove_fillers: true,
    spoken_language: "auto",
    caption_style_last: "neon",
  });

  await page.goto("/app/new");
  await chooseFile(page, { name: "vier.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  const neon = page.getByTestId("start-style-neon");
  await expect(neon).toHaveAttribute("aria-checked", "true");
  await expect(neon.getByTestId("start-style-tag")).toHaveText("Last used");
  await expect(page.getByTestId("start-more-summary")).toHaveText("Original");
  await page.getByTestId("start-more").click();
  await expect(page.getByTestId("start-captions-only")).toHaveAttribute("aria-checked", "false");
  await expect(page.getByTestId("start-fillers")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("start-format-original")).toHaveAttribute("aria-checked", "true");
});

test("Horizontal is off for a vertical video, on for a landscape one @editor-v2", async ({ page, stub }) => {
  // The last video went out as Horizontal.
  await openWithStorage(page, "/app/new", { [PREFS]: { target_aspect: "16:9" } });
  const posts = await watchJobPosts(page);
  await chooseFile(page, { name: "hoch.webm", mimeType: "video/webm", buffer: await stub.media("portrait.webm") });
  // Folded: what this video gets.
  await expect(page.getByTestId("start-more-summary")).toHaveText("Original");
  await page.getByTestId("start-more").click();
  const wide = page.getByTestId("start-format-16x9");
  await expect(wide).toHaveAttribute("aria-disabled", "true");
  await expect(wide).toHaveAttribute("aria-checked", "false");
  await expect(page.getByTestId("start-vertical-hint")).toHaveText("Your video is vertical, so Horizontal isn't available.");
  await expect(page.getByTestId("start-format-original")).toHaveAttribute("aria-checked", "true");
  await wide.click({ force: true });
  await expect(page.getByTestId("start-format-original")).toHaveAttribute("aria-checked", "true");
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "hoch.webm");
  expect(posts[0]).toMatchObject({ target_aspect: "original", smartcam_enabled: false });
  // The wish stays (only this video couldn't have it).
  expect(await readStorage(page, PREFS)).toMatchObject({ target_aspect: "16:9" });

  // A landscape video: Horizontal as wished. Vertical crops it: the
  // folded row says so.
  await page.goto("/app/new");
  await chooseFile(page, { name: "quer.webm", mimeType: "video/webm", buffer: await stub.media("landscape.webm") });
  await expect(page.getByTestId("start-more-summary")).toHaveText("Horizontal");
  await page.getByTestId("start-more").click();
  await expect(wide).not.toHaveAttribute("aria-disabled", "true");
  await expect(wide).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("start-vertical-hint")).toHaveCount(0);
  await page.getByTestId("start-format-9x16").click();
  await page.getByTestId("start-more").click();
  await expect(page.getByTestId("start-more-summary")).toHaveText("Vertical");
  await page.getByTestId("start-cancel").click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
});

test("Your default is preselected and sent whole; old prefs and earlier projects change nothing @editor-v2", async ({ page, stub }) => {
  // "Save as default" in the Style tab, Neon for the last video and a
  // pace from the old start screen.
  await openWithStorage(page, "/app/new", {
    [PREFS]: {
      style: "smooth",
      caption_style_default: { presetId: "karaoke", overrides: { wordsPerPage: 2 } },
      caption_style_last: "neon",
    },
  });
  const posts = await watchJobPosts(page);
  await chooseFile(page, { name: "standard.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  const karaoke = page.getByTestId("start-style-karaoke");
  await expect(karaoke).toHaveAttribute("aria-checked", "true");
  await expect(karaoke.getByTestId("start-style-tag")).toHaveText("Your default");
  const neon = page.getByTestId("start-style-neon");
  await expect(neon).toHaveAttribute("aria-checked", "false");
  await expect(neon.getByTestId("start-style-tag")).toHaveText("Last used");
  await expect(page.getByTestId("start-style-tag")).toHaveCount(2);
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "standard.mp4");
  // §4.4 row 4.
  expect(posts[0]).toMatchObject({
    style: "tight",
    caption_style_hint: "karaoke",
    caption_style: { presetId: "karaoke", overrides: { wordsPerPage: 2 } },
  });
  expect(posts[0]).not.toHaveProperty("caption_preset");

  // Earlier projects, and old prefs without cuts or voice commands: Power
  // and one tight cut like everyone (§4.4 row 5; no Clipper any more).
  const done = await stub.seed("done");
  await openWithStorage(page, "/app/new", {
    [LIBRARY]: [libEntry(done.id, "alt.mp4")],
    [PREFS]: { style: "none", voice_triggers: false },
  });
  await chooseFile(page, { name: "frueher.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-style-power")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("start-style-tag")).toHaveCount(0);
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await expect.poll(() => posts.length, { timeout: 30_000 }).toBe(2);
  expect(posts[1]).toMatchObject({
    style: "tight",
    remove_fillers: true,
    voice_triggers: true,
    caption_style_hint: "power",
    caption_style: { presetId: "power", overrides: {} },
  });
  expect(posts[1]).not.toHaveProperty("caption_preset");
});

test("Let’s go while it uploads: it waits, the choices stay open, then it starts by itself @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  const release = await holdUpload(page);
  await chooseFile(page, { name: "gleich.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await startGo(page);
  const go = page.getByTestId("start-go");
  await expect(go).toHaveAttribute("data-state", "waiting");
  await expect(go).toHaveText("Starts after the upload");
  await expect(go).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByTestId("start-announce")).toHaveText("Starts after the upload");
  // Until POST /jobs goes out, a choice still counts.
  await page.getByTestId("start-style-neon").click();
  await expect(page.getByTestId("start-style-neon")).toHaveAttribute("aria-checked", "true");
  await page.waitForTimeout(500);
  expect(posts).toEqual([]);

  release();
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "gleich.mp4");
  expect(posts).toHaveLength(1);
  expect(posts[0]).toMatchObject({ caption_style_hint: "neon", caption_style: { presetId: "neon", overrides: {} } });
});

test("X: back to New video, nothing uploaded, nothing listed @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url() === `${API}/jobs`) posts.push(r.url());
  });
  await chooseFile(page, { name: "weg.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  await expect.poll(async () => (await storedJobs(page)).map((j) => j.filename)).toEqual(["weg.mp4"]);

  await page.getByRole("button", { name: "Cancel upload" }).click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  // Focus is back on the card's button.
  await expect(page.getByRole("button", { name: "Choose video" })).toBeFocused();
  await expect.poll(() => storedJobs(page)).toEqual([]);
  await page.waitForTimeout(1500);
  expect(posts).toEqual([]);
  expect(await storedJobs(page)).toEqual([]);
});

test("leaving before Let’s go keeps the video waiting; Continue brings it back, Let’s go starts it @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  await chooseFile(page, { name: "wartet.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await page.getByTestId("start-style-neon").click();
  await expect(page.getByTestId("start-style-neon")).toHaveAttribute("aria-checked", "true");

  // Projects in the menu: the video waits there. Nothing works on it
  // until "Let's go": its row says so.
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  await expect(page).toHaveURL(`${WEB}/app`);
  const tile = jobCard(page, "wartet.mp4");
  await expect(tile.getByTestId("job-card-status")).toHaveText("Waiting for “Let’s go”");
  await expect(tile).toHaveAttribute("data-state", "uploading");
  await expect(tile.getByTestId("job-card-cancel")).toBeVisible();
  // Its two actions are big enough to tap.
  // (Polled: while the screen fades in, the box is measured through its
  // transform, a hair under its height.)
  for (const id of ["job-card-continue-start", "job-card-cancel"]) {
    await expect.poll(async () => (await tile.getByTestId(id).boundingBox())!.height, { message: id }).toBeGreaterThanOrEqual(44);
  }
  await page.waitForTimeout(1500);
  expect(posts).toEqual([]);

  // "Continue": the same video and choices on Choose captions, the focus
  // on its heading as after the pick.
  await tile.getByTestId("job-card-continue-start").click();
  await expect(page).toHaveURL(`${WEB}/app/new`);
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  await expect(page.getByRole("heading", { level: 1, name: "Choose captions" })).toBeFocused();
  await expect(page.getByTestId("start-upload")).toContainText("wartet.mp4");
  await expect(page.getByTestId("start-style-neon")).toHaveAttribute("aria-checked", "true");
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "wartet.mp4");
  expect(posts).toHaveLength(1);
  expect(posts[0]).toMatchObject({ caption_style_hint: "neon", caption_style: { presetId: "neon", overrides: {} } });
  expect((await storedJobs(page)).filter((j) => j.filename === "wartet.mp4")).toHaveLength(1);
});

test("the browser's Back neither starts nor discards the video @editor-v2", async ({ page, stub }) => {
  const done = await stub.seed("done");
  await openWithStorage(page, "/app", { [JOBS]: [job(done.id, "alt.mp4")] });
  const posts = await watchJobPosts(page);
  await page.getByRole("link", { name: /^Upload( video)?$/ }).click();
  await expect(page).toHaveURL(`${WEB}/app/new`);
  await chooseFile(page, { name: "zurueck.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style");

  await page.goBack();
  await expect(page).toHaveURL(`${WEB}/app`);
  await expect(jobCard(page, "zurueck.mp4").getByTestId("job-card-status")).toHaveText("Waiting for “Let’s go”");
  await page.waitForTimeout(1500);
  expect(posts).toEqual([]);

  // Forward again: the same video, still waiting; X gives it up.
  await page.goForward();
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  await expect(page.getByTestId("start-upload")).toContainText("zurueck.mp4");
  await page.getByTestId("start-cancel").click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await expect.poll(async () => (await storedJobs(page)).map((j) => j.filename)).toEqual(["alt.mp4"]);
  await page.waitForTimeout(1000);
  expect(posts).toEqual([]);
});

test("leaving while the picked video is checked starts nothing @editor-v2", async ({ page, stub }) => {
  const done = await stub.seed("done");
  // GET /config is slow: the pick-time check waits for it (up to 4 s).
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route(`${API}/config`, async (r) => {
    await held;
    await r.continue().catch(() => {});
  });
  await openWithStorage(page, "/app/new", { [JOBS]: [job(done.id, "alt.mp4")] });
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().startsWith(`${API}/uploads/`) || (r.method() === "POST" && r.url() === `${API}/jobs`)) sent.push(r.url());
  });
  await chooseFile(page, { name: "geprueft.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-preparing")).toHaveText("Preparing video…");
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  await expect(page).toHaveURL(`${WEB}/app`);
  release();
  await page.waitForTimeout(5000);
  expect(sent).toEqual([]);
  expect((await storedJobs(page)).map((j) => j.filename)).toEqual(["alt.mp4"]);
  await expect(jobCard(page, "geprueft.mp4")).toHaveCount(0);
  // New video again: nothing waits there either.
  await page.getByRole("link", { name: /^Upload( video)?$/ }).click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
});

test("a video over the limits is refused on New video: nothing uploads, nothing is listed @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().startsWith(`${API}/uploads/`) || (r.method() === "POST" && r.url() === `${API}/jobs`)) sent.push(r.url());
  });
  // 31 minutes, and no telling its format: over the 30-minute cap.
  await chooseFile(page, { name: "lang.webm", mimeType: "video/webm", buffer: await stub.media("long.webm") });
  const error = page.getByTestId("start-pick-error");
  await expect(error).toHaveText("This video is 31\u00a0min long. Up to 60\u00a0min only works in 1080p at 30\u00a0fps, otherwise up to\u00a030. Shorten or split it.");
  await expect(error).toHaveAttribute("role", "alert");
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await page.waitForTimeout(1000);
  expect(sent).toEqual([]);
  expect(await storedJobs(page)).toEqual([]);
});

test("a file over the size cap is refused on New video with the cap, which the card no longer lists @editor-v2", async ({ page }) => {
  // A 10 MB cap (GET /config), and a length limit the caption shows: the
  // page has this config before the pick.
  await page.route(`${API}/config`, async (route) => {
    const r = await route.fetch();
    const body = (await r.json()) as { limits: { max_upload_bytes: number; max_seconds: number | null; light: { max_seconds: number } } };
    body.limits.max_upload_bytes = 10_000_000;
    // (One limit for every format: two are upload-hints.spec's.)
    body.limits.max_seconds = body.limits.light.max_seconds = 60;
    await route.fulfill({ response: r, json: body });
  });
  await openWithStorage(page, "/app/new");
  await expect(page.getByTestId("start-limits")).toHaveText("up to 1 min");
  await expect(page.getByTestId("upload-dropzone")).not.toContainText("GB");
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().startsWith(`${API}/uploads/`) || (r.method() === "POST" && r.url() === `${API}/jobs`)) sent.push(r.url());
  });
  await chooseFile(page, { name: "gross.mp4", mimeType: "video/mp4", buffer: Buffer.alloc(10_500_000) });
  const error = page.getByTestId("start-pick-error");
  await expect(error).toHaveText("This video is 0.1\u00a0GB. The limit is 0.01\u00a0GB. Shorten it or export it smaller.");
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  expect(sent).toEqual([]);
});

test("a refusal on New video follows a switch of the language @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de" });
  await chooseFile(page, { name: "lang.webm", mimeType: "video/webm", buffer: await stub.media("long.webm") });
  const error = page.getByTestId("start-pick-error");
  await expect(error).toHaveText("Dieses Video ist 31\u00a0Min. lang. Bis 60\u00a0Min. gehen nur in 1080p mit 30\u00a0fps, sonst bis\u00a030. Kürze es oder teil es auf.");
  // English picked in Settings, in another tab: this one follows. (Its
  // choice says German once the page has read what is stored; the server's
  // HTML says English, and picking that again would change nothing.)
  const other = await page.context().newPage();
  await other.goto("/app/settings");
  const languages = other.getByTestId("language-switcher");
  await expect(languages).toHaveValue("de");
  await languages.selectOption("en");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("New video");
  await expect(error).toHaveText("This video is 31\u00a0min long. Up to 60\u00a0min only works in 1080p at 30\u00a0fps, otherwise up to\u00a030. Shorten or split it.");
  await other.close();
});

/** How far New video's legal line ends above the tab bar (≥ 0: in view). */
async function legalClear(page: Page) {
  const bar = (await page.getByTestId("tabbar").boundingBox())!;
  const box = (await page.getByTestId("upload-dropzone").getByTestId("upload-terms").boundingBox())!;
  return bar.y - (box.y + box.height);
}

/** How far New video's card ends above the tab bar (≥ 0: its foot, the
 *  rounded border under the legal line, isn't cut off by the bar). */
async function cardClear(page: Page) {
  const bar = (await page.getByTestId("tabbar").boundingBox())!;
  const box = (await page.getByTestId("upload-dropzone").boundingBox())!;
  return bar.y - (box.y + box.height);
}

/** New video in `lang` (its messages loaded). */
async function inLanguage(page: Page, lang: string) {
  await page.evaluate((l) => localStorage.setItem("cleocuts.lang", l), lang);
  await page.reload();
  if (lang !== "en") await expect(page.locator(`html[data-i18n~="${lang}"]`)).toHaveCount(1);
  await expect(page.locator("html")).toHaveAttribute("lang", lang);
  await expect(page.getByTestId("upload-dropzone").getByTestId("upload-terms")).toBeVisible();
}

// Dec 2026 (the owner: too much text on the card): the terms are one
// small line at the card's foot, "Mit dem Hochladen akzeptierst du die
// AGB. Datenschutz". It used to say more ("…und bestätigst, dass du
// mindestens 16 bist und die Rechte an deinem Video hast"); the age and
// the rights are in the terms themselves (§ 3, § 5), which the line names
// before a pick (§ 305 Abs. 2 BGB). The privacy notice moved from a link
// under the card into the line, as a link of its own: never part of what
// the sentence accepts, so the sentence ends with its full stop before it
// (the review found "…die AGB · Datenschutz" read like a list of what is
// accepted, and a screen reader heard no boundary at all).
test("New video names the terms before a pick: one line at the card's foot, above a phone's tab bar, its links to /terms and /privacy @editor-v2", async ({ page, isMobile, browserName }) => {
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de" });
  const card = page.getByTestId("upload-dropzone");
  const terms = card.getByTestId("upload-terms");
  await expect(terms.locator("#start-terms")).toHaveText("Mit dem Hochladen akzeptierst du die AGB.");
  // Read as it is shown and as its text runs: the sentence, then the link.
  expect(await terms.evaluate((el) => (el as HTMLElement).innerText.replace(/\s+/g, " ").trim())).toBe(
    "Mit dem Hochladen akzeptierst du die AGB. Datenschutz",
  );
  expect(await terms.evaluate((el) => el.textContent)).toBe("Mit dem Hochladen akzeptierst du die AGB. Datenschutz");
  await expect(terms.getByRole("link")).toHaveText(["AGB", "Datenschutz"]);
  await expect(terms.getByRole("link", { name: "AGB" })).toHaveAttribute("href", "/terms");
  await expect(terms.getByRole("link", { name: "Datenschutz" })).toHaveAttribute("href", "/privacy");
  await expect(terms).toBeInViewport();
  if (isMobile) {
    // Above the tab bar on this phone, and on a short one (a 4.7-inch
    // iPhone in Safari shows about 375 × 550).
    expect(await legalClear(page)).toBeGreaterThanOrEqual(0);
    await page.setViewportSize({ width: 375, height: 548 });
    await expect.poll(() => legalClear(page)).toBeGreaterThanOrEqual(0);
  }
  // The card's button says the length limits and the terms (a screen
  // reader hears them before the pick), not the privacy link's word.
  // (Playwright's own accessible-name model puts a space before the full
  // stop, for the link's absolutely positioned tap area; Chrome's
  // accessibility tree, below, reads "…die AGB.".)
  await expect(page.locator("#start-choose")).toHaveAccessibleDescription(/^1080p mit 30\sfps: bis 60\sMin\. sonst bis 30\sMin\. Mit dem Hochladen akzeptierst du die AGB ?\.$/);
  if (browserName === "chromium") {
    const cdp = await page.context().newCDPSession(page);
    const { nodes } = (await cdp.send("Accessibility.getFullAXTree")) as {
      nodes: { role?: { value?: string }; name?: { value?: string }; description?: { value?: string } }[];
    };
    const button = nodes.find((n) => n.role?.value === "button" && n.name?.value === "Video wählen");
    expect(button?.description?.value).toMatch(/^1080p mit 30\sfps: bis 60\sMin\. sonst bis 30\sMin\. Mit dem Hochladen akzeptierst du die AGB\.$/);
  }
  // The privacy link under the card is gone: the screen's one privacy
  // link is the line's.
  await expect(page.getByTestId("start-screen").locator('a[href="/privacy"]')).toHaveCount(1);
  await expect(card.getByTestId("upload-privacy")).toHaveText("Datenschutz");
  // Each link opens its page, not the chooser.
  let chooser = false;
  page.on("filechooser", () => (chooser = true));
  await terms.getByRole("link", { name: "AGB" }).click();
  await expect(page).toHaveURL(`${WEB}/terms`);
  await page.goBack();
  await card.getByTestId("upload-privacy").click();
  await expect(page).toHaveURL(`${WEB}/privacy`);
  expect(chooser).toBe(false);
});

test("New video's legal line: one line on a 360 px phone in German and English, inside the card in every language on a 390 px phone @editor-v2", async ({ page, isMobile }) => {
  test.skip(!isMobile, "phone widths");
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de" });
  const terms = page.getByTestId("upload-dropzone").getByTestId("upload-terms");
  /** The line's lines, and whether its text stays inside the card (within
   *  its border), set in `font` ("": the page's own). */
  const fit = (font: string) =>
    terms.evaluate((el, font) => {
      const p = el as HTMLElement;
      p.style.fontFamily = font;
      const cs = getComputedStyle(p);
      const box = p.getBoundingClientRect();
      const card = p.closest('[data-testid="upload-dropzone"]')!.getBoundingClientRect();
      const lines = Math.round((box.height - parseFloat(cs.paddingTop)) / parseFloat(cs.lineHeight));
      const text = document.createRange();
      text.selectNodeContents(p);
      const inside = [...text.getClientRects()].every((r) => r.left >= card.left + 1 && r.right <= card.right - 1);
      p.style.fontFamily = "";
      return { lines, inside };
    }, font);
  // A phone sets it in SF Pro (iPhone) or Roboto (Android): measured in
  // Inter, which has SF Pro's widths, or where a machine lacks it in
  // Liberation Sans, Arial's (Roboto's are close). DejaVu Sans, what a
  // Linux machine without them falls back to (CI), is a wider face no
  // phone has: there a line may take two lines (below), never overflow.
  const PHONE_FONT = 'Inter, "Liberation Sans", Arial, sans-serif';
  const WIDE_FONT = '"DejaVu Sans", Verdana, sans-serif';
  await page.setViewportSize({ width: 360, height: 780 });
  for (const lang of ["de", "en"]) {
    await inLanguage(page, lang);
    expect(await fit(PHONE_FONT), lang).toEqual({ lines: 1, inside: true });
    expect((await fit("")).inside, lang).toBe(true);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  for (const lang of LANGS) {
    await inLanguage(page, lang);
    for (const font of [PHONE_FONT, "", WIDE_FONT]) {
      const { lines, inside } = await fit(font);
      expect(inside, `${lang}, ${font || "page font"}`).toBe(true);
      expect(lines, `${lang}, ${font || "page font"}`).toBeLessThanOrEqual(2);
    }
    expect(await horizontalOverflow(page), lang).toBeLessThanOrEqual(1);
    expect(await legalClear(page), lang).toBeGreaterThanOrEqual(0);
  }
});

test("New video's quiet links take a tap a little beyond their words (24 px or more), 8 px or more apart, and show the focus ring @editor-v2", async ({ page }) => {
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de" });
  const terms = page.getByTestId("upload-dropzone").getByTestId("upload-terms");
  const areas: { left: number; right: number }[] = [];
  for (const name of ["AGB", "Datenschutz"]) {
    const link = terms.getByRole("link", { name });
    // How far a tap still reaches the link, from its word's middle
    // outwards (WCAG 2.5.8: 24 × 24 px).
    const area = await link.evaluate((el) => {
      const b = el.getBoundingClientRect();
      const is = (x: number, y: number) => document.elementFromPoint(x, y)?.closest("a") === el;
      const cx = b.left + b.width / 2;
      const cy = b.top + b.height / 2;
      let top = cy;
      let bottom = cy;
      let left = cx;
      let right = cx;
      while (is(cx, top - 1)) top--;
      while (is(cx, bottom + 1)) bottom++;
      while (is(left - 1, cy)) left--;
      while (is(right + 1, cy)) right++;
      return { height: bottom - top, width: right - left, word: b.height, left, right };
    });
    expect(area.height, name).toBeGreaterThanOrEqual(24);
    expect(area.width, name).toBeGreaterThanOrEqual(24);
    // Taller than the line itself (the review measured 29 px; 33 now).
    expect(area.height, name).toBeGreaterThanOrEqual(32);
    areas.push(area);
  }
  // A tap between the two lands on the card (its chooser), not on the
  // other link: 8 px or more between their areas (it was 2–3 px).
  expect(areas[1].left - areas[0].right).toBeGreaterThanOrEqual(8);
  // Keyboard: from the card's button to the terms, then the privacy
  // link, each with the ring.
  await page.locator("#start-choose").focus();
  for (const name of ["AGB", "Datenschutz"]) {
    await page.keyboard.press("Tab");
    const link = terms.getByRole("link", { name });
    await expect(link).toBeFocused();
    expect(await link.evaluate((el) => [el.matches(":focus-visible"), getComputedStyle(el).outlineStyle, getComputedStyle(el).outlineWidth])).toEqual([
      true,
      "solid",
      "2px",
    ]);
  }
});

test("New video's one caption: the length limit (none without one), on desktop after or drop it here @editor-v2", async ({ page, isMobile }) => {
  // (One limit for every format: two are upload-hints.spec's.)
  let limit: number | null = 1800;
  await page.route(`${API}/config`, async (route) => {
    const r = await route.fetch();
    const body = (await r.json()) as { limits: { max_seconds: number | null; light: { max_seconds: number | null } } };
    body.limits.max_seconds = body.limits.light.max_seconds = limit;
    await route.fulfill({ response: r, json: body });
  });
  await openWithStorage(page, "/app/new");
  const caption = page.getByTestId("start-caption");
  // What it shows (its spaces plain), and how many dots between its parts:
  // each is drawn on a space of its own.
  const shown = () => caption.evaluate((el) => (el as HTMLElement).innerText.replace(/\s+/g, " ").trim());
  const dots = () =>
    caption.evaluate(
      (el) =>
        [...el.querySelectorAll("span")].filter(
          (s) => s.textContent === " " && s.getBoundingClientRect().width > 8 && getComputedStyle(s).backgroundImage !== "none",
        ).length,
    );
  await expect(page.getByTestId("start-limits")).toHaveText("up to 30 min");
  expect(await shown()).toBe(isMobile ? "up to 30 min" : "or drop it here up to 30 min");
  expect(await dots()).toBe(isMobile ? 0 : 1);
  // No length limit: no caption on a phone, "or drop it here" on desktop;
  // the card's button is still described by the terms.
  limit = null;
  await page.reload();
  await expect(page.getByTestId("upload-dropzone")).toBeVisible();
  await expect(page.getByTestId("start-limits")).toHaveCount(0);
  // (Polled: the screen can show the limit it knew before the reload until
  // the new config is in.)
  if (isMobile) await expect(caption).toBeHidden();
  else {
    await expect.poll(shown).toBe("or drop it here");
    expect(await dots()).toBe(0);
  }
  // (Playwright's model: a space before the full stop, see above.)
  await expect(page.locator("#start-choose")).toHaveAccessibleDescription(/^By uploading, you accept the Terms ?\.$/);
});

test("with an interrupted upload offered too, New video's terms and the card's foot stay above a phone's tab bar @editor-v2", async ({ page, isMobile }) => {
  test.skip(!isMobile, "a phone's tab bar");
  // (Nor does the filming tip join it: this device has picked a video.)
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de", [TIP_SEEN]: null });
  await seedResume(page, "Interview_Folge_12_final.MOV");
  await page.waitForLoadState("networkidle");
  await page.reload();
  await expect(page.getByTestId("start-resume")).toContainText("Interview_Folge_12_final.MOV");
  await expect(page.getByTestId("film-tip")).toHaveCount(0);
  // This phone, tall ones narrower than it, and the ones the review found
  // the card's foot (and on the shortest the legal line) under the bar:
  // an iPhone 13/14 and 15 in Safari, a 360 × 780 Android, a 4.7-inch
  // iPhone in Safari. The frames take only the room the card has left
  // (on the shortest none: they step aside).
  for (const [width, height] of [
    [412, 839],
    [360, 800],
    [393, 786],
    [390, 664],
    [393, 659],
    [360, 780],
    [375, 548],
  ]) {
    await page.setViewportSize({ width, height });
    await expect.poll(() => legalClear(page), { message: `legal line, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
    await expect.poll(() => cardClear(page), { message: `card, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
  }
  // Also in a face wider than any phone's: DejaVu Sans, what CI's WebKit
  // draws with (the offer's text and the legal line take a line more).
  // There the card's foot was 13 px under the bar on 375 × 548 until a
  // short phone set the offer and the card's button closer.
  const wide = await page.addStyleTag({ content: '*, *::before, *::after { font-family: "DejaVu Sans", Verdana, sans-serif !important; }' });
  for (const [width, height] of [
    [390, 664],
    [393, 659],
    [360, 780],
    [375, 548],
  ]) {
    await page.setViewportSize({ width, height });
    await expect.poll(() => legalClear(page), { message: `wide face, legal line, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
    await expect.poll(() => cardClear(page), { message: `wide face, card, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
  }
  await wide.evaluate((el) => (el as Element).remove());
  // Their size never animates (it did, 280 ms, also as the offered upload
  // came in after the first paint, while the card moved down).
  expect(await page.getByTestId("start-examples").evaluate((el) => getComputedStyle(el).transitionProperty)).not.toMatch(/still/);
});

test("New video's legal line stays above a phone's tab bar while the card says something: preparing, a refusal @editor-v2", async ({ page, isMobile, stub }) => {
  test.skip(!isMobile, "a phone's tab bar");
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de" });
  // "Video wird vorbereitet…": the chooser closed, no file yet.
  await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
  await chooserCloses(page);
  await expect(page.getByTestId("start-preparing")).toBeVisible();
  await expect(page.getByTestId("start-preparing-slow")).toBeVisible();
  for (const [width, height] of [
    [412, 839],
    [390, 664],
    [375, 548],
  ]) {
    await page.setViewportSize({ width, height });
    await expect.poll(() => legalClear(page), { message: `preparing, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
    await expect.poll(() => cardClear(page), { message: `preparing, card, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
  }
  await page.getByTestId("upload-input").dispatchEvent("cancel");
  await expect(page.getByTestId("start-preparing")).toHaveCount(0);
  // Refused at the pick (31 minutes: over the limit, which it names).
  await page.setViewportSize({ width: 412, height: 839 });
  await chooseFile(page, { name: "lang.webm", mimeType: "video/webm", buffer: await stub.media("long.webm") });
  await expect(page.getByTestId("start-pick-error")).toContainText("sonst bis\u00a030.");
  for (const [width, height] of [
    [412, 839],
    [390, 664],
    [375, 548],
  ]) {
    await page.setViewportSize({ width, height });
    await expect.poll(() => legalClear(page), { message: `refusal, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
    await expect.poll(() => cardClear(page), { message: `refusal, card, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
  }
});

// Safari's engine as an iPhone (CI's safari-iphone entry runs the @safari
// tests in WebKit as an iPhone 15; the pixel7 entry runs this in
// Chromium). On a phone the stills take only the room the card has left:
// a size container (container queries, cqh) and a registered custom
// property (@property) do it, and Chromium alone doesn't vouch for them in
// Safari (a WebKit-only layout bug went through before: the Vorschau's
// frame 0 px wide, 2026-11). The owner works on an iPhone.
test("New video in Safari on an iPhone: the stills show at their size, the legal line and the card's foot stay above the tab bar, also with an upload offered @editor-v2 @safari", async ({ page, isMobile }) => {
  test.skip(!isMobile, "a phone's tab bar");
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de" });
  const card = page.getByTestId("upload-dropzone");
  await expect(card.getByTestId("upload-terms")).toBeVisible();
  const front = page.getByTestId("start-examples").locator('[data-slot="front"]');
  /** The front still's width (0: stepped aside, as on a short phone with a message). */
  const frameWidth = async () => {
    if (!(await front.isVisible())) return 0;
    return Math.round((await front.boundingBox())?.width ?? 0);
  };
  const sideways = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  // This phone: the stills at a real size (120 px and more), 9:16, over
  // the button; the legal line and the card's foot above the tab bar.
  await expect.poll(frameWidth, { message: "the front still's width" }).toBeGreaterThanOrEqual(100);
  const idle = await frameWidth();
  const still = (await front.boundingBox())!;
  expect(Math.abs(still.width / still.height - 9 / 16), `still ${still.width} × ${still.height}`).toBeLessThan(0.02);
  const pill = (await card.locator("span[data-variant]").boundingBox())!;
  expect(still.y + still.height, "the stills end above the button").toBeLessThanOrEqual(pill.y);
  expect(await legalClear(page)).toBeGreaterThanOrEqual(0);
  expect(await cardClear(page)).toBeGreaterThanOrEqual(0);
  expect(await sideways()).toBeLessThanOrEqual(1);
  // A 4.7-inch iPhone in Safari (about 375 × 550): smaller stills, the
  // legal line and the card's foot still above the bar.
  await page.setViewportSize({ width: 375, height: 548 });
  await expect.poll(() => legalClear(page), { message: "legal line, 375 × 548" }).toBeGreaterThanOrEqual(0);
  await expect.poll(() => cardClear(page), { message: "card, 375 × 548" }).toBeGreaterThanOrEqual(0);
  const short = await frameWidth();
  expect(short === 0 || short >= 50, `front still ${short} px on 375 × 548`).toBe(true);
  expect(await sideways()).toBeLessThanOrEqual(1);
  // An interrupted upload offered above the card: the stills make room
  // (smaller, or aside), never the legal line or the card's foot.
  await seedResume(page, "Interview_Folge_12_final.MOV");
  await page.waitForLoadState("networkidle");
  await page.reload();
  await expect(page.getByTestId("start-resume")).toContainText("Interview_Folge_12_final.MOV");
  for (const [width, height] of [
    [393, 659],
    [375, 548],
  ]) {
    await page.setViewportSize({ width, height });
    await expect.poll(() => legalClear(page), { message: `resume, legal line, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
    await expect.poll(() => cardClear(page), { message: `resume, card, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
    expect(await frameWidth(), `resume, front still, ${width} × ${height}`).toBeLessThanOrEqual(idle);
    expect(await sideways()).toBeLessThanOrEqual(1);
  }
});

test("New video's example frames: three stills, hidden from assistive tech; the card keeps its size while they come and takes their tap @editor-v2", async ({ page }) => {
  // The front still comes with the page: preloaded in its head.
  const html = await (await page.request.get("/app/new")).text();
  expect(html).toMatch(/<link rel="preload"[^>]*ring-cafe-270\.webp 270w/);
  // The stills held back until the screen has settled.
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/landing/video/ring-*.webp", async (r) => {
    await held;
    await r.continue().catch(() => {});
  });
  await page.goto("/imprint");
  await page.evaluate(() => localStorage.clear());
  // (Not "load": that would wait for the held stills.)
  await page.goto("/app/new", { waitUntil: "domcontentloaded" });
  const card = page.getByTestId("upload-dropzone");
  const frames = card.getByTestId("start-examples");
  const stills = frames.locator("img");
  await expect(stills).toHaveCount(3);
  // The side frames swing out from behind the front one (none under
  // reduced motion, below); measured once the screen has settled.
  await expect(frames.locator('[data-slot="left"]')).not.toHaveCSS("animation-name", "none");
  await page.waitForFunction(() =>
    document.querySelector('[data-testid="start-screen"]')!.getAnimations({ subtree: true }).every((a) => a.playState === "finished"),
  );
  const shown = () =>
    stills.evaluateAll((imgs) =>
      (imgs as HTMLImageElement[]).filter((i) => i.complete && i.naturalWidth > 0 && getComputedStyle(i).opacity === "1").length,
    );
  expect(await shown()).toBe(0);
  const before = [await card.boundingBox(), await frames.boundingBox()];
  release();
  await expect.poll(shown).toBe(3);
  expect([await card.boundingBox(), await frames.boundingBox()]).toEqual(before);

  // Decorative: no image to a screen reader, the card still one button.
  await expect(frames).toHaveAttribute("aria-hidden", "true");
  for (const still of await stills.all()) await expect(still).toHaveAttribute("alt", "");
  await expect(card.getByRole("img")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Choose video", exact: true })).toHaveCount(1);

  // A tap on the frames is the card's: the chooser opens.
  await Promise.all([page.waitForEvent("filechooser", { timeout: 10_000 }), frames.click({ force: true })]);

  // Reduced motion: they stand still from the start.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload();
  for (const slot of ["left", "right", "front"]) {
    await expect(frames.locator(`[data-slot="${slot}"]`)).toHaveCSS("animation-name", "none");
  }
});

test("a file dragged across New video's card stays over it, also where Safari's leave has no relatedTarget @editor-v2", async ({ page }) => {
  await openWithStorage(page, "/app/new");
  const zone = page.getByTestId("upload-dropzone");
  await expect(zone).toBeVisible();
  // onto the card, then onto the button inside it: Safari sends the card's
  // leave with no relatedTarget (WebKit bug 66547) — still over the card
  await zone.evaluate((el) => {
    const fire = (t: Element, type: string) =>
      t.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: new DataTransfer() }));
    const inner = el.querySelector("button")!;
    fire(el, "dragenter");
    fire(el, "dragover");
    fire(inner, "dragenter");
    fire(el, "dragleave");
  });
  await page.waitForTimeout(100);
  await expect(zone).toHaveAttribute("data-over", "true");
  // off the button and out of the card: not over it any more
  await zone.evaluate((el) =>
    el.querySelector("button")!.dispatchEvent(new DragEvent("dragleave", { bubbles: true, cancelable: true, dataTransfer: new DataTransfer() })),
  );
  await expect(zone).not.toHaveAttribute("data-over");
});

test("not a video, or an empty file: refused on New video before a byte goes up, picked or dropped; a video of an odd type is taken @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && (r.url().includes("/uploads/") || r.url() === `${API}/jobs`)) sent.push(r.url());
  });
  const error = page.getByTestId("start-pick-error");
  await chooseFile(page, { name: "notizen.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4\n%%EOF\n") });
  await expect(error).toHaveText("That's not a video. Pick a video file.");
  await chooseFile(page, { name: "leer.mp4", mimeType: "video/mp4", buffer: Buffer.alloc(0) });
  await expect(error).toHaveText("This file is empty. Please choose a video file.");
  // Dropped on the card: the same check.
  await page.getByTestId("upload-dropzone").evaluate((el) => {
    const dt = new DataTransfer();
    dt.items.add(new File(["not a video"], "foto.png", { type: "image/png" }));
    el.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
  });
  await expect(error).toHaveText("That's not a video. Pick a video file.");
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await page.waitForTimeout(500);
  expect(sent).toEqual([]);
  expect(await storedJobs(page)).toEqual([]);
  // A video the browser types oddly goes by its extension.
  await chooseFile(page, { name: "kamera.mp4", mimeType: "application/octet-stream", buffer: await stub.media("grid.mp4") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  await expect(page.getByTestId("start-upload")).toContainText("kamera.mp4");
  await page.getByTestId("start-cancel").click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
});

test("the server refuses the video itself (no sound track): Choose another video on the strip gives it up and opens the chooser @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  // (A WebM: the page can't look into it, so only the server finds out.)
  await chooseFile(page, { name: "stumm.webm", mimeType: "video/webm", buffer: await stub.media("silent.webm") });
  await startGo(page);
  const failed = page.getByTestId("start-upload-failed");
  await expect(failed).toContainText("This video has no sound track", { timeout: 30_000 });
  // The same file would get the same answer: no Try again.
  await expect(failed.getByTestId("start-retry")).toHaveCount(0);
  const another = failed.getByTestId("start-another");
  await expect(another).toHaveText("Choose another video");
  // The resting go button leads there.
  await page.getByTestId("start-go").click({ force: true });
  await expect(another).toBeFocused();
  const [chooser] = await Promise.all([page.waitForEvent("filechooser"), another.click()]);
  // Given up: New video behind the chooser, nothing of it left.
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await expect.poll(async () => (await storedJobs(page)).map((j) => j.filename)).toEqual([]);
  await chooser.setFiles({ name: "mit-ton.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  await expect(page.getByTestId("start-upload")).toContainText("mit-ton.mp4");
});

test("a video the server refused, on Projects: Choose another video and Remove, no Try again; the pick goes on on New video @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "stumm.webm", mimeType: "video/webm", buffer: await stub.media("silent.webm") });
  await startGo(page);
  await expect(page.getByTestId("start-upload-failed")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  const tile = jobCard(page, "stumm.webm");
  await expect(tile).toHaveAttribute("data-state", "upload_failed");
  await expect(tile.getByTestId("job-card-status")).toContainText("This video has no sound track");
  await expect(tile.getByTestId("job-card-retry")).toHaveCount(0);
  await expect(tile.getByTestId("job-card-another")).toHaveText("Choose another video");
  await expect(tile.getByTestId("job-card-remove")).toBeVisible();
  // Its reason says what to do: no code, no report link.
  await expect(tile.getByTestId("job-card-report")).toHaveCount(0);
  await expect(tile).not.toContainText("no_audio");
  // The chooser opens right there; the video picked starts on New video
  // (its captions are chosen for it) and the refused one goes.
  const [chooser] = await Promise.all([page.waitForEvent("filechooser"), tile.getByTestId("job-card-another").click()]);
  await chooser.setFiles({ name: "mit-ton.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page).toHaveURL(`${WEB}/app/new`);
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  await expect(page.getByTestId("start-upload")).toContainText("mit-ton.mp4");
  await expect.poll(async () => (await storedJobs(page)).map((j) => j.filename)).toEqual(["mit-ton.mp4"]);
});

test("a full beta (503 beta_full_today): said so with the time it goes again, and Try again stays, on the strip and on Projects @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  // (The server counts 24 hours, not the day: here it is this time tomorrow.)
  const until = new Date(Math.ceil((Date.now() + 86_400_000) / 60_000) * 60_000);
  const posts: string[] = [];
  await page.route(`${API}/jobs`, (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    posts.push(r.request().url());
    return r.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "beta_full_today", code: "beta_full_today", params: { resets_at: until.toISOString() } }),
    });
  });
  await chooseFile(page, { name: "morgen.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await startGo(page);
  const failed = page.getByTestId("start-upload-failed");
  const time = await page.evaluate(
    (ms) => new Intl.DateTimeFormat("en", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).format(ms),
    until.getTime(),
  );
  const text = `The beta is full right now. Please try again after ${time}.`;
  await expect(failed).toContainText(text, { timeout: 30_000 });
  // An answer, not a hiccup: asked once, not again and again.
  expect(posts).toHaveLength(1);
  await expect(failed.getByTestId("start-retry")).toBeVisible();
  await expect(failed.getByTestId("start-another")).toHaveCount(0);
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  const tile = jobCard(page, "morgen.mp4");
  await expect(tile.getByTestId("job-card-status")).toHaveText(text);
  await expect(tile.getByTestId("job-card-retry")).toBeVisible();
  await expect(tile.getByTestId("job-card-report")).toHaveCount(0);
});

test("a failed upload stays on Choose captions with its reason; Try again starts it @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  // The first POST /jobs: the server's disk is full right now.
  let refuse = true;
  await page.route(`${API}/jobs`, (r) => {
    if (r.request().method() !== "POST" || !refuse) return r.fallback();
    refuse = false;
    return r.fulfill({
      status: 507,
      contentType: "application/json",
      body: JSON.stringify({ detail: "server_storage_full", code: "server_storage_full", params: {} }),
    });
  });
  await chooseFile(page, { name: "voll.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await startGo(page);
  const failed = page.getByTestId("start-upload-failed");
  await expect(failed).toHaveAttribute("role", "alert", { timeout: 30_000 });
  await expect(failed.getByTestId("start-upload-status")).toHaveText("Upload stopped");
  await expect(failed).toContainText("This video is too large for our servers right now. Try again in a few minutes or shorten it.");
  await expect(page).toHaveURL(`${WEB}/app/new`);
  expect(posts).toEqual([]);
  // Nothing starts from the go button now: it rests (not "Starts after
  // the upload"); Try again is the way on.
  const go = page.getByTestId("start-go");
  await expect(go).toHaveAttribute("aria-disabled", "true");
  await expect(go).toHaveText("Let’s go");

  await failed.getByTestId("start-retry").click();
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "voll.mp4");
  expect(posts).toHaveLength(1);
  expect((await storedJobs(page)).filter((j) => j.filename === "voll.mp4")).toHaveLength(1);
});

test("a failure before Let’s go: the go button rests until Try again; Projects leads back to it, never to a start @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url() === `${API}/jobs`) posts.push(r.url());
  });
  // The upload API: too many uploads started in a short time (429).
  await page.route("**/uploads/**", (r) =>
    r.fulfill({
      status: 429,
      headers: { "Retry-After": "600" },
      contentType: "application/json",
      body: JSON.stringify({ detail: "too_many_uploads", code: "too_many_uploads", params: {} }),
    }),
  );
  await chooseFile(page, { name: "gestoppt.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-upload-failed")).toContainText("Too many uploads in a short time. Wait a few minutes.");
  // Let's go would start nothing: it rests, plainly unavailable (not the
  // tint of an action) and described by the alert; a tap starts nothing
  // and leads to the way on, Try again.
  const go = page.getByTestId("start-go");
  const retry = page.getByTestId("start-retry");
  await expect(go).toHaveAttribute("aria-disabled", "true");
  await expect(go).toHaveCSS("color", "rgb(139, 134, 154)");
  await expect(go).toHaveCSS("background-color", "rgb(19, 18, 23)");
  await expect(go).toHaveAccessibleDescription("Upload stopped Too many uploads in a short time. Wait a few minutes.");
  await go.click({ force: true });
  await expect(go).toHaveAttribute("data-state", "idle");
  await expect(go).toHaveText("Let’s go");
  await expect(retry).toBeFocused();
  // At the end of the page Try again is in view (on a phone in the strip
  // stuck at the top): a tap on the button focuses it, and the page stays
  // where it is (no jump under the finger).
  await page.getByTestId("start-more").click();
  // (Measured once the page holds still: the panel at its height — on a
  // desktop the column beside it sticks only then, and its buttons move
  // down — and, on a phone, its end brought up.)
  const clip = page.getByTestId("start-more-panel").locator(":scope > div");
  await expect.poll(() => clip.evaluate((el) => el.getBoundingClientRect().height >= el.scrollHeight - 1)).toBe(true);
  let lastY = -1;
  await expect
    .poll(
      async () => {
        const y = await page.evaluate(() => window.scrollY);
        const still = y === lastY;
        lastY = y;
        return still;
      },
      { intervals: [250] },
    )
    .toBe(true);
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await expect(retry).toBeInViewport();
  const scrolled = await page.evaluate(() => window.scrollY);
  const box = (await go.boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(retry).toBeFocused();
  expect(await page.evaluate(() => window.scrollY)).toBe(scrolled);
  // A short landscape phone, where nothing sticks: at the end of the page
  // the button is all there is in view, and the tap brings Try again up.
  const size = page.viewportSize()!;
  await page.setViewportSize({ width: 844, height: 390 });
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect(retry).not.toBeInViewport();
  await go.click({ force: true });
  await expect(retry).toBeFocused();
  await expect(retry).toBeInViewport();
  await page.setViewportSize(size);

  // Projects: the reason and the way back ("Continue"), no "Try again"
  // there (it would start the job without "Let's go").
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  const tile = jobCard(page, "gestoppt.mp4");
  await expect(tile).toHaveAttribute("data-state", "upload_failed");
  await expect(tile.getByTestId("job-card-status")).toHaveText("Too many uploads in a short time. Wait a few minutes.");
  await expect(tile.getByTestId("job-card-continue-start")).toBeVisible();
  await expect(tile.getByTestId("job-card-retry")).toHaveCount(0);
  await page.waitForTimeout(1500);
  expect(posts).toEqual([]);

  // Back on Choose captions, still stopped; Try again, then Let's go.
  await tile.getByTestId("job-card-continue-start").click();
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  await expect(page.getByTestId("start-upload-failed")).toBeVisible();
  await page.unroute("**/uploads/**");
  await page.getByTestId("start-retry").click();
  await expect(page.getByTestId("start-upload-failed")).toHaveCount(0);
  await expect(go).not.toHaveAttribute("aria-disabled", "true");
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "gestoppt.mp4");
  expect(posts).toHaveLength(1);
});

test("another tab of the browser shows the video waiting for Let’s go (its bytes wait too), and follows when it goes @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url() === `${API}/jobs`) posts.push(r.url());
  });
  await chooseFile(page, { name: "zweiter-tab.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  // Projects in a second tab: the video waits there too, as it does here.
  const other = await page.context().newPage();
  await other.goto("/app");
  const tile = jobCard(other, "zweiter-tab.mp4");
  await expect(tile.getByTestId("job-card-status")).toHaveText("Waiting for “Let’s go”");
  await expect(tile.getByTestId("job-card-meta")).toContainText("Uploading");
  await expect(other).toHaveURL(`${WEB}/app`);
  await expect(other.getByRole("heading", { level: 1 })).toHaveText("Projects");
  // Its way back and its Cancel are the first tab's.
  await expect(tile.getByTestId("job-card-continue-start")).toHaveCount(0);
  await expect(tile.getByTestId("job-card-cancel")).toHaveCount(0);
  await other.waitForTimeout(1000);
  expect(posts).toEqual([]);

  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await jobOf(page, "zweiter-tab.mp4");
  await expect(tile).not.toHaveAttribute("data-state", /^upload/, { timeout: 30_000 });
  await expect(tile.getByTestId("job-card-status")).not.toHaveText("Waiting for “Let’s go”");
  expect(posts).toHaveLength(1);
  await other.close();
});

test("Let’s go, then the upload stops: Try again on its Projects tile starts it with the choices, and remembers them @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  // The upload API answers once Let's go was pressed: too many uploads
  // (429), so the upload stops after "Let's go", before POST /jobs.
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/uploads/**", async (r) => {
    await held;
    await r
      .fulfill({
        status: 429,
        headers: { "Retry-After": "600" },
        contentType: "application/json",
        body: JSON.stringify({ detail: "too_many_uploads", code: "too_many_uploads", params: {} }),
      })
      .catch(() => {});
  });
  await chooseFile(page, { name: "kachel.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await page.getByTestId("start-style-neon").click();
  await startGo(page);
  await expect(page.getByTestId("start-go")).toHaveAttribute("data-state", "waiting");
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  const tile = jobCard(page, "kachel.mp4");
  release();
  await expect(tile).toHaveAttribute("data-state", "upload_failed", { timeout: 30_000 });
  // Past "Let's go": the tile's own Try again (not the way back).
  await expect(tile.getByTestId("job-card-continue-start")).toHaveCount(0);
  expect(await readStorage(page, PREFS)).toBeNull();
  await page.unroute("**/uploads/**");
  await tile.getByTestId("job-card-retry").click();
  await jobOf(page, "kachel.mp4");
  expect(posts).toHaveLength(1);
  expect(posts[0]).toMatchObject({ caption_style_hint: "neon", caption_style: { presetId: "neon", overrides: {} } });
  // Remembered as its POST /jobs went out (D4), as with the strip's Try again.
  await expect
    .poll(() => readStorage(page, PREFS))
    .toEqual({ target_aspect: "9:16", remove_fillers: true, spoken_language: "auto", caption_style_last: "neon" });
});

test("X after Let’s go while it uploads: nothing starts, nothing is remembered @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url() === `${API}/jobs`) posts.push(r.url());
  });
  const release = await holdUpload(page);
  await chooseFile(page, { name: "doch-nicht.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await page.getByTestId("start-style-neon").click();
  await startGo(page);
  await expect(page.getByTestId("start-go")).toHaveAttribute("data-state", "waiting");
  await page.getByTestId("start-cancel").click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  release();
  await page.waitForTimeout(3000);
  expect(posts).toEqual([]);
  expect(await storedJobs(page)).toEqual([]);
  // The last used are written when POST /jobs goes out: never here.
  expect(await readStorage(page, PREFS)).toBeNull();
});

test("once POST /jobs has read the choices (its bytes still going up) they are locked: the job and Last used get what the screen shows @editor-v2", async ({ page, stub, browserName }) => {
  test.skip(browserName !== "chromium", "upload throttling through the Chrome DevTools Protocol");
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "langsam.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style");
  // The stub has no R2: the bytes go with POST /jobs, from now on slowly
  // (100 KB/s, about 10 s for this clip).
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Network.enable");
  const throttle = (bytesPerSecond: number) =>
    cdp.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: 0,
      downloadThroughput: -1,
      uploadThroughput: bytesPerSecond,
    });
  await throttle(100 * 1024);
  await startGo(page);
  await expect(page.getByTestId("start-go")).toHaveAttribute("data-state", "waiting");
  const neon = page.getByTestId("start-style-neon");
  await expect(neon).toHaveAttribute("aria-disabled", "true");
  await neon.click({ force: true });
  await expect(page.getByTestId("start-style-power")).toHaveAttribute("aria-checked", "true");
  await expect(neon).toHaveAttribute("aria-checked", "false");
  // (All that while the bytes were still going up.)
  await expect(page.getByTestId("start-go")).toHaveAttribute("data-state", "waiting");
  await throttle(-1);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  const jobId = await jobOf(page, "langsam.mp4");
  expect((await stub.job(jobId))!.settings).toMatchObject({ caption_style: { presetId: "power", overrides: {} } });
  expect(await readStorage(page, PREFS)).toMatchObject({ caption_style_last: "power" });
});

test("Tab skips the folded options @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "tab.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  const more = page.getByTestId("start-more");
  await expect(more).toHaveAttribute("aria-expanded", "false");
  await more.focus();
  await page.keyboard.press("Tab");
  // Folded, the next stop is after the panel: the upload's X beside the
  // preview on a desktop, Let's go on a phone.
  const desktop = page.viewportSize()!.width >= 960;
  await expect(page.getByTestId(desktop ? "start-cancel" : "start-go")).toBeFocused();
  // Open, its first row comes next.
  await more.focus();
  await page.keyboard.press("Enter");
  await expect(more).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Tab");
  await expect(page.getByTestId("start-captions-only")).toBeFocused();
});

/**
 * Press `keys` one by one: each element that gets the focus is clear of the
 * stuck upload strip and of the go bar (their heights change with what they
 * show). Then Tab on to Let's go. The test ids (or ids, tags) passed.
 */
async function focusStaysClear(page: Page, keys: string[]): Promise<string[]> {
  const strip = page.getByTestId("start-upload");
  const bar = page.getByTestId("start-go").locator("..");
  const seen: string[] = [];
  const moves = [...keys, ...Array<string>(30).fill("Tab")];
  for (const key of moves) {
    await page.keyboard.press(key);
    const id = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      return el?.dataset.testid ?? el?.id ?? el?.tagName ?? "";
    });
    if (id === "start-go") break;
    seen.push(id);
    await expect
      .poll(
        async () => {
          const [el, top, bottom] = await Promise.all([
            page.evaluate(() => {
              const r = document.activeElement!.getBoundingClientRect();
              return { top: r.top, bottom: r.bottom };
            }),
            strip.boundingBox(),
            bar.boundingBox(),
          ]);
          return el.top >= top!.y + top!.height - 1 && el.bottom <= bottom!.y + 1;
        },
        { message: `${key} → ${id} is clear of the bars` },
      )
      .toBe(true);
  }
  return seen;
}

/** Into the styles from the heading: Tab, then the arrows down and up. */
const THROUGH_STYLES = ["Tab", "ArrowDown", "ArrowDown", "ArrowUp", "ArrowUp"];
/** To the last style ("No captions"), on through the open options to the
 *  language, then back and up the styles row by row to the first (two
 *  or three columns): the page scrolls both ways under the bars. */
const DOWN_AND_BACK = [
  "Tab",
  "End",
  ...Array<string>(5).fill("Tab"),
  ...Array<string>(5).fill("Shift+Tab"),
  ...Array<string>(6).fill("ArrowUp"),
];

/** "More options" open, and the page done scrolling its end into view. */
async function openOptions(page: Page) {
  await page.getByTestId("start-more").click();
  await expect(page.getByTestId("start-more")).toHaveAttribute("aria-expanded", "true");
  await expect
    .poll(async () => {
      const a = await page.evaluate(() => window.scrollY);
      await page.waitForTimeout(250);
      return a === (await page.evaluate(() => window.scrollY));
    })
    .toBe(true);
}

test("phones: Tab and the arrows never put the focus under the upload strip or the go bar @editor-v2", async ({ page, stub }, info) => {
  test.skip(info.project.name !== "pixel7", "the phone layout, one run");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "fokus.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await page.getByTestId("start-more").click();
  await expect(page.getByTestId("start-more")).toHaveAttribute("aria-expanded", "true");
  // Reduced motion: Let's go doesn't shrink when pressed, the switches'
  // knobs don't slide (opacity and colour only).
  expect(await page.getByTestId("start-go").evaluate((el) => getComputedStyle(el).transitionProperty)).not.toMatch(/transform|scale/);
  const knob = await page.getByTestId("start-captions-only").evaluate((el) => {
    const cs = getComputedStyle(el.querySelector('div[aria-hidden="true"] > div')!);
    return { property: cs.transitionProperty, duration: cs.transitionDuration };
  });
  expect(knob.property === "none" || knob.duration === "0s", JSON.stringify(knob)).toBe(true);
  // From the heading through every stop down to Let's go.
  await page.getByRole("heading", { level: 1, name: "Choose captions" }).focus();
  const seen = await focusStaysClear(page, THROUGH_STYLES);
  expect(seen).toEqual(
    expect.arrayContaining(["start-style-power", "start-more", "start-captions-only", "start-fillers", "start-format-9x16", "start-language"]),
  );
});

test("phones: a paused or stopped upload's taller strip and a two-line go button still keep the focus clear @editor-v2", async ({ page, stub }, info) => {
  test.skip(info.project.name !== "pixel7", "the phone layout, one run");
  const WALKED = ["start-style-power", "start-style-none", "start-more", "start-language"];
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await openWithStorage(page, "/app/new");
  const title = page.getByRole("heading", { level: 1, name: "Choose captions" });
  // Paused: the upload API can't be reached (a second line in the strip).
  await page.route("**/uploads/**", (r) => r.abort("internetdisconnected"));
  await chooseFile(page, { name: "pause.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-paused")).toBeVisible({ timeout: 45_000 });
  await openOptions(page);
  await title.focus();
  expect(await focusStaysClear(page, DOWN_AND_BACK)).toEqual(expect.arrayContaining(WALKED));
  await page.getByTestId("start-cancel").click();
  await page.unroute("**/uploads/**");

  // Stopped after Let's go: the strip holds the reason and Try again.
  await page.route(`${API}/jobs`, (r) =>
    r.request().method() !== "POST"
      ? r.fallback()
      : r.fulfill({
          status: 507,
          contentType: "application/json",
          body: JSON.stringify({ detail: "server_storage_full", code: "server_storage_full", params: {} }),
        }),
  );
  await chooseFile(page, { name: "gestoppt.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await startGo(page);
  await expect(page.getByTestId("start-upload-failed")).toBeVisible({ timeout: 30_000 });
  await openOptions(page);
  await title.focus();
  expect(await focusStaysClear(page, DOWN_AND_BACK)).toEqual(expect.arrayContaining(WALKED));
  await page.getByTestId("start-cancel").click();
  await page.unroute(`${API}/jobs`);

  // A narrow phone in German, waiting: "Startet nach dem Hochladen" on
  // two lines makes the go bar taller.
  await page.getByTestId("tabbar").locator('a[href="/app/settings"]').click();
  await page.getByTestId("language-switcher").selectOption("de");
  await page.getByTestId("tabbar").locator('a[href="/app/new"]').click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await page.setViewportSize({ width: 320, height: 568 });
  const release = await holdUpload(page);
  await chooseFile(page, { name: "schmal.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await startGo(page);
  await expect(page.getByTestId("start-go")).toHaveAttribute("data-state", "waiting");
  await openOptions(page);
  await page.getByRole("heading", { level: 1, name: "Untertitel wählen" }).focus();
  expect(await focusStaysClear(page, DOWN_AND_BACK)).toEqual(expect.arrayContaining(WALKED));
  await page.getByTestId("start-cancel").click();
  release();
});

test("iOS: Preparing video… between the chooser closing and the file arriving @editor-v2", async ({ page }) => {
  await openWithStorage(page, "/app/new");
  await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
  // The chooser closed (the page gets focus back), no file yet.
  await chooserCloses(page);
  await expect(page.getByTestId("start-preparing")).toHaveText("Preparing video…");
  await expect(page.getByTestId("start-preparing-slow")).toHaveCount(0);
  // Still nothing after ~4 s: iOS is still at it, the page says so.
  await expect(page.getByTestId("start-preparing-slow")).toHaveText("Still preparing the video. Please wait and keep this page open.");
  // Cancelled after all: nothing is coming.
  await page.getByTestId("upload-input").dispatchEvent("cancel");
  await expect(page.getByTestId("start-preparing")).toHaveCount(0);
  await expect(page.getByTestId("start-preparing-slow")).toHaveCount(0);
});

const IPHONE_UA =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1";

test.describe("on an iPhone", () => {
  test.use({ userAgent: IPHONE_UA });
  test("while a video is prepared, the page says iOS prepares long videos first @editor-v2", async ({ page, isMobile }) => {
    await openWithStorage(page, "/app/new");
    await expect(page.getByTestId("start-limits")).toBeVisible();
    // Not at rest: only with "Preparing video…".
    await expect(page.getByTestId("start-ios-hint")).toHaveCount(0);
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await chooserCloses(page);
    await expect(page.getByTestId("start-preparing")).toHaveText("Preparing video…");
    await expect(page.getByTestId("start-ios-hint")).toHaveText(
      "Long videos are prepared on your iPhone or iPad before they upload. For a 10-minute video this can take a minute or more.",
    );
    // The legal line and the card's foot stay above the tab bar
    // meanwhile: on this phone, in an iPhone 13's Safari and in a 4.7-inch
    // iPhone's (the frames take only the room the hint leaves).
    if (isMobile) {
      for (const [width, height] of [
        [412, 839],
        [390, 664],
        [375, 548],
      ]) {
        await page.setViewportSize({ width, height });
        await expect.poll(() => legalClear(page), { message: `${width} × ${height}` }).toBeGreaterThanOrEqual(0);
        await expect.poll(() => cardClear(page), { message: `card, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
      }
    }
  });

  test("its menu opens: nothing is prepared yet, and the button stays where it is @editor-v2", async ({ page }) => {
    await openWithStorage(page, "/app/new");
    const pill = page.getByTestId("upload-dropzone").getByText("Choose video", { exact: true });
    // (Where it stands once the screen has come in.)
    await pill.waitFor();
    await page.waitForTimeout(1000);
    const before = await pill.boundingBox();
    // The tap brings a focus of its own (or the menu before, as it fades
    // out: the owner's recording, Dec 2026).
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await page.waitForTimeout(400);
    await page.evaluate(() => window.dispatchEvent(new Event("blur")));
    await page.waitForTimeout(1200);
    await expect(page.getByTestId("start-preparing")).toHaveCount(0);
    expect(await pill.boundingBox()).toEqual(before);
    // Closed beside it: the cancel, then the focus.
    await page.getByTestId("upload-input").dispatchEvent("cancel");
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await page.waitForTimeout(1000);
    await expect(page.getByTestId("start-preparing")).toHaveCount(0);
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    expect(await pill.boundingBox()).toEqual(before);
  });

  test("the finger touches something without a box: Safari has nothing to draw black before its menu @editor-v2", async ({ page }) => {
    await openWithStorage(page, "/app/new");
    const touched = (at: { x: number; y: number }) =>
      page.evaluate(({ x, y }) => {
        const el = document.elementFromPoint(x, y)!;
        const { width, height } = el.getBoundingClientRect();
        return { tap: el.hasAttribute("data-chooser-tap"), link: el.closest("a")?.getAttribute("href") ?? null, width, height };
      }, at);
    const centre = async (of: ReturnType<Page["getByTestId"]>) => {
      const b = (await of.boundingBox())!;
      return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
    };
    const card = page.getByTestId("upload-dropzone");
    await expect(card.locator("[data-chooser-tap]")).toHaveCount(1);
    const nothing = { tap: true, link: null, width: 0, height: 0 };
    // On the button, on the frames, near the card's corner.
    expect(await touched(await centre(card.getByText("Choose video", { exact: true })))).toEqual(nothing);
    expect(await touched(await centre(page.getByTestId("start-examples")))).toEqual(nothing);
    const box = (await card.boundingBox())!;
    expect(await touched({ x: box.x + 20, y: box.y + 20 })).toEqual(nothing);
    // The card's links stay links.
    expect((await touched(await centre(page.getByTestId("upload-privacy")))).link).toBe("/privacy");
    // The input has no box either (newer WebKit opens the menu there).
    expect(await page.getByTestId("upload-input").boundingBox()).toBeNull();
    // The keyboard (and VoiceOver) still has the card's button. (A round
    // trip before the key: Playwright catches a chooser only once the
    // browser was told to, and a key alone can be faster than that.)
    await page.locator("#start-choose").focus();
    const chooser = page.waitForEvent("filechooser");
    await page.evaluate(() => 0);
    await page.keyboard.press("Enter");
    await chooser;
  });

  test("the screen stays on while the video uploads, though the tap was long ago @editor-v2", async ({ page, stub }) => {
    // Safari's rule: a wake lock only within a tap (5 s), and once one was
    // granted at any time. (navigator.userActivation doesn't tell here:
    // page.evaluate counts as a tap.)
    await page.addInitScript(() => {
      const locks: { released: boolean }[] = [];
      let authorized = false;
      let tapped = -Infinity;
      window.addEventListener("click", (e) => (tapped = e.isTrusted ? performance.now() : tapped), true);
      (window as unknown as { __awake: () => boolean }).__awake = () => locks.some((l) => !l.released);
      Object.defineProperty(navigator, "wakeLock", {
        value: {
          request: async () => {
            if (!authorized && performance.now() - tapped > 5000) throw new DOMException("Permission was denied", "NotAllowedError");
            authorized = true;
            const lock = { released: false, release: async () => void (lock.released = true) };
            locks.push(lock);
            return lock;
          },
        },
      });
    });
    const awake = () => page.evaluate(() => (window as unknown as { __awake: () => boolean }).__awake());
    await openWithStorage(page, "/app/new");
    expect(await awake()).toBe(false);
    const release = await holdUpload(page);
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    // iOS prepares the video: the tap is long over when it comes.
    await expect.poll(awake).toBe(true);
    await page.waitForTimeout(6000);
    await chooser.setFiles({ name: "IMG_0045.MOV", mimeType: "video/quicktime", buffer: await stub.media("grid.mp4") });
    await expect(screen(page)).toHaveAttribute("data-screen", "style");
    // The chooser's hold is long gone, the upload has it.
    await page.waitForTimeout(3500);
    expect(await awake()).toBe(true);
    // Given up: the phone may sleep again.
    await page.getByTestId("start-cancel").click();
    release();
    await expect.poll(awake, { timeout: 10_000 }).toBe(false);
  });

  // (Playwright's chooser ignores `accept`: what iOS does with it only
  // the owner's iPhone shows. Here: the attributes and the hint.)
  test("iOS gives up on a huge video: the hint, and Pick anyway without a format filter @editor-v2", async ({ page, stub, isMobile }) => {
    await page.clock.install();
    await openWithStorage(page, "/app/new");
    await expect(page.getByTestId("upload-input")).toHaveAttribute("accept", IOS_VIDEO_ACCEPT);
    // Closed again within seconds: the user did that, no hint.
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await page.clock.fastForward(3000);
    await page.getByTestId("upload-input").dispatchEvent("cancel");
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    // iOS worked on it for a while, then gave up (WebKit: a plain cancel;
    // no back signal comes with it, unlike the user closing the picker).
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await page.clock.fastForward(40_000);
    await page.getByTestId("upload-input").dispatchEvent("cancel");
    await page.clock.fastForward(2000);
    const hint = page.getByTestId("pick-missed");
    await expect(hint).toContainText("Your video didn't arrive.");
    await expect(hint).toContainText("4K at 60 fps");
    // The hint is a panel with a pick of its own: the legal line comes
    // before it (right under the caption), so it is in view with "Pick
    // anyway" also in a 4.7-inch iPhone's Safari, where the hint reaches
    // under the tab bar (the review found the line 43 px under it there).
    const card = page.getByTestId("upload-dropzone");
    expect(
      await card.evaluate((el) => {
        const terms = el.querySelector('[data-testid="upload-terms"]')!;
        const panel = el.querySelector('[data-testid="pick-missed"]')!;
        return Boolean(terms.compareDocumentPosition(panel) & Node.DOCUMENT_POSITION_FOLLOWING);
      }),
    ).toBe(true);
    if (isMobile) {
      for (const [width, height] of [
        [375, 548],
        [390, 664],
        [412, 839],
      ]) {
        await page.setViewportSize({ width, height });
        await expect.poll(() => legalClear(page), { message: `${width} × ${height}` }).toBeGreaterThanOrEqual(0);
        if (height === 548) await expect(hint.getByTestId("pick-anyway")).toBeInViewport();
      }
      // A tall phone keeps room for the frames.
      await expect(page.getByTestId("start-examples")).toBeVisible();
    }
    // "Pick anyway": the chooser without accept (it lists photos too).
    expect(await page.getByTestId("upload-input-any").getAttribute("accept")).toBeNull();
    let [chooser] = await Promise.all([page.waitForEvent("filechooser"), hint.getByTestId("pick-anyway").click()]);
    await chooser.setFiles({ name: "IMG_0043.HEIC", mimeType: "image/heic", buffer: Buffer.from("not a video") });
    await expect(hint.getByTestId("pick-missed-error")).toHaveText("That's not a video. Pick a video file.");
    [chooser] = await Promise.all([page.waitForEvent("filechooser"), hint.getByTestId("pick-anyway").click()]);
    await chooser.setFiles({ name: "IMG_0042.MOV", mimeType: "video/quicktime", buffer: await stub.media("grid.mp4") });
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    await startGo(page);
    await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  });

  test("the picker closed with a selection and iOS gave up seconds later: the hint, not a user's cancel @editor-v2", async ({ page }) => {
    await page.clock.install();
    await openWithStorage(page, "/app/new");
    // A user who browsed Photos for 20 s and closed it: the page comes
    // back with the cancel. Nothing to say.
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await page.clock.fastForward(20_000);
    await chooserCloses(page);
    await page.getByTestId("upload-input").dispatchEvent("cancel");
    await page.clock.fastForward(3000);
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    // Selected after 4 s (the sheet closes, the page is back), iOS gave
    // up 3 s later.
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await page.clock.fastForward(4000);
    await chooserCloses(page);
    await expect(page.getByTestId("start-preparing")).toBeVisible();
    await page.clock.fastForward(3000);
    await page.getByTestId("upload-input").dispatchEvent("cancel");
    await expect(page.getByTestId("pick-missed")).toContainText("Your video didn't arrive.");
    await expect(page.getByTestId("start-preparing")).toHaveCount(0);
  });

  test("the page is back but no file came: Preparing stays, 'Still nothing?' after 90 s, all gone when a slow export arrives @editor-v2", async ({ page, stub, isMobile }) => {
    await page.clock.install();
    await openWithStorage(page, "/app/new");
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await page.clock.fastForward(2000);
    await chooserCloses(page);
    await expect(page.getByTestId("start-preparing")).toBeVisible();
    // iOS may still be preparing a normal video (43 s for a 140 MB clip
    // in the owner's test): no "didn't arrive" here.
    await page.clock.fastForward(45_000);
    await expect(page.getByTestId("start-preparing")).toBeVisible();
    await expect(page.getByTestId("start-preparing-slow")).toBeVisible();
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    await expect(page.getByTestId("pick-stalled")).toHaveCount(0);
    // Still nothing after 90 s: a soft line with "Pick anyway" under it.
    await page.clock.fastForward(50_000);
    await expect(page.getByTestId("pick-stalled")).toContainText("Still nothing?");
    await expect(page.getByTestId("pick-stalled").getByTestId("pick-anyway")).toBeVisible();
    await expect(page.getByTestId("start-preparing")).toBeVisible();
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    // The card's tallest state before a pick: its legal line and foot stay
    // above the tab bar, also in a 4.7-inch iPhone's Safari (the review
    // found the line 48 px under it there).
    if (isMobile) {
      for (const [width, height] of [
        [390, 664],
        [375, 548],
      ]) {
        await page.setViewportSize({ width, height });
        await expect.poll(() => legalClear(page), { message: `${width} × ${height}` }).toBeGreaterThanOrEqual(0);
        await expect.poll(() => cardClear(page), { message: `card, ${width} × ${height}` }).toBeGreaterThanOrEqual(0);
      }
    }
    // The file arrives after all.
    await page
      .getByTestId("upload-input")
      .setInputFiles({ name: "IMG_0044.MOV", mimeType: "video/quicktime", buffer: await stub.media("grid.mp4") });
    await expect(page.getByTestId("pick-stalled")).toHaveCount(0);
    await startGo(page);
    await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  });

  test("Pick anyway: Preparing video… while iOS converts, the hint back on a cancel @editor-v2", async ({ page }) => {
    await page.clock.install();
    await openWithStorage(page, "/app/new");
    await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await page.clock.fastForward(40_000);
    await page.getByTestId("upload-input").dispatchEvent("cancel");
    await page.clock.fastForward(2000);
    const hint = page.getByTestId("pick-missed");
    await expect(hint).toBeVisible();
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), hint.getByTestId("pick-anyway").click()]);
    expect(await chooser.element().getAttribute("data-testid")).toBe("upload-input-any");
    // Selected: the picker closed, iOS converts (minutes). No "didn't
    // arrive" with an active "Pick anyway" meanwhile.
    await page.clock.fastForward(2000);
    await chooserCloses(page);
    await expect(page.getByTestId("start-preparing")).toBeVisible();
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    await page.clock.fastForward(5 * 60_000);
    await expect(page.getByTestId("start-preparing")).toBeVisible();
    await expect(page.getByTestId("pick-missed")).toHaveCount(0);
    await expect(page.getByTestId("pick-stalled")).toHaveCount(0);
    // iOS gave up on the conversion too: the hint is back.
    await page.getByTestId("upload-input-any").dispatchEvent("cancel");
    await expect(page.getByTestId("pick-missed")).toBeVisible();
    await expect(page.getByTestId("start-preparing")).toHaveCount(0);
  });

  test("an original over the upload cap isn't uploaded: Pick anyway sends the converted copy @editor-v2", async ({ page, stub, isMobile }) => {
    // A cap the stub's clip is over (GET /config), and a length limit
    // the caption shows: the page has this config before the pick (the
    // caption names no size since Dec 2026).
    await page.route(`${API}/config`, async (route) => {
      const r = await route.fetch();
      const body = (await r.json()) as { limits: { max_upload_bytes: number; max_seconds: number | null; light: { max_seconds: number } } };
      body.limits.max_upload_bytes = 1000;
      body.limits.max_seconds = body.limits.light.max_seconds = 120;
      await route.fulfill({ response: r, json: body });
    });
    await openWithStorage(page, "/app/new");
    await expect(page.getByTestId("start-limits")).toHaveText("up to 2 min");
    const posts = await watchJobPosts(page);
    let inits = 0;
    page.on("request", (r) => {
      if (/\/uploads\/(multipart\/init|presign)$/.test(r.url())) inits++;
    });
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
    await chooser.setFiles({ name: "IMG_0045.MOV", mimeType: "video/quicktime", buffer: await stub.media("grid.mp4") });
    const hint = page.getByTestId("pick-missed");
    await expect(hint).toHaveAttribute("data-reason", "too-big");
    await expect(hint).toContainText("over the 0 GB limit");
    await expect(hint.getByTestId("pick-anyway")).toBeVisible();
    // The legal line in view with it (before the panel), on the shortest
    // phone too.
    if (isMobile) {
      for (const [width, height] of [
        [390, 664],
        [375, 548],
      ]) {
        await page.setViewportSize({ width, height });
        await expect.poll(() => legalClear(page), { message: `${width} × ${height}` }).toBeGreaterThanOrEqual(0);
      }
    }
    await expect(page.getByTestId("start-upload")).toHaveCount(0);
    await expect(page).toHaveURL(`${WEB}/app/new`);
    expect(inits).toBe(0);
    expect(posts).toEqual([]);
    // "Pick anyway" opens the converting chooser.
    const [any] = await Promise.all([page.waitForEvent("filechooser"), hint.getByTestId("pick-anyway").click()]);
    expect(await any.element().getAttribute("data-testid")).toBe("upload-input-any");
  });

  test("one chooser: the caption says only the length limit; the card's chooser lists the original formats first, then every other format the upload takes (the Files app offers them) @editor-v2", async ({ page }) => {
    await openWithStorage(page, "/app/new");
    // No "Other formats" of its own (the owner, 2026-12: iOS's chooser
    // already offers the Files app): the caption is the limit, no tap.
    await expect(page.getByTestId("start-limits")).toBeVisible();
    await expect(page.getByTestId("start-caption").getByRole("button")).toHaveCount(0);
    await expect(page.getByTestId("start-other-formats")).toHaveCount(0);
    const accept = (await page.getByTestId("upload-input").getAttribute("accept"))!.split(",");
    // The owner's test C first (the photo library's MOV / HEVC come as
    // originals), no wildcard, the rest by extension only.
    expect(accept.slice(0, 7)).toEqual(["video/quicktime", "video/mp4", "video/hevc", ".mov", ".mp4", ".m4v", ".hevc"]);
    expect(accept.some((t) => t.includes("*"))).toBe(false);
    for (const ext of [".webm", ".mkv", ".avi", ".3gp", ".mts", ".mpg", ".wmv"]) expect(accept).toContain(ext);
    // A tap just under "Choose video", on the caption, is the card's.
    const pill = (await page.getByTestId("upload-dropzone").locator("[data-variant]").boundingBox())!;
    const card = page.getByTestId("upload-dropzone");
    const at = (await card.boundingBox())!;
    const [near] = await Promise.all([
      page.waitForEvent("filechooser"),
      card.click({ position: { x: pill.x + pill.width * 0.75 - at.x, y: pill.y + pill.height + 4 - at.y } }),
    ]);
    expect(await near.element().getAttribute("data-testid")).toBe("upload-input");
  });

  test("an interrupted upload picked with Pick anyway resumes with that chooser after a reload @editor-v2", async ({ page }) => {
    await openWithStorage(page, "/app/new");
    // Its resume record, as the reload left it.
    await seedResume(page, "IMG_0046.MOV", { source: "any" });
    // The page's own loads done first: Playwright's Linux WebKit sometimes
    // fails a reload that cuts off a burst of them ("WebKit encountered an
    // internal error"), and logs each fetch it cuts off as a page error.
    await page.waitForLoadState("networkidle");
    await page.reload();
    const card = page.getByTestId("start-resume");
    await expect(card).toContainText("IMG_0046.MOV");
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), card.getByTestId("start-resume-choose").click()]);
    expect(await chooser.element().getAttribute("data-testid")).toBe("upload-input-any");
  });
});

test("not on a desktop: video/*, and a late cancel shows no iOS hint @editor-v2", async ({ page, userAgent }) => {
  test.skip(/iPhone|iPad|iPod/.test(userAgent ?? ""), "an iPhone has its own formats and hint (on an iPhone, above)");
  await page.clock.install();
  await openWithStorage(page, "/app/new");
  await expect(page.getByTestId("upload-input")).toHaveAttribute("accept", "video/*");
  await expect(page.getByTestId("upload-input-any")).toHaveCount(0);
  await expect(page.getByTestId("start-other-formats")).toHaveCount(0);
  await Promise.all([page.waitForEvent("filechooser"), page.getByTestId("upload-dropzone").click()]);
  await page.clock.fastForward(40_000);
  await page.getByTestId("upload-input").dispatchEvent("cancel");
  await expect(page.getByTestId("start-limits")).toBeVisible();
  await expect(page.getByTestId("pick-missed")).toHaveCount(0);
});

test("no iOS hint on a desktop or Android browser @editor-v2", async ({ page }) => {
  await openWithStorage(page, "/app/new");
  await expect(page.getByTestId("start-limits")).toBeVisible();
  await expect(page.getByTestId("start-ios-hint")).toHaveCount(0);
});

test("the start screens fit a phone @editor-v2", async ({ page, stub, isMobile }) => {
  test.skip(!isMobile, "phone layout");
  await openWithStorage(page, "/app/new");
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1);
  // New video: a big button, above the fold.
  const box = (await page.getByTestId("upload-dropzone").boundingBox())!;
  expect(box.y + box.height).toBeLessThan(page.viewportSize()!.height);

  await chooseFile(page, { name: "passt.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  // Choose captions: the upload and Let's go in view without scrolling.
  await expect(page.getByTestId("start-upload")).toBeInViewport();
  await expect(page.getByTestId("start-go")).toBeInViewport();
  await page.getByTestId("start-more").click();
  for (const id of [
    "start-cancel",
    "start-style-none",
    "start-more",
    "start-captions-only",
    "start-fillers",
    "start-format-9x16",
    "start-format-16x9",
    "start-format-original",
    "start-language",
    "start-go",
  ]) {
    const b = (await page.getByTestId(id).boundingBox())!;
    expect(b.height, id).toBeGreaterThanOrEqual(44);
  }
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1);
  // A 320 px phone: nothing scrolls sideways on either screen, and in
  // every language each format's label fits its (stacked) button, in the
  // page's font and in a wide one (device fonts differ; DejaVu Sans is
  // also what CI's Chromium falls back to).
  await page.setViewportSize({ width: 320, height: 568 });
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1);
  const heading = page.locator("#start-captions-h");
  const tab = (href: string) => page.getByTestId("tabbar").locator(`a[href="${href}"]`);
  for (const lang of LANGS) {
    const before = await heading.textContent();
    // The language is in Settings; Upload brings the waiting video back.
    await tab("/app/settings").click();
    await page.getByTestId("language-switcher").selectOption(lang);
    // (Its messages load on demand: measured once they're in.)
    if (lang !== "en") await expect(page.locator(`html[data-i18n~="${lang}"]`)).toHaveCount(1);
    await tab("/app/new").click();
    await expect(screen(page)).toHaveAttribute("data-screen", "style");
    // (Shown in that language: every language names the screen its way.)
    if (lang !== "en") await expect(heading).not.toHaveText(before!);
    const clipped = await page.evaluate(() => {
      const buttons = [...document.querySelectorAll<HTMLElement>('[data-testid^="start-format-"]')];
      const over = (font: string) => {
        for (const b of buttons) b.style.fontFamily = font;
        return buttons
          .filter((b) => b.scrollWidth > b.clientWidth)
          .map((b) => `${b.dataset.testid} ${b.innerText.trim()} (${font || "page font"})`);
      };
      return [...over('"DejaVu Sans", Verdana, sans-serif'), ...over("")];
    });
    expect(clipped, `${lang}: format labels wider than their buttons`).toEqual([]);
  }
  await tab("/app/settings").click();
  await page.getByTestId("language-switcher").selectOption("en");
  await tab("/app/new").click();
  await page.getByTestId("start-cancel").click();
  await expect(page.getByTestId("upload-dropzone")).toBeVisible();
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1);
});

test("phones: while New video's own code loads, its skeleton stands where the card lands @editor-v2", async ({ page, isMobile }) => {
  test.skip(!isMobile, "a phone's top bar holds the screen's title");
  // (No entrance rise: the boxes are compared as they rest.)
  await page.emulateMedia({ reducedMotion: "reduce" });
  // The page's scripts held: its server HTML shows (the app shell, and the
  // skeleton of the screen, whose code is a chunk of its own).
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/_next/static/chunks/*.js", async (route) => {
    await held;
    await route.continue().catch(() => {});
  });
  // (A device that has read the filming tip; with it: upload-hints.spec.)
  await page.addInitScript((key) => localStorage.setItem(key, "1"), TIP_SEEN);
  await page.goto("/app/new", { waitUntil: "commit" });
  const skeleton = page.getByTestId("start-loading");
  await expect(skeleton).toBeVisible();
  const shown = await skeleton.evaluate((el) =>
    [...el.children]
      .filter((c) => getComputedStyle(c).display !== "none")
      .map((c) => {
        const r = c.getBoundingClientRect();
        return { top: r.top, bottom: r.bottom };
      }),
  );
  // Only the card's shape (a phone's title is in the top bar): with the
  // title's block in it too, it stood 48 px lower and ran under the bar.
  expect(shown).toHaveLength(1);
  const bar = (await page.getByTestId("tabbar").boundingBox())!;
  expect(shown[0].bottom).toBeLessThanOrEqual(bar.y);
  release();
  await expect(page.getByTestId("upload-dropzone")).toBeVisible();
  const card = (await page.getByTestId("upload-dropzone").boundingBox())!;
  expect(Math.abs(card.y - shown[0].top)).toBeLessThanOrEqual(1);
  expect(Math.abs(card.y + card.height - shown[0].bottom)).toBeLessThanOrEqual(1);
});

test("picking a file that is still uploading goes to its card, not a stuck 0 % @editor-v2", async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const posts = await watchJobPosts(page);
  const release = await holdUpload(page);
  // A file on disk: picked twice it is the same File (name, size and
  // lastModified); a buffer would get a new lastModified each time.
  const file = test.info().outputPath("laeuft.mp4");
  fs.writeFileSync(file, await stub.media("grid.mp4"));
  await chooseFile(page, file);
  await startGo(page);
  await expect(page.getByTestId("start-go")).toHaveAttribute("data-state", "waiting");
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  await expect(page.getByTestId("dashboard")).toBeVisible();
  // Back on New video (a fresh one: that video went) and the same file.
  await page.getByRole("link", { name: /^Upload( video)?$/ }).click();
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await chooseFile(page, file);
  await expect(page).toHaveURL(`${WEB}/app`);
  await expect(jobCard(page, "laeuft.mp4")).toHaveCount(1);
  release();
  await expect.poll(() => posts.length, { timeout: 30_000 }).toBe(1);
  await page.waitForTimeout(1000);
  expect(posts).toHaveLength(1);
});

test("without the v2 editor, /app/new keeps the v1 flow (workflow picker)", async ({ page }) => {
  test.skip(EDITOR_V2, "the v2 build shows the start screen to everyone");
  await openWithStorage(page, "/app/new");
  await expect(page.getByTestId("picker")).toBeVisible();
  // The terms of an upload above the cards (each opens the chooser): the
  // short sentence of the v2 card's legal line too (the age and the
  // rights are in the terms), a whole sentence here on its own (its full
  // stop: nothing follows it), its own privacy link at the page's foot.
  await expect(page.getByTestId("picker").getByTestId("upload-terms")).toHaveText("By uploading, you accept the Terms.");
  await expect(page.getByTestId("upload-terms-link")).toHaveAttribute("href", "/terms");
  await page.waitForTimeout(500);
  await expect(page.getByTestId("start-screen")).toHaveCount(0);
  // A browser that opted into the v2 editor gets the start screen.
  await page.goto("/app/new?editor=v2");
  await expect(page.getByTestId("start-screen")).toBeVisible();
  await expect(page.getByTestId("picker")).toHaveCount(0);
});

test("the editor says when speaker tracking failed (the video was centre-cropped)", async ({ page, stub }) => {
  test.skip(EDITOR_V2, "the note of the v1 editor; the v2 shell lists it with its warnings");
  const seeded = await stub.seed("review", { format_warning: "smartcam_failed" });
  await openWithStorage(page, `/app/edit/${seeded.id}`);
  await expect(page.getByTestId("apply-render")).toBeVisible({ timeout: 45_000 });
  const note = page.getByTestId("format-warning");
  await expect(note).toContainText("Speaker tracking didn't work for this video, so it was centre-cropped.");
  await note.getByRole("button", { name: "Close" }).click();
  await expect(note).toHaveCount(0);
});
