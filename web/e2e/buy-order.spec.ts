/**
 * Ordering a plan (/pricing/order) and changing it (/app/account/plan): the
 * server's page as it comes, the ticks, "Zahlungspflichtig bestellen", what
 * the server refuses, and what is there after Stripe. The server is the real
 * one; its page in the place of Stripe's is the stub's.
 */
import type { Locator, Page } from "@playwright/test";
import { contractDay } from "../src/lib/selling/format";
import type { OrderPage } from "../src/lib/selling/types";
import { horizontalOverflow } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, signedIn, signedInCustomer, test, testAccount, testEmail, type StubSelling } from "./support/fixtures";
import { atStripe, endsAt, meOf, moved, order, ORDER, PHONE, phoneFont, quiet, read, SALE, speak, visit } from "./support/selling";

const h1 = (page: Page) => page.getByRole("heading", { level: 1 });
const button = (page: Page) => page.getByRole("button", { name: ORDER, exact: true });

/** Open an order page and get what the server sent for it. */
async function openPage(page: Page, path: string): Promise<OrderPage> {
  const [answer] = await Promise.all([
    page.waitForResponse((r) => /\/billing\/(order|change)\?plan=/.test(r.url()) && r.request().method() === "GET"),
    page.goto(path),
  ]);
  await expect(button(page)).toBeVisible();
  return answer.json();
}

/** Every click that reached the server. */
function clicks(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && /\/billing\/(orders|change)$/.test(r.url())) sent.push(r.postData() ?? "");
  });
  return sent;
}

/** All of the page's words, one after the other. */
const words = (p: OrderPage): string[] =>
  [
    p.title,
    p.steps.lead,
    p.steps.text,
    ...p.facts.filter((f) => f.label).flatMap((f) => [f.label, f.parts.map((x) => (typeof x === "string" ? x : x.text)).join("")]),
    ...p.facts.filter((f) => !f.label).map((f) => f.parts.map((x) => (typeof x === "string" ? x : x.text)).join("")),
    ...p.ticks.flatMap((t) => [t.title, t.text, t.note ?? ""]),
    p.box.title,
    ...p.box.lines,
    ...p.box.prices,
    p.button,
    p.under,
  ].filter(Boolean);

async function showsAll(page: Page, p: OrderPage) {
  const shown = read(await page.getByRole("main").innerText());
  let at = 0;
  for (const text of words(p).map(read)) {
    const found = shown.indexOf(text, at);
    expect(found, `"${text}" stands after what comes before it`).toBeGreaterThanOrEqual(0);
    at = found + text.length;
  }
}

