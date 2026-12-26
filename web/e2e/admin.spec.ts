/**
 * The owner's dashboard (/app/admin; E2E_MODE=auth E2E_EDITOR_V2=1): who
 * gets in, what stands there, adding and removing addresses, one tap to
 * approve an account, and what happens when a part doesn't load. The
 * closed beta's switches are on and the numbers are the stub's own, from
 * the real /admin routes; page.route only where the stub can't get there
 * (a server that fails, a quiet one, a fixed time). In German mostly: the
 * owner reads it so.
 */
import type { Locator, Page, Request } from "@playwright/test";
import { testUserHeader } from "../src/components/auth/testUser";
import { horizontalOverflow, LANG_KEY } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, OWNER, signedIn, test, testAccount, testEmail, type Stub } from "./support/fixtures";

const TAG = { tag: ["@auth", "@editor-v2"] };
/** … and on WebKit as an iPhone: the owner's phone. */
const PHONE = { tag: ["@auth", "@editor-v2", "@safari"] };
const H = 3600;
const DAY = 24 * H;

const section = (page: Page, id: "warnings" | "beta" | "costs" | "videos" | "users" | "revenue") => page.getByTestId(`admin-${id}`);
const rowOf = (rows: Locator, name: string) => rows.filter({ hasText: testEmail(name) });
const betaRow = (page: Page, name: string) => rowOf(page.getByTestId("admin-beta-row"), name);
const userRow = (page: Page, name: string) => rowOf(page.getByTestId("admin-user"), name);

/** Sign the owner in, the app in German (`lang`: or another language). */
async function asOwner(page: Page, lang = "de") {
  await signedIn(page, OWNER);
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [LANG_KEY, lang]);
}

async function openAdmin(page: Page, lang?: string) {
  await asOwner(page, lang);
  await page.goto("/app/admin");
  await expect(page.getByTestId("admin")).toBeVisible({ timeout: 30_000 });
}

/** Lena costs over half of her limit, Tom a little; Kim is approved and
 *  hasn't signed in, Jonas signed in and isn't approved. */
async function people(stub: Stub) {
  await stub.config({
    users: [
      { id: testAccount("lena"), email: testEmail("lena"), seen_ago_s: 60, created_ago_s: 10 * DAY },
      { id: testAccount("tom"), email: testEmail("tom"), seen_ago_s: 3 * DAY, created_ago_s: 9 * DAY },
      { id: testAccount("jonas"), email: testEmail("jonas"), seen_ago_s: 2 * DAY, created_ago_s: 2 * DAY },
    ],
    beta: [
      { email: testEmail("lena"), added_ago_s: 10 * DAY, activated_ago_s: 9 * DAY, user_id: testAccount("lena"), used_seconds: 212 * 60 },
      { email: testEmail("tom"), added_ago_s: 9 * DAY, activated_ago_s: 8 * DAY, user_id: testAccount("tom"), used_seconds: 90 },
      { email: testEmail("kim"), added_ago_s: DAY },
    ],
    spend: [
      { owner: testAccount("lena"), usd: 0.92, ago_s: 0 },
      { owner: testAccount("lena"), usd: 24.5, ago_s: 3 * DAY },
      { owner: testAccount("tom"), usd: 3.05, ago_s: 12 * DAY, stage: "render" },
      { owner: testAccount(OWNER.id), usd: 2.1, ago_s: 4 * DAY },
      { owner: null, usd: 1, ago_s: 5 * DAY, test: true },
    ],
    failures: [
      { owner: testAccount("lena"), code: "transcription_unavailable", ours: true, ago_s: 60 },
      { owner: testAccount("tom"), code: "transcription_unavailable", ours: true, ago_s: 90 },
      { owner: testAccount("tom"), code: "processing_interrupted", ours: true, ago_s: 100 },
      { owner: testAccount("tom"), code: "unreadable_video", ago_s: 120 },
    ],
  });
}

const isOverview = (url: URL | string) => String(url).startsWith(`${API}/admin/overview`);
const isUsers = (url: URL | string) => String(url).startsWith(`${API}/admin/users`);
const isFailures = (url: URL | string) => String(url).startsWith(`${API}/admin/jobs?view=failed`);

/** The answer of the server, changed. */
async function changed(page: Page, matches: (url: URL) => boolean, change: (body: Record<string, unknown>, nth: number) => void) {
  let nth = 0;
  await page.route(matches, async (route) => {
    const res = await route.fetch();
    const body = (await res.json()) as Record<string, unknown>;
    change(body, nth++);
    return route.fulfill({ response: res, body: JSON.stringify(body) });
  });
}
const failing = (page: Page, matches: (url: URL) => boolean) =>
  page.route(matches, (route) => route.fulfill({ status: 500, contentType: "application/json", headers: { "access-control-allow-origin": WEB }, body: "{}" }));

