/**
 * Who the signed-in account is, as the browser learns it from GET /me
 * (the closed beta; E2E_MODE=auth E2E_EDITOR_V2=1): the owner, an address
 * the owner approved through the admin API and one nobody approved, each
 * signed in with its e-mail (test auth) and judged by the real access gate
 * of the stub. What the suites of the closed beta and the owner's dashboard
 * stand on; their screens have specs of their own.
 */
import type { Page } from "@playwright/test";
import { accessOf, isOwner, minutesOf } from "../src/lib/access";
import { toMs, type ApiTime, type Me } from "../src/lib/account";
import { API } from "./support/env";
import { expect, OWNER, signedIn, test, testAccount, testEmail, type TestUser } from "./support/fixtures";

const TAG = { tag: ["@auth", "@editor-v2", "@safari"] };

/** GET /me as the app gets it on its way into Settings (`open`), signed in
 *  as `user`. */
async function meInApp(
  page: Page,
  user: Pick<TestUser, "email" | "header">,
  open: () => Promise<unknown> = () => page.goto("/app/settings"),
): Promise<Me> {
  const answered = page.waitForResponse((r) => r.url() === `${API}/me` && r.request().method() === "GET");
  await open();
  const r = await answered;
  expect(r.request().headers()["x-test-user"]).toBe(user.header);
  expect(r.status()).toBe(200);
  await expect(page.getByTestId("settings-account-info")).toContainText(user.email!, { timeout: 30_000 });
  return (await r.json()) as Me;
}

const days = (from: ApiTime, to: ApiTime) => (toMs(to)! - toMs(from)!) / 86_400_000;

test.describe("the closed beta: who GET /me says you are", TAG, () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("the owner: full access, no minutes to run out of, the dashboard's flag", async ({ page }) => {
    const me = await meInApp(page, await signedIn(page, OWNER));
    expect(me).toMatchObject({
      admin: true,
      access: { gate: "on", can_process: true, sources: ["owner"], owner: true, beta: null },
      minutes: { unlimited: true, limit: null, remaining: null },
    });
    expect([accessOf(me), isOwner(me), minutesOf(me)]).toEqual(["owner", true, null]);
  });

  test("an approved address, first signed in on the sign-in page: 300 minutes a month for twelve months from then", async ({ page, stub }) => {
    const [id, email] = [testAccount(), testEmail()];
    await stub.approve(email);
    await page.goto("/sign-in?redirect_url=/app/settings");
    await page.getByTestId("mock-user-id").fill(id);
    await page.getByTestId("mock-user-email").fill(email);
    const me = await meInApp(page, { email, header: `${id};email=${email}` }, () => page.getByTestId("mock-sign-in-submit").click());
    expect(me).toMatchObject({
      admin: false,
      access: { gate: "on", can_process: true, sources: ["beta"], owner: false, beta: { active: true, minutes_per_month: 300 } },
    });
    expect([accessOf(me), isOwner(me)]).toEqual(["beta", false]);
    const minutes = minutesOf(me);
    expect(minutes).toMatchObject({ left: 300, total: 300, used: 0, leftSeconds: 18_000 });
    const { activated_at, until } = me.access!.beta!;
    expect(Math.abs(Date.now() - toMs(activated_at)!)).toBeLessThan(60_000);
    expect([365, 366]).toContain(days(activated_at, until));
    expect([28, 29, 30, 31]).toContain(days(activated_at, minutes!.renewsAt));
    // The owner's list says so too: signed in, the months are running.
    const { emails } = await stub.admin<{ emails: object[] }>("/admin/beta");
    expect(emails).toEqual([expect.objectContaining({ email, status: "active", until })]);
  });

  test("an address nobody approved: signed in, with nothing to process videos on", async ({ page }) => {
    const me = await meInApp(page, await signedIn(page, { email: testEmail() }));
    expect(me).toMatchObject({
      admin: false,
      access: { gate: "on", can_process: false, sources: [], owner: false, beta: null },
      minutes: null,
    });
    expect([accessOf(me), isOwner(me), minutesOf(me)]).toEqual(["none", false, null]);
  });
});

test("the closed beta's settings go with the test that made them: the next one finds every switch off", TAG, async ({ page, stub }) => {
  expect((await stub.info()).phase2).toEqual({ access_gate: "off", cost_guard: "off", owner_configured: false });
  // The owner's address is one like any other then, and nobody is refused.
  const me = await meInApp(page, await signedIn(page, OWNER));
  expect(me).toMatchObject({ admin: false, access: { gate: "off", can_process: true, sources: [] }, minutes: null });
  expect([accessOf(me), isOwner(me)]).toEqual(["unknown", false]);
});