test("a plan is ordered once, paid after coming back, and no word of the server's is missing", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const { id } = await signedIn(page, { email: testEmail() });
  const sent = clicks(page);
  const shown = await openPage(page, "/pricing/order/pro");
  await showsAll(page, shown);
  await expect(page.getByRole("main")).toHaveAttribute("lang", "de");
  // (This browser reads the app in English.)
  const german = page.getByText("Orders and contracts are in German only.");
  await expect(german).toHaveAttribute("lang", "en");
  expect((await german.boundingBox())!.y).toBeLessThan((await h1(page).boundingBox())!.y);
  // Nothing between what is ordered and the button (§ 312j BGB).
  expect(read(await button(page).evaluate((b) => b.previousElementSibling!.textContent!))).toBe(
    read([shown.box.title, ...shown.box.lines, ...shown.box.prices].join("")),
  );

  // Nothing is ticked for them, and without the ticks nothing is sent.
  const ticks = page.getByRole("checkbox");
  await expect(ticks).toHaveCount(shown.ticks.length);
  for (const tick of await ticks.all()) await expect(tick).not.toBeChecked();
  await button(page).click();
  await expect(ticks.first()).toBeFocused();
  await expect(ticks.first()).toBeInViewport();
  await expect(page.getByText(shown.tick_missing)).toHaveCount(shown.ticks.length);
  await expect(ticks.first()).toHaveAccessibleDescription(shown.tick_missing);
  expect(await ticks.first().getAttribute("aria-invalid")).toBe("true");
  await ticks.nth(0).check();
  await ticks.nth(2).check();
  await expect(page.getByText(shown.tick_missing)).toHaveCount(1);
  await button(page).click();
  await expect(ticks.nth(1)).toBeFocused();
  expect(sent).toEqual([]);

  // Tapped twice, ordered once.
  await ticks.nth(1).check();
  await button(page).dblclick();
  await atStripe(page);
  expect(sent).toHaveLength(1);
  expect(JSON.parse(sent[0])).toMatchObject({ plan: "pro", version: shown.version });
  expect((await stub.books(id)).orders).toMatchObject([{ kind: "new", plan: "pro", state: "open" }]);

  // Back without paying: it is ordered, not paid.
  await page.getByTestId("stripe-back").click();
  await expect(h1(page)).toHaveText("Bestellt, noch nicht bezahlt");
  await expect(german).toBeVisible();
  await expect(button(page)).toHaveCount(0);
  await expect(page.getByRole("main")).toContainText("endet der Vertrag von selbst und du schuldest nichts");
  await page.getByRole("button", { name: "Jetzt bezahlen" }).click();
  await atStripe(page);
  await page.getByTestId("stripe-pay").click();
  await expect(page).toHaveURL(/\/app\/account/);
  await expect.poll(async () => (await stub.books(id)).plan).toBe("pro");

  // Its order page is over: nobody orders the same twice.
  await page.goto("/pricing/order/pro");
  await expect(page).toHaveURL(`${WEB}/app/account`);
});

test("only the button orders: the return key in a box does nothing, for a new plan and for a change", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const { id } = await signedIn(page, { email: testEmail() });
  const sent = clicks(page);
  /** Every box with the keyboard, and the return key in each. */
  const tickAll = async () => {
    for (const tick of await page.getByRole("checkbox").all()) {
      await tick.focus();
      await page.keyboard.press("Space");
      await expect(tick).toBeChecked();
      await page.keyboard.press("Enter");
    }
    await page.waitForTimeout(400);
    expect(sent).toEqual([]);
  };
  await openPage(page, "/pricing/order/pro");
  await tickAll();
  expect((await stub.books(id)).orders).toEqual([]);
  // On the button both keys do what a tap does.
  await button(page).focus();
  await page.keyboard.press("Enter");
  await atStripe(page);
  expect(sent.splice(0)).toHaveLength(1);

  // A bigger plan is charged with the click: there it would cost money at once.
  const customer = await signedInCustomer(page, stub, "active", { id: "customer", plan: "pro", days: 7 });
  await openPage(page, "/app/account/plan/studio");
  await tickAll();
  expect((await stub.books(customer.id)).plan).toBe("pro");
  await button(page).focus();
  await page.keyboard.press("Space");
  await expect(page).toHaveURL(/\/app\/account(\?billing=success)?$/);
  expect(sent).toHaveLength(1);
  await expect.poll(async () => (await stub.books(customer.id)).plan).toBe("studio");
});

test("while the click is on its way the button waits for it, and a second one does nothing", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedIn(page, { email: testEmail() });
  const sent = clicks(page);
  await openPage(page, "/pricing/order/pro");
  let go = () => {};
  const late = new Promise<void>((resolve) => (go = resolve));
  await page.route(`${API}/billing/orders`, async (route) => {
    await late;
    await route.continue();
  });
  await order(page);
  // It keeps the law's words, and says to whoever doesn't see it turn that it
  // waits.
  await expect(button(page)).toBeDisabled();
  await expect(page.getByRole("status")).toHaveText("Your order is already on its way. One moment.");
  await button(page).click({ force: true });
  await page.keyboard.press("Enter");
  go();
  await atStripe(page);
  expect(sent).toHaveLength(1);
});

