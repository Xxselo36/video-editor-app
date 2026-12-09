/**
 * Projekte (PR3, plan §6 P3-C and D17; UX12 before it): one list instead
 * of the dashboard and /app/library, a row per project with its state in
 * the status line (a word for screen readers where the line shows only
 * time and length), the existing customer's cards and library entries
 * carried over, expired projects collapsed without frame requests. Rows
 * with something to show open their Vorschau, where rename and delete
 * are; a row Cleo still works on is grey and opens nothing — the percent
 * on its blurred frame (never lower than before, its Vorschau goes on
 * from it), the time left in its status line, its own Delete that asks
 * first (Cleo stops) — and once it is ready it says so in place.
 * /app/library redirects to /app.
 * The v2 editor only (@editor-v2: a v2 build, NEXT_PUBLIC_EDITOR_V2 unset
 * or 1); v1 browsers keep the dashboard and library (projects.spec.ts,
 * the v1 run's NEXT_PUBLIC_EDITOR_V2=optin build).
 */
import type { Locator, Page, Route } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import {
  ACTIVE_JOBS,
  card,
  horizontalOverflow,
  job,
  JOBS,
  jobCard,
  LANG_KEY,
  LIBRARY,
  libEntry,
  openWithStorage,
  storedJobs,
} from "./support/app";
import { API, WEB } from "./support/env";

// A test's last check can pass while the page's next poll is still in one
// of the route handlers here (a clock jump fires the polls at once); the
// page closing then disposes that answer under the handler ("Response has
// been disposed"), an error of the test's teardown, not of the page. Let
// running handlers finish before the page closes.
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

/** The Vorschau's ⋯ menu (the title row; on phones the top bar's end). */
async function previewMenu(page: Page, item: "download" | "rename" | "delete") {
  await page.getByTestId("job-card-menu").click();
  await page.getByTestId(`job-card-${item}`).click();
}

