/**
 * The legal pages while plans are sold: the terms are the server's own text,
 * in every language, until the sale is over the beta's; "Wo deine Daten
 * liegen" where the terms point; what the privacy policy adds; and the owner's
 * check that the imprint and the contracts name the same operator. Which terms
 * the page takes when the server is silent: app/terms/terms.test.ts.
 */
import type { Page } from "@playwright/test";
import type { Terms } from "../src/lib/selling/types";
import { horizontalOverflow } from "./support/app";
import { API } from "./support/env";
import { expect, OWNER, signedIn, signedInCustomer, test, type Stub } from "./support/fixtures";
import { openKnown, PHONE, read, SALE, saleOf, speak, tappable, visit } from "./support/selling";

/** The build of the closed beta, which has no word about plans. */
const BETA_BUILD = { tag: ["@auth", "@editor-v2"] };

const main = (page: Page) => page.getByRole("main");
const footer = (page: Page) => page.locator("footer");
const dataLink = (page: Page, name = "Wo deine Daten liegen") => footer(page).getByRole("link", { name, exact: true });
/** The whole page is there once this section is. */
const LAST = { sold: "15. Schlussbestimmungen", beta: "12. Schlussbestimmungen" };

const terms = async (stub: Stub): Promise<Terms> => (await stub.api.get("/billing/terms")).json();

/** The page as it is made next: what the server said a moment ago may still
 *  be shown to one more visitor (Next's revalidation, a second in tests), also
 *  what it said while the test before put its settings back: a sale without an
 *  operator. From an empty page: with a hash the same address again loads
 *  nothing. */
async function openTerms(page: Page, stub: Stub, kind: keyof typeof LAST, hash = "") {
  const { operator } = await saleOf(stub);
  await expect(async () => {
    await visit(page, "about:blank");
    await visit(page, `/terms${hash}`);
    await expect(main(page).getByRole("heading", { name: LAST[kind] })).toBeVisible({ timeout: 1_000 });
    if (kind === "sold") await expect(main(page)).toContainText(operator!.name, { timeout: 1_000 });
  }).toPass({ timeout: 30_000 });
}

test("the terms are the server's while plans are sold, word for word, and the beta's again after it", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await speak(page, "de");
  await openTerms(page, stub, "sold");
  await expect(page).toHaveTitle(/^Terms – AGB/);
  const shown = (await main(page).locator("h1, h2, h3, h4, p, li").allInnerTexts()).map(read);
  const { version, sections } = await terms(stub);
  expect(version).toMatch(/^2026-/);
  // Every block of the server's, in its order, and nothing between them but
  // its own title once.
  const text = sections.flatMap((s) => s.blocks.flatMap(([, said]) => (said ? [read(said)] : [])));
  expect(text.length).toBeGreaterThan(100);
  const from = shown.indexOf(text[0]);
  expect(shown.slice(from, from + text.length)).toEqual(text);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

  // As a file, too.
  const pdf = main(page).getByRole("link", { name: "AGB als PDF" });
  await tappable(pdf);
  const file = await page.request.get((await pdf.getAttribute("href"))!);
  expect([file.status(), file.headers()["content-type"]]).toEqual([200, "application/pdf"]);

  await stub.closedBeta();
  await openTerms(page, stub, "beta");
  await expect(page).toHaveTitle(/^Terms – Nutzungsbedingungen/);
  await expect(main(page)).toContainText("In der geschlossenen Beta zahlst du nichts.");
  await expect(main(page)).not.toContainText(/Widerruf|Stripe|29,99/);
  expect((await stub.api.get("/billing/terms")).status()).toBe(404);
});

test("the order page's link to the notice of the right to withdraw leads there, in any language", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await openTerms(page, stub, "sold", "#widerruf"); // the app in English
  const notice = main(page).getByRole("heading", { name: "Widerrufsbelehrung" });
  await expect(notice).toBeInViewport();
  const withdraw = main(page).getByRole("link", { name: /\/withdraw$/ });
  await expect(withdraw).toHaveAttribute("href", (await withdraw.innerText()).trim());

  // Above it, in English: the general part, and which version counts.
  await visit(page, "/terms");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(["Terms of service", "AGB"]);
  await expect(main(page)).toContainText("Paid plans are sold in German only. The German version applies.");
  await expect(main(page)).not.toContainText(/closed beta|open beta/i);
  await main(page).getByRole("link", { name: "Read the German version" }).click();
  await expect(main(page).getByRole("heading", { name: "AGB", exact: true })).toBeInViewport();
  // In French with the note that it is English and German.
  await speak(page, "fr");
  await visit(page, "/terms");
  await expect(page.getByTestId("legal-lang-note")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(["Terms of service", "AGB"]);
});