test("in the system's own contrast colours one sees which box is ticked", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedIn(page, { email: testEmail() });
  await page.emulateMedia({ forcedColors: "active" });
  await openPage(page, "/pricing/order/pro");
  /** The corner of the card with its box. */
  const box = async (tick: Locator) => {
    const { x, y } = (await tick.boundingBox())!;
    return page.screenshot({ clip: { x: x + 8, y: y + 8, width: 36, height: 36 } });
  };
  const tick = page.getByRole("checkbox").first();
  await tick.scrollIntoViewIfNeeded();
  const empty = await box(tick);
  await tick.check();
  expect((await box(tick)).equals(empty), "ticked, it looks the same").toBe(false);
});

test("signed out, the address leads through the sign-in and back to it", SALE, async ({ page, stub }) => {
  await stub.selling();
  await page.goto("/pricing/order/starter");
  await expect(page).toHaveURL(`${WEB}/sign-in?redirect_url=${encodeURIComponent(`${WEB}/pricing/order/starter`)}`);
  await page.getByTestId("mock-user-id").fill(testAccount());
  await page.getByTestId("mock-user-email").fill(testEmail());
  await page.getByTestId("mock-sign-in-submit").click();
  await expect(h1(page)).toContainText("CleoCuts Starter");
  await expect(page).toHaveURL(`${WEB}/pricing/order/starter`);
});

test("loaded for one plan, they lead on to every other one, and back to the list", PHONE, async ({ page, stub }) => {
  // Stripe's "back" loads such a page, and so does whoever loads it again.
  const load = async (plan: string) => {
    await page.goto((await page.getByRole("link", { name: `Weiter mit ${plan}` }).getAttribute("href"))!);
    await expect(h1(page)).toContainText(`CleoCuts ${plan}`);
  };
  /** Picked and tapped at once, on a line where it takes a while until the
   *  router has what it asks for ahead. */
  const goOn = async (plan: string) => {
    await page.getByRole("radio", { name: plan }).check({ force: true });
    await page.getByRole("link", { name: `Weiter mit ${plan}` }).click();
    await expect(h1(page)).toContainText(`CleoCuts ${plan}`);
  };
  const back = () => page.getByRole("main").getByRole("link", { name: "Zurück" }).click();
  await stub.selling();
  await speak(page, "de");
  await signedIn(page, { id: "new", email: testEmail("new") });
  await page.goto("/pricing");
  await load("Pro");
  await page.route(/[?&]_rsc=/, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 400));
    await route.continue();
  });
  await back();
  await expect(page).toHaveURL(`${WEB}/pricing`);
  await expect(page.getByRole("radio", { name: "Pro" })).toBeChecked();
  await quiet(page);
  await goOn("Studio");

  await signedInCustomer(page, stub, "active", { plan: "pro", days: 3 });
  await page.goto("/app/account/plan");
  await load("Studio");
  await back();
  await expect(h1(page)).toHaveText("Tarif wechseln");
  await expect(page.getByRole("radio", { name: "Studio" })).toBeChecked();
  await goOn("Starter");
});

test("what is ordered and the button are on one screen, also of a small phone", PHONE, async ({ page, stub }) => {
  await phoneFont(page);
  await stub.selling();
  /** Safari with its bars on an iPhone 15 and an iPhone SE of the third
   *  generation, Chrome on a small Android phone. */
  const screens = [
    [390, 664],
    [375, 629],
    [360, 640],
  ];
  const fits = async (path: string) => {
    const { box } = await openPage(page, path);
    const what = page.getByRole("region", { name: box.title });
    for (const [width, height] of screens) {
      await page.setViewportSize({ width, height });
      await button(page).scrollIntoViewIfNeeded();
      const [top, end] = [(await what.boundingBox())!, (await button(page).boundingBox())!];
      expect(end.y + end.height - top.y, `${path} at ${width} x ${height}`).toBeLessThanOrEqual(height);
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
    }
    return box;
  };
  await signedIn(page, { email: testEmail() });
  await fits("/pricing/order/studio");
  // The longest one: a bigger plan, with minutes that are carried over.
  await signedInCustomer(page, stub, "active", { plan: "pro", days: 3 });
  const box = await fits("/app/account/plan/studio");
  expect(box.lines.join()).toContain("mehr genutzt");
  await fits("/app/account/plan/starter");
});