test("one list: a row per state, an existing customer's projects, 0 console errors", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  const review = await stub.seed("review");
  const analyzing = await stub.seed("analyzing");
  const queued = await stub.seed("queued");
  const rendering = await stub.seed("rendering");
  const done = await stub.seed("done");
  const failed = await stub.seed("err_no_speech");
  const renderFailed = await stub.seed("render_failed");
  const edited = await stub.seed("edited");
  const consoleErrors: string[] = [];
  page.on("console", (m) => {
    // WebKit's notes on the report-only CSP (next.config.ts), on every
    // page load: it has no report endpoint (on purpose: its violations
    // show in the console), and its frame-ancestors (a copy of the
    // enforced policy's) counts only in the enforced one.
    if (/^The Content Security Policy '.*' was delivered in report-only mode, but does not specify a 'report-(to|uri)'/.test(m.text())) return;
    if (m.text() === "The Content Security Policy directive 'frame-ancestors' is ignored when delivered in a report-only policy.") return;
    if (m.type() === "error") consoleErrors.push(m.text());
  });
  const frames: string[] = [];
  page.on("request", (r) => {
    if (/\/(thumbnail|poster)\b/.test(r.url())) frames.push(r.url());
  });
  // What a customer of before UX12 has: dashboard cards + library entries.
  await openWithStorage(page, "/app", {
    [ACTIVE_JOBS]: [
      card(review.id, "reviewing", "review.mp4"),
      card(analyzing.id, "analyzing", "analyzing.mp4"),
      card(queued.id, "analyzing", "queued.mp4"),
      card(rendering.id, "rendering", "rendering.mp4"),
      card(failed.id, "analyzing", "failed.mp4"),
      card(renderFailed.id, "reviewing", "exportfehler.mp4"),
      card("upl-123-old", "uploading", "stopped.mp4", { uploadPct: 30 }),
    ],
    [LIBRARY]: [
      libEntry(done.id, "done.mp4"),
      libEntry(edited.id, "edited.mp4", 120_000),
      libEntry("000000000000", "old.mp4", 20 * 86_400_000),
    ],
  });
  await expect(page.getByTestId("dashboard")).toBeVisible();
  // Its state: the row's data-state and the status line's words (some only
  // for screen readers: the line of a finished row shows time and length).
  const expectState = async (name: string, state: string, words: string | RegExp) => {
    const row = jobCard(page, name);
    await expect(row, name).toHaveAttribute("data-state", state, { timeout: 15_000 });
    await expect(row.getByTestId("job-card-meta"), name).toContainText(words);
  };
  await expectState("review.mp4", "ready", "Ready to edit");
  await expectState("analyzing.mp4", "processing", "Processing");
  // Its dot pulses: Cleo works on it. (A CSS module's scoped name for the
  // global keyframes once left it still.)
  const busyDot = jobCard(page, "analyzing.mp4").locator("[data-dot]");
  await expect(busyDot).toHaveAttribute("data-dot", "busy");
  expect(await busyDot.evaluate((d) => d.getAnimations().map((a) => a.playState))).toEqual(["running"]);
  // Waiting in line: nothing runs yet, so no percent (never a made-up
  // "0 %") and no time left. Its place in line is its status line, as in
  // its Vorschau (not "Processing" there: that was the line before), by a
  // dot that doesn't pulse; the page can close as for a running one.
  await expectState("queued.mp4", "processing", "Waiting in line (#3)");
  const queuedRow = jobCard(page, "queued.mp4");
  await expect(queuedRow.getByTestId("job-card-pct")).toHaveCount(0);
  await expect(queuedRow.getByTestId("job-card-meta")).toHaveText("Waiting in line (#3)");
  await expect(queuedRow.locator("[data-dot]")).toHaveAttribute("data-dot", "wait");
  expect(await queuedRow.locator("[data-dot]").evaluate((d) => d.getAnimations().length)).toBe(0);
  await expect(queuedRow.getByTestId("job-card-status")).toHaveText("You can close this page.");
  await expectState("rendering.mp4", "exporting", "Exporting");
  await expectState("done.mp4", "exported", "Exported");
  await expect(jobCard(page, "edited.mp4")).toHaveAttribute("data-state", "edited");
  await expect(jobCard(page, "edited.mp4").getByTestId("job-card-status")).toHaveText("Edited since export");
  await expectState("failed.mp4", "failed", "Failed");
  await expect(jobCard(page, "failed.mp4").getByTestId("job-card-status")).toContainText("couldn't find any speech");
  await expectState("exportfehler.mp4", "ready", "Ready to edit");
  await expect(jobCard(page, "exportfehler.mp4").getByTestId("job-card-status")).toContainText("Exporting didn't work");
  // An upload of an earlier page load: stopped, with Try again.
  await expectState("stopped.mp4", "upload_failed", "Upload stopped");
  await expect(jobCard(page, "stopped.mp4").getByTestId("job-card-retry")).toBeVisible();
  // Finished rows show when and how long; the source's length until the
  // server knows the cut's (the seeds' timelines).
  await expect(jobCard(page, "done.mp4").getByTestId("job-card-meta")).toContainText(/\d+:\d\d/);
  // Where they lead: the Vorschau, not while Cleo works on the video.
  await expect(jobCard(page, "done.mp4").getByTestId("job-card-open")).toHaveAttribute("href", `/app/p/${done.id}`);
  await expect(jobCard(page, "failed.mp4").getByTestId("job-card-open")).toHaveAttribute("href", `/app/p/${failed.id}`);
  await expect(jobCard(page, "rendering.mp4").getByTestId("job-card-open")).toHaveCount(1);
  await expect(jobCard(page, "analyzing.mp4").getByTestId("job-card-open")).toHaveCount(0);
  await expect(jobCard(page, "analyzing.mp4")).toHaveAttribute("data-busy", "true");
  await expect(jobCard(page, "stopped.mp4").getByTestId("job-card-open")).toHaveCount(0);
  // Expired: collapsed, never a frame request.
  await expect(jobCard(page, "old.mp4")).toBeHidden();
  await page.getByTestId("projects-expired").locator("summary").click();
  await expectState("old.mp4", "expired", "Expired");
  // The exported project shows its frame (the stub has one).
  await expect(jobCard(page, "done.mp4").getByTestId("job-card-thumb")).toBeVisible();
  expect(frames.filter((u) => u.includes("000000000000"))).toEqual([]);
  // Nothing of before: counts, the "New video" pill, search, filters.
  for (const id of ["dashboard-counts", "dashboard-new-video", "projects-search", "projects-filter-all"]) {
    await expect(page.getByTestId(id), id).toHaveCount(0);
  }

  // Migrated once into the new list: ids and names, no statuses.
  const stored = await storedJobs(page);
  expect(stored.map((j) => j.filename).sort()).toEqual(
    ["analyzing.mp4", "done.mp4", "edited.mp4", "failed.mp4", "old.mp4", "queued.mp4", "exportfehler.mp4", "rendering.mp4", "review.mp4", "stopped.mp4"].sort(),
  );
  expect(JSON.stringify(stored)).not.toMatch(/"phase"|"status"/);

  if (info.project.use.isMobile) {
    for (const lang of ["de", "hi", "ja"]) {
      await page.evaluate(([k, v]) => localStorage.setItem(k, v), [LANG_KEY, lang]);
      await page.reload();
      await expect(jobCard(page, "done.mp4")).toHaveAttribute("data-state", "exported");
      await expect.poll(() => horizontalOverflow(page), { message: `projects ${lang}` }).toBeLessThanOrEqual(1);
    }
  }
  expect(consoleErrors, consoleErrors.join("\n")).toEqual([]);
});

