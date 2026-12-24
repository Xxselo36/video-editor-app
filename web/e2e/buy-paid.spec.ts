/**
 * Nobody who has paid is told that they haven't, on any page, whatever got
 * lost on the way: Stripe's word about the payment, its answer when we ask,
 * the mail with the contract. And what is paid and never starts comes back,
 * and says so (backend/orders.py look_again, GIVE_BACK_S).
 */
import type { Page } from "@playwright/test";
import { contractDay, contractDayShort, fmtCents } from "../src/lib/selling/format";
import { chooseFile, horizontalOverflow, TIP_SEEN } from "./support/app";
import { WEB } from "./support/env";
import { expect, signedInCustomer, test, type Stub, type TestUser } from "./support/fixtures";
import { meOf, PHONE, read, reload, SALE, visit } from "./support/selling";

const ACCOUNT = "/app/account";
/** As Stripe sends people back to it. */
const PAID = `${ACCOUNT}?billing=success`;

const card = (page: Page) => page.getByTestId("message-card");
const title = (page: Page) => card(page).getByRole("heading");
const plan = (page: Page) => page.getByTestId("account-plan").getByRole("heading");
const own = (page: Page) => page.getByTestId("account-contract");
/** Where a video is picked: the line about the plan or the minutes. */
const hint = (page: Page) => page.getByTestId("start-minutes");
const dialog = (page: Page) => page.getByTestId("dialog-paywall");

/** She pays on Stripe's page, and her browser gets nowhere after it. */
async function paysElsewhere(stub: Stub, user: TestUser) {
  const { url } = await (await stub.api.post("/billing/orders/pay", { headers: { "X-Test-User": user.header }, data: {} })).json();
  const r = await stub.api.post(url, { form: { do: "pay", email: user.email!, name: "Lena Beispiel" }, maxRedirects: 0 });
  expect(r.status()).toBe(303);
}

async function openStart(page: Page) {
  await visit(page, "/robots.txt");
  await page.evaluate((key) => localStorage.setItem(key, "1"), TIP_SEEN);
  await visit(page, "/app/new");
}

/** The server asks Stripe about an order every five seconds at most; nobody
 *  pays faster than that. */
const aWhile = (page: Page) => page.waitForTimeout(5_000);

const choose = async (page: Page, stub: Stub) =>
  chooseFile(page, { name: "erstes.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });

test("Stripe's word gets lost: the next page knows the plan all the same, and takes a video", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "open", { plan: "pro" });
  await openStart(page);
  await expect(hint(page)).toHaveText("Your order isn't paid yet");
  await stub.config({ selling: { stripe: { unheard: true } } });
  await paysElsewhere(stub, user);
  await aWhile(page);
  await reload(page);
  await expect(hint(page)).toHaveText("240 min left this period");
  await choose(page, stub);
  await expect(page.getByTestId("start-go")).toBeVisible();
  await expect(dialog(page)).toHaveCount(0);
});

test("paid in another tab: this one doesn't go on asking for the money", SALE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "open", { plan: "pro" });
  await openStart(page);
  await expect(hint(page)).toHaveText("Your order isn't paid yet");
  await stub.config({ selling: { stripe: { unheard: true } } });
  await paysElsewhere(stub, user);
  await aWhile(page);
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(hint(page)).toHaveText("240 min left this period");
});

test("Stripe doesn't answer us: nobody says that nothing is paid, however long it takes", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "open", { plan: "pro" });
  await stub.config({ selling: { stripe: { down: true } } });
  await paysElsewhere(stub, user);
  await page.clock.install();
  await visit(page, PAID);
  await expect(title(page)).toHaveText("We're checking your payment");
  await expect(card(page)).toContainText("This takes a moment. There is nothing you need to do.");
  await page.clock.runFor(61_000);
  await expect(card(page)).toContainText("This is taking longer than usual. Your plan starts by itself, don't pay again.");
  await expect(title(page)).toHaveText("We're checking your payment");
  await expect(card(page).getByRole("button")).toHaveCount(0);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

  // Loaded again it isn't "just paid" any more. We still don't know.
  await visit(page, ACCOUNT);
  await expect(title(page)).toHaveText("We're checking your payment");
  await page.clock.runFor(61_000);
  await expect(card(page)).toContainText("This is taking longer than usual. If you have already paid, it goes on by itself. Don't pay again.");
  await expect(card(page).getByRole("button")).toHaveCount(0);

  // And the page to pay it on leads there.
  await visit(page, "/pricing/order");
  await expect(page).toHaveURL(`${WEB}${ACCOUNT}`);

  // Where a video is picked, and when one is.
  await openStart(page);
  await expect(hint(page)).toHaveText("We're checking your payment");
  await expect(hint(page)).toHaveAttribute("href", ACCOUNT);
  await choose(page, stub);
  await expect(dialog(page)).toContainText("We're checking your payment");
  await expect(dialog(page)).toContainText("Don't pay again.");
  await expect(dialog(page)).not.toContainText(/choose a plan|see plans/i);

  // Stripe is back.
  await stub.config({ selling: { stripe: { down: false } } });
  await dialog(page).getByRole("link", { name: "To your account" }).click();
  await expect(title(page)).toHaveText("Your Pro plan is running");
  await expect(dialog(page)).toHaveCount(0);
});

