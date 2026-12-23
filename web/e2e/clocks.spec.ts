/**
 * A phone or a laptop whose clock is wrong (E2E_MODE=auth E2E_EDITOR_V2=1):
 * minutes or a day ahead, a day behind. The server says when something began
 * and until when it stays, so its clock says what "now" is (lib/serverClock,
 * unit-tested there): the pages read as on a device that is right.
 */
import type { Page } from "@playwright/test";
import { jobCard, LANG_KEY } from "./support/app";
import { API } from "./support/env";
import { expect, signedIn, test, testEmail, type Stub, type TestUser } from "./support/fixtures";
import { contractToday } from "../src/lib/selling/format";
import { TOUR_DONE, vorschau } from "./support/vorschau";

const TAG = { tag: ["@auth", "@editor-v2"] };
/** Phones run wrong more often than computers: also on an iPhone's WebKit. */
const PHONE = { tag: [...TAG.tag, "@safari"] };

const MIN = 60_000;
const DAY = 1440 * MIN;

/** What time it is at the server (ms). */
const serverNow = async (stub: Stub) => Date.parse((await stub.api.get("/health")).headers()["date"]);

/** An approved account on a German page whose clock is `wrong` ms off. */
async function member(page: Page, stub: Stub, wrong: number): Promise<TestUser> {
  await page.clock.install({ time: (await serverNow(stub)) + wrong });
  const user = await signedIn(page, { email: testEmail() });
  await stub.approve(user.email!);
  await page.evaluate((kv) => Object.entries(kv).forEach(([k, v]) => localStorage.setItem(k, v)), { ...TOUR_DONE, [LANG_KEY]: "de" });
  return user;
}

test.beforeEach(({ stub }) => stub.closedBeta({ CLEO_STORAGE_RULE: "on" }));

test("three minutes ahead: an export that has just begun isn't nearly done", PHONE, async ({ page, stub }) => {
  const user = await member(page, stub, 3 * MIN);
  const job = await stub.seed("review", { owner: user.id, render_seconds: 12 });
  await page.goto(`/app/p/${job.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "ready", { timeout: 45_000 });
  await page.getByTestId("preview-finish").click();
  const pct = page.getByTestId("export-pct");
  await expect(pct).toBeVisible({ timeout: 20_000 });
  // Its first seconds, looked at again and again.
  for (let i = 0; i < 8; i++) {
    if (!(await pct.isVisible())) break;
    expect(parseInt(await pct.innerText()), "percent of an export a few seconds old").toBeLessThan(90);
    await expect(page.getByRole("main")).not.toContainText("Dauert länger als sonst");
    await page.waitForTimeout(500);
  }
  await expect(vorschau(page)).toHaveAttribute("data-state", "done", { timeout: 45_000 });
});

test("three minutes ahead: an analysis says the time it still takes, on the row and on its page", TAG, async ({ page, stub }) => {
  const user = await member(page, stub, 3 * MIN);
  const job = await stub.seed("review", { owner: user.id, filename: "Urlaub.mp4" });
  // Ten minutes of video (175 s of work), begun ten seconds ago.
  const running = { status: "processing", stage: "analyze.transcribe", message: "…", progress: 3, duration: 600, analysis_started_at: (await serverNow(stub)) / 1000 - 10 };
  await page.route(
    (url) => [`${API}/jobs`, `${API}/jobs/status`, `${API}/jobs/${job.id}`].includes(url.origin + url.pathname),
    async (route) => {
      const res = await route.fetch();
      if (res.status() !== 200) return route.fulfill({ response: res });
      const body = await res.json();
      for (const j of Array.isArray(body) ? body : (body.jobs ?? [body])) if (j.id === job.id) Object.assign(j, running);
      const headers = { ...res.headers() };
      delete headers.etag;
      return route.fulfill({ response: res, headers, body: JSON.stringify(body) });
    },
  );
  await page.goto("/app");
  await expect(jobCard(page, "Urlaub").getByTestId("job-card-meta")).toHaveText(/Noch etwa 3 Min\.$/, { timeout: 30_000 });
  await page.goto(`/app/p/${job.id}`);
  await expect(page.getByTestId("processing-eta")).toHaveText("Noch etwa 3 Min.", { timeout: 30_000 });
  await page.unrouteAll({ behavior: "wait" });
});

test("a day ahead: a project on its last day is still there, to edit and to export", PHONE, async ({ page, stub }) => {
  const user = await member(page, stub, DAY);
  // Its time to edit ends in a minute (just before midnight: ended a minute
  // ago). The day named is today either way.
  const now = await serverNow(stub);
  const left = contractToday(now + MIN) === contractToday(now) ? MIN : -MIN;
  const job = await stub.seed("review_speech", { owner: user.id, filename: "Letzter Tag.mp4", age_s: 30 * 86_400 + 3600 - left / 1000 });
  expect(contractToday((await stub.job(job.id))!.edit_until! * 1000)).toBe(contractToday(now));
  await page.goto("/app");
  await expect(jobCard(page, "Letzter Tag").getByTestId("job-card-date")).toHaveText("Wird heute gelöscht. Noch nicht exportiert.", { timeout: 30_000 });
  await page.goto(`/app/p/${job.id}`);
  await expect(vorschau(page)).toHaveAttribute("data-state", "ready", { timeout: 45_000 });
  await expect(page.getByTestId("preview-finish")).toBeEnabled();
});

test("a day behind: a video put up on another device five minutes ago says so", TAG, async ({ page, stub }) => {
  const user = await member(page, stub, -DAY);
  await stub.seed("review_speech", { owner: user.id, filename: "Vom Rechner.mp4", age_s: 300 });
  await page.goto("/app");
  await expect(jobCard(page, "Vom Rechner").getByTestId("job-card-meta")).toHaveText(/vor [56] Min\./, { timeout: 30_000 });
});