test("a failure its reason can't help with: Report a problem, an e-mail with the code, never the job's id; none for a refused video", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const odd = await stub.seed("error");
  const unreadable = await stub.seed("err_unreadable");
  // The server's own trouble: a generic failure, as the status rows list it.
  await page.route("**/jobs/status?**", async (route: Route) => {
    const res = await route.fetch();
    let body = await res.text();
    try {
      const data = JSON.parse(body) as { jobs?: Record<string, unknown>[] };
      for (const row of data.jobs ?? []) {
        if (row.id === odd.id) Object.assign(row, { error_code: "processing_failed", error_params: {}, refunded: false });
      }
      body = JSON.stringify(data);
    } catch {
      /* 304: as it is */
    }
    await route.fulfill({ response: res, body });
  });
  await openWithStorage(page, "/app", {
    [LANG_KEY]: "de",
    [JOBS]: [job(odd.id, "kaputt.mp4"), job(unreadable.id, "unlesbar.mov", 120_000)],
  });
  const tile = jobCard(page, "kaputt.mp4");
  await expect(tile).toHaveAttribute("data-state", "failed", { timeout: 15_000 });
  await expect(tile.getByTestId("job-card-status")).toHaveText("Etwas ist schiefgelaufen. Bitte versuch's erneut.");
  const report = tile.getByTestId("job-card-report");
  await expect(report).toHaveText("Problem melden");
  const href = (await report.getAttribute("href"))!;
  expect(href).toMatch(/^mailto:[^?@]+@[^?]+\?subject=[^&]+$/);
  expect(decodeURIComponent(href.split("?subject=")[1])).toBe("Problem mit CleoCuts (processing_failed)");
  expect(href).not.toContain(odd.id);
  // The code is in the e-mail, never shown as text.
  await expect(tile.getByTestId("job-card-code")).toHaveCount(0);
  await expect(tile).not.toContainText("processing_failed");
  // The link takes its tap: the row's way into the Vorschau lies under it.
  const box = (await report.boundingBox())!;
  expect(await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest("[data-testid]")?.getAttribute("data-testid"),
    [box.x + box.width / 2, box.y + box.height / 2])).toBe("job-card-report");
  // A video the server couldn't read: its reason says what to do.
  const other = jobCard(page, "unlesbar.mov");
  await expect(other).toHaveAttribute("data-state", "failed");
  await expect(other.getByTestId("job-card-status")).toContainText("Diese Videodatei konnten wir nicht lesen");
  await expect(other.getByTestId("job-card-report")).toHaveCount(0);
  await expect(other).not.toContainText("unreadable_video");
});

test("a finished row opens its Vorschau; rename and delete there", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const done = await stub.seed("done");
  const review = await stub.seed("review");
  await openWithStorage(page, "/app", { [JOBS]: [job(done.id, "fertig.mp4"), job(review.id, "entwurf.mp4", 30_000)] });
  const row = jobCard(page, "fertig.mp4");
  await expect(row).toHaveAttribute("data-state", "exported");
  await row.getByTestId("job-card-open").click();
  await expect(page).toHaveURL(`${WEB}/app/p/${done.id}`);

  // Rename: on the server, and the row follows.
  await previewMenu(page, "rename");
  const input = page.getByTestId("rename-input");
  await expect(input).toBeFocused();
  await input.fill("Folge 12, das Finale");
  await page.getByTestId("rename-save").click();
  await expect(page.getByTestId("dialog-rename")).toHaveCount(0);
  await expect(page.getByTestId("preview-title")).toHaveText("Folge 12, das Finale");
  await expect.poll(async () => (await stub.job(done.id))?.title).toBe("Folge 12, das Finale");
  await page.getByRole("link", { name: "Projects", exact: true }).click();
  await expect(jobCard(page, "Folge 12, das Finale")).toBeVisible();

  // The download link in the menu (the primary export as an attachment).
  await jobCard(page, "Folge 12, das Finale").getByTestId("job-card-open").click();
  await page.getByTestId("job-card-menu").click();
  await expect(page.getByTestId("job-card-download")).toHaveAttribute("href", new RegExp(`/jobs/${done.id}/download\\?format=primary`));
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("job-card-menu-list")).toHaveCount(0);
  await expect(page.getByTestId("job-card-menu")).toBeFocused();

  // Delete: a dialog (no browser confirm()), then gone here and on the server.
  let nativeDialog = false;
  page.on("dialog", (d) => {
    nativeDialog = true;
    void d.dismiss();
  });
  await previewMenu(page, "delete");
  const dialog = page.getByTestId("dialog-delete");
  await expect(dialog).toContainText("Folge 12, das Finale");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await previewMenu(page, "delete");
  await page.getByTestId("delete-confirm").click();
  await expect(page).toHaveURL(`${WEB}/app`);
  await expect(jobCard(page, "entwurf.mp4")).toBeVisible();
  await expect(jobCard(page, "Folge 12, das Finale")).toHaveCount(0);
  await expect.poll(() => stub.job(done.id)).toBeNull();
  expect((await storedJobs(page)).map((j) => j.jobId)).toEqual([review.id]);
  expect(nativeDialog).toBe(false);
});