test("nothing moves when the page comes, and it fits a phone of 320 px", SALE, async ({ page, stub }, info) => {
  await stub.selling();
  await signedIn(page, { email: testEmail() });
  if (info.project.name === "desktop") await page.setViewportSize({ width: 320, height: 568 });
  const shown = await openPage(page, "/pricing/order/pro");
  expect(await moved(page)).toBeLessThan(0.05);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
  await button(page).click();
  await expect(page.getByText(shown.tick_missing).first()).toBeVisible();
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
});

test("the header is as high from the first moment on as it stays", PHONE, async ({ page, stub }) => {
  await stub.selling();
  for (const path of ["/pricing/order/pro", "/app/account/plan/studio"]) {
    if (path.startsWith("/app")) await signedInCustomer(page, stub, "active", { id: "customer", plan: "pro" });
    else await signedIn(page, { email: testEmail() });
    let answer = () => {};
    const later = new Promise<void>((resolve) => (answer = resolve));
    await page.route(`${API}/**`, async (route) => {
      await later;
      await route.continue();
    });
    await visit(page, path);
    const height = async () => (await page.getByRole("banner").boundingBox())!.height;
    const before = await height();
    answer();
    await expect(page.getByRole("banner").getByRole("button")).toBeVisible();
    await expect(h1(page)).toBeVisible();
    expect(await height(), path).toBe(before);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  }
});

test("the page changed while it was open: it comes anew, with empty ticks, and nothing is ordered", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const { id } = await signedIn(page, { email: testEmail() });
  await openPage(page, "/pricing/order/pro");
  await stub.config({ selling: { env: { CLEO_OPERATOR_HOURS: "Mo bis Do 9 bis 11 Uhr" } } });
  await order(page);
  const said = page.getByRole("alert").filter({ hasText: "Something on this page has changed" });
  await expect(said).toContainText("Nothing has been ordered yet. Please read it again and tick the boxes anew.");
  await expect(said).toBeFocused();
  await expect(said).toBeInViewport();
  await expect(page.getByRole("main")).toContainText("Mo bis Do 9 bis 11 Uhr");
  for (const tick of await page.getByRole("checkbox").all()) await expect(tick).not.toBeChecked();
  expect((await stub.books(id)).orders).toEqual([]);
  await order(page);
  await atStripe(page);
  expect((await stub.books(id)).orders).toHaveLength(1);
});

