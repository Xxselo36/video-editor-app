/**
 * One tab, one person after the other (a shared computer; E2E_MODE=auth
 * E2E_EDITOR_V2=1). Whoever signs in after somebody else finds nothing of
 * them, not for a moment: neither the video they had picked, nor an upload
 * of theirs, running or interrupted, nor what was open; and isn't asked
 * whether to leave the page. Whoever signs in again finds everything as it
 * was. (Test auth signs in and out as Clerk does: within the page.)
 */
import type { Page } from "@playwright/test";
import { testUserHeader } from "../src/components/auth/testUser";
import { chooseFile, jobCard, seedResume, startGo } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, signedIn, test, testAccount, type Stub } from "./support/fixtures";

const TAG = { tag: ["@auth", "@editor-v2", "@safari"] };
const NAME = "Mein Befund.webm";

/** The account that signs in after this test's own (signedIn). */
const nextOne = () => `${testAccount()}_next`;

/** Picks a video: "Choose captions" shows it. */
async function pick(page: Page, stub: Stub) {
  await page.goto("/app/new");
  await chooseFile(page, { name: NAME, mimeType: "video/webm", buffer: await stub.media("portrait.webm") });
  await picked(page);
}

async function picked(page: Page) {
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style", { timeout: 30_000 });
  await expect(page.getByTestId("start-upload")).toContainText(NAME);
}

/** Signs out in Settings: on the landing then, still the same page. */
async function signOut(page: Page) {
  await page.evaluate(() => Object.assign(window, { samePage: true }));
  await page.locator('a[href="/app/settings"]').filter({ visible: true }).first().click();
  await page.getByTestId("mock-sign-out").click({ timeout: 30_000 });
  await expect(page).toHaveURL(`${WEB}/`, { timeout: 30_000 });
  expect(await samePage(page)).toBe(true);
}

/** Signs in from there, with the form. */
async function signIn(page: Page, id: string) {
  await page.locator('a[href="/sign-in"]').filter({ visible: true }).first().click();
  await page.getByTestId("mock-user-id").fill(id, { timeout: 30_000 });
  await page.getByTestId("mock-sign-in-submit").click();
  await expect(page).toHaveURL(/\/app(\/new)?$/, { timeout: 30_000 });
}

const samePage = (page: Page) => page.evaluate(() => "samePage" in window);

/** The account's projects at the server, by their files' names. */
async function projects(stub: Stub, id: string): Promise<string[]> {
  const r = await stub.api.get("/jobs?fields=summary", { headers: { "X-Test-User": testUserHeader({ id }) } });
  return ((await r.json()) as { filename: string }[]).map((j) => j.filename);
}

/** From now on in this tab: was `NAME` ever on the page, and did the browser
 *  ask whether to leave it? */
async function watch(page: Page) {
  const asked: string[] = [];
  page.on("dialog", (d) => {
    asked.push(d.type());
    void d.accept();
  });
  const look = (name: string) => {
    const seen = () => {
      if (document.body?.innerText.includes(name)) sessionStorage.setItem("e2e.seen", "1");
    };
    new MutationObserver(seen).observe(document, { childList: true, subtree: true, characterData: true });
  };
  await page.evaluate(look, NAME);
  await page.addInitScript(look, NAME);
  return {
    asked,
    seen: () => page.evaluate(() => sessionStorage.getItem("e2e.seen") !== null),
  };
}

test("the next person to sign in finds nothing of the video that was picked", TAG, async ({ page, stub }) => {
  await signedIn(page);
  await pick(page, stub);
  await signOut(page);
  const watched = await watch(page);
  const next = nextOne();
  await stub.seed("done", { owner: next, filename: "Theirs.mp4" });
  await signIn(page, next);

  await expect(jobCard(page, "Theirs")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("job-card")).toHaveCount(1);
  await page.locator('a[href="/app/new"]').filter({ visible: true }).first().click();
  await expect(page.getByTestId("upload-dropzone")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "pick");
  expect(await samePage(page)).toBe(false);
  expect(await watched.seen(), "its name was on the page").toBe(false);
  expect(watched.asked).toEqual([]);
  expect(await projects(stub, next)).toEqual(["Theirs.mp4"]);
});

