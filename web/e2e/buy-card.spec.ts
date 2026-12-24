/**
 * The card on top of the account (components/billing/OrderCard): how an order
 * stands after paying, what is left to do, and how it goes on by itself, with
 * the plan's own card below it. The account around it: contract-account.spec.
 */
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import type { Page } from "@playwright/test";
import { minutesOf } from "../src/lib/access";
import { contractDayShort, contractMoment, fmtCents } from "../src/lib/selling/format";
import { horizontalOverflow } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, signedIn, signedInCustomer, test, testEmail } from "./support/fixtures";
import { atStripe, meOf, moved, order, PHONE, read, reload, SALE, speak } from "./support/selling";

const ACCOUNT = "/app/account";
/** As Stripe sends people back to it. */
const PAID = `${ACCOUNT}?billing=success`;

const card = (page: Page) => page.getByTestId("message-card");
const title = (page: Page) => card(page).getByRole("heading");
/** Below the card: the plan the account has. */
const plan = (page: Page) => page.getByTestId("account-plan").getByRole("heading");

test("from the payment to the running plan: it follows by itself, and says what one has", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "paid", { plan: "pro" });
  await page.goto(PAID);
  await expect(title(page)).toHaveText("We have your payment");
  await expect(card(page)).toContainText(`We're sending your contract to ${user.email}.`);
  await expect(card(page).getByRole("button")).toHaveCount(0);
  // The address doesn't keep it: reloaded or shared, nothing is "just paid".
  await expect(page).toHaveURL(`${WEB}${ACCOUNT}`);
  await expect(card(page)).toHaveAttribute("aria-live", "polite");
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

  await stub.loop(60); // the mail goes out
  await expect(title(page)).toHaveText("Your Pro plan is running");
  const me = await meOf(stub, user);
  const until = read(contractDayShort(me.contract!.next_payment_at, "en"));
  await expect(card(page)).toContainText(
    `You have ${minutesOf(me)!.left} minutes until ${until}. Your contract is in your email and further down in your account.`,
  );
  await expect(plan(page)).toHaveText("Pro");
  await expect(card(page).getByRole("link", { name: "Upload video" })).toHaveAttribute("href", "/app/new");
  // It was news once.
  await reload(page);
  await expect(plan(page)).toHaveText("Pro");
  await expect(card(page)).toHaveCount(0);
});

test("told once: whoever comes to the account again later isn't told of the payment a second time", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "paid", { plan: "pro" });
  await page.goto(PAID);
  await expect(title(page)).toHaveText("We have your payment");
  const goAndComeBack = async () => {
    await page.getByRole("link", { name: "Settings" }).filter({ visible: true }).first().click();
    await expect(page).toHaveURL(`${WEB}/app/settings`);
    await page.getByRole("main").getByRole("link", { name: /^Account/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Account" })).toBeVisible();
  };
  // While it isn't settled it goes on where it was.
  await goAndComeBack();
  await expect(title(page)).toHaveText("We have your payment");
  await stub.loop(60);
  await expect(title(page)).toHaveText("Your Pro plan is running");

  const asked: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/billing/orders/current")) asked.push(r.url());
  });
  await goAndComeBack();
  await expect(plan(page)).toHaveText("Pro");
  await expect(page).toHaveURL(`${WEB}${ACCOUNT}`);
  await expect(card(page)).toHaveCount(0);
  expect(asked).toEqual([]);
});

test("the contract's mail is stuck: saved as a file, the plan starts at once", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const { id, header } = await signedInCustomer(page, stub, "paid", { plan: "pro" });
  await stub.config({ selling: { mail: { down: true } } });
  await page.clock.install();
  await page.goto(ACCOUNT);
  await expect(title(page)).toHaveText("We have your payment");
  await page.clock.runFor(21_000);
  await expect(title(page)).toHaveText("Save your contract");
  const by = read(contractDayShort((await meOf(stub, { header })).order!.start_by, "en"));
  await expect(card(page)).toContainText(
    `You can also wait. As soon as the email is out, it starts by itself. If that doesn't work by ${by}, you get your money back.`,
  );

  // A download that breaks off starts nothing.
  await page.route("**/contract.pdf", (route) => route.abort());
  const save = card(page).getByRole("button", { name: "Save contract" });
  await save.click();
  await expect(card(page).getByRole("alert")).toHaveText("Saving didn't work. Try again.");
  expect((await stub.books(id)).plan).toBeNull();
  await page.unroute("**/contract.pdf");

  const [file] = await Promise.all([page.waitForEvent("download"), save.click()]);
  expect(file.suggestedFilename()).toMatch(/^CleoCuts-Vertrag-\d{4}-\d\d-\d\d\.pdf$/);
  await expect(title(page)).toHaveText("Your Pro plan is running");
  await expect(card(page)).toContainText("Your contract is further down in your account, too.");
  expect((await stub.books(id)).plan).toBe("pro");
  // It is the whole contract, the very file the server has.
  const [{ order_id }] = (await meOf(stub, { header })).documents!;
  const own = await stub.api.get(`/billing/orders/${order_id}/contract.pdf`, { headers: { "X-Test-User": header } });
  const sha = (bytes: Buffer) => createHash("sha256").update(bytes).digest("hex");
  expect(sha(await readFile(await file.path()))).toBe(sha(await own.body()));
  // The button is gone, and who used the keyboard is still at the card.
  await expect(card(page)).toBeFocused();
});