test("busy rows don't open, finished rows do; ready during the visit says Ready · m:ss in place", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const busy = await stub.seed("review");
  const done = await stub.seed("done");
  // The job as the page sees it: analysed until `ready`.
  const state = { ready: false };
  await page.route(`${API}/jobs/status*`, async (route: Route) => {
    const res = await route.fetch();
    const headers = { ...res.headers() };
    delete headers.etag;
    if (res.status() !== 200) return route.fulfill({ response: res, headers });
    const body = (await res.json()) as { jobs: Record<string, unknown>[] };
    if (!state.ready) {
      for (const j of body.jobs) {
        if (j.id === busy.id) Object.assign(j, { status: "processing", stage: "analyze.transcribe", progress: 40, message: "…" });
      }
    }
    return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
  });
  await openWithStorage(page, "/app", { [JOBS]: [job(busy.id, "frisch.mp4", 5_000), job(done.id, "alt.mp4", 3_600_000)] });
  const row = jobCard(page, "frisch.mp4");
  await expect(row).toHaveAttribute("data-state", "processing");
  await expect(row).toHaveAttribute("data-busy", "true");
  await expect(row.getByTestId("job-card-open")).toHaveCount(0);
  // The server's percent on its frame.
  const pct = row.getByTestId("job-card-pct");
  await expect(pct).toHaveText("40%");
  await expect(pct).toBeVisible();
  // Its note: the work runs on the server.
  await expect(row.getByTestId("job-card-status")).toHaveText("You can close this page.");
  // Its own Delete (the Vorschau's ⋯ is out of reach from here).
  await expect(row.getByTestId("job-card-delete")).toBeVisible();
  // A click on the busy row goes nowhere (on its frame: not the Delete).
  await row.click({ position: { x: 12, y: 12 } });
  await expect(page).toHaveURL(`${WEB}/app`);
  await expect(jobCard(page, "alt.mp4").getByTestId("job-card-open")).toHaveAttribute("href", `/app/p/${done.id}`);
  const meta = row.getByTestId("job-card-meta");
  // Screen readers hear the change only, not every percent or minute.
  await expect(meta).not.toHaveAttribute("aria-live", /.+/);
  const announce = row.getByTestId("job-card-announce");
  await expect(announce).toHaveAttribute("role", "status");
  await expect(announce).toHaveText("");
  await meta.evaluate((el) => {
    (window as unknown as { __metaNode: Element }).__metaNode = el;
  });

  state.ready = true;
  await expect(row).toHaveAttribute("data-state", "ready", { timeout: 15_000 });
  await expect(row).toHaveAttribute("data-fresh", "true");
  await expect(row).not.toHaveAttribute("data-busy", "true");
  await expect(row.getByTestId("job-card-delete")).toHaveCount(0);
  await expect(meta).toHaveText(/^Ready · \d+:\d\d$/);
  // The percent went with the blur: the frame shows the video.
  await expect(pct).toBeHidden();
  // The same line, in place, not a new row; screen readers hear which.
  expect(await meta.evaluate((el) => (window as unknown as { __metaNode: Element }).__metaNode === el)).toBe(true);
  await expect(announce).toHaveText("“frisch.mp4” is ready");
  // A tap on its frame opens it, and one on its name (nothing over the
  // row's link there: Playwright's hit check would fail).
  const open = row.getByTestId("job-card-open");
  const at = async (part: Locator) => {
    const [l, p] = [(await open.boundingBox())!, (await part.boundingBox())!];
    return { x: p.x - l.x + p.width / 2, y: p.y - l.y + p.height / 2 };
  };
  await open.click({ position: await at(row.getByTestId("job-card-thumb").or(row.getByTestId("job-card-nothumb"))) });
  await expect(page).toHaveURL(`${WEB}/app/p/${busy.id}`);
  await page.goBack();
  await expect(row).toHaveAttribute("data-state", "ready");
  await open.click({ position: await at(row.locator("h3")) });
  await expect(page).toHaveURL(`${WEB}/app/p/${busy.id}`);
});

