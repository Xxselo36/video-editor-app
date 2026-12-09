/**
 * A new version goes live while the app is open (lib/chunkReload): the
 * build in the browser asks for chunks the server no longer has (404).
 * Never the error page ("Etwas ist schiefgelaufen") for that: the screen
 * reloads into the new version by itself (the owner, Dec 2026: the error
 * page right after "Los geht's", Projekte fine after "Seite neu laden").
 * A chunk that fails again after that reload: the error page, no reload
 * loop.
 *
 * The deploy here: from a moment on every chunk not loaded yet answers
 * 404, until the next page load (a real deploy's chunks have new names:
 * the reloaded page finds its own). A broken one: the chunks that failed
 * keep failing after it, the reloaded page's own chunk among them.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { chooseFile, jobCard, job as stored, JOBS, LANG_KEY, openWithStorage, startGo } from "./support/app";
import { WEB } from "./support/env";
import { TOUR_DONE, vorschau } from "./support/vorschau";

const V2 = { tag: "@editor-v2" };

type Deploy = {
  /** From now on the chunks of this page's build are gone. */
  goLive: () => void;
  /** Page loads (documents) since goLive. */
  loads: () => number;
  /** Times the error page showed (in any page load). */
  errorPages: () => number;
  /** The chunks that answered 404. */
  failed: () => string[];
  /** No chunk requested for a second. */
  chunksQuiet: () => Promise<void>;
};

/** The chunks only `screen` (a client component of the page) needs, as
 *  the page's HTML lists them: its client reference's chunks less those
 *  of every other reference (the layouts', the error boundaries'). */
function ownChunks(html: string, screen: string): string[] {
  const refs = [...html.matchAll(/I\[\d+,\[([^\]]*)\],\\"(\w+)\\"/g)].map((m) => ({
    name: m[2],
    chunks: [...m[1].matchAll(/\/_next\/static\/chunks\/[\w.-]+\.js/g)].map((c) => c[0]),
  }));
  const others = new Set(refs.filter((r) => r.name !== screen).flatMap((r) => r.chunks));
  return [...new Set(refs.filter((r) => r.name === screen).flatMap((r) => r.chunks))].filter((c) => !others.has(c));
}

/** "new": the next page load is the new version (its chunks load);
 *  "broken": the chunks that failed keep failing after it, and so does
 *  the chunk of `screen`, the reloaded page's own (CI, Dec 2026: it was
 *  among the chunks that failed before the reload). */
