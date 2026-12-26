import { test, expect } from "./support/fixtures";
import { TOUR_DONE } from "./support/vorschau";
import type { Page } from "@playwright/test";

/*
 * The phone's timeline (owner, Dec 26): Delete was hit by mistake and the
 * scene was gone without a word, and a cross on every join made the strip
 * unreadable. Now: tools in boxes, Delete apart from them, "Scene deleted ·
 * Undo" where the tools were, where it was marked as long as that is up.
 */

const CUTS = [1.2, 2.6, 4.1, 6, 8.2, 9.5, 12, 14.4, 16, 18.3, 20.1, 22].map(
  (t, i) => [t, t + 0.4, i % 3 ? "silence" : "filler"] as [number, number, "silence" | "filler"],
);
const clips = (page: Page) => page.getByTestId(/^clip-\d+$/);
const shot = async (page: Page, name: string) => {
  const dir = process.env.LOOK_DIR;
  if (dir) await page.screenshot({ path: `${dir}/${name}.png` });
};

async function open(page: Page, id: string) {
  await page.addInitScript((kv) => {
    for (const [k, v] of Object.entries(kv)) localStorage.setItem(k, v);
  }, TOUR_DONE);
  await page.goto(`/app/edit/${id}`);
  await expect(clips(page).first()).toBeVisible({ timeout: 45_000 });
}

test.describe("timeline: tools, joins and deleting @editor-v2", () => {
  test("phone: Delete stands apart, says so and is undone; the deleted scene comes back from its mark", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { ai_cuts: CUTS });
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, job.id);
    const n = await clips(page).count();
    // nothing marked, no legend
    await expect(page.locator("[data-testid=ed-seam][data-own]")).toHaveCount(0);
    await expect(page.getByTestId("ed-legend")).toHaveCount(0);
    await shot(page, "b1");

    await page.getByTestId("clip-7").click();
    const box = async (id: string) => (await page.getByTestId(id).boundingBox())!;
    await expect(page.getByTestId("ed-delete")).toBeVisible();
    await shot(page, "b2");
    const order = ["ed-split", "ed-clip-menu", "timeline-zoom-out", "timeline-zoom-in", "ed-delete"];
    const boxes = await Promise.all(order.map(box));
    for (let i = 0; i < boxes.length; i++) {
      expect(boxes[i].height, order[i]).toBeGreaterThanOrEqual(44);
      expect(boxes[i].width, order[i]).toBeGreaterThanOrEqual(44);
      const gap = i ? boxes[i].x - boxes[i - 1].x - boxes[i - 1].width : 8;
      expect(gap, `gap before ${order[i]}`).toBeGreaterThanOrEqual(i === boxes.length - 1 ? 16 : -0.01);
    }
    expect(boxes[4].x + boxes[4].width).toBeLessThanOrEqual(390);

    await page.getByTestId("ed-delete").click();
    await expect(clips(page)).toHaveCount(n - 1);
    const toast = page.getByTestId("ed-toast");
    await expect(toast).toContainText("Scene deleted");
    await expect(page.locator("[data-testid=ed-seam][data-own]")).toHaveCount(1);
    await shot(page, "b3");
    await toast.getByTestId("ed-toast-action").click();
    await expect(clips(page)).toHaveCount(n);
    await expect(toast).toHaveCount(0);
    await expect(page.locator("[data-testid=ed-seam][data-own]")).toHaveCount(0);

    // again, and back from the mark: only the scene, not the pauses around it
    const removedSeams = await page.getByTestId("ed-seam").count();
    await page.getByTestId("clip-7").click();
    await page.getByTestId("ed-delete").click();
    const mark = page.locator("[data-testid=ed-seam][data-own]");
    await expect(mark).toHaveCount(1);
    const m = (await mark.boundingBox())!;
    const sl = await mark.evaluate((el) => parseFloat((el as HTMLElement).style.getPropertyValue("--sl")));
    await page.mouse.click(m.x + sl, m.y + m.height / 4);
    await expect(page.getByTestId("ed-seam-popover")).toContainText("Manual cut");
    await shot(page, "b4");
    await page.getByTestId("ed-seam-restore").click();
    await expect(clips(page)).toHaveCount(n);
    await expect(page.getByTestId("ed-seam")).toHaveCount(removedSeams);
    await expect(page.locator("[data-testid=ed-seam][data-own]")).toHaveCount(0);
  });

  test("another edit takes the message off: its Undo never undoes something else", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { ai_cuts: CUTS });
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, job.id);
    await page.getByTestId("clip-7").click();
    await page.getByTestId("ed-delete").click();
    await expect(page.getByTestId("ed-toast")).toBeVisible();
    // the next scene selected: the message stays, below the timeline
    await page.getByTestId("clip-3").click();
    await expect(page.getByTestId("ed-delete")).toBeVisible();
    await expect(page.getByTestId("ed-toast")).toContainText("Scene deleted");
    await shot(page, "b5");
    await page.keyboard.press("ControlOrMeta+z");
    await expect(page.getByTestId("ed-toast")).toHaveCount(0);
  });

  test("the mark goes with the message; the join still brings the scene back", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { ai_cuts: CUTS });
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, job.id);
    const n = await clips(page).count();
    await page.getByTestId("clip-7").click();
    await page.getByTestId("ed-delete").click();
    const mark = page.locator("[data-testid=ed-seam][data-own]");
    await expect(mark).toHaveCount(1);
    const key = await mark.getAttribute("data-seam-key");
    await expect(page.getByTestId("ed-toast")).toHaveCount(0, { timeout: 12_000 });
    await expect(mark).toHaveCount(0);
    await shot(page, "b6");
    await page.locator(`[data-seam-key="${key}"]`).dispatchEvent("click");
    await page.getByTestId("ed-seam-restore").click();
    await expect(clips(page)).toHaveCount(n);
  });

  test("narrow phone and desktop: every tool on screen", async ({ page, stub }) => {
    const job = await stub.seed("review_speech", { ai_cuts: CUTS });
    for (const [w, h] of [[320, 568], [1440, 900]]) {
      await page.setViewportSize({ width: w, height: h });
      await open(page, job.id);
      await page.getByTestId("clip-7").click();
      const b = (await page.getByTestId("ed-delete").boundingBox())!;
      expect(b.x + b.width).toBeLessThanOrEqual(w);
      const c = (await page.getByTestId("ed-clip-menu").boundingBox())!;
      expect(b.x - c.x - c.width).toBeGreaterThanOrEqual(12);
      await shot(page, `w${w}`);
    }
  });
});
