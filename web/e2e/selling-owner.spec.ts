/**
 * The owner's dashboard while plans are sold (E2E_MODE=selling): "Verkauf",
 * which starts and pauses the sale and says what is missing; "Verträge"
 * with a case of every kind the server knows, what is asked before money
 * moves and what came of it, letters, what fits nobody and what was; at a
 * user's row minutes, an export and deleting the account. The cases are the
 * server's own (stub.selling), and so is the proof: the books of the stub's
 * Stripe, the mails that went out, the admin API. page.route only where the
 * stub can't get there. In German mostly: the owner reads it so. The rest of
 * the page is admin.spec's.
 */
import type { Locator, Page, Request } from "@playwright/test";
import type { Case, Need } from "../src/features/admin/types";
import { contractDay, contractDayShort, contractToday, fmtCents } from "../src/lib/selling/format";
import { horizontalOverflow, LANG_KEY } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, OWNER, signedIn, test, testAccount, testEmail, type Stub, type StubSelling } from "./support/fixtures";
import { endsAt, PHONE, phoneFont, places, readable, SALE } from "./support/selling";

/** The answer got lost, wherever the owner's click was one that counts once. */
const UNSURE = "Es kam keine Antwort. Ob es geklappt hat, ist noch offen. Versuch es noch einmal: Doppelt passiert nichts.";

const section = (page: Page) => page.getByTestId("admin-contracts");
const cases = (page: Page) => page.getByTestId("admin-case");
const caseOf = (page: Page, title: string) => cases(page).filter({ hasText: title });
const question = (page: Page) => page.getByTestId("admin-case-question");
const done = (page: Page) => page.getByTestId("admin-case-done");
const toast = (page: Page) => page.getByTestId("admin-toast");
const userRow = (page: Page, email: string) => page.getByTestId("admin-user").filter({ hasText: email });

const euros = (cents: number) => fmtCents(cents, "de");
const isContracts = (r: Request | URL | string) => String(r instanceof URL || typeof r === "string" ? r : r.url()).startsWith(`${API}/admin/contracts`);

/** What waits, as the server has it: a run on another day has other sums. */
const waiting = async (stub: Stub) => (await stub.admin<{ cases: Case[] }>("/admin/contracts?view=open")).cases;
async function theCase(stub: Stub, needs: Need): Promise<Case & { email: string; proposal: NonNullable<Case["proposal"]> }> {
  const found = (await waiting(stub)).find((c) => c.needs === needs);
  if (!found?.email || !found.proposal) throw new Error(`no ${needs} with a sum`);
  return { ...found, email: found.email, proposal: found.proposal };
}

/** Plans are sold, the owner is signed in and looks at the dashboard. */
async function sellAndOpen(page: Page, stub: Stub, what: StubSelling, lang = "de") {
  await stub.selling(what);
  await open(page, stub, lang);
}
async function open(page: Page, stub: Stub, lang = "de") {
  await signedIn(page, OWNER);
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [LANG_KEY, lang]);
  // The server's day is the page's, wherever a run has moved it.
  const { as_of } = await stub.admin<{ as_of: string }>("/admin/overview");
  if (Math.abs(Date.parse(as_of) - Date.now()) > 60_000) await page.clock.setSystemTime(as_of);
  await page.goto("/app/admin");
  await expect(page.getByTestId("admin")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("admin-contracts-list")).toBeVisible();
}

/** The refresh button there is: in the phone's top bar or the page's head. */
async function refresh(page: Page) {
  const answered = page.waitForResponse((r) => isContracts(r.url()));
  await page.getByRole("button", { name: "Aktualisieren" }).filter({ visible: true }).click();
  await answered;
}

/** Tap a button that opens the mail program: the address it is given. */
async function mailTo(page: Page, button: Locator): Promise<string | undefined> {
  type Caught = Window & { __mailTo?: string };
  await page.evaluate(() => {
    HTMLAnchorElement.prototype.click = function () {
      (window as Caught).__mailTo = this.href;
    };
  });
  await button.click();
  return page.evaluate(() => (window as Caught).__mailTo);
}

// ── what stands there ────────────────────────────────────────────────

/** Title and buttons of each kind; what fits nobody stands apart. */
const AMOUNT = /^\d+,\d\d\s€ zurückgeben$/;
const KINDS: Record<Exclude<Need, "no_contract">, [title: string, buttons: (string | RegExp)[]]> = {
  signed_out: ["Widerruf ohne Anmeldung", [AMOUNT, "Nichts zurückgeben"]],
  late: ["Widerruf nach der Frist", ["Nichts zurückgeben", "Trotzdem zurückgeben"]],
  after_change: ["Ganzer Vertrag widerrufen", [AMOUNT, "Nichts zurückgeben"]],
  several: ["Passt zu mehreren Verträgen", [AMOUNT, "Nichts zurückgeben"]],
  similar: ["Kündigung von einer anderen E-Mail", ["Zuordnen", "Schon erledigt"]],
  extraordinary: ["Kündigung aus wichtigem Grund", ["Heute beenden", /^Erst am \d+\.\s\p{L}+$/u]],
  change_withdrawn: ["Wechsel zu Studio widerrufen", ["Zurück zu Pro", "Schon erledigt"]],
  refund_failed: ["Eine Erstattung hat nicht geklappt", ["Noch einmal versuchen", "Schon erledigt"]],
  stripe_failed: ["Bei Stripe hängt etwas", ["Noch einmal versuchen", "Schon erledigt"]],
  mail_failed: ["Eine E-Mail ging nicht raus", ["Noch einmal senden", "Schon erledigt"]],
  mail_held: ["Zu viele Formulare an einem Tag", ["Gesehen"]],
  not_unlocked: ["Bezahlt, aber der Tarif startet nicht", ["Noch einmal versuchen", AMOUNT, "Schon erledigt"]],
  order_lost: ["Ein Abo ohne Bestellung", ["Schon erledigt"]],
  foreign_refund: ["Link hat 5,00 € zurückgegeben", ["Weiterlaufen lassen", "Vertrag beenden"]],
  dispute_lost: ["Die Bank hat 29,99 € zurückgeholt", ["Weiterlaufen lassen", "Vertrag beenden"]],
  sign_in_gone: ["Ein Kunde kann sich nicht mehr anmelden", ["Vertrag beenden", "E-Mail schreiben", "Schon erledigt"]],
  outside_change: ["Tarif bei Link gewechselt", ["Gesehen"]],
  charged_after_end: ["Nach dem Ende abgebucht", ["Gesehen"]],
  invoice_open: ["Eine alte Rechnung lässt sich noch bezahlen", ["Noch einmal versuchen", "Schon erledigt"]],
  guard_stopped: ["Ein Konto mit Tarif wurde gestoppt", ["E-Mail schreiben", "Minuten geben", "Schon erledigt"]],
  portal_open: ["Eine Einstellung bei Stripe fehlt", ["Schon erledigt"]],
  price_wrong: ["Studio wird gerade nicht verkauft", ["Schon erledigt"]],
  stripe_broken: ["Bei Stripe klappt etwas nicht mehr", ["Schon erledigt"]],
};
const HOW_MANY = Object.keys(KINDS).length;

