/**
 * The account while plans are sold (/app/account): the plan and what becomes
 * of it, the minutes with the day new ones come, and "Dein Vertrag" with every
 * contract as a file and the two ways out, for a customer in every state the
 * real server of the stub knows. What each state says is a pure function
 * (features/contract/planView, its unit tests). The card of an order that
 * isn't settled has a suite of its own.
 */
import type { Page } from "@playwright/test";
import { contractDayShort, contractToday } from "../src/lib/selling/format";
import { horizontalOverflow } from "./support/app";
import { cancelLink, contractOf, inLanguage, meOf, openKnown, PHONE, SALE, tappable, visit, withdrawLink } from "./support/contract";
import { API, WEB } from "./support/env";
import { expect, OWNER, signedIn, signedInCustomer, test, testEmail, type CustomerState, type Stub } from "./support/fixtures";

const main = (page: Page) => page.getByRole("main");
const plan = (page: Page) => page.getByTestId("account-plan");
const own = (page: Page) => page.getByTestId("account-contract");
const files = (page: Page) => page.getByTestId("account-contract-file");
const change = (page: Page) => plan(page).getByRole("link", { name: "Tarif wechseln", exact: true });
const manage = (page: Page) => plan(page).getByRole("button", { name: "Abo verwalten", exact: true });
const day = (at: string | null) => contractDayShort(at, "de");

/** A customer in this state, in front of their account in German. */
async function account(page: Page, stub: Stub, state: CustomerState, days?: number) {
  const user = await signedInCustomer(page, stub, state, { days });
  await inLanguage(page, "de");
  await openKnown(page, "/app/account", { signedIn: true });
  return user;
}

test.beforeEach(({ stub }) => stub.selling());

test("a plan that runs: price, next payment, minutes, the contract and both ways out of it", PHONE, async ({ page, stub }) => {
  const user = await account(page, stub, "active", 7);
  const contract = await contractOf(stub, user);
  await expect(plan(page).getByRole("heading", { name: "Pro", exact: true })).toBeVisible();
  await expect(plan(page)).toContainText("29,99 € im Monat");
  await expect(plan(page)).toContainText(`nächste Zahlung am ${day(contract.next_payment_at)}`);
  await expect(plan(page)).toContainText("64 von 240 Min. genutzt");
  await expect(plan(page)).toContainText(`Neue Minuten am ${day(contract.next_payment_at)}`);
  await expect(change(page)).toHaveAttribute("href", "/app/account/plan");
  await expect(manage(page)).toBeVisible();

  await expect(own(page).getByRole("heading", { name: "Dein Vertrag" })).toBeVisible();
  await expect(own(page)).toContainText("Jederzeit. Dein Tarif läuft bis zum Ende des bezahlten Monats.");
  await expect(own(page)).toContainText(`Noch bis ${day(contract.withdraw[0].until)}. Geld zurück, minus die Tage bis heute.`);
  await tappable(change(page), manage(page), files(page), cancelLink(own(page)), withdrawLink(own(page)));
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

  // The contract as a file, named so that one finds it again.
  await expect(files(page)).toHaveText(/^Vertragstext als PDFCleoCuts Pro, bestellt am /);
  const [file] = await Promise.all([page.waitForEvent("download"), files(page).click()]);
  expect(file.suggestedFilename()).toBe(`CleoCuts-Vertrag-${contractToday(Date.parse(contract.ordered_at))}.pdf`);

  await cancelLink(own(page)).click();
  await expect(page).toHaveURL(`${WEB}/cancel`);
  await page.goBack();
  await withdrawLink(own(page)).click({ timeout: 30_000 });
  await expect(page).toHaveURL(`${WEB}/withdraw`);
});

test("cancelled: when it ends, until when the minutes hold, and no other plan to choose", SALE, async ({ page, stub }) => {
  const { ends_at } = await contractOf(stub, await account(page, stub, "ending"));
  await expect(plan(page)).toContainText(`Endet am ${day(ends_at)}`);
  await expect(plan(page)).toContainText(`Deine Minuten gelten bis ${day(ends_at)}.`);
  await expect(plan(page)).toContainText("Kündigung zurücknehmen, Rechnungen, Zahlungsart: unter „Abo verwalten“.");
  await expect(change(page)).toHaveCount(0);
  await expect(own(page)).toContainText(`Gekündigt. Dein Tarif läuft bis ${day(ends_at)}.`);
  // It can still be cancelled (for good cause, say); its days to withdraw
  // are over, so the account doesn't offer that any more: the footer does.
  await expect(cancelLink(own(page))).toBeVisible();
  await expect(withdrawLink(main(page))).toHaveCount(0);
  await expect(withdrawLink(page.locator("footer"))).toBeVisible();
});

