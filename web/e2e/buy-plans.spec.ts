/**
 * The price page and its list of plans while they are for sale (components/
 * billing/PricingView, PlanPicker), and every other way that leads to a plan.
 * Prices, minutes and the notes are the server's: nothing here knows one.
 */
import { fmtCents, contractDayShort } from "../src/lib/selling/format";
import { chooseFile, horizontalOverflow, LANGS } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, signedIn, signedInCustomer, test, testAccount, testEmail } from "./support/fixtures";
import { meOf, moved, PHONE, read, SALE, saleOf, speak, tappable } from "./support/selling";

/** Also in the build of the closed beta, which has no word about plans. */
const BETA_TOO = { tag: [...PHONE.tag, "@auth", "@editor-v2"] };

test("three plans, one choice, one button, and from there through a new account to the order", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const { plans, notes } = await saleOf(stub);
  await page.goto("/pricing");
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Everything included. You pick the minutes.");
  const list = main.getByRole("group", { name: "Plan" });
  const radio = (name: string) => list.getByRole("radio", { name: new RegExp(`^${name}\\b`) });
  await expect(list.getByRole("radio")).toHaveCount(3);
  for (const { name, price, minutes } of plans) {
    await expect(radio(name)).toHaveAccessibleName(
      // The price with what it is for, then what one gets.
      new RegExp(`${fmtCents(price!, "en").replace(/[$.]/g, "\\$&")} per month.*\\b${minutes} minutes.*about ${minutes / 3} short or ${minutes / 30} long`),
    );
  }
  await expect(radio("Pro")).toHaveAccessibleName(/Recommended/);
  await expect(radio("Pro")).toBeChecked();
  await expect(main.getByRole("link", { name: "Continue with Pro" })).toBeVisible();

  // The order begins here: how one can pay, who can order, what the minutes
  // are, in the server's words.
  for (const note of [notes!.pay, notes!.countries, notes!.minutes]) {
    const said = main.locator('[lang="de"]').filter({ hasText: note });
    await expect(said.last()).toBeVisible();
  }
  await expect(main).toContainText("Cancel any month. Prices include VAT.");
  await expect(main).toContainText("Orders and contracts are in German only.");
  await expect(main.getByRole("heading", { name: "In every plan" })).toBeVisible();
  await expect(main).toContainText("3 exports per video");

  // The whole card is the target (its radio lies over it).
  await list.getByText("630 minutes").click({ force: true });
  await expect(radio("Studio")).toBeChecked();
  await main.getByRole("link", { name: "Continue with Studio" }).click();

  // No account yet: one is made, and then it goes on where they were.
  await expect(page).toHaveURL(`${WEB}/sign-up?redirect_url=${encodeURIComponent(`${WEB}/pricing/order/studio`)}`);
  await page.getByTestId("mock-user-id").fill(testAccount());
  await page.getByTestId("mock-user-email").fill(testEmail());
  await page.getByTestId("mock-sign-in-submit").click();
  await expect(page).toHaveURL(`${WEB}/pricing/order/studio`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("CleoCuts Studio");

  // "Zurück" finds the plan they chose.
  await page.getByRole("link", { name: "Zurück" }).click();
  await expect(page).toHaveURL(`${WEB}/pricing`);
  await expect(radio("Studio")).toBeChecked();
  // Signed in now: straight to the order page.
  await expect(main.getByRole("link", { name: "Continue with Studio" })).toHaveAttribute("href", "/pricing/order/studio");
});

test("the list works with the keyboard alone, and shows where it is", SALE, async ({ page, stub }, info) => {
  test.skip(info.project.name !== "desktop", "a keyboard");
  await stub.selling();
  await signedIn(page, { email: testEmail() });
  await page.goto("/pricing");
  const pro = page.getByRole("radio", { name: /^Pro/ });
  await expect(pro).toBeChecked();
  await pro.focus();
  await page.keyboard.press("ArrowDown");
  const studio = page.getByRole("radio", { name: /^Studio/ });
  await expect(studio).toBeFocused();
  await expect(studio).toBeChecked();
  const ring = (el: Element) => getComputedStyle(el.closest("label")!).outlineStyle;
  expect(await studio.evaluate(ring)).toBe("solid");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Continue with Studio" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`${WEB}/pricing/order/studio`);
});

test("nothing moves when the plans arrive", SALE, async ({ page, stub }) => {
  await stub.selling();
  let arrive = () => {};
  const late = new Promise<void>((resolve) => (arrive = resolve));
  await page.route(`${API}/billing/config`, async (route) => {
    await late;
    await route.continue();
  });
  await page.goto("/pricing");
  const below = page.getByRole("heading", { name: "In every plan" });
  await expect(below).toBeVisible();
  const footer = page.getByRole("contentinfo");
  const [before, foot] = [(await below.boundingBox())!.y, (await footer.boundingBox())!.y];
  arrive();
  await expect(page.getByRole("link", { name: "Continue with Pro" })).toBeVisible();
  expect(Math.abs((await below.boundingBox())!.y - before)).toBeLessThanOrEqual(3);
  expect(Math.abs((await footer.boundingBox())!.y - foot)).toBeLessThanOrEqual(6);
  expect(await moved(page)).toBeLessThan(0.01);
});

