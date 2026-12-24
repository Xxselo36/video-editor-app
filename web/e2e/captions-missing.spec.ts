/**
 * What our captions can't show, said before an export runs into it.
 *
 * A character the style's font lacks comes from the last resort's
 * ("CO₂", "≥ 5", Greek): nobody notices. One no font of ours has (a
 * Hebrew word in a German video) used to fail every export with "Export
 * failed", again and again. Now the editor names the word, the export
 * sheet leads to it instead of exporting, and the Vorschau to
 * Feinschliff. An export that stops at one all the same (a device that
 * couldn't load the fonts) says which characters.
 *
 * And a video in a language without captions (Thai, Arabic …) is cut and
 * exported without them; the app says so where one would look for them.
 */
import type { Page } from "@playwright/test";
import { expect, test, type Stub } from "./support/fixtures";
import { chooseFile, JOBS, openWithStorage } from "./support/app";
import { fixWord, openRefine, openVorschau, TOUR_DONE, vorschau } from "./support/vorschau";

const TAG = { tag: ["@editor-v2", "@safari"] };
const V2 = { ...TOUR_DONE, "cleocuts.captions.engine.v1": "v2" };
// A Hebrew word stands in our sentence as one piece (FSI … PDI).
const iso = (s: string) => `\u2068${s}\u2069`;
const HEBREW = "שלום";

type Hook = { ready: boolean; pageId: string | null };
const hook = (page: Page) => page.evaluate(() => (window as unknown as { __captionLayer?: Hook }).__captionLayer ?? null);
const isPhone = async (page: Page) => (await page.getByTestId("editor-v2").getAttribute("data-layout")) !== "desktop";

async function openEditor(page: Page, jobId: string) {
  await openWithStorage(page, `/app/edit/${jobId}?captions=v2`, V2);
  await expect(page.getByTestId("editor-v2")).toBeVisible({ timeout: 45_000 });
  await expect.poll(async () => (await hook(page))?.ready, { timeout: 30_000 }).toBe(true);
}

/** Where a word of the speech clip's doc stands. */
async function at(stub: Stub, text: string): Promise<number> {
  const probe = await stub.seed("review_speech");
  const i = (await stub.doc(probe.id)).doc.words.findIndex((w) => w.text === text);
  expect(i, text).toBeGreaterThanOrEqual(0);
  return i;
}

const word = (page: Page, text: string) => page.getByTestId("ed-word").filter({ hasText: new RegExp(`^${text}$`) });

/** The Text tab's sheet of a phone, closed. */
async function closeText(page: Page) {
  if (!(await isPhone(page))) return;
  const sheet = page.getByTestId("ed-sheet-text");
  for (let i = 0; i < 3 && (await sheet.isVisible()); i++) {
    await page.keyboard.press("Escape");
    await page.waitForTimeout(200);
  }
  await expect(sheet).toBeHidden();
}

test("a word no font has: named before the export, which leads to it; changed, it exports", TAG, async ({ page, stub }) => {
  const i = await at(stub, "seconds");
  const job = await stub.seed("review_speech", { texts: { [i]: HEBREW } });
  await openEditor(page, job.id);
  const note = page.getByTestId("ed-missing");
  await expect(note).toContainText(
    `Our captions can't show “${iso(HEBREW)}”. Change the word or hide it, or the export won't work.`,
    { timeout: 15_000 },
  );

  // The export sheet: the same, and the way to the word in place of the export.
  await page.getByTestId("ed-export").click();
  const sheet = page.getByTestId("export-sheet");
  await expect(sheet.getByTestId("export-missing")).toContainText(iso(HEBREW));
  await expect(sheet.getByTestId("export-confirm")).toHaveCount(0);
  await sheet.getByTestId("export-show-word").click();
  await expect(sheet).toHaveCount(0);
  await expect(word(page, HEBREW)).toBeInViewport();
  await expect(page.getByTestId("ed-wordbar")).toBeVisible();

  // A sign the style's font hasn't got either, but the last resort has.
  await closeText(page);
  await fixWord(page, HEBREW, "CO₂");
  await expect(note).toHaveCount(0);
  await page.getByTestId("ed-export").click();
  await expect(sheet.getByTestId("export-missing")).toHaveCount(0);
  await sheet.getByTestId("export-confirm").click();
  await expect.poll(async () => (await stub.job(job.id))!.status, { timeout: 45_000 }).toBe("done");
});

test("one character in a word: which and where; hidden, it is out of the way, and the next one is named", TAG, async ({ page, stub }) => {
  const [a, b] = [await at(stub, "Nobody"), await at(stub, "seconds")];
  const job = await stub.seed("review_speech", { texts: { [a]: "Kลffee", [b]: HEBREW } });
  await openEditor(page, job.id);
  const note = page.getByTestId("ed-missing");
  await expect(note).toContainText(`Our captions can't show “${iso("ล")}” in “${iso("Kลffee")}”.`, { timeout: 15_000 });
  await expect(note).toContainText("1/2");
  await page.getByTestId("ed-missing-show").click();
  await expect(page.getByTestId("ed-wordbar")).toBeVisible();
  await page.getByTestId("ed-word-hide").first().click();
  await expect(word(page, "Kลffee")).toHaveAttribute("data-hidden", "true");
  await closeText(page);
  await expect(note).toContainText(`Our captions can't show “${iso(HEBREW)}”.`);
  await expect(note).not.toContainText("1/2");
});