test.describe("a click that is no order says why, and keeps the ticks", () => {
  const says = (page: Page, text: string) => expect(page.getByRole("alert").filter({ hasText: text })).toBeInViewport();
  const kept = async (page: Page) => {
    for (const tick of await page.getByRole("checkbox").all()) await expect(tick).toBeChecked();
  };

  test("Stripe has an outage: nothing was ordered, and the next click is a new one", SALE, async ({ page, stub }) => {
    await stub.selling({ stripe: { refuse: { "POST /v1/checkout/sessions": 500 } } });
    const { id } = await signedIn(page, { email: testEmail() });
    await openPage(page, "/pricing/order/pro");
    await order(page);
    await says(page, "That didn't work, and nothing was ordered. Try again in a moment.");
    await kept(page);
    await stub.config({ selling: { stripe: { refuse: {} } } });
    await button(page).click();
    await atStripe(page);
    expect((await stub.books(id)).orders.filter((o) => o.state === "open")).toHaveLength(1);
  });

  test("no connection: the same click goes again, also when only the answer got lost", PHONE, async ({ page, stub }) => {
    await stub.selling();
    const { id } = await signedIn(page, { email: testEmail() });
    await openPage(page, "/pricing/order/pro");
    await page.route(`${API}/billing/orders`, (route) => route.abort());
    await order(page);
    const unsure = "There was no answer, so we don't know yet whether your order arrived. Press the button again: nothing is ordered twice.";
    await says(page, unsure);
    await kept(page);
    expect((await stub.books(id)).orders).toEqual([]);
    // It gets there now, and its answer doesn't come back.
    await page.unroute(`${API}/billing/orders`);
    await page.route(`${API}/billing/orders`, async (route) => {
      await route.fetch();
      await route.abort();
    });
    await button(page).click();
    await expect.poll(async () => (await stub.books(id)).orders.length).toBe(1);
    await says(page, unsure);
    await page.unroute(`${API}/billing/orders`);
    await button(page).click();
    await atStripe(page);
    expect((await stub.books(id)).orders).toHaveLength(1);
  });

  test("an account without a confirmed address, in German", SALE, async ({ page, stub }) => {
    await stub.selling();
    await signedIn(page);
    await speak(page, "de");
    await openPage(page, "/pricing/order/pro");
    await order(page);
    await says(page, "Bestätige zuerst deine E-Mail-Adresse. Dorthin schicken wir den Vertrag.");
    await kept(page);
  });

  test("too many clicks in a row", SALE, async ({ page, stub }) => {
    await stub.selling();
    await signedIn(page, { email: testEmail() });
    await openPage(page, "/pricing/order/pro");
    await page.route(`${API}/billing/orders`, (route) =>
      route.fulfill({ status: 429, headers: { "Retry-After": "3600", "Access-Control-Allow-Origin": "*" }, json: { code: "too_many_requests" } }),
    );
    await order(page);
    await says(page, "That was too many tries in a row. Try again later.");
    await expect(button(page)).toBeEnabled();
  });
});

test("a page shown again as it was left for Stripe looks how things stand, and no button goes on waiting", SALE, async ({
  page,
  stub,
  context,
}) => {
  await stub.selling();
  // (Browsers in tests keep no pages: the way to Stripe is cut, and the page
  // is told that it is shown again.)
  const ways: string[] = [];
  await page.route(
    (url) => url.href.startsWith(`${API}/`),
    async (route) => {
      if (!route.request().isNavigationRequest()) return route.fallback();
      ways.push(route.request().url());
      await route.fulfill({ status: 204 });
    },
  );
  const shownAgain = () => page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })));

  await signedIn(page, { email: testEmail() });
  await openPage(page, "/pricing/order/pro");
  await order(page);
  await expect.poll(() => ways.length).toBe(1);
  await expect(button(page)).toBeDisabled();
  await shownAgain();
  await expect(h1(page)).toHaveText("Bestellt, noch nicht bezahlt");
  const pay = page.getByRole("button", { name: "Jetzt bezahlen" });
  await pay.click();
  await expect.poll(() => ways.length).toBe(2);
  await expect(pay).toBeDisabled();
  await shownAgain();
  await expect(pay).toBeEnabled();

  await signedInCustomer(page, stub, "ending", { id: "ending", plan: "pro" });
  await page.goto("/app/account/plan");
  const manage = page.getByRole("button", { name: "Manage subscription" });
  await manage.click();
  await expect.poll(() => ways.length).toBe(3);
  await expect(manage).toBeDisabled();
  await shownAgain();
  await expect(manage).toBeEnabled();
  // The cancellation is taken back there: now another plan can be picked.
  const portal = await context.newPage();
  await portal.goto(ways[2]);
  await portal.getByTestId("stripe-keep").click();
  await expect(portal.getByTestId("stripe-said")).toBeVisible();
  await shownAgain();
  await expect(page.getByRole("link", { name: "Continue with Studio" })).toBeVisible();
});

