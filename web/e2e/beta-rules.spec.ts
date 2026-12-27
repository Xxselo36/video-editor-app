/**
 * The closed beta's rules at a video, as people see them (E2E_MODE=auth
 * E2E_EDITOR_V2=1), judged by the stub's real server:
 *
 *   exports  every video 3 times, then none: under Export on the Vorschau,
 *            in the editor's export window, at "Edit again"; a page whose
 *            number is out of date; the owner has no limit; a server that
 *            doesn't know the rule yet
 *   dates    30 days to edit from the upload, the finished video 90 days
 *            after the last export: on Projects (the old page too), under
 *            the title, at "Edit again", in Settings; and what these pages
 *            say while the rule is off
 *
 * Which line a video gets, and its words, are unit-tested
 * (features/project/exportsInfo.test, features/jobs/deadlines.test); the
 * account page's sentence is in access.spec, the terms in legal-texts and
 * access.spec.
 */
import type { Locator, Page } from "@playwright/test";
import { horizontalOverflow, jobCard, LANG_KEY } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, OWNER, signedIn, test, testEmail, type Stub, type TestUser } from "./support/fixtures";
import { holdRequests, tapDownload, TOUR_DONE, vorschau } from "./support/vorschau";

const TAG = { tag: ["@auth", "@editor-v2"] };
/** The ones a phone depends on: also on an iPhone's WebKit. */
const PHONE = { tag: [...TAG.tag, "@safari"] };

const DAY = 86_400;
/** Uploaded so long ago that the last day to edit is over for everybody:
 *  the server refuses from 26 hours after the date on, and the sweep
 *  deletes from 36 on (backend/jobs.py). */
const EDIT_OVER = 30 * DAY + 30 * 3600;
/** So long ago that `left` of its `of` days are left. (The server gives an
 *  hour more, backend/jobs.py CLOCKS_GO_BACK_S: late in the evening that is
 *  another day.) */
const daysLeft = (left: number, of: number) => (of - left) * DAY + 3600;

const note = (page: Page) => page.getByTestId("exports-note");
const exportButton = (page: Page) => page.getByTestId("preview-finish");
/** "Edit again" on the finished video's list. */
const again = (page: Page) => page.getByTestId("preview-refine");
const dates = (page: Page) => page.getByTestId("preview-dates").getByRole("listitem");

const toured = (page: Page) =>
  page.evaluate((kv) => Object.entries(kv).forEach(([k, v]) => localStorage.setItem(k, v)), TOUR_DONE);

/** An approved account, signed in on `page`. */
async function member(page: Page, stub: Stub): Promise<TestUser> {
  const user = await signedIn(page, { email: testEmail() });
  await stub.approve(user.email!);
  await toured(page);
  return user;
}

