/**
 * "Vertrag kündigen" and "Vertrag widerrufen" (/cancel, /withdraw) and the
 * receipt that follows, answered by the real server of the stub: what is there
 * already for whoever is signed in, what the page says to somebody who isn't,
 * what is wrong at which field, what happens when nothing answers, that a
 * declaration goes only by its button, is about the contract that is shown,
 * and arrives once however often it is sent. The sentence for each
 * effect is a pure function (features/contract/receiptText, its unit tests).
 */
import type { Locator, Page, Route } from "@playwright/test";
import { withdrawHref } from "../src/lib/paths";
import { contractDay, contractMoment, contractToday, fmtCents } from "../src/lib/selling/format";
import { horizontalOverflow } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, signedIn, signedInCustomer, test, testAccount, testEmail } from "./support/fixtures";
import {
  brokenWords,
  cancelLink,
  contractOf,
  endsAt,
  meOf,
  PHONE,
  phoneFont,
  places,
  reload,
  SALE,
  serverDay,
  settled,
  signIn,
  speak,
  tappable,
  visit,
  withdrawLink,
} from "./support/selling";

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const cancelForm = (page: Page) => page.getByTestId("cancel-form");
const withdrawForm = (page: Page) => page.getByTestId("withdraw-form");
const receipt = (page: Page) => page.getByTestId("receipt");
const row = (page: Page, id: string) => page.getByTestId(`receipt-${id}`);
const next = (page: Page) => page.getByTestId("receipt-next");
/** What stands under every receipt: whom to write to when no mail comes. */
const NO_MAIL = /Kommt keine E\u2011Mail an\? Schreib\suns: \S+@\S+$/;
const go = (page: Page, name: "Jetzt kündigen" | "Widerruf bestätigen" | "Cancel now" | "Confirm withdrawal") =>
  page.getByRole("button", { name, exact: true });

/** The field whose label says `label`, wrong for the reason `why`. */
async function wrong(root: Locator, label: string, why: string) {
  const field = root.getByLabel(label, { exact: true });
  await expect(field).toHaveAttribute("aria-invalid", "true");
  await expect(field).toHaveAccessibleDescription(why);
}

/** Every POST of `path` this page sends. */
function sent(page: Page, path: string): string[] {
  const out: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url() === API + path) out.push(r.postData() ?? "");
  });
  return out;
}

test.beforeEach(({ stub }) => stub.selling());

