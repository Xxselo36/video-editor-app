/**
 * The export's quality and its progress (owner, Dec 2026): before an
 * export, 720p, 1080p or 4K, each only up to the video's own (the
 * server's export_qualities), 1080p picked unless the video is smaller;
 * while it runs, a percent and the time left, on the Vorschau's frame
 * and in the editor's export sheet.
 *
 *   Vorschau   the quality beside Exportieren; the pick goes with the
 *              POST and the server keeps it (render_quality); while it
 *              exports, the percent (never lower) and the time left under
 *              the working button; the done screen's download row
 *              names the quality
 *   editor     the sheet's Qualität; the pick goes with its POST; the
 *              percent and the time left while it renders
 *   ceiling    a 720p video: nothing to choose (720p is sent); a job
 *              analysed before the sizes: 720p and 1080p
 */
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { openWithStorage } from "./support/app";
import { fakeShareSheet, noShareSheet, openVorschau, renderPosts, TOUR_DONE, vorschau } from "./support/vorschau";

const V2 = { tag: "@editor-v2" };

const option = (page: Page, q: string) => page.getByTestId(`export-quality-${q}`);
const offered = (page: Page) =>
  page
    .getByTestId("export-quality")
    .getByRole("radio")
    .evaluateAll((els) => els.map((el) => el.textContent));

/** The percents the page shows, read every 250 ms until `done`. */
async function percentsUntil(page: Page, testId: string, done: () => Promise<boolean>): Promise<number[]> {
  const seen: number[] = [];
  for (let i = 0; i < 400 && !(await done()); i++) {
    const text = await page
      .getByTestId(testId)
      .textContent({ timeout: 200 })
      .catch(() => null);
    const n = text ? parseInt(text.replace(/[^0-9]/g, ""), 10) : NaN;
    if (Number.isFinite(n)) seen.push(n);
    await page.waitForTimeout(250);
  }
  return seen;
}

