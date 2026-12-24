/**
 * Einstellungen with accounts (PR3 plan D16): the account's email, plan
 * and minutes, "Account & plan" to /app/account, which counts as
 * Einstellungen in the menu; Your data says the projects are kept in the
 * account, and "Delete all my projects" deletes the account's. The auth
 * run's build is v1 by default: ?editor=v2 switches this browser to v2
 * (and its shell).
 */
import { expect, signedIn, test } from "./support/fixtures";
import { API, WEB } from "./support/env";

test.describe("accounts on (test auth)", { tag: "@auth" }, () => {
  test("Settings shows the account and leads to Account & plan", async ({ page }, info) => {
    const mobile = Boolean(info.project.use.isMobile);
    const user = await signedIn(page, { plan: "pro" });
    // The account as the server tells it, with billing on (the stub has
    // none): its email, plan and minutes.
    await page.route(`${API}/me`, async (route) => {
      const res = await route.fetch();
      const body = (await res.json()) as Record<string, unknown>;
      Object.assign(body, {
        user: { ...((body.user as object) ?? {}), id: user.id, email: "creator@example.com" },
        billing: { enabled: true, enforce: true },
        plan: "pro",
        minutes: { limit: 300, used: 42, remaining: 258 },
      });
      return route.fulfill({ response: res, body: JSON.stringify(body) });
    });
    await page.goto("/app/settings?editor=v2");
    const settings = page.getByTestId("settings");
    await expect(settings).toBeVisible({ timeout: 30_000 });
    const account = page.getByTestId("settings-account");
    await expect(account).toHaveText(/Account & plan/);
    const row = page.getByTestId("settings-account-info");
    await expect(row).toContainText("creator@example.com");
    await expect(row).toContainText("Pro · 42 of 300 min used");
    // Billing on: the way to the plans instead of the beta note.
    await expect(settings.getByRole("link", { name: "Pricing" })).toBeVisible();
    await expect(settings).not.toContainText("You're using the CleoCuts beta.");
    // Its avatar menu (sign out: the shell has no header) is big enough
    // to tap.
    await expect.poll(async () => (await settings.getByTestId("mock-sign-out").boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
    await account.click();
    await expect(page).toHaveURL(`${WEB}/app/account`);
    // In the shell: no page header of its own, Settings marked in the menu.
    await expect(page.getByTestId("app-shell")).toBeVisible();
    await expect(page.getByTestId(mobile ? "tabbar" : "sidebar").locator('a[href="/app/settings"]')).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(page.getByRole("heading", { level: 1, name: "Account" })).toHaveCount(1);
  });

  test("Your data: kept in the account; Delete all my projects deletes the account's projects", async ({ page, stub }) => {
    const user = await signedIn(page);
    const own = [
      await stub.seed("done", { owner: user.id, filename: "Eins.mp4" }),
      await stub.seed("done", { owner: user.id, filename: "Zwei.mp4" }),
    ];
    await page.goto("/app/settings?editor=v2");
    await expect(page.getByTestId("settings")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("settings-data-where")).toContainText("In your account");
    // Counted once the account's list is here (every device's projects).
    const row = page.getByTestId("settings-delete-all");
    await expect(row).toBeEnabled({ timeout: 30_000 });
    await row.click();
    await expect(page.getByTestId("delete-all-body")).toHaveText(
      "2 projects and their videos will be deleted, here and on our servers. This can't be undone.",
    );
    await page.getByTestId("delete-all-confirm").click();
    await expect(page.getByTestId("dialog-delete-all")).toHaveCount(0);
    await expect(page.getByTestId("settings-delete-all-note")).toHaveText("All projects deleted.");
    for (const job of own) expect(await stub.job(job.id), job.id).toBeNull();
  });

  test("the old app has no Settings: the account page deletes the account itself", async ({ page, stub }) => {
    const user = await signedIn(page);
    const own = await stub.seed("done", { owner: user.id, filename: "Eins.mp4" });
    await page.goto("/app/account");
    await page.getByTestId("settings-delete-account").click({ timeout: 30_000 });
    await expect(page.getByTestId("delete-account-body")).toContainText("Your account and all projects and videos are gone then. This can't be undone.");
    await page.getByTestId("delete-account-confirm").click();
    await expect(page).toHaveURL(`${WEB}/deleted`, { timeout: 30_000 });
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Your account is deleted");
    expect(await stub.job(own.id)).toBeNull();
    await page.goto("/app");
    await expect(page.getByTestId("mock-sign-in")).toBeVisible({ timeout: 30_000 });
  });

  test("Your data: the account's list doesn't load — the row says so and asks again; nothing is offered to delete meanwhile", async ({ page, stub }) => {
    const user = await signedIn(page);
    await stub.seed("done", { owner: user.id, filename: "Eins.mp4" });
    // The account's list (GET /jobs) fails until the network is back.
    let down = true;
    await page.route(
      (url) => url.pathname === "/jobs",
      (route) => (down ? route.fulfill({ status: 503, contentType: "application/json", body: "{}" }) : route.fallback()),
    );
    await page.goto("/app/settings?editor=v2");
    await expect(page.getByTestId("settings")).toBeVisible({ timeout: 30_000 });
    const row = page.getByTestId("settings-delete-all");
    // (Review SR-1: disabled with no reason and no way to ask again.)
    await expect(page.getByTestId("settings-delete-all-note")).toHaveText(
      "Couldn't load your projects. Check your connection and try again.",
      { timeout: 30_000 },
    );
    await expect(row).toBeDisabled();
    down = false;
    await page.getByTestId("settings-delete-all-retry").click();
    await expect(row).toBeEnabled({ timeout: 30_000 });
    await expect(page.getByTestId("settings-delete-all-retry")).toHaveCount(0);
    await row.click();
    await expect(page.getByTestId("delete-all-body")).toHaveText(
      "1 project and its videos will be deleted, here and on our servers. This can't be undone.",
    );
  });
});
