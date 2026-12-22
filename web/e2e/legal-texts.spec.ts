/**
 * The legal texts of the anonymous beta (launch audit, legal strand): the
 * imprint's DSA contact point and notice route — its anchor works from
 * either language's id —, the terms without accounts and paid plans, the
 * privacy policy's transfer basis per provider, SmartCam and contact by
 * e-mail; how long projects and finished videos are kept (30 and 90 days:
 * the storage rule, the same in both texts). German and English: each page
 * carries both, one shown.
 *
 * Paid plans are off here, so neither page may name the payment provider
 * (Stripe Managed Payments, sold through Link; Lemon Squeezy before it)
 * or its customer portal.
 */
import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { WEB } from "./support/env";

/** The payment provider's names: on no legal page while plans are off. */
const PROVIDER = ["Lemon Squeezy", "Stripe", "Sold through Link", "link.com", "LINK.COM", "Merchant of Record"];

const report = (page: Page) => page.getByRole("heading", { name: "Report illegal content (Art. 16 DSA)" });
const melden = (page: Page) => page.getByRole("heading", { name: "Rechtswidrige Inhalte melden (Art. 16 DSA)" });

/** The page went to the section: it scrolled (the imprint is short, so
 *  the heading may be on the first screen anyway) and shows the heading. */
async function scrolledTo(page: Page, heading: Locator) {
  await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(0);
  await expect(heading).toBeInViewport();
}

test.describe("English", () => {
  test("imprint: the DSA contact point and the notice route with its template", async ({ page }) => {
    await page.goto("/imprint");
    const text = page.locator('article[data-legal-lang="en"]');
    await expect(text).toContainText("Single point of contact for authorities and users under Art. 11, 12 DSA");
    await expect(text).toContainText("Languages: German, English");
    await expect(report(page)).toBeVisible();
    const template = text.getByRole("link", { name: "notice template" });
    const href = (await template.getAttribute("href")) ?? "";
    expect(href).toMatch(/^mailto:[^?\s]+@[^?\s]+\?subject=Notice%20of%20illegal%20content/);
    const body = new URL(href.replace(/^mailto:/, "http://x/")).searchParams.get("body") ?? "";
    expect(body).toContain("Link to the project or video:");
    expect(body).toContain("I declare in good faith");
    expect(body).toContain("\r\n");
  });

  test("the notice section's anchor: the German id leads to the English text too", async ({ page }) => {
    await page.goto("/imprint#melden");
    await scrolledTo(page, report(page));
    await page.goto("/imprint");
    await page.goto("/imprint#report");
    await scrolledTo(page, report(page));
  });

  test("terms: no account, no paid plans; § 6 leads to the notice route", async ({ page }) => {
    await page.goto("/terms");
    const text = page.locator('article[data-legal-lang="en"]');
    await expect(text).toContainText("You don't need an account.");
    await expect(text).toContainText("CleoCuts is free during the open beta.");
    await expect(text).toContainText("The contract for using CleoCuts is concluded when you upload a video");
    await expect(text).toContainText("a person reviews every notice");
    await expect(text).toContainText("we announce it on the website");
    for (const gone of [...PROVIDER, "customer portal", "withdrawal", "by e-mail)"]) {
      await expect(text).not.toContainText(gone);
    }
    // In English it is the text itself: no language note.
    await expect(page.getByTestId("legal-lang-note")).toHaveCount(0);
    // 12 sections: no withdrawal section without paid plans.
    await expect(text.getByRole("heading", { level: 2 })).toHaveCount(12);
    await expect(text.getByRole("heading", { level: 2 }).last()).toHaveText("12. Final provisions");
    // § 7: the storage rule. The exports per video are the closed beta's (access.spec).
    await expect(text.getByRole("heading", { name: "7. Storage and deletion" })).toBeVisible();
    for (const s of [
      "We delete your recording and the project 30 days after the upload.",
      "We delete it 90 days after the last export",
      "If you never exported a project, everything is gone after the 30 days.",
      "The day shown there counts; for older projects it can be later than described here.",
    ]) {
      await expect(text).toContainText(s);
    }
    await expect(text).not.toContainText(/14 days|export each video/);
    await text.getByRole("link", { name: "imprint, “Report illegal content”" }).click();
    await expect(page).toHaveURL(`${WEB}/imprint#report`);
    await scrolledTo(page, report(page));
  });

  test("privacy: the transfer basis per provider, SmartCam, contact by e-mail", async ({ page }) => {
    await page.goto("/privacy");
    const text = page.locator('article[data-legal-lang="en"]');
    const modal = text.getByRole("listitem").filter({ hasText: "Modal Labs" });
    await expect(modal).toContainText("analysis of every upload");
    await expect(modal).toContainText("face detection for the crop (SmartCam)");
    await expect(modal).toContainText("Transfer to the USA: EU Standard Contractual Clauses");
    await expect(text.getByRole("listitem").filter({ hasText: "Vercel Inc." })).toContainText(
      "Transfer to the USA: EU-US Data Privacy Framework",
    );
    await expect(text).toContainText("Commission Implementing Decision (EU) 2021/914");
    await expect(text).toContainText("You can get a copy of the Standard Contractual Clauses on request");
    await expect(text).toContainText("Nobody is identified and no face data is kept");
    await expect(text).toContainText("after 90 days at the latest");
    // § 4: the terms' two periods, and what goes when.
    for (const s of [
      "30 days after the upload we delete the video you uploaded, the previews, the transcript and your edits.",
      "90 days after the last export we delete the finished video",
      "The exact day is shown on the project; for older projects it can be later.",
    ]) {
      await expect(text).toContainText(s);
    }
    await expect(text).not.toContainText("14 days after the last change");
    await expect(text.getByRole("heading", { name: "6. Contact by e-mail" })).toBeVisible();
    await expect(text.getByRole("heading", { level: 2 }).last()).toHaveText("10. Changes");
    for (const gone of [...PROVIDER, "customer portal"]) {
      await expect(text).not.toContainText(gone);
    }
  });
});