test("a small phone shows all of it in every language, without scrolling sideways", SALE, async ({ page, stub }, info) => {
  test.skip(info.project.name !== "desktop", "once is enough: the size is set here");
  await stub.selling();
  await page.setViewportSize({ width: 320, height: 568 });
  for (const lang of LANGS) {
    await speak(page, lang);
    await page.goto("/pricing");
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    await expect(page.getByRole("radio")).toHaveCount(3);
    // (English is in every page.)
    if (lang !== "en") await expect(page.locator(`html[data-i18n~="${lang}"]`)).toHaveCount(1);
    expect(await horizontalOverflow(page), lang).toBeLessThanOrEqual(0);
    // No placeholder left open, no key without its words.
    expect(await page.getByRole("main").innerText(), lang).not.toMatch(/[{}]|site\.|app\./);
  }
});

test("zoomed in the price stands below the plan's name, never over it", SALE, async ({ page, stub }) => {
  await stub.selling();
  await page.goto("/pricing");
  const radio = page.getByRole("radio", { name: /^Studio/ });
  const card = page.locator("label").filter({ has: radio });
  for (const width of [195, 260, 320]) {
    await page.setViewportSize({ width, height: 640 });
    const [name, price] = [card.getByText("Studio", { exact: true }), card.getByText("€69.99")];
    const [a, b] = [(await name.boundingBox())!, (await price.boundingBox())!];
    const apart = a.x + a.width <= b.x || a.y + a.height <= b.y + 1;
    expect(apart, `at ${width} px: ${JSON.stringify([a, b])}`).toBe(true);
  }
});

test("whoever reads the app in German needs no word on the language of a contract", SALE, async ({ page, stub }) => {
  await stub.selling();
  await speak(page, "de");
  await page.goto("/pricing");
  await expect(page.getByRole("link", { name: "Weiter mit Pro" })).toBeVisible();
  await expect(page.getByRole("main")).not.toContainText("in German only");
});

test("a tab that was open before the sale began learns of it when it is looked at again", SALE, async ({ page, stub }) => {
  await page.clock.install();
  await page.goto("/pricing");
  const main = page.getByRole("main");
  await expect(main).toContainText("There are no plans to buy yet.");
  await stub.selling();
  const look = () => page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await page.clock.fastForward("05:00");
  await look();
  await expect(main).toContainText("There are no plans to buy yet.");
  await page.clock.fastForward("06:00");
  await look();
  await expect(main.getByRole("link", { name: "Continue with Pro" })).toBeVisible();
});

test("while selling is paused the plans can be read, and nothing can be ordered", PHONE, async ({ page, stub }) => {
  await stub.selling({ env: { CLEO_SALE_PAUSED: 1 } });
  const { plans } = await saleOf(stub);
  await page.goto("/pricing");
  const main = page.getByRole("main");
  await expect(main).toContainText("We aren't selling plans at the moment. If you already have one, it goes on as normal.");
  await expect(main.getByRole("listitem").filter({ hasText: "minutes" }).filter({ hasText: "per month" })).toHaveCount(plans.length);
  await expect(main.getByRole("radio")).toHaveCount(0);
  await expect(main.getByRole("link")).toHaveCount(0);
});

test("a customer's own plan can't be picked, the others lead to a change", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "active", { plan: "pro" });
  await page.goto("/pricing");
  const own = page.getByRole("radio", { name: /^Pro Your current plan/ });
  await expect(own).toBeDisabled();
  await expect(page.getByRole("radio", { name: /^Studio/ })).toBeChecked();
  await expect(page.getByText("Recommended")).toHaveCount(0);
  await page.getByRole("radio", { name: /^Starter/ }).check();
  await page.getByRole("link", { name: "Continue with Starter" }).click();
  await expect(page).toHaveURL(`${WEB}/app/account/plan/starter`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Wechsel zu CleoCuts Starter");
});

test("a booked smaller plan can't be picked either, and says from when on it holds", SALE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "smaller", { plan: "pro" });
  const { change } = (await meOf(stub, user)).contract!;
  const day = read(contractDayShort(change!.starts_at, "de"));
  await speak(page, "de");
  await page.goto("/app/account/plan");
  await expect(page.getByRole("radio", { name: new RegExp(`^${change!.plan_name} Ab ${day}`) })).toBeDisabled();
  await expect(page.getByRole("radio", { name: /^Pro Dein aktueller Tarif/ })).toBeDisabled();
  await expect(page.getByRole("link", { name: "Weiter mit Studio" })).toBeVisible();
});

test("the server can't be reached: it says so, and tries again", SALE, async ({ page, stub }) => {
  await stub.selling();
  await page.route(`${API}/billing/config`, (route) => route.abort());
  await page.goto("/pricing");
  const failed = page.getByRole("main").getByRole("alert");
  await expect(failed).toContainText("Couldn't load the plans.");
  await page.unroute(`${API}/billing/config`);
  await failed.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("link", { name: "Continue with Pro" })).toBeVisible();
});