test.describe("the way in", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("the owner finds it at the top of Settings; it counts as Settings in the menu", PHONE, async ({ page, stub }, info) => {
    await people(stub);
    await asOwner(page);
    await page.goto("/app/settings");
    const settings = page.getByTestId("settings");
    await expect(settings).toBeVisible({ timeout: 30_000 });
    const row = settings.getByTestId("settings-admin");
    await expect(row).toContainText("Beta-Liste, Kosten, Videos · nur für dich");
    // The very first thing on the page.
    await expect(settings.locator("a, button, select").first()).toHaveAttribute("data-testid", "settings-admin");
    await row.click();
    await expect(page).toHaveURL(`${WEB}/app/admin`);
    await expect(page.getByTestId("admin")).toBeVisible({ timeout: 30_000 });
    await expect(page).toHaveTitle("Admin · CleoCuts");
    await expect(page.getByRole("heading", { level: 1, name: "Admin" })).toHaveCount(1);
    const menu = page.getByTestId(info.project.use.isMobile ? "tabbar" : "sidebar");
    await expect(menu.locator('a[href="/app/settings"]')).toHaveAttribute("aria-current", "page");
    // The sections, in the order of what needs the owner first.
    await expect(page.getByTestId("admin").getByRole("heading", { level: 2 })).toHaveText(["Warnungen", "Beta-Liste", "Kosten", "Videos", "Nutzer", "Umsatz"]);
    await expect(betaRow(page, "lena")).toBeVisible();
  });

  test("anyone else finds no row and no such page, and nothing of it is asked", PHONE, async ({ page, stub }) => {
    const email = testEmail();
    await stub.approve(email);
    await signedIn(page, { email });
    const asked: string[] = [];
    page.on("request", (r) => {
      if (r.url().startsWith(`${API}/admin/`)) asked.push(r.url());
    });
    await page.goto("/app/settings");
    // Once it is known who is there.
    await expect(page.getByTestId("settings-account-info")).toContainText(email, { timeout: 30_000 });
    await expect(page.getByTestId("settings-admin")).toHaveCount(0);
    await page.goto("/app/admin");
    await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("admin")).toHaveCount(0);
    expect(asked).toEqual([]);
  });

  test("the server can't tell yet who it is (Clerk doesn't answer it): the page says so, never 'not found'", TAG, async ({ page }) => {
    let known = false;
    await changed(page, (url) => url.href === `${API}/me`, (body) => {
      if (known) return;
      body.admin = false;
      body.access = { gate: "on", can_process: false, sources: [], owner: false, beta: null, identity_unknown: true };
    });
    await asOwner(page);
    await page.goto("/app/admin");
    const unknown = page.getByTestId("admin-unreachable");
    await expect(unknown).toContainText("Wer du bist, lässt sich gerade nicht prüfen", { timeout: 30_000 });
    // … and nobody is told that the account isn't in the beta.
    await page.goto("/app/new");
    await expect(page.locator('input[type="file"]').first()).toBeAttached({ timeout: 30_000 });
    await expect(page.getByTestId("start-no-access")).toHaveCount(0);
    await page.goto("/app/admin");
    await expect(unknown).toBeVisible({ timeout: 30_000 });
    known = true;
    await unknown.getByRole("button", { name: "Erneut versuchen" }).click();
    await expect(page.getByTestId("admin")).toBeVisible({ timeout: 30_000 });
  });

  test("while it isn't known who is there the page waits; when that fails it says so, never 'not found'", TAG, async ({ page }) => {
    let answers: "never" | "fails" | "yes" = "never";
    await page.route(`${API}/me`, async (route) => {
      while (answers === "never") await new Promise((r) => setTimeout(r, 50));
      return answers === "fails"
        ? route.fulfill({ status: 503, contentType: "application/json", headers: { "access-control-allow-origin": WEB }, body: "{}" })
        : route.continue();
    });
    await asOwner(page);
    await page.goto("/app/admin");
    await expect(page.getByTestId("admin-loading")).toBeVisible({ timeout: 30_000 });
    answers = "fails";
    const unreachable = page.getByTestId("admin-unreachable");
    await expect(unreachable).toContainText("Der Server ist nicht erreichbar", { timeout: 30_000 });
    await expect(page.getByText("Seite nicht gefunden")).toHaveCount(0);
    answers = "yes";
    await unreachable.getByRole("button", { name: "Erneut versuchen" }).click();
    await expect(page.getByTestId("admin")).toBeVisible({ timeout: 30_000 });
  });
});

