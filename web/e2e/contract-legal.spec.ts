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
import { inLanguage, openKnown, PHONE, SALE, tappable, visit } from "./support/contract";
import { API } from "./support/env";
import { expect, OWNER, signedIn, signedInCustomer, test, type Stub } from "./support/fixtures";

const main = (page: Page) => page.getByRole("main");
const footer = (page: Page) => page.locator("footer");
const dataLink = (page: Page, name = "Wo deine Daten liegen") => footer(page).getByRole("link", { name, exact: true });
/** The whole page is there once this section is. */
const LAST = { sold: "15. Schlussbestimmungen", beta: "12. Schlussbestimmungen" };
const plain = (text: string) => text.replace(/\s+/g, " ").trim();

const terms = async (stub: Stub): Promise<Terms> => (await stub.api.get("/billing/terms")).json();

/** The page as it is made next: what the server said a moment ago may still
 *  be shown to one more visitor (Next's revalidation, a second in tests).
 *  From an empty page: with a hash the same address again loads nothing. */
async function openTerms(page: Page, kind: keyof typeof LAST, hash = "") {
  await expect(async () => {
    await visit(page, "about:blank");
    await visit(page, `/terms${hash}`);
    await expect(main(page).getByRole("heading", { name: LAST[kind] })).toBeVisible({ timeout: 1_000 });
  }).toPass({ timeout: 30_000 });
}

test("the terms are the server's while plans are sold, word for word, and the beta's again after it", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await inLanguage(page, "de");
  await openTerms(page, "sold");
  const shown = (await main(page).locator("h1, h2, h3, h4, p, li").allInnerTexts()).map(plain);
  const { version, sections } = await terms(stub);
  expect(version).toMatch(/^2026-/);
  // Every block of the server's, in its order, and nothing between them but
  // its own title once.
  const text = sections.flatMap((s) => s.blocks.flatMap(([, said]) => (said ? [plain(said)] : [])));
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
  await openTerms(page, "beta");
  await expect(main(page)).toContainText("In der geschlossenen Beta zahlst du nichts.");
  await expect(main(page)).not.toContainText(/Widerruf|Stripe|29,99/);
  expect((await stub.api.get("/billing/terms")).status()).toBe(404);
});

test("the order page's link to the notice of the right to withdraw leads there, in any language", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await openTerms(page, "sold", "#widerruf"); // the app in English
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
  await inLanguage(page, "fr");
  await visit(page, "/terms");
  await expect(page.getByTestId("legal-lang-note")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(["Terms of service", "AGB"]);
});

test("where the data is: from the terms and from every legal page's footer", PHONE, async ({ page, stub }) => {
  await stub.selling();
  await inLanguage(page, "de");
  await openTerms(page, "sold");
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
  await inLanguage(page, "en");
  await visit(page, "/imprint");
  await dataLink(page, "Where your data is").click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Where your data is");
});

test("the privacy policy says what an order leaves with us, who sends the mails, and for how long", SALE, async ({ page, stub }) => {
  await stub.selling();
  await inLanguage(page, "de");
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
  await inLanguage(page, "de");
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

test("the server's own terms are readable where the page doesn't make them yet", SALE, async ({ page, stub }) => {
  // With a test key they are a draft for the public: the page keeps the
  // beta's, and a tester gets them signed in (e2e/selling-ground.spec.ts).
  await stub.selling({ on: "sandbox" });
  await inLanguage(page, "de");
  await openTerms(page, "beta");
  expect((await page.request.get(`${API}/billing/terms`)).status()).toBe(404);
});
