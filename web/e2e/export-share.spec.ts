/**
 * The screen after an export ("Exportiert", the Vorschau's done state,
 * PreviewScreen + done/platforms.ts).
 *
 *   phones    no platform row (owner, Dec 2026: a web page can't hand
 *   tablets   the file to TikTok or WhatsApp, the tiles only opened the
 *             share sheet): Teilen (the share sheet with the file), or
 *             Herunterladen where the browser can't share it, and
 *             "Text kopieren" right under it (the post text; the field
 *             keeps its own Kopieren)
 *   desktop   "Teilen auf" with TikTok, Instagram, YouTube and WhatsApp:
 *             a tile is a link to the upload page in a new tab; the first
 *             one of an export downloads the file too, never twice
 *   hand-off  the editor's export lands here once done, in the editor's
 *             place in the history (Back never shows the editor of a
 *             done project); said once it is there, the focus on
 *             Herunterladen / Teilen; a later visit takes no focus
 *   post text says that AI wrote it (EU AI Act, Art. 50) until it is
 *             edited; what is copied is the text alone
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
const ORDER = ["tiktok", "instagram", "youtube", "whatsapp"];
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

/** A phone's platform row: links the apps take, in this tab; WhatsApp's with the text. */
async function appRow(page: Page, text: string) {
  const links = await tiles(page).evaluateAll((els) => els.map((el) => [el.getAttribute("href"), el.getAttribute("target")]));
  expect(links).toEqual([
    ["https://www.tiktok.com/", null],
    ["https://www.instagram.com/", null],
    ["https://www.youtube.com/upload", null],
    [`https://api.whatsapp.com/send${text ? `?text=${encodeURIComponent(text)}` : ""}`, null],
  ]);
  await expect(page.getByTestId("done-hint")).toContainText("Opens the app.");
}
/** The step that is next, and those done. */
const steps = (page: Page) =>
  page.locator("[data-testid^=done-step-]").evaluateAll((els) => els.map((el) => (el.hasAttribute("data-done") ? "done" : el.hasAttribute("data-next") ? "next" : "-")));