test("a month that isn't paid: said once, and the way to pay is the button", SALE, async ({ page, stub }) => {
  await account(page, stub, "unpaid");
  await expect(plan(page)).toContainText("Zahlung überfällig");
  await expect(plan(page)).not.toContainText(/Neue Minuten|nächste Zahlung/);
  await expect(change(page)).toHaveCount(0);
  await manage(page).click();
  await expect(page.getByTestId("stripe-settle")).toBeVisible(); // the customer portal
});

test("a smaller plan is booked: from when, how many minutes then, and the way back", PHONE, async ({ page, stub }) => {
  const contract = await contractOf(stub, await account(page, stub, "smaller", 7));
  const [starter, pro] = contract.withdraw;
  await expect(plan(page).getByRole("heading", { name: "Pro", exact: true })).toBeVisible();
  await expect(plan(page)).toContainText(`Ab ${day(contract.change!.starts_at)}: Starter, 11,99 € im Monat`);
  await expect(plan(page)).toContainText(`Neue Minuten am ${day(contract.next_payment_at)}: 90`);
  await tappable(plan(page).getByRole("link", { name: "Wechsel zurücknehmen" }));
  await expect(own(page)).toContainText(`Den Vertrag noch bis ${day(pro.until)}, den Wechsel bis ${day(starter.until)}.`);
  // Every order is a contract of its own, the newest first.
  await expect(files(page)).toHaveText([/^Wechsel zu CleoCuts StarterVertragstext als PDF, bestellt am /, /^CleoCuts ProVertragstext als PDF, bestellt am /]);
  const [file] = await Promise.all([page.waitForEvent("download"), files(page).first().click()]);
  expect(file.suggestedFilename()).toMatch(/^CleoCuts-Tarifwechsel-\d{4}-\d\d-\d\d\.pdf$/);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
});

test("changed to a bigger one, and that change withdrawn again: the plan that counts now", SALE, async ({ page, stub }) => {
  await account(page, stub, "changed", 7);
  await expect(plan(page).getByRole("heading", { name: "Studio", exact: true })).toBeVisible();
  await expect(plan(page)).toContainText("69,99 € im Monat");
  await expect(files(page)).toHaveCount(2);
  const user = await signedInCustomer(page, stub, "credited", { id: "credited", days: 7 });
  await openKnown(page, "/app/account", { signedIn: true });
  await expect(plan(page).getByRole("heading", { name: "Pro", exact: true })).toBeVisible();
  await expect(own(page)).toContainText(`Noch bis ${day((await contractOf(stub, user)).withdraw[0].until)}.`);
  await expect(files(page)).toHaveCount(2); // withdrawn is not undone: it is on paper
});

test("while a change waits for the bank no other can be chosen", SALE, async ({ page, stub }) => {
  await account(page, stub, "asking", 7);
  await expect(plan(page).getByRole("heading", { name: "Pro", exact: true })).toBeVisible();
  await expect(change(page)).toHaveCount(0);
  await expect(manage(page)).toBeVisible();
});

test("an order that isn't paid, or whose plan hasn't started, isn't shown as a plan", SALE, async ({ page, stub }) => {
  await account(page, stub, "open");
  await expect(plan(page)).toHaveCount(0);
  await signedInCustomer(page, stub, "paid", { id: "paid" });
  await openKnown(page, "/app/account", { signedIn: true });
  await expect(files(page)).toHaveCount(1); // the contract is there already
  await expect(own(page)).toContainText("Du bekommst den vollen Preis zurück.");
  await expect(plan(page)).toHaveCount(0);
  // Its mail hasn't gone out: with the file it starts all the same.
  await Promise.all([page.waitForEvent("download"), files(page).click()]);
  await expect(plan(page).getByRole("heading", { name: "Pro", exact: true })).toBeVisible();
});

test("no contract any more, or never one: a plan to choose, and the old papers", SALE, async ({ page, stub }) => {
  for (const state of ["former", "withdrawn"] as const) {
    await signedInCustomer(page, stub, state, { id: state });
    await inLanguage(page, "de");
    await openKnown(page, "/app/account", { signedIn: true });
    await expect(plan(page).getByRole("heading", { name: "Noch kein Tarif" })).toBeVisible();
    await expect(plan(page).getByRole("link", { name: "Tarif wählen" })).toHaveAttribute("href", "/pricing");
    await expect(files(page)).toHaveCount(1);
    await expect(main(page).getByRole("link", { name: /kündigen|widerrufen/i })).toHaveCount(0); // nothing runs
  }
  await signedIn(page, { id: "new", email: testEmail("new") });
  await openKnown(page, "/app/account", { signedIn: true });
  await expect(plan(page).getByRole("link", { name: "Tarif wählen" })).toBeVisible();
  await expect(own(page)).toHaveCount(0);
});

