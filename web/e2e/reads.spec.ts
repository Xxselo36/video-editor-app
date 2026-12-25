/**
 * How the web app reads projects. A read that comes too soon (429 with a
 * Retry-After: more was asked for than goes at a time, by the account or from
 * its address) is asked again when it may be: the pages wait and come up by
 * themselves, a poll goes on, and nobody hears that something failed. And a
 * document that nobody changed isn't sent again: the browser asks whether the
 * one it kept still holds.
 */
import type { Page } from "@playwright/test";
import { expect, signedIn, test } from "./support/fixtures";
import { openWithStorage } from "./support/app";
import { API } from "./support/env";
import { TOUR_DONE, vorschau } from "./support/vorschau";

const TAG = { tag: ["@editor-v2", "@safari"] };
const WAIT_S = 3;

/** Every read of projects is refused from the next one on, for WAIT_S. → What was, and when it goes again. */
async function tooSoon(page: Page) {
  const asked: string[] = [];
  let free = 0;
  await page.route(
    (u) => u.origin === API && u.pathname.startsWith("/jobs"),
    (route) => {
      const now = Date.now();
      free ||= now + WAIT_S * 1000;
      if (route.request().method() !== "GET" || now >= free) return route.fallback();
      asked.push(new URL(route.request().url()).pathname);
      return route.fulfill({
        status: 429,
        headers: {
          "access-control-allow-origin": "*",
          "access-control-expose-headers": "Retry-After",
          "retry-after": String(Math.ceil((free - now) / 1000)),
        },
        json: { detail: "too_many_requests", code: "too_many_requests", params: {} },
      });
    },
  );
  return { asked, free: () => free };
}

/** The editor with its words: they are in the document, without it there are none. */
async function openWords(page: Page, jobId: string) {
  await page.goto(`/app/edit/${jobId}`);
  const editor = page.getByTestId("editor-v2");
  await expect(editor).toBeVisible({ timeout: 45_000 });
  if ((await editor.getAttribute("data-layout")) !== "desktop") await page.getByTestId("ed-tab-text").click();
  await expect(page.getByTestId("ed-word").first()).toBeVisible({ timeout: 30_000 });
  return page.getByTestId("ed-word").allInnerTexts();
}

test("the project page and the editor come up by themselves", TAG, async ({ page, stub }) => {
  const job = await stub.seed("review_speech");
  const project = await tooSoon(page);
  await openWithStorage(page, `/app/p/${job.id}`, TOUR_DONE);
  await expect(vorschau(page)).toHaveAttribute("data-state", /ready|edited/, { timeout: 45_000 });
  // (Not asked over and over meanwhile.)
  expect(project.asked.length).toBeGreaterThan(0);
  expect(project.asked.length).toBeLessThan(6);
  expect(Date.now()).toBeGreaterThanOrEqual(project.free());
  await page.unrouteAll({ behavior: "ignoreErrors" });

  const editor = await tooSoon(page);
  await openWords(page, job.id);
  expect(editor.asked).toContain(`/jobs/${job.id}`);
});

test("the account's list of projects, too", { tag: ["@auth", ...TAG.tag] }, async ({ page, stub }) => {
  const user = await signedIn(page);
  await stub.seed("review_speech", { owner: user.id, filename: "talk.mp4" });
  const list = await tooSoon(page);
  await page.goto("/app");
  await expect(page.getByText("talk").first()).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("projects-load-failed")).toHaveCount(0);
  expect(list.asked).toContain("/jobs");
});

test("a document that nobody changed isn't sent again, a changed one is", { tag: "@editor-v2" }, async ({ page, stub }) => {
  const job = await stub.seed("review_speech");
  // Each time it was asked for: was it sent? (What the page gets is the
  // document in either case.)
  const sent: boolean[] = [];
  page.on("requestfinished", async (r) => {
    if (r.url() === `${API}/jobs/${job.id}/doc` && r.method() === "GET") sent.push((await r.sizes()).responseBodySize > 0);
  });
  await openWithStorage(page, "/imprint", TOUR_DONE);
  const words = await openWords(page, job.id);
  expect(sent.splice(0)).toContain(true);
  expect(await openWords(page, job.id)).toEqual(words);
  await expect.poll(() => sent.length).toBeGreaterThan(0);
  expect(sent.splice(0)).not.toContain(true);
  // Somebody else fixes a word meanwhile.
  const { doc: now, rev } = await stub.doc(job.id);
  const saved = await stub.api.patch(`/jobs/${job.id}/doc`, {
    data: { base_rev: rev, rev: rev + 1, words: { upsert: [{ ...now.words[0], text: "Everybody" }] } },
  });
  expect(saved.status(), await saved.text()).toBe(200);
  expect(await openWords(page, job.id)).toEqual(["Everybody", ...words.slice(1)]);
  expect(sent.splice(0)).toContain(true);
});
