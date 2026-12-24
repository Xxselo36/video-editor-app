/**
 * A customer's whole way, step after step in one browser (each page has a
 * suite of its own): from the price page through a new account, the order and
 * Stripe to a plan that runs, its minutes, bigger plans and a smaller one, to
 * the contract's end; a withdrawal, to the cent; and one from somebody who
 * isn't signed in, which the owner settles in the dashboard. In German, as the
 * contract is. Then the same app while nothing is sold: not a word of it.
 */
import type { Page } from "@playwright/test";
import { testUserHeader } from "../src/components/auth/testUser";
import { contractDay, contractDayShort, contractMoment, fmtCents } from "../src/lib/selling/format";
import { CANCEL_PATH, changeHref, DATA_PATH, ORDER_PATH, orderHref, PLAN_PATH, WITHDRAW_PATH } from "../src/lib/paths";
import { chooseFile, startGo } from "./support/app";
import { WEB } from "./support/env";
import { expect, OWNER, signedIn, test, testAccount, testEmail, type TestUser } from "./support/fixtures";
import { atStripe, cancelLink, contractOf, endsAt, meOf, order, PHONE, read, saleOf, speak, visit, withdrawLink } from "./support/selling";

const h1 = (page: Page) => page.getByRole("heading", { level: 1 });
const main = (page: Page) => page.getByRole("main");
const card = (page: Page) => page.getByTestId("message-card");
const plan = (page: Page) => page.getByTestId("account-plan");
const contract = (page: Page) => page.getByTestId("account-contract");
const next = (page: Page) => page.getByTestId("receipt-next");
const euros = (cents: number) => read(fmtCents(cents, "de"));
const day = (at: string | null | undefined) => read(contractDayShort(at, "de"));