test.describe("the contracts", () => {
  test("one of every kind stands first on the page: what happened, what to do, its buttons", PHONE, async ({ page, stub }, info) => {
    await sellAndOpen(page, stub, { cases: "all" });
    await expect(page.getByTestId("admin").getByRole("heading", { level: 2 })).toHaveText([
      "Verkauf", "Verträge", "Warnungen", "Beta-Liste", "Kosten", "Videos", "Nutzer", "Umsatz",
    ]);
    await expect(section(page)).toContainText(`${HOW_MANY} warten auf dich`);
    await expect(cases(page)).toHaveCount(HOW_MANY);
    for (const [title, buttons] of Object.values(KINDS)) {
      const row = caseOf(page, title);
      await expect(row.getByRole("heading"), title).toHaveText(title);
      await expect(row.getByRole("button"), title).toHaveText(buttons);
    }
    // Every case says who, and what goes back and what stays to the cent.
    const { proposal, received_at } = await theCase(stub, "signed_out");
    const [y, m, d] = contractToday(Date.parse(received_at)).split("-").map(Number); // 14 German days
    const deadline = contractDayShort(new Date(Date.UTC(y, m - 1, d + 14)).toISOString(), "de");
    await expect(caseOf(page, "Widerruf ohne Anmeldung")).toContainText("lena.signed-out@example.com");
    await expect(caseOf(page, "Widerruf ohne Anmeldung")).toContainText(
      `${euros(proposal.back)} gehen zurück, ${euros(proposal.kept)} bleiben dir für ${proposal.days} Tage. Frist: ${deadline}.`,
    );
    await expect(caseOf(page, "Kündigung aus wichtigem Grund")).toContainText("„Der Export bricht seit einer Woche jedes Mal ab.“");
    // Plain words: nothing of the server's names, nothing that is missing.
    expect(await section(page).innerText()).not.toMatch(/undefined|null|NaN|[{}]|\w_\w/);
    // The warnings leave them to this section.
    await expect(page.getByTestId("admin-warnings")).not.toContainText("Vertr");

    expect(await horizontalOverflow(page)).toBe(0);
    if (info.project.use.isMobile) {
      for (const button of await section(page).getByRole("button").all()) expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    }
    for (const width of info.project.use.isMobile ? [320] : [1240, 1000, 768, 320]) {
      await page.setViewportSize({ width, height: 800 });
      expect(await horizontalOverflow(page), `${width}`).toBe(0);
    }
  });

  test("with nothing to do it says so, and the page below doesn't move when that arrives", PHONE, async ({ page, stub }) => {
    await phoneFont(page); // (so many lines are kept free)
    let answer = () => {};
    const held = new Promise<void>((go) => (answer = go));
    await page.route((url) => isContracts(url), async (route) => {
      await held;
      await route.fallback();
    });
    await stub.selling();
    await signedIn(page, OWNER);
    await page.evaluate((k) => localStorage.setItem(k, "de"), LANG_KEY);
    await page.goto("/app/admin");
    await expect(section(page).getByTestId("admin-skeleton")).toBeVisible({ timeout: 30_000 });
    const warnings = page.getByTestId("admin-warnings");
    const before = (await warnings.boundingBox())!.y;
    answer();
    await expect(page.getByTestId("admin-contracts-none")).toContainText("Nichts zu tun");
    await expect(section(page)).toContainText("Kündigungen, Widerrufe und Erstattungen laufen von selbst.");
    await expect(section(page)).not.toContainText("auf dich");
    expect(Math.abs((await warnings.boundingBox())!.y - before)).toBeLessThanOrEqual(1);
  });

  test("in English for an app in another language than German", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["late", "extraordinary"] }, "fr");
    await expect(section(page)).toContainText("2 are waiting for you");
    await expect(caseOf(page, "Withdrawal after the deadline").getByRole("button")).toHaveText(["Refund nothing", "Refund anyway"]);
    const { proposal } = await theCase(stub, "extraordinary");
    await caseOf(page, "Cancellation for good cause").getByRole("button", { name: "End it today" }).click();
    await expect(question(page).getByLabel("This much goes back")).toHaveValue((proposal.back / 100).toFixed(2));
    await expect(question(page).getByTestId("admin-yes")).toHaveText(`End and refund ${fmtCents(proposal.back, "en")}`);
  });

  test("a list that doesn't load says so and tries again; the rest of the page is there", SALE, async ({ page, stub }) => {
    let down = true;
    await page.route((url) => isContracts(url), (route) =>
      down ? route.fulfill({ status: 500, contentType: "application/json", headers: { "access-control-allow-origin": WEB }, body: "{}" }) : route.fallback(),
    );
    await stub.selling({ cases: ["late"] });
    await signedIn(page, OWNER);
    await page.evaluate((k) => localStorage.setItem(k, "de"), LANG_KEY);
    await page.goto("/app/admin");
    await expect(section(page).getByTestId("admin-failed")).toContainText("Das ließ sich nicht laden.", { timeout: 30_000 });
    await expect(page.getByTestId("admin-failed")).toHaveCount(1);
    down = false;
    await section(page).getByRole("button", { name: "Erneut versuchen" }).click();
    await expect(cases(page)).toHaveCount(1);
    await expect(section(page).getByRole("heading", { level: 2 })).toBeFocused();
  });

  test("the strip of jumps has them near its start and counts what waits", PHONE, async ({ page, stub }, info) => {
    test.skip(!info.project.use.isMobile, "the strip is the phone's");
    await sellAndOpen(page, stub, { cases: ["late", "mail_held"] });
    const jumps = page.getByRole("navigation", { name: "Bereiche" }).getByRole("link");
    await expect(jumps.first()).toHaveText("Verkauf");
    const first = jumps.nth(1);
    await expect(first).toHaveText(/^Verträge ?2$/);
    await page.getByRole("link", { name: "Umsatz" }).click();
    // (A finger is no faster: until the strip sticks it moves with the page.)
    await expect(page.getByTestId("admin-revenue").getByRole("heading", { level: 2 })).toBeInViewport();
    await first.click();
    await expect(section(page).getByRole("heading", { level: 2 })).toBeFocused();
    await expect(section(page).getByRole("heading", { level: 2 })).toBeInViewport();
  });
});

// ── the sale ─────────────────────────────────────────────────────────

const sale = (page: Page) => page.getByTestId("admin-sale-card");
/** What somebody without an account is told about plans. */
const publicly = async (stub: Stub) => (await stub.api.get("/billing/config")).json() as Promise<{ testers_only: boolean; plans: unknown[]; sale?: { open: boolean } }>;

