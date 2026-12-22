/**
 * UX11: export, Done view, re-edit, instant export (PLAN_TECH §UX11
 * "export-done.spec.ts"). UX11's screens belong to the v2 editor opt-in
 * (useEditorV2).
 *
 * Flag-off build: the v1 export flow is unchanged — the v1 Done screen,
 * Apply & render back to the dashboard (also when a speculative render
 * makes the export instant on the server).
 *
 * Editor-v2 build (@editor-v2): the Vorschau of a finished project (PR2,
 * plan D11, D21; "Exportiert") — one download per distinct file (the main
 * one, the others in the list of quick actions), SRT / VTT, the post text
 * saved, Share on a phone whose browser can share the file (an iPhone, an
 * Android phone within 50 MiB; else Download), the survey from the 2nd
 * export seen in a tab (page memory only) — Edit again → export again with the previous export
 * downloadable meanwhile; the editor's export (localized stage)
 * hands over to the Vorschau's "Exportiert" screen once done (announced,
 * Teilen / Herunterladen focused; Teilen on a phone fetched ahead and
 * shared once); failures stay in the sheet; the instant export hands
 * over too.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { ACTIVE_JOBS, card, job, jobCard, JOBS, openWithStorage, readStorage } from "./support/app";
import { API, WEB } from "./support/env";
import {
  ANDROID_UA,
  fakeShareSheet,
  IPHONE_UA,
  listPrimaryAs,
  noShareSheet,
  openVorschau,
  sharedFiles,
  sharedOnce,
  tapDownload,
  tapStillActive,
  TOUR_DONE,
  vorschau,
} from "./support/vorschau";

const V2 = { tag: "@editor-v2" };

// What older builds kept for the survey (lib/retiredStorage removes it).
const OLD_SURVEY_LOG = "cleocuts.exports.v1";

type Downloads = { downloads: { format: string; bytes: number | null }[] };

async function jobJson(page: Page, id: string): Promise<Record<string, unknown> & Downloads> {
  const r = await page.request.get(`${API}/jobs/${id}`);
  expect(r.ok()).toBeTruthy();
  return r.json();
}

async function openV2(page: Page, jobId: string) {
  await openWithStorage(page, `/app/edit/${jobId}`, TOUR_DONE);
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 30_000 });
}

test.describe("v1 export flow unchanged (flag off)", () => {
  test("a finished project shows the v1 Done screen, no re-edit", async ({ page, stub }) => {
    const job = await stub.seed("done");
    await openWithStorage(page, `/app/p/${job.id}`);
    await expect(page.getByTestId("project")).toHaveAttribute("data-status", "done", { timeout: 30_000 });
    await expect(page.getByText("Ready to post")).toBeVisible();
    await expect(page.getByRole("link", { name: /Download primary/ })).toBeVisible();
    await expect(page.getByTestId("done-view")).toHaveCount(0);
    await expect(page.getByTestId("done-edit-again")).toHaveCount(0);
  });

  test("Apply & render goes back to the dashboard and renders as before", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { spec: "ready" });
    await openWithStorage(page, "/app", { [ACTIVE_JOBS]: [card(job.id, "reviewing", "instant.mp4")] });
    await page.goto(`/app/edit/${job.id}`);
    await expect(page.getByTestId("apply-render")).toBeVisible({ timeout: 45_000 });
    await expect(page.getByTestId("reedit-banner")).toHaveCount(0);
    await page.getByTestId("apply-render").click();
    await expect(page.getByTestId("dashboard")).toBeVisible();
    // A v1 export (no "client": "v2") never takes the speculative render:
    // it renders, exactly as before UX11.
    await expect.poll(async () => (await stub.job(job.id))!.status, { timeout: 30_000 }).toBe("done");
    const j = (await stub.job(job.id))!;
    expect(j.spec_status).toBe("stale");
    expect(j.renders_ok).toBe(1);
  });
});

test.describe("the Vorschau of a finished video (editor v2)", V2, () => {
  test("Download, SRT / VTT, post text, bonus clips all in view, Edit again → export again", async ({ page, stub }) => {
    // (the download path on a phone too, whatever this Chromium can share)
    await noShareSheet(page);
    const job = await stub.seed("done", { render_seconds: 3 });
    await openWithStorage(page, `/app/p/${job.id}`, TOUR_DONE);
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    await expect(page.getByTestId("preview-frame")).toHaveAttribute("data-video", "export");

    // One download per distinct file: the main one under the video, the
    // others in the list of quick actions; post text and bonus clips
    // under it, nothing folded.
    const { downloads } = await jobJson(page, job.id);
    await expect(page.getByTestId("done-download")).toHaveCount(downloads.length);
    const main = page.getByTestId("done-download").first();
    await expect(main).toHaveText("Download");
    expect(await main.getAttribute("href")).toContain(`/jobs/${job.id}/download?format=primary`);
    await expect(page.getByTestId("preview-more")).toHaveCount(0);
    await expect(page.getByTestId("done-post")).toBeVisible();
    await expect(page.getByTestId("done-hooks")).toBeVisible();
    await expect(page.getByTestId("done-srt")).toBeVisible();

    // The export's captions as files, in output time.
    const srt = await page.request.get((await page.getByTestId("done-srt").getAttribute("href"))!);
    expect(srt.ok()).toBeTruthy();
    expect(await srt.text()).toMatch(/^1\n\d\d:\d\d:\d\d,\d{3} --> /);
    expect(srt.headers()["content-disposition"]).toContain("_cleocuts.srt");
    const vtt = await page.request.get((await page.getByTestId("done-vtt").getAttribute("href"))!);
    expect(await vtt.text()).toMatch(/^WEBVTT\n\n\d\d:\d\d:\d\d\.\d{3} --> /);

    // The post text: edited, saved on blur.
    const post = page.getByTestId("done-post");
    await expect(post).toHaveValue(/3 mistakes/);
    await post.fill("Mein eigener Text #ux11");
    await post.blur();
    await expect(page.getByTestId("done-post-state")).toHaveText("Saved");
    await expect.poll(async () => (await stub.job(job.id))!.social_caption_edited).toBe("Mein eigener Text #ux11");
    await expect(page.getByTestId("done-tip")).toBeVisible();

    // Edit again → reopened (POST /reopen), the editor with the re-edit note.
    await expect(page.getByTestId("preview-refine")).toHaveText("Edit again");
    await page.getByTestId("preview-refine").click();
    await expect(page).toHaveURL(`${WEB}/app/edit/${job.id}`);
    await expect(page.getByTestId("ed-reedit")).toBeVisible({ timeout: 45_000 });
    const before = (await stub.job(job.id))!;
    expect(before.status).toBe("awaiting_review");
    expect(before.renders_ok).toBe(1);

    await page.getByTestId("ed-export").click();
    await page.getByTestId("export-confirm").click();
    const sheet = page.getByTestId("export-sheet");
    await expect(sheet).toHaveAttribute("data-phase", /saving|rendering/);
    // The previous export stays downloadable while the new one renders.
    const old = await page.request.get(`${API}/jobs/${job.id}/download`, { maxRedirects: 0 });
    expect([200, 307]).toContain(old.status());
    // Done: back to the Vorschau it was opened from (its "Exportiert" screen).
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`, { timeout: 60_000 });
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    const after = (await stub.job(job.id))!;
    expect(after.renders_ok).toBe(2);
    expect(after.output_keys.primary).not.toBe(before.output_keys.primary);
    await expect(page.getByTestId("done-post")).toHaveValue("Mein eigener Text #ux11");
  });

  test("the survey asks from the 2nd export seen in a tab on, once; nothing of it is kept", async ({ page, stub }) => {
    const a = await stub.seed("done", { filename: "erstes.mp4" });
    const b = await stub.seed("done", { filename: "zweites.mp4" });
    const c = await stub.seed("done", { filename: "drittes.mp4" });
    // The log older builds kept on the device goes.
    await openWithStorage(page, `/app/p/${a.id}`, {
      [JOBS]: [job(a.id, "erstes.mp4"), job(b.id, "zweites.mp4"), job(c.id, "drittes.mp4")],
      [OLD_SURVEY_LOG]: { seen: ["earlier:1"], lastSurvey: 0 },
    });
    // The tip mounts with the survey and their effects run in one pass:
    // once the tip shows, the survey has decided.
    const decided = async () => {
      await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
      await expect(page.getByTestId("done-tip")).toBeVisible();
    };
    // Through Projects, no reload: the same page counts on.
    const openProject = async (filename: string, id: string) => {
      await page.getByRole("navigation", { name: "Main menu" }).locator('a[href="/app"]').click();
      await jobCard(page, filename).getByTestId("job-card-open").click();
      await expect(page).toHaveURL(`${WEB}/app/p/${id}`);
      await decided();
    };
    await decided();
    await expect(page.getByTestId("done-survey")).toHaveCount(0);
    await expect.poll(() => readStorage(page, OLD_SURVEY_LOG)).toBeNull();
    // The 2nd export seen in this tab asks.
    await openProject("zweites.mp4", b.id);
    await expect(page.getByTestId("done-survey")).toBeVisible();
    const answers: unknown[] = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && r.url() === `${API}/feedback`) answers.push(r.postDataJSON());
    });
    await page.getByTestId("done-survey-yes").click();
    await page.getByRole("textbox", { name: "What did you change? (optional)" }).fill("music");
    await page.getByTestId("done-survey-send").click();
    await expect(page.getByTestId("done-survey")).toContainText("Thanks");
    await expect.poll(() => answers).toEqual([{ kind: "post_export", job_id: b.id, answer: "yes", text: "music" }]);
    // Answered: not again in this tab.
    await openProject("erstes.mp4", a.id);
    await expect(page.getByTestId("done-survey")).toHaveCount(0);
    // A reload starts over. The exports seen were not kept: the first one
    // after it doesn't ask. Nor was the answer, wherever it could live: the
    // 2nd export seen after the reload asks again.
    await page.reload();
    await decided();
    await expect(page.getByTestId("done-survey")).toHaveCount(0);
    await openProject("drittes.mp4", c.id);
    await expect(page.getByTestId("done-survey-yes")).toBeVisible();
    const kept = await page.evaluate(() => [
      ...Object.keys(localStorage).filter((k) => /export|survey/i.test(k)),
      // (cleocuts.exporting.<id> there is the export a tab started.)
      ...Object.keys(sessionStorage).filter((k) => /survey|exports\.v1/i.test(k)),
      ...document.cookie.split(";").filter((kv) => /survey|export/i.test(kv)),
    ]);
    expect(kept).toEqual([]);
  });

  test.describe("on an iPhone", () => {
    test.use({ userAgent: IPHONE_UA });
    test("Share: the first tap fetches the file, the share sheet gets it from that tap", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      await tapStillActive(page, true);
      const job = await stub.seed("done");
      await openWithStorage(page, `/app/p/${job.id}`);
      const save = page.getByTestId("done-share");
      await expect(save).toHaveText("Share", { timeout: 30_000 });
      // Exported before this visit: nothing fetched until the tap (D21).
      await expect(save).toHaveAttribute("data-state", "idle");
      await save.click();
      // Fetched, and shared from that one tap.
      await expect(save).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
      await sharedOnce(page, "tiktok_3_mistakes_final_cleocuts_9x16.mp4");
    });

    test("Share after a slow fetch: nothing shared without a tap, the next tap shares it", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      await tapStillActive(page, false);
      const job = await stub.seed("done");
      await openWithStorage(page, `/app/p/${job.id}`);
      const save = page.getByTestId("done-share");
      await expect(save).toHaveAttribute("data-state", "idle", { timeout: 30_000 });
      await save.click();
      await expect(save).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
      await page.waitForTimeout(1000);
      expect(await sharedFiles(page)).toEqual([]);
      await save.click();
      await sharedOnce(page, "tiktok_3_mistakes_final_cleocuts_9x16.mp4");
    });

    test("Share of an export finished during the visit: fetched ahead, the first tap shares it", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      const job = await stub.seed("review_speech", { render_seconds: 1 });
      let fetched = 0;
      page.on("request", (r) => {
        if (r.url().startsWith(`${API}/jobs/${job.id}/download`)) fetched++;
      });
      await openVorschau(page, job.id);
      await page.getByTestId("preview-finish").click();
      await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 60_000 });
      // Finished while the page was open: fetched before any tap (D21).
      const save = page.getByTestId("done-share");
      await expect(save).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
      const ahead = fetched;
      expect(ahead).toBeGreaterThan(0);
      expect(await sharedFiles(page)).toEqual([]);
      // Shared inside the tap itself, the file fetched ahead.
      await save.click();
      await sharedOnce(page, "tiktok_3_mistakes_cleocuts_9x16.mp4");
      expect(fetched).toBe(ahead);
    });
  });

  test.describe(() => {
    // Android also where the phone project is an iPhone (a WebKit run)
    test.use({ userAgent: ANDROID_UA });
    // (Before the "Exportiert" screen Android always downloaded; the
    // owner's plan shares on every phone that can share the file.)
    test("Android: Share for a file within 50 MiB", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      await tapStillActive(page, true);
      const job = await stub.seed("done");
      await openWithStorage(page, `/app/p/${job.id}`);
      await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
      const share = page.getByTestId("done-share");
      await expect(share).toHaveText("Share");
      await share.click();
      await sharedOnce(page, "tiktok_3_mistakes_final_cleocuts_9x16.mp4");
    });

    test("Android: a file over 50 MiB is a plain Download, nothing fetched", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      const job = await stub.seed("done");
      await listPrimaryAs(page, job.id, 60 * 1024 * 1024);
      let fetched = 0;
      page.on("request", (r) => {
        if (r.url().startsWith(`${API}/jobs/${job.id}/download`)) fetched++;
      });
      await openWithStorage(page, `/app/p/${job.id}`);
      await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
      const main = page.getByTestId("done-download").first();
      await expect(main).toHaveText("Download");
      await expect(page.getByTestId("done-share")).toHaveCount(0);
      await page.waitForTimeout(1_000);
      expect(fetched).toBe(0);
      expect(await tapDownload(page, main)).toBe("tiktok_3_mistakes_final_cleocuts_9x16.mp4");
      expect(await sharedFiles(page)).toEqual([]);
    });
  });
});

// Changed on purpose (Commit C of the "Exportiert" screen): the sheet no
// longer has a Done view of its own; once done the editor hands over to
// the Vorschau's "Exportiert" screen, so these tests follow it there.
test.describe("export sheet (editor v2)", V2, () => {
  test("one video, one length: its row on Projects, the Vorschau, the export window", async ({ page, stub }) => {
    // 28.6 s of clips: the seconds rounded down, wherever the length stands.
    const { id } = await stub.seed("review_speech");
    await openWithStorage(page, "/app", { ...TOUR_DONE, [JOBS]: [job(id, "laenge.mp4")] });
    await expect(jobCard(page, "laenge").getByTestId("job-card-meta")).toContainText("0:28", { timeout: 30_000 });
    await page.goto(`/app/p/${id}`);
    await expect(page.getByTestId("preview-length")).toHaveText("0:28", { timeout: 45_000 });
    await page.getByTestId("preview-refine").click();
    await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 45_000 });
    await page.getByTestId("ed-export").click();
    await expect(page.getByTestId("export-summary")).toHaveText("9:16 · 0:28");
    // (The Vorschau's quality choice looks the same in the editor, whose
    // buttons are aligned as the text around them.)
    await expect(page.getByTestId("export-quality-720")).toHaveCSS("text-align", "center");
  });

  test("Export: no line where no limit holds, the stage, then the Exportiert screen in the editor's place; Edit again from there", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { render_seconds: 4 });
    await openV2(page, job.id);
    await page.getByTestId("ed-export").click();
    const sheet = page.getByTestId("export-sheet");
    await expect(sheet).toHaveAttribute("data-phase", "confirm");
    await expect(page.getByTestId("export-summary")).toHaveText("9:16 · 0:28");
    // Accounts off: no limit, so no line about exports and no waiting for one.
    await expect(page.getByTestId("export-confirm")).toBeEnabled();
    await expect(page.getByTestId("exports-note")).toHaveCount(0);
    await expect(page.getByTestId("export-checking")).toHaveCount(0);
    await page.getByTestId("export-confirm").click();
    await expect(page.getByTestId("export-stage")).toContainText(/Saving|Starting|Preparing|Exporting|Finishing/, {
      timeout: 20_000,
    });
    expect(new URL(page.url()).pathname).toBe(`/app/edit/${job.id}`);
    // Done: the Vorschau, said once it is there, the focus on its Teilen / Herunterladen.
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`, { timeout: 60_000 });
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    await expect(page.getByTestId("preview-announce")).toHaveText("Your video is ready");
    await expect(page.locator("#preview-save")).toBeFocused();
    expect((await stub.job(job.id))!.renders_ok).toBe(1);

    // Edit again from its list → the editor; export again: the previous
    // export is mentioned, then replaced, and the editor goes back.
    await expect(page.getByTestId("preview-refine")).toHaveText("Edit again");
    await page.getByTestId("preview-refine").click();
    await expect(page.getByTestId("ed-reedit")).toBeVisible({ timeout: 45_000 });
    await expect(page.getByTestId("export-sheet")).toHaveCount(0);
    expect((await stub.job(job.id))!.status).toBe("awaiting_review");
    await page.getByTestId("ed-export").click();
    await expect(sheet).toContainText("Your previous export stays available");
    await page.getByTestId("export-confirm").click();
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`, { timeout: 60_000 });
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    expect((await stub.job(job.id))!.renders_ok).toBe(2);
  });

  test("phones: Teilen on the Exportiert screen shares the export the editor handed over, fetched ahead, once", async ({
    page,
    stub,
  }, info) => {
    test.skip(info.project.name !== "pixel7", "phones only");
    await fakeShareSheet(page);
    const job = await stub.seed("review_speech", { render_seconds: 1 });
    await openV2(page, job.id);
    await page.getByTestId("ed-export").click();
    await page.getByTestId("export-confirm").click();
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`, { timeout: 60_000 });
    const share = page.getByTestId("done-share");
    await expect(share).toHaveText("Share", { timeout: 30_000 });
    // Handed over: fetched ahead, no tap needed.
    await expect(share).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
    expect(await sharedFiles(page)).toEqual([]);
    await share.click();
    await sharedOnce(page, "tiktok_3_mistakes_cleocuts_9x16.mp4");
  });

  test("a failed export says why and tries again", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { render: "fail", render_seconds: 1 });
    await openV2(page, job.id);
    await page.getByTestId("ed-export").click();
    await page.getByTestId("export-confirm").click();
    const sheet = page.getByTestId("export-sheet");
    await expect(sheet).toHaveAttribute("data-phase", "failed", { timeout: 45_000 });
    await expect(sheet).toContainText("Export failed");
    await expect(page.getByTestId("export-error")).toHaveText("Your edits are saved.");
    await page.getByTestId("export-retry").click();
    await expect(sheet).toHaveAttribute("data-phase", "failed", { timeout: 45_000 });
    await expect(page.getByTestId("export-error")).toContainText("failed again");
  });

  test("no edits + speculative render ready → the Exportiert screen at once", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { spec: "ready" });
    await openV2(page, job.id);
    await page.getByTestId("ed-export").click();
    await expect(page.getByTestId("export-sheet")).toHaveAttribute("data-phase", "confirm");
    await expect(page.getByTestId("exports-note")).toHaveCount(0); // (accounts off: no limit)
    await page.getByTestId("export-confirm").click();
    // Instant: the same hand-off, at once.
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`, { timeout: 15_000 });
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    await expect(page.getByTestId("preview-announce")).toHaveText("Your video is ready");
    const j = (await stub.job(job.id))!;
    expect(j.spec_status).toBe("promoted");
    expect(j.renders_ok).toBe(0);
  });
});