test.describe("German", () => {
  test.use({ locale: "de-DE" });

  test("imprint: Kontaktstelle and Meldeweg; the English id leads to the German text", async ({ page }) => {
    await page.goto("/imprint");
    await expect(page.locator("html")).toHaveAttribute("lang", "de");
    const text = page.locator('article[data-legal-lang="de"]');
    await expect(text).toContainText("Zentrale Kontaktstelle für Behörden und Nutzer nach Art. 11, 12 DSA");
    await expect(text).toContainText("Sprachen: Deutsch, Englisch");
    const href = (await text.getByRole("link", { name: "Vorlage für die Meldung" }).getAttribute("href")) ?? "";
    expect(href).toContain("?subject=Meldung%20rechtswidriger%20Inhalte");
    await page.goto("/imprint#report");
    await scrolledTo(page, melden(page));
    await page.goto("/imprint");
    await page.goto("/imprint#melden");
    await scrolledTo(page, melden(page));
  });

  test("Nutzungsbedingungen: kein Konto, keine Tarife; § 6 führt zum Meldeweg", async ({ page }) => {
    await page.goto("/terms");
    const text = page.locator('article[data-legal-lang="de"]');
    await expect(text).toContainText("Ein Konto brauchst du nicht.");
    await expect(text).toContainText("Während der offenen Beta ist CleoCuts kostenlos.");
    await expect(text).toContainText("jede Meldung prüft ein Mensch");
    for (const gone of [...PROVIDER, "Kundenportal", "Widerruf", "per E-Mail)"]) {
      await expect(text).not.toContainText(gone);
    }
    await expect(page.getByTestId("legal-lang-note")).toHaveCount(0);
    await expect(text.getByRole("heading", { level: 2 }).last()).toHaveText("12. Schlussbestimmungen");
    await expect(text.getByRole("heading", { name: "7. Speichern und Löschen" })).toBeVisible();
    for (const s of [
      "Deine Aufnahme und das Projekt löschen wir 30 Tage nach dem Hochladen.",
      "Das löschen wir 90 Tage nach dem letzten Export",
      "Hast du ein Projekt nie exportiert, ist nach den 30 Tagen alles weg.",
      "Es gilt der Tag, der dort steht; bei älteren Projekten kann er später liegen als hier beschrieben.",
    ]) {
      await expect(text).toContainText(s);
    }
    await expect(text).not.toContainText(/14 Tage|mal exportieren/);
    await text.getByRole("link", { name: "Impressum, „Rechtswidrige Inhalte melden“" }).click();
    await expect(page).toHaveURL(`${WEB}/imprint#melden`);
    await scrolledTo(page, melden(page));
  });

  test("Datenschutz: Übermittlung je Anbieter, SmartCam, Kontakt per E-Mail", async ({ page }) => {
    await page.goto("/privacy");
    const text = page.locator('article[data-legal-lang="de"]');
    await expect(text.getByRole("listitem").filter({ hasText: "Groq, Inc." })).toContainText(
      "Übermittlung in die USA: EU-Standardvertragsklauseln",
    );
    await expect(text.getByRole("listitem").filter({ hasText: "Railway Corporation" })).toContainText(
      "Übermittlung in die USA: EU-US Data Privacy Framework",
    );
    await expect(text).toContainText("Dabei wird niemand identifiziert");
    await expect(text).toContainText("spätestens nach 90 Tagen");
    for (const s of [
      "30 Tage nach dem Hochladen löschen wir dein hochgeladenes Video, die Vorschauen, das Transkript und deine Bearbeitungen.",
      "90 Tage nach dem letzten Export löschen wir das fertige Video",
      "Der genaue Tag steht am Projekt; bei älteren Projekten kann er später liegen.",
    ]) {
      await expect(text).toContainText(s);
    }
    await expect(text).not.toContainText("14 Tage nach der letzten Änderung");
    await expect(text.getByRole("heading", { name: "6. Kontakt per E-Mail" })).toBeVisible();
    for (const gone of [...PROVIDER, "Kundenportal"]) {
      await expect(text).not.toContainText(gone);
    }
  });
});