test.describe("the sale", () => {
  test("starts for everybody by one button and its question, is paused by another, and goes on", PHONE, async ({ page, stub }, info) => {
    await sellAndOpen(page, stub, { on: "ready" });
    await expect(sale(page)).toHaveAttribute("data-state", "ready");
    await expect(sale(page).getByRole("heading")).toHaveText("Der Verkauf kann starten");
    await expect(sale(page)).toContainText("Noch siehst nur du die Preise.");
    expect((await publicly(stub)).testers_only).toBe(true);
    if (info.project.use.isMobile) for (const b of await sale(page).getByRole("button").all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);

    // Asked first: nothing happens by "Abbrechen", and the button has the focus again.
    const start = sale(page).getByRole("button", { name: "Verkauf starten" });
    const asked = page.getByTestId("admin-sale-question");
    await start.click();
    await expect(asked.getByRole("heading")).toHaveText("Verkauf für alle starten?");
    await expect(asked.getByTestId("admin-cancel")).toBeFocused();
    await asked.getByTestId("admin-cancel").click();
    await expect(start).toBeFocused();
    expect((await publicly(stub)).testers_only).toBe(true);

    await start.click();
    await asked.getByRole("button", { name: "Jetzt starten" }).click();
    await expect(toast(page)).toHaveText("Der Verkauf läuft.");
    await expect(sale(page).getByRole("heading")).toHaveText("Der Verkauf läuft");
    await expect(sale(page)).toContainText(/Seit \d+\. .+ 20\d\d kann jeder bestellen\./);
    await expect(page.getByTestId("admin-sale").getByRole("heading", { level: 2 })).toBeFocused();
    expect(await publicly(stub)).toMatchObject({ testers_only: false, sale: { open: true } });

    await sale(page).getByRole("button", { name: "Pausieren" }).click();
    await expect(asked).toContainText("Laufende Verträge gehen weiter.");
    await asked.getByRole("button", { name: "Pausieren" }).click();
    await expect(sale(page).getByRole("heading")).toHaveText("Der Verkauf ist pausiert");
    expect(await publicly(stub)).toMatchObject({ testers_only: false, sale: { open: false } });

    // Going on needs no question.
    await sale(page).getByRole("button", { name: "Weiter verkaufen" }).click();
    await expect(sale(page).getByRole("heading")).toHaveText("Der Verkauf läuft");
    expect((await publicly(stub)).sale?.open).toBe(true);
    expect(await horizontalOverflow(page)).toBe(0);
  });

  test("says what is missing instead of a button; what goes missing while the question is open, too", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { on: "ready", env: { CLEO_OPERATOR_PHONE: null, RESEND_API_KEY: null } });
    await expect(sale(page).getByRole("heading")).toHaveText("Das fehlt noch für den Verkauf");
    await expect(sale(page).getByRole("listitem")).toHaveText([/^Dein Name, deine Anschrift/, /^Der Dienst, der die Vertragsmails/]);
    await expect(sale(page).getByRole("button")).toHaveCount(0);

    await stub.selling({ on: "ready" });
    await refresh(page);
    await sale(page).getByRole("button", { name: "Verkauf starten" }).click();
    await stub.config({ selling: { env: { CLEO_OPERATOR_PHONE: null } } });
    await page.getByTestId("admin-sale-question").getByRole("button", { name: "Jetzt starten" }).click();
    await expect(toast(page)).toHaveText("Es fehlt noch etwas. In der Karte steht, was.");
    await expect(sale(page).getByRole("listitem")).toHaveCount(1);
    expect((await publicly(stub)).testers_only).toBe(true);
  });

  test("says what is worth doing beside it, and keeps nobody from starting", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { on: "ready", mail: { only_sends: true } });
    const hint = page.getByTestId("admin-sale-hint");
    await expect(hint).toContainText("Der Schlüssel von Resend darf nur senden.");
    await expect(hint).toContainText("RESEND_API_KEY auf Railway");
    await sale(page).getByRole("button", { name: "Verkauf starten" }).click();
    await page.getByTestId("admin-sale-question").getByRole("button", { name: "Jetzt starten" }).click();
    await expect(sale(page).getByRole("heading")).toHaveText("Der Verkauf läuft");
    await expect(hint).toBeVisible();
    await stub.config({ selling: { mail: { only_sends: false } } });
    await refresh(page);
    await expect(hint).toHaveCount(0);
  });

  test("with a test key there is nothing to start", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { on: "sandbox" });
    await expect(sale(page).getByRole("heading")).toHaveText("Verkauf im Testmodus");
    await expect(sale(page).getByRole("button")).toHaveCount(0);
  });

  test("a sale that ran and lacks something stands still, loudly", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { env: { RESEND_API_KEY: null } });
    await expect(sale(page).getByRole("heading")).toHaveText("Der Verkauf steht still");
    await expect(sale(page).getByRole("listitem")).toHaveCount(1);
    await expect(sale(page).getByRole("button")).toHaveText(["Pausieren"]);
  });

  test("the price page tells the owner that nobody else sees it yet", PHONE, async ({ page, stub }) => {
    await stub.selling({ on: "ready" });
    await signedIn(page, OWNER);
    await page.evaluate((k) => localStorage.setItem(k, "de"), LANG_KEY);
    await page.goto("/pricing");
    await expect(page.getByText("Noch nicht öffentlich: Der Verkauf hat noch nicht begonnen.")).toBeVisible();
    expect(await horizontalOverflow(page)).toBe(0);
  });
});

// ── a case, from the button to the books ─────────────────────────────

