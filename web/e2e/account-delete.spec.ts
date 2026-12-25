/**
 * "Konto löschen" (Einstellungen, Deine Daten; features/settings/
 * DeleteAccount), judged by the real server of the stub: what the dialog says
 * with and without a plan, that one request goes out however often one taps
 * and nothing closes it meanwhile, what it says when something doesn't work,
 * and what is after: the server and this browser have forgotten the account,
 * and one page says so, in every tab and on the other device, instead of the
 * sign-in page. That a deletion once begun ends by itself is the server's
 * tests' (backend/tests/test_account_deletion.py).
 */
import type { Locator, Page, Route } from "@playwright/test";
import { TEST_USER_KEY } from "../src/components/auth/testUser";
import { ACCOUNT_DELETED_EVENT } from "../src/lib/api";
import { contractDay } from "../src/lib/selling/format";
import { horizontalOverflow, jobCard, LANGS } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, OWNER, signedIn, signedInCustomer, test, testAccount, testEmail, type Stub, type TestUser } from "./support/fixtures";
import { contractOf, endsAt, meOf, signIn, speak, tappable, visit } from "./support/selling";

/** The closed beta, and plans for sale; what a phone depends on also on an
 *  iPhone's WebKit. */
const BETA = { tag: ["@auth", "@editor-v2", "@safari"] };
const SALE = { tag: ["@selling", "@safari"] };

const row = (page: Page) => page.getByTestId("settings-delete-account");
const dialog = (page: Page) => page.getByTestId("dialog-delete-account");
const plan = (page: Page) => page.getByTestId("delete-account-plan");
const body = (page: Page) => page.getByTestId("delete-account-body");
const error = (page: Page) => page.getByTestId("delete-account-error");
const yes = (page: Page) => page.getByTestId("delete-account-confirm");
const no = (page: Page) => dialog(page).getByRole("button").first(); // "Abbrechen"

/** High enough for a finger, where one is used. */
const thumb = async (page: Page, ...controls: Locator[]) => {
  if (await page.evaluate(() => matchMedia("(pointer: coarse)").matches)) await tappable(...controls);
};

/** Einstellungen, with the row ready. */
async function settings(page: Page) {
  await visit(page, "/app/settings");
  await expect(row(page)).toBeEnabled({ timeout: 30_000 });
}

/** The page that says that the account is deleted. */
async function told(page: Page, { withPlan = false } = {}) {
  await expect(page).toHaveURL(`${WEB}/deleted${withPlan ? "?plan=1" : ""}`, { timeout: 30_000 });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Dein Konto ist gelöscht");
  const main = page.getByRole("main");
  await expect(main).toContainText("Deine Projekte und Videos auch. Sind es viele, dauert das noch ein paar Minuten. Es geht von selbst.");
  const ended = main.getByText("Dein Tarif ist beendet, es wird nichts mehr abgebucht. Dazu bekommst du eine E-Mail.");
  await expect(ended).toHaveCount(withPlan ? 1 : 0);
}

/** What the page asks the server for (POST /me/delete), each time. */
function asked(page: Page): unknown[] {
  const out: unknown[] = [];
  page.on("request", (r) => {
    if (r.url() === `${API}/me/delete` && r.method() === "POST") out.push(r.postDataJSON());
  });
  return out;
}

/** The server doesn't know the account any more, whatever token it has. */
async function gone(stub: Stub, user: Pick<TestUser, "header">) {
  const r = await stub.api.get("/me", { headers: { "X-Test-User": user.header } });
  expect(r.status()).toBe(401);
  expect(await r.json()).toMatchObject({ code: "account_deleted" });
}