test.describe("cancelling, signed in", () => {
  test("everything is there already: one click, and it has arrived", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    const contract = await contractOf(stub, user);
    await visit(page, "/cancel");
    const form = cancelForm(page);
    await expect(title(page)).toHaveText("Vertrag kündigen");
    await expect(form).toContainText(`CleoCuts Pro, bestellt am ${contractDay(contract.ordered_at, "de")}`);
    await expect(form.getByLabel("Ordentlich", { exact: true })).toBeChecked();
    await expect(form.getByLabel("Ende des Vertrags")).toHaveValue("soon");
    await expect(form.getByLabel("Name", { exact: true })).toHaveValue("Lena Beispiel");
    await expect(form.getByLabel("E-Mail für die Bestätigung")).toHaveValue(user.email);
    // Nothing asked that nobody needs, and nothing that leads elsewhere.
    await expect(form.getByLabel("Grund", { exact: true })).toBeHidden();
    await expect(form.getByLabel("Datum", { exact: true })).toBeHidden();
    await expect(page.getByRole("link")).toHaveText(["Impressum", "Datenschutz"]);
    await tappable(go(page, "Jetzt kündigen"), form.getByLabel("Ende des Vertrags"), form.getByLabel("Name", { exact: true }));
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

    await go(page, "Jetzt kündigen").click();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    await expect(title(page)).toBeFocused();
    await expect(title(page)).toBeInViewport();
    await expect(page).toHaveTitle(/^Kündigung eingegangen/);
    await expect(receipt(page)).toContainText(`Wir schicken dir die Bestätigung an ${user.email}.`);
    await expect(row(page, "ends")).toHaveText(`Vertrag endet${contractMoment(contract.next_payment_at, "de")}`);
    await expect(row(page, "contract")).toHaveText(`VertragCleoCuts Pro, bestellt am ${contractDay(contract.ordered_at, "de")}`);
    await expect(row(page, "kind")).toHaveText("ArtOrdentlich, so bald wie möglich");
    await expect(row(page, "name")).toHaveText("NameLena Beispiel");
    await expect(row(page, "received")).toHaveText(
      new RegExp(`^Eingegangen${contractDay(await serverDay(stub), "de").replaceAll("\u00a0", "\\s")}, \\d\\d:\\d\\d\\sUhr \\(deutsche\\sZeit\\), über „Jetzt\\skündigen“$`),
    );
    await expect(next(page)).toContainText("Bis dahin nutzt du alles wie bisher. Es wird nichts mehr abgebucht.");
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

    // To be kept: the file, and the mail that says the same.
    const save = receipt(page).getByRole("link", { name: "Bestätigung speichern" });
    await tappable(save);
    const file = await page.request.get((await save.getAttribute("href"))!);
    expect(file.headers()["content-type"]).toBe("application/pdf");
    expect((await stub.mails(user.email)).map((m) => m.subject)).toEqual(["Deine Kündigung ist eingegangen"]);
    expect((await contractOf(stub, user)).status).toBe("ending");
  });

  test("for good cause it needs a reason, and we look at it", SALE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    await visit(page, "/cancel");
    const form = cancelForm(page);
    await form.getByLabel("Außerordentlich, aus wichtigem Grund").check();
    await go(page, "Jetzt kündigen").click();
    await wrong(form, "Grund", "Schreib kurz den Grund dazu.");
    await expect(form.getByLabel("Grund", { exact: true })).toBeFocused();
    await form.getByLabel("Grund", { exact: true }).fill("Der Export bricht jedes Mal ab.");
    await expect(form.getByText("Schreib kurz den Grund dazu.")).toHaveCount(0);
    await go(page, "Jetzt kündigen").click();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    await expect(row(page, "kind")).toHaveText("ArtAußerordentlich, aus wichtigem Grund, so bald wie möglich");
    await expect(row(page, "reason")).toHaveText("GrundDer Export bricht jedes Mal ab.");
    await expect(row(page, "ends")).toHaveCount(0);
    const ends = (await contractOf(stub, user)).ends_at;
    await expect(next(page)).toContainText(`Es wird nichts mehr abgebucht. Dein Tarif endet spätestens am ${contractMoment(ends, "de")}.`);
    await expect(next(page)).toContainText(`Wir prüfen deinen Grund und schreiben dir an ${user.email}.`);
  });

  test("on a day of one's own: from today on, and it runs and is paid until then", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    await visit(page, "/cancel");
    const form = cancelForm(page);
    await form.getByLabel("Ende des Vertrags").selectOption({ label: "An einem Datum" });
    const day = form.getByLabel("Datum", { exact: true });
    await tappable(day);
    await go(page, "Jetzt kündigen").click(); // none picked
    const early = `Wähle ein Datum ab dem ${contractDay(await serverDay(stub), "de")}.`;
    await wrong(form, "Datum", early);
    await expect(day).toBeFocused();
    await day.fill(await serverDay(stub, -1));
    await go(page, "Jetzt kündigen").click();
    await wrong(form, "Datum", early);
    const wanted = await serverDay(stub, 40);
    await day.fill(wanted);
    await go(page, "Jetzt kündigen").click();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    await expect(row(page, "kind")).toHaveText(`ArtOrdentlich, zum ${contractDay(wanted, "de")}`);
    const ends = (await contractOf(stub, user)).ends_at;
    expect(contractToday(Date.parse(ends!)) >= wanted, `${ends} is before ${wanted}`).toBe(true);
    await expect(row(page, "ends")).toHaveText(`Vertrag endet${contractMoment(ends, "de")}`);
    await expect(next(page)).toContainText("Bis dahin nutzt du alles wie bisher und zahlst wie bisher.");
  });

  test("an order nobody has paid ends at once, and nothing is owed", SALE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "open");
    await speak(page, "de");
    await visit(page, "/cancel");
    await expect(cancelForm(page)).toContainText("CleoCuts Pro, bestellt am ");
    // Nobody has told us a name: who is signed in is enough.
    await expect(cancelForm(page)).toContainText(`Angemeldet als ${user.email}`);
    await expect(cancelForm(page).getByLabel("Name", { exact: true })).toHaveCount(0);
    await go(page, "Jetzt kündigen").click();
    await expect(next(page)).toHaveText(
      new RegExp(`^So geht es weiterDeine Bestellung vom .+\\sUhr \\(deutsche\\sZeit\\) ist beendet\\. Du hast nichts bezahlt und schuldest nichts\\.${NO_MAIL.source}`),
    );
    expect((await meOf(stub, user)).order).toBeNull();
    expect(await stub.books(user.id)).toMatchObject({ plan: null, stripe: [] });
  });

  test("an account without any contract is told so", SALE, async ({ page }) => {
    await signedIn(page, { email: testEmail() });
    await speak(page, "de");
    await visit(page, "/cancel");
    const form = cancelForm(page);
    await expect(form).toContainText("CleoCuts-Abo, monatlich");
    await expect(form.getByLabel("E-Mail für die Bestätigung")).toHaveValue(testEmail());
    await form.getByLabel("Name", { exact: true }).fill("Lena Beispiel");
    await go(page, "Jetzt kündigen").click();
    await expect(next(page)).toContainText("Zu deinem Konto finden wir keinen Vertrag.");
  });
});