test.describe("a case", () => {
  test("a withdrawal: every cent is named before it goes back, then it is said and done", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["signed_out", "late"] });
    const { proposal, email } = await theCase(stub, "signed_out");
    const [back, kept] = [euros(proposal.back), euros(proposal.kept)];
    const books = () => stub.books("case_signed_out");
    const button = caseOf(page, "Widerruf ohne Anmeldung").getByRole("button", { name: `${back} zurückgeben` });
    await button.click();

    const asked = question(page);
    await expect(asked.getByRole("heading")).toHaveText(`${back} zurückgeben?`);
    await expect(asked).toContainText(email);
    await expect(asked).toContainText("Zurücknehmen kannst du das nicht.");
    await expect(asked.getByRole("term")).toHaveText(["Bezahlt", `${proposal.days} Tage Pro`, "Geht zurück"]);
    await expect(asked.getByRole("definition")).toHaveText(["29,99 €", `− ${kept}`, back]);
    // The focus is on the way back, and Escape takes it too.
    await expect(asked.getByRole("button", { name: "Abbrechen" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(asked).toHaveCount(0);
    await expect(button).toBeFocused();
    expect(await books()).toMatchObject({ plan: "pro", stripe: [{ back: 0 }] });

    await button.click();
    await asked.getByRole("button", { name: `${back} zurückgeben` }).click();
    await expect(done(page).getByRole("heading")).toHaveText(`${back} gehen zurück`);
    await expect(done(page).getByRole("heading")).toBeFocused();
    await expect(done(page)).toContainText(`Der Vertrag ist beendet. Die E-Mail an ${email} ist unterwegs.`);
    await expect(section(page)).toContainText("1 wartet auf dich");
    await expect.poll(books).toMatchObject({ plan: null, stripe: [{ status: "canceled", paid: 2999, back: proposal.back }] });
    await expect.poll(async () => (await stub.mails(email)).at(-1)?.text.replace(/\s/g, " ")).toContain(back.replace(/\s/g, " "));

    // It stays to be read; loaded again it is one of what was.
    await refresh(page);
    await expect(done(page)).toHaveCount(0);
    await expect(cases(page)).toHaveCount(1);
    await page.getByTestId("admin-recent").click();
    await expect(page.getByTestId("admin-recent-list").getByRole("listitem")).toHaveText([/^Widerruf: .* zurück\s*Lena Beispiel\s*\d+\. \S+\s*von dir$/]);
    await expect(page.getByTestId("admin-recent-list")).toContainText(`Widerruf: ${back} zurück`);
  });

  test("nothing goes back: a note for oneself, then a mail to write", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["late"] });
    const { ends_at, email } = await theCase(stub, "late");
    const end = endsAt(ends_at);
    await expect(caseOf(page, "Widerruf nach der Frist")).toContainText(`Der Vertrag endet am ${end}. Schreib der Person das kurz.`);
    await cases(page).getByRole("button", { name: "Nichts zurückgeben" }).click();
    await expect(question(page)).toContainText(`Der Vertrag endet trotzdem am ${end}.`);
    const note = question(page).getByLabel("Notiz für dich (freiwillig)");
    await note.fill("Am Telefon geklärt");
    // "Done" on the keyboard closes it and decides nothing.
    await note.press("Enter");
    await expect(note).not.toBeFocused();
    await expect(note).toHaveValue("Am Telefon geklärt");
    await question(page).getByRole("button", { name: "Nichts zurückgeben" }).click();
    await expect(done(page)).toContainText("Erledigt, nichts geht zurück");
    expect(await mailTo(page, done(page).getByRole("button", { name: "E-Mail schreiben" }))).toBe(`mailto:${email}`);
    expect(await stub.books("case_late")).toMatchObject({ plan: "pro", stripe: [{ status: "active", back: 0 }] });
    await page.getByTestId("admin-recent").click();
    await expect(page.getByTestId("admin-recent-list")).toContainText("Deine Notiz: Am Telefon geklärt");
  });

  test("a cancellation for good cause: how much goes back is the owner's, up to what was paid", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["extraordinary"] });
    const { proposal } = await theCase(stub, "extraordinary");
    const { back, days, month_days } = proposal;
    await cases(page).getByRole("button", { name: "Heute beenden" }).click();
    const asked = question(page);
    const amount = asked.getByLabel("So viel geht zurück");
    const yes = asked.getByTestId("admin-yes");
    // What is left of the month is there already.
    await expect(amount).toHaveValue((back / 100).toFixed(2).replace(".", ","));
    await expect(asked).toContainText(`Vorschlag: ${month_days! - days} Tage, die noch übrig sind.`);
    await expect(yes).toHaveText(`Beenden und ${euros(back)} zurückgeben`);

    await amount.fill("zwanzig");
    await yes.click();
    await expect(asked.getByRole("alert")).toHaveText("Gib einen Betrag ein, zum Beispiel 22,25.");
    await expect(amount).toBeFocused();
    await amount.fill("70");
    await expect(asked.getByRole("alert")).toHaveCount(0);
    await yes.click();
    await expect(asked.getByRole("alert")).toHaveText("Höchstens 69,99 € gehen noch zurück.");
    expect((await stub.books("case_extraordinary")).stripe).toMatchObject([{ status: "active", back: 0 }]);

    await amount.fill("20,5");
    await amount.press("Enter");
    await expect(yes).toHaveText("Beenden und 20,50 € zurückgeben");
    await yes.click();
    await expect(done(page).getByRole("heading")).toHaveText("20,50 € gehen zurück");
    await expect.poll(async () => (await stub.books("case_extraordinary")).stripe).toMatchObject([{ status: "canceled", paid: 6999, back: 2050 }]);
  });

  test("a change of plan taken back: the old one holds again", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["change_withdrawn"] });
    const { proposal } = await theCase(stub, "change_withdrawn");
    await cases(page).getByRole("button", { name: "Zurück zu Pro" }).click();
    // The title names the plan; how much goes back stands there all the same.
    await expect(question(page).getByRole("heading")).toHaveText("Zurück zu Pro?");
    await expect(question(page).getByRole("definition").last()).toHaveText(euros(proposal.back));
    await expect(question(page)).toContainText(`zuerst für ${proposal.credit_days} Tage, die schon bezahlt sind`);
    await question(page).getByRole("button", { name: "Zurück zu Pro" }).click();
    await expect(done(page)).toContainText("Es gilt wieder Pro");
    await expect(done(page)).toContainText(`${euros(proposal.back)} gehen zurück.`);
    await expect.poll(() => stub.books("case_change_withdrawn")).toMatchObject({ plan: "pro", stripe: [{ plan: "pro", ends_at: null, back: proposal.back }] });
  });

  test("one that fits several contracts: the picked one ends, the other goes on", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["several"] });
    const [found] = await waiting(stub);
    const [first, second] = found.orders;
    const row = caseOf(page, "Passt zu mehreren Verträgen");
    await expect(row).toContainText("Zu dieser E-Mail gehören 2 Verträge");
    const choices = row.getByRole("radiogroup", { name: "Welcher Vertrag?" }).getByRole("radio");
    await expect(choices).toHaveCount(2);
    await expect(choices.first()).toBeChecked();
    await choices.nth(1).check();
    await row.getByRole("button", { name: `${euros(second.proposal!.back)} zurückgeben` }).click();
    await expect(question(page)).toContainText(second.label.replace("CleoCuts ", ""));
    await question(page).getByTestId("admin-yes").click();
    await expect(done(page)).toBeVisible();
    await expect.poll(async () => (await stub.books(second.user_id)).stripe).toMatchObject([{ status: "canceled", back: second.proposal!.back }]);
    expect(await stub.books(first.user_id)).toMatchObject({ plan: "starter", stripe: [{ status: "active", back: 0 }] });
  });

  test("a cancellation from another address: whose it may be is shown, and the owner says that it is", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["similar"] });
    const [found] = await waiting(stub);
    const [meant] = found.orders;
    const row = caseOf(page, "Kündigung von einer anderen E-Mail");
    await expect(row).toContainText(found.email!);
    await expect(row).toContainText(`Vielleicht ist der Vertrag von ${meant.buyer!.name}, ${meant.buyer!.email} gemeint.`);
    // Nothing is decided by itself.
    const ends = async () => (await stub.books(meant.user_id)).stripe[0].ends_at;
    expect(await ends()).toBeNull();
    const button = row.getByRole("button", { name: "Zuordnen" });
    await button.click();
    await expect(question(page).getByRole("heading")).toHaveText("Diesem Vertrag zuordnen?");
    await expect(question(page)).toContainText(`${meant.buyer!.name}, ${meant.buyer!.email}`);
    await expect(question(page)).toContainText("Zurücknehmen kannst du das nicht.");
    await page.keyboard.press("Escape");
    await expect(button).toBeFocused();
    expect(await ends()).toBeNull();

    await button.click();
    await question(page).getByRole("button", { name: "Zuordnen" }).click();
    await expect(toast(page)).toHaveText("Zugeordnet. Die Person bekommt eine E-Mail.");
    await expect(page.getByTestId("admin-contracts-none")).toBeVisible();
    await expect.poll(ends).not.toBeNull();
    for (const to of [found.email!, meant.buyer!.email!]) await expect.poll(async () => (await stub.mails(to)).length, { message: to }).toBeGreaterThan(0);
    await page.getByTestId("admin-recent").click();
    await expect(page.getByTestId("admin-recent-list")).toContainText("Kündigung: einem Vertrag zugeordnet");
    await expect(page.getByTestId("admin-recent-list")).toContainText(/Kündigung: endet am \d+\.\s/);
  });

  test("a withdrawal from another address, of two people of that name: the picked one's comes back with its sum", SALE, async ({ page, stub }) => {
    const [one, two] = [testAccount("one"), testAccount("two")];
    await stub.selling({ customers: [{ id: one, state: "active", days: 7 }, { id: two, state: "active", days: 3 }] });
    const sent = await stub.api.post("/contract/withdraw", { data: { name: "beispiel  Lena", email: testEmail("other"), lang: "de", token: "a".repeat(32) } });
    expect(sent.ok(), await sent.text()).toBe(true);
    await open(page, stub);
    const row = caseOf(page, "Widerruf von einer anderen E-Mail");
    const choices = row.getByRole("radiogroup", { name: "Welcher Vertrag?" });
    await expect(choices.getByRole("radio")).toHaveCount(2);
    await choices.getByText(testEmail("two")).click();
    await row.getByRole("button", { name: "Zuordnen" }).click();
    await expect(question(page)).toContainText(testEmail("two"));
    await question(page).getByTestId("admin-yes").click();
    await expect(toast(page)).toHaveText("Zugeordnet. Der Widerruf steht jetzt als eigener Fall in der Liste.");
    // No money has moved: that is asked for as with any other.
    const now = caseOf(page, "Widerruf ohne Anmeldung");
    await expect(now.getByRole("button", { name: /zurückgeben$/ })).toHaveCount(2);
    await expect(cases(page)).toHaveCount(1);
    expect((await stub.books(two)).stripe).toMatchObject([{ back: 0 }]);
    expect((await waiting(stub))[0].orders[0].user_id).toBe(two);
  });

  test("a contract that came back: the plan goes on, and it is sent once more", PHONE, async ({ page, stub }) => {
    const customer = testAccount("bounced");
    await sellAndOpen(page, stub, { customers: [{ id: customer, state: "bounced" }] });
    const row = caseOf(page, "Eine E-Mail kam zurück");
    await expect(row).toContainText("Den Vertrag hat die Person nicht bekommen, ihr Tarif läuft trotzdem.");
    await expect(row).toContainText(testEmail("bounced"));
    expect((await stub.books(customer)).plan).toBe("pro");
    const mails = (await stub.mails(testEmail("bounced"))).length;
    await row.getByRole("button", { name: "Noch einmal senden" }).click();
    await expect(done(page)).toContainText("Kommt sie wieder zurück, steht es nach ein paar Minuten wieder hier.");
    await expect.poll(async () => (await stub.mails(testEmail("bounced"))).length).toBe(mails + 1);
  });

  test("what is only to be seen or tried again goes at once, without a question", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["mail_held", "mail_failed", "charged_after_end"] });
    const { email } = (await waiting(stub)).find((c) => c.needs === "mail_failed")!;
    const mails = (await stub.mails(email!)).length;
    await caseOf(page, "Eine E-Mail ging nicht raus").getByRole("button", { name: "Noch einmal senden" }).click();
    await expect(done(page)).toContainText("Noch einmal losgeschickt");
    await expect.poll(async () => (await stub.mails(email!)).length).toBe(mails + 1);
    await caseOf(page, "Nach dem Ende abgebucht").getByRole("button", { name: "Gesehen" }).click();
    await expect(done(page)).toHaveCount(2);
    await caseOf(page, "Zu viele Formulare an einem Tag").getByRole("button", { name: "Gesehen" }).click();
    await expect(done(page).filter({ hasText: "Erledigt" })).toHaveCount(2);
    await expect(section(page)).not.toContainText("auf dich");
    expect(await waiting(stub)).toEqual([]);
  });

  test("one that fails again says so and stays", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["stripe_failed"], stripe: { refuse: { "POST /v1/subscriptions": 403 } } });
    const again = cases(page).getByRole("button", { name: "Noch einmal versuchen" });
    await again.click();
    await expect(cases(page).getByRole("alert")).toHaveText("Das hat wieder nicht geklappt. CleoCuts versucht es weiter, probier es später noch einmal.");
    await expect(section(page)).toContainText("1 wartet auf dich");
    await stub.config({ selling: { stripe: { refuse: {} } } });
    await again.click();
    await expect(done(page)).toContainText("Noch einmal losgeschickt");
    expect((await stub.books("case_stripe_failed")).stripe[0].ends_at).not.toBeNull();
  });

  test("Stripe doesn't answer: nothing has happened, and what was typed is still there", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["extraordinary"], stripe: { down: true } });
    await cases(page).getByRole("button", { name: "Heute beenden" }).click();
    await question(page).getByLabel("So viel geht zurück").fill("12,34");
    await question(page).getByTestId("admin-yes").click();
    await expect(question(page).getByRole("alert")).toHaveText("Stripe antwortet gerade nicht. Es ist nichts passiert, versuch es gleich noch einmal.");
    await expect(question(page).getByLabel("So viel geht zurück")).toHaveValue("12,34");
    expect(await stub.books("case_extraordinary")).toMatchObject({ plan: "studio", stripe: [{ status: "active", back: 0 }] });
    await stub.config({ selling: { stripe: { down: false } } });
    await question(page).getByTestId("admin-yes").click();
    await expect(done(page)).toContainText("12,34 € gehen zurück");
  });

  test("somebody was faster: it says the case is settled, and shows what is true", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["late", "mail_held"] });
    const { id } = await theCase(stub, "late");
    await caseOf(page, "Widerruf nach der Frist").getByRole("button", { name: "Trotzdem zurückgeben" }).click();
    await stub.admin("/admin/contracts/act", { id, action: "dismiss" });
    await question(page).getByTestId("admin-yes").click();
    await expect(toast(page)).toHaveText("Dieser Fall ist schon erledigt.");
    await expect(question(page)).toHaveCount(0);
    await expect(cases(page)).toHaveCount(1);
    await expect(section(page).getByRole("heading", { level: 2 })).toBeFocused();
    expect((await stub.books("case_late")).stripe).toMatchObject([{ status: "active", back: 0 }]);
  });

  test("a customer who can sign in again: nothing ends, and it says why", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["sign_in_gone"], clerk: { down: true } });
    await cases(page).getByRole("button", { name: "Vertrag beenden" }).click();
    await question(page).getByTestId("admin-yes").click();
    await expect(question(page).getByRole("alert")).toHaveText("Clerk antwortet gerade nicht. Es ist nichts passiert, versuch es später noch einmal.");
    await stub.config({ selling: { clerk: { down: false, back: true } } });
    await question(page).getByTestId("admin-yes").click();
    await expect(toast(page)).toHaveText("Das Konto ist bei Clerk wieder da, der Kunde kann sich anmelden. Der Vertrag läuft weiter, du musst nichts tun.");
    await expect(page.getByTestId("admin-contracts-none")).toBeVisible();
    expect(await stub.books("case_sign_in_gone")).toMatchObject({ plan: "pro", stripe: [{ status: "active", back: 0 }] });
  });

  test("a second tap does nothing twice", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["signed_out", "charged_after_end"] });
    const sent: string[] = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && isContracts(r)) sent.push(r.postData() ?? "");
    });
    await caseOf(page, "Nach dem Ende abgebucht").getByRole("button", { name: "Gesehen" }).dblclick();
    await expect(done(page)).toHaveCount(1);
    await caseOf(page, "Widerruf ohne Anmeldung").getByRole("button").first().click();
    await question(page).getByTestId("admin-yes").dblclick();
    await expect(done(page)).toHaveCount(2);
    expect(sent.map((x) => JSON.parse(x).action)).toEqual(["dismiss", "withdraw_now"]);
  });

  test("no answer: it looks how the case stands before it says anything", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["signed_out"] });
    const { proposal } = await theCase(stub, "signed_out");
    const back = euros(proposal.back);
    const act = `${API}/admin/contracts/act`;
    const books = async () => (await stub.books("case_signed_out")).stripe;
    await cases(page).getByRole("button", { name: `${back} zurückgeben` }).click();
    const yes = question(page).getByTestId("admin-yes");
    // It never got there.
    await page.route(act, (route) => route.abort("connectionfailed"));
    await yes.click();
    const failed = question(page).getByRole("alert");
    await expect(failed).toHaveText("Es kam keine Antwort, und erledigt ist es noch nicht. Versuch es gleich noch einmal.");
    await readable(page, failed);
    expect(await books()).toMatchObject([{ back: 0 }]);
    // It got there, only the answer didn't come back: the money is on its way.
    await page.unroute(act);
    await page.route(act, async (route) => {
      await route.fetch();
      await route.abort("connectionfailed");
    });
    await yes.click();
    await expect(done(page).getByRole("heading")).toHaveText(`${back} gehen zurück`);
    await expect.poll(books).toMatchObject([{ status: "canceled", back: proposal.back }]);
  });

  test("without a connection: it didn't work, nothing is lost", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["late"] });
    await cases(page).getByRole("button", { name: "Nichts zurückgeben" }).click();
    await question(page).getByLabel("Notiz für dich (freiwillig)").fill("Bleibt stehen");
    await page.context().setOffline(true);
    await question(page).getByTestId("admin-yes").click();
    await expect(question(page).getByRole("alert")).toHaveText(UNSURE);
    await expect(question(page).getByLabel("Notiz für dich (freiwillig)")).toHaveValue("Bleibt stehen");
    await page.context().setOffline(false);
    await question(page).getByTestId("admin-yes").click();
    await expect(done(page)).toBeVisible();
  });

  test("the list stands still while a question is open, and goes on after it", SALE, async ({ page, stub }) => {
    const asked: string[] = [];
    page.on("request", (r) => {
      if (r.url().startsWith(`${API}/admin/`)) asked.push(new URL(r.url()).pathname);
    });
    await stub.selling({ cases: ["late"] });
    await page.clock.install({ time: (await stub.admin<{ as_of: string }>("/admin/overview")).as_of });
    await open(page, stub);
    await cases(page).getByRole("button", { name: "Nichts zurückgeben" }).click();
    asked.length = 0;
    await page.clock.runFor(61_000);
    await expect.poll(() => asked.includes("/admin/overview")).toBe(true);
    expect(asked).not.toContain("/admin/contracts");
    await expect(question(page)).toBeVisible();
    await question(page).getByRole("button", { name: "Abbrechen" }).click();
    await page.clock.runFor(61_000);
    await expect.poll(() => asked.includes("/admin/contracts")).toBe(true);
  });

  test("an account with a plan was stopped: minutes back from the case itself", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["guard_stopped"] });
    const row = caseOf(page, "Ein Konto mit Tarif wurde gestoppt");
    await row.getByRole("button", { name: "Minuten geben" }).click();
    const form = page.getByTestId("admin-give-minutes");
    await form.getByLabel("Minuten", { exact: true }).fill("45");
    await form.getByLabel("Grund, nur für dich").fill("Kostenbremse");
    await form.getByRole("button", { name: "45 Minuten geben" }).click();
    await expect(toast(page)).toHaveText("45 Minuten sind da.");
    await expect(form).toHaveCount(0);
    await expect(row.getByRole("button", { name: "Minuten geben" })).toBeFocused();
    await expect(userRow(page, "lena.guard-stopped@example.com")).toContainText("64 / 675");
    expect(await mailTo(page, row.getByRole("button", { name: "E-Mail schreiben" }))).toBe("mailto:lena.guard-stopped@example.com");
  });
});

