/**
 * The closed beta from both sides at once (E2E_MODE=auth E2E_EDITOR_V2=1):
 * the owner in the dashboard and the person the address belongs to, each in
 * a browser of their own, both in German, the server between them the real
 * one. Approved, signed in, 300 minutes, a video, taken off the list again;
 * and wherever both read the same thing (minutes, dates, what the switch is
 * called) they read the same words. What each side does on its own has specs
 * of its own (access, admin).
 */
import type { Page } from "@playwright/test";
import { chooseFile, jobCard, LANG_KEY, startGo } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, OWNER, signedIn, test, testAccount, testEmail } from "./support/fixtures";
import { signIn, visit } from "./support/selling";

const PHONE = { tag: ["@auth", "@editor-v2", "@safari"] };

const inGerman = (page: Page) => page.evaluate(([k, v]) => localStorage.setItem(k, v), [LANG_KEY, "de"]);
/** The page is looked at again (back from another app). */
const lookAgain = (page: Page) => page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
/** "22. Dez. 2027", as either side writes a day. */
const DAY = /\d+\. \S+ \d{4}/;
/** The day that follows `words` in `text`. */
function dayAfter(words: string, text: string): string {
  const day = new RegExp(`${words}\\s+(${DAY.source})`).exec(text)?.[1];
  expect(day, `"${words} …" in: ${text}`).toBeTruthy();
  return day!;
}

test.beforeEach(({ stub }) => stub.closedBeta());

