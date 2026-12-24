/**
 * The addresses behind the downloads with accounts on (E2E_MODE=auth
 * E2E_EDITOR_V2=1): people copy one, or open it in another browser, so it
 * opens the file there without signing in, and nothing but the files of its
 * project. All of the Vorschau's after an export, the one in its ⋯ menu too,
 * and the one the share sheet's file comes from.
 */
import { expect, signedIn, test } from "./support/fixtures";
import { API } from "./support/env";
import { fakeShareSheet, sharedOnce, tapStillActive, vorschau } from "./support/vorschau";

const TAG = { tag: ["@auth", "@editor-v2", "@safari"] };

/** Another browser with `address`: the file, and with its token nothing else
 *  of this project, nor a file of the `other` one. */
async function opensItsFileOnly(address: URL, other: string) {
  const status = async (path: string) => {
    const r = await fetch(`${API}${path}${address.search}`, { redirect: "manual" });
    await r.body?.cancel();
    return r.status;
  };
  expect(await status(address.pathname), address.pathname).toBe(200);
  const project = address.pathname.split("/").slice(0, 3).join("/");
  for (const route of ["", "/watch", "/preview-video", "/proxy-video", "/poster"]) {
    expect(await status(project + route), `${address.pathname}'s token at ${route || "the project"}`).toBe(401);
  }
  expect(await status(`/jobs/${other}/download`)).toBe(401);
}

test("a download address opens the files of its project only, without signing in", TAG, async ({ page, stub }) => {
  const user = await signedIn(page);
  const job = await stub.seed("done", { owner: user.id });
  const other = await stub.seed("done", { owner: user.id });
  await page.goto(`/app/p/${job.id}`);
  await expect(vorschau(page)).toBeVisible({ timeout: 45_000 });
  const files = page.locator('a[href*="/download?"], a[href*="/captions."]');
  await expect(files.last()).toHaveAttribute("href", /[?&]t=/);
  await page.getByTestId("job-card-menu").click();
  await expect(page.getByTestId("job-card-download")).toBeVisible();
  const shown = await files.evaluateAll((links) => links.map((a) => (a as HTMLAnchorElement).href));
  expect(new Set(shown.map((href) => new URL(href).pathname.split("/").pop()))).toEqual(new Set(["download", "captions.srt", "captions.vtt"]));
  for (const href of shown) await opensItsFileOnly(new URL(href), other.id);
});

test("on a phone the file for the share sheet comes from such an address", TAG, async ({ page, stub }, info) => {
  test.skip(info.project.name === "desktop", "phones only");
  const user = await signedIn(page);
  await fakeShareSheet(page);
  await tapStillActive(page, true);
  const job = await stub.seed("done", { owner: user.id });
  const other = await stub.seed("done", { owner: user.id });
  const asked = page.waitForRequest((r) => r.url().startsWith(`${API}/jobs/${job.id}/download?`) && r.url().includes("as=url"));
  await page.goto(`/app/p/${job.id}`);
  await page.getByTestId("done-share").click({ timeout: 45_000 });
  await sharedOnce(page, "tiktok_3_mistakes_final_cleocuts_9x16.mp4");
  await opensItsFileOnly(new URL((await asked).url()), other.id);
});