test.describe("what stands there", () => {
  test.beforeEach(async ({ stub }) => {
    await stub.closedBeta();
    await people(stub);
  });

  test("warnings, the beta list, costs, videos and users, as the server has them", PHONE, async ({ page, stub }, info) => {
    await stub.seed("analyzing", { owner: testAccount("lena"), age_s: 185 });
    await stub.seed("queued", { owner: testAccount("tom") });
    await openAdmin(page);
    await expect(page.getByTestId("admin-as-of")).toHaveText(/^Stand \d\d:\d\d, lädt jede Minute neu$/);

    // The stub has no keys: both warnings are always there. Danger first.
    const warnings = page.getByTestId("admin-warning");
    await expect(warnings.first()).toHaveAttribute("data-code", "analyses_failing");
    await expect(warnings.filter({ hasText: "Analysen scheitern" })).toContainText("„Fehlgeschlagen in 24 h“");
    await expect(section(page, "warnings")).toContainText("Der Schlüssel für Groq geht nicht");
    await expect(warnings.filter({ hasText: "1 Konto über der Hälfte seines Kostenlimits" })).toContainText("Du musst nichts tun.");
    // Both switches on: nothing to say about the roll-out.
    await expect(page.getByTestId("admin-switches")).toHaveCount(0);

    await expect(section(page, "beta")).toContainText("3 E-Mails, 2 aktiv");
    await expect(page.getByTestId("admin-beta-row")).toHaveCount(3);
    // (The dot between two facts is the style sheet's.)
    await expect(betaRow(page, "kim")).toContainText(/Noch nicht angemeldet\s*eingetragen am \d+\. \S+/);
    await expect(betaRow(page, "lena")).toContainText(/Aktiv seit \d+\. \S+\s*bis \d+\. \S+ \d{4}/);

    const costs = section(page, "costs");
    await expect(page.getByTestId("admin-cost-figures").getByRole("definition")).toHaveText(["0,92 $", "28,52 $", "31,57 $"]);
    await expect(costs).toContainText("Davon du 2,10 $ · Kosten-Tests 1,00 $ (30 Tage)");
    await expect(costs).toContainText("Gezählt wird erst seit");
    await expect(page.getByTestId("admin-cost-stages").getByRole("listitem")).toHaveText([/^Analyse\s?28,52\s\$$/, /^Export\s?3,05\s\$$/]);
    await expect(page.getByTestId("admin-brake")).toContainText("0,92 $ von 100 $");
    await expect(page.getByTestId("admin-brake")).toContainText("Ab 100 $ nimmt CleoCuts keine neuen Uploads mehr an, ab 200 $ auch keine Exporte.");

    const jobs = page.getByTestId("admin-job");
    await expect(jobs).toHaveCount(2);
    await expect(rowOf(jobs, "lena")).toContainText(/Analyse · \d+\s%/);
    await expect(rowOf(jobs, "tom")).toContainText("Wartet auf Analyse");
    const failures = page.getByTestId("admin-failure");
    await expect(failures).toHaveCount(3);
    // What lies with us first.
    await expect(failures.nth(0)).toContainText("Spracherkennung fiel aus");
    await expect(failures.nth(0)).toContainText("Lag an uns");
    await expect(failures.nth(0)).toContainText("2-mal");
    await expect(failures.nth(1)).toContainText("Verarbeitung unterbrochen");
    await expect(failures.nth(2)).toContainText("Video nicht lesbar");
    await expect(failures.nth(2)).toContainText("Lag an der Datei");

    // The most expensive first; the owner is "you", with no limit.
    await expect(page.getByTestId("admin-user")).toHaveCount(4);
    await expect(page.getByTestId("admin-user").nth(0)).toContainText(testEmail("lena"));
    await expect(userRow(page, "lena")).toContainText("212 / 300");
    await expect(userRow(page, "lena")).toContainText("25,42 $");
    // The last 24 hours, what the cost warnings ask about.
    await expect(userRow(page, "lena")).toContainText(info.project.use.isMobile ? "0,92 $ in 24 h" : "0,92 $");
    await expect(userRow(page, "tom")).not.toContainText("in 24 h");
    if (info.project.use.isMobile) await expect(userRow(page, "lena")).toContainText("1 Projekt gespeichert");
    await expect(userRow(page, "lena").getByTestId("admin-limit-mark")).toContainText("Über der Hälfte des Kostenlimits");
    await expect(userRow(page, "tom").getByTestId("admin-limit-mark")).toHaveCount(0);
    const me = page.getByTestId("admin-user").filter({ hasText: "Inhaber" });
    await expect(me).toContainText("Du");
    await expect(me).not.toContainText(OWNER.email);
    await expect(me).toContainText("ohne Limit");
    // Rows on a phone, a table on a wide screen: one of the two.
    await expect(section(page, "users").getByRole("table")).toHaveCount(info.project.use.isMobile ? 0 : 1);

    await expect(section(page, "revenue")).toContainText("Stripe ist noch aus");
    expect(await horizontalOverflow(page)).toBe(0);
  });

  test("how near Modal's monthly limit is, and how to raise it", PHONE, async ({ page, stub }) => {
    await openAdmin(page);
    const month = page.getByTestId("admin-modal-month");
    await expect(month).toContainText("Dieser Monat bei Modal");
    await expect(month).toContainText("etwa 0,00 $ von 42,50 $");
    await expect(month).toContainText("Unsere eigene Schätzung");
    const warning = (code: string) => page.locator(`[data-testid="admin-warning"][data-code="${code}"]`);
    await expect(warning("modal_half")).toHaveCount(0);

    await stub.config({ spend: [{ owner: null, usd: 40, modal: 35.5, test: true }] });
    await page.reload();
    await expect(month).toContainText("etwa 35,50 $ von 42,50 $", { timeout: 30_000 });
    // The checks of GET /status hold for a minute: the server's answer for it.
    await changed(page, (url) => isOverview(url), (body) => {
      body.warnings = [{ code: "modal_high", level: "danger" }];
    });
    await page.reload();
    await expect(warning("modal_high")).toContainText("Das Monatslimit bei Modal ist fast verbraucht", { timeout: 30_000 });
    await expect(warning("modal_high")).toContainText("Seit dem 1. etwa 35,50 $ von 42,50 $, von uns geschätzt.");
    await expect(warning("modal_high")).toContainText("modal.com/settings/usage");
    await expect(warning("modal_high")).toContainText("CLEO_MODAL_LIMIT_USD");
    expect(await horizontalOverflow(page)).toBe(0);
  });

  test("in English for an app in another language than German", TAG, async ({ page }) => {
    await openAdmin(page, "fr");
    await expect(page.getByTestId("admin")).toHaveAttribute("lang", "en");
    await expect(page.getByTestId("admin").getByRole("heading", { level: 2 })).toHaveText(["Warnings", "Beta list", "Costs", "Videos", "Users", "Revenue"]);
    await expect(page.getByTestId("admin-cost-figures").getByRole("definition")).toHaveText(["$0.92", "$28.52", "$31.57"]);
    await expect(userRow(page, "lena")).toContainText(/\$25\.42\s?(of|\/)\s\$45/);
  });

  test("the costs as a chart and as a table: the same days", TAG, async ({ page }, info) => {
    await openAdmin(page);
    const chart = page.getByTestId("admin-cost-chart");
    const plot = chart.getByRole("img");
    await expect(plot).toHaveAccessibleName(/^Kosten pro Tag, .* bis heute\. Höchster Tag: 24,50\s\$ am .*\. Heute bisher: 0,92\s\$\.$/);
    // The day under the pointer (or the finger) says its own amount.
    await plot.scrollIntoViewIfNeeded();
    const box = (await plot.boundingBox())!;
    const today = { x: box.width - 2, y: box.height / 2 };
    await (info.project.use.isMobile ? plot.tap({ position: today }) : plot.hover({ position: today }));
    await expect(page.getByTestId("admin-cost-readout")).toHaveText(/^Heute\s?0,92\s\$$/);
    await chart.getByRole("button", { name: "Als Tabelle" }).click();
    const rows = chart.getByRole("table").getByRole("row");
    await expect(rows).toHaveCount(31);
    await expect(rows.nth(1)).toHaveText(/Heute\s*0,92\s\$/);
    await expect(rows.nth(4)).toContainText("24,50 $");
    await chart.getByRole("button", { name: "Als Diagramm" }).click();
    await expect(chart.getByRole("img")).toBeVisible();
  });

  test("all quiet when there is nothing to warn of; the switches are named while they aren't both on", TAG, async ({ page, stub }) => {
    let quiet = true;
    await changed(page, isOverview, (body) => {
      if (quiet) body.warnings = [];
    });
    await stub.config({ env: { CLEO_COST_GUARD: "shadow" } });
    await openAdmin(page);
    await expect(page.getByTestId("admin-quiet")).toContainText("Alles ruhig");
    await expect(page.getByTestId("admin-warning")).toHaveCount(0);
    await expect(page.getByTestId("admin-switches")).toHaveText("Anmeldung: Test · Zugang nur für Freigeschaltete: an · Kostenbremse: Probelauf");
    // The brake says it only counts along.
    await expect(page.getByTestId("admin-brake")).toContainText("Noch nicht im Einsatz");
    quiet = false;
    await refresh(page);
    await expect(page.getByTestId("admin-quiet")).toHaveCount(0);
    await expect(page.getByTestId("admin-warning").filter({ hasText: "über der Hälfte" })).toContainText("weil die Kostenbremse nicht an ist");
    // The gate in its trial run refuses nobody: removing one says so.
    await stub.config({ env: { CLEO_ACCESS_GATE: "shadow" } });
    await refresh(page);
    await expect(page.getByTestId("admin-switches")).toContainText("Zugang nur für Freigeschaltete: Probelauf");
    await betaRow(page, "lena").getByTestId("admin-beta-remove").click();
    await expect(page.getByTestId("admin-beta-question")).toContainText("Noch stoppt dadurch nichts, weil „Zugang nur für Freigeschaltete“ nicht an ist.");
  });

  // (Under 100 % too: a ceiling can stop it before its budget is used up.)
  test("an account the cost brake holds back: marked, and until when", TAG, async ({ page }) => {
    await changed(page, isUsers, (body) => {
      body.as_of = "2026-12-22T13:32:00Z";
      const [lena] = body.users as { budget: Record<string, unknown> }[];
      Object.assign(lena.budget, { month_pct: 57, limited_until: "2026-12-22T17:40:00Z" });
    });
    await openAdmin(page);
    await expect(userRow(page, "lena")).toContainText("gestoppt bis heute, 18:40");
    await expect(userRow(page, "lena").getByTestId("admin-limit-mark")).toContainText("Kostenlimit erreicht");
  });

  test("an address is text on the page and nothing else: no attribute, no URL, no storage, no console", PHONE, async ({ page, stub }) => {
    await stub.seed("analyzing", { owner: testAccount("lena") });
    const urls: string[] = [];
    const logged: string[] = [];
    page.on("request", (r) => urls.push(r.url()));
    page.on("console", (m) => logged.push(m.text()));
    await openAdmin(page);
    await expect(page.getByTestId("admin-job")).toHaveCount(1);
    // With a question open, an address on its way in, and one refused.
    await betaRow(page, "kim").getByTestId("admin-beta-remove").click();
    await expect(page.getByTestId("admin-beta-question")).toBeVisible();
    const field = page.getByLabel("E-Mail-Adresse freischalten");
    await field.fill(`${testEmail("neu")}, falsch@example`);
    await field.press("Enter");
    await expect(page.getByRole("alert").filter({ hasText: "falsch@example" })).toBeVisible();
    await field.fill(testEmail("neu"));
    await field.press("Enter");
    await expect(betaRow(page, "neu")).toBeVisible();
    await userRow(page, "jonas").getByTestId("admin-approve").click();
    await expect(betaRow(page, "jonas")).toBeVisible();
    await page.getByTestId("admin-user-search").fill(testEmail("lena"));
    await expect(page.getByTestId("admin-user")).toHaveCount(1);

    // (Every address of a test is at example.com; so is the field's example.)
    const address = /(@|%40)example/i;
    const attributes = await page.evaluate(() =>
      [...document.querySelectorAll("*")].flatMap((el) => [...el.attributes].map((a) => `${el.tagName.toLowerCase()} ${a.name}="${a.value}"`)),
    );
    expect(attributes.filter((a) => address.test(a) && !a.endsWith('placeholder="name@example.com"'))).toEqual([]);
    expect(urls.filter((u) => address.test(u))).toEqual([]);
    expect(logged.filter((l) => address.test(l))).toEqual([]);
    const kept = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, history.state, document.cookie, document.title]));
    for (const name of ["lena", "tom", "kim", "jonas", "neu"]) expect(kept).not.toContain(testEmail(name));
  });
});

