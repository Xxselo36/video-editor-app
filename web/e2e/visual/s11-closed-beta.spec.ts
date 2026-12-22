// The closed beta's screens and the owner's dashboard (accounts on, today's
// app), in German as the owner reads them, on a phone (the pixel7 project,
// 390 px) and a desktop: the landing, signing in, an account nobody
// approved, one with its minutes, one that has none left, Einstellungen, its
// videos (exports left, dates) and the dashboard with people in it.
// Screenshots only (UX18 adds baselines).
// Needs E2E_MODE=auth E2E_EDITOR_V2=1 (one test at a time: the settings are
// the whole stub's).
import type { Page } from "@playwright/test";
import { chooseFile, horizontalOverflow, LANG_KEY } from "../support/app";
import { API } from "../support/env";
import { expect, OWNER, signedIn, test, testAccount, type Stub, type StubConfig } from "../support/fixtures";
import { mov, recording } from "../support/recording";
import { TOUR_DONE } from "../support/vorschau";
import { shot } from "./shot";

const TAG = { tag: ["@auth", "@editor-v2", "@visual", "@nightly"] };
const H = 3600;
const DAY = 24 * H;

test.use({ deviceScaleFactor: 2 });

test.beforeEach(async ({ page, stub }, info) => {
  await stub.closedBeta();
  await page.setViewportSize(info.project.use.isMobile ? { width: 390, height: 844 } : { width: 1440, height: 900 });
  await inGerman(page);
});

async function inGerman(page: Page) {
  await page.goto("/robots.txt");
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [LANG_KEY, "de"]);
}

const LENA = { id: "lena", email: "lena@example.com" };
/** Lena, approved 19 days ago, `used` minutes of this month's gone. */
async function asLena(page: Page, stub: Stub, used: number) {
  const { id } = await signedIn(page, LENA);
  await stub.config({ beta: [{ email: LENA.email, user_id: id, activated_ago_s: 19 * DAY, used_seconds: Math.round(used * 60) }] });
}

/** From its top, as wide as the screen, then the picture. */
async function snap(page: Page, name: string, at: "top" | "here" = "top") {
  expect(await horizontalOverflow(page), name).toBeLessThanOrEqual(0);
  if (at === "top") await page.evaluate(() => window.scrollTo(0, 0));
  await shot(page, name, { settleMs: 700 });
}

/** Einstellungen name the imprint's address ("Feedback senden"): not in a
 *  picture. */
const withoutOurAddress = (page: Page) =>
  page.getByTestId("settings-feedback").evaluate((row) => {
    const texts = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
    while (texts.nextNode()) {
      const text = texts.currentNode as Text;
      if (text.data.includes("@")) text.data = "hallo@example.com";
    }
  });

/** The whole page in one picture, the bars where they are on the screen (a
 *  full-page screenshot leaves them in its middle). */
async function snapWhole(page: Page, name: string) {
  const size = page.viewportSize()!;
  // (Twice: the page may grow with the screen.)
  for (let i = 0; i < 2; i++) {
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    await page.setViewportSize({ width: size.width, height: Math.max(size.height, height) });
  }
  await snap(page, name);
  await page.setViewportSize(size);
}

test("the closed beta: the pages around the app", TAG, async ({ page }) => {
  await page.goto("/de");
  await page.evaluate(() => document.fonts.ready);
  await snap(page, "01-startseite");
  const price = page.locator("details").filter({ hasText: "Was kostet das?" });
  await price.locator("summary").click();
  await price.scrollIntoViewIfNeeded();
  await snap(page, "02-startseite-kosten", "here");
  await page.getByText(/^Geschlossene Beta: nur für/).scrollIntoViewIfNeeded();
  await snap(page, "03-startseite-schluss", "here");
  await page.goto("/sign-in");
  await expect(page.getByTestId("mock-sign-in")).toBeVisible({ timeout: 30_000 });
  await snap(page, "04-anmelden");
  await page.goto("/pricing");
  await expect(page.getByRole("main")).toContainText("Geschlossene Beta", { timeout: 30_000 });
  await snap(page, "05-preise");
});