/** The plan that runs, with its minutes: what the account's card says. */
async function runs(page: Page, name: string, minutes: string) {
  await expect(plan(page).getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(plan(page)).toContainText(minutes);
}

/** Picks a plan where the plans are listed, and goes on with it. */
async function pick(page: Page, name: string) {
  const radio = page.getByRole("radio", { name: new RegExp(`^${name}\\b`) });
  if (!(await radio.isChecked())) await radio.check();
  await page.getByRole("link", { name: `Weiter mit ${name}` }).click();
}

/** Starts on the price page as somebody new: picks a plan, makes an account,
 *  orders, pays. Ends in the account, where the plan runs. */
async function buys(page: Page, name: string): Promise<Pick<TestUser, "id" | "header"> & { email: string }> {
  const user = { id: testAccount(), email: testEmail() };
  await speak(page, "de");
  await visit(page, "/pricing");
  await pick(page, name);
  await expect(page).toHaveURL(/\/sign-up\?/);
  await page.getByTestId("mock-user-id").fill(user.id);
  await page.getByTestId("mock-user-email").fill(user.email);
  await page.getByTestId("mock-sign-in-submit").click();
  await expect(h1(page)).toContainText(`CleoCuts ${name}`);
  await order(page);
  await atStripe(page);
  await page.getByTestId("stripe-pay").click();
  await page.waitForURL(`${WEB}/app/account**`);
  await expect(card(page).getByRole("heading")).toHaveText(`Dein Tarif ${name} läuft`);
  return { ...user, header: testUserHeader(user) };
}

/** From the account to another plan: ordered, and what the page above the
 *  button said is charged today. */
async function changesTo(page: Page, name: string): Promise<string> {
  await visit(page, "/app/account");
  await plan(page).getByRole("link", { name: "Tarif wechseln", exact: true }).click();
  await pick(page, name);
  await expect(h1(page)).toContainText(`Wechsel zu CleoCuts ${name}`);
  const today = /Heute (\d+(?:,\d\d)? €)/.exec(read(await main(page).innerText()))?.[1];
  await order(page);
  return today ?? "";
}

test("bought, used, changed, cancelled, over: at every step the account says what holds", PHONE, async ({ page, stub }) => {
  test.slow();
  await stub.selling();
  const { plans } = await saleOf(stub);
  const price = (id: string) => plans.find((p) => p.id === id)!.price!;
  const books = async () => (await stub.books(user.id)).stripe[0];
  /** What the change that was just ordered has cost, by Stripe's books. */
  const charged = async (before: number) => euros((await books()).paid - before);

  // Ordered, paid; the contract is in the mails, with the terms and the
  // notice of the right to withdraw as files.
  const user = await buys(page, "Starter");
  const mails = await stub.mails(user.email);
  const bought = `Starter, ${euros(price("starter"))} im Monat`;
  expect(mails.map((m) => read(m.subject))).toEqual([`Bestellt: CleoCuts ${bought}`, `Dein CleoCuts-Vertrag: ${bought}`]);
  expect(mails.map((m) => m.attachments.length)).toEqual([0, 2]);
  expect((await books()).paid).toBe(price("starter"));
  await runs(page, "Starter", "0 von 90 Min. genutzt");
  await expect(plan(page)).toContainText(`${euros(price("starter"))} im Monat`);
  await expect(contract(page)).toContainText("CleoCuts Starter, bestellt am");

  // A video counts: half a minute long, and one is the least.
  await card(page).getByRole("link", { name: "Video hochladen" }).click();
  await chooseFile(page, { name: "kurz.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await expect.poll(async () => (await meOf(stub, user)).minutes!.remaining).toBe(89);
  await visit(page, "/app/account");
  await runs(page, "Starter", "1 von 90 Min. genutzt");

  // A bigger plan, paid at once.
  let paid = (await books()).paid;
  let due = await changesTo(page, "Pro");
  await expect(page).toHaveURL(/\/app\/account(\?billing=success)?$/);
  await runs(page, "Pro", "von 240 Min. genutzt");
  expect(due).toBe(await charged(paid));

  // The biggest one, and this time the bank asks: until it is approved the
  // old one holds.
  await stub.config({ selling: { stripe: { needs_approval: true } } });
  paid = (await books()).paid;
  due = await changesTo(page, "Studio");
  await atStripe(page);
  await page.goto("/app/account");
  await expect(card(page).getByRole("heading")).toHaveText("Dein Wechsel wartet auf die Zahlung");
  await expect(card(page)).toContainText(`Für Studio sind heute ${due} fällig`);
  await runs(page, "Pro", "von 240 Min. genutzt");
  await card(page).getByRole("button", { name: "Zahlung freigeben" }).click();
  await atStripe(page);
  await page.getByTestId("stripe-approve").click();
  await expect(page.getByText("Invoice paid")).toBeVisible();
  await stub.config({ selling: { stripe: { needs_approval: false } } });
  expect(due).toBe(await charged(paid));
  await page.goto("/app/account");
  await runs(page, "Studio", "von 630 Min. genutzt");
  await expect(card(page)).toHaveCount(0);

  // The smallest one again: booked for the next month, and taken back.
  paid = (await books()).paid;
  expect(await changesTo(page, "Starter")).toBe("0 €");
  await expect(page).toHaveURL(`${WEB}/app/account`);
  const month = (await contractOf(stub, user)).next_payment_at;
  await expect(plan(page)).toContainText(`Ab ${day(month)}: ${bought}`);
  await runs(page, "Studio", "von 630 Min. genutzt");
  await plan(page).getByRole("link", { name: "Wechsel zurücknehmen" }).click();
  await page.getByRole("button", { name: "Widerruf bestätigen" }).click();
  await expect(next(page)).toContainText("Dein Wechsel zu Starter ist widerrufen. Dein Tarif Studio läuft weiter.");
  await visit(page, "/app/account");
  // (At Stripe that is done after the answer, so it may take a moment here.)
  await expect(plan(page)).not.toContainText("Starter", { timeout: 15_000 });
  await expect(plan(page)).toContainText(`${euros(price("studio"))} im Monat`);
  expect((await books()).paid).toBe(paid);

  // Cancelled: it runs to the end of the month that is paid.
  await cancelLink(contract(page)).click();
  await page.getByRole("button", { name: "Jetzt kündigen" }).click();
  await expect(h1(page)).toHaveText("Kündigung eingegangen");
  const { ends_at } = await contractOf(stub, user);
  expect(ends_at).toBe(month);
  await expect(page.getByTestId("receipt-ends")).toHaveText(`Vertrag endet${contractMoment(ends_at, "de")}`);
  await visit(page, "/app/account");
  await runs(page, "Studio", `Endet am ${endsAt(ends_at)}`);
  await expect(plan(page)).toContainText("Deine Minuten gelten, bis dein Tarif endet.");
  await expect(plan(page).getByRole("link", { name: "Tarif wechseln" })).toHaveCount(0);

  // Over: nothing more was charged, the contract can still be had, and a plan
  // can be chosen again.
  await stub.later(32, page);
  expect(await books()).toMatchObject({ status: "canceled", paid });
  await visit(page, "/app/account");
  await expect(plan(page).getByRole("heading", { name: "Noch kein Tarif" })).toBeVisible();
  await expect(page.getByTestId("account-minutes")).toHaveCount(0);
  await expect(page.getByTestId("account-contract-file").filter({ hasText: "Studio" })).toBeVisible();
  await expect(cancelLink(contract(page))).toHaveCount(0);
  await visit(page, "/app/new");
  await page.getByRole("link", { name: "Wähle einen Tarif zum Hochladen" }).click();
  await expect(page).toHaveURL(`${WEB}/pricing`);
  await expect(page.getByRole("link", { name: "Weiter mit Pro" })).toHaveAttribute("href", "/pricing/order/pro");
});

test("withdrawn after five days: every cent but theirs goes back, and the plan is over", PHONE, async ({ page, stub }) => {
  await stub.selling();
  const user = await buys(page, "Pro");
  await stub.later(5, page);
  await visit(page, "/app/account");
  const { withdraw } = await contractOf(stub, user);
  await expect(contract(page)).toContainText(`Noch bis ${day(withdraw[0].until)}. Geld zurück, minus die Tage bis heute.`);
  await withdrawLink(contract(page)).click();
  await expect(h1(page)).toHaveText("Vertrag widerrufen");
  await expect(page.getByTestId("withdraw-form")).toContainText("CleoCuts Pro, bestellt am");
  await page.getByRole("button", { name: "Widerruf bestätigen" }).click();
  await expect(h1(page)).toHaveText("Widerruf eingegangen");

  const [{ status, paid, back }] = (await stub.books(user.id)).stripe;
  expect(status).toBe("canceled");
  // Five days of a month of 28 to 31.
  expect(paid - back).toBeGreaterThanOrEqual(Math.floor((paid * 5) / 31));
  expect(paid - back).toBeLessThanOrEqual(Math.ceil((paid * 5) / 28));
  const said = `${euros(back)} (${euros(paid)} minus 5 Tage)`;
  await expect(next(page)).toContainText(`Dein Tarif ist beendet. Wir erstatten ${said}.`);
  expect(read((await stub.mails(user.email)).at(-1)!.text)).toContain(said);
  await visit(page, "/app/account");
  await expect(plan(page).getByRole("heading", { name: "Noch kein Tarif" })).toBeVisible();
  await expect(withdrawLink(contract(page))).toHaveCount(0);
});

/** The owner, in a browser of their own, in front of the dashboard. */
async function dashboard(page: Page) {
  await signedIn(page, OWNER);
  await speak(page, "de");
  await page.goto("/app/admin");
  await expect(page.getByTestId("admin-contracts-list")).toBeVisible({ timeout: 30_000 });
}

test("signed out, both forms arrive; the owner lets the withdrawal through, and the account says so", PHONE, async ({ page, stub, browser }) => {
  const lena = testAccount("lena");
  await stub.selling({ customers: [{ id: lena, state: "active", days: 7 }] });
  const email = testEmail("lena");
  const books = async () => (await stub.books(lena)).stripe[0];
  await speak(page, "de");
  /** Both ways out begin in the footer of the start page. */
  const declare = async (way: "cancel" | "withdraw") => {
    await visit(page, "/de");
    await (way === "cancel" ? cancelLink(page) : withdrawLink(page)).click();
    await page.getByLabel("Name", { exact: true }).fill("Lena Beispiel");
    await page.getByLabel(/^E-Mail/).fill(email);
    await page.getByRole("button", { name: way === "cancel" ? "Jetzt kündigen" : "Widerruf bestätigen" }).click();
  };
  // What a contract there is isn't told to whoever types an address.
  await declare("cancel");
  await expect(next(page)).toHaveText(/^So geht es weiterWann dein Vertrag endet, steht in der E-Mail\.Kommt keine E.Mail an\? Schreib\suns: \S+@\S+$/);
  const ends = (await books()).ends_at;
  expect(ends).not.toBeNull();
  expect(read((await stub.mails(email)).at(-1)!.text)).toContain(read(contractDay(ends, "de")));
  await declare("withdraw");
  await expect(next(page)).toContainText(`So geht es weiterWir prüfen deinen Widerruf und schreiben dir an ${email}.Kommt keine`);
  expect(await books()).toMatchObject({ status: "active", back: 0 });

  // The owner sees it, with the sum, and lets it go.
  const his = await browser.newContext(test.info().project.use);
  const desk = await his.newPage();
  await dashboard(desk);
  const waits = desk.getByTestId("admin-case").filter({ hasText: "Widerruf ohne Anmeldung" });
  await expect(waits).toContainText(email);
  const sum = read((await waits.getByRole("button", { name: /zurückgeben$/ }).first().innerText()).replace(" zurückgeben", ""));
  await waits.getByRole("button", { name: `${sum} zurückgeben` }).click();
  await desk.getByTestId("admin-case-question").getByRole("button", { name: `${sum} zurückgeben` }).click();
  await expect(desk.getByTestId("admin-case-done")).toContainText(`${sum} gehen zurück`);
  await his.close();

  // Lena's account and her mail say the same.
  await expect.poll(books).toMatchObject({ status: "canceled" });
  expect(euros((await books()).back)).toBe(sum);
  await expect.poll(async () => read((await stub.mails(email)).at(-1)!.text)).toContain(sum);
  await signedIn(page, { id: "lena", email });
  await visit(page, "/app/account");
  await expect(plan(page).getByRole("heading", { name: "Noch kein Tarif" })).toBeVisible();
  await expect(contract(page)).toContainText("CleoCuts Pro, bestellt am");
  await expect(withdrawLink(contract(page))).toHaveCount(0);
});

// ── while nothing is sold ────────────────────────────────────────────

/** In the closed beta's own build, too (E2E_MODE=auth): what is live. */
const BETA = { tag: ["@auth", "@editor-v2", "@safari"] };
/** Words that only the sale has. */
const OF_THE_SALE =
  /€|verträge|dein vertrag|vertrag (kündigen|widerrufen)|widerruf|zahlungspflichtig|bestell|tarif (wählen|wechseln)|\babo\b|testmodus|wo deine daten liegen/i;
const ITS_PAGES = [ORDER_PATH, orderHref("pro"), PLAN_PATH, changeHref("pro"), CANCEL_PATH, WITHDRAW_PATH, DATA_PATH];

test.describe("while nothing is sold", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  /** The page has come to rest, and says nothing of a sale. */
  async function nothingOfIt(page: Page, path: string) {
    await visit(page, path);
    await page.waitForLoadState("networkidle");
    const { words, links } = await page.evaluate(() => ({
      words: `${document.title}\n${document.body.innerText}`,
      links: [...document.links].map((a) => a.pathname + a.search),
    }));
    expect(words, path).not.toMatch(OF_THE_SALE);
    expect(links.filter((to) => ITS_PAGES.includes(to)), path).toEqual([]);
  }

  test("no page has a word or a link of a sale, for no one", BETA, async ({ page, stub }) => {
    await stub.approve(testEmail());
    await speak(page, "de");
    for (const path of ["/", "/de", "/pricing", "/imprint", "/privacy", "/terms", "/sign-in"]) await nothingOfIt(page, path);
    await signedIn(page, { email: testEmail() });
    for (const path of ["/app", "/app/new", "/app/settings", "/app/account"]) await nothingOfIt(page, path);
    await expect(page.getByTestId("account-access")).toHaveAttribute("data-access", "beta");
    await signedIn(page, OWNER);
    for (const path of ["/app/settings", "/app/account", "/app/admin"]) await nothingOfIt(page, path);
    await expect(page.getByTestId("admin")).toBeVisible();
  });

  test("and its addresses lead nowhere", BETA, async ({ page, stub }) => {
    await stub.approve(testEmail());
    await speak(page, "de");
    const lost = async (path: string) => {
      await visit(page, path);
      await expect(h1(page), path).toHaveText("Seite nicht gefunden");
      await expect(page, path).toHaveTitle(/^Seite nicht gefunden/);
      await expect(page.locator("body"), path).not.toContainText(/Vertrag|kündig|Tarif|Preis|liegen/i);
    };
    // (Signed out, whatever is below /app asks who is there first.)
    for (const path of ITS_PAGES) if (!path.startsWith(PLAN_PATH)) await lost(path);
    for (const who of [{ email: testEmail() }, OWNER]) {
      await signedIn(page, who);
      for (const path of ITS_PAGES) await lost(path);
    }
  });

  test("while the owner tries the sale with a test key, its pages are there for a tester, and for nobody else", BETA, async ({
    page,
    stub,
  }) => {
    await stub.selling({ on: "sandbox", env: { CLEO_BILLING_TESTERS: testAccount("tester") } });
    await speak(page, "de");
    const pages = { [DATA_PATH]: "Wo deine Daten liegen", [CANCEL_PATH]: "Vertrag kündigen", [WITHDRAW_PATH]: "Vertrag widerrufen" };
    for (const who of [null, { id: "other", email: testEmail("other") }]) {
      if (who) await signedIn(page, who);
      for (const path of Object.keys(pages)) {
        await visit(page, path);
        await expect(h1(page), path).toHaveText("Seite nicht gefunden");
      }
    }
    await signedIn(page, { id: "tester", email: testEmail("tester") });
    for (const [path, title] of Object.entries(pages)) {
      await visit(page, path);
      await expect(h1(page), path).toHaveText(title);
    }
    // The tester's terms point to the page about the data, and so do these.
    await visit(page, "/imprint");
    await page.getByRole("link", { name: "Wo deine Daten liegen" }).click();
    await expect(page).toHaveURL(`${WEB}${DATA_PATH}`);
    await expect(page.getByRole("heading", { name: "In welchem Land" })).toBeVisible();
  });
});