test("another plan takes the place of the order that waits", SALE, async ({ page, stub }) => {
  await stub.selling();
  const { id } = await signedInCustomer(page, stub, "open", { plan: "pro" });
  await page.goto("/pricing/order/pro");
  await page.getByRole("link", { name: "Anderen Tarif bestellen" }).click();
  await page.getByRole("radio", { name: /^Studio/ }).check();
  await page.getByRole("link", { name: "Continue with Studio" }).click();
  await expect(h1(page)).toContainText("CleoCuts Studio");
  await order(page);
  await atStripe(page);
  expect((await stub.books(id)).orders.map((o) => `${o.plan} ${o.state}`).sort()).toEqual(["pro closed", "studio open"]);
});

test("an order that waits goes on by itself when it is paid elsewhere, and says when it is over", SALE, async ({ page, stub, context }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "open", { plan: "pro" });
  await page.goto("/pricing/order");
  await expect(h1(page)).toHaveText("Bestellt, noch nicht bezahlt");
  const other = await context.newPage();
  await other.goto("/pricing/order");
  await other.getByRole("button", { name: "Jetzt bezahlen" }).click();
  await atStripe(other);
  await other.getByTestId("stripe-pay").click();
  await expect(other).toHaveURL(/\/app\/account/);
  await page.bringToFront();
  await expect(page).toHaveURL(/\/app\/account/);

  await signedInCustomer(page, stub, "open", { id: "second", plan: "pro" });
  await page.goto("/pricing/order/pro");
  await expect(h1(page)).toHaveText("Bestellt, noch nicht bezahlt");
  await stub.loop(90_000);
  await expect(page.getByRole("alert").filter({ hasText: "This order had already ended" })).toContainText("You owe nothing.");
  await expect(button(page)).toBeVisible();
});

test.describe("when nothing can be ordered", () => {
  test("selling is paused, also while the page was open", SALE, async ({ page, stub }) => {
    await stub.selling({ env: { CLEO_SALE_PAUSED: 1 } });
    await signedIn(page, { email: testEmail() });
    await page.goto("/pricing/order/pro");
    await expect(h1(page)).toHaveText("You can't order right now");
    await page.getByRole("link", { name: "To the prices" }).click();
    await expect(page).toHaveURL(`${WEB}/pricing`);

    await stub.config({ selling: { env: { CLEO_SALE_PAUSED: null } } });
    await openPage(page, "/pricing/order/pro");
    await stub.config({ selling: { env: { CLEO_SALE_PAUSED: 1 } } });
    await order(page);
    await expect(h1(page)).toHaveText("You can't order right now");
    await expect(page.getByRole("main")).toBeFocused();
  });

  test("the pause after a withdrawal names its end and whom to write to", SALE, async ({ page, stub }) => {
    await stub.selling({ env: { CLEO_REORDER_PAUSE_DAYS: 30 } });
    const user = await signedInCustomer(page, stub, "withdrawn");
    const refused = await stub.api.get("/billing/order?plan=pro", { headers: { "X-Test-User": user.header } });
    const { until } = (await refused.json()).params;
    await page.goto("/pricing/order/pro");
    await expect(h1(page)).toHaveText(`You can order again from ${read(contractDay(until, "en"))}`);
    const { operator } = await (await stub.api.get("/billing/config")).json();
    await expect(page.getByRole("link", { name: operator.email })).toHaveAttribute("href", `mailto:${operator.email}`);
    await expect(page.getByRole("link", { name: "To your account" })).toHaveAttribute("href", "/app/account");
  });

  test("with a test key only its testers find the page", SALE, async ({ page, stub }) => {
    await stub.selling({ on: "sandbox", env: { CLEO_BILLING_TESTERS: testAccount("tester") } });
    await signedIn(page, { id: "other", email: testEmail("other") });
    await page.goto("/pricing/order/pro");
    await expect(h1(page)).toHaveText("Page not found");
    await signedIn(page, { id: "tester", email: testEmail("tester") });
    await openPage(page, "/pricing/order/pro");
    // The plain link answers nobody then: they get the file with the sign-in.
    const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "als PDF" }).click()]);
    expect(file.suggestedFilename()).toBe("terms.pdf");
  });

  test("the page can't be loaded: it says so, and tries again", SALE, async ({ page, stub }) => {
    await stub.selling();
    await signedIn(page, { email: testEmail() });
    await page.route(/\/billing\/order(s\/current|\?)/, (route) => route.abort());
    await page.goto("/pricing/order/pro");
    await expect(h1(page)).toHaveText("Something went wrong");
    await expect(page.getByRole("main")).toContainText("The connection dropped.");
    await page.unroute(/\/billing\/order(s\/current|\?)/);
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(button(page)).toBeVisible();
  });
});