test("the contract is saved, but the server doesn't hear of it: it is told again, and the plan starts", SALE, async ({ page, stub }) => {
  await stub.selling();
  const { id } = await signedInCustomer(page, stub, "paid", { plan: "pro" });
  await stub.config({ selling: { mail: { down: true } } });
  await page.clock.install();
  await page.goto(ACCOUNT);
  await expect(title(page)).toHaveText("We have your payment");
  await page.clock.runFor(21_000);
  await page.route(`${API}/billing/orders/*/saved`, (route) => route.abort());
  await Promise.all([page.waitForEvent("download"), card(page).getByRole("button", { name: "Save contract" }).click()]);
  await expect(card(page)).toContainText("Your contract is saved. Your plan starts in a moment.");
  await expect(card(page).getByRole("alert")).toHaveCount(0);
  await page.unroute(`${API}/billing/orders/*/saved`);
  await page.clock.runFor(5_000);
  await expect(title(page)).toHaveText("Your Pro plan is running");
  expect((await stub.books(id)).plan).toBe("pro");
});

test("back from Stripe with a sign-in that hiccups: it asks again, and never checks above a plan that runs", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "active", { plan: "pro" });
  let asked = 0;
  let hiccups = 1;
  await page.route(`${API}/billing/orders/current`, (route) =>
    asked++ < hiccups
      ? route.fulfill({ status: 401, headers: { "Access-Control-Allow-Origin": "*" }, json: { code: "auth_required", detail: "auth_required" } })
      : route.continue(),
  );
  await page.goto(PAID);
  await expect(title(page)).toHaveText("We're checking your payment");
  await expect(card(page)).toHaveCount(0);
  expect(asked).toBe(2);
  // It never answers: the account knows that the plan runs.
  [asked, hiccups] = [0, 99];
  await page.goto(PAID);
  await expect(title(page)).toHaveText("We're checking your payment");
  await expect(card(page)).toHaveCount(0);
  await expect(plan(page)).toHaveText("Pro");
});

test("back from Stripe before the server knows: it checks, and never asks for the money again", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "open", { plan: "pro" });
  await page.clock.install();
  await page.goto(PAID);
  await expect(title(page)).toHaveText("We're checking your payment");
  await expect(card(page).getByRole("button")).toHaveCount(0);
  await page.clock.runFor(61_000);
  await expect(card(page)).toContainText("This is taking longer than usual. Your plan starts by itself, don't pay again.");
  await expect(title(page)).toHaveText("We're checking your payment");
  await expect(card(page).getByRole("button")).toHaveCount(0);
  // Nobody has paid it: the next visit says so, as Stripe does.
  await reload(page);
  await expect(title(page)).toHaveText("Bestellt, noch nicht bezahlt");
  await expect(card(page).getByRole("button", { name: "Jetzt bezahlen" })).toBeVisible();
});

test("an order that waits: paid from the account, and over when nobody pays", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "open", { plan: "starter" });
  await page.goto(ACCOUNT);
  await expect(title(page)).toHaveText("Bestellt, noch nicht bezahlt");
  await expect(card(page).locator('[lang="de"]')).toContainText("Deine Bestellung über CleoCuts Starter");
  await expect(card(page).getByRole("link", { name: "Anderen Tarif bestellen" })).toHaveAttribute("href", "/pricing");
  await card(page).getByRole("button", { name: "Jetzt bezahlen" }).click();
  await atStripe(page);
  await page.goto(ACCOUNT);
  await expect(title(page)).toHaveText("Bestellt, noch nicht bezahlt");
  // It ended just now, and somebody still wants to pay.
  await page.route(`${API}/billing/orders/current`, (route) => route.abort());
  await stub.loop(90_000);
  await page.unroute(`${API}/billing/orders/current`);
  await expect(title(page)).toHaveText("This order had already ended");
  await expect(card(page)).toContainText("You owe nothing. If you paid just now, you get everything back.");
  // Known to the account from then on.
  await reload(page);
  await expect(plan(page)).toHaveText("No plan yet");
  await expect(card(page)).toHaveCount(0);
});

test("an order that ends before it could be asked about: the card stays and says so", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "open", { plan: "starter" });
  // The account named it. A moment later, asked again, it knows of none.
  let seen = 0;
  await page.route(`${API}/me`, async (route) => {
    if (++seen === 2) await stub.loop(90_000);
    await route.continue();
  });
  let answers = false;
  await page.route(`${API}/billing/orders/current`, (route) => (answers ? route.continue() : route.abort()));
  const without = page.waitForResponse(async (r) => r.url() === `${API}/me` && (await r.json()).order === null);
  await page.goto(ACCOUNT);
  await without;
  answers = true;
  await expect(title(page)).toHaveText("This order had already ended");
  await expect(plan(page)).toHaveText("No plan yet");
});