async function open(page: Page, id: string, state: string) {
  await page.goto(`/app/p/${id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", state, { timeout: 45_000 });
}

async function openExportSheet(page: Page, id: string) {
  await page.goto(`/app/edit/${id}`);
  await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 45_000 });
  await page.getByTestId("ed-export").click();
  await expect(page.getByTestId("export-sheet")).toHaveAttribute("data-phase", "confirm");
}

/** GET /jobs/{id} answers with `patch` while `on.now`: a page that read
 *  the project before something changed. */
async function readBefore(page: Page, id: string, on: { now: boolean }, patch: (job: Record<string, unknown>) => void) {
  await page.route(`${API}/jobs/${id}`, async (route) => {
    if (route.request().method() !== "GET" || !on.now) return route.fallback();
    const res = await route.fetch();
    const body = (await res.json()) as Record<string, unknown>;
    patch(body);
    return route.fulfill({ response: res, json: body });
  });
}

/** The requests the page sends to POST /jobs/{id}/{what}. */
function posts(page: Page, id: string, what: "render" | "reopen"): string[] {
  const out: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url() === `${API}/jobs/${id}/${what}`) out.push(r.url());
  });
  return out;
}

/** What another device of `user` does with the video: again to the editor,
 *  and exported once more. */
async function exportedElsewhere(stub: Stub, user: TestUser, id: string) {
  const headers = { "X-Test-User": user.header };
  const reopened = await stub.api.post(`/jobs/${id}/reopen`, { headers });
  expect(reopened.ok(), await reopened.text()).toBeTruthy();
  const started = await stub.api.post(`/jobs/${id}/render`, { headers, data: { client: "v2", source: "stored", disabled_cuts: [] } });
  expect(started.ok(), await started.text()).toBeTruthy();
  await expect.poll(async () => (await stub.job(id))!.status, { timeout: 45_000 }).toBe("done");
}

/** The day a time of the server's falls on, as the page writes it. */
const dayOf = (page: Page, seconds: number | null | undefined) =>
  page.evaluate(
    (s) => new Intl.DateTimeFormat("en", { day: "numeric", month: "long" }).format(new Date(s * 1000)),
    seconds as number,
  );

const colour = (el: Locator) => el.evaluate((n) => getComputedStyle(n).color);
/** The page's orange (--warn): the last days, the last export. */
const orange = (page: Page) =>
  page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.color = "var(--warn)";
    document.body.append(probe);
    const c = getComputedStyle(probe).color;
    probe.remove();
    return c;
  });

/** In full on the first screen: on a phone above the tab bar. */
async function onFirstScreen(page: Page, ...ids: string[]) {
  const bar = await page.getByTestId("tabbar").filter({ visible: true }).boundingBox({ timeout: 1000 }).catch(() => null);
  const bottom = bar?.y ?? page.viewportSize()!.height;
  for (const id of ids) {
    const b = (await page.getByTestId(id).first().boundingBox())!;
    expect(b.y, id).toBeGreaterThanOrEqual(0);
    expect(Math.floor(b.y + b.height), id).toBeLessThanOrEqual(Math.ceil(bottom));
  }
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
}

test.describe("every video can be exported 3 times", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("under Export stands how often still; the last one in orange, with what to do first", PHONE, async ({ page, stub }) => {
    const user = await member(page, stub);
    for (const [seed, exported, kind, text] of [
      ["review_speech", 0, "left", "3 of 3 exports left"],
      ["edited", 1, "left", "2 of 3 exports left"],
      ["edited", 2, "last", "Last export for this video. Watch it all the way through first."],
    ] as const) {
      const job = await stub.seed(seed, { owner: user.id, renders_ok: exported });
      await open(page, job.id, seed === "edited" ? "edited" : "ready");
      await expect(note(page)).toHaveText(text);
      await expect(note(page)).toHaveAttribute("data-kind", kind);
      // Said with the button, not only beside it.
      await expect(exportButton(page)).toHaveAccessibleDescription(text);
      await onFirstScreen(page, "preview-title", "preview-finish", "exports-note", "preview-refine");
    }
    expect(await colour(note(page).locator("b"))).toBe(await orange(page));
  });

  test("none left, and still open for editing: the box that says so, and the last version's download", PHONE, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("edited", { owner: user.id, renders_ok: 3, filename: "morgen.mp4" });
    await open(page, job.id, "edited");
    await expect(note(page)).toHaveAttribute("data-kind", "none");
    await expect(note(page).getByText("All 3 exports used", { exact: true })).toBeVisible();
    await expect(note(page).getByText("Upload the video again to make a new version.", { exact: true })).toBeVisible();
    // Nobody edits for nothing: neither the button nor the way to the editor.
    await expect(exportButton(page)).toHaveCount(0);
    await expect(again(page)).toHaveCount(0);
    const last = page.getByTestId("done-download-last");
    await expect(last).toHaveText("Download the last version");
    await onFirstScreen(page, "preview-title", "exports-note", "done-download-last");
    expect(await tapDownload(page, last)).toBe("morgen_cleocuts_9x16.mp4");
  });

  test("the last export, for real: then Edit again is grey, says why and opens nothing", PHONE, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("edited", { owner: user.id, renders_ok: 2, render_seconds: 1 });
    const reopened = posts(page, job.id, "reopen");
    await open(page, job.id, "edited");
    await exportButton(page).click();
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 60_000 });
    expect((await stub.job(job.id))!.renders_ok).toBe(3);

    await expect(again(page)).toContainText("All 3 exports used");
    // For everyone: the reason is part of its name, it keeps its place in
    // the tab order, and there is no tooltip to find.
    await expect(again(page)).toHaveAccessibleName(/^Make changes\s*All 3 exports used$/);
    await expect(again(page)).toHaveAttribute("aria-disabled", "true");
    await again(page).focus();
    await expect(again(page)).toBeFocused();
    await expect(again(page)).not.toHaveAttribute("title", /.*/);
    await again(page).click({ force: true });
    await page.waitForTimeout(500);
    expect(reopened).toEqual([]);
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`);
    // The video itself, and a new one, are still there.
    await expect(page.locator("#preview-save")).toBeVisible();
    await expect(page.getByTestId("done-new-video")).toHaveAttribute("href", "/app/new");
  });

  test("an export ready at once counts like any other; one that fails doesn't", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const instant = await stub.seed("review_speech", { owner: user.id, spec: "ready" });
    await open(page, instant.id, "ready");
    await exportButton(page).click();
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    expect((await stub.job(instant.id))!.spec_status).toBe("promoted");
    await expect(again(page)).toContainText("2 of 3 exports left");
    await expect(again(page)).not.toHaveAttribute("aria-disabled", "true");

    const failing = await stub.seed("edited", { owner: user.id, renders_ok: 2, render: "fail", render_seconds: 1 });
    await open(page, failing.id, "edited");
    await exportButton(page).click();
    await expect(page.getByTestId("preview-failed")).toBeVisible({ timeout: 60_000 });
    await expect(note(page)).toHaveAttribute("data-kind", "last");
    await expect(exportButton(page)).toHaveText("Export");
  });

  test("exported on another device meanwhile: Edit again gets the server's no, then the right number", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("done", { owner: user.id, renders_ok: 2, render_seconds: 1 });
    await open(page, job.id, "done");
    await expect(again(page)).toContainText("1 of 3 exports left");
    await exportedElsewhere(stub, user, job.id);
    await again(page).click();
    await expect(page.getByTestId("preview-error")).toHaveText("All 3 exports for this video are used.");
    await expect(again(page)).toContainText("All 3 exports used");
    await expect(again(page)).toHaveAttribute("aria-disabled", "true");
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`);
  });

  test("Export with an old number: nothing starts, the box takes its place and the focus goes to the download", PHONE, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("edited", { owner: user.id, renders_ok: 3 });
    const before = { now: true };
    await readBefore(page, job.id, before, (j) => Object.assign(j, { exports_left: 1 }));
    await open(page, job.id, "edited");
    await expect(note(page)).toHaveAttribute("data-kind", "last");
    before.now = false;
    const answered = page.waitForResponse((r) => r.request().method() === "POST" && r.url() === `${API}/jobs/${job.id}/render`);
    await exportButton(page).click();
    const answer = await answered;
    expect(answer.status()).toBe(409);
    expect(await answer.json()).toMatchObject({ code: "export_limit", params: { limit: 3 } });
    await expect(note(page)).toHaveAttribute("data-kind", "none");
    await expect(page.getByTestId("done-download-last")).toBeFocused();
    expect((await stub.job(job.id))!.status).toBe("awaiting_review");
  });

  test("the editor's export window: the same line; it asks before the last one can go; none left, no Export", PHONE, async ({ page, stub }) => {
    test.setTimeout(180_000);
    const user = await member(page, stub);
    const sheet = page.getByTestId("export-sheet");
    const confirm = page.getByTestId("export-confirm");
    const two = await stub.seed("edited", { owner: user.id, renders_ok: 1 });
    await openExportSheet(page, two.id);
    await expect(note(page)).toHaveText("2 of 3 exports left");
    await expect(confirm).toBeEnabled();
    await page.getByTestId("export-cancel").click();

    const one = await stub.seed("edited", { owner: user.id, renders_ok: 2 });
    await page.goto(`/app/edit/${one.id}`);
    await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 45_000 });
    // Its answer takes a while: no export before the number is there.
    const asked = await holdRequests(page, `${API}/jobs/${one.id}`, "GET");
    await page.getByTestId("ed-export").click();
    await asked.held;
    await expect(page.getByTestId("export-checking")).toHaveText("Checking…");
    await expect(confirm).toBeDisabled();
    await asked.release();
    await expect(note(page)).toHaveText("Last export for this video. Watch it all the way through first.");
    await expect(page.getByTestId("export-checking")).toHaveCount(0);
    await expect(confirm).toBeEnabled();
    await expect(confirm).toHaveAccessibleDescription(/^Last export for this video\./);
    expect(await colour(note(page).locator("b"))).toBe(await orange(page));

    const none = await stub.seed("edited", { owner: user.id, renders_ok: 3 });
    await openExportSheet(page, none.id);
    await expect(note(page)).toContainText("All 3 exports used");
    await expect(confirm).toHaveCount(0);
    await expect(page.getByTestId("export-last-version")).toHaveText("Download the last version");
    await expect(sheet.getByTestId("export-quality")).toHaveCount(0);
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
    await sheet.getByTestId("export-cancel").click();
    await expect(sheet).toHaveCount(0);
  });

  test("the editor's export with an old number: the box instead of Try again, the focus on the download", PHONE, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("edited", { owner: user.id, renders_ok: 3 });
    const before = { now: true };
    await readBefore(page, job.id, before, (j) => Object.assign(j, { exports_left: 1 }));
    await openExportSheet(page, job.id);
    await expect(note(page)).toHaveAttribute("data-kind", "last");
    before.now = false;
    await page.getByTestId("export-confirm").click();
    await expect(note(page)).toHaveAttribute("data-kind", "none", { timeout: 20_000 });
    await expect(page.getByTestId("export-last-version")).toBeFocused();
    await expect(page.getByTestId("export-last-version")).toHaveAccessibleDescription(/^All 3 exports used\s*Upload the video again/);
    await expect(page.getByTestId("export-retry")).toHaveCount(0);
    expect((await stub.job(job.id))!.status).toBe("awaiting_review");
  });

  test("a timeline too long to export: the limit from the answer, on the Vorschau and in the editor", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("review_speech", { owner: user.id });
    // (The real limit is twice the upload and a minute, at most 4000 s: a
    // clip of half a minute can't be cut longer than that.)
    await page.route(`${API}/jobs/${job.id}/render`, (route) =>
      route.request().method() === "POST"
        ? route.fulfill({
            status: 400,
            contentType: "application/json",
            body: JSON.stringify({ detail: "timeline_too_long", code: "timeline_too_long", params: { max_seconds: 4000 } }),
          })
        : route.fallback(),
    );
    const why = "Your video is too long to export. The limit is 66\u00a0min. Shorten it and export again.";
    await open(page, job.id, "ready");
    await exportButton(page).click();
    await expect(page.getByTestId("preview-error")).toHaveText(why);
    // Shortening it is the way on: the editor stays open.
    await expect(again(page)).toHaveText("Fine-tune");
    await openExportSheet(page, job.id);
    await page.getByTestId("export-confirm").click();
    await expect(page.getByTestId("export-error")).toHaveText(why, { timeout: 20_000 });
    await expect(page.getByTestId("export-retry")).toHaveCount(0);
  });

  test("a small phone: what one can do stays above the tab bar, also once an export was refused", PHONE, async ({ page, stub, isMobile }) => {
    test.skip(!isMobile, "a phone's layout");
    test.setTimeout(180_000);
    const user = await member(page, stub);
    await stub.closedBeta({ CLEO_STORAGE_RULE: "on" });
    await stub.approve(user.email!);
    const fresh = await stub.seed("review_speech", { owner: user.id });
    // As production answers: the preview shows the captions, so no line
    // under the frame that they come with the export.
    await page.route(/\/jobs\/[0-9a-z]+\/doc(\?|$)/, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const res = await route.fetch();
      return route.fulfill({ response: res, json: { ...(await res.json()), caption_engine: "v2" } });
    });
    // Opened again after an export (the "edited" seed is an old project's:
    // it has no document with its captions).
    const again = async (left: number) => {
      const job = await stub.seed("review_speech", { owner: user.id });
      const keep_until = Date.now() / 1000 + 90 * DAY;
      await readBefore(page, job.id, { now: true }, (j) => Object.assign(j, { has_output: true, exports_left: left, keep_until, expires_at: keep_until }));
      return job;
    };
    const two = await again(2);
    const last = await again(1);
    const none = await again(0);
    await page.route(/\/jobs\/[0-9a-z]+\/render$/, (route) =>
      route.request().method() === "POST"
        ? route.fulfill({
            status: 400,
            contentType: "application/json",
            body: JSON.stringify({ detail: "timeline_too_long", code: "timeline_too_long", params: { max_seconds: 4000 } }),
          })
        : route.fallback(),
    );
    // The longest of the texts a phone's owner here reads, and the default.
    // 844: the whole screen of an iPhone; 659 and 553: Safari with its bars
    // there and on an iPhone SE.
    for (const lang of ["de", "en"]) {
      await page.evaluate(([key, l]) => localStorage.setItem(key, l), [LANG_KEY, lang]);
      for (const size of [{ width: 390, height: 844 }, { width: 390, height: 659 }, { width: 375, height: 553 }]) {
        await page.setViewportSize(size);
        for (const job of [fresh, two, last]) {
          await open(page, job.id, job === fresh ? "ready" : "edited");
          await expect(note(page)).toBeVisible();
          await onFirstScreen(page, "preview-title", "preview-finish", "exports-note", "preview-refine");
        }
        await open(page, none.id, "edited");
        await onFirstScreen(page, "preview-title", "exports-note", "done-download-last");
        // Shortening it is the way on: Fine-tune, under the reason.
        for (const job of [fresh, last]) {
          await open(page, job.id, job === fresh ? "ready" : "edited");
          await exportButton(page).click();
          await expect(page.getByTestId("preview-error")).toBeVisible();
          await onFirstScreen(page, "preview-finish", "preview-error", "preview-refine");
        }
      }
    }
  });

  test("the owner has no limit: no line on the Vorschau, in the export window or at Edit again", TAG, async ({ page, stub }) => {
    const owner = await signedIn(page, OWNER);
    await toured(page);
    const job = await stub.seed("edited", { owner: owner.id, renders_ok: 5 });
    await open(page, job.id, "edited");
    await expect(exportButton(page)).toHaveText("Export");
    await expect(note(page)).toHaveCount(0);
    await openExportSheet(page, job.id);
    await expect(page.getByTestId("export-confirm")).toBeEnabled();
    await expect(note(page)).toHaveCount(0);
    const done = await stub.seed("done", { owner: owner.id, renders_ok: 5 });
    await open(page, done.id, "done");
    await expect(again(page)).toHaveText("Make changes");
    await expect(again(page)).not.toHaveAttribute("aria-disabled", "true");
  });

  test("a server that doesn't know the rules yet: no line, everything as before", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const forget = (j: Record<string, unknown>) => {
      for (const k of ["exports_limit", "exports_left", "edit_until", "keep_until"]) delete j[k];
    };
    const ready = await stub.seed("review_speech", { owner: user.id });
    await readBefore(page, ready.id, { now: true }, forget);
    await open(page, ready.id, "ready");
    await expect(exportButton(page)).toHaveText("Export");
    await expect(note(page)).toHaveCount(0);
    await openExportSheet(page, ready.id);
    await expect(page.getByTestId("export-confirm")).toBeEnabled();
    await expect(note(page)).toHaveCount(0);
    const done = await stub.seed("done", { owner: user.id, renders_ok: 1 });
    await readBefore(page, done.id, { now: true }, forget);
    await open(page, done.id, "done");
    await expect(again(page)).toHaveText("Make changes");
    await expect(page.getByTestId("preview-dates")).toHaveCount(0);
  });
});

test.describe("30 days to edit, the finished video 90 days after the last export", () => {
  test.beforeEach(({ stub }) => stub.closedBeta({ CLEO_STORAGE_RULE: "on" }));

  test("Projects says the date that matters next, the video both; the last days in orange", PHONE, async ({ page, stub }) => {
    const user = await member(page, stub);
    const own = { owner: user.id };
    const fresh = await stub.seed("review_speech", { ...own, filename: "Neu.mp4", age_s: 2 * DAY });
    const soon = await stub.seed("review_speech", { ...own, filename: "Bald.mp4", age_s: daysLeft(2, 30) });
    const done = await stub.seed("done", { ...own, filename: "Fertig.mp4", age_s: 2 * DAY });
    // All its exports used: there is nothing left to edit it for.
    const used = await stub.seed("done", { ...own, filename: "Dreimal.mp4", age_s: 2 * DAY, renders_ok: 3 });
    // Exported three days after the upload; its time to edit is over, and
    // the server has taken the recording.
    const over = await stub.seed("done", {
      ...own,
      filename: "Vorbei.mp4",
      age_s: 50 * DAY,
      exported_ago_s: 47 * DAY,
      sweep: true,
    });
    expect(over.status).toBe("done");
    await page.goto("/app");
    const date = (name: string) => jobCard(page, name).getByTestId("job-card-date");
    const until = async (id: string, which: "edit_until" | "keep_until") => dayOf(page, (await stub.job(id))![which]);
    await expect(date("Neu")).toHaveText(`Edit until ${await until(fresh.id, "edit_until")}`, { timeout: 30_000 });
    await expect(date("Bald")).toHaveText("Will be deleted in 2 days. Not exported yet.");
    await expect(date("Fertig")).toHaveText(`Edit until ${await until(done.id, "edit_until")}`);
    await expect(date("Dreimal")).toHaveText(`Download until ${await until(used.id, "keep_until")}`);
    await expect(date("Vorbei")).toHaveText(`Download until ${await until(over.id, "keep_until")}`);
    expect(await colour(date("Bald"))).toBe(await orange(page));
    expect(await colour(date("Fertig"))).not.toBe(await orange(page));
    // (The rule's lines, not the ones from before it.)
    await expect(page.getByTestId("job-card-expiry")).toHaveCount(0);
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

    await open(page, soon.id, "ready");
    await expect(dates(page)).toHaveText(["Will be deleted in 2 days. Not exported yet."]);
    expect(await colour(dates(page).first())).toBe(await orange(page));
    await onFirstScreen(page, "preview-title", "preview-dates", "preview-finish", "exports-note", "preview-refine");
    // German has no room for both sentences beside the video: the line breaks
    // between them, neither is torn apart.
    await page.evaluate((key) => localStorage.setItem(key, "de"), LANG_KEY);
    await open(page, soon.id, "ready");
    await expect(dates(page)).toHaveText(["Wird in 2 Tagen gelöscht. Noch nicht exportiert."]);
    const lines = await dates(page)
      .first()
      .locator("span > span")
      .evaluateAll((all) => all.map((el) => Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight))));
    expect(lines).toEqual([1, 1]);
    await page.evaluate((key) => localStorage.setItem(key, "en"), LANG_KEY);

    await open(page, done.id, "done");
    await expect(dates(page)).toHaveText([
      `Edit until ${await until(done.id, "edit_until")}`,
      `Finished video until ${await until(done.id, "keep_until")}`,
    ]);
    await expect(page.locator("#preview-save")).toBeVisible();

    await open(page, used.id, "done");
    await expect(dates(page)).toHaveText([`Finished video until ${await until(used.id, "keep_until")}`]);
    await expect(again(page)).toContainText("All 3 exports used");

    await open(page, over.id, "done");
    await expect(dates(page)).toHaveText([`Finished video until ${await until(over.id, "keep_until")}`]);
    await expect(again(page)).toContainText(`Was possible until ${await until(over.id, "edit_until")}`);
    await expect(again(page)).toHaveAttribute("aria-disabled", "true");
    await expect(again(page)).toHaveAccessibleName(/^Make changes\s*Was possible until /);
    await expect(page.locator("#preview-save")).toBeVisible();
  });

  test("the time to edit is over: the date decides, whatever is left of the exports", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const own = { owner: user.id, age_s: EDIT_OVER };
    // Not swept yet: the server still has everything, and says 2 of 3 left.
    const done = await stub.seed("done", { ...own, exported_ago_s: 20 * DAY });
    const reopened = posts(page, done.id, "reopen");
    const answer = await stub.api.get(`/jobs/${done.id}`, { headers: { "X-Test-User": user.header } });
    expect(await answer.json()).toMatchObject({ exports_left: 2 });
    const ended = `Was possible until ${await dayOf(page, (await stub.job(done.id))!.edit_until)}`;
    await open(page, done.id, "done");
    await expect(again(page)).toContainText(ended);
    await expect(again(page)).not.toContainText("exports left");
    await again(page).click({ force: true });
    await page.waitForTimeout(500);
    expect(reopened).toEqual([]);

    // Opened again before that: what is left is its finished video. The
    // editor's address leads there too.
    const edited = await stub.seed("edited", { ...own, filename: "Offen.mp4", exported_ago_s: 20 * DAY });
    await page.goto(`/app/edit/${edited.id}`);
    await expect(page).toHaveURL(`${WEB}/app/p/${edited.id}`, { timeout: 45_000 });
    await expect(vorschau(page)).toHaveAttribute("data-state", "done");
    await expect(exportButton(page)).toHaveCount(0);
    await expect(note(page)).toHaveCount(0);
    await expect(again(page)).toContainText("Was possible until");
    await expect(page.locator("#preview-save")).toBeVisible();
    // (No length: the open timeline may be another cut than that video.)
    await expect(page.getByTestId("preview-length")).toHaveCount(0);
    // Never exported: nothing of it stays, and its page says so.
    const never = await stub.seed("review_speech", { ...own, filename: "Nie.mp4" });
    await page.goto(`/app/p/${never.id}`);
    await expect(page.getByTestId("project")).toHaveAttribute("data-status", "gone", { timeout: 45_000 });

    await page.goto("/app");
    await expect(jobCard(page, "Offen")).toHaveAttribute("data-state", "exported", { timeout: 30_000 });
    await expect(jobCard(page, "Offen").getByTestId("job-card-date")).toContainText("Download until");
    await expect(jobCard(page, "Offen").getByTestId("job-card-meta")).not.toHaveText(/\d:\d\d/);
    await page.getByTestId("projects-expired").locator("summary").click();
    await expect(jobCard(page, "Nie")).toHaveAttribute("data-state", "expired");
    await expect(jobCard(page, "Nie").getByTestId("job-card-date")).toHaveCount(0);
  });

  test("its time to edit ends while the page is open: Export gets the server's no, then the page as it is now", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("edited", { owner: user.id, age_s: EDIT_OVER, exported_ago_s: 20 * DAY });
    const before = { now: true };
    await readBefore(page, job.id, before, (j) => Object.assign(j, { edit_until: Date.now() / 1000 + 60 }));
    await open(page, job.id, "edited");
    await expect(dates(page).first()).toHaveText(/^(Last day to edit|1 day left to edit)$/);
    before.now = false;
    const answered = page.waitForResponse((r) => r.request().method() === "POST" && r.url() === `${API}/jobs/${job.id}/render`);
    await exportButton(page).click();
    const answer = await answered;
    expect(answer.status()).toBe(410);
    expect(await answer.json()).toMatchObject({ code: "media_expired" });
    await expect(vorschau(page)).toHaveAttribute("data-state", "done");
    await expect(again(page)).toContainText("Was possible until");
  });

  test("the editor left open past the last day: its export window says so, and offers the finished video", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("edited", { owner: user.id, age_s: EDIT_OVER, exported_ago_s: 20 * DAY });
    const answer = await stub.api.get(`/jobs/${job.id}`, { headers: { "X-Test-User": user.header } });
    expect(await answer.json()).toMatchObject({ exports_left: 2 });
    const before = { now: true };
    await readBefore(page, job.id, before, (j) => Object.assign(j, { edit_until: Date.now() / 1000 + 60 }));
    const rendered = posts(page, job.id, "render");
    await page.goto(`/app/edit/${job.id}`);
    await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 45_000 });
    before.now = false;
    await page.getByTestId("ed-export").click();
    await expect(page.getByTestId("export-over")).toHaveText("This project can't be edited any more. Please upload the video again.");
    await expect(note(page)).toHaveCount(0);
    await expect(page.getByTestId("export-confirm")).toHaveCount(0);
    await expect(page.getByTestId("export-last-version")).toHaveText("Download the last version");
    expect(rendered).toEqual([]);
    await page.getByTestId("export-cancel").click();

    // Refused with the window open: the same, no Try again.
    before.now = true;
    await page.getByTestId("ed-export").click();
    await expect(note(page)).toHaveText("2 of 3 exports left");
    before.now = false;
    await page.getByTestId("export-confirm").click();
    await expect(page.getByTestId("export-over")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByTestId("export-retry")).toHaveCount(0);
    await expect(page.getByTestId("export-last-version")).toBeFocused();
  });

  test("a finished video that is missing: the page says so, with no download and no date for one", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const job = await stub.seed("done", { owner: user.id, filename: "Weg.mp4", age_s: 2 * DAY, video: false });
    const s = (await stub.job(job.id))!;
    expect(s.keep_until).toBeTruthy();
    await open(page, job.id, "done");
    await expect(page.getByTestId("done-video-missing")).toHaveText(
      "The finished video is no longer available. Use “Make changes” to export it once more.",
    );
    for (const id of ["done-download", "done-share", "done-platforms"]) await expect(page.getByTestId(id)).toHaveCount(0);
    await expect(dates(page)).toHaveText([`Edit until ${await dayOf(page, s.edit_until)}`]);
    // It can still be made anew.
    await expect(again(page)).toContainText("2 of 3 exports left");
    await expect(again(page)).not.toHaveAttribute("aria-disabled", "true");
    // With no export left there is no such way.
    const used = await stub.seed("done", { owner: user.id, filename: "Alle.mp4", age_s: 2 * DAY, renders_ok: 3, video: false });
    await open(page, used.id, "done");
    await expect(page.getByTestId("done-video-missing")).toHaveText("The finished video is no longer available.");
    await page.goto("/app");
    await expect(jobCard(page, "Weg").getByTestId("job-card-date")).toHaveText(`Edit until ${await dayOf(page, s.edit_until)}`, {
      timeout: 30_000,
    });
  });

  test("Settings and an emptied Projects page name the rule's days", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    await page.goto("/app/settings");
    await expect(page.getByTestId("settings-data-edit")).toHaveText(
      /30 days to edit\s*From the upload\. Then we delete the recording and everything you haven't exported\./,
      { timeout: 30_000 },
    );
    await expect(page.getByTestId("settings-data-videos")).toHaveText(
      /Finished videos: 90 days\s*From the last export\. Until then you can download them\./,
    );
    await expect(page.getByTestId("settings-data-retention")).toHaveCount(0);

    // (The account still lists it: the sweep comes a day and a half later.)
    await stub.seed("review_speech", { owner: user.id, filename: "alt.mp4", age_s: EDIT_OVER });
    await page.goto("/app");
    const empty = page.getByTestId("projects-all-expired");
    await expect(empty).toContainText("Your projects were deleted", { timeout: 30_000 });
    await expect(empty).toContainText("30 days");
    await expect(empty).toContainText("90 days");
    await expect(page.getByRole("main")).not.toContainText("14 days");
  });

  test("the old projects page, finished videos only: how long each one stays", TAG, async ({ page, stub }) => {
    const user = await member(page, stub);
    const own = { owner: user.id };
    const done = await stub.seed("done", { ...own, filename: "Fertig.mp4", age_s: 2 * DAY });
    await stub.seed("done", { ...own, filename: "Bald.mp4", age_s: 100 * DAY, exported_ago_s: daysLeft(3, 90) });
    await page.goto("/app/library?editor=v1");
    const expiry = (name: string) => page.getByTestId("library-card").filter({ hasText: name }).getByTestId("library-card-expiry");
    await expect(expiry("Fertig.mp4")).toHaveText(`Download until ${await dayOf(page, (await stub.job(done.id))!.keep_until)}`, {
      timeout: 30_000,
    });
    await expect(expiry("Bald.mp4")).toHaveText("Will be deleted in 3 days.");
    expect(await colour(expiry("Bald.mp4"))).toBe(await orange(page));
  });
});

test("the storage rule off: no new line anywhere, Settings as before", TAG, async ({ page, stub }) => {
  await stub.closedBeta();
  const user = await member(page, stub);
  const done = await stub.seed("done", { owner: user.id, filename: "Fertig.mp4", age_s: 40 * DAY });
  await page.goto("/app");
  await expect(jobCard(page, "Fertig")).toHaveAttribute("data-state", "exported", { timeout: 30_000 });
  await expect(page.getByTestId("job-card-date")).toHaveCount(0);
  await open(page, done.id, "done");
  await expect(page.getByTestId("preview-dates")).toHaveCount(0);
  // (The exports' rule is another one, and holds.)
  await expect(again(page)).toContainText("2 of 3 exports left");
  await expect(again(page)).not.toHaveAttribute("aria-disabled", "true");
  await page.goto("/app/settings");
  await expect(page.getByTestId("settings-data-retention")).toContainText("Deleted after 14 days", { timeout: 30_000 });
  await expect(page.getByTestId("settings-data-edit")).toHaveCount(0);
});