for (const [lang, want] of [
  ["en", { pct: "42%", higher: "55%", left: "About 3 min left", meta: "42%, About 3 min left", near: "95%", nearLeft: "Less than a minute left", nearMeta: "95%, Less than a minute left" }],
  ["de", { pct: /^42\s%$/, higher: /^55\s%$/, left: "Noch etwa 3 Min.", meta: /^42\s%, Noch etwa 3 Min\.$/, near: /^95\s%$/, nearLeft: "Weniger als eine Minute", nearMeta: /^95\s%, Weniger als eine Minute$/ }],
] as const) {
  test(`a row Cleo works on (${lang}): the percent on its frame, the time left in its status line, never lower; its Vorschau goes on from it`, { tag: "@editor-v2" }, async ({ page, stub }, info) => {
    const busy = await stub.seed("review");
    // The job as the server reports it: analysed, 10 min of video, its
    // analysis begun 10 s before each answer (≈ 175 s of analysis: about
    // 3 min left).
    const state = { progress: 42 };
    const patch = () => ({
      status: "processing",
      stage: "analyze.transcribe",
      message: "…",
      progress: state.progress,
      duration: 600,
      analysis_started_at: Date.now() / 1000 - 10,
    });
    let served = 0;
    await page.route(`${API}/jobs/status*`, async (route: Route) => {
      const res = await route.fetch();
      const headers = { ...res.headers() };
      delete headers.etag;
      if (res.status() !== 200) return route.fulfill({ response: res, headers });
      const body = (await res.json()) as { jobs: Record<string, unknown>[] };
      for (const j of body.jobs) {
        if (j.id !== busy.id) continue;
        Object.assign(j, patch());
        served++;
      }
      return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
    });
    await page.route(`${API}/jobs/${busy.id}`, async (route: Route) => {
      const res = await route.fetch();
      if (res.status() !== 200) return route.fulfill({ response: res });
      served++;
      return route.fulfill({ response: res, body: JSON.stringify({ ...(await res.json()), ...patch() }) });
    });
    await openWithStorage(page, "/app", { [LANG_KEY]: lang, [JOBS]: [job(busy.id, "frisch.mp4", 5_000)] });
    const row = jobCard(page, "frisch.mp4");
    await expect(row).toHaveAttribute("data-state", "processing");
    // The percent on its frame; the time left in its status line after
    // the busy dot (the percent there too, for screen readers only).
    const pct = row.getByTestId("job-card-pct");
    await expect(pct).toHaveText(want.pct);
    await expect(pct).toBeVisible();
    const meta = row.getByTestId("job-card-meta");
    await expect(meta).toHaveText(want.meta);
    await expect(meta.getByText(want.left, { exact: true })).toBeVisible();
    await expect(meta).not.toHaveAttribute("aria-live", /.+/);
    // It opens nothing.
    await expect(row.getByTestId("job-card-open")).toHaveCount(0);
    await row.click({ position: { x: 12, y: 12 } });
    await expect(page).toHaveURL(`${WEB}/app`);

    // The server reports less (a pass that counts from its own start, a
    // retry): the number stays where it was; more: it goes on.
    state.progress = 30;
    const before = served;
    await expect.poll(() => served, { timeout: 15_000 }).toBeGreaterThan(before + 1);
    await expect(pct).toHaveText(want.pct);
    await expect(meta).toHaveText(want.meta);
    state.progress = 55.8;
    await expect(pct).toHaveText(want.higher, { timeout: 15_000 });

    // Its Vorschau (the tab opens it) while the server says less again:
    // the same number, larger, and the same time left.
    state.progress = 20;
    const mobile = Boolean(info.project.use.isMobile);
    await page.getByTestId(mobile ? "tabbar" : "sidebar").locator('a[href="/app/preview"]').click();
    await expect(page).toHaveURL(`${WEB}/app/p/${busy.id}`);
    const big = page.getByTestId("processing-pct");
    await expect(big).toHaveText(want.higher);
    const there = served;
    await expect.poll(() => served, { timeout: 15_000 }).toBeGreaterThan(there + 1);
    await expect(big).toHaveText(want.higher);
    await expect(page.getByTestId("processing-eta")).toHaveText(want.left);

    // From 85 % (past the transcript: what is left takes seconds) no
    // minutes, though the estimate has more than 2 left: here and on its row.
    state.progress = 95.2;
    await expect(big).toHaveText(want.near, { timeout: 15_000 });
    await expect(page.getByTestId("processing-eta")).toHaveText(want.nearLeft);
    await page.goBack();
    await expect(page).toHaveURL(`${WEB}/app`);
    await expect(meta).toHaveText(want.nearMeta);
  });
}

/** A row's status line on screen: its dot, the lines of its text, the
 *  row's height. */
const statusLine = (row: Locator) =>
  row.evaluate((el) => {
    const dot = el.querySelector("[data-testid=job-card-meta] [data-dot]")!;
    const text = [...dot.parentElement!.childNodes].find((n) => n.nodeType === Node.TEXT_NODE)!;
    const range = document.createRange();
    range.selectNodeContents(text);
    const d = dot.getBoundingClientRect();
    return {
      row: el.getBoundingClientRect().height,
      dot: { top: d.top, bottom: d.bottom, right: d.right },
      lines: [...range.getClientRects()].filter((r) => r.width > 0).map((r) => ({ top: r.top, bottom: r.bottom, left: r.left })),
    };
  });