test("while nothing is sold it says so, and no other address knows of a plan", BETA_TOO, async ({ page, stub }) => {
  expect((await stub.info()).selling.on).toBeNull();
  await page.goto("/pricing");
  const main = page.getByRole("main");
  await expect(main).toContainText("There are no plans to buy yet.");
  await expect(main.getByRole("heading", { level: 1 })).toHaveText("Pricing");
  await signedIn(page, { email: testEmail() });
  for (const path of ["/pricing/order/pro", "/app/account/plan", "/app/account/plan/studio"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }), path).toHaveText("Page not found");
    await expect(page.getByRole("main"), path).not.toContainText(/plan|price|order|€/i);
    await expect(page, path).toHaveTitle(/^Page not found/);
  }
});

test.describe("every way to a plan", () => {
  test("an account without one is led to the plans, and with an order that waits to that", SALE, async ({ page, stub }) => {
    await stub.selling();
    await signedIn(page, { email: testEmail() });
    await page.goto("/app/new");
    const way = page.getByRole("link", { name: "Choose a plan to upload" });
    await expect(way).toHaveAttribute("href", "/pricing");
    // Ordered already: nobody is asked to choose once more.
    await signedInCustomer(page, stub, "open");
    await page.goto("/app/new");
    const pay = page.getByRole("link", { name: "Your order isn't paid yet" });
    await expect(way).toHaveCount(0);
    await pay.click();
    await expect(page).toHaveURL(`${WEB}/pricing/order`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Bestellt, noch nicht bezahlt");
    await signedInCustomer(page, stub, "paid", { id: "paid" });
    await speak(page, "de");
    await page.goto("/app/new");
    await expect(page.getByRole("link", { name: "Dein Tarif startet gleich" })).toHaveAttribute("href", "/app/account");
    await expect(page.getByRole("main")).not.toContainText("Wähle einen Tarif");
  });

  test("a video picked while a plan is ordered: nobody is asked to choose one, the dialog says how it stands", PHONE, async ({ page, stub }) => {
    await stub.selling();
    await speak(page, "de");
    const picked = async () => {
      await page.goto("/app/new");
      await expect(page.getByTestId("start-minutes")).toBeVisible();
      await chooseFile(page, { name: "urlaub.mp4", mimeType: "video/mp4", buffer: Buffer.alloc(50_000, 1) });
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await expect(dialog).not.toContainText("Wähle einen Tarif");
      return dialog;
    };
    await signedInCustomer(page, stub, "paid", { id: "paid" });
    const paid = await picked();
    await expect(paid).toHaveAccessibleName("Dein Tarif startet gleich");
    await expect(paid).toContainText("Deine Zahlung ist da. Versuch es in einem Moment noch einmal.");
    // Its links lead on, and it doesn't come along.
    await paid.getByRole("link", { name: "Zum Konto" }).click();
    await expect(page).toHaveURL(`${WEB}/app/account`);
    await expect(paid).toHaveCount(0);
    await signedInCustomer(page, stub, "open");
    const open = await picked();
    await expect(open).toHaveAccessibleName("Deine Bestellung ist noch nicht bezahlt");
    await tappable(...(await open.getByRole("link").or(open.getByRole("button")).all()));
    await open.getByRole("link", { name: "Zur Bestellung" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Bestellt, noch nicht bezahlt");
    await page.goBack();
    await expect(page.getByTestId("start-minutes")).toBeVisible();
    await expect(open).toHaveCount(0);
  });

  test("too few minutes for a video lead to a bigger plan, if there is one", SALE, async ({ page, stub }) => {
    await stub.selling();
    // (The page doesn't know how long it is: the server says no.)
    const refused = async () => {
      await page.route("**/uploads/multipart/init", (route) =>
        route.fulfill({
          status: 402,
          json: { detail: { code: "quota_exceeded", remaining_seconds: 60, needed_seconds: 600 }, code: "quota_exceeded" },
        }),
      );
      await page.goto("/app/new");
      await expect(page.getByTestId("start-minutes")).toBeVisible();
      await chooseFile(page, { name: "zu lang.mp4", mimeType: "video/mp4", buffer: Buffer.alloc(50_000, 1) });
      const dialog = page.getByTestId("dialog-paywall");
      await expect(dialog).toContainText("Not enough minutes left");
      return dialog;
    };
    await signedInCustomer(page, stub, "active", { id: "big", plan: "studio" });
    await expect((await refused()).getByRole("link")).toHaveCount(0);
    await signedInCustomer(page, stub, "active", { plan: "pro" });
    await (await refused()).getByRole("link", { name: "Change plan" }).click();
    await expect(page).toHaveURL(`${WEB}/app/account/plan`);
    await expect(page.getByTestId("dialog-paywall")).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Continue with Studio" })).toBeVisible();
  });
});
