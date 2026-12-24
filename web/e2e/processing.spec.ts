/**
 * The Vorschau of a video being worked on (/app/p/<id> while the job is
 * analysed; owner, Dec 2026, replacing the stage checklist of UX12 /
 * PR2 plan D11): what its row on Projekte says, larger. Its frame,
 * blurred, the percent big on it (the server's progress, rounded down,
 * or the time's estimate while the server's stands still, whichever is
 * higher; never lower than the page showed before) and the time left under it:
 * from the video's length (the server knows it from the upload on),
 * counted from when the analysis began (its server says when; else from
 * when the page saw it leave the line), also while the percent stands
 * still. The estimate used up: "almost done" only at 85 % or more and
 * under twice the estimate, else "taking longer than usual". "You can
 * close this page", and no list of steps. Within 5 s of the review
 * status the video takes the frame's place; "“name” is ready" is said
 * once (a rename, an export that fails say nothing more); no editor
 * opens by itself. Waiting in line: no percent before the server reports
 * progress, its place in line on the frame, as on its row. A reload
 * during the analysis' cleanup shows no lower percent (the server's
 * progress never steps back within an attempt). A landscape original is 16:9
 * from the start. An export in progress is the Vorschau's finishing
 * state. No notify button (G9).
 */
import type { APIResponse, Page, Route } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import {
  chooseFile,
  createdJobId,
  horizontalOverflow,
  job as stored,
  jobCard,
  JOBS,
  LANG_KEY,
  openWithStorage,
  startGo,
} from "./support/app";
import { API, WEB } from "./support/env";
import { renderPosts, TOUR_DONE, vorschau } from "./support/vorschau";

// A test's last check can pass while the page's next poll is still in one
// of the route handlers here (a clock jump fires the polls at once); the
// page closing then disposes that answer under the handler ("Response has
// been disposed"), an error of the test's teardown, not of the page. Let
// running handlers finish before the page closes.
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

/** The server's answers about job `id` (GET /jobs/{id} and its status
 *  row) with `patch()` laid over them; `served()` counts the answers
 *  that had a patch. `ahead()`: how much later it is there than here (ms),
 *  as it tells the page (the page goes by its clock: lib/serverClock). */
async function serve(page: Page, id: string, patch: () => Record<string, unknown> | null, ahead = () => 0) {
  let served = 0;
  const dated = (res: APIResponse) => ({ ...res.headers(), date: new Date(Date.now() + ahead()).toUTCString() });
  await page.route(`${API}/jobs/${id}`, async (route: Route) => {
    const res = await route.fetch();
    const headers = dated(res);
    const over = patch();
    if (!over || res.status() !== 200) return route.fulfill({ response: res, headers });
    served++;
    return route.fulfill({ response: res, headers, body: JSON.stringify({ ...(await res.json()), ...over }) });
  });
  await page.route(`${API}/jobs/status*`, async (route: Route) => {
    const res = await route.fetch();
    const headers: Record<string, string> = dated(res);
    delete headers.etag;
    if (res.status() !== 200) return route.fulfill({ response: res, headers });
    const body = (await res.json()) as { jobs: Record<string, unknown>[] };
    const over = patch();
    for (const j of body.jobs) if (j.id === id && over) Object.assign(j, over);
    if (over && body.jobs.some((j) => j.id === id)) served++;
    return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
  });
  return { served: () => served };
}

/** Unix seconds `s` ago. */
const ago = (s: number) => Date.now() / 1000 - s;

/** The Vorschau tab (the sidebar's on a desktop, the tab bar's on a phone). */
async function openTab(page: Page, mobile: boolean) {
  await page.getByTestId(mobile ? "tabbar" : "sidebar").locator('a[href="/app/preview"]').click();
}

/** `inner` lies inside `outer` (boxes on screen). */
async function inside(inner: ReturnType<Page["getByTestId"]>, outer: ReturnType<Page["getByTestId"]>) {
  const [a, b] = [(await inner.boundingBox())!, (await outer.boundingBox())!];
  expect(a.width, "has a size").toBeGreaterThan(0);
  expect(a.x).toBeGreaterThanOrEqual(b.x - 0.5);
  expect(a.y).toBeGreaterThanOrEqual(b.y - 0.5);
  expect(a.x + a.width).toBeLessThanOrEqual(b.x + b.width + 0.5);
  expect(a.y + a.height).toBeLessThanOrEqual(b.y + b.height + 0.5);
}