test("the closed beta: an account nobody approved", TAG, async ({ page }) => {
  await signedIn(page, { id: "jonas", email: "jonas.k@example.com" });
  await page.goto("/app/new");
  await expect(page.getByTestId("start-no-access")).toBeVisible({ timeout: 30_000 });
  await snap(page, "10-kein-zugang");
  await page.goto("/app/account");
  await expect(page.getByTestId("account-access")).toBeVisible({ timeout: 30_000 });
  await snap(page, "11-konto-kein-zugang");
});

test("the closed beta: an approved account and its minutes", TAG, async ({ page, stub }) => {
  await asLena(page, stub, 85.6);
  await page.goto("/app/new");
  await expect(page.getByTestId("start-minutes")).toHaveText("Noch 214,4 von 300 Beta-Minuten", { timeout: 30_000 });
  await snap(page, "20-neues-video-minuten");
  await page.goto("/app/account");
  await expect(page.getByTestId("account-minutes")).toBeVisible({ timeout: 30_000 });
  await snap(page, "21-konto");
  await page.goto("/app/settings");
  await expect(page.getByTestId("settings-account-info")).toContainText("Beta-Minuten", { timeout: 30_000 });
  await withoutOurAddress(page);
  await snapWhole(page, "22-einstellungen");
});

test("the closed beta: too few minutes, and none left", TAG, async ({ page, stub }) => {
  const video = { name: "video.mp4", mimeType: "video/mp4", buffer: await stub.media("grid.mp4") };
  // 4 minutes left; the video has 12.
  await asLena(page, stub, 296);
  await page.goto("/app/new");
  await expect(page.getByTestId("start-minutes")).toBeVisible({ timeout: 30_000 });
  await chooseFile(page, mov("lang.mov", recording(12)));
  await expect(page.getByTestId("start-pick-error")).toContainText("Dieses Video ist", { timeout: 15_000 });
  await snap(page, "23-minuten-reichen-nicht");
  // 45 seconds left, and a clip of 30: every video counts as a minute.
  await stub.config({ clear: ["beta", "users"] });
  await asLena(page, stub, 299.25);
  await page.goto("/app/new");
  await expect(page.getByTestId("start-minutes")).toBeVisible({ timeout: 30_000 });
  await chooseFile(page, video);
  await expect(page.getByTestId("start-pick-error")).toContainText("Jedes Video zählt mindestens", { timeout: 15_000 });
  await snap(page, "23b-unter-einer-minute");
  await stub.config({ clear: ["beta", "users"] });
  await asLena(page, stub, 300);
  await page.goto("/app/new");
  await expect(page.getByTestId("start-minutes")).toHaveText("Noch 0 von 300 Beta-Minuten", { timeout: 30_000 });
  await chooseFile(page, video);
  await expect(page.getByTestId("start-pick-error")).toContainText("aufgebraucht", { timeout: 15_000 });
  await snap(page, "24-minuten-aufgebraucht");
  await page.goto("/app/account");
  await expect(page.getByTestId("account-minutes")).toBeVisible({ timeout: 30_000 });
  await snap(page, "25-konto-aufgebraucht");
});