// ── below the cases ──────────────────────────────────────────────────

test.describe("below the cases", () => {
  test("what fits nobody waits for nobody: seen, it is gone", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["no_contract"] });
    await expect(page.getByTestId("admin-contracts-none")).toBeVisible();
    const line = page.getByTestId("admin-strangers");
    await expect(line).toHaveText(/^Passt zu niemandem\s*1$/);
    await expect(line).toHaveAttribute("aria-expanded", "false");
    await line.click();
    const row = page.getByTestId("admin-stranger");
    await expect(row).toContainText("lena.unknown@example.com");
    await expect(row).toContainText("Widerruf");
    await row.getByRole("button", { name: "Gesehen" }).click();
    await expect(line).toHaveCount(0);
    await expect(section(page).getByRole("heading", { level: 2 })).toBeFocused();
    expect(await waiting(stub)).toEqual([]);
  });

  test("a letter counts from the day it arrived, and its receipt goes out", PHONE, async ({ page, stub }) => {
    const customer = testAccount("customer");
    await sellAndOpen(page, stub, { customers: [{ id: customer, state: "active", days: 7 }] });
    const { as_of } = await stub.admin<{ as_of: string }>("/admin/overview");
    const arrived = contractToday(Date.parse(as_of) - 2 * 86_400_000);
    await page.getByTestId("admin-enter").click();
    const form = page.getByTestId("admin-enter-form");
    await expect(form.getByRole("radio", { name: "Widerruf" })).toBeFocused();
    await form.getByLabel("Angekommen am").fill(arrived);
    await form.getByLabel("Name").fill("Lena Beispiel");
    await form.getByLabel("E-Mail vom Kauf").fill(testEmail("customer"));
    // Without a connection nothing of it is lost.
    await page.context().setOffline(true);
    await form.getByRole("button", { name: "Eintragen" }).click();
    await expect(form.getByRole("alert")).toHaveText(UNSURE);
    await expect(form.getByLabel("Angekommen am")).toHaveValue(arrived);
    await expect(form.getByLabel("E-Mail vom Kauf")).toHaveValue(testEmail("customer"));
    await page.context().setOffline(false);
    await form.getByRole("button", { name: "Eintragen" }).click();
    await expect(toast(page)).toHaveText("Eingetragen. Braucht es noch dich, steht es jetzt oben.");
    await expect(form).toHaveCount(0);
    const [receipt] = await expectMails(stub, testEmail("customer"), 1);
    expect(receipt.text.replace(/\s/g, " ")).toContain(contractDayShort(arrived, "de").replace(/\s/g, " "));
  });

  test("a letter's form stands still at the first tap", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, {});
    await page.getByTestId("admin-enter").click();
    const form = page.getByTestId("admin-enter-form");
    await form.getByRole("radio", { name: "Kündigung" }).check();
    const before = await places(form);
    await form.getByRole("radio", { name: "Außerordentlich, aus wichtigem Grund" }).click();
    await form.getByRole("radio", { name: "Ordentlich", exact: true }).click();
    expect(await places(form)).toEqual(before);
  });

  test("a cancellation by letter: for good cause, on a day; mistakes are said at their field", PHONE, async ({ page, stub }) => {
    const customer = testAccount("customer");
    await sellAndOpen(page, stub, { customers: [{ id: customer, state: "active", days: 7 }] });
    const sent: string[] = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && isContracts(r)) sent.push(r.postData() ?? "");
    });
    const { as_of } = await stub.admin<{ as_of: string }>("/admin/overview");
    const day = (offset: number) => contractToday(Date.parse(as_of) + offset * 86_400_000);
    await page.getByTestId("admin-enter").click();
    const form = page.getByTestId("admin-enter-form");
    await form.getByRole("radio", { name: "Kündigung" }).check();
    await form.getByRole("radio", { name: "Außerordentlich, aus wichtigem Grund" }).check();
    await form.getByLabel("Ende des Vertrags").selectOption("An einem Datum");
    await form.getByLabel("Angekommen am").fill(day(1));
    await form.getByLabel("E-Mail vom Kauf").fill("lena@example");
    await form.getByRole("button", { name: "Eintragen" }).click();
    await expect(form.getByRole("alert")).toHaveText([
      "Wähl einen Tag bis heute.", "Trag den Namen ein.", "Das ist keine E-Mail-Adresse.", "Schreib kurz den Grund dazu.",
      `Wähle ein Datum ab dem ${contractDay(day(0), "de")}.`,
    ]);
    await expect(form.getByLabel("Angekommen am")).toBeFocused();
    expect(sent).toEqual([]);

    await form.getByLabel("Angekommen am").fill(day(-1));
    await form.getByLabel("Name").fill("Lena Beispiel");
    await form.getByLabel("E-Mail vom Kauf").fill(testEmail("customer"));
    await form.getByLabel("Grund", { exact: true }).fill("Der Export bricht ab.\nJedes Mal.");
    await form.getByLabel("Datum", { exact: true }).fill(day(3));
    await expect(form.getByRole("alert")).toHaveCount(0);
    await form.getByRole("button", { name: "Eintragen" }).click();
    // It needs the owner's word on the reason: at the top of the list.
    const row = caseOf(page, "Kündigung aus wichtigem Grund");
    await expect(row).toContainText("Der Export bricht ab.");
    await expect(row).toContainText(testEmail("customer"));
    await expect(form).toHaveCount(0);
  });
});