async function deploy(page: Page, kind: "new" | "broken", screen?: string): Promise<Deploy> {
  let gone = false;
  let loads = 0;
  let errorPages = 0;
  const failed = new Set<string>();
  let chunkAt = Date.now();
  await page.route(`${WEB}/_next/static/chunks/**`, async (route) => {
    const url = route.request().url();
    chunkAt = Date.now();
    if (gone) failed.add(url);
    if (gone || (kind === "broken" && failed.has(url))) {
      await route.fulfill({ status: 404, contentType: "text/plain", body: "Not Found" });
      return;
    }
    // A broken deploy on a slow phone (and the CI runner): after the
    // reload the chunk that fails has answered before the page's other
    // scripts have arrived and run, Turbopack's runtime among them — the
    // 404 is over before anything waits for that chunk (app/layout.tsx,
    // CHUNK_RETRY_SCRIPT).
    if (kind === "broken" && loads > 0) await new Promise((r) => setTimeout(r, 1_000));
    await route.fallback();
  });
  await page.route(
    (url) => url.origin === WEB && url.pathname.startsWith("/app"),
    async (route) => {
      if (route.request().resourceType() !== "document" || route.request().frame() !== page.mainFrame()) {
        await route.fallback();
        return;
      }
      const reload = gone;
      if (gone) loads++;
      gone = false;
      if (!reload || kind !== "broken" || !screen) {
        await route.fallback();
        return;
      }
      const res = await route.fetch();
      const html = await res.text();
      const own = ownChunks(html, screen);
      expect(own, `${screen}'s own chunk in the page`).not.toHaveLength(0);
      for (const c of own) failed.add(`${WEB}${c}`);
      await route.fulfill({ response: res, body: html });
    },
  );
  page.on("console", (m) => {
    if (m.text() === "error-page") errorPages++;
  });
  // Says when the error page's heading shows (it may stay for a moment
  // only: a reload follows).
  await page.addInitScript(() => {
    let said = false;
    new MutationObserver(() => {
      if (said) return;
      const h = Array.from(document.querySelectorAll("h1")).find((e) => /schiefgelaufen/.test(e.textContent ?? ""));
      if (h) {
        said = true;
        console.log("error-page");
      }
    }).observe(document, { childList: true, subtree: true });
  });
  return {
    goLive: () => {
      gone = true;
    },
    loads: () => loads,
    errorPages: () => errorPages,
    failed: () => [...failed].map((u) => new URL(u).pathname),
    chunksQuiet: () => expect.poll(() => Date.now() - chunkAt, { timeout: 30_000 }).toBeGreaterThan(1_000).then(() => {}),
  };
}

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("a new version goes live while the video uploads: “Los geht's” still lands on Projekte, no error page", V2, async ({ page, stub }, info) => {
  const name = `neue-version-${info.project.name}.mp4`;
  await stub.config({ by_filename: { [name]: { analysis_seconds: 10 } } });
  const d = await deploy(page, "new");
  await openWithStorage(page, "/app/new", { [LANG_KEY]: "de", ...TOUR_DONE });
  await chooseFile(page, { name, mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await d.chunksQuiet();
  d.goLive();
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 60_000 });
  const row = jobCard(page, name.replace(/\.mp4$/, ""));
  await expect(row).toBeVisible({ timeout: 30_000 });
  await expect(row).toHaveAttribute("data-state", "ready", { timeout: 60_000 });
  expect(d.errorPages()).toBe(0);
  // Projekte's chunk is the new version's: one reload.
  expect(d.failed().length).toBeGreaterThan(0);
  expect(d.loads()).toBe(1);
});

test("a new version goes live on the Exportiert screen: “Neues Video” reloads into it, no error page", V2, async ({ page, stub }) => {
  const done = await stub.seed("done");
  const d = await deploy(page, "new");
  await openWithStorage(page, "/imprint", { [LANG_KEY]: "de", ...TOUR_DONE, [JOBS]: [stored(done.id, done.filename)] });
  await page.evaluate((id) => sessionStorage.setItem("cleocuts.justExported.v1", id), done.id);
  await page.goto(`/app/p/${done.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
  await d.chunksQuiet();
  d.goLive();
  await page.getByTestId("done-new-video").click();
  // The new version's start screen, after one reload.
  await expect(page.getByTestId("upload-dropzone")).toBeVisible({ timeout: 30_000 });
  await expect(page).toHaveURL(`${WEB}/app/new`);
  expect(d.loads()).toBe(1);
  expect(d.errorPages()).toBe(0);
});

test("chunks that fail again after the reload: the error page, no reload loop", V2, async ({ page, stub }) => {
  const done = await stub.seed("done");
  const d = await deploy(page, "broken", "NewVideoPage");
  await openWithStorage(page, "/imprint", { [LANG_KEY]: "de", ...TOUR_DONE, [JOBS]: [stored(done.id, done.filename)] });
  await page.evaluate((id) => sessionStorage.setItem("cleocuts.justExported.v1", id), done.id);
  await page.goto(`/app/p/${done.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 30_000 });
  await d.chunksQuiet();
  d.goLive();
  await page.getByTestId("done-new-video").click();
  await expect(page.getByRole("heading", { name: "Etwas ist schiefgelaufen" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Seite neu laden" })).toBeVisible();
  // One reload, then it stays.
  await page.waitForTimeout(3_000);
  expect(d.loads()).toBe(1);
});