test.describe("withdrawing, signed in", () => {
  test("the plan is over at once, and the receipt names the sum that goes back", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    const contract = await contractOf(stub, user);
    await visit(page, "/withdraw");
    await expect(title(page)).toHaveText("Vertrag widerrufen");
    await expect(page.getByText("Ich widerrufe diesen Vertrag:")).toBeVisible();
    await expect(withdrawForm(page)).toContainText(`CleoCuts Pro, bestellt am ${contractDay(contract.ordered_at, "de")}`);
    // What one press does, before it is pressed.
    await expect(withdrawForm(page)).toContainText("Dein Tarif endet sofort. Geld zurück, minus die Tage bis heute.");
    await expect(page.getByRole("link")).toHaveText(["Impressum", "Datenschutz"]);
    await go(page, "Widerruf bestätigen").click();
    await expect(title(page)).toHaveText("Widerruf eingegangen");
    await expect(title(page)).toBeFocused();
    await expect(row(page, "declaration")).toHaveText("Erklärung„Ich widerrufe diesen Vertrag.“");
    const [{ back, paid }] = (await stub.books(user.id)).stripe;
    expect(back).toBeGreaterThan(0);
    await expect(next(page)).toContainText(
      `Dein Tarif ist beendet. Wir erstatten ${fmtCents(back, "de")} (${fmtCents(paid, "de")} minus 7 Tage).`.replaceAll("\u00a0", " "),
    );
    await expect(receipt(page)).not.toContainText(/angenommen|akzeptiert|bestätigt/i); // it has arrived, no more
    const save = receipt(page).getByRole("link", { name: "Eingangsbestätigung speichern" });
    expect((await page.request.get((await save.getAttribute("href"))!)).headers()["content-type"]).toBe("application/pdf");
    expect((await stub.mails(user.email)).map((m) => m.subject)).toEqual(["Dein Widerruf ist eingegangen"]);
    expect((await meOf(stub, user)).contract).toBeNull();
  });

  test("of several one has to be picked, and each says what it means", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "changed", { days: 7 }); // from Pro to Studio
    await speak(page, "de");
    await visit(page, "/withdraw");
    const form = withdrawForm(page);
    const [change, whole] = [form.getByLabel(/^Wechsel zu CleoCuts Studio/), form.getByLabel(/^CleoCuts Pro, bestellt am/)];
    await expect(form.getByRole("radio")).toHaveCount(2);
    await expect(change).not.toBeChecked();
    await expect(whole).not.toBeChecked();
    await expect(form).toContainText("Nur der Wechsel. Dann gilt wieder Pro.");
    await expect(form).toContainText("Der ganze Vertrag endet. Geld zurück, minus die Tage bis heute.");
    await go(page, "Widerruf bestätigen").click();
    await expect(form.getByText("Wähl aus, was du widerrufst.")).toBeVisible();
    await expect(change).toBeFocused();
    await page.keyboard.press("Space");
    await expect(form.getByText("Wähl aus, was du widerrufst.")).toHaveCount(0);
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
    await go(page, "Widerruf bestätigen").click();
    await expect(title(page)).toHaveText("Widerruf eingegangen");
    await expect(row(page, "contract")).toContainText("Wechsel zu CleoCuts Studio, bestellt am");
    expect((await stub.books(user.id)).plan).not.toBeNull(); // the contract goes on
  });

  test("a booked smaller plan is taken back from the account", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "smaller", { days: 7 });
    await speak(page, "de");
    await visit(page, "/app/account");
    await page.getByRole("link", { name: "Wechsel zurücknehmen" }).click({ timeout: 30_000 });
    await expect(title(page)).toHaveText("Vertrag widerrufen");
    await expect(withdrawForm(page).getByLabel(/^Wechsel zu CleoCuts Starter/)).toBeChecked();
    await expect(withdrawForm(page)).toContainText("Nur der Wechsel. Dein Tarif Pro läuft weiter.");
    await go(page, "Widerruf bestätigen").click();
    await expect(next(page)).toContainText("Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro läuft weiter.");
    // Back in the account it is gone, also when Stripe's part of it takes
    // longer than the answer.
    await page.goBack();
    const plan = page.getByTestId("account-plan");
    await expect(plan.getByRole("heading", { name: "Pro", exact: true })).toBeVisible();
    await expect(plan).not.toContainText("Starter", { timeout: 15_000 });
    await expect(plan.getByRole("link", { name: "Tarif wechseln", exact: true })).toBeVisible();
    expect(await contractOf(stub, user)).toMatchObject({ plan: "pro", status: "active", change: null });
  });

  test("too late: it arrives all the same, and somebody looks at it", SALE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 20 });
    await speak(page, "de");
    await visit(page, "/withdraw");
    await expect(withdrawForm(page)).toContainText(
      "Dein Tarif endet spätestens mit dem bezahlten Monat. Wir prüfen deinen Widerruf und schreiben dir.",
    );
    await go(page, "Widerruf bestätigen").click();
    await expect(title(page)).toHaveText("Widerruf eingegangen");
    await expect(next(page)).toContainText(`Wir prüfen deinen Widerruf und schreiben dir an ${user.email}.`);
    expect((await stub.books(user.id)).plan).toBe("pro");
  });

  test("the smaller plan of a cancelled contract: the plan ends all the same, and nothing says it goes on", SALE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "smaller", { days: 7 });
    await speak(page, "de");
    await visit(page, "/cancel");
    await go(page, "Jetzt kündigen").click();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    const { ends_at } = await contractOf(stub, user);
    await visit(page, "/withdraw");
    await expect(withdrawForm(page)).toContainText(`Nur der Wechsel. Dein Tarif Pro endet am ${endsAt(ends_at)}.`);
    await withdrawForm(page).getByLabel(/^Wechsel zu CleoCuts Starter/).check();
    await go(page, "Widerruf bestätigen").click();
    await expect(next(page)).toContainText(`Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro endet am ${contractMoment(ends_at, "de")}.`);
    await expect(receipt(page)).not.toContainText("läuft weiter");
    expect((await stub.mails(user.email)).at(-1)!.text).toContain("Dein Tarif Pro endet am ");
  });
});

