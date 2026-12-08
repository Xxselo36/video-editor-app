/**
 * The screen after an export ("Exportiert", the Vorschau's done state,
 * PreviewScreen + done/platforms.ts): "Teilen auf" with TikTok,
 * Instagram, YouTube, WhatsApp and Andere.
 *
 *   share     a phone whose browser can share the file: a tile copies the
 *             post text as the field holds it, then the share sheet gets
 *             the file (the copy strictly first, in the same tap)
 *   download  a phone that can't: a tile copies and downloads the file,
 *             once per export (a later tile, or one after the big
 *             Herunterladen, only copies); an iPhone's only copies and,
 *             with no text, says so
 *   tablet    an iPad in landscape: the computer's layout, the phone's
 *             five tiles, inside the column
 *   desktop   a tile is a link to the upload page in a new tab; the first
 *             one of an export downloads the file too, never twice
 *   hand-off  the editor's export lands here once done, in the editor's
 *             place in the history (Back never shows the editor of a
 *             done project); said once it is there, the focus on
 *             Herunterladen / Teilen; a later visit takes no focus
 *
 * No test leaves the machine: the upload pages are answered here.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { openWithStorage } from "./support/app";
import { WEB } from "./support/env";
import {
  ANDROID_UA,
  clipboardLog,
  fakeClipboard,
  fakeShareSheet,
  IPHONE_UA,
  noShareSheet,
  openVorschau,
  tapStillActive,
  TOUR_DONE,
  vorschau,
} from "./support/vorschau";

const V2 = { tag: "@editor-v2" };
const NAME = "tiktok_3_mistakes_final_cleocuts_9x16.mp4";
const ORDER = ["tiktok", "instagram", "youtube", "whatsapp", "other"];
const IPAD_UA =
  "Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1";

const tiles = (page: Page) => page.getByTestId("done-platform");
const tile = (page: Page, platform: string) => page.locator(`[data-testid="done-platform"][data-platform="${platform}"]`);
const platformsOf = (page: Page) => tiles(page).evaluateAll((els) => els.map((el) => el.getAttribute("data-platform")));

/** The upload pages, answered here. */
async function uploadPagesHere(page: Page) {
  await page
    .context()
    .route(/^https:\/\/(www\.tiktok|www\.instagram|www\.youtube|web\.whatsapp)\.com\//, (r) => r.fulfill({ body: "ok", contentType: "text/plain" }));
}

test.describe("Exported: the platform row", V2, () => {
  test.describe(() => {
    test.use({ userAgent: IPHONE_UA });
    test(
      "iPhone: a platform copies the post text, then the share sheet gets the file",
      { tag: ["@editor-v2", "@safari"] },
      async ({ page, stub }, info) => {
        test.skip(info.project.name === "desktop", "the phone projects");
        await fakeClipboard(page);
        await fakeShareSheet(page);
        await tapStillActive(page, true);
        const job = await stub.seed("done");
        const downloads: string[] = [];
        page.on("download", (d) => downloads.push(d.suggestedFilename()));
        await openVorschau(page, job.id);
        await expect(vorschau(page)).toHaveAttribute("data-state", "done");
        // The top bar: ✓ Exported, then ⋯ and Done at its end.
        const bar = page.getByTestId("topbar");
        await expect(bar).toContainText("Exported");
        await expect(bar.getByTestId("done-close")).toHaveText("Done");
        expect(
          await bar.evaluate((el) =>
            [...el.querySelectorAll('[data-testid="job-card-menu"], [data-testid="done-close"]')].map((n) => n.getAttribute("data-testid")),
          ),
        ).toEqual(["job-card-menu", "done-close"]);
        await expect(page.getByTestId("done-header")).toHaveCount(0);
        await expect(page.getByTestId("done-share")).toHaveText("Share");
        await expect(tiles(page)).toHaveCount(5);
        expect(await platformsOf(page)).toEqual(ORDER);
        await expect(tile(page, "tiktok")).toHaveAccessibleName("Share to TikTok");
        await expect(tile(page, "youtube")).toHaveAccessibleName("Share to YouTube Shorts");
        await expect(tile(page, "youtube")).toHaveText("YouTube");
        await expect(tile(page, "other")).toHaveAccessibleName("Other apps");
        await expect(page.getByTestId("done-hint")).toHaveText("");
        // The post text as the field holds it, not yet saved.
        const post = page.getByTestId("done-post");
        const text = `${await post.inputValue()} #mine`;
        await post.fill(text);
        await tile(page, "tiktok").click();
        // Copied first, then the file to the share sheet.
        await expect.poll(() => clipboardLog(page), { timeout: 30_000 }).toEqual([`copy:${text}`, `share:${NAME}`]);
        await expect(page.getByTestId("done-hint")).toHaveText("Text copied. Now pick TikTok.");
        // (the tap took the focus from the field: it saved the text)
        await expect(page.getByTestId("done-post-state")).toHaveText("Saved");
        await page.waitForTimeout(500);
        expect(downloads).toEqual([]);
        await bar.getByTestId("done-close").click();
        await expect(page).toHaveURL(`${WEB}/app`);
      },
    );

    test(
      "iPhone that can't share the file, a video without post text: a platform says why nothing came and where the video is",
      { tag: ["@editor-v2", "@safari"] },
      async ({ page, stub }, info) => {
        test.skip(info.project.name === "desktop", "the phone projects");
        await noShareSheet(page);
        await fakeClipboard(page);
        const land = await stub.seed("done_land");
        const downloads: string[] = [];
        page.on("download", (d) => downloads.push(d.suggestedFilename()));
        await openVorschau(page, land.id);
        await expect(vorschau(page)).toHaveAttribute("data-state", "done");
        await expect(page.locator("#preview-save")).toHaveText("Download");
        expect(await platformsOf(page)).toEqual(ORDER.slice(0, 4));
        // (an iPhone's tile only copies: a download lands in Files, where the apps don't look)
        await tile(page, "whatsapp").click();
        await expect(page.getByTestId("done-hint")).toHaveText("No text to copy. Download saves the video to Files.");
        await page.waitForTimeout(800);
        expect(downloads).toEqual([]);
        expect(await clipboardLog(page)).toEqual([]);
      },
    );
  });

  test.describe(() => {
    // Android also where the phone project is an iPhone
    test.use({ userAgent: ANDROID_UA });

    test("a phone without file sharing: a platform copies the text and downloads the video", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await noShareSheet(page);
      await fakeClipboard(page);
      const job = await stub.seed("done");
      await openVorschau(page, job.id);
      await expect(vorschau(page)).toHaveAttribute("data-state", "done");
      await expect(page.getByTestId("done-share")).toHaveCount(0);
      const main = page.locator("#preview-save");
      await expect(main).toHaveText("Download");
      await expect(main).toHaveAttribute("data-testid", "done-download");
      // No share sheet: no "Other".
      expect(await platformsOf(page)).toEqual(ORDER.slice(0, 4));
      const hint = page.getByTestId("done-hint");
      const downloads: string[] = [];
      page.on("download", (d) => downloads.push(d.suggestedFilename()));
      const post = await page.getByTestId("done-post").inputValue();
      const [file] = await Promise.all([page.waitForEvent("download"), tile(page, "instagram").click()]);
      expect(file.suggestedFilename()).toBe(NAME);
      await expect.poll(() => clipboardLog(page)).toEqual([`copy:${post}`]);
      await expect(hint).toHaveText("Text copied, video downloading. Then open Instagram and upload it there.");
      // A second platform: the video came already (50 to 120 MB on mobile
      // data, and a "video (1).mp4"): it only copies, and says so.
      await tile(page, "tiktok").click();
      await expect.poll(() => clipboardLog(page)).toEqual([`copy:${post}`, `copy:${post}`]);
      await expect(hint).toHaveText("Copied");
      await page.waitForTimeout(1_500);
      expect(downloads).toEqual([NAME]);

      // Downloaded with the big button first: two platforms then only copy.
      downloads.length = 0;
      await openVorschau(page, job.id);
      await Promise.all([page.waitForEvent("download"), page.locator("#preview-save").click()]);
      await tile(page, "tiktok").click();
      await expect(hint).toHaveText("Copied");
      await tile(page, "instagram").click();
      await expect.poll(() => clipboardLog(page)).toEqual([`copy:${post}`, `copy:${post}`]);
      await page.waitForTimeout(1_500);
      expect(downloads).toEqual([NAME]);

      // No post text: nothing copied; a second platform says where the video is.
      downloads.length = 0;
      const land = await stub.seed("done_land");
      await openVorschau(page, land.id);
      await expect(vorschau(page)).toHaveAttribute("data-state", "done");
      await Promise.all([page.waitForEvent("download"), tile(page, "whatsapp").click()]);
      await expect(hint).toHaveText("Downloading the video. Then open WhatsApp and upload it there.");
      await tile(page, "youtube").click();
      await expect(hint).toHaveText("The video is already in your downloads. Then open YouTube and upload it there.");
      await page.waitForTimeout(1_500);
      expect(downloads).toHaveLength(1);
      expect(await clipboardLog(page)).toEqual([]);
    });

    test("Android with a share sheet, a file within 50 MiB: Other copies the text, then shares", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeClipboard(page);
      await fakeShareSheet(page);
      await tapStillActive(page, true);
      const job = await stub.seed("done");
      await openVorschau(page, job.id);
      await expect(page.getByTestId("done-share")).toHaveText("Share");
      expect(await platformsOf(page)).toEqual(ORDER);
      const post = await page.getByTestId("done-post").inputValue();
      await tile(page, "other").click();
      await expect.poll(() => clipboardLog(page), { timeout: 30_000 }).toEqual([`copy:${post}`, `share:${NAME}`]);
      await expect(page.getByTestId("done-hint")).toHaveText("Text copied. Now pick an app.");
    });

    // Review R6: at 320 px "Instagram YouTube WhatsApp" ran together (3.5 px apart).
    test("320 px, five tiles: each label 6 px or more from the next", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      await page.setViewportSize({ width: 320, height: 640 });
      const job = await stub.seed("done");
      await openVorschau(page, job.id);
      await expect(page.getByTestId("done-share")).toHaveText("Share");
      expect(await platformsOf(page)).toEqual(ORDER);
      const labels = await tiles(page).evaluateAll((els) =>
        els.map((el) => {
          const r = (el.lastElementChild as HTMLElement).getBoundingClientRect();
          return { text: el.textContent ?? "", left: r.left, right: r.right };
        }),
      );
      for (let i = 1; i < labels.length; i++)
        expect(labels[i].left - labels[i - 1].right, `${labels[i - 1].text} | ${labels[i].text}`).toBeGreaterThanOrEqual(6);
    });
  });

  test.describe(() => {
    test.use({ userAgent: IPAD_UA, hasTouch: true, viewport: { width: 1180, height: 820 } });
    test("an iPad in landscape: the computer's layout, five tiles to share within the column", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "desktop", "a tablet's width");
      await fakeShareSheet(page);
      const job = await stub.seed("done");
      await openVorschau(page, job.id);
      await expect(vorschau(page)).toHaveAttribute("data-state", "done");
      await expect(page.getByTestId("done-header")).toBeVisible();
      await expect(page.locator("#preview-save")).toHaveAttribute("data-testid", "done-share");
      expect(await platformsOf(page)).toEqual(ORDER);
      for (const width of [1180, 1024]) {
        await page.setViewportSize({ width, height: width === 1180 ? 820 : 768 });
        const save = (await page.locator("#preview-save").boundingBox())!;
        const first = (await tile(page, "tiktok").boundingBox())!;
        const last = (await tile(page, "other").boundingBox())!;
        expect(first.x, `${width}`).toBeGreaterThanOrEqual(save.x - 0.5);
        expect(last.x + last.width, `${width}`).toBeLessThanOrEqual(save.x + save.width + 0.5);
      }
    });
  });

  test("desktop: Download, then the upload page in a new tab; the file once", async ({ page, stub }, info) => {
    test.skip(info.project.name !== "desktop", "a computer");
    await uploadPagesHere(page);
    await fakeClipboard(page);
    const job = await stub.seed("done");
    await openVorschau(page, job.id);
    await expect(vorschau(page)).toHaveAttribute("data-state", "done");
    const header = page.getByTestId("done-header");
    await expect(header).toContainText("Exported");
    await expect(header.getByTestId("done-close")).toHaveText("Done");
    await expect(page.getByTestId("topbar")).toBeHidden();
    await expect(page.getByTestId("done-share")).toHaveCount(0);
    await expect(page.locator("#preview-save")).toHaveAttribute("data-testid", "done-download");
    await expect(page.locator("#preview-save")).toHaveText("Download");
    expect(await platformsOf(page)).toEqual(ORDER.slice(0, 4));
    const links = await tiles(page).evaluateAll((els) =>
      els.map((el) => [el.tagName, el.getAttribute("href"), el.getAttribute("target"), el.getAttribute("rel")]),
    );
    expect(links).toEqual([
      ["A", "https://www.tiktok.com/upload", "_blank", "noopener noreferrer"],
      ["A", "https://www.instagram.com/", "_blank", "noopener noreferrer"],
      ["A", "https://www.youtube.com/upload", "_blank", "noopener noreferrer"],
      ["A", "https://web.whatsapp.com/", "_blank", "noopener noreferrer"],
    ]);
    const downloads: string[] = [];
    page.on("download", (d) => downloads.push(d.suggestedFilename()));
    const [, popup] = await Promise.all([page.waitForEvent("download"), page.context().waitForEvent("page"), tile(page, "tiktok").click()]);
    // (a noopener tab tells its address once it navigated)
    await expect.poll(() => popup.url()).toMatch(/^https:\/\/www\.tiktok\.com\/upload/);
    await popup.close();
    await expect(page.getByTestId("done-hint")).toHaveText("Downloading the video. TikTok opens in a new tab.");
    await expect.poll(() => downloads).toEqual([NAME]);
    // The second one only opens its page.
    const [yt] = await Promise.all([page.context().waitForEvent("page"), tile(page, "youtube").click()]);
    await expect.poll(() => yt.url()).toMatch(/^https:\/\/www\.youtube\.com\/upload/);
    await yt.close();
    await expect(page.getByTestId("done-hint")).toHaveText("YouTube opens in a new tab.");
    await page.waitForTimeout(1_500);
    expect(downloads).toEqual([NAME]);
    expect(await clipboardLog(page)).toEqual([]);

    // Downloaded with the big button first: a platform then only opens its page.
    await openVorschau(page, job.id);
    downloads.length = 0;
    await Promise.all([page.waitForEvent("download"), page.locator("#preview-save").click()]);
    const [ig] = await Promise.all([page.context().waitForEvent("page"), tile(page, "instagram").click()]);
    await ig.close();
    await expect(page.getByTestId("done-hint")).toHaveText("Instagram opens in a new tab.");
    await page.waitForTimeout(1_500);
    expect(downloads).toEqual([NAME]);

    await header.getByTestId("done-close").click();
    await expect(page).toHaveURL(`${WEB}/app`);
  });

  test("the editor's export lands on the Exportiert screen, in the editor's place", async ({ page, stub }, info) => {
    test.skip(info.project.name !== "desktop", "a computer (phones: export-done.spec)");
    const job = await stub.seed("review_speech", { render_seconds: 2 });
    await openWithStorage(page, `/app/edit/${job.id}`, TOUR_DONE);
    await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
    await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 30_000 });
    await page.getByTestId("ed-export").click();
    await page.getByTestId("export-confirm").click();
    await expect(page).toHaveURL(`${WEB}/app/p/${job.id}`, { timeout: 60_000 });
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    await expect(page.getByTestId("done-header")).toBeVisible();
    await expect(page.getByTestId("preview-announce")).toHaveText("Your video is ready");
    await expect(page.locator("#preview-save")).toBeFocused();
    await expect(page.locator("#preview-save")).toHaveText("Download");
    // The editor's entry was replaced: Back goes to the page before it.
    await page.goBack();
    await expect(page).toHaveURL(`${WEB}/imprint`);
    // Another visit: nothing said, the focus left alone.
    await page.goto(`/app/p/${job.id}`);
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
    await page.waitForTimeout(500);
    await expect(page.getByTestId("preview-announce")).toHaveText("");
    await expect(page.locator("#preview-save")).not.toBeFocused();
  });
});