test("its frame with the percent and the time left, never a lower percent, no steps; the video takes over in place when it is ready, said once", { tag: "@editor-v2" }, async ({ page, stub }) => {
  // (Its exports fail: a failed one says nothing of "ready" again.)
  const job = await stub.seed("review", { render: "fail", render_seconds: 1 });
  // The job as the page sees it: analysed (10 min of video, its analysis
  // begun 10 s ago) at `progress` until `review`.
  const state = { progress: 42, review: false };
  const started = ago(10);
  const server = await serve(page, job.id, () =>
    state.review
      ? null
      : {
          status: "processing",
          stage: "analyze.transcribe",
          message: "…",
          progress: state.progress,
          duration: 600,
          analysis_started_at: started,
        },
  );
  const urls: string[] = [];
  page.on("framenavigated", (f) => {
    if (f === page.mainFrame()) urls.push(f.url());
  });
  await openWithStorage(page, `/app/p/${job.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "processing");
  // The title row is there in every state: the name without its extension.
  await expect(page.getByTestId("preview-title")).toHaveText("test");
  await expect(page.getByTestId("project-back")).toHaveCount(0);
  const view = page.getByTestId("processing");
  await expect(view).toHaveAttribute("data-phase", "analyzing");
  // Its frame, where the video will play; the percent on it, the time
  // left under it (10 min of video ≈ 175 s of analysis, 10 s in).
  const frame = page.getByTestId("processing-frame");
  const pct = page.getByTestId("processing-pct");
  const eta = page.getByTestId("processing-eta");
  await expect(pct).toHaveText("42%");
  await expect(eta).toHaveText("About 3 min left");
  await expect(eta).toHaveAttribute("data-kind", "minutes");
  await inside(pct, frame);
  await inside(eta, frame);
  // The percent stands above the time left, the one big thing on it.
  expect((await pct.boundingBox())!.y).toBeLessThan((await eta.boundingBox())!.y);
  expect(await pct.evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThan(
    2 * (await eta.evaluate((el) => parseFloat(getComputedStyle(el).fontSize))),
  );
  // The page can go; Cleo works on the server.
  await expect(page.getByTestId("processing-close")).toHaveText("You can close this page. Your video will be waiting in Projects.");
  // No list of steps, no stage names, nothing that reads out every change.
  await expect(page.getByTestId("processing-steps")).toHaveCount(0);
  await expect(vorschau(page).getByRole("list")).toHaveCount(0);
  for (const step of ["Listening", "Cutting pauses and ums", "Writing captions", "Getting your video ready"]) {
    await expect(vorschau(page).getByText(step, { exact: true }), step).toHaveCount(0);
  }
  await expect(view.locator("[aria-live], [role=status], [role=progressbar], [role=alert]")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /notify/i })).toHaveCount(0);
  const announce = page.getByTestId("preview-announce");
  await expect(announce).toHaveAttribute("role", "status");
  await expect(announce).toHaveText("");

  // The server reports less (its next pass counts from its own start, or
  // a retry starts over): the number stays; more: it goes on.
  state.progress = 30;
  const before = server.served();
  await expect.poll(server.served, { timeout: 10_000 }).toBeGreaterThan(before + 1);
  await expect(pct).toHaveText("42%");
  state.progress = 0;
  const later = server.served();
  await expect.poll(server.served, { timeout: 10_000 }).toBeGreaterThan(later + 1);
  await expect(pct).toHaveText("42%");
  state.progress = 87.9;
  await expect(pct).toHaveText("87%", { timeout: 10_000 });

  // Analysis done: within 5 s the video takes the frame's place; the
  // page stays (the editor opens through Fine-tune only).
  state.review = true;
  const t0 = Date.now();
  await expect(vorschau(page)).toHaveAttribute("data-state", "ready", { timeout: 5_000 });
  expect(Date.now() - t0).toBeLessThanOrEqual(5_000);
  await expect(page.getByTestId("processing")).toHaveCount(0);
  await expect(page.getByTestId("preview-video")).toBeVisible();
  // Said once, as on its row: the page changed around the title.
  await expect(announce).toHaveText("“test” is ready");
  await expect(page.getByTestId("preview-finish")).toHaveText("Export");
  await expect(page.getByTestId("preview-refine")).toHaveText("Fine-tune");
  await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`);
  expect(urls.filter((u) => u.includes("/app/edit/"))).toEqual([]);
  await expect(page.getByTestId("editor-v2")).toHaveCount(0);

  // An event, not a state: a rename doesn't say it again (nor with the
  // new name) ...
  await page.getByTestId("job-card-menu").click();
  await page.getByTestId("job-card-rename").click();
  await page.getByTestId("rename-input").fill("Neu");
  await page.getByTestId("rename-save").click();
  await expect(page.getByTestId("preview-title")).toHaveText("Neu");
  await expect(announce).toHaveText("“test” is ready");
  // ... the next change of state clears it, and an export that fails
  // (back in review, with its own alert) doesn't bring it back.
  await page.getByTestId("preview-finish").click();
  await expect(vorschau(page)).toHaveAttribute("data-state", "finishing");
  await expect(announce).toHaveText("");
  await expect(page.getByTestId("preview-failed")).toBeVisible({ timeout: 45_000 });
  await expect(vorschau(page)).toHaveAttribute("data-state", "ready");
  await expect(announce).toHaveText("");
});