test.describe("the contract that is shown is the one that ends", () => {
  test("after a withdrawn change both forms name the plan that runs", SALE, async ({ page, stub }) => {
    await signedInCustomer(page, stub, "credited", { days: 7 }); // from Pro to Studio, and back
    await speak(page, "de");
    await visit(page, "/withdraw");
    await expect(withdrawForm(page)).toContainText("CleoCuts Pro, bestellt am ");
    await visit(page, "/cancel");
    await expect(cancelForm(page)).toContainText("CleoCuts Pro, bestellt am ");
    await expect(cancelForm(page)).not.toContainText("Studio");
    await go(page, "Jetzt kündigen").click();
    await expect(row(page, "contract")).toContainText("CleoCuts Pro, bestellt am ");
  });

  test("taken back once, its address never offers the next contract", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "smaller", { days: 7 });
    await speak(page, "de");
    await visit(page, "/app/account");
    await page.getByRole("link", { name: "Wechsel zurücknehmen" }).click({ timeout: 30_000 });
    const address = withdrawHref((await contractOf(stub, user)).change!.order_id);
    await expect(page).toHaveURL(WEB + address);
    await go(page, "Widerruf bestätigen").click();
    const undone = "Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro läuft weiter.";
    await expect(next(page)).toContainText(undone);
    // Loaded again, or left and come back to: what was declared, as it was.
    const said = await receipt(page).innerText();
    await expect(async () => expect((await contractOf(stub, user)).change).toBeNull()).toPass();
    await reload(page);
    await expect(next(page)).toContainText(undone);
    expect(await receipt(page).innerText()).toBe(said);
    await page.goBack();
    await expect(page.getByTestId("account-plan")).toBeVisible();
    await page.goForward();
    await expect(next(page)).toContainText(undone);
    // Opened anew it says that this is done, and leads on. (In a new tab:
    // Playwright's WebKit dies of a page it leaves after a step forward.)
    const tab = await page.context().newPage();
    const size = (p: Page) => title(p).evaluate((h) => getComputedStyle(h).fontSize);
    for (const path of [address, withdrawHref("o_somebody_elses")]) {
      await visit(tab, path);
      await expect(title(tab)).toHaveText("Das ist schon widerrufen oder beendet");
      expect(await size(tab)).toBe(await size(page));
      await expect(tab.getByRole("button", { name: "Widerruf bestätigen" })).toHaveCount(0);
    }
    await tab.getByRole("link", { name: "Zum Konto" }).click();
    await expect(tab.getByTestId("account-plan")).toBeVisible();
    expect(await contractOf(stub, user)).toMatchObject({ plan: "pro", status: "active" });
    // Whoever wants out of the contract as well reads what that does first.
    await withdrawLink(tab.getByTestId("account-contract")).click();
    await expect(withdrawForm(tab)).toContainText("CleoCuts Pro, bestellt am ");
    await expect(withdrawForm(tab)).toContainText("Dein Tarif endet sofort. Geld zurück, minus die Tage bis heute.");
  });

  test("the server can't read what somebody ordered: the order in the address is the one that is meant", SALE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "smaller", { days: 7 });
    await speak(page, "de");
    const address = withdrawHref((await contractOf(stub, user)).change!.order_id);
    await visit(page, address);
    await go(page, "Widerruf bestätigen").click();
    await expect(row(page, "contract")).toContainText("Wechsel zu CleoCuts Starter, bestellt am ");
    // Opened again: that is over, and the contract must not end in its place.
    const tab = await page.context().newPage();
    await tab.route(`${API}/me`, async (route) => {
      const answer = await route.fetch();
      const me = await answer.json();
      for (const key of ["legal_buttons", "order", "contract", "documents", "new_minutes"]) delete me[key];
      await route.fulfill({ response: answer, json: me });
    });
    await visit(tab, address);
    await expect(withdrawForm(tab)).toContainText("CleoCuts-Abo, monatlich");
    await withdrawForm(tab).getByLabel("Name", { exact: true }).fill("Lena Beispiel");
    await go(tab, "Widerruf bestätigen").click();
    await expect(row(tab, "contract")).toContainText("Wechsel zu CleoCuts Starter, bestellt am ");
    expect(await contractOf(stub, user)).toMatchObject({ plan: "pro", status: "active" });
    await tab.unrouteAll({ behavior: "ignoreErrors" }); // the account is asked again and again
  });

  test("a receipt is there until one leaves it, and the footer leads from it to a fresh form", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    await visit(page, "/cancel");
    await go(page, "Jetzt kündigen").click();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    await reload(page);
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    await expect(receipt(page).getByRole("link", { name: "Bestätigung speichern" })).toBeVisible();
    expect(await stub.mails(user.email)).toHaveLength(1);
    // The second time from the very address it leads to: a browser keeps what
    // it has of one that is opened again.
    for (const from of ["/cancel", "/cancel?lang=de"]) {
      await expect(page).toHaveURL(WEB + from);
      await settled(page);
      await cancelLink(page.locator("footer")).click({ timeout: 30_000 });
      await expect(title(page)).toHaveText("Vertrag kündigen");
      await go(page, "Jetzt kündigen").click();
      await expect(title(page)).toHaveText("Kündigung eingegangen");
    }
    // The other form has its own.
    await visit(page, "/withdraw");
    await go(page, "Widerruf bestätigen").click();
    await expect(title(page)).toHaveText("Widerruf eingegangen");
    await settled(page);
    await withdrawLink(page.locator("footer")).click({ timeout: 30_000 });
    await expect(title(page)).toHaveText("Vertrag widerrufen");
  });

  test("a change is taken back, and the footer leads on to the form for the contract", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "smaller", { days: 7 });
    await speak(page, "de");
    await visit(page, withdrawHref((await contractOf(stub, user)).change!.order_id));
    await go(page, "Widerruf bestätigen").click();
    await expect(title(page)).toHaveText("Widerruf eingegangen");
    await settled(page);
    await withdrawLink(page.locator("footer")).click({ timeout: 30_000 });
    await expect(page).toHaveURL(/\/withdraw(\?lang=de)?$/);
    await expect(title(page)).toHaveText("Vertrag widerrufen");
    await expect(withdrawForm(page)).toContainText("CleoCuts Pro, bestellt am ");
    await expect(receipt(page)).toHaveCount(0);
  });

  test("another account signs in elsewhere: the form is about that one's contract, or none", SALE, async ({ page, stub }) => {
    const other = await signedInCustomer(page, stub, "active", { id: "other", plan: "starter", days: 3 });
    const user = await signedInCustomer(page, stub, "active", { plan: "studio", days: 7 });
    await speak(page, "de");
    await visit(page, "/cancel");
    await expect(cancelForm(page)).toContainText("CleoCuts Studio, bestellt am ");
    await cancelForm(page).getByLabel("Name", { exact: true }).fill("Lena B.");
    const tab = await page.context().newPage();
    await visit(tab, "/robots.txt");
    await signIn(tab, null);
    await signIn(tab, other);
    await expect(cancelForm(page)).toContainText("CleoCuts Starter, bestellt am ");
    await expect(cancelForm(page).getByLabel("Name", { exact: true })).toHaveValue("Lena Beispiel");
    await expect(cancelForm(page).getByLabel("E-Mail für die Bestätigung")).toHaveValue(other.email);
    await go(page, "Jetzt kündigen").click();
    await expect(row(page, "contract")).toContainText("CleoCuts Starter, bestellt am ");
    expect((await contractOf(stub, user)).status).toBe("active");
    // And the receipt is nobody else's.
    await signIn(tab, null);
    await signIn(tab, user);
    await expect(cancelForm(page)).toContainText("CleoCuts Studio, bestellt am ");
    await expect(receipt(page)).toHaveCount(0);
  });
});