/** The mails to an address, once there are as many. */
async function expectMails(stub: Stub, to: string, count: number) {
  await expect.poll(async () => (await stub.mails(to)).length).toBe(count);
  return stub.mails(to);
}

// ── at a user's row ──────────────────────────────────────────────────

test.describe("at a user's row", () => {
  const LENA = () => `user_${testAccount("lena")}`; // (deleting it asks Clerk)
  const LENAS = () => `${LENA()}@example.com`;
  const dots = (page: Page, email: string) => userRow(page, email).getByRole("button", { name: `Mehr zu ${email}` });
  const menu = (page: Page) => page.getByTestId("admin-user-menu");

  test("a customer is found by the name in the contract or a number, whatever address the account has", PHONE, async ({ page, stub }) => {
    const customer = testAccount("hidden");
    await sellAndOpen(page, stub, { customers: [{ id: customer, state: "active" }, { id: testAccount("none"), state: "open" }] });
    // The account goes by a hidden address: the contract knows who it is.
    await stub.config({ users: [{ id: customer, email: "q7x2@relay.example.com" }] });
    const [order] = (await stub.books(customer)).orders;
    const field = page.getByRole("searchbox", { name: "Nutzer suchen" });
    await expect(field).toHaveAttribute("placeholder", "E-Mail, Name oder Bestellnummer");
    for (const words of ["beispiel, lena", testEmail("hidden"), order.id]) {
      await field.fill(words);
      const row = userRow(page, "q7x2@relay.example.com");
      await expect(row, words).toContainText(`im Vertrag: Lena Beispiel, ${testEmail("hidden")}`);
      await expect(page.getByTestId("admin-user"), words).toHaveCount(1);
    }
    // Somebody without a plan: its filter stays where it is.
    await field.fill(testEmail("none"));
    await expect(userRow(page, testEmail("none"))).toBeVisible();
    await expect(page.getByTestId("admin-filter-plan")).toHaveText(/^Abo ?0$/);
    await field.fill("beispiel");
    // What can be done at a row can be done here.
    await userRow(page, "q7x2@relay.example.com").getByTestId("admin-user-more").click();
    await expect(page.getByTestId("admin-user-menu")).toBeVisible();
    await field.fill("");
    await expect(page.getByTestId("admin-user-menu")).toHaveCount(0);
    await expect(page.getByTestId("admin-users")).not.toContainText("im Vertrag");
  });

  test("minutes for this month and the next", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { customers: [{ id: LENA(), state: "active" }] });
    const row = userRow(page, LENAS());
    await expect(row).toContainText("64 / 240");
    await dots(page, LENAS()).click();
    await expect(dots(page, LENAS())).toHaveAttribute("aria-expanded", "true");
    await expect(menu(page).getByRole("button")).toHaveText(["Minuten geben", "Export zurückgeben", "Konto löschen"]);
    await menu(page).getByRole("button", { name: "Minuten geben" }).click();

    const form = page.getByTestId("admin-give-minutes");
    await expect(form.getByLabel("Minuten", { exact: true })).toBeFocused();
    await form.getByLabel("Minuten", { exact: true }).fill("0");
    await form.getByTestId("admin-yes").click();
    await expect(form.getByRole("alert")).toHaveText(["Gib 1 bis 1000 Minuten ein.", "Schreib kurz dazu, warum."]);
    await form.getByLabel("Minuten", { exact: true }).fill("30");
    await form.getByLabel("Grund, nur für dich").fill("Ausfall am 21. Dezember");
    await form.getByRole("button", { name: "30 Minuten geben" }).click();
    await expect(toast(page)).toHaveText("30 Minuten sind da.");
    await expect(row).toContainText("64 / 270");
    await expect(dots(page, LENAS())).toBeFocused();

    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Minuten geben" }).click();
    await form.getByLabel("Minuten", { exact: true }).fill("1");
    await form.getByRole("radio", { name: "Der nächste" }).check();
    await form.getByLabel("Grund, nur für dich").fill("Noch eine");
    await form.getByRole("button", { name: "1 Minute geben" }).click();
    await expect(toast(page)).toHaveText("1 Minute kommt im nächsten Monat dazu.");
    await expect(row).toContainText("64 / 270");
  });

  test("an answer that doesn't come: it is said where one sees it, and pressed again it is given once", PHONE, async ({ page, stub, isMobile }) => {
    const video = async () => (await stub.seed("done", { owner: LENA(), renders_ok: 3 })).id;
    await stub.selling({ customers: [{ id: LENA(), state: "active" }] });
    const id = await video();
    await open(page, stub);
    if (isMobile) await page.setViewportSize({ width: 390, height: 664 });
    // The server takes it, its answer is lost.
    await page.route(`${API}/admin/credits/*`, async (route) => {
      await route.fetch();
      await route.abort("connectionfailed");
    });
    // The row is the last thing above the tab bar when its form is opened.
    const row = userRow(page, LENAS());
    await row.evaluate((el) => window.scrollBy(0, el.getBoundingClientRect().bottom - innerHeight + 80));
    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Minuten geben" }).click();
    const form = page.getByTestId("admin-give-minutes");
    await form.getByLabel("Minuten", { exact: true }).fill("30");
    await form.getByLabel("Grund, nur für dich").fill("Ausfall");
    const unsure = "Es kam keine Antwort. Drück noch einmal auf den Knopf: Doppelt zählt es nicht.";
    await form.getByTestId("admin-yes").click();
    await expect(form.getByRole("alert")).toHaveText(unsure);
    await readable(page, form.getByRole("alert"));
    await expect(row).toContainText("64 / 270");
    await page.unroute(`${API}/admin/credits/*`);
    await form.getByTestId("admin-yes").click();
    await expect(toast(page)).toHaveText("30 Minuten sind da.");
    await expect(row).toContainText("64 / 270");

    // An export the same way.
    await page.route(`${API}/admin/credits/export`, async (route) => {
      await route.fetch();
      await route.abort("connectionfailed");
    });
    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Export zurückgeben" }).click();
    const other = page.getByTestId("admin-give-export");
    await other.getByLabel("Link zum Video").fill(`${WEB}/app/p/${id}`);
    await other.getByTestId("admin-yes").click();
    await expect(other.getByRole("alert")).toHaveText(unsure);
    await page.unroute(`${API}/admin/credits/export`);
    await other.getByTestId("admin-yes").click();
    await expect(toast(page)).toHaveText("Das Video hat wieder 1 Export.");
  });

  test("an export back, by the link the person sent", PHONE, async ({ page, stub }) => {
    await stub.selling({ customers: [{ id: LENA(), state: "active" }] });
    const video = await stub.seed("done", { owner: LENA(), renders_ok: 3 });
    await open(page, stub);
    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Export zurückgeben" }).click();
    const form = page.getByTestId("admin-give-export");
    const link = form.getByLabel("Link zum Video");
    const yes = form.getByRole("button", { name: "1 Export zurückgeben" });
    await link.fill("https://cleocuts.com/pricing");
    await yes.click();
    await expect(form.getByRole("alert")).toHaveText("In diesem Link steckt kein Video.");
    await link.fill(`${WEB}/app/p/0123456789ab`);
    await yes.click();
    await expect(form.getByRole("alert")).toHaveText("Dieses Video gibt es nicht mehr.");
    await link.fill(`${WEB}/app/p/${video.id}`);
    await yes.click();
    await expect(toast(page)).toHaveText("Das Video hat wieder 1 Export.");
    await expect(form).toHaveCount(0);
  });

  test("an account is deleted by one button, asked first: the plan over, the sign-in and the address on the beta list gone", PHONE, async ({ page, stub }) => {
    await stub.selling({ customers: [{ id: LENA(), state: "active" }] });
    await stub.approve(LENAS());
    await open(page, stub);
    await expect(page.getByTestId("admin-beta-row")).toHaveCount(1);
    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Konto löschen" }).click();
    const asked = page.getByTestId("admin-delete-question");
    await expect(asked.getByRole("heading")).toHaveText(`${LENAS()} ganz löschen?`);
    await expect(asked).toContainText("Das Abo endet sofort, zurück geht nichts von selbst.");
    await expect(asked).toContainText("Damit ist auch die Anmeldung weg, und die Adresse steht nicht mehr auf der Beta-Liste, außer ein anderes Konto nutzt sie auch.");
    await expect(asked.getByRole("button", { name: "Abbrechen" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(asked).toHaveCount(0);
    await expect(dots(page, LENAS())).toBeFocused();

    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Konto löschen" }).click();
    await asked.getByRole("button", { name: "Konto löschen" }).click();
    await expect(toast(page)).toHaveText("Konto gelöscht.");
    await expect(userRow(page, LENAS())).toHaveCount(0);
    await expect(page.getByTestId("admin-beta-row")).toHaveCount(0);
    expect((await stub.books(LENA())).stripe).toMatchObject([{ status: "canceled" }]);
  });

  test("Stripe or Clerk doesn't answer: nothing has begun, it says so, and the same button does it later", SALE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { customers: [{ id: LENA(), state: "active" }], stripe: { down: true } });
    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Konto löschen" }).click();
    const asked = page.getByTestId("admin-delete-question");
    const yes = asked.getByRole("button", { name: "Konto löschen" });
    await yes.click();
    await expect(asked.getByRole("alert")).toHaveText("Stripe antwortet gerade nicht. Es ist noch nichts gelöscht.");
    await stub.config({ selling: { stripe: { down: false }, clerk: { down: true } } });
    await yes.click();
    await expect(asked.getByRole("alert")).toHaveText("Clerk antwortet gerade nicht. Es ist noch nichts gelöscht. Versuch es später noch einmal.");
    expect(await stub.books(LENA())).toMatchObject({ plan: "pro", stripe: [{ status: "active" }] });
    await stub.config({ selling: { clerk: { down: false } } });
    await yes.click();
    await expect(toast(page)).toHaveText("Konto gelöscht.");
    await expect(userRow(page, LENAS())).toHaveCount(0);
  });

  test("an account is deleted and the answer gets lost: nobody says it didn't work, the next press says it is gone", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { customers: [{ id: LENA(), state: "active" }] });
    await page.route(`${API}/admin/accounts/delete`, async (route) => {
      await route.fetch();
      await route.abort("connectionfailed");
    });
    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Konto löschen" }).click();
    const asked = page.getByTestId("admin-delete-question");
    const yes = asked.getByRole("button", { name: "Konto löschen" });
    await yes.click();
    await expect(asked.getByRole("alert")).toHaveText(UNSURE);
    await readable(page, asked.getByRole("alert"));
    await page.unroute(`${API}/admin/accounts/delete`);
    await yes.click();
    await expect(toast(page)).toHaveText("Dieses Konto gibt es nicht mehr.");
    await expect(userRow(page, LENAS())).toHaveCount(0);
  });

  test("only what makes sense: no minutes without a plan, no export without access, nothing at the owner's own", SALE, async ({ page, stub }) => {
    await stub.selling({ customers: [{ id: testAccount("former"), state: "former" }] });
    await stub.config({
      users: [{ id: testAccount("beta"), email: testEmail("beta") }],
      beta: [{ email: testEmail("beta"), activated_ago_s: 86_400, user_id: testAccount("beta") }],
    });
    await open(page, stub);
    const lines = async (email: string) => {
      await dots(page, email).click();
      const texts = await menu(page).getByRole("button").allTextContents();
      await dots(page, email).click();
      await expect(menu(page)).toHaveCount(0);
      return texts;
    };
    expect(await lines(testEmail("beta"))).toEqual(["Export zurückgeben", "Konto löschen"]);
    expect(await lines(testEmail("former"))).toEqual(["Konto löschen"]);
    // Approving stays one tap away.
    await expect(userRow(page, testEmail("former")).getByTestId("admin-approve")).toBeVisible();
    await expect(page.getByTestId("admin-user").filter({ hasText: "Inhaber" }).getByRole("button")).toHaveCount(0);
    // Another filter closes what is open, for good.
    await dots(page, testEmail("beta")).click();
    await page.getByTestId("admin-filter-none").click();
    await expect(userRow(page, testEmail("beta"))).toHaveCount(0);
    await page.getByTestId("admin-filter-all").click();
    await expect(userRow(page, testEmail("beta"))).toBeVisible();
    await expect(menu(page)).toHaveCount(0);
  });

  test("in a table on a wide screen, in rows on a narrower one; what is open spans it", SALE, async ({ page, stub }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await sellAndOpen(page, stub, { customers: [{ id: LENA(), state: "active" }, { id: testAccount("former"), state: "former" }] });
    const users = page.getByTestId("admin-users");
    await expect(users.getByRole("table")).toHaveCount(1);
    await dots(page, LENAS()).click();
    await menu(page).getByRole("button", { name: "Minuten geben" }).click();
    const [form, table] = [page.getByTestId("admin-give-minutes"), users.getByRole("table")];
    expect(Math.abs((await form.boundingBox())!.width - (await table.boundingBox())!.width)).toBeLessThanOrEqual(2);
    await form.getByRole("button", { name: "Abbrechen" }).click();
    for (const width of [1280, 1100, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 800 });
      await expect(users.getByRole("table"), `${width}`).toHaveCount(0);
      await dots(page, LENAS()).click();
      await expect(menu(page)).toBeVisible();
      expect(await horizontalOverflow(page), `${width}`).toBe(0);
      await dots(page, LENAS()).click();
    }
  });
});