// The terms exist in German and English. The upload screen names only
// them ("By uploading, you accept the Terms."; Dec 2026: the minimum age
// and the rights to the video went from its line into the terms alone):
// a reader in another UI language gets those two points in their own
// language where its link lands, above the English text.
test.describe("another UI language", () => {
  test("terms: the note says German and English only and gives the key points in the reader's language; other pages only the note", async ({ page }) => {
    await page.goto("/imprint");
    await page.evaluate(() => localStorage.setItem("cleocuts.lang", "tr"));
    await page.goto("/terms");
    const note = page.getByTestId("legal-lang-note");
    await expect(note).toHaveAttribute("role", "note");
    await expect(note).toContainText("Bu sayfa yalnızca Almanca ve İngilizce olarak mevcut.");
    await expect(note.getByTestId("legal-key-points")).toHaveText(
      "Önemli: Yükleyerek en az 16 yaşında olduğunu ve videonun haklarına sahip olduğunu onaylarsın (3. ve 5. maddeler).",
    );
    // What it sums up, in the English text under it (§ 3 and § 5).
    const text = page.locator('article[data-legal-lang="en"]');
    await expect(text).toContainText("You must be at least 16 years old; by uploading, you confirm that you are.");
    await expect(text).toContainText("You only upload content you have the necessary rights to.");
    await page.goto("/privacy");
    await expect(page.getByTestId("legal-lang-note")).toContainText("Bu sayfa yalnızca");
    await expect(page.getByTestId("legal-key-points")).toHaveCount(0);
  });
});