test.describe("a declaration goes by its button", () => {
  test("the return key declares nothing: a phone's keyboard goes, that is all", PHONE, async ({ page, stub, isMobile }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    const posts = [sent(page, "/contract/cancel"), sent(page, "/contract/withdraw")];
    for (const path of ["/cancel", "/withdraw"] as const) {
      await visit(page, path);
      const form = path === "/cancel" ? cancelForm(page) : withdrawForm(page);
      for (const field of [form.getByLabel(/^E-Mail/), form.getByLabel("Name", { exact: true })]) {
        await expect(field).toHaveAttribute("enterkeyhint", "done");
        await field.click();
        await page.keyboard.press("Enter");
        await (isMobile ? expect(field).not : expect(field)).toBeFocused();
      }
      await expect(title(page)).toHaveText(path === "/cancel" ? "Vertrag kündigen" : "Vertrag widerrufen");
    }
    // One field alone, which a browser would send by itself; and a choice.
    await signedInCustomer(page, stub, "open", { id: "nameless" });
    await visit(page, "/withdraw");
    await withdrawForm(page).getByLabel(/^E-Mail/).click();
    await page.keyboard.press("Enter");
    await visit(page, "/cancel");
    await cancelForm(page).getByLabel("Ordentlich", { exact: true }).focus();
    await page.keyboard.press("Enter");
    await expect(cancelForm(page).getByLabel("Ordentlich", { exact: true })).toBeFocused();
    await page.waitForTimeout(400);
    expect(posts.flat()).toEqual([]);
    expect(await stub.mails(user.email)).toHaveLength(0);
    await go(page, "Jetzt kündigen").focus();
    await page.keyboard.press("Enter");
    await expect(title(page)).toHaveText("Kündigung eingegangen");
  });
});