test("whoever signs in again goes on with their video", TAG, async ({ page, stub }) => {
  const first = await signedIn(page);
  await pick(page, stub);
  await signOut(page);
  await signIn(page, first.id);
  await expect(jobCard(page, NAME)).toBeVisible({ timeout: 30_000 });
  await page.locator('a[href="/app/new"]').filter({ visible: true }).first().click();
  await picked(page);
  expect(await samePage(page)).toBe(true);
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 60_000 });
  await expect.poll(() => projects(stub, first.id), { timeout: 30_000 }).toEqual([NAME]);
});

test("an upload on its way: it goes on for whoever signs in again, and ends for anybody else", TAG, async ({ page, stub }) => {
  const first = await signedIn(page);
  await pick(page, stub);
  // (Its bytes stay on their way.)
  await page.route(`${API}/jobs`, (route) => (route.request().method() === "POST" ? undefined : route.fallback()));
  await startGo(page);
  await page.locator('a[href="/app"]').filter({ visible: true }).first().click();
  const tile = jobCard(page, NAME);
  await expect(tile).toHaveAttribute("data-state", "uploading", { timeout: 30_000 });
  await signOut(page);
  await signIn(page, first.id);
  await expect(tile).toHaveAttribute("data-state", "uploading", { timeout: 30_000 });
  expect(await samePage(page)).toBe(true);

  await signOut(page);
  const watched = await watch(page);
  const next = nextOne();
  await signIn(page, next);
  await expect(page.getByTestId("upload-dropzone")).toBeVisible({ timeout: 30_000 }); // (no projects: the first video)
  expect(await samePage(page)).toBe(false);
  await expect(page.locator("html")).not.toHaveAttribute("data-uploading");
  expect(await watched.seen(), "its name was on the page").toBe(false);
  expect(watched.asked).toEqual([]);
  for (const id of [first.id, next]) expect(await projects(stub, id)).toEqual([]);
});

test("an upload that was interrupted is offered to the account it belongs to", TAG, async ({ page }) => {
  const first = await signedIn(page);
  const next = nextOne();
  const card = page.getByTestId("start-resume");
  const upload = () => page.locator('a[href="/app/new"]').filter({ visible: true }).first().click();
  await seedResume(page, NAME, { owner: first.id });
  await page.goto("/app/new");
  await expect(card).toContainText(NAME, { timeout: 30_000 });
  await signOut(page);
  const watched = await watch(page);
  await signIn(page, next);
  await expect(page.getByTestId("upload-dropzone")).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1000); // (the records are read once the card is there)
  await expect(card).toHaveCount(0);
  expect(await watched.seen(), "its name was on the page").toBe(false);
  await signOut(page);
  await signIn(page, first.id);
  await upload();
  await expect(card).toContainText(NAME, { timeout: 30_000 });
});

test("somebody signs in in another tab: this one doesn't go on with what was open", TAG, async ({ page, stub }) => {
  const first = await signedIn(page);
  const project = await stub.seed("done", { owner: first.id, filename: NAME });
  await page.goto(`/app/p/${project.id}`);
  await expect(page.getByText("Mein Befund").first()).toBeVisible({ timeout: 45_000 });
  await page.evaluate(() => Object.assign(window, { samePage: true }));
  const tab = await page.context().newPage();
  await tab.goto("/sign-in");
  await tab.getByTestId("mock-user-id").fill(nextOne(), { timeout: 30_000 });
  await tab.getByTestId("mock-sign-in-submit").click();
  await expect(page.getByTestId("error-screen")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText("Mein Befund")).toHaveCount(0);
  expect(await samePage(page)).toBe(false);
});
