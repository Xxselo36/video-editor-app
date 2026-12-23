/**
 * Somebody taps twice on a button that opens a window (a habit from the
 * desktop, a trembling hand, a phone that seemed not to react). The second
 * tap lands on what the window has put under the finger: its backdrop, and
 * the window was gone again ("Export" and "Delete" seemed to do nothing);
 * or its own button, which would delete without the question being read.
 * One guard for both kinds of window (components/ui/secondTap): the shared
 * dialog and the editor's export sheet.
 */
import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { openWithStorage } from "./support/app";
import { openVorschau, TOUR_DONE } from "./support/vorschau";

const TAG = { tag: ["@editor-v2", "@safari"] };
// Together, a quick double tap and a slow one.
const GAPS = [0, 140, 300];

type Spot = { x: number; y: number };

async function middleOf(button: Locator): Promise<Spot> {
  const b = (await button.boundingBox())!;
  return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
}

/** One tap of the device: a finger on a phone, the mouse elsewhere. */
async function tap(page: Page, { x, y }: Spot) {
  if (test.info().project.use.hasTouch) await page.touchscreen.tap(x, y);
  else await page.mouse.click(x, y);
}

async function tapTwice(page: Page, spot: Spot, gap: number) {
  await tap(page, spot);
  if (gap) await page.waitForTimeout(gap);
  await tap(page, spot);
}

test("two taps on Export in the editor open its window and leave it open", TAG, async ({ page, stub }) => {
  const job = await stub.seed("review_speech");
  await openWithStorage(page, `/app/edit/${job.id}`, TOUR_DONE);
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 30_000 });
  const sheet = page.getByTestId("export-sheet");
  const spot = await middleOf(page.getByTestId("ed-export"));
  for (const gap of GAPS) {
    await tapTwice(page, spot, gap);
    await page.waitForTimeout(500);
    await expect(sheet, `second tap ${gap} ms after the first`).toBeVisible();
    await expect(sheet).toHaveAttribute("data-phase", "confirm");
    // One tap beside it, a moment later, still closes it.
    await tap(page, { x: 8, y: 8 });
    await expect(sheet).toHaveCount(0);
  }
  // Nothing was exported by all this.
  expect((await stub.job(job.id))!.status).toBe("awaiting_review");
});

test("two taps on Delete in a project's menu ask the question and leave it open", TAG, async ({ page, stub }) => {
  const job = await stub.seed("review_speech");
  await openVorschau(page, job.id);
  const dialog = page.getByTestId("dialog-delete");
  for (const gap of GAPS) {
    await page.getByTestId("job-card-menu").click();
    await tapTwice(page, await middleOf(page.getByTestId("job-card-delete")), gap);
    await page.waitForTimeout(500);
    await expect(dialog, `second tap ${gap} ms after the first`).toBeVisible();
    await tap(page, { x: 8, y: 8 });
    await expect(dialog).toHaveCount(0);
  }
  expect(await stub.job(job.id)).not.toBeNull();
});

test("the question's own button under the finger: a double tap deletes nothing", TAG, async ({ page, stub }) => {
  const job = await stub.seed("review_speech");
  await openVorschau(page, job.id);
  const dialog = page.getByTestId("dialog-delete");
  const confirm = page.getByTestId("delete-confirm");
  await page.getByTestId("job-card-menu").click();
  const spot = await middleOf(page.getByTestId("job-card-delete"));
  await page.getByTestId("job-card-delete").click();
  // Where the menu stands on the screen decides what the window puts under
  // the finger: here it is moved so that it is its "Delete".
  const at = await middleOf(confirm);
  await page.keyboard.press("Escape");
  await page.addStyleTag({ content: `[data-testid="dialog-delete"] > div { translate: ${spot.x - at.x}px ${spot.y - at.y}px; }` });

  await page.getByTestId("job-card-menu").click();
  await tapTwice(page, spot, 140);
  await page.waitForTimeout(500);
  await expect(dialog).toBeVisible();
  expect(await stub.job(job.id)).not.toBeNull();
  // Read, and tapped once more at the same place: now it means it.
  await tap(page, spot);
  await expect(dialog).toHaveCount(0);
  await expect.poll(async () => await stub.job(job.id)).toBeNull();
});