test.describe("in the closed beta", BETA, () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  /** An approved account, in German. */
  async function approved(page: Page, stub: Stub): Promise<TestUser & { email: string }> {
    const user = await signedIn(page, { email: testEmail() });
    await stub.config({ beta: [{ email: user.email!, user_id: user.id, activated_ago_s: 19 * 86_400 }] });
    await speak(page, "de");
    return { ...user, email: user.email! };
  }

  test("asked first, one request, nothing closes it meanwhile; then one page says so, and neither the server nor this browser knows the account", async ({
    page,
    stub,
  }) => {
    const user = await approved(page, stub);
    const projects = [
      await stub.seed("done", { owner: user.id, filename: "Urlaub.mp4" }),
      await stub.seed("analyzing", { owner: user.id, filename: "Kaffee.mp4" }), // Cleo works on it
    ];
    await visit(page, "/app");
    await expect(jobCard(page, "Urlaub")).toBeVisible({ timeout: 30_000 });
    await settings(page);
    const requests = asked(page);

    // The last row of "Deine Daten", under the one for the projects alone.
    await expect(page.getByTestId("settings-data").getByRole("button")).toHaveText([/^Alle meine Projekte löschen/, "Konto löschen"]);
    await thumb(page, row(page));
    await row(page).click();
    await expect(dialog(page).getByRole("heading")).toHaveText("Konto löschen?");
    await expect(body(page)).toHaveText(
      "Dein Konto, alle Projekte und Videos sind dann weg. Das lässt sich nicht rückgängig machen. " +
        "Danach kommst du nur wieder rein, wenn wir deine Adresse neu freischalten.",
    );
    await expect(plan(page)).toHaveCount(0);
    await expect(yes(page)).toHaveText("Konto löschen");
    await expect(no(page)).toHaveText("Abbrechen");
    await expect(no(page)).toBeFocused();
    await thumb(page, no(page), yes(page));

    // Escape, the backdrop and "Abbrechen" delete nothing.
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await expect(row(page)).toBeFocused();
    await row(page).click();
    await expect(dialog(page)).toBeVisible();
    await page.waitForTimeout(500); // (sooner it is the second tap of a double tap: double-tap.spec)
    await dialog(page).click({ position: { x: 5, y: 5 } });
    await expect(dialog(page)).toHaveCount(0);
    await row(page).click();
    await no(page).click();
    await expect(dialog(page)).toHaveCount(0);
    expect(requests).toEqual([]);

    // Tapped twice within a moment, and the answer takes its time.
    let answer!: () => void;
    const held = new Promise<void>((go) => (answer = go));
    await page.route(`${API}/me/delete`, async (route) => {
      await held;
      await route.fallback();
    });
    await row(page).click();
    await yes(page).evaluate((button: HTMLButtonElement) => {
      button.click();
      button.click();
    });
    await expect(page.getByTestId("delete-account-progress")).toHaveText("Dein Konto wird gelöscht …");
    await expect(page.getByTestId("delete-account-progress")).toBeFocused();
    await expect(no(page)).toBeDisabled();
    await expect(yes(page)).toBeDisabled();
    await page.keyboard.press("Escape");
    await dialog(page).click({ position: { x: 5, y: 5 } });
    await expect(dialog(page)).toBeVisible();
    answer();

    await told(page);
    expect(requests).toEqual([{ confirm: true, end_plan: false, lang: "de" }]);
    await gone(stub, user);
    for (const { id } of projects) await expect.poll(() => stub.job(id)).toBeNull();
    // This browser: nothing of the account, neither who nor what; the
    // language is the browser's.
    const kept = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
    for (const trace of [user.id, user.email, "Urlaub", "Kaffee", ...projects.map((p) => p.id)]) expect(kept).not.toContain(trace);
    expect(kept).toContain('"cleocuts.lang":"de"');

    // Said once: from here on it is a browser like any other.
    await page.getByRole("link", { name: "Zur Startseite" }).click();
    await expect(page).toHaveURL(new RegExp(`^${WEB}/(de)?$`));
    await visit(page, "/app/settings");
    await expect(page.getByTestId("mock-sign-in")).toBeVisible({ timeout: 30_000 });
    // The same address signs in again (a new account at Clerk): out of the beta, as the dialog said.
    await signedIn(page, { id: "again", email: user.email });
    await visit(page, "/app/new");
    await expect(page.getByTestId("start-no-access")).toContainText("Dieses Konto ist nicht in der Beta", { timeout: 30_000 });
  });

  test("what doesn't work is said with what to do then, and the same button goes on with it", async ({ page, stub }) => {
    // (Clerk is asked for an id like its own only.)
    const user = { id: `user_${testAccount()}`, email: testEmail() };
    await visit(page, "/robots.txt");
    await signIn(page, user);
    await speak(page, "de");
    const video = await stub.seed("done", { owner: user.id, filename: "Urlaub.mp4" });
    await stub.config({ selling: { clerk: { down: true } } });
    await settings(page);
    await row(page).click();
    await yes(page).click();
    await expect(error(page)).toHaveText("Das geht gerade nicht. Nichts wurde gelöscht. Versuch es in ein paar Minuten noch einmal.");
    await expect(error(page)).toBeFocused();
    await expect(page.getByTestId("delete-account-progress")).toHaveCount(0);
    expect(await stub.job(video.id)).not.toBeNull();

    // It refuses for a reason nobody here can do anything about.
    await page.route(`${API}/me/delete`, (route) =>
      route.fulfill({
        status: 409,
        contentType: "application/json",
        headers: { "access-control-allow-origin": WEB },
        body: JSON.stringify({ code: "not_deletable", detail: "", params: { reason: "owner" } }),
      }),
    );
    await yes(page).click();
    await expect(error(page)).toHaveText(/^Das hat nicht geklappt\. Versuch es noch einmal\. Klappt es wieder nicht, schreib uns: \S+@\S+$/);
    await expect(error(page).getByRole("link")).toHaveAttribute("href", /^mailto:/);
    await page.unrouteAll({ behavior: "wait" });

    // The server has done it, and its answer is lost on the way. Asked again,
    // it says that the account is gone, and so does the page.
    await stub.config({ selling: { clerk: { down: false } } });
    await page.route(`${API}/me/delete`, async (route) => {
      await route.fetch();
      await route.abort();
    });
    await yes(page).click();
    await expect(error(page)).toHaveText(
      /^CleoCuts antwortet nicht\. Prüf deine Internetverbindung und versuch es noch einmal\. Klappt es wieder nicht, schreib uns: \S+@\S+$/,
    );
    await page.unrouteAll({ behavior: "wait" });
    await yes(page).click();
    await told(page);
    expect(await stub.job(video.id)).toBeNull();
  });

  test("another tab and another device say it, too: nobody is asked to sign in without a word", async ({ page, stub, browser }, info) => {
    const user = await approved(page, stub);
    const project = await stub.seed("done", { owner: user.id, filename: "Urlaub.mp4" });
    const tab = await page.context().newPage();
    await tab.goto("/app/new");
    await expect(tab.getByTestId("start-minutes")).toBeVisible({ timeout: 30_000 });
    const elsewhere = await browser.newContext(info.project.use);
    const device = await elsewhere.newPage();
    await signedIn(device, { id: user.id, email: user.email });
    await speak(device, "de");
    await visit(device, "/app/settings");
    await expect(row(device)).toBeEnabled({ timeout: 30_000 });

    await settings(page);
    await row(page).click();
    await yes(page).click();
    await told(page);
    await told(tab);
    expect(await stub.job(project.id)).toBeNull();

    // The other device hears of it with the next thing it asks for.
    await device.locator('a[href="/app"]').filter({ visible: true }).first().click();
    await told(device);
    expect(await device.evaluate((key) => localStorage.getItem(key), TEST_USER_KEY)).toBeNull();
    // There, too, it is said once.
    await visit(device, "/app");
    await expect(device.getByTestId("mock-sign-in")).toBeVisible({ timeout: 30_000 });
    await elsewhere.close();
  });

  test("whoever still has an account isn't told that it is deleted: that page leads into the app", async ({ page, stub }) => {
    await approved(page, stub);
    const said: string[] = [];
    page.on("console", (m) => said.push(m.text()));
    await page.addInitScript(() => {
      new MutationObserver(() => {
        if (document.body?.innerText.includes("ist gelöscht")) console.log("it was said");
      }).observe(document, { childList: true, subtree: true });
    });
    for (const path of ["/deleted", "/deleted?plan=1"]) {
      await visit(page, path);
      await expect(page).toHaveURL(/\/app(\/new)?$/, { timeout: 30_000 }); // (without projects a phone goes on to the upload)
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({ timeout: 30_000 });
    }
    expect(said).not.toContain("it was said"); // (not for a moment either)
  });

  test("the account page leads there; the owner's own account isn't offered", async ({ page, stub }) => {
    await approved(page, stub);
    await visit(page, "/app/account");
    const way = page.getByTestId("account-delete");
    await expect(way).toHaveText("Konto löschen", { timeout: 30_000 });
    await thumb(page, way);
    await way.click();
    await expect(page).toHaveURL(`${WEB}/app/settings#settings-data-h`);
    await expect(row(page)).toBeEnabled({ timeout: 30_000 });
    const title = page.getByRole("heading", { level: 2, name: "Deine Daten" });
    await expect(title).toBeInViewport({ ratio: 1 });
    const bar = await page.getByTestId("topbar").filter({ visible: true }).boundingBox({ timeout: 500 }).catch(() => null);
    expect((await title.boundingBox())!.y, "the title isn't behind the bar at the top").toBeGreaterThanOrEqual(bar ? bar.y + bar.height : 0);

    await signedIn(page, OWNER);
    await visit(page, "/app/settings");
    await expect(page.getByTestId("settings-admin")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("settings-delete-all")).toBeVisible();
    await expect(row(page)).toHaveCount(0);
    await visit(page, "/app/account");
    await expect(page.getByTestId("account-access")).toBeVisible({ timeout: 30_000 });
    await expect(way).toHaveCount(0);
  });
});