test("what is done at Stripe is there when one comes back", SALE, async ({ page, stub }) => {
  const user = await account(page, stub, "active", 7);
  await manage(page).click();
  await page.getByTestId("stripe-cancel").click();
  await page.getByTestId("stripe-back").click();
  await page.waitForURL(`${WEB}/app/account`);
  const { ends_at } = await contractOf(stub, user);
  await expect(plan(page)).toContainText(`Endet am ${day(ends_at)}`, { timeout: 30_000 });
});

test("a file that doesn't come, a portal that doesn't open, an account that doesn't load: each says so", SALE, async ({ page, stub }) => {
  await account(page, stub, "active", 7);
  const pdf = `${API}/billing/orders/*/contract.pdf`;
  await page.route(pdf, (r) => r.abort());
  await files(page).click();
  await expect(own(page).getByRole("alert")).toHaveText("Das Speichern hat nicht geklappt. Versuch es noch einmal.");
  await page.unroute(pdf);
  await Promise.all([page.waitForEvent("download"), files(page).click()]);
  await expect(own(page).getByRole("alert")).toHaveCount(0);

  await stub.config({ selling: { stripe: { down: true } } });
  await manage(page).click();
  await expect(plan(page).getByRole("alert")).toContainText("Das Abrechnungsportal konnte nicht geöffnet werden.");
  await stub.config({ selling: { stripe: { down: false } } });
  await manage(page).click();
  await expect(page.getByTestId("stripe-cancel")).toBeVisible();

  await page.route(`${API}/me`, (r) => r.abort());
  await visit(page, "/app/account");
  await expect(main(page)).toContainText("Dein Konto konnte gerade nicht geladen werden.", { timeout: 60_000 });
});

test("the closed beta's minutes stand beside a plan, and the owner's account needs none", SALE, async ({ page, stub }) => {
  const user = await signedInCustomer(page, stub, "active", { days: 7 });
  await stub.approve(user.email);
  await inLanguage(page, "de");
  await openKnown(page, "/app/account", { signedIn: true });
  const { access } = await meOf(stub, user);
  expect(access?.beta?.active).toBe(true);
  await expect(plan(page)).toContainText("Beta-Zugang");
  await expect(plan(page).getByRole("heading", { name: "Pro", exact: true })).toBeVisible();

  await signedIn(page, OWNER);
  await openKnown(page, "/app/account", { signedIn: true });
  await expect(main(page)).toContainText("Voller Zugang, kein Minutenlimit");
  await expect(plan(page)).toHaveCount(0);
  await expect(main(page).getByRole("link", { name: "Tarif wählen" })).toHaveCount(0);
});

test("in English, for every language but German", SALE, async ({ page, stub }) => {
  const user = await signedInCustomer(page, stub, "smaller", { days: 7 });
  await inLanguage(page, "es");
  await openKnown(page, "/app/account", { signedIn: true });
  await expect(own(page).getByRole("heading", { name: "Your contract" })).toBeVisible();
  await expect(own(page)).toHaveAttribute("lang", "en");
  await expect(files(page).first()).toContainText("Change to CleoCuts Starter");
  await expect(cancelLink(own(page), "Cancel contracts here")).toBeVisible();
  await expect(withdrawLink(own(page), "Withdraw from contract")).toBeVisible();
  // The plan's card is the app's: in its own language.
  await expect(plan(page)).toContainText("Starter");
  await expect(plan(page)).not.toContainText(/per month|im Monat/);
  expect((await contractOf(stub, user)).change?.plan).toBe("starter");
});

test("on the narrowest phone nothing slides sideways", SALE, async ({ page, stub }) => {
  await signedInCustomer(page, stub, "smaller", { days: 7 });
  await inLanguage(page, "de");
  await page.setViewportSize({ width: 320, height: 640 });
  await openKnown(page, "/app/account", { signedIn: true });
  await expect(files(page)).toHaveCount(2);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
  // The last button of the page is above the tab bar when one gets there.
  const last = withdrawLink(page.locator("footer"));
  await last.scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await last.click();
  await expect(page).toHaveURL(`${WEB}/withdraw`);
});
