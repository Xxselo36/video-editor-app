/**
 * The addresses behind the downloads with accounts on (E2E_MODE=auth
 * E2E_EDITOR_V2=1): people copy one, or open it in another browser, so it
 * opens the file there without signing in, and nothing but the files of its
 * project. All of the Vorschau's after an export, the one in its ⋯ menu too.
 */
import { expect, signedIn, test } from "./support/fixtures";
import { API } from "./support/env";
import { vorschau } from "./support/vorschau";

test("a download address opens the files of its project only, without signing in", { tag: ["@auth", "@editor-v2", "@safari"] }, async ({ page, stub }) => {
  const user = await signedIn(page);
  const job = await stub.seed("done", { owner: user.id, filename: "mine.mp4" });
  const other = await stub.seed("done", { owner: user.id, filename: "other.mp4" });
  // Another browser: no sign-in, only the address.
  const status = async (path: string, address: URL) => {
    const r = await fetch(`${API}/jobs/${path}${address.search}`, { redirect: "manual" });
    await r.body?.cancel();
    return r.status;
  };

  await page.goto(`/app/p/${job.id}`);
  await expect(vorschau(page)).toBeVisible({ timeout: 45_000 });
  const files = page.locator('a[href*="/download?"], a[href*="/captions."]');
  await expect(files.last()).toHaveAttribute("href", /[?&]t=/);
  const shown = await files.evaluateAll((links) => links.map((a) => (a as HTMLAnchorElement).href));
  expect(new Set(shown.map((href) => new URL(href).pathname.split("/").pop()))).toEqual(new Set(["download", "captions.srt", "captions.vtt"]));

  await page.getByTestId("job-card-menu").click();
  shown.push(await page.getByTestId("job-card-download").evaluate((a) => (a as HTMLAnchorElement).href));

  for (const address of shown.map((href) => new URL(href))) {
    expect(await status(address.pathname.replace("/jobs/", ""), address), address.pathname).toBe(200);
    for (const route of ["", "/watch", "/preview-video", "/proxy-video", "/poster"]) {
      expect(await status(job.id + route, address), route).toBe(401);
    }
    expect(await status(`${other.id}/download`, address)).toBe(401);
  }
});