test.describe("Exported: Share on phones, the platform row on a computer", V2, () => {
  test.describe(() => {
    test.use({ userAgent: IPHONE_UA });
    test(
      "iPhone: save to Photos, copy the text, open the app, one step after the other",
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
        // The top bar: ✓ Done, then ⋯ and Close at its end.
        const bar = page.getByTestId("topbar");
        await expect(bar).toContainText("Done");
        await expect(bar.getByTestId("done-close")).toHaveText("Close");
        expect(
          await bar.evaluate((el) =>
            [...el.querySelectorAll('[data-testid="job-card-menu"], [data-testid="done-close"]')].map((n) => n.getAttribute("data-testid")),
          ),
        ).toEqual(["job-card-menu", "done-close"]);
        await expect(page.getByTestId("done-header")).toHaveCount(0);
        await expect(page.getByTestId("done-share")).toHaveText("Save to Photos");
        await expect(page.getByTestId("done-photos-hint")).toContainText("Save Video");
        expect(await steps(page)).toEqual(["next", "-", "-"]);
        await expect(page.getByTestId("done-share")).toBeInViewport({ ratio: 1 });
        const copyPost = page.getByTestId("done-copy-post");
        await expect(copyPost).toHaveText("Copy text");
        // Copy text: the post text as the field holds it (edited here).
        // While it is Cleo's own, the page says who wrote it (EU AI Act, Art. 50).
        const post = page.getByTestId("done-post");
        const byAi = page.getByTestId("done-ai-text");
        await expect(byAi).toHaveText("Written by AI");
        await expect(post).toHaveAccessibleDescription("Written by AI");
        const text = `${await post.inputValue()} #mine`;
        await post.fill(text);
        await expect(byAi).toHaveCount(0);
        await copyPost.click();
        await expect.poll(() => clipboardLog(page)).toEqual([`copy:${text}`]);
        await expect(copyPost).toHaveText("Copied");
        expect(await steps(page)).toEqual(["next", "done", "-"]);
        // A changed text is copied anew.
        await post.fill(`${text} #more`);
        await expect(copyPost).toHaveText("Copy text");
        await copyPost.click();
        await expect.poll(() => clipboardLog(page)).toEqual([`copy:${text}`, `copy:${text} #more`]);
        await expect(copyPost).toHaveText("Copied");
        await appRow(page, `${text} #more`);
        // The file to the share sheet: saved, and only posting is left.
        await page.getByTestId("done-share").click();
        await expect.poll(() => clipboardLog(page), { timeout: 30_000 }).toEqual([`copy:${text}`, `copy:${text} #more`, `share:${NAME}`]);
        await page.waitForTimeout(500);
        expect(downloads).toEqual([]);
        await expect(page.getByTestId("done-share")).toHaveText("Save again");
        await expect(page.getByTestId("done-photos-hint")).toHaveCount(0);
        expect(await steps(page)).toEqual(["done", "done", "next"]);
        await bar.getByTestId("done-close").click();
        await expect(page).toHaveURL(`${WEB}/app`);
      },
    );

    test(
      "iPhone that can't share the file, a video without post text: Download, nothing to copy",
      { tag: ["@editor-v2", "@safari"] },
      async ({ page, stub }, info) => {
        test.skip(info.project.name === "desktop", "the phone projects");
        await noShareSheet(page);
        await fakeClipboard(page);
        const land = await stub.seed("done_land");
        await openVorschau(page, land.id);
        await expect(vorschau(page)).toHaveAttribute("data-state", "done");
        await expect(page.locator("#preview-save")).toHaveText("Download");
        await expect(page.getByTestId("done-files-hint")).toContainText("open the Files app");
        await appRow(page, "");
        await expect(page.getByTestId("done-copy-post")).toHaveCount(0);
        await expect(page.getByTestId("done-ai-text")).toHaveCount(0);
      },
    );
  });

  test.describe(() => {
    test.use({ userAgent: IPHONE_UA });
    test("iPhone: a page that went down in the share sheet offers the download, not the same again", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      await tapStillActive(page, true);
      // The share sheet that never answers; the page is loaded again without a pagehide it could hear.
      await page.addInitScript(() => {
        Object.defineProperty(navigator, "share", { configurable: true, value: () => new Promise(() => {}) });
        window.addEventListener("pagehide", (e) => e.stopImmediatePropagation(), true);
      });
      const job = await stub.seed("done");
      await openVorschau(page, job.id);
      await page.getByTestId("done-share").click();
      await expect.poll(() => page.evaluate(() => localStorage.getItem("cleocuts.share.trying"))).toContain(job.id);
      for (let i = 0; i < 2; i++) {
        await page.reload();
        await expect(vorschau(page)).toHaveAttribute("data-state", "done");
        await expect(page.locator("#preview-save")).toHaveText("Download");
        await expect(page.getByTestId("done-files-hint")).toBeVisible();
      }
      // Another export is tried again.
      const next = await stub.seed("done");
      await openVorschau(page, next.id);
      await expect(page.getByTestId("done-share")).toHaveText("Save to Photos");
    });
  });

  test.describe(() => {
    // Android also where the phone project is an iPhone
    test.use({ userAgent: ANDROID_UA });

    test("a phone without file sharing: Download, then Copy", async ({ page, stub }, info) => {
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
      expect(await steps(page)).toEqual(["next", "-", "-"]);
      const post = await page.getByTestId("done-post").inputValue();
      const [file] = await Promise.all([page.waitForEvent("download"), main.click()]);
      expect(file.suggestedFilename()).toBe(NAME);
      await expect(main).toHaveText("Save again");
      expect(await steps(page)).toEqual(["done", "next", "-"]);
      // (The label beside it stays on the page: only the text is copied.)
      await expect(page.getByTestId("done-ai-text")).toBeVisible();
      await page.getByTestId("done-copy-post").click();
      await expect.poll(() => clipboardLog(page)).toEqual([`copy:${post}`]);
      await expect(page.getByTestId("done-copy-post")).toHaveText("Copied");
    });

    test("320 px: the steps in the column, nothing wider than the screen", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "pixel7", "phones only");
      await fakeShareSheet(page);
      await page.setViewportSize({ width: 320, height: 640 });
      const job = await stub.seed("done");
      await openVorschau(page, job.id);
      await expect(page.getByTestId("done-share")).toHaveText("Save or share");
      await expect(tiles(page)).toHaveCount(4);
      await expect(page.getByTestId("done-copy-post")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    });
  });

  test.describe(() => {
    test.use({ userAgent: IPAD_UA, hasTouch: true, viewport: { width: 1180, height: 820 } });
    test("an iPad in landscape: the computer's layout with the share sheet", async ({ page, stub }, info) => {
      test.skip(info.project.name !== "desktop", "a tablet's width");
      await fakeShareSheet(page);
      const job = await stub.seed("done");
      await openVorschau(page, job.id);
      await expect(vorschau(page)).toHaveAttribute("data-state", "done");
      await expect(page.getByTestId("done-header")).toBeVisible();
      await expect(page.locator("#preview-save")).toHaveAttribute("data-testid", "done-share");
      await expect(tiles(page)).toHaveCount(4);
      await expect(page.getByTestId("done-copy-post")).toBeVisible();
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
    await expect(header).toContainText("Your video is ready");
    await expect(header.getByTestId("done-close")).toHaveText("Close");
    await expect(page.getByTestId("topbar")).toBeHidden();
    await expect(page.getByTestId("done-share")).toHaveCount(0);
    await expect(page.locator("#preview-save")).toHaveAttribute("data-testid", "done-download");
    await expect(page.locator("#preview-save")).toHaveText("Download");
    expect(await platformsOf(page)).toEqual(ORDER);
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