test.describe("signed out", () => {
  test("both forms take a name and an address, and say the same whoever it is", PHONE, async ({ page, stub }) => {
    const customer = testAccount("customer");
    await stub.selling({ customers: [{ id: customer, state: "active", days: 7 }] });
    await speak(page, "de");
    const said: Record<string, string[]> = { "/cancel": [], "/withdraw": [] };
    for (const email of [testEmail("customer"), testEmail("stranger")]) {
      for (const path of ["/cancel", "/withdraw"] as const) {
        await visit(page, path);
        const form = path === "/cancel" ? cancelForm(page) : withdrawForm(page);
        await expect(form).toContainText("CleoCuts-Abo, monatlich");
        await form.getByLabel("Name", { exact: true }).fill("Lena Beispiel");
        await form.getByLabel(/^E-Mail/).fill(email);
        await go(page, path === "/cancel" ? "Jetzt kündigen" : "Widerruf bestätigen").click();
        await expect(title(page)).toHaveText(path === "/cancel" ? "Kündigung eingegangen" : "Widerruf eingegangen");
        await expect(row(page, "ends")).toHaveCount(0);
        await expect(next(page)).toContainText(
          path === "/cancel"
            ? "Wann dein Vertrag endet, steht in der E-Mail."
            : `Wir prüfen deinen Widerruf und schreiben dir an ${email}.`,
        );
        // The end is only in the mail: where one asks when that doesn't come.
        await expect(next(page)).toHaveText(NO_MAIL);
        await expect(next(page).getByRole("link")).toHaveAttribute("href", /^mailto:\S+@\S+$/);
        const text = await receipt(page).innerText();
        said[path].push(text.replaceAll(email, "…").replace(/\d\d:\d\d/g, "…"));
      }
    }
    for (const [one, other] of Object.values(said)) expect(other).toBe(one);
    // The mails tell more: both came to both, and the contract is over.
    expect(await stub.mails(testEmail("stranger"))).toHaveLength(2);
    expect((await stub.mails(testEmail("customer"))).length).toBeGreaterThanOrEqual(2);
    expect((await stub.books(customer)).stripe[0].ends_at).not.toBeNull();
  });

  test("an address goes as it looks, whatever came along when it was copied", PHONE, async ({ page, stub }) => {
    const customer = testAccount("customer");
    const email = testEmail("customer");
    await stub.selling({ customers: [{ id: customer, state: "active", days: 7 }] });
    await speak(page, "de");
    // A contacts app's direction marks around it, a web page's soft hyphen.
    for (const [path, pasted] of [
      ["/withdraw", `\u202a${email}\u202c`],
      ["/cancel", `mailto:${email.replace("@", "@\u00ad")}\u200e`],
    ] as const) {
      await visit(page, path);
      const form = path === "/cancel" ? cancelForm(page) : withdrawForm(page);
      await form.getByLabel("Name", { exact: true }).fill("Lena Beispiel");
      await form.getByLabel(/^E-Mail/).fill(pasted);
      await go(page, path === "/cancel" ? "Jetzt kündigen" : "Widerruf bestätigen").click();
      await expect(title(page)).toHaveText(path === "/cancel" ? "Kündigung eingegangen" : "Widerruf eingegangen");
      await expect(receipt(page)).toContainText(`an ${email}.`);
    }
    // It is the customer's: the contract ends.
    await expect.poll(async () => (await stub.books(customer)).stripe[0].ends_at).not.toBeNull();
  });

  test("what is wrong is said at its field, and the first one takes the focus", PHONE, async ({ page }) => {
    const posts = sent(page, "/contract/cancel");
    await speak(page, "de");
    await visit(page, "/cancel");
    const form = cancelForm(page);
    await go(page, "Jetzt kündigen").click();
    await wrong(form, "Name", "Gib deinen Namen ein.");
    await wrong(form, "E-Mail für die Bestätigung", "Gib eine gültige E-Mail-Adresse ein.");
    await expect(form.getByLabel("Name", { exact: true })).toBeFocused();
    await form.getByLabel("Name", { exact: true }).fill("Lena Beispiel");
    await expect(form.getByText("Gib deinen Namen ein.")).toHaveCount(0);
    await form.getByLabel("E-Mail für die Bestätigung").fill("lena@example");
    await go(page, "Jetzt kündigen").click();
    await wrong(form, "E-Mail für die Bestätigung", "Gib eine gültige E-Mail-Adresse ein.");
    await expect(form.getByLabel("E-Mail für die Bestätigung")).toBeFocused();
    expect(posts).toEqual([]);
    // The server has the last word, at the same place.
    await form.getByLabel("E-Mail für die Bestätigung").fill("lena;beispiel@example.com");
    await go(page, "Jetzt kündigen").click();
    await wrong(form, "E-Mail für die Bestätigung", "Gib eine gültige E-Mail-Adresse ein.");
    await expect(form.getByLabel("E-Mail für die Bestätigung")).toBeFocused();
    expect(posts).toHaveLength(1);
    await expect(form.getByLabel("Name", { exact: true })).toHaveValue("Lena Beispiel");
  });
});

test.describe("the server asks for what the page doesn't show", () => {
  for (const [path, button, done] of [
    ["/cancel", "Jetzt kündigen", "Kündigung eingegangen"],
    ["/withdraw", "Widerruf bestätigen", "Widerruf eingegangen"],
  ] as const) {
    test(`${path}: the sign-in ended, and nobody has told us a name`, SALE, async ({ page, stub }) => {
      const user = await signedInCustomer(page, stub, "open");
      await speak(page, "de");
      await visit(page, path);
      const form = path === "/cancel" ? cancelForm(page) : withdrawForm(page);
      await expect(form).toContainText(`Angemeldet als ${user.email}`);
      await form.getByLabel(/^E-Mail/).fill(testEmail("elsewhere"));
      const tab = await page.context().newPage();
      await visit(tab, "/robots.txt");
      await signIn(tab, null);
      await go(page, button).click();
      const name = form.getByLabel("Name", { exact: true });
      await wrong(form, "Name", "Gib deinen Namen ein.");
      await expect(name).toBeFocused();
      await expect(form).not.toContainText("Angemeldet als");
      await expect(form.getByLabel(/^E-Mail/)).toHaveValue(testEmail("elsewhere"));
      await name.fill("Lena Beispiel");
      await expect(name).toBeVisible();
      await go(page, button).click();
      await expect(title(page)).toHaveText(done);
      await expect(row(page, "name")).toHaveText("NameLena Beispiel");
    });
  }

  test("a contract it doesn't take: not a word would be the worst answer", SALE, async ({ page, stub }) => {
    await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    await visit(page, "/withdraw");
    await page.route(`${API}/contract/withdraw`, async (route) => {
      await route.continue({ postData: JSON.stringify({ ...route.request().postDataJSON(), order: "o_unknown" }) });
    });
    await go(page, "Widerruf bestätigen").click();
    await expect(page.getByTestId("form-failed")).toHaveText(
      "Das hat nicht geklappt. Deine Angaben sind noch da. Versuch es gleich noch einmal oder schreib an hallo@example.com.",
    );
  });
});