/** The refresh button there is: in the phone's top bar or the page's head. */
async function refresh(page: Page) {
  const answered = page.waitForResponse((r) => isOverview(r.url()));
  await page.getByRole("button", { name: "Aktualisieren" }).filter({ visible: true }).click();
  await answered;
}

test.describe("the beta list", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());
  const field = (page: Page) => page.getByLabel("E-Mail-Adresse freischalten");
  const toast = (page: Page) => page.getByTestId("admin-toast");
  const alert = (page: Page) => page.getByTestId("admin-beta-add").getByRole("alert");

  test("one address, then several at once, one of them there already", PHONE, async ({ page, stub }) => {
    await openAdmin(page);
    await expect(section(page, "beta")).toContainText("Gerade steht niemand auf der Liste.");
    await field(page).fill(testEmail("lena"));
    await page.getByRole("button", { name: "Hinzufügen" }).click();
    await expect(toast(page)).toHaveText("1 Adresse freigeschaltet.");
    await expect(betaRow(page, "lena")).toContainText("Noch nicht angemeldet");
    // Ready for the next one.
    await expect(field(page)).toHaveValue("");
    await expect(field(page)).toBeFocused();
    await field(page).fill(`Tom Beispiel <${testEmail("tom")}>; ${testEmail("lena").toUpperCase()} ${testEmail("kim")}`);
    await field(page).press("Enter");
    await expect(toast(page)).toHaveText("2 Adressen freigeschaltet. 1 stand schon auf der Liste.");
    await expect(page.getByTestId("admin-beta-row")).toHaveCount(3);
    await expect(section(page, "beta")).toContainText("3 E-Mails, 0 aktiv");
    const { emails } = await stub.admin<{ emails: { email: string; status: string }[] }>("/admin/beta");
    expect(emails.map((e) => e.email).sort()).toEqual(["kim", "lena", "tom"].map((n) => testEmail(n).toLowerCase()).sort());
  });

  test("a list pasted from anywhere", TAG, async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await openAdmin(page);
    await field(page).focus();
    await page.evaluate((text) => navigator.clipboard.writeText(text), `${testEmail("a")}\n${testEmail("b")}\r\n${testEmail("c")}\n`);
    await page.keyboard.press("ControlOrMeta+V");
    await page.keyboard.press("Enter");
    await expect(toast(page)).toHaveText("3 Adressen freigeschaltet.");
    await expect(page.getByTestId("admin-beta-row")).toHaveCount(3);
  });

  test("what isn't an address is said at the field, and nothing is sent", PHONE, async ({ page }) => {
    const sent: Request[] = [];
    page.on("request", (r) => {
      if (r.method() === "POST" && r.url().startsWith(`${API}/admin/`)) sent.push(r);
    });
    await openAdmin(page);
    await page.getByRole("button", { name: "Hinzufügen" }).click();
    await expect(alert(page)).toHaveText("Trag eine E-Mail-Adresse ein.");
    await field(page).fill(`${testEmail("lena")}, tom.example.com`);
    // Gone with the first change.
    await expect(alert(page)).toHaveCount(0);
    await field(page).press("Enter");
    await expect(alert(page)).toHaveText("Das ist keine E-Mail-Adresse: tom.example.com");
    await expect(field(page)).toBeFocused();
    await expect(field(page)).toHaveAttribute("aria-invalid", "true");
    await expect(field(page)).toHaveAccessibleDescription(/^Das ist keine E-Mail-Adresse: tom\.example\.com Mehrere mit Leerzeichen oder Komma trennen/);
    // What was typed is still there to be corrected.
    await expect(field(page)).toHaveValue(/tom\.example\.com$/);
    expect(sent).toEqual([]);
  });

  test("one the server doesn't take stays in the field; when it can't be asked at all, everything does", TAG, async ({ page }) => {
    await openAdmin(page);
    let down = true;
    await page.route(`${API}/admin/beta`, async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      if (down) return route.abort("connectionfailed");
      const { emails } = route.request().postDataJSON() as { emails: string[] };
      const results = emails.map((_, index) => ({ index, result: index ? "invalid" : "added" }));
      return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": WEB }, body: JSON.stringify({ results }) });
    });
    const two = `${testEmail("a")}, ${testEmail("b")}`;
    await field(page).fill(two);
    await field(page).press("Enter");
    await expect(alert(page)).toHaveText("Das hat nicht geklappt. Prüfe dein Internet und versuch es noch mal.");
    await expect(field(page)).toHaveValue(/@example\.com, ?\S+@example\.com$/);
    down = false;
    await field(page).press("Enter");
    await expect(alert(page)).toHaveText(`Das ist keine E-Mail-Adresse: ${testEmail("b")}`);
    await expect(field(page)).toHaveValue(testEmail("b"));
    await expect(toast(page)).toHaveText("1 Adresse freigeschaltet.");
  });

  test("removing one asks first: Cancel and Escape keep it, Remove takes it off", PHONE, async ({ page, stub }) => {
    await people(stub);
    await openAdmin(page);
    const question = page.getByTestId("admin-beta-question");
    const cross = betaRow(page, "lena").getByRole("button", { name: `Entfernen: ${testEmail("lena")}` });
    await cross.click();
    await expect(question).toContainText(`${testEmail("lena")} entfernen? Neue Uploads und Exporte stoppen sofort, laufende Videos laufen zu Ende.`);
    await expect(question.getByRole("button", { name: "Abbrechen" })).toBeFocused();
    await question.getByRole("button", { name: "Abbrechen" }).click();
    await expect(question).toHaveCount(0);
    await expect(cross).toBeFocused();
    await cross.press("Enter");
    await expect(question).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(question).toHaveCount(0);
    await expect(betaRow(page, "lena")).toContainText("Aktiv seit");
    // Kim hasn't signed in: another thing to know.
    await betaRow(page, "kim").getByTestId("admin-beta-remove").click();
    await expect(question).toContainText("Wer sich damit anmeldet, hat dann keinen Zugang.");
    await question.getByRole("button", { name: "Abbrechen" }).click();

    await cross.click();
    await question.getByRole("button", { name: "Entfernen" }).click();
    await expect(toast(page)).toHaveText("Entfernt.");
    await expect(page.getByTestId("admin-beta-row")).toHaveCount(2);
    await expect(betaRow(page, "lena")).toHaveCount(0);
    await expect(section(page, "beta")).toContainText("2 E-Mails, 1 aktiv");
    await expect(section(page, "beta").getByRole("heading", { level: 2 })).toBeFocused();
    // Her account is still there, without access.
    await expect(userRow(page, "lena")).toContainText("Kein Zugang");
    const { emails } = await stub.admin<{ emails: { email: string; status: string }[] }>("/admin/beta");
    expect(emails.find((e) => e.email === testEmail("lena").toLowerCase())?.status).toBe("removed");

    // She stands with the former ones, and one tap brings her back.
    await page.getByTestId("admin-beta-former").click();
    await expect(betaRow(page, "lena")).toContainText("Entfernt am");
    await betaRow(page, "lena").getByRole("button", { name: `Freischalten ${testEmail("lena")}` }).click();
    await expect(toast(page)).toHaveText("1 Adresse freigeschaltet.");
    // (Her months start anew, the next time she opens CleoCuts.)
    await expect(betaRow(page, "lena")).toContainText("Noch nicht angemeldet");
    await expect(section(page, "beta")).toContainText("3 E-Mails, 1 aktiv");
  });

  test("an entry can be deleted for good once its address is off the list: asked first, then gone from the server", PHONE, async ({ page, stub }) => {
    await stub.config({
      beta: [
        { email: testEmail("lena"), added_ago_s: 9 * DAY, activated_ago_s: 8 * DAY, removed: true },
        { email: testEmail("max"), added_ago_s: 380 * DAY, activated_ago_s: 370 * DAY },
        { email: testEmail("tom"), added_ago_s: DAY },
      ],
    });
    await openAdmin(page);
    // Not on an address that is on the list: that one is taken off first.
    await expect(page.getByTestId("admin-beta-row")).toHaveCount(1);
    await expect(page.getByTestId("admin-beta-forget")).toHaveCount(0);
    await page.getByTestId("admin-beta-former").click();
    await expect(betaRow(page, "lena")).toContainText("Entfernt am");
    await expect(betaRow(page, "max")).toContainText("Abgelaufen am");
    const forget = betaRow(page, "lena").getByRole("button", { name: `Löschen ${testEmail("lena")}` });
    if (page.viewportSize()!.width < 960) expect((await forget.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await forget.click();
    const question = page.getByTestId("admin-beta-question");
    await expect(question).toContainText(`${testEmail("lena")} ganz löschen? Das löscht nur den Eintrag in dieser Liste, nicht das Konto der Person.`);
    await expect(question.getByRole("button", { name: "Abbrechen" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(question).toHaveCount(0);
    await expect(forget).toBeFocused();
    await forget.press("Enter");
    await question.getByRole("button", { name: "Löschen" }).click();
    await expect(toast(page)).toHaveText("Gelöscht.");
    await expect(betaRow(page, "lena")).toHaveCount(0);
    await expect(betaRow(page, "max")).toBeVisible();
    await expect(section(page, "beta").getByRole("heading", { level: 2 })).toBeFocused();
    await expect(page.getByTestId("admin-beta-former")).toContainText("(1)");
    const { emails } = await stub.admin<{ emails: { email: string }[] }>("/admin/beta");
    expect(emails.map((e) => e.email).sort()).toEqual(["max", "tom"].map((n) => testEmail(n).toLowerCase()).sort());
    expect(await horizontalOverflow(page)).toBe(0);
  });

  test("a removal that fails says so and keeps the question", TAG, async ({ page, stub }) => {
    await stub.approve(testEmail("lena"));
    await openAdmin(page);
    await failing(page, (url) => url.href === `${API}/admin/beta/remove`);
    await betaRow(page, "lena").getByTestId("admin-beta-remove").click();
    const question = page.getByTestId("admin-beta-question");
    await question.getByRole("button", { name: "Entfernen" }).click();
    await expect(question.getByRole("alert")).toHaveText("Das hat nicht geklappt. Prüfe dein Internet und versuch es noch mal.");
    await question.getByRole("button", { name: "Abbrechen" }).click();
    await expect(betaRow(page, "lena")).toBeVisible();
  });

  test("a long list shows its newest first, and all of it on a tap", TAG, async ({ page, stub }) => {
    const names = Array.from({ length: 7 }, (_, i) => `n${i}`);
    await stub.config({ beta: names.map((n, i) => ({ email: testEmail(n), added_ago_s: (i + 1) * H })) });
    await openAdmin(page);
    const rows = page.getByTestId("admin-beta-row");
    await expect(rows).toHaveCount(4);
    await expect(rows.first()).toContainText(testEmail("n0"));
    await section(page, "beta").getByRole("button", { name: "Alle 7 anzeigen" }).click();
    await expect(rows).toHaveCount(7);
    await section(page, "beta").getByRole("button", { name: "Weniger anzeigen" }).click();
    await expect(rows).toHaveCount(4);
  });
});

test.describe("the users", () => {
  test.beforeEach(async ({ stub }) => {
    await stub.closedBeta();
    await people(stub);
  });

  test("one tap approves an account without access, and that lets it in", PHONE, async ({ page, stub }) => {
    const jonas = { id: testAccount("jonas"), email: testEmail("jonas") };
    const canProcess = async () => {
      const r = await stub.api.get("/me", { headers: { "X-Test-User": testUserHeader(jonas) } });
      return ((await r.json()) as { access: { can_process: boolean } }).access.can_process;
    };
    expect(await canProcess()).toBe(false);
    await openAdmin(page);
    const row = userRow(page, "jonas");
    await expect(row).toContainText("Kein Zugang");
    const approve = row.getByRole("button", { name: `Freischalten ${testEmail("jonas")}` });
    // Big enough for a finger.
    expect((await approve.boundingBox())!.height).toBeGreaterThanOrEqual(page.viewportSize()!.width < 960 ? 44 : 32);
    await approve.click();
    await expect(page.getByTestId("admin-toast")).toHaveText("1 Adresse freigeschaltet.");
    await expect(row).toContainText("Freigeschaltet");
    await expect(row).toContainText("gilt beim nächsten Öffnen von CleoCuts");
    await expect(approve).toHaveCount(0);
    await expect(row).toBeFocused();
    await expect(betaRow(page, "jonas")).toContainText("Noch nicht angemeldet");
    // He opens CleoCuts again.
    expect(await canProcess()).toBe(true);
    await refresh(page);
    await expect(row).toContainText("Beta");
    await expect(row).toContainText("0 / 300");
    await expect(betaRow(page, "jonas")).toContainText("Aktiv seit");
    // Taken off the list again, the account is as before: without access,
    // and the button is back.
    await betaRow(page, "jonas").getByTestId("admin-beta-remove").click();
    await page.getByTestId("admin-beta-question").getByRole("button", { name: "Entfernen" }).click();
    await expect(row).toContainText("Kein Zugang");
    await expect(approve).toBeVisible();
    expect(await canProcess()).toBe(false);
  });

  test("one that didn't work says so at the account", TAG, async ({ page }) => {
    await openAdmin(page);
    await failing(page, (url) => url.href === `${API}/admin/beta`);
    const row = userRow(page, "jonas");
    await row.getByTestId("admin-approve").click();
    await expect(row.getByRole("alert")).toHaveText("Das hat nicht geklappt. Prüfe dein Internet und versuch es noch mal.");
    await expect(row.getByTestId("admin-approve")).toBeVisible();
  });

  test("an account is deleted while nothing is sold, too; the owner's own can't be", PHONE, async ({ page, stub }) => {
    const video = await stub.seed("done", { owner: testAccount("lena"), filename: "Urlaub.mp4" });
    await openAdmin(page);
    const lena = userRow(page, "lena");
    const dots = lena.getByRole("button", { name: `Mehr zu ${testEmail("lena")}` });
    await expect(page.getByTestId("admin-user-more")).toHaveCount(3); // (four accounts, one is the owner's)
    await dots.click();
    // Nothing of what a plan can have.
    await expect(page.getByTestId("admin-user-menu").getByRole("button")).toHaveText(["Konto löschen"]);
    await page.getByTestId("admin-user-menu").getByRole("button").click();
    const asked = page.getByTestId("admin-delete-question");
    await expect(asked).toHaveText(
      `${testEmail("lena")} ganz löschen?Alle Projekte und Videos sind weg.` +
        "Damit ist auch die Anmeldung weg, und die Adresse steht nicht mehr auf der Beta-Liste, außer ein anderes Konto nutzt sie auch.AbbrechenKonto löschen",
    );
    await expect(asked.getByRole("button", { name: "Abbrechen" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(asked).toHaveCount(0);
    await expect(dots).toBeFocused();
    expect(await stub.job(video.id)).not.toBeNull();

    await dots.click();
    await page.getByTestId("admin-user-menu").getByRole("button").click();
    await asked.getByRole("button", { name: "Konto löschen" }).click();
    await expect(page.getByTestId("admin-toast")).toHaveText("Konto gelöscht.");
    await expect(lena).toHaveCount(0);
    await expect(betaRow(page, "lena")).toHaveCount(0);
    expect(await stub.job(video.id)).toBeNull();
  });

  test("a deletion that waits for Clerk goes on by itself: until then the account says so, and nothing can be done about it", PHONE, async ({
    page,
    stub,
  }) => {
    const id = `user_${testAccount("mia")}`; // (Clerk is asked for an id like its own only.)
    await stub.config({ users: [{ id, email: testEmail("mia") }], selling: { clerk: { down: true } } });
    await openAdmin(page);
    const mia = userRow(page, "mia");
    const asked = page.getByTestId("admin-delete-question");
    await mia.getByTestId("admin-user-more").click();
    await page.getByTestId("admin-user-menu").getByRole("button", { name: "Konto löschen" }).click();
    await asked.getByRole("button", { name: "Konto löschen" }).click();
    await expect(asked.getByRole("alert")).toHaveText("Clerk antwortet gerade nicht. Es ist noch nichts gelöscht. Versuch es später noch einmal.");

    await stub.config({ selling: { clerk: { down: false, keeps: true } } });
    await asked.getByRole("button", { name: "Konto löschen" }).click();
    await expect(page.getByTestId("admin-toast")).toHaveText("Das Konto wird gelöscht. Der Rest geht von selbst.");
    await expect(mia).toContainText("Wird gelöscht");
    await expect(mia.getByRole("button")).toHaveCount(0);

    await stub.config({ selling: { clerk: { keeps: false } } });
    await stub.loop(3600);
    await page.getByRole("button", { name: "Aktualisieren" }).filter({ visible: true }).click();
    await expect(mia).toHaveCount(0);
  });

  test("by access: the buttons count and filter", TAG, async ({ page }) => {
    await openAdmin(page);
    const filter = (name: RegExp) => page.getByRole("group", { name: "Welche Nutzer" }).getByRole("button", { name });
    await expect(filter(/^Alle ?4$/)).toHaveAttribute("aria-pressed", "true");
    // Nobody has a plan: no button for one.
    await expect(page.getByTestId("admin-filter-plan")).toHaveCount(0);
    await filter(/^Kein Zugang ?1$/).click();
    await expect(page.getByTestId("admin-user")).toHaveCount(1);
    await expect(userRow(page, "jonas")).toBeVisible();
    await expect(filter(/^Kein Zugang/)).toHaveAttribute("aria-pressed", "true");
    await filter(/^Beta ?2$/).click();
    await expect(page.getByTestId("admin-user")).toHaveCount(2);
    await expect(filter(/^Alle ?4$/)).toHaveAttribute("aria-pressed", "false");
  });

  test("one is looked for by a part of the address: the list follows, and is back when the field is empty", PHONE, async ({ page }, info) => {
    await openAdmin(page);
    const users = section(page, "users");
    const field = users.getByRole("searchbox", { name: "Nutzer suchen" });
    const clear = users.getByRole("button", { name: "Suche leeren" });
    await expect(users).toContainText("4 Konten");
    await expect(field).toHaveAttribute("placeholder", "E-Mail suchen"); // (Nothing is sold: no names, no orders.)
    await expect(clear).toBeHidden();
    // Whoever is meant may be under another filter.
    await users.getByTestId("admin-filter-beta").click();
    await expect(page.getByTestId("admin-user")).toHaveCount(2);
    await field.pressSequentially("JONAS");
    await expect(page.getByTestId("admin-user")).toHaveCount(1);
    await expect(userRow(page, "jonas")).toBeVisible();
    await expect(users.getByRole("button", { name: /^Alle ?1$/ })).toHaveAttribute("aria-pressed", "true");
    await expect(users.getByRole("status")).toHaveText("1 Konto");
    await expect(field).toBeFocused();
    if (info.project.use.isMobile) for (const el of [field, clear]) expect((await el.boundingBox())!.height).toBeGreaterThanOrEqual(44);

    // Pasted out of a contacts app, with signs nobody sees.
    await field.fill(`\u202a${testEmail("tom")}\u202c`);
    await expect(userRow(page, "tom")).toBeVisible();
    await expect(page.getByTestId("admin-user")).toHaveCount(1);
    await field.fill("niemand");
    await expect(users).toContainText("Dazu passt kein Konto.");
    await expect(users.getByRole("status")).toHaveText("0 Konten");
    await clear.click();
    await expect(field).toBeFocused();
    await expect(field).toHaveValue("");
    await expect(page.getByTestId("admin-user")).toHaveCount(4);
    // Escape empties it, too; Enter doesn't wait.
    await field.fill("lena");
    await field.press("Enter");
    await expect(page.getByTestId("admin-user")).toHaveCount(1);
    await field.press("Escape");
    await expect(page.getByTestId("admin-user")).toHaveCount(4);
    expect(await horizontalOverflow(page)).toBe(0);
  });

  test("a search that gets no answer says so, and the same words are asked again", TAG, async ({ page }) => {
    await openAdmin(page);
    const search = (url: URL) => url.pathname === "/admin/users/search";
    await failing(page, search);
    const users = section(page, "users");
    await users.getByRole("searchbox").fill("lena");
    await expect(users.getByTestId("admin-failed")).toBeVisible();
    await expect(page.getByTestId("admin-user")).toHaveCount(0);
    await page.unroute(search);
    await users.getByRole("button", { name: "Erneut versuchen" }).click();
    await expect(page.getByTestId("admin-user")).toHaveCount(1);
    await expect(users.getByRole("searchbox")).toHaveValue("lena");
  });

  test("many of them: the first eight, then all; a table on wide screens, rows on narrow ones", TAG, async ({ page, stub }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await stub.config({ users: Array.from({ length: 20 }, (_, i) => ({ id: testAccount(`u${i}`), email: testEmail(`u${i}`) })) });
    await openAdmin(page);
    const users = section(page, "users");
    await expect(page.getByTestId("admin-user")).toHaveCount(8);
    await expect(users.getByRole("table")).toHaveCount(1);
    await expect(users.getByRole("columnheader")).toHaveText(["Konto", "Zugang", "Minuten", "Heute", "7 Tage", "30 Tage", "Gespeichert", "Zuletzt aktiv", "Aktion"]);
    await users.getByRole("button", { name: "Alle 24 anzeigen" }).click();
    await expect(page.getByTestId("admin-user")).toHaveCount(24);
    for (const width of [1100, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 800 });
      await expect(users.getByRole("table"), `${width}`).toHaveCount(0);
      await expect(page.getByTestId("admin-user"), `${width}`).toHaveCount(24);
      expect(await horizontalOverflow(page), `${width}`).toBe(0);
    }
  });
});

test.describe("when a part doesn't load", () => {
  test.beforeEach(async ({ stub }) => {
    await stub.closedBeta();
    await people(stub);
  });

  test("it says so and tries again by itself; the rest is there", PHONE, async ({ page }) => {
    await failing(page, isFailures);
    await openAdmin(page);
    const videos = section(page, "videos");
    const failed = videos.getByTestId("admin-failed");
    await expect(failed).toContainText("Das ließ sich nicht laden.", { timeout: 30_000 });
    await expect(videos).toContainText("Gerade läuft nichts.");
    await expect(page.getByTestId("admin-failed")).toHaveCount(1);
    await expect(betaRow(page, "lena")).toBeVisible();
    await expect(userRow(page, "lena")).toBeVisible();
    await page.unrouteAll({ behavior: "wait" });
    await failed.getByRole("button", { name: "Erneut versuchen" }).click();
    await expect(page.getByTestId("admin-failure")).toHaveCount(3);
    await expect(failed).toHaveCount(0);
    // The button is gone: the focus is where it was, on the section.
    await expect(videos.getByRole("heading", { level: 2 })).toBeFocused();
  });

  test("what was there stays, with the time it is from", TAG, async ({ page }) => {
    let down = false;
    await changed(page, isUsers, (body) => {
      body.as_of = "2026-12-22T13:32:00Z";
    });
    await page.route(isUsers, (route) => (down ? route.abort("connectionfailed") : route.fallback()));
    await openAdmin(page);
    await expect(userRow(page, "lena")).toBeVisible();
    down = true;
    await refresh(page);
    const stale = section(page, "users").getByTestId("admin-stale");
    await expect(stale).toContainText("Stand 14:32. Neu laden hat nicht geklappt.");
    await expect(userRow(page, "lena")).toBeVisible();
    await expect(page.getByTestId("admin-stale")).toHaveCount(1);
    await expect(page.getByTestId("admin-said")).toHaveText("Ein Teil ließ sich nicht laden.");
    down = false;
    await stale.getByRole("button", { name: "Erneut versuchen" }).click();
    await expect(stale).toHaveCount(0);
  });

  test("a block missing from the overview keeps its last numbers, and the page says what is missing", TAG, async ({ page }) => {
    await changed(page, isOverview, (body, nth) => {
      body.as_of = `2026-12-22T13:3${2 + nth}:00Z`;
      if (nth === 1) Object.assign(body, { costs: null, unavailable: ["costs"] });
    });
    await openAdmin(page);
    await expect(page.getByTestId("admin-as-of")).toHaveText("Stand 14:32, lädt jede Minute neu");
    await refresh(page);
    await expect(page.getByTestId("admin-as-of")).toHaveText("Stand 14:33, lädt jede Minute neu");
    await expect(page.getByTestId("admin-said")).toHaveText("Aktualisiert, Stand 14:33.");
    await expect(section(page, "costs").getByTestId("admin-stale")).toContainText("Stand 14:32.");
    await expect(page.getByTestId("admin-cost-figures")).toContainText("28,52 $");
    await expect(page.getByTestId("admin-warning").last()).toContainText("Gerade fehlt: Kosten.");
    await refresh(page);
    await expect(page.getByTestId("admin-stale")).toHaveCount(0);
    await expect(page.getByTestId("admin-warning").filter({ hasText: "Gerade fehlt" })).toHaveCount(0);
  });

  test("everything is asked again every minute, and once per tap", TAG, async ({ page }) => {
    const asked: string[] = [];
    page.on("request", (r) => {
      if (r.url().startsWith(`${API}/admin/`)) asked.push(new URL(r.url()).pathname + (r.url().includes("view=") ? new URL(r.url()).search : ""));
    });
    await page.clock.install();
    await openAdmin(page);
    await expect(userRow(page, "lena")).toBeVisible();
    await expect(page.getByTestId("admin-failure")).toHaveCount(3);
    const all = ["/admin/beta", "/admin/jobs?view=failed&limit=1", "/admin/jobs?view=running", "/admin/overview", "/admin/users"];
    expect(asked.splice(0).sort()).toEqual(all);
    await page.clock.runFor(50_000);
    expect(asked).toEqual([]);
    await page.clock.runFor(10_000);
    await expect.poll(() => [...asked].sort()).toEqual(all);
  });
});

test.describe("on a phone", () => {
  test.beforeEach(async ({ stub }) => {
    await stub.closedBeta();
    await people(stub);
  });

  test("the row of jumps leads to every section, under the bars and with the focus", PHONE, async ({ page }, info) => {
    await openAdmin(page);
    await expect(userRow(page, "lena")).toBeVisible();
    const jumps = page.getByRole("navigation", { name: "Bereiche" });
    if (!info.project.use.isMobile) return void (await expect(jumps).toBeHidden());
    await expect(jumps.getByRole("link")).toHaveText([/^Warnungen ?\d+$/, /^Beta-Liste ?3$/, "Kosten", /^Videos ?0$/, /^Nutzer ?4$/, "Umsatz"]);
    for (const [name, id] of [["Videos", "videos"], ["Umsatz", "revenue"], ["Beta-Liste", "beta"], ["Kosten", "costs"]] as const) {
      await jumps.getByRole("link", { name }).click();
      const heading = section(page, id).getByRole("heading", { level: 2 });
      await expect(heading).toBeFocused();
      await expect(heading).toBeInViewport();
      // Below the bar and the row, both still there.
      await expect
        .poll(async () => {
          const [top, row] = [(await heading.boundingBox())!.y, (await jumps.boundingBox())!];
          return row.y >= 0 && top >= row.y + row.height;
        }, id)
        .toBe(true);
    }
    await expect(page).toHaveURL(`${WEB}/app/admin`);
    expect(await horizontalOverflow(page)).toBe(0);
    for (const link of await jumps.getByRole("link").all()) expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    for (const cross of await page.getByTestId("admin-beta-remove").all()) expect((await cross.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await page.setViewportSize({ width: 320, height: 640 });
    expect(await horizontalOverflow(page)).toBe(0);
  });
});

test("without accounts there is no owner: no such page, no row in Settings", { tag: "@editor-v2" }, async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (r) => {
    if (/\/(admin|me)\b/.test(new URL(r.url()).pathname) && r.url().startsWith(API)) asked.push(r.url());
  });
  const answer = await page.goto("/app/admin");
  expect(answer?.status()).toBe(404);
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
  await page.goto("/app/settings");
  await expect(page.getByTestId("settings")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("settings-admin")).toHaveCount(0);
  expect(asked).toEqual([]);
});