test("the closed beta: how often a video can be exported, and how long it stays", TAG, async ({ page, stub }) => {
  await stub.closedBeta({ CLEO_STORAGE_RULE: "on" });
  await asLena(page, stub, 85.6);
  await page.evaluate((kv) => Object.entries(kv).forEach(([k, v]) => localStorage.setItem(k, v)), TOUR_DONE);
  const own = { owner: testAccount(LENA.id) };
  const left = await stub.seed("review_speech", { ...own, filename: "Morgenroutine.mp4", age_s: 9 * DAY });
  const last = await stub.seed("edited", { ...own, filename: "Buchtipp.mp4", age_s: 25 * DAY, renders_ok: 2 });
  const none = await stub.seed("edited", { ...own, filename: "Packliste.mp4", age_s: 12 * DAY, renders_ok: 3 });
  const done = await stub.seed("done", { ...own, filename: "Drei Tipps.mp4", age_s: 2 * DAY });
  const over = await stub.seed("done", { ...own, filename: "Fragerunde.mp4", age_s: 50 * DAY, exported_ago_s: 47 * DAY, sweep: true });
  await stub.seed("review_speech", { ...own, filename: "Küchenhacks.mp4", age_s: 28 * DAY });
  await page.goto("/app");
  await expect(page.getByTestId("job-card-date")).toHaveCount(6, { timeout: 30_000 });
  await snap(page, "50-projekte-daten");
  for (const [job, state, name] of [
    [left, "ready", "51-vorschau-noch-drei"],
    [last, "edited", "52-vorschau-letzter-export"],
    [none, "edited", "53-vorschau-alle-genutzt"],
    [done, "done", "54-exportiert"],
    [over, "done", "55-exportiert-bearbeiten-vorbei"],
  ] as const) {
    await page.goto(`/app/p/${job.id}`);
    await expect(page.getByTestId("preview")).toHaveAttribute("data-state", state, { timeout: 45_000 });
    await snap(page, name);
  }
  await page.goto(`/app/edit/${last.id}`);
  await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 45_000 });
  await page.getByTestId("ed-export").click();
  await expect(page.getByTestId("exports-note")).toHaveAttribute("data-kind", "last");
  await shot(page, "56-export-fenster-letzter", { settleMs: 700 });
});

/** Who is on the list: minutes used, US dollars in 30 days, days since the
 *  first sign-in. */
const PEOPLE: [name: string, minutes: number, usd: number, days: number][] = [
  ["mira", 212.4, 24.6, 26],
  ["lena", 85.6, 12.1, 23],
  ["tom", 64, 7.9, 21],
  ["nora.winter", 118.2, 6.4, 19],
  ["vera", 77.5, 4.7, 16],
  ["ali", 22.3, 3.1, 13],
  ["sam", 31, 2.9, 11],
  ["emi", 41.7, 2.2, 9],
  ["leo", 12, 1.1, 6],
  ["paul", 9.4, 0.9, 4],
  ["jo", 0, 0, 2],
];
const mail = (name: string) => `${name}@example.com`;
const STAGES = ["analyze", "analyze", "render", "analyze", "span", "analyze", "render", "spec_render"] as const;

/** What somebody cost, spread over their days (more on some, as people do). */
const spendOf = ([name, , usd, days]: (typeof PEOPLE)[number], who: number): NonNullable<StubConfig["spend"]> => {
  const share = Array.from({ length: days }, (_, day) => ((day * 7 + who * 3) % 5) + 1);
  const all = share.reduce((a, b) => a + b, 0);
  return share.map((part, day) => ({
    owner: testAccount(name),
    usd: (usd * part) / all,
    ago_s: day * DAY + ((day * 5 + who) % 9) * H * 0.5,
    stage: STAGES[(day + who) % STAGES.length],
    railway: 0.05,
  }));
};

/** The stub has no keys of Groq and Claude, and the dashboard says so: not
 *  what the owner's page looks like. */
const withoutTheStubsKeys = (page: Page) =>
  page.route(
    (url) => url.href.startsWith(`${API}/admin/overview`),
    async (route) => {
      const res = await route.fetch();
      const body = (await res.json()) as { warnings: { code: string }[] };
      body.warnings = body.warnings.filter((w) => !/_key$/.test(w.code));
      return route.fulfill({ response: res, json: body });
    },
  );

/** The dashboard as it may look after a few weeks: eleven people, one more
 *  who hasn't signed in, one nobody approved, one taken off the list. */