test.describe("when it doesn't go through", () => {
  /** Signed out, with the form filled in. */
  async function filled(page: Page) {
    await speak(page, "de");
    await visit(page, "/cancel");
    await cancelForm(page).getByLabel("Name", { exact: true }).fill("Lena Beispiel");
    await cancelForm(page).getByLabel("E-Mail für die Bestätigung").fill(testEmail());
    await cancelForm(page).getByLabel("Außerordentlich, aus wichtigem Grund").check();
    await cancelForm(page).getByLabel("Grund", { exact: true }).fill("Der Export bricht jedes Mal ab.");
  }
  const cancelling = `${API}/contract/cancel`;

  test("no connection: what is typed stays, and there is another way", PHONE, async ({ page, stub }) => {
    await filled(page);
    await page.route(cancelling, (r) => r.abort());
    await go(page, "Jetzt kündigen").click();
    const failed = page.getByRole("alert").filter({ hasText: "Das hat nicht geklappt" });
    await expect(failed).toHaveText(
      "Das hat nicht geklappt. Deine Angaben sind noch da. Versuch es gleich noch einmal oder schreib an hallo@example.com.",
    );
    await expect(failed.getByRole("link", { name: "hallo@example.com" })).toHaveAttribute("href", "mailto:hallo@example.com");
    await expect(cancelForm(page).getByLabel("Name", { exact: true })).toHaveValue("Lena Beispiel");
    await expect(cancelForm(page).getByLabel("Grund", { exact: true })).toHaveValue("Der Export bricht jedes Mal ab.");
    await page.unroute(cancelling);
    await go(page, "Jetzt kündigen").click();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    expect(await stub.mails(testEmail())).toHaveLength(1);
  });

  test("only the answer got lost: sent again it is the same declaration", SALE, async ({ page, stub }) => {
    await filled(page);
    const posts = sent(page, "/contract/cancel");
    const loseTheAnswer = async (route: Route) => {
      await route.fetch();
      await route.abort();
    };
    await page.route(cancelling, loseTheAnswer, { times: 1 });
    await go(page, "Jetzt kündigen").click();
    await expect(page.getByTestId("form-failed")).toBeVisible();
    expect(await stub.mails(testEmail())).toHaveLength(1);
    await go(page, "Jetzt kündigen").click();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    expect(posts).toHaveLength(2);
    expect(await stub.mails(testEmail())).toHaveLength(1);
  });

  test("a second tap while it is on its way does nothing", PHONE, async ({ page, stub }) => {
    await filled(page);
    const posts = sent(page, "/contract/cancel");
    let answer = () => {};
    const later = new Promise<void>((r) => (answer = r));
    await page.route(cancelling, async (route) => {
      await later;
      await route.continue();
    });
    await go(page, "Jetzt kündigen").dblclick();
    await expect(go(page, "Jetzt kündigen")).toHaveAttribute("aria-disabled", "true");
    await go(page, "Jetzt kündigen").click({ force: true });
    answer();
    await expect(title(page)).toHaveText("Kündigung eingegangen");
    expect(posts).toHaveLength(1);
    expect(await stub.mails(testEmail())).toHaveLength(1);
  });

  test("too many in a row: later again, or by mail", SALE, async ({ page }) => {
    await filled(page);
    for (let i = 0; i < 10; i++) {
      const body = { name: "Lena Beispiel", email: testEmail("other"), type: "ordinary", end: "soon", lang: "de", token: `token-of-ten-${i}-abcdef` };
      expect((await page.request.post(cancelling, { data: body })).status()).toBe(200);
    }
    await go(page, "Jetzt kündigen").click();
    await expect(page.getByTestId("form-failed")).toHaveText(
      "Das waren zu viele Versuche hintereinander. Probier es später noch einmal oder schreib an hallo@example.com.",
    );
    await expect(cancelForm(page).getByLabel("Name", { exact: true })).toHaveValue("Lena Beispiel");
  });
});