test.describe("while plans are sold", SALE, () => {
  test.beforeEach(({ stub }) => stub.selling());

  const day = (at: string | null) => contractDay(at, "de");
  /** What the server has at Stripe for the account. */
  const contracts = async (stub: Stub, id: string) => (await stub.books(id)).stripe.map((it) => ({ status: it.status, back: it.back }));

  test("a plan that runs: first that it ends at once, then the ways that cost nothing; one tap ends both, and a mail says so", async ({
    page,
    stub,
  }) => {
    const user = await signedInCustomer(page, stub, "active", { days: 7 });
    await speak(page, "de");
    const contract = await contractOf(stub, user);
    await settings(page);
    const requests = asked(page);
    await row(page).click();
    await expect(plan(page).locator("p").first()).toHaveText("Dein Tarif endet dann sofort, ohne Geld zurück.");
    const ways = plan(page).getByRole("listitem");
    await expect(ways).toHaveText([
      `Kündigst du ihn stattdessen, läuft er noch bis zum ${endsAt(contract.next_payment_at)}.Verträge hier kündigen`,
      `Widerrufen kannst du noch bis zum ${day(contract.withdraw[0].until)}. Dann bekommst du Geld zurück.Vertrag widerrufen`,
    ]);
    await expect(ways.nth(0).getByRole("link")).toHaveAttribute("href", "/cancel");
    await expect(ways.nth(1).getByRole("link")).toHaveAttribute("href", "/withdraw");
    await expect(body(page)).toHaveText("Dein Konto, alle Projekte und Videos sind dann weg. Das lässt sich nicht rückgängig machen.");
    await expect(yes(page)).toHaveText("Tarif beenden und Konto löschen");
    await expect(no(page)).toBeFocused();
    await thumb(page, no(page), yes(page), ways.nth(0).getByRole("link"), ways.nth(1).getByRole("link"));

    // One of them: nothing is deleted, and the way back is the browser's.
    await ways.nth(0).getByRole("link").click();
    await expect(page).toHaveURL(`${WEB}/cancel`);
    expect(requests).toEqual([]);
    expect(await contracts(stub, user.id)).toEqual([{ status: "active", back: 0 }]);

    // The server has done it, and something else on the page hears of it
    // before the dialog has its answer: nothing is said less for that.
    await settings(page);
    await row(page).click();
    const before = (await stub.mails(user.email)).length;
    let done!: () => void;
    const deleted = new Promise<void>((go) => (done = go));
    await page.route(`${API}/me/delete`, async (route) => {
      await route.fetch();
      done(); // (its answer never comes)
    });
    await yes(page).click();
    await deleted;
    await page.evaluate((name) => window.dispatchEvent(new CustomEvent(name)), ACCOUNT_DELETED_EVENT);
    await told(page, { withPlan: true });
    await page.unrouteAll({ behavior: "ignoreErrors" });
    expect(requests).toEqual([{ confirm: true, end_plan: true, lang: "de" }]);
    expect(await contracts(stub, user.id)).toEqual([{ status: "canceled", back: 0 }]);
    await gone(stub, user);
    await expect.poll(async () => (await stub.mails(user.email)).length).toBe(before + 1);
    const mail = (await stub.mails(user.email)).at(-1)!;
    expect(mail.subject).toMatch(/Konto/);

    // Its link to withdraw works without the account.
    const link = /https?:\/\/\S+\/withdraw\S*/.exec(mail.text)![0];
    await visit(page, new URL(link).pathname + new URL(link).search);
    await expect(page.getByTestId("withdraw-form")).toBeVisible({ timeout: 30_000 });
  });

  // Safari stops all that a page still loads or asks as soon as it goes to
  // another one. On a slow line that is, while the account is being deleted:
  const slowly = async (route: Route) => {
    await new Promise((go) => setTimeout(go, 1_000));
    await route.fallback().catch(() => {});
  };

  test("what the app loads to leave: the page that says so still has the plan in it", async ({ page, stub }) => {
    await signedInCustomer(page, stub, "active");
    await speak(page, "de");
    await settings(page);
    await row(page).click();
    await expect(plan(page)).toBeVisible();
    await page.route("**/_next/static/chunks/*.js", slowly);
    await yes(page).click();
    await told(page, { withPlan: true });
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("the deletion's answer, when something else on the page was told first: nothing says that it failed", async ({ page, stub }) => {
    await signedInCustomer(page, stub, "active");
    await speak(page, "de");
    await settings(page);
    await row(page).click();
    await expect(plan(page)).toBeVisible();
    // (Playwright itself waits for the next page: the dialog is watched from within.)
    await page.evaluate(() => {
      const look = () => document.querySelector("[data-testid=delete-account-error]") && sessionStorage.setItem("e2e.failed", "1");
      new MutationObserver(look).observe(document.body, { subtree: true, childList: true });
    });
    await page.route(`${WEB}/deleted*`, slowly);
    let done!: () => void;
    const deleted = new Promise<void>((go) => (done = go));
    await page.route(`${API}/me/delete`, async (route) => {
      await route.fetch();
      done(); // (its answer never comes)
    });
    await yes(page).click();
    await deleted;
    await page.evaluate((name) => window.dispatchEvent(new CustomEvent(name)), ACCOUNT_DELETED_EVENT);
    await told(page, { withPlan: true });
    await page.unrouteAll({ behavior: "ignoreErrors" });
    expect(await page.evaluate(() => sessionStorage.getItem("e2e.failed"))).toBeNull();
  });

  test("a month that isn't paid: cancelled instead, the plan ends at once as well, and nothing says otherwise", async ({ page, stub }) => {
    await signedInCustomer(page, stub, "unpaid");
    await speak(page, "de");
    await visit(page, "/app/account");
    await expect(page.getByTestId("account-contract")).toContainText("Dein Tarif endet dann sofort, denn der laufende Monat ist nicht bezahlt.", { timeout: 30_000 });
    await settings(page);
    await row(page).click();
    const other = plan(page).getByRole("listitem").first();
    await expect(other).toHaveText("Kündigst du ihn stattdessen, endet er auch sofort. Dein Konto und deine Projekte bleiben.Verträge hier kündigen");
    await page.waitForTimeout(500); // (sooner it is the second tap of a double tap: double-tap.spec)
    await other.getByRole("link").click();
    await page.getByRole("button", { name: "Jetzt kündigen" }).click();
    await expect(page.getByRole("main")).toContainText("Dein Vertrag ist beendet. Es wird nichts mehr abgebucht.", { timeout: 30_000 });
  });

  test("a smaller plan is booked: the last day to withdraw is the running plan's, as the server says it", async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "smaller", { days: 3 });
    await speak(page, "de");
    const refused = await stub.api.post("/me/delete", { headers: { "X-Test-User": user.header }, data: { confirm: true } });
    expect(refused.status()).toBe(409);
    const { params } = await refused.json();
    await settings(page);
    await row(page).click();
    await expect(plan(page).getByRole("listitem").last()).toContainText(`Widerrufen kannst du noch bis zum ${day(params.withdraw_until)}. Dann bekommst du Geld zurück.`);
  });

  test("a plan the page didn't know of: the server says so, nothing is deleted before the second yes", async ({ page, stub }) => {
    const user = await signedIn(page, { email: testEmail() });
    await speak(page, "de");
    await settings(page);
    // Ordered on another device meanwhile.
    await stub.config({ selling: { customers: [{ id: user.id, state: "active", days: 7 }] } });
    const requests = asked(page);
    await row(page).click();
    await expect(plan(page)).toHaveCount(0);
    await expect(yes(page)).toHaveText("Konto löschen");
    await yes(page).click();
    await expect(plan(page)).toContainText("Dein Tarif endet dann sofort, ohne Geld zurück.");
    await expect(plan(page)).toBeFocused();
    await expect(plan(page)).toContainText(endsAt((await contractOf(stub, user)).next_payment_at));
    await expect(error(page)).toHaveCount(0);
    expect(await contracts(stub, user.id)).toEqual([{ status: "active", back: 0 }]);
    await expect(yes(page)).toHaveText("Tarif beenden und Konto löschen");
    await yes(page).click();
    await told(page, { withPlan: true });
    expect(requests).toMatchObject([{ end_plan: false }, { end_plan: true }]);
    expect(await contracts(stub, user.id)).toEqual([{ status: "canceled", back: 0 }]);
  });

  test("a plan that is cancelled already still ends at once; without one it is the plain question", async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "ending");
    await speak(page, "de");
    const { ends_at } = await contractOf(stub, user);
    await settings(page);
    await row(page).click();
    await expect(plan(page)).toContainText("Dein Tarif endet dann sofort, ohne Geld zurück.");
    await expect(plan(page).getByRole("listitem")).toHaveText([`Gekündigt hast du ihn schon: Er läuft noch bis zum ${endsAt(ends_at)}.`]);
    await yes(page).click();
    await told(page, { withPlan: true });
    expect(await contracts(stub, user.id)).toEqual([{ status: "canceled", back: 0 }]);

    const other = await signedInCustomer(page, stub, "former", { id: "former" });
    await speak(page, "de");
    expect((await meOf(stub, other)).contract).toBeNull();
    await settings(page);
    await row(page).click();
    await expect(plan(page)).toHaveCount(0);
    // (Everybody may come back: it isn't the closed beta.)
    await expect(body(page)).toHaveText("Dein Konto, alle Projekte und Videos sind dann weg. Das lässt sich nicht rückgängig machen.");
    await yes(page).click();
    await told(page);
    await gone(stub, other);
  });

  test("a plan that is paid and hasn't started: all of the money goes back, and the dialog says so", async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "paid");
    await speak(page, "de");
    await settings(page);
    await row(page).click();
    await expect(plan(page)).toHaveText("Dein Tarif ist noch nicht gestartet. Er endet dann, und du bekommst dein Geld ganz zurück.");
    await yes(page).click();
    await told(page, { withPlan: true });
    await stub.loop(); // (within a minute)
    expect(await contracts(stub, user.id)).toEqual([{ status: "canceled", back: 2999 }]);
    expect((await stub.mails(user.email)).at(-1)!.text).toContain("Er war noch nicht gestartet: Wir erstatten");
  });

  test("it starts while the dialog is open: that yes was to something else, so it is asked again", async ({ page, stub }) => {
    const user = await signedInCustomer(page, stub, "paid");
    await speak(page, "de");
    await settings(page);
    const requests = asked(page);
    await row(page).click();
    await expect(plan(page)).toContainText("du bekommst dein Geld ganz zurück");
    await stub.loop(60); // (the contract's e-mail is out)
    await yes(page).click();
    await expect(plan(page)).toContainText("Dein Tarif endet dann sofort, ohne Geld zurück.");
    expect(requests).toEqual([{ confirm: true, end_plan: true, started: false, lang: "de" }]);
    expect((await stub.books(user.id)).plan).toBe("pro");
  });

  test("with a plan, in every language, on a small phone and lying on its side: nothing is cut off, both buttons are in sight", async ({
    page,
    stub,
  }) => {
    await signedInCustomer(page, stub, "active", { days: 7 });
    await page.setViewportSize({ width: 320, height: 568 });
    await settings(page);
    const picked = page.getByTestId("language-switcher");
    for (const lang of LANGS) {
      await picked.selectOption(lang);
      await expect(page.locator("html")).toHaveAttribute("lang", lang);
      if (lang !== "en") await expect(page.locator(`html[data-i18n~="${lang}"]`)).toHaveCount(1);
      await row(page).click();
      await expect(plan(page)).toBeVisible();
      for (const [width, height] of [[320, 568], [667, 375]]) {
        await page.setViewportSize({ width, height });
        const panel = dialog(page).locator("> div");
        const box = (await panel.boundingBox())!;
        const at = `${lang} ${width}x${height}`;
        expect(box.y, at).toBeGreaterThanOrEqual(0);
        expect(box.y + box.height, at).toBeLessThanOrEqual(height);
        expect(await panel.evaluate((el) => el.scrollWidth - el.clientWidth), at).toBeLessThanOrEqual(0);
        expect(await horizontalOverflow(page), at).toBeLessThanOrEqual(0);
        // (Where the text scrolls, the buttons stay in sight.)
        for (const button of [no(page), yes(page)]) await expect(button, at).toBeInViewport({ ratio: 1 });
      }
      await page.keyboard.press("Escape");
      await expect(dialog(page)).toHaveCount(0);
      await page.setViewportSize({ width: 320, height: 568 });
    }
    // What didn't work is read where the text scrolls, too: above the buttons.
    await page.setViewportSize({ width: 667, height: 375 });
    await page.route(`${API}/me/delete`, (route) => route.abort());
    await row(page).click();
    await yes(page).click();
    await expect(error(page)).toBeFocused();
    await expect(error(page)).toBeInViewport({ ratio: 1 });
    const said = (await error(page).boundingBox())!;
    expect(said.y + said.height).toBeLessThanOrEqual((await no(page).boundingBox())!.y);
  });
});