async function aFewWeeksIn(stub: Stub) {
  await stub.config({
    users: [
      ...PEOPLE.map(([name, , , days], i) => ({ id: testAccount(name), email: mail(name), seen_ago_s: [0.1, 0.5, 9, 50, 5, 26, 140, 3, 190, 30, 100][i] * H, created_ago_s: days * DAY })),
      { id: testAccount("jonas"), email: mail("jonas.k"), seen_ago_s: 2 * H, created_ago_s: 2 * H },
    ],
    beta: [
      ...PEOPLE.map(([name, minutes, , days]) => ({
        email: mail(name),
        user_id: testAccount(name),
        added_ago_s: (days + 1) * DAY,
        activated_ago_s: days * DAY,
        used_seconds: Math.round(minutes * 60),
      })),
      { email: mail("kim"), added_ago_s: DAY },
      { email: mail("alt"), added_ago_s: 20 * DAY, activated_ago_s: 19 * DAY, removed: true },
    ],
    spend: [
      ...PEOPLE.flatMap(spendOf),
      ...[2, 5, 9, 14, 20].map((day) => ({ owner: testAccount(OWNER.id), usd: 1.96, ago_s: day * DAY })),
      { owner: null, usd: 2.1, ago_s: 11 * DAY, test: true },
    ],
    failures: [
      { owner: testAccount("lena"), code: "transcription_unavailable", ours: true, ago_s: 1.2 * H },
      { owner: testAccount("lena"), code: "transcription_unavailable", ours: true, ago_s: 2 * H },
      { owner: testAccount("vera"), code: "transcription_unavailable", ours: true, ago_s: 5 * H },
      { owner: testAccount("mira"), code: "render_timeout", kind: "render", ago_s: 6 * H },
      { owner: testAccount("sam"), code: "unreadable_video", ago_s: 4.5 * H },
      { owner: testAccount("ali"), code: "no_speech", ago_s: 7 * H },
    ],
  });
  await stub.seed("analyzing", { owner: testAccount("lena"), age_s: 185 });
  await stub.seed("rendering", { owner: testAccount("tom"), age_s: 900 });
  await stub.seed("queued", { owner: testAccount("ali"), age_s: 40 });
}

test("the owner: Einstellungen with the way in, and the dashboard", TAG, async ({ page, stub }) => {
  await signedIn(page, OWNER);
  await withoutTheStubsKeys(page);
  await aFewWeeksIn(stub);
  await page.goto("/app/settings");
  await expect(page.getByTestId("settings-admin")).toBeVisible({ timeout: 30_000 });
  await withoutOurAddress(page);
  await snap(page, "30-einstellungen-inhaber");
  await page.goto("/app/account");
  await expect(page.getByTestId("account-access")).toBeVisible({ timeout: 30_000 });
  await snap(page, "31-konto-inhaber");

  await page.goto("/app/admin");
  await expect(page.getByTestId("admin-user").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("admin-failure").first()).toBeVisible();
  await expect(page.getByTestId("admin-skeleton")).toHaveCount(0);
  await snap(page, "40-dashboard-anfang");
  await snapWhole(page, "41-dashboard");
  await page.getByTestId("admin-beta").getByTestId("admin-show-all").click();
  await page.getByTestId("admin-beta-former").click();
  await page.getByTestId("admin-beta-row").filter({ hasText: mail("ali") }).getByTestId("admin-beta-remove").click();
  await snapWhole(page, "42-dashboard-beta-liste");
});

test("the owner's dashboard on its first day, and in the trial run", TAG, async ({ page, stub }) => {
  await signedIn(page, OWNER);
  await withoutTheStubsKeys(page);
  await page.goto("/app/admin");
  await expect(page.getByTestId("admin-users-list")).toBeVisible({ timeout: 30_000 });
  await snapWhole(page, "43-dashboard-leer");
  await stub.config({ env: { CLEO_ACCESS_GATE: "shadow", CLEO_COST_GUARD: "shadow" } });
  await aFewWeeksIn(stub);
  await page.goto("/app/admin");
  await expect(page.getByTestId("admin-switches")).toBeVisible({ timeout: 30_000 });
  await snap(page, "44-dashboard-probelauf");
});