test("the owner approves somebody, who gets 300 minutes and uploads; taken off the list, the panel is back", PHONE, async ({
  page: owner,
  stub,
  browser,
}, info) => {
  test.setTimeout(240_000);
  const lena = { id: testAccount("lena"), email: testEmail("lena") };
  // (The clip analysed is the one uploaded: 30 seconds, charged as such.)
  await stub.config({ by_filename: { "kaffee.mp4": { analysis_seconds: 2, clip: "grid" } } });

  // Lena comes first: signed in, and nobody has approved her address.
  const hers = await browser.newContext(info.project.use);
  const person = await hers.newPage();
  await person.goto("/robots.txt");
  await inGerman(person);
  await person.goto("/app/new");
  await person.getByTestId("mock-user-id").fill(lena.id, { timeout: 30_000 });
  await person.getByTestId("mock-user-email").fill(lena.email);
  await person.getByTestId("mock-sign-in-submit").click();
  const panel = person.getByTestId("start-no-access");
  await expect(panel).toContainText("Dieses Konto ist nicht in der Beta", { timeout: 30_000 });
  await expect(panel).toContainText(lena.email);

  // The owner finds the dashboard in Settings, her account in it without
  // access, and enters the address she told him.
  await signedIn(owner, OWNER);
  await inGerman(owner);
  await owner.goto("/app/settings");
  await owner.getByTestId("settings-admin").click({ timeout: 30_000 });
  const account = owner.getByTestId("admin-user").filter({ hasText: lena.email });
  await expect(account).toContainText("Kein Zugang", { timeout: 30_000 });
  await owner.getByLabel("E-Mail-Adresse freischalten").fill(lena.email);
  await owner.getByRole("button", { name: "Hinzufügen" }).click();
  await expect(owner.getByTestId("admin-toast")).toHaveText("1 Adresse freigeschaltet.");
  const entry = owner.getByTestId("admin-beta-row").filter({ hasText: lena.email });
  await expect(entry).toContainText("Noch nicht angemeldet");
  await expect(account).toContainText("Freigeschaltet");
  await expect(account).toContainText("gilt beim nächsten Öffnen von CleoCuts");

  // Her page, looked at again: the upload card, with all her minutes.
  await lookAgain(person);
  const minutes = person.getByTestId("start-minutes");
  await expect(minutes).toHaveText("Noch 300 von 300 Beta-Minuten", { timeout: 30_000 });
  await chooseFile(person, { name: "kaffee.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(person.getByTestId("start-uses")).toHaveText(
    "Dieses Video nutzt 1 von deinen 300\u00a0Min. Jedes Video zählt mindestens 1\u00a0Min.",
    { timeout: 30_000 },
  );
  await startGo(person);
  await expect(person).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
  await expect(jobCard(person, "kaffee")).toHaveAttribute("data-state", "ready", { timeout: 60_000 });
  await person.goto("/app/new");
  await expect(minutes).toHaveText("Noch 299 von 300 Beta-Minuten", { timeout: 30_000 });
  await minutes.click();
  await expect(person.getByTestId("account-minutes")).toContainText("1 von 300 Min. genutzt", { timeout: 30_000 });
  const until = dayAfter("Bis", await person.getByTestId("account-beta").innerText());

  // The owner's page says the same: the minutes, and until when.
  await owner.getByRole("button", { name: "Aktualisieren" }).filter({ visible: true }).click();
  await expect(entry).toContainText("Aktiv seit");
  expect(dayAfter("bis", await entry.innerText())).toBe(until);
  await expect(account).toContainText("Beta");
  await expect(account).toContainText("1 / 300");
  const stored = owner.viewportSize()!.width < 1280 ? "1 Projekt gespeichert" : /\D1\s*in der letzten Stunde/;
  await expect(account).toContainText(stored);

  // Off the list again. Her page doesn't know yet: the next video is
  // refused before anything of it is sent, and the panel is back.
  await person.goto("/app/new");
  await expect(minutes).toBeVisible({ timeout: 30_000 });
  await entry.getByTestId("admin-beta-remove").click();
  const question = owner.getByTestId("admin-beta-question");
  await expect(question).toContainText("Neue Uploads und Exporte stoppen sofort, laufende Videos laufen zu Ende.");
  await question.getByRole("button", { name: "Entfernen" }).click();
  await expect(owner.getByTestId("admin-toast")).toHaveText("Entfernt.");
  await expect(account).toContainText("Kein Zugang");
  await chooseFile(person, { name: "zuspaet.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(panel).toBeVisible({ timeout: 30_000 });
  await person.goto("/app/account");
  await expect(person.getByTestId("account-access")).toContainText("Dieses Konto ist nicht in der Beta", { timeout: 30_000 });
  // What she made is still hers.
  await person.goto("/app");
  await jobCard(person, "kaffee").getByTestId("job-card-open").click({ timeout: 30_000 });
  await expect(person.getByTestId("preview")).toBeVisible({ timeout: 45_000 });
  await hers.close();
});

test("a video the account has no minutes left for is called the same on both sides", PHONE, async ({ page: owner, stub, browser }, info) => {
  const lena = { id: testAccount("lena"), email: testEmail("lena") };
  await stub.config({
    beta: [{ email: lena.email, user_id: lena.id, activated_ago_s: 19 * 86_400, used_seconds: 300 * 60 }],
    failures: [{ owner: lena.id, code: "quota_exceeded", kind: "refused", ago_s: 60 }],
  });
  const hers = await browser.newContext(info.project.use);
  const person = await hers.newPage();
  await signedIn(person, lena);
  await inGerman(person);
  await person.goto("/app/new");
  await expect(person.getByTestId("start-minutes")).toHaveText("Noch 0 von 300 Beta-Minuten", { timeout: 30_000 });
  await chooseFile(person, { name: "nochmal.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });
  await expect(person.getByTestId("start-pick-error")).toContainText("Deine Beta-Minuten sind aufgebraucht.", { timeout: 15_000 });
  await hers.close();

  await signedIn(owner, OWNER);
  await inGerman(owner);
  await owner.goto("/app/admin");
  await expect(owner.getByTestId("admin-user").filter({ hasText: lena.email })).toContainText("300 / 300", { timeout: 30_000 });
  // (The words of her upload's dialog, app.paywall.quotaTitle.)
  await expect(owner.getByTestId("admin-failure")).toContainText("Nicht mehr genug Minuten");
  await expect(owner.getByTestId("admin-failure")).toContainText("Lag am Konto");
});

test("the pages that sell don't exist while nothing is sold: signed out, signed in, and while our server is down", PHONE, async ({ page }) => {
  test.setTimeout(180_000);
  const none = async (when: string) => {
    for (const path of ["/cancel", "/withdraw", "/withdraw/change", "/data", "/pricing/order", "/pricing/order/pro", "/app/account/plan", "/app/account/plan/pro"]) {
      await visit(page, path);
      await expect(page.getByRole("heading", { level: 1 }), `${path}, ${when}`).toHaveText("Seite nicht gefunden", { timeout: 30_000 });
      await expect(page, when).toHaveURL(`${WEB}${path}`);
    }
  };
  await page.goto("/robots.txt");
  await inGerman(page);
  await none("signed out");
  const user = await signedIn(page, { email: testEmail() });
  await inGerman(page);
  await none("signed in");
  await page.route(`${API}/**`, (route) => route.abort());
  await none("signed in, server down");
  await signIn(page, null);
  await none("signed out, server down");
  // Any other page of the app still asks who it is, and comes back there.
  await visit(page, "/app/account");
  await expect(page).toHaveURL(/\/sign-in\?redirect_url=/, { timeout: 30_000 });
  expect(user.email).toBeTruthy();
});