test.describe("the export's quality and progress", V2, () => {
  test(
    "Vorschau: 720p or 1080p for a 1080p video; 720p goes with the export; percent and time left while it runs",
    { tag: ["@editor-v2", "@safari"] },
    async ({ page, stub }, info) => {
      const job = await stub.seed("review_speech", { render_seconds: 8 });
      const renders = renderPosts(page, job.id);
      await noShareSheet(page);
      await openVorschau(page, job.id);
      await expect(vorschau(page)).toHaveAttribute("data-state", "ready");
      // The video's own is 1080p: no 4K; 1080p picked.
      expect(await offered(page)).toEqual(["720p", "1080p"]);
      await expect(page.getByTestId("export-quality").getByRole("radiogroup")).toHaveAccessibleName("Quality");
      // Beside Exportieren on a computer and on a short phone (an iPhone's
      // Safari: the video keeps 60 px more), over it, as wide as it, on a
      // tall one (preview.module.css .exportRow, 760 px).
      const [pick, button] = [(await page.getByTestId("export-quality").boundingBox())!, (await page.getByTestId("preview-finish").boundingBox())!];
      if (info.project.name === "desktop" || page.viewportSize()!.height < 760) {
        expect(Math.abs(pick.y + pick.height / 2 - (button.y + button.height / 2))).toBeLessThan(4);
        expect(pick.x + pick.width).toBeLessThanOrEqual(button.x);
      } else {
        expect(pick.y + pick.height).toBeLessThanOrEqual(button.y);
        expect(Math.abs(pick.width - button.width)).toBeLessThan(1);
      }
      await expect(option(page, "1080")).toHaveAttribute("aria-checked", "true");
      await expect(option(page, "720")).toHaveAttribute("aria-checked", "false");
      for (const q of ["720", "1080"]) expect((await option(page, q).boundingBox())!.height).toBeGreaterThanOrEqual(44);
      await option(page, "720").click();
      await expect(option(page, "720")).toHaveAttribute("aria-checked", "true");

      await page.getByTestId("preview-finish").click();
      await expect(vorschau(page)).toHaveAttribute("data-state", "finishing");
      expect(renders).toEqual([{ client: "v2", source: "stored", disabled_cuts: [], quality: "720" }]);
      // While it exports: no choice; under the button how far and how long.
      await expect(page.getByTestId("export-quality")).toHaveCount(0);
      await expect(page.getByTestId("preview-finish")).toHaveText("Exporting…");
      await expect(page.getByTestId("export-pct")).toHaveText(/^\d+\s?%$/, { timeout: 15_000 });
      await expect(page.getByTestId("export-eta")).toHaveText(/left|Almost done/);
      const seen = await percentsUntil(page, "export-pct", async () => (await vorschau(page).getAttribute("data-state")) === "done");
      expect(seen.length).toBeGreaterThan(2);
      for (let i = 1; i < seen.length; i++) expect(seen[i], `${seen}`).toBeGreaterThanOrEqual(seen[i - 1]);
      await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 60_000 });
      expect((await stub.job(job.id))!.render_quality).toBe("720");
    },
  );

  test("Vorschau: the done screen's download row names the quality (a phone that shares)", async ({ page, stub }, info) => {
    test.skip(info.project.name !== "pixel7", "the phone lists the main file as a row");
    await fakeShareSheet(page);
    const job = await stub.seed("review_speech", { render_seconds: 1 });
    await openVorschau(page, job.id);
    await option(page, "720").click();
    await page.getByTestId("preview-finish").click();
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 60_000 });
    // (Teilen is the big button: the main file is a row of the list)
    await expect(page.getByTestId("done-share")).toBeVisible();
    await expect(page.locator('[data-testid="done-download"][data-format="primary"]')).toContainText("9:16 · 720p");
    await expect(page.getByTestId("done-download-meta")).toHaveCount(0);
  });

  test("Vorschau: on a computer the quality is under the big Herunterladen", async ({ page, stub }, info) => {
    test.skip(info.project.name !== "desktop", "a computer's main file is the big button");
    const job = await stub.seed("review_speech", { render_seconds: 1 });
    await openVorschau(page, job.id);
    await option(page, "720").click();
    await page.getByTestId("preview-finish").click();
    await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 60_000 });
    const main = page.locator('[data-testid="done-download"][data-format="primary"]');
    await expect(main).toHaveText("Download");
    await expect(page.getByTestId("done-download-meta")).toContainText("9:16 · 720p");
    // right under the button, not one more row of the list
    const [b, m] = [await main.boundingBox(), await page.getByTestId("done-download-meta").boundingBox()];
    expect(m!.y).toBeGreaterThanOrEqual(b!.y + b!.height);
    expect(m!.y - (b!.y + b!.height)).toBeLessThan(24);
  });

  test("a 720p video: nothing to choose, 720p is sent; a job analysed before the sizes: 720p and 1080p", async ({ page, stub }) => {
    const small = await stub.seed("review_speech", { video_size: [720, 1280], render_seconds: 1 });
    const renders = renderPosts(page, small.id);
    await openVorschau(page, small.id);
    await expect(vorschau(page)).toHaveAttribute("data-state", "ready");
    await expect(page.getByTestId("export-quality")).toHaveCount(0);
    await page.getByTestId("preview-finish").click();
    await expect(vorschau(page)).toHaveAttribute("data-state", /finishing|done/);
    await expect.poll(() => renders.length).toBe(1);
    expect(renders[0]).toMatchObject({ quality: "720" });

    const old = await stub.seed("review_speech", { video_size: null });
    await openVorschau(page, old.id);
    await expect(vorschau(page)).toHaveAttribute("data-state", "ready");
    expect(await offered(page)).toEqual(["720p", "1080p"]);
    await expect(option(page, "1080")).toHaveAttribute("aria-checked", "true");
    // The arrows move the choice, as in any radio group.
    await option(page, "1080").focus();
    await page.keyboard.press("ArrowLeft");
    await expect(option(page, "720")).toHaveAttribute("aria-checked", "true");
    await expect(option(page, "720")).toBeFocused();
  });

  test("editor: the sheet's quality goes with the export; percent and time left while it renders", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { render_seconds: 8 });
    const renders = renderPosts(page, job.id);
    await openWithStorage(page, `/app/edit/${job.id}`, TOUR_DONE);
    await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
    await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 30_000 });
    await page.getByTestId("ed-export").click();
    const sheet = page.getByTestId("export-sheet");
    await expect(sheet).toHaveAttribute("data-phase", "confirm");
    await expect(option(page, "1080")).toHaveAttribute("aria-checked", "true");
    expect(await offered(page)).toEqual(["720p", "1080p"]);
    await option(page, "720").click();
    await page.getByTestId("export-confirm").click();
    await expect(sheet).toHaveAttribute("data-phase", "rendering");
    await expect(sheet.getByTestId("export-pct")).toHaveText(/^\d+\s?%$/, { timeout: 15_000 });
    await expect(sheet.getByTestId("export-eta")).toHaveText(/left|Almost done/);
    const bar = sheet.getByRole("progressbar");
    await expect(bar).toHaveAttribute("aria-valuenow", /^\d+$/);
    await expect.poll(() => renders.length).toBe(1);
    expect(renders[0]).toMatchObject({ client: "v2", quality: "720" });
    await expect(page).toHaveURL(new RegExp(`/app/p/${job.id}$`), { timeout: 60_000 });
    expect((await stub.job(job.id))!.render_quality).toBe("720");
  });
});