test("a row's status line on a phone: the dot beside its first line, a long line wraps under itself, the row keeps its height as the line changes", { tag: ["@editor-v2", "@safari"] }, async ({ page, stub }) => {
  const busy = await stub.seed("review");
  const below = await stub.seed("done");
  // 10 min of video (≈ 175 s of analysis), begun 200 s before each
  // answer: the estimate used up — "takes longer" under 85 %, "almost
  // done" from there.
  const server = { progress: 42 };
  await page.route(`${API}/jobs/status*`, async (route: Route) => {
    const res = await route.fetch();
    const headers = { ...res.headers() };
    delete headers.etag;
    if (res.status() !== 200) return route.fulfill({ response: res, headers });
    const body = (await res.json()) as { jobs: Record<string, unknown>[] };
    for (const j of body.jobs) {
      if (j.id !== busy.id) continue;
      Object.assign(j, {
        status: "processing",
        stage: "analyze.transcribe",
        message: "…",
        progress: server.progress,
        duration: 600,
        analysis_started_at: Date.now() / 1000 - 200,
      });
    }
    return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
  });
  // A 360 px phone in German, an iPhone in Spanish (the reviews saw both
  // put the dot on a line of its own), and a 320 px one in Portuguese,
  // whose line wraps.
  for (const [width, lang, slow, almost] of [
    [360, "de", "Dauert länger als sonst.", "Fast fertig"],
    [393, "es", "Está tardando más de lo normal.", "Casi listo"],
    [320, "pt", "Está demorando mais que o normal.", "Quase pronto"],
  ] as const) {
    server.progress = 42;
    await page.setViewportSize({ width, height: 800 });
    await openWithStorage(page, "/app", { [LANG_KEY]: lang, [JOBS]: [job(busy.id, "Uhr.mp4", 5_000), job(below.id, "Darunter.mp4", 3_600_000)] });
    const row = jobCard(page, "Uhr");
    const meta = row.getByTestId("job-card-meta");
    // On the row the first sentence only (its Vorschau says the whole).
    // The percent the time says (200 s of 175: 76 %), ahead of the server's 42.
    await expect(meta).toHaveText(new RegExp(`^7\\d\\s?%, ${slow.replace(/\./g, "\\.")}$`));
    await page.evaluate(async () => {
      await document.fonts.ready;
    });
    const longer = await statusLine(row);
    server.progress = 90;
    await expect(meta).toHaveText(new RegExp(`^90\\s?%, ${almost}$`), { timeout: 15_000 });
    const nearly = await statusLine(row);
    for (const [what, s] of [["longer", longer], ["almost", nearly]] as const) {
      const at = `${lang} at ${width} px, ${what}`;
      // The dot on the text's first line, not on a line of its own.
      expect(s.dot.top, at).toBeGreaterThanOrEqual(s.lines[0].top - 0.5);
      expect(s.dot.bottom, at).toBeLessThanOrEqual(s.lines[0].bottom + 0.5);
      // No line under the dot: every line starts after it, where the first does.
      for (const l of s.lines) {
        expect(l.left, at).toBeGreaterThanOrEqual(s.dot.right + 6);
        expect(Math.abs(l.left - s.lines[0].left), at).toBeLessThanOrEqual(1);
      }
    }
    // The rows below stay put as "almost done" turns into "takes longer"
    // where the line fits; else it grows by that one line, no more.
    const grew = longer.row - nearly.row;
    expect(grew, `${lang} at ${width} px`).toBeLessThanOrEqual(width >= 360 ? 0.5 : 17.5 + 0.5);
    expect(grew, `${lang} at ${width} px`).toBeGreaterThanOrEqual(-0.5);
  }
});

test("a row Cleo works on: Delete asks first, says Cleo stops, then it is gone here and on the server", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const busy = await stub.seed("analyzing");
  const other = await stub.seed("done");
  await openWithStorage(page, "/app", { [JOBS]: [job(busy.id, "falsch.mp4", 5_000), job(other.id, "alt.mp4", 3_600_000)] });
  const row = jobCard(page, "falsch.mp4");
  await expect(row).toHaveAttribute("data-state", "processing");
  const del = row.getByTestId("job-card-delete");
  await expect(del).toHaveText("Delete");
  // 44 px to a finger: its layout height (the box on screen can read
  // 43.99998 at a phone's device pixel ratio while the page moves in).
  expect(await del.evaluate((el) => (el as HTMLElement).offsetHeight)).toBeGreaterThanOrEqual(44);
  await del.click();
  const dialog = page.getByTestId("dialog-delete");
  // Named as the row shows it.
  await expect(dialog.getByRole("heading")).toHaveText("Delete “falsch”?");
  await expect(dialog.getByTestId("delete-body")).toHaveText(
    "Cleo stops working on it. The video, its edits and exports are removed from our servers. This can't be undone.",
  );
  // Cancel keeps it (Cleo goes on); the focus is back on its Delete.
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(del).toBeFocused();
  expect(await stub.job(busy.id)).not.toBeNull();

  await del.click();
  await page.getByTestId("delete-confirm").click();
  await expect(row).toHaveCount(0);
  await expect.poll(() => stub.job(busy.id)).toBeNull();
  // Said once; the focus (its Delete is gone) on the page's title.
  await expect(page.getByTestId("projects-announce")).toHaveText("“falsch.mp4” deleted");
  await expect(page.locator("#projects-title")).toBeFocused();
  await expect(jobCard(page, "alt.mp4")).toBeVisible();
  expect((await storedJobs(page)).map((j) => j.jobId)).toEqual([other.id]);
});