test("signs and letters the style's font lacks are drawn, and nothing is said", TAG, async ({ page, stub }) => {
  const i = await at(stub, "seconds");
  const job = await stub.seed("review_speech", { texts: { [i - 1]: "CO₂", [i]: "Αθήνα" } });
  const fonts: string[] = [];
  page.on("request", (r) => {
    if (/\/fonts\/captions\/last-resort/.test(r.url())) fonts.push(r.url().split("/").pop()!.split("?")[0]);
  });
  await openEditor(page, job.id);
  await expect.poll(() => [...new Set(fonts)].sort(), { timeout: 15_000 }).toEqual([
    "last-resort-700.letters.woff2",
    "last-resort-700.signs.woff2",
  ]);
  await expect(page.getByTestId("ed-missing")).toHaveCount(0);
  await page.getByTestId("ed-export").click();
  await expect(page.getByTestId("export-confirm")).toBeEnabled();
});

test("Vorschau: no export that can't succeed, but the way to Fine-tune", TAG, async ({ page, stub }) => {
  const i = await at(stub, "seconds");
  const job = await stub.seed("review_speech", { texts: { [i]: HEBREW } });
  await openVorschau(page, job.id, { query: "?captions=v2", storage: V2 });
  const why = vorschau(page).getByTestId("preview-missing");
  await expect(why).toHaveText(
    `Our captions can't show “${iso(HEBREW)}”. Change the word in Fine-tune or hide it there. Then you can export.`,
    { timeout: 15_000 },
  );
  await expect(vorschau(page).getByTestId("preview-finish")).toHaveCount(0);
  await openRefine(page, job.id);
  await fixWord(page, HEBREW, "seconds");
  await expect(page.getByTestId("ed-missing")).toHaveCount(0);
  await expect(page.getByTestId("ed-save-status")).toHaveAttribute("data-state", "saved", { timeout: 15_000 });
  await page.goto(`/app/p/${job.id}`);
  await expect(vorschau(page).getByTestId("preview-finish")).toBeVisible({ timeout: 30_000 });
  await expect(why).toHaveCount(0);
});

test("an export that stopped at a character says which, and doesn't offer the same again", TAG, async ({ page, stub }) => {
  const job = await stub.seed("review_speech", { render: "characters", render_seconds: 0.5 });
  await openEditor(page, job.id);
  await page.getByTestId("ed-export").click();
  const sheet = page.getByTestId("export-sheet");
  await sheet.getByTestId("export-confirm").click();
  await expect(sheet).toHaveAttribute("data-phase", "failed", { timeout: 30_000 });
  await expect(sheet).toContainText(`Our captions can't show “${iso([...HEBREW].join(" "))}”. Change the word or hide it.`);
  await expect(sheet.getByTestId("export-retry")).toHaveCount(0);
  // The project's own page says it, too.
  await page.goto(`/app/p/${job.id}`);
  await expect(vorschau(page).getByTestId("preview-failed")).toContainText(iso([...HEBREW].join(" ")), { timeout: 30_000 });
  // So does its row in the list, which doesn't say to try again either.
  await openWithStorage(page, "/app", { ...V2, [JOBS]: [{ jobId: job.id, filename: "wort.mp4", timestamp: Date.now() }] });
  const listed = page.locator("#main").getByText(`Our captions can't show “${iso([...HEBREW].join(" "))}”. Change the word or hide it.`);
  await expect(listed).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("#main")).not.toContainText("Try again");
});

test("a video in Thai: no captions, said in the editor and on its page, and it exports", TAG, async ({ page, stub }) => {
  const job = await stub.seed("review_speech", { language: "th", render_seconds: 0.5 });
  const NONE = "There are no captions for Thai yet. Cutting and exporting still work.";
  await openVorschau(page, job.id, { query: "?captions=v2", storage: V2 });
  await expect(vorschau(page).getByTestId("preview-captions-none")).toHaveText(NONE, { timeout: 15_000 });
  await openRefine(page, job.id);
  await page.getByTestId("ed-tab-text").click();
  await expect(page.getByTestId("ed-captions-none-for")).toHaveText(NONE);
  await expect(page.getByTestId("ed-captions-off")).toHaveCount(0);
  await closeText(page);
  await page.getByTestId("ed-tab-style").click();
  await expect(page.getByTestId("ed-style-none-for")).toHaveText(NONE);
  await expect(page.getByTestId(/^ed-tile-/)).toHaveCount(0);
  if (await isPhone(page)) await page.getByRole("button", { name: "Close" }).first().click();
  await expect(page.getByTestId("ed-missing")).toHaveCount(0);
  await page.getByTestId("ed-export").click();
  await page.getByTestId("export-confirm").click();
  await expect.poll(async () => (await stub.job(job.id))!.status, { timeout: 45_000 }).toBe("done");
});

test("Thai picked as the video's language: said there, before the upload is done", TAG, async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "urlaub.webm", mimeType: "video/webm", buffer: await stub.media("portrait.webm") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
  await page.getByTestId("start-more").click();
  const none = page.getByTestId("start-language-none");
  const only = page.getByTestId("start-captions-only");
  // The large preview (desktop only) draws what the video will have.
  const wide = await page.getByTestId("start-preview").isVisible();
  const drawn = (n: number) => expect(page.getByTestId("start-preview").locator("canvas[data-drawn]")).toHaveCount(wide ? n : 0, { timeout: 30_000 });
  await expect(none).toHaveCount(0);
  await expect(only).not.toHaveAttribute("aria-disabled", "true");
  await drawn(1);
  await page.getByTestId("start-language").selectOption("th");
  await expect(none).toHaveText("There are no captions for Thai yet. Cutting and exporting still work.");
  await expect(only).toHaveAttribute("aria-disabled", "true");
  await drawn(0);
  await page.getByTestId("start-language").selectOption("el");
  await expect(none).toHaveCount(0);
  await expect(only).not.toHaveAttribute("aria-disabled", "true");
  await drawn(1);
});