test.describe("while something isn't known", () => {
  test("an account that is slow to answer never takes away what is typed", SALE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    let answer = () => {};
    const later = new Promise<void>((r) => (answer = r));
    await page.route(`${API}/me`, async (route) => {
      await later;
      await route.continue();
    });
    await visit(page, "/cancel");
    // The form comes without it after a moment, with what the sign-in knows.
    const form = cancelForm(page);
    await expect(form.getByLabel("E-Mail für die Bestätigung")).toHaveValue(user.email);
    await form.getByLabel("Name", { exact: true }).fill("Lena Maria Beispiel");
    const answered = page.waitForResponse(`${API}/me`);
    answer();
    await answered;
    await page.waitForTimeout(250);
    await expect(form.getByLabel("Name", { exact: true })).toHaveValue("Lena Maria Beispiel");
    await go(page, "Jetzt kündigen").click();
    // Its contract is found all the same.
    await expect(row(page, "ends")).toBeVisible();
    await expect(row(page, "name")).toHaveText("NameLena Maria Beispiel");
  });

  test("a server that doesn't say what it sells keeps nobody in a contract", PHONE, async ({ page }) => {
    await page.route(`${API}/billing/config`, (r) => r.abort());
    await speak(page, "de");
    for (const path of ["/cancel", "/withdraw"]) {
      await visit(page, path);
      const form = path === "/cancel" ? cancelForm(page) : withdrawForm(page);
      await expect(form.getByLabel("Name", { exact: true })).toBeVisible();
    }
    await withdrawForm(page).getByLabel("Name", { exact: true }).fill("Lena Beispiel");
    await withdrawForm(page).getByLabel("E-Mail für die Eingangsbestätigung").fill(testEmail());
    await go(page, "Widerruf bestätigen").click();
    await expect(title(page)).toHaveText("Widerruf eingegangen");
  });
});

test("in any other language they are in English, with the server's words in English too", SALE, async ({ page, stub }) => {
  const user = await signedInCustomer(page, stub, "active", { days: 7 });
  await speak(page, "fr");
  await visit(page, "/cancel");
  await expect(title(page)).toHaveText("Cancel contract");
  const { ordered_at } = await contractOf(stub, user);
  await expect(cancelForm(page)).toContainText(`CleoCuts Pro, ordered on ${contractDay(ordered_at, "en")}`);
  await go(page, "Cancel now").click();
  await expect(title(page)).toHaveText("Cancellation received");
  await expect(row(page, "contract")).toHaveText(`ContractCleoCuts Pro, ordered on ${contractDay(ordered_at, "en")}`);
  await expect(row(page, "received")).toHaveText(/\(German\stime\), by “Cancel\snow”$/);
  expect((await stub.mails(user.email)).map((m) => m.subject)).toEqual(["We received your cancellation"]);
  // The links the law wants on every page are the app's own.
  await expect(page.locator("footer")).toContainText("Withdraw from contract");
});

test("nothing jumps at the first tap", PHONE, async ({ page, stub }) => {
  await signedInCustomer(page, stub, "active", { days: 7 });
  await speak(page, "de");
  await visit(page, "/cancel");
  const form = cancelForm(page);
  await expect(go(page, "Jetzt kündigen")).toBeVisible();
  const before = await places(form);
  await form.getByLabel("Außerordentlich, aus wichtigem Grund").click();
  await expect(form.getByLabel("Grund", { exact: true })).toBeVisible();
  await form.getByLabel("Ordentlich", { exact: true }).click();
  await expect(form.getByLabel("Grund", { exact: true })).toBeHidden();
  expect(await places(form)).toEqual(before);
});

test("zoomed in as far as a browser goes, every word of a receipt stays whole", SALE, async ({ page, stub }) => {
  await phoneFont(page);
  await signedInCustomer(page, stub, "active", { days: 7 });
  await speak(page, "de");
  await visit(page, "/cancel");
  await go(page, "Jetzt kündigen").click();
  await expect(title(page)).toHaveText("Kündigung eingegangen");
  // 200 % and 150 % of a phone that is 390 px wide leave this much.
  for (const width of [195, 260, 320]) {
    await page.setViewportSize({ width, height: 640 });
    expect(await brokenWords(receipt(page).locator("dl")), `at ${width} px`).toEqual([]);
    expect(await horizontalOverflow(page), `at ${width} px`).toBeLessThanOrEqual(0);
  }
});

test("on the narrowest phone nothing slides sideways, and everything can be tapped", SALE, async ({ page, stub }) => {
  const user = await signedInCustomer(page, stub, "smaller", { days: 7 });
  await speak(page, "de");
  await page.setViewportSize({ width: 320, height: 640 });
  await visit(page, "/cancel");
  await cancelForm(page).getByLabel("Außerordentlich, aus wichtigem Grund").check();
  await cancelForm(page).getByLabel("Ende des Vertrags").selectOption({ label: "An einem Datum" });
  await go(page, "Jetzt kündigen").click(); // with both errors
  await expect(cancelForm(page).getByText("Schreib kurz den Grund dazu.")).toBeVisible();
  const controls = cancelForm(page).locator("input:visible:not([type=radio]), select:visible, textarea:visible, button, label:has(input[type=radio])");
  await tappable(...(await controls.all()));
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
  await visit(page, "/withdraw");
  await tappable(...(await withdrawForm(page).locator("input:visible:not([type=radio]), button, label:has(input[type=radio])").all()));
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
  await withdrawForm(page).getByLabel(/^CleoCuts Pro, bestellt am/).check();
  await go(page, "Widerruf bestätigen").click();
  await expect(receipt(page)).toContainText(user.email);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
});