test("two deleted with the same name: each one is said", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const a = await stub.seed("analyzing");
  const b = await stub.seed("analyzing");
  await openWithStorage(page, "/app", { [JOBS]: [job(a.id, "doppelt.mp4", 5_000), job(b.id, "doppelt.mp4", 6_000)] });
  const rows = jobCard(page, "doppelt.mp4");
  await expect(rows).toHaveCount(2);
  const announce = page.getByTestId("projects-announce");
  await rows.first().getByTestId("job-card-delete").click();
  await page.getByTestId("delete-confirm").click();
  await expect(rows).toHaveCount(1);
  await expect(announce).toHaveText("“doppelt.mp4” deleted");
  await announce.evaluate((el) => {
    (window as unknown as { __said: Element | null }).__said = el.firstElementChild;
  });
  await rows.first().getByTestId("job-card-delete").click();
  await page.getByTestId("delete-confirm").click();
  await expect(rows).toHaveCount(0);
  await expect(announce).toHaveText("“doppelt.mp4” deleted");
  // The same words, a new line: screen readers hear it again.
  expect(await announce.evaluate((el) => el.firstElementChild !== (window as unknown as { __said: Element | null }).__said)).toBe(true);
});

test("Delete cancelled after Cleo finished meanwhile: the focus goes to the row's way in", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const busy = await stub.seed("review");
  // The job as the page sees it: analysed until `ready`.
  const state = { ready: false };
  await page.route(`${API}/jobs/status*`, async (route: Route) => {
    const res = await route.fetch();
    const headers = { ...res.headers() };
    delete headers.etag;
    if (res.status() !== 200) return route.fulfill({ response: res, headers });
    const body = (await res.json()) as { jobs: Record<string, unknown>[] };
    if (!state.ready) {
      for (const j of body.jobs) {
        if (j.id === busy.id) Object.assign(j, { status: "processing", stage: "analyze.transcribe", progress: 40, message: "…" });
      }
    }
    return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
  });
  await openWithStorage(page, "/app", { [JOBS]: [job(busy.id, "gleich.mp4", 5_000)] });
  const row = jobCard(page, "gleich.mp4");
  await expect(row).toHaveAttribute("data-state", "processing");
  await row.getByTestId("job-card-delete").click();
  const dialog = page.getByTestId("dialog-delete");
  await expect(dialog).toBeVisible();
  state.ready = true;
  await expect(row).toHaveAttribute("data-state", "ready", { timeout: 15_000 });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row.getByTestId("job-card-open")).toBeFocused();
  expect(await stub.job(busy.id)).not.toBeNull();
});

test("the focus on a busy row's Delete as Cleo finishes: on the row's way in, Tab goes on from there; never taken from elsewhere", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const first = await stub.seed("review");
  const second = await stub.seed("review");
  const done = await stub.seed("done");
  // The jobs as the page sees them: analysed until each is `ready`.
  const ready = new Set<string>();
  await page.route(`${API}/jobs/status*`, async (route: Route) => {
    const res = await route.fetch();
    const headers = { ...res.headers() };
    delete headers.etag;
    if (res.status() !== 200) return route.fulfill({ response: res, headers });
    const body = (await res.json()) as { jobs: Record<string, unknown>[] };
    for (const j of body.jobs) {
      if ((j.id === first.id || j.id === second.id) && !ready.has(String(j.id))) {
        Object.assign(j, { status: "processing", stage: "analyze.transcribe", progress: 96, message: "…" });
      }
    }
    return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
  });
  await openWithStorage(page, "/app", {
    [JOBS]: [job(first.id, "gleich.mp4", 5_000), job(second.id, "spaeter.mp4", 6_000), job(done.id, "danach.mp4", 3_600_000)],
  });
  const row = jobCard(page, "gleich.mp4");
  await expect(row).toHaveAttribute("data-state", "processing");
  const del = row.getByTestId("job-card-delete");
  await del.focus();
  await expect(del).toBeFocused();
  // Cleo finishes: its Delete goes, the focus to the row's way in (not
  // lost to the page, whose next Tab would skip this row).
  ready.add(first.id);
  await expect(row).toHaveAttribute("data-state", "ready", { timeout: 15_000 });
  await expect(del).toHaveCount(0);
  await expect(row.getByTestId("job-card-open")).toBeFocused();
  // Tab goes on from there: the next row's Delete, then the project after it.
  await page.keyboard.press("Tab");
  await expect(jobCard(page, "spaeter.mp4").getByTestId("job-card-delete")).toBeFocused();
  await page.keyboard.press("Tab");
  const next = jobCard(page, "danach.mp4").getByTestId("job-card-open");
  await expect(next).toBeFocused();
  // Another row finishing while the focus is elsewhere takes nothing.
  ready.add(second.id);
  await expect(jobCard(page, "spaeter.mp4")).toHaveAttribute("data-state", "ready", { timeout: 15_000 });
  await page.waitForTimeout(300);
  await expect(next).toBeFocused();
});

