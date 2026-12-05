/**
 * The Vorschau of a video being worked on (/app/p/<id> while the job is
 * analysed; owner, Dec 2026, replacing the stage checklist of UX12 /
 * PR2 plan D11): what its row on Projekte says, larger. Its frame,
 * blurred, the percent big on it (the server's progress, rounded down,
 * never lower than the page showed before) and the time left under it
 * ("taking longer than usual" past 3× the estimate), "you can close this
 * page", and no list of steps. Within 5 s of the review status the video
 * takes the frame's place; no editor opens by itself. Waiting in line: no
 * percent before the server reports progress, its place in line under
 * the title. An export in progress is the Vorschau's finishing state. No
 * notify button (G9).
 */
import type { Page, Route } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { horizontalOverflow, job as stored, JOBS, LANG_KEY, openWithStorage } from "./support/app";
import { API, WEB } from "./support/env";
import { renderPosts, vorschau } from "./support/vorschau";

/** The server's answers about job `id` (GET /jobs/{id} and its status
 *  row) with `patch()` laid over them; `served()` counts the answers
 *  that had a patch. */
async function serve(page: Page, id: string, patch: () => Record<string, unknown> | null) {
  let served = 0;
  await page.route(`${API}/jobs/${id}`, async (route: Route) => {
    const res = await route.fetch();
    const over = patch();
    if (!over || res.status() !== 200) return route.fulfill({ response: res });
    served++;
    return route.fulfill({ response: res, body: JSON.stringify({ ...(await res.json()), ...over }) });
  });
  await page.route(`${API}/jobs/status*`, async (route: Route) => {
    const res = await route.fetch();
    const headers = { ...res.headers() };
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

/** `inner` lies inside `outer` (boxes on screen). */
async function inside(inner: ReturnType<Page["getByTestId"]>, outer: ReturnType<Page["getByTestId"]>) {
  const [a, b] = [(await inner.boundingBox())!, (await outer.boundingBox())!];
  expect(a.width, "has a size").toBeGreaterThan(0);
  expect(a.x).toBeGreaterThanOrEqual(b.x - 0.5);
  expect(a.y).toBeGreaterThanOrEqual(b.y - 0.5);
  expect(a.x + a.width).toBeLessThanOrEqual(b.x + b.width + 0.5);
  expect(a.y + a.height).toBeLessThanOrEqual(b.y + b.height + 0.5);
}

test("its frame with the percent and the time left, never a lower percent, no steps; the video takes over in place when it is ready", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const job = await stub.seed("review");
  // The job as the page sees it: analysed (2½ min of video, started 10 s
  // ago) at `progress` until `review`.
  const state = { progress: 42, review: false };
  const created = ago(10);
  const server = await serve(page, job.id, () =>
    state.review
      ? null
      : { status: "processing", stage: "analyze.transcribe", message: "…", progress: state.progress, duration: 150, created_at: created },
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
  // left under it (2½ min of video ≈ 180 s of analysis, 10 s in).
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
  const announced = page.getByRole("status").filter({ hasText: "“test” is ready" });
  await expect(announced).toHaveCount(0);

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
  await expect(announced).toHaveCount(1);
  await expect(page.getByTestId("preview-finish")).toHaveText("Export");
  await expect(page.getByTestId("preview-refine")).toHaveText("Fine-tune");
  await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`);
  expect(urls.filter((u) => u.includes("/app/edit/"))).toEqual([]);
  await expect(page.getByTestId("editor-v2")).toHaveCount(0);
});

test("time left, and 'taking longer than usual' past 3× the estimate", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const job = await stub.seed("analyzing");
  let created = ago(10);
  await serve(page, job.id, () => ({ duration: 150, created_at: created }));
  await openWithStorage(page, `/app/p/${job.id}`);
  // 2½ min of video ≈ 180 s of analysis; 10 s in: "About 3 min left".
  const eta = page.getByTestId("processing-eta");
  await expect(eta).toHaveAttribute("data-kind", "minutes");
  await expect(eta).toHaveText("About 3 min left");
  // Started 10 minutes ago: past 3 × 180 s.
  created = ago(600);
  await page.reload();
  await expect(eta).toHaveAttribute("data-kind", "slow");
  await expect(eta).toHaveText("Taking longer than usual. It's still working.");
  // The percent is the server's all along (the seed's 62).
  await expect(page.getByTestId("processing-pct")).toHaveText("62%");
});

test("“Captions only” and “No captions”: the same frame, percent and line, no steps to skip", { tag: "@editor-v2" }, async ({ page, stub }) => {
  // The server's flags (no_cuts, captions_off) from the choices it was
  // started with. (The checklist of before left out the steps such a
  // video skips; there are no steps now, the same view for every video.)
  const job = await stub.seed("analyzing", { settings: { style: "none", caption_style: { presetId: "none", overrides: {} } } });
  await openWithStorage(page, `/app/p/${job.id}`);
  await expect(page.getByTestId("processing")).toBeVisible();
  await expect(page.getByTestId("processing-pct")).toHaveText("62%");
  // The seed knows no length: no estimate, it says it is being worked on.
  await expect(page.getByTestId("processing-eta")).toHaveText("Processing");
  await expect(page.getByTestId("processing-eta")).toHaveAttribute("data-kind", "none");
  await expect(vorschau(page).getByRole("list")).toHaveCount(0);
  await expect(vorschau(page).getByText(/Cutting pauses|Writing captions/)).toHaveCount(0);
});

test("waiting in line: no percent before the server reports one, its place in line under the title", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const job = await stub.seed("queued");
  const state = { queued: true };
  // A length and a start: still no time left while nothing runs.
  await serve(page, job.id, () =>
    state.queued
      ? { duration: 120, created_at: ago(10) }
      : { duration: 120, created_at: ago(10), stage: "analyze.normalize", message: "…", queue_position: null, progress: 3 },
  );
  await openWithStorage(page, `/app/p/${job.id}`, { [LANG_KEY]: "de" });
  await expect(vorschau(page)).toHaveAttribute("data-state", "processing");
  await expect(page.getByTestId("processing-pct")).toHaveCount(0);
  await expect(page.getByTestId("processing-eta")).toHaveText("Wird bearbeitet…");
  await expect(page.getByTestId("processing-queued")).toHaveText("In der Warteschlange (#3)");
  await expect(page.getByTestId("processing-close")).toHaveText("Du kannst die Seite schließen. Dein Video wartet in den Projekten.");
  // Its turn: the first percent, the time left.
  state.queued = false;
  await expect(page.getByTestId("processing-pct")).toHaveText(/^3\s%$/, { timeout: 10_000 });
  await expect(page.getByTestId("processing-eta")).toHaveText("Noch etwa 3 Min.");
  await expect(page.getByTestId("processing-queued")).toHaveCount(0);
});

test("phones: the percent and the time left sit on the frame, on Projekte and in the Vorschau, nothing sideways", { tag: ["@editor-v2", "@safari"] }, async ({ page, stub }, info) => {
  const busy = await stub.seed("analyzing");
  // 5 min of video, started a minute ago: about 5 min left.
  const created = ago(60);
  await serve(page, busy.id, () => ({ duration: 300, created_at: created }));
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
  await page.getByTestId(mobile ? "tabbar" : "sidebar").locator('a[href="/app/preview"]').click();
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
  // The title and the note under the frame on a phone, beside it on a desktop.
  const title = (await page.getByTestId("preview-title").boundingBox())!;
  if (mobile) expect(title.y).toBeGreaterThanOrEqual(box.y + box.height);
  else expect(title.x).toBeGreaterThanOrEqual(box.x + box.width);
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
  await expect(finish).toHaveAttribute("data-state", "working");
  await expect(finish).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByTestId("preview-note")).toHaveText("You can close this page. Your video will be waiting in Projects.");
  await expect(page.getByTestId("preview-refine")).toHaveCount(0);
  await expect(page.getByTestId("processing")).toHaveCount(0);
  // Pressed again: nothing (it is exporting already).
  await finish.click({ force: true });
  queued = true;
  await expect(page.getByTestId("preview-queue")).toHaveText("Waiting for a free slot (number 2 in line)", { timeout: 10_000 });
  await expect(vorschau(page)).toHaveAttribute("data-state", "finishing");
  expect(renders).toEqual([]);
});