test("the analysis fails while the page is open: said once, as on its row", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const job = await stub.seed("analyzing");
  const state = { failed: false };
  await serve(page, job.id, () =>
    state.failed ? { status: "error", stage: null, progress: 0, error_code: "no_speech", error_params: {}, refunded: true } : null,
  );
  await openWithStorage(page, `/app/p/${job.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "processing");
  const announce = page.getByTestId("preview-announce");
  await expect(announce).toHaveText("");
  state.failed = true;
  await expect(vorschau(page)).toHaveAttribute("data-state", "failed", { timeout: 15_000 });
  await expect(announce).toHaveText("“day_in_berlin_vlog” failed");
  await expect(page.getByTestId("preview-reason")).toBeVisible();
});

test("the time left from the analysis' start; the estimate used up: 'almost done' only near the end, else 'taking longer than usual'", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const job = await stub.seed("analyzing");
  // Uploaded 20 minutes ago (it waited in line), its analysis begun 10 s ago.
  const server = { started: ago(10), progress: 62 };
  await serve(page, job.id, () => ({
    duration: 600,
    created_at: ago(1200),
    analysis_started_at: server.started,
    progress: server.progress,
  }));
  await openWithStorage(page, `/app/p/${job.id}`);
  // 10 min of video ≈ 175 s of analysis; 10 s in: "About 3 min left".
  const eta = page.getByTestId("processing-eta");
  await expect(eta).toHaveAttribute("data-kind", "minutes");
  await expect(eta).toHaveText("About 3 min left");
  // At 90 % (past the transcript: the rest takes seconds) never minutes,
  // though the estimate has more than 2 left (a live run said "95 %,
  // 3 min left" and was ready 17 s later).
  server.progress = 90;
  await page.reload();
  await expect(page.getByTestId("processing-pct")).toHaveText("90%");
  await expect(eta).toHaveText("Less than a minute left");
  await expect(eta).toHaveAttribute("data-kind", "underMinute");
  server.progress = 62;
  // 200 s in, the estimate used up at 62 %: longer than usual, at once
  // (the server's percent says so: the one shown is the time's, ahead of it).
  server.started = ago(200);
  await page.reload();
  await expect(eta).toHaveText("Taking longer than usual. It's still working.");
  await expect(eta).toHaveAttribute("data-kind", "slow");
  await expect(page.getByTestId("processing-pct")).toHaveText(/^7\d%$/);
  // At 90 %: almost done ...
  server.progress = 90;
  await page.reload();
  await expect(eta).toHaveText("Almost done");
  await expect(page.getByTestId("processing-pct")).toHaveText("90%");
  // ... but not past twice the estimate (350 s).
  server.started = ago(400);
  await page.reload();
  await expect(eta).toHaveText("Taking longer than usual. It's still working.");
});

test("the time left counts down and the percent goes on while the server's percent stands still: on the row and in the Vorschau", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  const busy = await stub.seed("review");
  // The page's clock (its timers too) is the test's: time passes in jumps,
  // at the server as well.
  await page.clock.install();
  let passed = 0;
  const later = (ms: number) => {
    passed += ms;
    return page.clock.fastForward(ms);
  };
  // Analysed at 42 % all along: 10 min of video (≈ 175 s), begun 10 s ago.
  const started = ago(10);
  await serve(page, busy.id, () => ({
    status: "processing",
    stage: "analyze.transcribe",
    message: "…",
    progress: 42,
    duration: 600,
    analysis_started_at: started,
  }), () => passed);
  await openWithStorage(page, "/app", { [LANG_KEY]: "de", [JOBS]: [stored(busy.id, "Uhr.mp4", 5_000)] });
  const row = jobCard(page, "Uhr");
  const meta = row.getByTestId("job-card-meta");
  await expect(meta).toHaveText(/^42\s%, Noch etwa 3 Min\.$/);
  // A minute later, the server's percent the same: a minute less, and the
  // percent the time says (about 70 s of 175: 44 %) ahead of the server's.
  await later(60_000);
  await expect(meta).toHaveText(/^4[3-9]\s%, Noch etwa 2 Min\.$/);
  await expect(row.getByTestId("job-card-pct")).toHaveText(/^4[3-9]\s%$/);
  // Its Vorschau goes on from there, and counts on.
  await openTab(page, Boolean(info.project.use.isMobile));
  await expect(page).toHaveURL(`${WEB}/app/p/${busy.id}`);
  const eta = page.getByTestId("processing-eta");
  await expect(eta).toHaveText("Noch etwa 2 Min.");
  await later(60_000);
  await expect(eta).toHaveText("Weniger als eine Minute");
  // (About 130 s of 175: 63 %.)
  await expect(page.getByTestId("processing-pct")).toHaveText(/^6\d\s%$/);
});

test("a 4K60 video picked on this device: the time left by its picture, on the row and in the Vorschau", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  const busy = await stub.seed("review");
  // 5 min of 4K60 from an iPhone, its picture read at the pick (this
  // device's list keeps it), its analysis begun 30 s ago: about 659 s of
  // analysis, 11 min left — where 5 min of 1080p (100 s) says 2.
  const started = ago(30);
  await serve(page, busy.id, () => ({
    status: "processing",
    stage: "analyze.transcribe",
    message: "…",
    progress: 3,
    duration: 300,
    analysis_started_at: started,
  }));
  const picture = { width: 2160, height: 3840, fps: 59.94 };
  await openWithStorage(page, "/app", { [LANG_KEY]: "de", [JOBS]: [stored(busy.id, "Berge.mov", 5_000, { picture })] });
  const row = jobCard(page, "Berge");
  await expect(row).toHaveAttribute("data-state", "processing");
  await expect(row.getByTestId("job-card-meta")).toHaveText(/^\d+\s%, Noch etwa 11 Min\.$/);
  // Its Vorschau says the same.
  await openTab(page, Boolean(info.project.use.isMobile));
  await expect(page).toHaveURL(`${WEB}/app/p/${busy.id}`);
  await expect(page.getByTestId("processing-eta")).toHaveText("Noch etwa 11 Min.");
});

test("the real flow: the length the server measured gives the time left, on the row and in the Vorschau; a reload during the cleanup shows no lower percent", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  // Nothing laid over the server's answers: the stub's POST /jobs and
  // analysis are the backend's own (the grid clip: 30 s, ≈ 33 s of
  // analysis: less than a minute from its start). The stub's analysis
  // runs as the real one: its passes end at 90, then its cleanup reports
  // 85 (60 s here: the cleanup at about 46–53 s, then 95 until 60 s).
  test.slow();
  const name = "zeitansage.mp4";
  await stub.config({ by_filename: { [name]: { analysis_seconds: 60 } } });
  await openWithStorage(page, "/app/new", { [LANG_KEY]: "de", ...TOUR_DONE });
  await chooseFile(page, { name, mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 60_000 });
  const row = jobCard(page, "zeitansage");
  await expect(row).toHaveAttribute("data-state", "processing", { timeout: 60_000 });
  const line = /^(Weniger als eine Minute|Noch etwa \d+ Min\.)$/;
  // (The percent first, for screen readers; after a wait for a free slot,
  // when other videos have them.)
  await expect(row.getByTestId("job-card-meta")).toHaveText(/^(\d+\s%, )?(Weniger als eine Minute|Noch etwa \d+ Min\.)$/, {
    timeout: 45_000,
  });
  // The server's own: the upload's length, when the analysis began.
  const id = (await createdJobId(page, name))!;
  const server = (await stub.job(id))!;
  expect(server.duration).toBeCloseTo(30, 0);
  expect(server.analysis_started_at).toBeGreaterThan(0);
  // Its Vorschau says the same.
  await openTab(page, Boolean(info.project.use.isMobile));
  await expect(page).toHaveURL(`${WEB}/app/p/${id}`);
  await expect(page.getByTestId("processing-eta")).toHaveText(line);

  // The cleanup: the server says 90, not its 85 (the percent never steps
  // back within an attempt) ...
  await expect.poll(async () => (await stub.job(id))?.stage, { timeout: 90_000, intervals: [250] }).toBe("analyze.cleanup");
  expect((await stub.job(id))!.progress).toBeGreaterThanOrEqual(90);
  // ... so a reload (an iPhone's tab coming back, the Vorschau opened
  // fresh by a link) shows no less than this page did, nor does
  // Projekte loaded anew.
  await page.reload();
  await expect(page.getByTestId("processing-pct")).toHaveText(/^9\d\s%$/, { timeout: 15_000 });
  await page.goto("/app");
  await expect(row.getByTestId("job-card-pct")).toHaveText(/^9\d\s%$/, { timeout: 15_000 });
});

test("a landscape original: 16:9 from the start (this device's frame of it), still 16:9 when it is ready", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  const name = "quer.webm";
  await stub.config({ by_filename: { [name]: { analysis_seconds: 20 } } });
  await openWithStorage(page, "/app/new", { [LANG_KEY]: "de", ...TOUR_DONE });
  await chooseFile(page, { name, mimeType: "video/webm", buffer: await stub.media("landscape.webm") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await page.getByTestId("start-more").click();
  await page.getByTestId("start-format-original").click();
  await expect(page.getByTestId("start-format-original")).toHaveAttribute("aria-checked", "true");
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 60_000 });
  await expect(jobCard(page, "quer")).toHaveAttribute("data-state", "processing", { timeout: 60_000 });
  await openTab(page, Boolean(info.project.use.isMobile));
  await expect(vorschau(page)).toHaveAttribute("data-state", "processing");
  await expect(page.getByTestId("processing")).toHaveAttribute("data-shape", "wide");
  const box = (await page.getByTestId("processing-frame").boundingBox())!;
  expect(box.width).toBeGreaterThan(box.height);
  // Ready: the video in the same 16:9 frame, no jump to it.
  await expect(vorschau(page)).toHaveAttribute("data-state", "ready", { timeout: 60_000 });
  await expect(page.getByTestId("preview-video")).toBeVisible();
  const after = (await page.getByTestId("preview-frame").boundingBox())!;
  expect(after.width).toBeGreaterThan(after.height);
});

test("“Captions only” and “No captions”: the same frame, percent and line, no steps to skip", { tag: "@editor-v2" }, async ({ page, stub }) => {
  // The server's flags (no_cuts, captions_off) from the choices it was
  // started with. (The checklist of before left out the steps such a
  // video skips; there are no steps now, the same view for every video.)
  const job = await stub.seed("analyzing", { settings: { style: "none", caption_style: { presetId: "none", overrides: {} } } });
  await openWithStorage(page, `/app/p/${job.id}`);
  await expect(page.getByTestId("processing")).toBeVisible();
  await expect(page.getByTestId("processing-pct")).toHaveText("62%");
  // The seed knows no length (a job from before it): no estimate, it says
  // it is being worked on.
  await expect(page.getByTestId("processing-eta")).toHaveText("Processing");
  await expect(page.getByTestId("processing-eta")).toHaveAttribute("data-kind", "none");
  await expect(vorschau(page).getByRole("list")).toHaveCount(0);
  await expect(vorschau(page).getByText(/Cutting pauses|Writing captions/)).toHaveCount(0);
});

test("waiting in line: its place in line on its row and in its Vorschau alike, no percent before the server reports one; the time left from when it left the line", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  const job = await stub.seed("queued");
  const state = { queued: true };
  // A length, and a server that doesn't say when the analysis began: the
  // time left counts from when the page saw it leave the line.
  await serve(page, job.id, () =>
    state.queued
      ? { duration: 600, created_at: ago(600) }
      : { duration: 600, created_at: ago(600), stage: "analyze.normalize", message: "…", queue_position: null, progress: 3 },
  );
  await openWithStorage(page, "/app", { [LANG_KEY]: "de", [JOBS]: [stored(job.id, "Warteschlange.mp4", 60_000)] });
  // Its row: the place in line where the time left will be (nothing runs
  // yet: no percent, no time, a dot that doesn't pulse); the page can go.
  const row = jobCard(page, "Warteschlange");
  await expect(row).toHaveAttribute("data-state", "processing");
  const rowLine = row.getByTestId("job-card-meta");
  await expect(rowLine).toHaveText("In der Warteschlange (#3)");
  await expect(row.locator("[data-dot]")).toHaveAttribute("data-dot", "wait");
  await expect(row.getByTestId("job-card-pct")).toHaveCount(0);
  await expect(row.getByTestId("job-card-status")).toHaveText("Du kannst die Seite schließen.");
  const rowSaid = await rowLine.textContent();
  // Its Vorschau (the tab) says the same, on the frame.
  const mobile = Boolean(info.project.use.isMobile);
  await openTab(page, mobile);
  await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "processing");
  await expect(page.getByTestId("processing-eta")).toHaveText(rowSaid!);
  await expect(page.getByTestId("processing-pct")).toHaveCount(0);
  // Where the time left will be: its place in line (once, not twice).
  const line = page.getByTestId("processing-eta");
  await expect(line).toHaveText("In der Warteschlange (#3)");
  await expect(line).toHaveAttribute("data-kind", "queued");
  await expect(page.getByTestId("processing-queued")).toHaveCount(0);
  await expect(vorschau(page).getByText("In der Warteschlange (#3)")).toHaveCount(1);
  await expect(page.getByTestId("processing-close")).toHaveText("Du kannst die Seite schließen. Dein Video wartet in den Projekten.");
  // Its turn: the first percent (from 3 %, as the time goes on), the time
  // left (10 min of video ≈ 175 s, from now: not from the upload 10
  // minutes ago).
  state.queued = false;
  await expect(page.getByTestId("processing-pct")).toHaveText(/^[3-9]\s%$/, { timeout: 10_000 });
  await expect(line).toHaveText("Noch etwa 3 Min.");
  await expect(line).toHaveAttribute("data-kind", "minutes");
  // Back on Projekte its row says the same again: the percent, the time
  // left (from the same moment), the dot that pulses.
  await page.goBack();
  await expect(rowLine).toHaveText(/^([3-9]|1\d)\s%, Noch etwa [23] Min\.$/);
  await expect(row.locator("[data-dot]")).toHaveAttribute("data-dot", "busy");
});

test("phones: the percent and the time left sit on the frame, on Projekte and in the Vorschau, nothing sideways", { tag: ["@editor-v2", "@safari"] }, async ({ page, stub }, info) => {
  const busy = await stub.seed("analyzing");
  // 20 min of video (≈ 325 s of analysis), begun a minute ago: about 5 min left.
  const started = ago(60);
  await serve(page, busy.id, () => ({ duration: 1200, analysis_started_at: started }));
  await openWithStorage(page, "/app", { [LANG_KEY]: "de", [JOBS]: [stored(busy.id, "Morgenroutine.mp4", 60_000)] });
  const row = page.getByTestId("job-card").filter({ hasText: "Morgenroutine" });
  await expect(row).toHaveAttribute("data-state", "processing");
  const pct = row.getByTestId("job-card-pct");
  await expect(pct).toHaveText(/^62\s%$/);
  // On the frame (no picture of its own here), centred.
  const frame = row.getByTestId("job-card-nothumb");
  await inside(pct, frame);
  const [p, f] = [(await pct.boundingBox())!, (await frame.boundingBox())!];
  const text = await pct.evaluate((el) => {
    const r = document.createRange();
    r.selectNodeContents(el);
    const b = r.getBoundingClientRect();
    return { x: b.x + b.width / 2, y: b.y + b.height / 2, w: b.width };
  });
  expect(Math.abs(text.x - (f.x + f.width / 2))).toBeLessThanOrEqual(1.5);
  expect(Math.abs(text.y - (f.y + f.height / 2))).toBeLessThanOrEqual(1.5);
  expect(text.w).toBeLessThan(p.width);
  // The status line: the time left after the busy dot; the percent for screen readers.
  await expect(row.getByTestId("job-card-meta")).toHaveText(/^62\s%, Noch etwa [45] Min\.$/);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1);

  // The Vorschau tab opens it: the same, larger.
  const mobile = Boolean(info.project.use.isMobile);
  await openTab(page, mobile);
  await expect(page).toHaveURL(`${WEB}/app/p/${busy.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "processing");
  const big = page.getByTestId("processing-frame");
  const box = (await big.boundingBox())!;
  // (WebKit once laid the Vorschau's frame out 0 px wide.)
  expect(box.width).toBeGreaterThan(150);
  expect(box.height).toBeGreaterThan(box.width);
  await inside(page.getByTestId("processing-pct"), big);
  await inside(page.getByTestId("processing-eta"), big);
  await expect(page.getByTestId("processing-pct")).toHaveText(/^62\s%$/);
  await expect(page.getByTestId("processing-eta")).toHaveText(/^Noch etwa [45] Min\.$/);
  // The title and the note under the frame on a phone, beside it on a
  // desktop (with the ⋯ on the title's line: no length yet).
  const title = (await page.getByTestId("preview-title").boundingBox())!;
  if (mobile) expect(title.y).toBeGreaterThanOrEqual(box.y + box.height);
  else {
    expect(title.x).toBeGreaterThanOrEqual(box.x + box.width);
    const menu = (await page.getByTestId("job-card-menu").boundingBox())!;
    expect(menu.y).toBeLessThan(title.y + title.height / 2);
    expect(menu.x).toBeGreaterThan(title.x + title.width - 1);
  }
  await expect(page.getByTestId("processing-close")).toBeVisible();
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1);
});

