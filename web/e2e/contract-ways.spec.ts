/**
 * "Verträge hier kündigen" (§ 312k BGB) and "Vertrag widerrufen" (§ 356a BGB):
 * one click away for whoever may have a contract, in the footer of every page
 * and in the settings; nothing of them for whoever never ordered, and nowhere
 * before plans are sold. Which of them somebody sees is a pure function
 * (lib/selling/waysOut, a unit test for every row); this is the way there.
 */
import type { Locator, Page } from "@playwright/test";
import { horizontalOverflow } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, signedIn, signedInCustomer, test, testEmail } from "./support/fixtures";
import { cancelLink, openKnown, PHONE, phoneFont, SALE, signIn, speak, tappable, visit, withdrawLink } from "./support/selling";

const footer = (page: Page) => page.locator("footer");
const title = (page: Page) => page.getByRole("heading", { level: 1 });
const legal = (page: Page) => page.getByTestId("settings-legal");
/** Stands out as a button does, by an edge all around it … */
const standsOut = (link: Locator) => expect(link).toHaveCSS("border-left-width", "1px");
/** … or is one link among others. */
const isPlain = (link: Locator) => expect(link).toHaveCSS("border-left-width", "0px");

test.describe("while plans are sold", () => {
  test.beforeEach(({ stub }) => stub.selling());

  test("signed out, both stand in the footer of every page, each a click from its form", PHONE, async ({ page }) => {
    await speak(page, "de");
    for (const path of ["/", "/de", "/pricing", "/sign-in", "/imprint", "/privacy", "/terms", "/data", "/gibt-es-nicht"]) {
      await visit(page, path);
      const [cancel, withdraw] = [cancelLink(footer(page)), withdrawLink(footer(page))];
      await expect(cancel, path).toBeVisible();
      await expect(withdraw, path).toBeVisible();
      await tappable(cancel, withdraw);
      await standsOut(withdraw);
      expect(await horizontalOverflow(page), path).toBeLessThanOrEqual(0);
    }
    await visit(page, "/imprint");
    await cancelLink(footer(page)).click();
    await expect(page).toHaveURL(`${WEB}/cancel`);
    await expect(title(page)).toHaveText("Vertrag kündigen");
    await page.goBack();
    await withdrawLink(footer(page)).click();
    await expect(page).toHaveURL(`${WEB}/withdraw`);
    await expect(title(page)).toHaveText("Vertrag widerrufen");
  });

  test("a page in German leads to the German form, also in an English browser", SALE, async ({ page }) => {
    await visit(page, "/de");
    await cancelLink(footer(page)).click();
    await expect(title(page)).toHaveText("Vertrag kündigen");
    await expect(page.getByRole("button", { name: "Jetzt kündigen", exact: true })).toBeVisible();
    // The app itself stays as it was.
    await visit(page, "/");
    await withdrawLink(footer(page), "Withdraw from contract").click();
    await expect(title(page)).toHaveText("Withdraw from contract");
    await expect(page.getByRole("button", { name: "Confirm withdrawal", exact: true })).toBeVisible();
  });

  test("whoever has ordered has both in the app and in the settings", PHONE, async ({ page, stub }) => {
    await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    for (const path of ["/app", "/app/account", "/"]) {
      await visit(page, path);
      await expect(cancelLink(footer(page)), path).toBeVisible({ timeout: 30_000 });
      await expect(withdrawLink(footer(page)), path).toBeVisible();
    }
    await visit(page, "/app/settings");
    const [cancel, withdraw] = [cancelLink(legal(page)), withdrawLink(legal(page))];
    await expect(cancel).toBeVisible();
    await standsOut(withdraw);
    await tappable(cancel, withdraw);
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
    await withdraw.click();
    await expect(title(page)).toHaveText("Vertrag widerrufen");
  });

  test("an order that isn't paid yet is a contract too", SALE, async ({ page, stub }) => {
    await signedInCustomer(page, stub, "open");
    await speak(page, "de");
    await visit(page, "/app/settings");
    await expect(cancelLink(legal(page))).toBeVisible();
    await standsOut(withdrawLink(legal(page)));
  });

  test("after the last day withdrawing is one more link, no button any more", SALE, async ({ page, stub }) => {
    await signedInCustomer(page, stub, "active", { days: 20 });
    await speak(page, "de");
    await visit(page, "/app");
    await expect(cancelLink(footer(page))).toBeVisible({ timeout: 30_000 });
    await isPlain(withdrawLink(footer(page)));
    await visit(page, "/app/settings");
    await expect(withdrawLink(legal(page))).toBeVisible();
    await isPlain(withdrawLink(legal(page)));
    // It still works: the server says what becomes of it.
    await withdrawLink(legal(page)).click();
    await expect(title(page)).toHaveText("Vertrag widerrufen");
  });

  test("whoever never ordered isn't told of a contract", SALE, async ({ page }) => {
    await signedIn(page, { email: testEmail() });
    await speak(page, "de");
    for (const path of ["/", "/imprint", "/app", "/app/settings", "/app/account"]) {
      await openKnown(page, path, { signedIn: true });
      await expect(page.getByRole("link", { name: /kündigen|widerrufen/i }), path).toHaveCount(0);
    }
    // The page about the data is for everybody then.
    await visit(page, "/imprint");
    await expect(footer(page).getByRole("link", { name: "Wo deine Daten liegen" })).toBeVisible();
  });

  test("the server can't say whether plans are sold: whoever may have a contract keeps both", PHONE, async ({ page, stub }) => {
    const config = `${API}/billing/config`;
    await page.route(config, (r) => r.abort());
    await speak(page, "de");
    await visit(page, "/imprint");
    await expect(cancelLink(footer(page))).toBeVisible();
    await standsOut(withdrawLink(footer(page)));
    await signedInCustomer(page, stub, "active", { days: 7 });
    await visit(page, "/app/account");
    const own = page.getByTestId("account-contract");
    await expect(cancelLink(own)).toBeVisible({ timeout: 30_000 });
    await expect(withdrawLink(own)).toBeVisible();
    await expect(cancelLink(footer(page))).toBeVisible();
    await visit(page, "/app/settings");
    await expect(cancelLink(legal(page))).toBeVisible({ timeout: 30_000 });
    // Nobody is told of a contract who never had one; and it is asked again.
    await signedIn(page, { id: "new", email: testEmail("new") });
    const failed = page.waitForEvent("requestfailed", (r) => r.url() === config);
    await visit(page, "/app/account");
    await failed;
    await page.waitForTimeout(400);
    await expect(page.getByRole("link", { name: /kündigen|widerrufen/i })).toHaveCount(0);
    // (listened for before the way is free: the page may ask right then)
    const answered = page.waitForResponse(config, { timeout: 25_000 });
    await page.unroute(config);
    await answered;
  });

  test("a server that hangs: a moment later both are there all the same", SALE, async ({ page, stub }) => {
    const customer = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    let end = () => {};
    const never = new Promise<void>((resolve) => (end = resolve));
    await page.route(`${API}/**`, async (route) => {
      await never;
      await route.abort().catch(() => {});
    });
    for (const user of [null, customer]) {
      await signIn(page, user);
      await visit(page, "/imprint");
      await expect(cancelLink(footer(page))).toBeVisible();
      await standsOut(withdrawLink(footer(page)));
    }
    end();
  });

  test("they come without moving anything", SALE, async ({ page }) => {
    await phoneFont(page); // (so many lines are kept free)
    for (const path of ["/", "/imprint", "/sign-in"]) {
      let answer = () => {};
      const later = new Promise<void>((r) => (answer = r));
      await page.route(`${API}/billing/config`, async (route) => {
        await later;
        await route.continue();
      });
      await visit(page, path);
      // (Somebody signs in with a form that comes later than the page.)
      if (path === "/sign-in") await expect(page.getByRole("main").getByRole("button").last()).toBeVisible();
      const before = await footer(page).boundingBox();
      await expect(cancelLink(footer(page), "Cancel contracts here")).toHaveCount(0);
      answer();
      await expect(cancelLink(footer(page), "Cancel contracts here")).toBeVisible();
      expect(await footer(page).boundingBox(), path).toEqual(before);
      await page.unroute(`${API}/billing/config`);
    }
  });
});

test("before plans are sold there is none of it: no link, no form, no page about the data", PHONE, async ({ page, stub }) => {
  await stub.closedBeta();
  await speak(page, "de");
  const NOTHING = /kündigen|widerrufen|Wo deine Daten liegen/i;
  for (const path of ["/", "/de", "/imprint", "/terms", "/privacy", "/sign-in"]) {
    await openKnown(page, path, { signedIn: false });
    await expect(page.getByRole("link", { name: NOTHING }), path).toHaveCount(0);
  }
  await signedIn(page, { email: testEmail() });
  for (const path of ["/app", "/app/settings", "/app/account"]) {
    await openKnown(page, path, { signedIn: true });
    await expect(page.getByRole("link", { name: NOTHING }), path).toHaveCount(0);
  }
  for (const path of ["/cancel", "/withdraw"]) {
    await visit(page, path);
    await expect(title(page)).toHaveText("Seite nicht gefunden");
    await expect(page.locator("body")).not.toContainText(/Vertrag|kündig|widerr/i);
  }
});