test("where the data is: from the terms and from every legal page's footer", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await speak(page, "de");
  await openTerms(page, stub, "sold");
  await main(page).getByRole("link", { name: /\/data$/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Wo deine Daten liegen");
  for (const said of ["Niederlanden", "Westeuropa", "USA", "verschlüsselt", "MP4", "SRT und VTT", "JSON"]) {
    await expect(main(page)).toContainText(said);
  }
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
  for (const path of ["/imprint", "/privacy", "/terms", "/data"]) {
    await visit(page, path);
    await expect(dataLink(page), path).toBeVisible();
    await expect(dataLink(page)).toHaveAttribute("href", "/data");
  }
  // Not on the pages that aren't about the law.
  await openKnown(page, "/pricing", { signedIn: false });
  await expect(dataLink(page)).toHaveCount(0);
  await speak(page, "en");
  await visit(page, "/imprint");
  await dataLink(page, "Where your data is").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Where your data is");
});

test("before the sale nobody finds that page, however slow the answer; never an empty one", BETA_BUILD, async ({ page }) => {
  const config = `${API}/billing/config`;
  const missing = page.getByRole("heading", { level: 1, name: "Page not found" });
  let answer = () => {};
  const later = new Promise<void>((resolve) => (answer = resolve));
  await page.route(config, async (route) => {
    await later;
    await route.continue();
  });
  await visit(page, "/data");
  await expect(main(page).getByRole("link", { name: "Imprint" })).toBeVisible();
  await expect(main(page)).not.toContainText(/data|plan/i);
  answer();
  await expect(missing).toBeVisible();
  await page.unroute(config);
  await page.route(config, (route) => route.abort());
  await visit(page, "/data");
  await expect(missing).toBeVisible();
});

test("the privacy policy says what an order leaves with us, who sends the mails, and for how long", SALE, async ({ page, stub }) => {
  await stub.selling();
  await speak(page, "de");
  await visit(page, "/privacy");
  for (const said of [
    "Bestellungen und Verträge: Bestellst du einen Tarif",
    "Kündigungen und Widerrufe: was du in den Formularen angibst",
    "Plus Five Five, Inc. (Resend), USA",
    "Die Rechnungsanschrift speichern wir nicht selbst, sie bleibt bei Stripe.",
    "behalten wir als Nachweis, auch wenn dein Konto gelöscht ist",
  ]) {
    await expect(main(page)).toContainText(said);
  }
});

test("the owner sees where the imprint and the contracts name somebody else, nobody else does", SALE, async ({ page, stub }) => {
  await stub.selling();
  await signedIn(page, OWNER);
  await speak(page, "de");
  await visit(page, "/imprint");
  const check = page.getByTestId("operator-check");
  await expect(check).toContainText("Nur du siehst das: Impressum und Verträge nennen nicht dasselbe.");
  await expect(check).toContainText("Verträge: Musterstraße 1, 12345 Musterstadt");
  await expect(check).toContainText("Verträge: 030 23125 000");

  await signedInCustomer(page, stub, "active");
  await openKnown(page, "/imprint", { signedIn: true });
  await expect(check).toHaveCount(0);
  await stub.closedBeta();
  await signedIn(page, OWNER);
  await openKnown(page, "/imprint", { signedIn: true });
  await expect(check).toHaveCount(0);
});

test("while the owner tries the sale with a test key, the public reads the beta's terms", SALE, async ({ page, stub }) => {
  // (A tester gets the new ones signed in: e2e/selling-ground.spec.ts.)
  await stub.selling({ on: "sandbox" });
  await speak(page, "de");
  await openTerms(page, stub, "beta");
  expect((await page.request.get(`${API}/billing/terms`)).status()).toBe(404);
});