test("the button says no when the order has ended a moment ago", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "open", { plan: "pro" });
  await page.goto(ACCOUNT);
  const pay = card(page).getByRole("button", { name: "Jetzt bezahlen" });
  await expect(pay).toBeVisible();
  // (Not by the way it is asked every two seconds.)
  let still = true;
  await page.route(`${API}/billing/orders/current`, (route) => (still ? route.abort() : route.continue()));
  await stub.loop(90_000);
  const refused = page.waitForResponse((r) => r.url().endsWith("/billing/orders/pay") && r.status() === 404);
  await pay.click();
  await refused;
  still = false;
  await expect(title(page)).toHaveText("This order had already ended");
});

test("a bigger plan waits for the bank: approved on its page, and then it runs", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "asking");
  const { order: waits, contract } = await meOf(stub, user);
  await page.goto(ACCOUNT);
  await expect(title(page)).toHaveText("Your change is waiting for the payment");
  await expect(card(page)).toContainText(
    read(
      `${fmtCents(waits!.due, "en")} is due today for ${waits!.plan_name}; usually only your bank's approval is missing. ` +
        `If that doesn't happen by ${contractMoment(waits!.pay_until, "en")}, your plan stays ${contract!.plan_name} ` +
        "and you owe nothing for the change.",
    ),
  );
  await card(page).getByRole("button", { name: "Approve payment" }).click();
  await atStripe(page);
  await page.getByTestId("stripe-approve").click();
  await expect(page.getByText("Invoice paid")).toBeVisible();
  await page.goto(ACCOUNT);
  // (What was paid is only told to whoever is there before it is through.)
  await expect(plan(page)).toHaveText(waits!.plan_name);
});

test("nobody approved it in time: the old plan goes on, and it can be tried again", SALE, async ({ page, stub, context }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "asking");
  const { contract } = await meOf(stub, user);
  await page.goto(ACCOUNT);
  await expect(card(page).getByRole("button", { name: "Approve payment" })).toBeVisible();
  const other = await context.newPage();
  await other.goto(ACCOUNT);
  await card(other).getByRole("button", { name: "Approve payment" }).click();
  await atStripe(other);
  await other.getByTestId("stripe-expire").click();
  await page.bringToFront();
  await expect(title(page)).toHaveText("The change didn't work");
  await expect(card(page)).toContainText(`Nothing was charged, and your ${contract!.plan_name} plan goes on.`);
  // It has no mail of its own: said on every visit for some days.
  await reload(page);
  await expect(title(page)).toHaveText("The change didn't work");
  await card(page).getByRole("link", { name: "Try again" }).click();
  await expect(page).toHaveURL(`${WEB}/app/account/plan`);
  await expect(page.getByRole("link", { name: /^Continue with/ })).toBeVisible();
});

test("Stripe hasn't answered to a change yet: it is on its way", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "active", { plan: "pro", days: 7 });
  await page.goto("/app/account/plan/starter");
  await expect(page.getByRole("checkbox").first()).toBeVisible();
  await stub.config({ selling: { stripe: { refuse: { "POST /v1/subscriptions": 500 } } } });
  await order(page);
  await expect(page).toHaveURL(/\/app\/account(\?billing=success)?$/);
  await page.goto(ACCOUNT);
  await expect(title(page)).toHaveText("Your change is still on its way");
  await expect(card(page)).toContainText("This takes a moment. There is nothing you need to do.");
});

test("in German the card speaks German, the times as Germans write them", SALE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "asking");
  const { order: waits, contract } = await meOf(stub, user);
  await speak(page, "de");
  await page.goto(ACCOUNT);
  await expect(title(page)).toHaveText("Dein Wechsel wartet auf die Zahlung");
  await expect(card(page)).toContainText(
    read(
      `Für ${waits!.plan_name} sind heute ${fmtCents(waits!.due, "de")} fällig, meist fehlt nur die Freigabe deiner Bank. Passiert das bis ` +
        `${contractMoment(waits!.pay_until, "de")} nicht, bleibt dein Tarif ${contract!.plan_name} ` +
        "und du schuldest für den Wechsel nichts.",
    ),
  );
});

test("nothing to say, no card: a running plan, no order at all, billing off", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedInCustomer(page, stub, "active", { plan: "pro" });
  await page.goto(ACCOUNT);
  await expect(plan(page)).toHaveText("Pro");
  await expect(card(page)).toHaveCount(0);
  expect(await moved(page)).toBeLessThan(0.05);
  await signedIn(page, { id: "new", email: testEmail("new") });
  // (An address somebody kept: the server knows of no payment.)
  await page.goto(PAID);
  await expect(plan(page)).toHaveText("No plan yet");
  await expect(card(page)).toHaveCount(0);
  await stub.config({ reset: true });
  await page.goto(PAID);
  await expect(page.getByTestId("account-access")).toBeVisible();
  await expect(card(page)).toHaveCount(0);
});