test("a mouse over a row whose name is cut shows the whole name; no title otherwise", { tag: "@editor-v2" }, async ({ page, stub }, info) => {
  test.skip(Boolean(info.project.use.isMobile), "a mouse");
  const cut = await stub.seed("done");
  const whole = await stub.seed("done");
  const long = "Interview mit einer Designerin über nachhaltige Mode und Upcycling – Teil 2 – die ganz lange Fassung für alle";
  await page.setViewportSize({ width: 1024, height: 768 });
  await openWithStorage(page, "/app", {
    [JOBS]: [{ ...job(cut.id, "interview.mp4", 1_000), name: long }, { ...job(whole.id, "kurz", 60_000), name: "Kurz" }],
  });
  const row = jobCard(page, long);
  await expect(row).toHaveAttribute("data-state", "exported");
  // Nothing while no mouse is there: screen readers would hear it twice.
  await expect(row).not.toHaveAttribute("title", /.+/);
  await row.getByTestId("job-card-open").hover();
  await expect(row).toHaveAttribute("title", long);
  await page.mouse.move(2, 2);
  await expect(row).not.toHaveAttribute("title", /.+/);
  // A name the row shows whole: no tooltip.
  await jobCard(page, "Kurz").getByTestId("job-card-open").hover();
  await expect(jobCard(page, "Kurz")).not.toHaveAttribute("title", /.+/);
});

test("a file name with dots stays on one line: whole where it fits, else cut with …, never broken after a dot", { tag: "@editor-v2" }, async ({
  page,
  stub,
}) => {
  // The narrowest phone: the row's name has 188 px.
  await page.setViewportSize({ width: 320, height: 568 });
  const short = await stub.seed("review", { filename: "Morgenroutine.final.mp4" });
  const long = await stub.seed("review", { filename: "Morgenroutine.final.version.zwei.mp4" });
  await openWithStorage(page, "/app", {
    [JOBS]: [job(short.id, "Morgenroutine.final.mp4", 60_000), job(long.id, "Morgenroutine.final.version.zwei.mp4", 120_000)],
  });
  const rows = page.getByTestId("job-card");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(1)).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  const names = await rows.locator("h3").evaluateAll((hs) =>
    hs.map((h) => ({
      shown: h.querySelector("[aria-hidden]")?.textContent,
      lines: Math.round(h.getBoundingClientRect().height / parseFloat(getComputedStyle(h).lineHeight)),
      cut: h.scrollWidth > h.clientWidth + 1,
      overflow: getComputedStyle(h).textOverflow,
    })),
  );
  expect(names).toEqual([
    { shown: "Morgenroutine.final", lines: 1, cut: false, overflow: "ellipsis" },
    { shown: "Morgenroutine.final.version.zwei", lines: 1, cut: true, overflow: "ellipsis" },
  ]);
  expect(await horizontalOverflow(page)).toBe(0);
});

test("only expired projects: an empty state, nothing requested", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const gone = await stub.seed("projects_all_expired");
  const frames: string[] = [];
  page.on("request", (r) => {
    if (/\/(thumbnail|poster)\b/.test(r.url())) frames.push(r.url());
  });
  await openWithStorage(page, "/app", { [LIBRARY]: [libEntry(gone.id, "alt.mp4", 30 * 86_400_000)] });
  await expect(page.getByTestId("projects-all-expired")).toContainText("deleted after 14 days");
  await expect(page.getByTestId("projects-expired")).toBeVisible();
  await page.waitForTimeout(1000);
  expect(frames).toEqual([]);
});

test("past its expiry while the server still lists it: Expired, no frame requested", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const old = await stub.seed("done");
  const frames: string[] = [];
  page.on("request", (r) => {
    if (/\/(thumbnail|poster)\b/.test(r.url())) frames.push(r.url());
  });
  // The server has it, its output and its frame, until the sweep: only
  // its expiry has passed.
  await page.route(`${API}/jobs/status*`, async (route: Route) => {
    const res = await route.fetch();
    const headers = { ...res.headers() };
    delete headers.etag;
    if (res.status() !== 200) return route.fulfill({ response: res, headers });
    const body = (await res.json()) as { jobs: Record<string, unknown>[] };
    for (const j of body.jobs) {
      if (j.id === old.id) Object.assign(j, { expires_at: Math.floor(Date.now() / 1000) - 3600, has_output: true, has_poster: true });
    }
    return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
  });
  await openWithStorage(page, "/app", { [JOBS]: [job(old.id, "abgelaufen.mp4", 20 * 86_400_000)] });
  await expect(page.getByTestId("projects-all-expired")).toBeVisible();
  await page.getByTestId("projects-expired").locator("summary").click();
  await expect(jobCard(page, "abgelaufen.mp4")).toHaveAttribute("data-state", "expired");
  await expect(jobCard(page, "abgelaufen.mp4").getByTestId("job-card-open")).toHaveCount(0);
  await page.waitForTimeout(1000);
  expect(frames).toEqual([]);
});

test("/app/library redirects to Projects", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const done = await stub.seed("done");
  await openWithStorage(page, "/app/library", { [LIBRARY]: [libEntry(done.id, "fertig.mp4")] });
  await expect(page).toHaveURL(`${WEB}/app`);
  await expect(jobCard(page, "fertig.mp4")).toBeVisible();
  // The menu's link goes to Projects too, marked as the current place.
  const link = page.getByRole("link", { name: "Projects", exact: true });
  await expect(link).toHaveAttribute("href", "/app");
  await expect(link).toHaveAttribute("aria-current", "page");
});