test("an export in progress is the finishing state: Exporting…, the page can close, its place in line", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const job = await stub.seed("rendering");
  // Later on, the export of a video exported before waits for a render slot.
  let queued = false;
  await page.route(`**/jobs/${job.id}`, async (route) => {
    const res = await route.fetch();
    if (!queued) return route.fulfill({ response: res });
    const body = { ...(await res.json()), stage: "queued", message: "queued", queue_position: 2, has_output: true };
    return route.fulfill({ response: res, body: JSON.stringify(body) });
  });
  const renders = renderPosts(page, job.id);
  await openWithStorage(page, `/app/p/${job.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "finishing");
  const finish = page.getByTestId("preview-finish");
  await expect(finish).toHaveText("Exporting…");
  // How far it is: the server's 58 % or more, and the time left.
  const pct = page.getByTestId("export-pct");
  await expect(pct).toHaveText(/^\d+\s?%$/);
  expect(parseInt((await pct.textContent())!.replace(/\D/g, ""), 10)).toBeGreaterThanOrEqual(58);
  await expect(page.getByTestId("export-eta")).toHaveText(/left|Almost done/);
  await expect(finish).toHaveAttribute("data-state", "working");
  await expect(finish).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByTestId("preview-note")).toHaveText("You can close this page. Your video will be waiting in Projects.");
  await expect(page.getByTestId("preview-refine")).toHaveCount(0);
  await expect(page.getByTestId("processing")).toHaveCount(0);
  // Pressed again: nothing (it is exporting already).
  await finish.click({ force: true });
  queued = true;
  await expect(page.getByTestId("preview-queue")).toHaveText("Waiting for a free slot (number 2 in line)", { timeout: 10_000 });
  // In line: nothing runs, so no percent and no time left.
  await expect(page.getByTestId("export-pct")).toHaveCount(0);
  await expect(page.getByTestId("export-eta")).toHaveCount(0);
  await expect(vorschau(page)).toHaveAttribute("data-state", "finishing");
  expect(renders).toEqual([]);
});
