/**
 * A customer whose clock isn't the German one (E2E_MODE=selling). A
 * contract's days are Germany's, so near midnight it is another day there
 * than where the page is read: the last evening to withdraw, "today" as the
 * end of a contract, the hour a plan stops. What the server takes is
 * unit-tested (backend/tests/test_days_elsewhere.py), the words are
 * (lib/selling/format.test, features/contract).
 */
import type { Page } from "@playwright/test";
import { contractDay, contractDayShort, contractMoment, contractToday } from "../src/lib/selling/format";
import { expect, signedInCustomer, test, type Stub } from "./support/fixtures";
import { contractOf, endsAt, openKnown, PHONE, read, SALE, serverDay, speak, visit, withdrawLink } from "./support/selling";

const own = (page: Page) => page.getByTestId("account-contract");
const next = (page: Page) => page.getByTestId("receipt-next");

/** It becomes `clock` ("00:30") in Germany, on that day ("2026-12-30"), for
 *  the server, at Stripe and in the browser. */
async function germanTime(stub: Stub, page: Page, day: string, clock: string) {
  const at = [1, 2].map((h) => Date.parse(`${day}T${clock}:00Z`) - h * 3_600_000).find((ms) => contractMoment(new Date(ms).toISOString(), "de").includes(clock));
  await stub.later((at! - (await stub.now())) / 86_400_000, page);
}
const dayAfter = (day: string) => contractToday(Date.parse(`${day}T12:00:00Z`) + 86_400_000);

test.beforeEach(({ stub }) => stub.selling());

test.describe("in Los Angeles", () => {
  test.use({ timezoneId: "America/Los_Angeles" });

  test("on the last evening to withdraw it is still that day, and the money goes back by itself", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    const { until } = (await contractOf(stub, user)).withdraw[0];
    // Half past midnight in Germany: the afternoon of the last day here.
    await germanTime(stub, page, dayAfter(until!), "00:30");
    await openKnown(page, "/app/account", { signedIn: true });
    await expect(own(page)).toContainText(`Noch bis ${contractDayShort(until, "de")}. Geld zurück, minus die Tage bis heute.`);
    await withdrawLink(own(page)).click();
    await page.getByRole("button", { name: "Widerruf bestätigen", exact: true }).click();
    await expect(next(page)).toContainText("Dein Tarif ist beendet. Wir erstatten ");
    await expect.poll(async () => (await stub.books(user.id)).stripe[0].back).toBeGreaterThan(0);
  });

  test("a contract can end today, also when it is tomorrow in Germany already; a day too early is told which one goes", PHONE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    const today = await serverDay(stub, 1);
    await germanTime(stub, page, dayAfter(today), "00:05");
    await visit(page, "/cancel");
    const form = page.getByTestId("cancel-form");
    await form.getByLabel("Ende des Vertrags").selectOption({ label: "An einem Datum" });
    const day = form.getByLabel("Datum", { exact: true });
    await day.fill(contractToday(Date.parse(`${today}T12:00:00Z`) - 86_400_000));
    await page.getByRole("button", { name: "Jetzt kündigen", exact: true }).click();
    await expect(form.getByRole("alert")).toHaveText(`Wähle ein Datum ab dem ${contractDay(today, "de")}.`);
    await day.fill(today);
    await page.getByRole("button", { name: "Jetzt kündigen", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Kündigung eingegangen");
    await expect(page.getByTestId("receipt-kind")).toHaveText(`ArtOrdentlich, zum ${contractDay(today, "de")}`);
    // It ends with the month that is paid, named to the minute and by whose clock.
    const { ends_at } = await contractOf(stub, user);
    await expect(page.getByTestId("receipt-ends")).toHaveText(`Vertrag endet${contractMoment(ends_at, "de")}`);
    expect(contractMoment(ends_at, "de")).toContain("(deutsche");
    // The mail says the same.
    await expect.poll(async () => read((await stub.mails(user.email)).at(-1)?.text ?? "")).toContain(read(`Dein Vertrag endet am ${contractMoment(ends_at, "de")}.`));
  });

  test("the account says when the plan stops, and by whose clock", SALE, async ({ page, stub }) => {
    const { ends_at } = await contractOf(stub, await signedInCustomer(page, stub, "ending"));
    await speak(page, "de");
    await openKnown(page, "/app/account", { signedIn: true });
    const end = `${endsAt(ends_at)} (deutsche Zeit)`;
    await expect(page.getByTestId("account-plan")).toContainText(`Endet am ${end}`);
    await expect(own(page)).toContainText(`Gekündigt. Dein Tarif läuft bis ${end}.`);
  });

  test("an order is to be paid by a German time, and says so", SALE, async ({ page, stub }) => {
    await signedInCustomer(page, stub, "open");
    await speak(page, "de");
    await openKnown(page, "/app/account", { signedIn: true });
    await expect(page.getByTestId("message-card")).toContainText(/Bezahlst du bis .+\sUhr \(deutsche\sZeit\) nicht/);
  });
});

test.describe("in Germany", () => {
  test("the morning after the last day: it can still be withdrawn, and no day that is gone is named; from the afternoon on it is over", SALE, async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    const { until } = (await contractOf(stub, user)).withdraw[0];
    await germanTime(stub, page, dayAfter(until!), "09:00");
    await openKnown(page, "/app/account", { signedIn: true });
    await expect(withdrawLink(own(page))).toBeVisible();
    await expect(own(page)).not.toContainText("Noch bis");
    await germanTime(stub, page, dayAfter(until!), "13:30");
    await openKnown(page, "/app/account", { signedIn: true });
    await expect(page.getByTestId("account-plan").getByRole("heading", { name: "Pro", exact: true })).toBeVisible();
    await expect(withdrawLink(own(page))).toHaveCount(0);
  });
});