// ── the whole of it ──────────────────────────────────────────────────

test("an address is text on the page and nothing else, whatever is open", PHONE, async ({ page, stub }) => {
  const customer = `user_${testAccount("lena")}`;
  const urls: string[] = [];
  const logged: string[] = [];
  page.on("request", (r) => urls.push(r.url()));
  page.on("console", (m) => logged.push(m.text()));
  await sellAndOpen(page, stub, { cases: "all", customers: [{ id: customer, state: "active" }] });
  const address = /(@|%40)example/i;
  const none = async (where: string) => {
    const attributes = await page.evaluate(() =>
      [...document.querySelectorAll("*")].flatMap((el) => [...el.attributes].map((a) => `${el.tagName.toLowerCase()} ${a.name}="${a.value}"`)),
    );
    expect(attributes.filter((a) => address.test(a) && !a.endsWith('placeholder="name@example.com"')), where).toEqual([]);
  };
  await page.getByTestId("admin-strangers").click();
  await none("the list");
  await caseOf(page, "Widerruf ohne Anmeldung").getByRole("button").first().click();
  await none("a question");
  await question(page).getByTestId("admin-yes").click();
  await expect(done(page)).toBeVisible();
  await page.getByTestId("admin-enter").click();
  await page.getByTestId("admin-enter-form").getByLabel("E-Mail vom Kauf").fill("lena@example.com");
  await none("a letter");
  await page.getByTestId("admin-user-search").fill(`${customer}@example.com`);
  await expect(page.getByTestId("admin-user")).toHaveCount(1);
  await none("a search");
  await userRow(page, `${customer}@example.com`).getByTestId("admin-user-more").click();
  await page.getByTestId("admin-user-menu").getByRole("button", { name: "Konto löschen" }).click();
  await none("deleting");
  expect(urls.filter((u) => address.test(u))).toEqual([]);
  expect(logged.filter((l) => address.test(l))).toEqual([]);
  const kept = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, history.state, document.cookie, document.title]));
  expect(kept).not.toContain("lena.");
});