test("the contract's mail is stuck: every page says what starts the plan, and a week later the money is back", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "open", { plan: "pro" });
  await stub.config({ selling: { mail: { refuse: [422, "validation_error"] } } });
  await paysElsewhere(stub, user);
  for (const days of [0, 3]) {
    if (days) await stub.later(days, page);
    await openStart(page);
    await expect(hint(page)).toHaveText("Save your contract and your plan starts");
    await choose(page, stub);
    await expect(dialog(page)).toContainText("We have your payment, but the email with your contract is stuck.");
    await dialog(page).getByRole("link", { name: "To your account" }).click();
    await expect(title(page)).toHaveText("Save your contract");
    const by = read(contractDayShort((await meOf(stub, user)).order!.start_by, "en"));
    await expect(card(page)).toContainText(`If that doesn't work by ${by}, you get your money back.`);
  }

  await stub.later(5, page);
  await visit(page, ACCOUNT);
  await expect(title(page)).toHaveText("Your plan couldn't start");
  const { order } = await meOf(stub, user);
  expect((await stub.books(user.id)).stripe).toEqual([expect.objectContaining({ status: "canceled", paid: order!.back, back: order!.back })]);
  await expect(card(page)).toContainText(`you get ${read(fmtCents(order!.back!, "en"))} back`);
  await expect(card(page)).toContainText(user.email!);
  await expect(plan(page)).toHaveText("No plan yet");
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
  // Said on every visit until the money has arrived; a plan can be chosen.
  await reload(page);
  await expect(title(page)).toHaveText("Your plan couldn't start");
  await openStart(page);
  await expect(hint(page)).toHaveText("Choose a plan to upload");
});

test("a bigger plan that never starts: the old one goes on, and the change is paid back", SALE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "asking", { plan: "starter" });
  await stub.config({ selling: { mail: { refuse: [422, "validation_error"] } } });
  const { url } = await (await stub.api.post("/billing/orders/pay", { headers: { "X-Test-User": user.header }, data: {} })).json();
  await stub.api.post(url, { form: { do: "approve" } });
  await visit(page, ACCOUNT);
  await expect(title(page)).toHaveText("Save your contract");
  await expect(plan(page)).toHaveText("Starter");
  // (What is paid next, and when, depends on it.)
  await expect(page.getByTestId("account-plan")).not.toContainText(/next payment/);
  await stub.later(8, page);
  await visit(page, ACCOUNT);
  await expect(title(page)).toHaveText("The change didn't work");
  const { order } = await meOf(stub, user);
  await expect(card(page)).toContainText(`Your Starter plan goes on, and you get ${read(fmtCents(order!.back!, "en"))} back.`);
  await expect(page.getByTestId("account-plan")).toContainText(/next payment/);
});

test("the upload window while an order waits to be paid, and when its plan starts meanwhile", SALE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "open", { plan: "pro" });
  await openStart(page);
  await choose(page, stub);
  await expect(dialog(page)).toContainText("Your order isn't paid yet");
  await expect(dialog(page).getByRole("link", { name: "To your order" })).toHaveAttribute("href", "/pricing/order");
  await paysElsewhere(stub, user);
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await expect(dialog(page)).toContainText("Your plan is running");
  await expect(dialog(page).getByRole("link")).toHaveCount(0);
  await dialog(page).getByRole("button", { name: "Close" }).click();
  await expect(dialog(page)).toHaveCount(0);
  await choose(page, stub);
  await expect(page.getByTestId("start-go")).toBeVisible();
});

test("cancelled before it started: until when it still can, and that the money comes back", SALE, async ({ page, stub }) => {
  await stub.selling();
  const user = await signedInCustomer(page, stub, "paid", { plan: "pro" });
  await stub.config({ selling: { mail: { refuse: [422, "validation_error"] } } });
  const by = read(contractDay((await meOf(stub, user)).order!.start_by, "en"));
  await visit(page, "/cancel");
  await page.getByRole("button", { name: "Cancel now", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Cancellation received");
  await expect(page.getByRole("main")).toContainText(`If it doesn't start by ${by}, you get back everything you paid.`);
  await expect(page.getByRole("main")).not.toContainText("Until then everything works as before");
  // Nor does the account say that a plan runs.
  await visit(page, ACCOUNT);
  await expect(own(page)).toContainText("Cancelled. Nothing more is charged.");
  await expect(own(page)).not.toContainText("Your plan runs");
});
