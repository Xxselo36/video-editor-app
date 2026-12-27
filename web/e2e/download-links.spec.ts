/**
 * The addresses of a finished video with accounts on (E2E_MODE=auth
 * E2E_EDITOR_V2=1): people copy one, or open it in another browser, so it
 * opens the file there without signing in, and nothing but the files of its
 * project. The player's, all of the downloads in the Vorschau after an
 * export, the one in its ⋯ menu too, and the one the share sheet's file comes
 * from. And the players of the v1 app (without E2E_EDITOR_V2).
 */
import type { Locator } from "@playwright/test";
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
  for (const route of ["", "/preview-video", "/proxy-video", "/poster"]) {
    expect(await status(project + route), `${address.pathname}'s token at ${route || "the project"}`).toBe(401);
  }
  for (const route of ["/watch", "/download"]) expect(await status(`/jobs/${other}${route}`), route).toBe(401);
}

/** The address "copy video address" gives. */
const addressOf = async (video: Locator) => {
  await expect(video).toHaveAttribute("src", /[?&]t=/, { timeout: 30_000 });
  return new URL((await video.getAttribute("src"))!);
};

test("the player's address and the downloads' open the files of their project only, without signing in", TAG, async ({ page, stub }) => {
  const user = await signedIn(page);
  const job = await stub.seed("done", { owner: user.id });
  const other = await stub.seed("done", { owner: user.id });
  await page.goto(`/app/p/${job.id}`);
  await expect(vorschau(page)).toBeVisible({ timeout: 45_000 });
  const player = await addressOf(page.getByTestId("preview-video"));
  expect(player.pathname).toBe(`/jobs/${job.id}/watch`);
  await opensItsFileOnly(player, other.id);
  const files = page.locator('a[href*="/download?"], a[href*="/captions."]');
  await expect(files.last()).toHaveAttribute("href", /[?&]t=/);
  await page.getByTestId("job-card-menu").click();
  await expect(page.getByTestId("job-card-download")).toBeVisible();
  const shown = await files.evaluateAll((links) => links.map((a) => (a as HTMLAnchorElement).href));
  expect(new Set(shown.map((href) => new URL(href).pathname.split("/").pop()))).toEqual(new Set(["download"]));
  for (const href of shown) await opensItsFileOnly(new URL(href), other.id);
  // The caption files have no link any more; their address is as closed.
  for (const kind of ["srt", "vtt"]) {
    const file = new URL(shown[0]);
    file.pathname = `/jobs/${job.id}/captions.${kind}`;
    await opensItsFileOnly(file, other.id);
  }
});

test("with a server from before that the player's address has the account's token", TAG, async ({ page, stub }) => {
  // (While a release is on its way the website may be newer.)
  const user = await signedIn(page);
  const job = await stub.seed("done", { owner: user.id });
  await page.route(`${API}/jobs/${job.id}`, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), watch_token: undefined } });
  });
  await page.goto(`/app/p/${job.id}`);
  const player = await addressOf(page.getByTestId("preview-video"));
  const me = await (await stub.api.get("/me", { headers: { "X-Test-User": user.header } })).json();
  expect(player.searchParams.get("t")).toBe(me.media_token);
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

test("the players of the v1 app have such an address, too", { tag: "@auth" }, async ({ page, stub }) => {
  const user = await signedIn(page);
  const ids = [];
  for (let i = 0; i < 2; i++) ids.push((await stub.seed("done", { owner: user.id })).id);
  await page.goto("/app");
  await page.getByTestId("recent-project").first().click({ timeout: 45_000 });
  const shown = await addressOf(page.getByTestId("dialog-video").locator("video"));
  await page.goto(`/app/p/${ids[0]}`);
  const done = await addressOf(page.locator("video"));
  for (const address of [shown, done]) {
    const project = address.pathname.split("/")[2];
    expect(address.pathname).toBe(`/jobs/${project}/watch`);
    await opensItsFileOnly(address, ids.find((id) => id !== project)!);
  }
});