test.describe("on a phone", () => {
  test.skip(({ isMobile }) => !isMobile, "no bars over the page on a computer");

  /** Between the strip at the top and the tab bar; what is taller begins there. */
  const inView = async (page: Page, what: Locator) => {
    const [strip, box, tabs] = [(await page.getByTestId("admin-jumps").boundingBox())!, (await what.boundingBox())!, (await page.getByTestId("tabbar").boundingBox())!];
    const above = box.y - (strip.y + strip.height);
    const below = tabs.y - (box.y + box.height);
    return above >= 0 && (below >= 0 || (above < 20 && above + below < 20));
  };

  test("what opens low on the screen is in view, clear of the tab bar", PHONE, async ({ page, stub }) => {
    await sellAndOpen(page, stub, { cases: ["signed_out", "after_change", "change_withdrawn", "extraordinary"], customers: [{ id: testAccount("former"), state: "former" }] });
    const opens = async (button: Locator, what: Locator) => {
      await button.evaluate((el) => el.scrollIntoView({ block: "end" }));
      await button.click();
      await expect.poll(() => inView(page, what)).toBe(true);
    };
    const cancel = page.getByTestId("admin-cancel");
    await opens(cases(page).last().getByRole("button").first(), question(page));
    await cancel.click();
    await opens(page.getByTestId("admin-enter"), page.getByTestId("admin-enter-form"));
    await cancel.click();
    const menu = page.getByTestId("admin-user-menu");
    await opens(userRow(page, testEmail("former")).getByTestId("admin-user-more"), menu);
    await opens(menu.getByRole("button", { name: "Konto löschen" }), page.getByTestId("admin-delete-question"));
  });

  test("a long list closed again leaves its button in view, clear of the strip", PHONE, async ({ page, stub }) => {
    // (The stub knows one of them.)
    await page.route((url) => isContracts(url), async (route) => {
      const response = await route.fetch();
      const list = await response.json();
      await route.fulfill({ response, json: { ...list, strangers: 24, cases: Array.from({ length: 24 }, (_, i) => ({ ...list.cases[0], id: `d_${i}` })) } });
    });
    await sellAndOpen(page, stub, { cases: ["no_contract"] });
    await page.getByTestId("admin-strangers").click();
    const rows = page.getByTestId("admin-stranger");
    const all = section(page).getByTestId("admin-show-all");
    await expect(rows).toHaveCount(8);
    await all.click();
    await expect(rows).toHaveCount(24);
    await all.click();
    await expect(rows).toHaveCount(8);
    await expect.poll(() => inView(page, all)).toBe(true);
  });
});

test("with a test key the owner has the contracts too, though nothing is for sale", SALE, async ({ page, stub }) => {
  const tester = testAccount("tester");
  await sellAndOpen(page, stub, { on: "sandbox", env: { CLEO_BILLING_TESTERS: tester } });
  await expect(section(page).getByRole("heading", { level: 2 })).toHaveText("Verträge");
  await expect(page.getByTestId("admin-contracts-none")).toBeVisible();
});

test("while billing is off there is nothing of it, and nothing is asked", PHONE, async ({ page, stub }) => {
  await stub.closedBeta();
  await stub.config({ users: [{ id: testAccount("lena"), email: testEmail("lena") }] });
  const asked: string[] = [];
  page.on("request", (r) => {
    if (isContracts(r)) asked.push(r.url());
  });
  await signedIn(page, OWNER);
  await page.evaluate((k) => localStorage.setItem(k, "de"), LANG_KEY);
  await page.goto("/app/admin");
  await expect(userRow(page, testEmail("lena"))).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("admin").getByRole("heading", { level: 2 })).toHaveText(["Warnungen", "Beta-Liste", "Kosten", "Videos", "Nutzer", "Umsatz"]);
  await expect(page.getByTestId("admin")).not.toContainText("Verträge");
  // At an account there is only deleting it (admin.spec).
  await page.getByTestId("admin-user-more").click();
  await expect(page.getByTestId("admin-user-menu").getByRole("button")).toHaveText(["Konto löschen"]);
  expect(asked).toEqual([]);
});