// ── changing the plan ────────────────────────────────────────────────

test.describe("changing the plan", () => {
  test("a bigger one: picked in the app, ordered on a page of its own, paid at once", PHONE, async ({ page, stub }) => {
    await stub.selling();
    const { id } = await signedInCustomer(page, stub, "active", { plan: "pro", days: 7 });
    await page.goto("/app/account/plan");
    await expect(h1(page)).toHaveText("Change plan");
    await expect(page.getByTestId("app-shell")).toBeVisible();
    await expect(page.getByRole("link", { name: "Settings" }).filter({ visible: true }).first()).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("link", { name: "Account" }).first()).toHaveAttribute("href", "/app/account");
    const [answer] = await Promise.all([
      page.waitForResponse(/\/billing\/change\?plan=studio/),
      page.getByRole("link", { name: "Continue with Studio" }).click(),
    ]);
    await expect(page).toHaveURL(`${WEB}/app/account/plan/studio`);
    await expect(button(page)).toBeVisible();
    await expect(page.getByTestId("app-shell")).toHaveCount(0);
    await showsAll(page, await answer.json());
    await order(page);
    await expect(page).toHaveURL(/\/app\/account(\?billing=success)?$/);
    await expect.poll(async () => (await stub.books(id)).orders[0]).toMatchObject({ kind: "upgrade", plan: "studio" });
  });

  test("the bank wants to be asked: to its page, and this change isn't ordered a second time", SALE, async ({ page, stub }) => {
    await stub.selling({ stripe: { needs_approval: true } });
    await signedInCustomer(page, stub, "active", { plan: "pro", days: 7 });
    await openPage(page, "/app/account/plan/studio");
    await order(page);
    await atStripe(page);
    await expect(page.getByTestId("stripe-approve")).toBeVisible();
    // There is no way back on that page but the browser's.
    await page.goto("/app/account/plan/studio");
    await expect(page).toHaveURL(`${WEB}/app/account`);
    await page.goto("/app/account/plan/starter");
    await expect(h1(page)).toHaveText("You can't change right now");
    await expect(page.getByRole("main")).toContainText("Another change isn't finished yet.");
  });

  test("a smaller one is booked for the next month, today costs nothing", SALE, async ({ page, stub }) => {
    await stub.selling();
    const user = await signedInCustomer(page, stub, "active", { plan: "pro", days: 7 });
    const shown = await openPage(page, "/app/account/plan/starter");
    await showsAll(page, shown);
    const been: string[] = [];
    page.on("framenavigated", (frame) => been.push(frame.url()));
    await order(page);
    // Not by the address of somebody who has just paid, where a payment would
    // be looked for.
    await expect(page).toHaveURL(`${WEB}/app/account`);
    expect(been.filter((url) => url.includes("billing="))).toEqual([]);
    expect((await meOf(stub, user)).contract).toMatchObject({ plan: "pro", change: { plan: "starter" } });
  });

  for (const [state, target, text, way] of [
    ["ending", "studio", "Your plan is cancelled and ends on {ends}.", "Manage subscription"],
    ["unpaid", "studio", "The payment for your new month is still missing.", "Manage subscription"],
    ["paid", "studio", "Your plan is only just starting.", "To your account"],
    ["credited", "studio", "From {next} a bigger plan is possible again.", "To your account"],
  ] as const) {
    test(`not possible (${state}): why, and one way on`, SALE, async ({ page, stub }) => {
      await stub.selling();
      const user = await signedInCustomer(page, stub, state);
      const { contract } = await meOf(stub, user);
      await page.goto(`/app/account/plan/${target}`);
      await expect(h1(page)).toHaveText("You can't change right now");
      const why = text
        .replace("{ends}", endsAt(contract!.ends_at, "en"))
        .replace("{next}", endsAt(contract!.next_payment_at, "en"));
      await expect(page.getByRole("main")).toContainText(read(why));
      if (way === "Manage subscription") {
        await page.getByRole("button", { name: way }).click();
        await atStripe(page);
      } else await expect(page.getByRole("link", { name: way })).toHaveAttribute("href", "/app/account");
      // As far as the app knows it, nobody has to pick a plan first.
      if (state !== "credited") {
        await page.goto("/app/account/plan");
        await expect(page.getByRole("heading", { name: "You can't change right now" })).toBeVisible();
        await expect(page.getByRole("radio")).toHaveCount(0);
      }
    });
  }

  test("while selling is paused the running plan goes on, and can't be changed", SALE, async ({ page, stub }) => {
    await stub.selling();
    await signedInCustomer(page, stub, "active", { plan: "pro", days: 7 });
    await stub.config({ selling: { env: { CLEO_SALE_PAUSED: 1 } } });
    await page.goto("/app/account/plan");
    await expect(page.getByRole("main")).toContainText("We aren't selling plans at the moment. If you already have one, it goes on as normal.");
    await expect(page.getByRole("radio")).toHaveCount(0);
    await page.goto("/app/account/plan/studio");
    await expect(h1(page)).toHaveText("You can't change right now");
    await expect(page.getByRole("main")).toContainText("Your Pro plan goes on as normal. Try again later.");
    await expect(page.getByRole("link", { name: "To your account" })).toHaveAttribute("href", "/app/account");
  });

  const failing: [what: string, stripe: StubSelling["stripe"]][] = [
    ["the page can't be counted out", { refuse: { "POST /v1/invoices/create_preview": 500 } }],
    ["the change itself is refused", { refuse: { "POST /v1/subscriptions": 402 } }],
  ];
  for (const [what, stripe] of failing) {
    test(`Stripe doesn't go along (${what}): nothing was charged, the plan stays, and it goes again`, SALE, async ({ page, stub }) => {
      await stub.selling();
      const { id } = await signedInCustomer(page, stub, "active", { plan: "pro", days: 7 });
      const said = "Nothing was charged and your Pro plan stays.";
      const atOpening = what.startsWith("the page");
      if (!atOpening) await openPage(page, "/app/account/plan/studio");
      await stub.config({ selling: { stripe } });
      if (atOpening) await page.goto("/app/account/plan/studio");
      else await order(page);
      await expect(page.getByRole("main")).toContainText(said);
      await stub.config({ selling: { stripe: { refuse: {} } } });
      if (atOpening) {
        await page.getByRole("button", { name: "Try again" }).click();
        await expect(button(page)).toBeVisible();
        await order(page);
      } else await button(page).click();
      await expect(page).toHaveURL(/\/app\/account(\?billing=success)?$/);
      await expect.poll(async () => (await stub.books(id)).orders[0]).toMatchObject({ kind: "upgrade", plan: "studio" });
    });
  }

  test("there is nothing to change without a plan, and to the plan one has", SALE, async ({ page, stub }) => {
    await stub.selling();
    await signedIn(page, { email: testEmail() });
    for (const path of ["/app/account/plan", "/app/account/plan/studio"]) {
      await page.goto(path);
      await expect(page, path).toHaveURL(`${WEB}/pricing`);
    }
    await signedInCustomer(page, stub, "active", { plan: "pro" });
    await page.goto("/app/account/plan/pro");
    await expect(page).toHaveURL(`${WEB}/app/account`);
    // Ordering a first plan is a change for them, too.
    await page.goto("/pricing/order/studio");
    await expect(page).toHaveURL(`${WEB}/app/account/plan/studio`);
  });
});
