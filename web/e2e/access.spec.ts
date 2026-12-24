/**
 * The closed beta as people see it (accounts on, billing off; E2E_MODE=auth
 * E2E_EDITOR_V2=1), judged by the real access gate, minutes and cost guard
 * of the stub: signed out, an address nobody approved, an approved one with
 * its minutes, the owner; /me that fails, takes its time or comes from an
 * older backend; and the pages around the app. Who GET /me says one is has
 * a spec of its own (me-access), the owner's dashboard too.
 */
import type { Locator, Page } from "@playwright/test";
import type { Me } from "../src/lib/account";
import { chooseFile, horizontalOverflow, jobCard, startGo } from "./support/app";
import { API, WEB } from "./support/env";
import { expect, OWNER, signedIn, test, testAccount, testEmail, type Stub, type TestUser } from "./support/fixtures";
import { mov, recording } from "./support/recording";
import { TOUR_DONE } from "./support/vorschau";

const TAG = { tag: ["@auth", "@editor-v2"] };
/** The ones a phone depends on: also on an iPhone's WebKit. */
const PHONE = { tag: [...TAG.tag, "@safari"] };

const DAY = 86_400;
const MONTH_S = 300 * 60;

const card = (page: Page) => page.getByTestId("upload-dropzone");
const panel = (page: Page) => page.getByTestId("start-no-access");

/** An approved account, signed in on `page`: its months run since `ago`
 *  seconds, `used` seconds of this one's minutes are gone. */
async function approved(page: Page, stub: Stub, { ago = 19 * DAY, used = 0 } = {}): Promise<TestUser> {
  const user = await signedIn(page, { email: testEmail() });
  await stub.config({ beta: [{ email: user.email!, user_id: user.id, activated_ago_s: ago, used_seconds: used }] });
  return user;
}

/** GET /me as the account's browser gets it. */
async function meOf(stub: Stub, user: TestUser): Promise<Me> {
  const r = await stub.api.get("/me", { headers: { "X-Test-User": user.header } });
  expect(r.status()).toBe(200);
  return r.json();
}

/** A time of the server's as the page writes it: in the browser's zone. */
const said = (page: Page, v: unknown, opts: Intl.DateTimeFormatOptions) =>
  page.evaluate(([v, opts]) => new Date(v as string).toLocaleString("en", opts as Intl.DateTimeFormatOptions), [v, opts] as const);
const DAY_MONTH = { day: "numeric", month: "short" } as const;
const short = (page: Page, v: unknown) => said(page, v, DAY_MONTH);
const long = (page: Page, v: unknown) => said(page, v, { ...DAY_MONTH, year: "numeric" });

/** Every request that would send a video or start its job. */
function uploads(page: Page): string[] {
  const out: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "OPTIONS" && (r.url().includes("/uploads/") || (r.method() === "POST" && r.url() === `${API}/jobs`))) out.push(r.url());
  });
  return out;
}

/** The stub's 30-second clip. */
const mp4 = async (stub: Stub, name = "video.mp4") => ({ name, mimeType: "video/mp4", buffer: await stub.media("grid.mp4") });


/** At least 44 px tall (measured: a hair less is rounding). */
const tappable = async (control: Locator) => expect(Math.round((await control.boundingBox())!.height)).toBeGreaterThanOrEqual(44);

/** An address is visible text only: in no attribute of `root`. */
async function onlyAsText(root: Locator, address: string) {
  const found = await root.evaluate(
    (el, address) =>
      [el, ...el.querySelectorAll("*")].flatMap((e) =>
        [...e.attributes].filter((a) => a.value.includes(address)).map((a) => `${e.tagName} ${a.name}`),
      ),
    address,
  );
  expect(found).toEqual([]);
}

test.describe("the closed beta, signed out", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("the app asks to sign in, says it is a closed beta, and comes back to where one was", PHONE, async ({ page, stub }) => {
    const [id, email] = [testAccount(), testEmail()];
    await stub.approve(email);
    await page.goto("/app/new");
    await expect(page).toHaveURL(`${WEB}/sign-in?redirect_url=${encodeURIComponent(`${WEB}/app/new`)}`, { timeout: 30_000 });
    const note = page.getByTestId("closed-beta-note");
    await expect(note).toHaveText("Closed beta. Uploading only works with an approved email address. Sign in with that address.");
    // It says so and offers nothing: there is no way to ask for access.
    await expect(note.locator("a, button, input")).toHaveCount(0);
    // Under the form: no password to forget, and what to do without a code.
    const help = page.getByTestId("sign-in-help");
    await expect(help).toHaveText(
      /^You don't need a password: we email you a code\. If it doesn't arrive, check your spam folder or have it sent again\. Still stuck: \S+@\S+$/,
    );
    await expect(help.getByRole("link")).toHaveAttribute("href", /^mailto:\S+@\S+$/);
    const [form, below] = [await page.getByTestId("mock-sign-in").boundingBox(), await help.boundingBox()];
    expect(below!.y).toBeGreaterThanOrEqual(form!.y + form!.height);
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

    await page.getByTestId("mock-user-id").fill(id);
    await page.getByTestId("mock-user-email").fill(email);
    await page.getByTestId("mock-sign-in-submit").click();
    await expect(page).toHaveURL(`${WEB}/app/new`);
    await expect(card(page)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("start-minutes")).toHaveText("300 of 300 beta minutes left");
  });

  test("a pasted address goes in as it looks, without the signs that came along", PHONE, async ({ page }) => {
    await page.goto("/sign-in");
    const paste = (field: Locator, text: string) =>
      field.evaluate((el: HTMLInputElement, text) => {
        el.focus();
        const clipboardData = new DataTransfer();
        clipboardData.setData("text/plain", text);
        return el.dispatchEvent(new ClipboardEvent("paste", { clipboardData, bubbles: true, cancelable: true }));
      }, text);
    // (A contacts app's direction marks. False: it is done, the browser pastes nothing itself.)
    const field = page.getByTestId("mock-user-email");
    expect(await paste(field, `\u202a${testEmail()}\u202c`)).toBe(false);
    await expect(field).toHaveValue(testEmail());
    // What is clean, and what isn't for an address, is left to the browser.
    expect(await paste(field, testEmail())).toBe(true);
    expect(await paste(page.getByTestId("mock-user-id"), "\u202aid\u202c")).toBe(true);
  });

  test("before anyone makes an account too, in the page's language", TAG, async ({ page }) => {
    await page.goto("/robots.txt");
    await page.evaluate(() => localStorage.setItem("cleocuts.lang", "de"));
    await page.goto("/sign-up");
    await expect(page.getByTestId("closed-beta-note")).toHaveText(
      /^Geschlossene Beta\. Hochladen geht nur mit einer freigeschalteten E.Mail-Adresse\. Melde dich mit dieser Adresse an\.$/,
    );
    await expect(page.getByTestId("sign-in-help")).toHaveText(
      /^Du brauchst kein Passwort, wir schicken dir einen Code\. Kommt er nicht, schau im Spam.Ordner nach oder lass ihn noch einmal senden\. Klappt es nicht: \S+@\S+$/,
    );
  });
});

test.describe("the closed beta: an account nobody approved", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("a panel instead of the upload card: why, which address is signed in, and nothing to ask with", PHONE, async ({ page }) => {
    const user = await signedIn(page, { email: testEmail() });
    await page.goto("/app/new");
    await expect(panel(page)).toBeVisible({ timeout: 30_000 });
    await expect(panel(page).getByRole("heading", { level: 1 })).toHaveText("New video");
    await expect(panel(page).getByRole("heading", { level: 2 })).toHaveText("This account isn't in the beta");
    await expect(panel(page)).toContainText("CleoCuts is a closed beta right now. Only approved email addresses can upload videos.");
    await expect(page.getByTestId("no-access-account")).toHaveText(new RegExp(`${user.email}\\s*Signed in$`));
    await onlyAsText(page.locator("body"), user.email!);
    // No card, no file input, no form, no field, no link; one button.
    await expect(card(page)).toHaveCount(0);
    await expect(page.locator("input[type=file], form, input, textarea")).toHaveCount(0);
    const main = page.getByRole("main");
    await expect(main.getByRole("link")).toHaveCount(0);
    await expect(main.getByRole("button")).toHaveText(["Sign in with another email"]);
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
    await tappable(main.getByRole("button"));
  });

  test("signing in with the address that is approved: out, to the sign-in page, and back to the card", PHONE, async ({ page, stub }) => {
    const other = { id: testAccount("other"), email: testEmail("other") };
    await stub.approve(other.email);
    await signedIn(page, { email: testEmail() });
    await page.goto("/app/new");
    await page.getByTestId("no-access-switch").click({ timeout: 30_000 });
    await expect(page).toHaveURL(`${WEB}/sign-in?redirect_url=${encodeURIComponent(`${WEB}/app/new`)}`, { timeout: 30_000 });
    await expect(page.getByTestId("closed-beta-note")).toBeVisible();
    // Signed out for good: the app doesn't let the old account back in.
    expect(await page.evaluate(() => localStorage.getItem("cleocuts.testUser.v1"))).toBeNull();
    await page.getByTestId("mock-user-id").fill(other.id);
    await page.getByTestId("mock-user-email").fill(other.email);
    await page.getByTestId("mock-sign-in-submit").click();
    await expect(card(page)).toBeVisible({ timeout: 30_000 });
    await expect(panel(page)).toHaveCount(0);
  });

  test("approved while the panel is open: the next look at the page opens the card", TAG, async ({ page, stub }) => {
    const user = await signedIn(page, { email: testEmail() });
    await page.goto("/app/new");
    await expect(panel(page)).toBeVisible({ timeout: 30_000 });
    await stub.approve(user.email!);
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(card(page)).toBeVisible();
    await expect(page.getByTestId("start-minutes")).toHaveText("300 of 300 beta minutes left");
  });

  // Clerk's window for the profile stands on this very page: the address in it
  // is another one at once, while the server may still go by the old one.
  test("another address made the main one, in the profile: the card opens by itself", TAG, async ({ page, stub }) => {
    const [before, now] = [testEmail("before"), testEmail("now")];
    await stub.approve(now);
    let behind = true;
    await page.route(`${API}/me`, async (route) => {
      if (!behind || route.request().method() !== "GET") return route.fallback();
      const answer = await route.fetch();
      const me = (await answer.json()) as Me;
      await route.fulfill({
        response: answer,
        json: { ...me, user: { ...me.user, email: before }, access: { ...me.access, can_process: false, sources: [], beta: null }, minutes: null },
      });
    });
    await page.clock.install();
    await signedIn(page, { email: now });
    await page.goto("/app/new");
    await expect(page.getByTestId("no-access-account")).toContainText(now, { timeout: 30_000 });
    behind = false;
    await page.clock.fastForward(16_000);
    await expect(card(page)).toBeVisible();
    await expect(panel(page)).toHaveCount(0);
  });

  test("the old start screen (?editor=v1) has the same panel, not its picker", TAG, async ({ page }) => {
    await signedIn(page, { email: testEmail() });
    await page.goto("/app/new?editor=v1");
    await expect(panel(page)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("picker")).toHaveCount(0);
    await expect(page.locator("input[type=file]")).toHaveCount(0);
  });

  test("its account page says so without a word of plans; Settings lead there", TAG, async ({ page }) => {
    await signedIn(page, { email: testEmail() });
    await page.goto("/app/settings");
    const settings = page.getByTestId("settings");
    await expect(settings).toContainText("CleoCuts is a closed beta right now.", { timeout: 30_000 });
    await page.getByTestId("settings-account").click();
    await expect(page).toHaveURL(`${WEB}/app/account`);
    const access = page.getByTestId("account-access");
    await expect(access).toHaveAttribute("data-access", "none");
    await expect(access).toContainText("This account isn't in the beta");
    // Nothing leads to a plan; the one way from here is to have it deleted.
    await expect(page.getByRole("main").getByRole("link")).toHaveText(["Delete account"]);
    await expect(page.getByRole("main")).not.toContainText(/plan|free/i);
    // The same way on as on the upload page, and back to here.
    await expect(access).toContainText("Approved with a different address?");
    await tappable(access.getByRole("button", { name: "Sign in with another email" }));
    await access.getByRole("button", { name: "Sign in with another email" }).click();
    await expect(page).toHaveURL(`${WEB}/sign-in?redirect_url=${encodeURIComponent(`${WEB}/app/account`)}`, { timeout: 30_000 });
  });

  test("approved while its account page is open: the next look shows what lets it in", TAG, async ({ page, stub }) => {
    const user = await signedIn(page, { email: testEmail() });
    await page.goto("/app/account");
    const access = page.getByTestId("account-access");
    await expect(access).toHaveAttribute("data-access", "none", { timeout: 30_000 });
    await stub.approve(user.email!);
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(access).toHaveAttribute("data-access", "beta");
    await expect(access.getByRole("button")).toHaveCount(0);
  });

  test("a project it owns still opens and edits; its export says why not, on the preview and in the editor", TAG, async ({ page, stub }) => {
    const why = "CleoCuts is a closed beta right now. Only approved accounts can upload and export videos.";
    const user = await signedIn(page, { email: testEmail() });
    const job = await stub.seed("review", { owner: user.id, filename: "alt.mp4" });
    await page.evaluate((kv) => Object.entries(kv).forEach(([k, v]) => localStorage.setItem(k, v)), TOUR_DONE);
    await page.goto(`/app/p/${job.id}`);
    await expect(page.getByTestId("preview")).toBeVisible({ timeout: 45_000 });
    await page.getByTestId("preview-finish").click();
    await expect(page.getByTestId("preview-error")).toHaveText(why, { timeout: 20_000 });

    await page.goto(`/app/edit/${job.id}`);
    await expect(page.getByTestId("ed-timeline").getByTestId(/^clip-\d+$/).first()).toBeVisible({ timeout: 45_000 });
    await page.getByTestId("ed-export").click();
    await page.getByTestId("export-confirm").click();
    await expect(page.getByTestId("export-error")).toHaveText(why, { timeout: 20_000 });
    // Nothing started, and nothing to report: the server's answer is final.
    expect((await stub.job(job.id))?.status).toBe("awaiting_review");
    await expect(page.getByText("Report a problem")).toHaveCount(0);
  });
});

test.describe("the closed beta: an approved account's minutes", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("on the upload card, on the account page with their dates, and in Settings", PHONE, async ({ page, stub }) => {
    const user = await approved(page, stub, { used: 86 * 60 });
    const me = await meOf(stub, user);
    await page.goto("/app/new");
    const hint = page.getByTestId("start-minutes");
    await expect(hint).toHaveText("214 of 300 beta minutes left", { timeout: 30_000 });
    await tappable(hint);
    await hint.click();

    await expect(page).toHaveURL(`${WEB}/app/account`);
    const access = page.getByTestId("account-access");
    await expect(access).toHaveAttribute("data-access", "beta");
    await expect(access.getByTestId("account-beta")).toHaveText(`Beta access300 min every monthUntil ${await long(page, me.access!.beta!.until)}`);
    const minutes = access.getByTestId("account-minutes");
    await expect(minutes).toContainText("86 of 300 min used");
    await expect(minutes).toContainText(`New minutes on ${await long(page, me.minutes!.period_end)}`);
    await expect(minutes.getByRole("progressbar", { name: "Minutes this period" })).toHaveAttribute("aria-valuenow", "29");
    // What counts, and the other rule of the closed beta (the server's numbers).
    await expect(access.getByTestId("account-access-note")).toHaveText(
      "What counts is the length of the videos you upload, at least 1 minute per video. " +
        "Editing and exporting cost no minutes. You can export each video 3 times.",
    );
    // Nothing is sold: no way to plans.
    await expect(page.locator('main a[href="/pricing"]')).toHaveCount(0);
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);

    await page.goto("/app/settings");
    await expect(page.getByTestId("settings-account-info")).toContainText("214 of 300 beta minutes left", { timeout: 30_000 });
    await expect(page.getByTestId("settings-account")).toHaveText("Beta access");
    await onlyAsText(page.locator("body"), user.email!);
  });

  for (const [holds, env, text] of [
    [
      "neither rule holds",
      { CLEO_MIN_CHARGE_SECONDS: 0, CLEO_EXPORTS_PER_VIDEO: 0 },
      "What counts is the length of the videos you upload. Editing and exporting cost no minutes.",
    ],
    [
      "other numbers",
      { CLEO_MIN_CHARGE_SECONDS: 90, CLEO_EXPORTS_PER_VIDEO: 5 },
      "What counts is the length of the videos you upload, at least 1.5 minutes per video. " +
        "Editing and exporting cost no minutes. You can export each video 5 times.",
    ],
  ] as const) {
    test(`the account page says what the server holds: ${holds}`, TAG, async ({ page, stub }) => {
      await stub.closedBeta(env);
      await approved(page, stub);
      await page.goto("/app/account");
      await expect(page.getByTestId("account-access-note")).toHaveText(text, { timeout: 30_000 });
    });
  }

  test("beside the filming tip of a first visit: button, minutes and terms above a phone's tab bar", PHONE, async ({ page, stub, isMobile }) => {
    test.skip(!isMobile, "a phone's tab bar");
    await approved(page, stub, { used: 86 * 60 });
    await page.goto("/app/new");
    await expect(page.getByTestId("film-tip")).toBeVisible({ timeout: 30_000 });
    for (const [width, height] of [
      [390, 664],
      [375, 548],
    ]) {
      await page.setViewportSize({ width, height });
      for (const el of [card(page).locator("[data-variant]"), page.getByTestId("start-minutes"), page.getByTestId("upload-terms")]) {
        await expect
          .poll(async () => (await page.getByTestId("tabbar").boundingBox())!.y - ((b) => b!.y + b!.height)(await el.boundingBox()), {
            message: `${await el.innerText()}, ${width} × ${height}`,
          })
          .toBeGreaterThanOrEqual(0);
      }
    }
  });

  test("the grant's last month: until when, and no new minutes promised", TAG, async ({ page, stub }) => {
    const user = await approved(page, stub, { ago: 350 * DAY, used: 60 });
    const until = (await meOf(stub, user)).access!.beta!.until;
    await page.goto("/app/account");
    await expect(page.getByTestId("account-beta")).toContainText(`Until ${await long(page, until)}`, { timeout: 30_000 });
    await expect(page.getByTestId("account-minutes")).toContainText("1 of 300 min used");
    await expect(page.getByTestId("account-access")).not.toContainText("New minutes on");
  });

  test("a video longer than the minutes left is refused on the card, before a byte goes up", PHONE, async ({ page, stub }) => {
    // 4 minutes left; the video has 12.
    const user = await approved(page, stub, { used: MONTH_S - 240 });
    const next = await short(page, (await meOf(stub, user)).minutes!.period_end);
    const sent = uploads(page);
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("4 of 300 beta minutes left", { timeout: 30_000 });
    await chooseFile(page, mov("lang.mov", recording(12)));
    const refusal = page.getByTestId("start-pick-error");
    await expect(refusal).toHaveText(
      `This video is 12 min long and you have 4 beta minutes left. You get 300 new ones on ${next}.`,
      { timeout: 15_000 },
    );
    await expect(refusal).toHaveRole("alert");
    // On the card itself: no dialog over it, the card stays to pick again.
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(card(page)).toBeVisible();
    expect(sent).toEqual([]);
  });

  test("a video under a minute counts as one: said beside its upload, and what the server then takes", PHONE, async ({ page, stub }) => {
    const user = await approved(page, stub);
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("300 of 300 beta minutes left", { timeout: 30_000 });
    // The clip has 30 seconds.
    await chooseFile(page, await mp4(stub, "kurz.mp4"));
    await expect(page.getByTestId("start-uses")).toHaveText(
      "This video uses 1 of your 300\u00a0min. Every video counts as at least 1\u00a0min.",
      { timeout: 30_000 },
    );
    expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
    // When it is done comes under it, on a line that is there already:
    // neither this one nor a style below moves for it.
    const at = () =>
      page.evaluate(() => ["start-uses", "start-style-power"].map((id) => Math.round(document.querySelector(`[data-testid="${id}"]`)!.getBoundingClientRect().top)));
    let before: number[] = [];
    // (The screen has come in.)
    await expect(async () => {
      const was = before;
      before = await at();
      expect(before).toEqual(was);
    }).toPass();
    await page.getByTestId("start-uses").evaluate((el) => {
      const said = document.createElement("p");
      said.textContent = "Uploaded in about 6 min";
      [...el.parentElement!.children].find((c) => c !== el)!.replaceChildren(said);
    });
    expect(await at()).toEqual(before);
    await page.getByTestId("start-uses").evaluate((el) => [...el.parentElement!.children].find((c) => c !== el)!.replaceChildren());
    await startGo(page);
    await expect(page).toHaveURL(`${WEB}/app`, { timeout: 30_000 });
    await expect.poll(async () => (await meOf(stub, user)).minutes!.remaining).toBe(299);
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("299 of 300 beta minutes left", { timeout: 30_000 });
  });

  test("less than that minute left: refused with that reason, before a byte goes up", TAG, async ({ page, stub }) => {
    // 45 seconds left, more than the clip's 30.
    const user = await approved(page, stub, { used: MONTH_S - 45 });
    const next = await short(page, (await meOf(stub, user)).minutes!.period_end);
    const sent = uploads(page);
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("0.8 of 300 beta minutes left", { timeout: 30_000 });
    await chooseFile(page, await mp4(stub));
    await expect(page.getByTestId("start-pick-error")).toHaveText(
      `Every video counts as at least 1\u00a0min, more than you have left. You get 300 new ones on ${next}.`,
      { timeout: 15_000 },
    );
    expect(sent).toEqual([]);
  });

  test("none left: says when new ones come", PHONE, async ({ page, stub }) => {
    const user = await approved(page, stub, { used: MONTH_S });
    const next = await short(page, (await meOf(stub, user)).minutes!.period_end);
    const sent = uploads(page);
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("0 of 300 beta minutes left", { timeout: 30_000 });
    await chooseFile(page, await mp4(stub));
    await expect(page.getByTestId("start-pick-error")).toHaveText(
      `You have used up your beta minutes. You get 300 new ones on ${next}.`,
      { timeout: 15_000 },
    );
    expect(sent).toEqual([]);
  });

  test("new minutes since the page was opened: the pick goes on, not refused by the old number", TAG, async ({ page, stub }) => {
    const user = await approved(page, stub, { used: MONTH_S });
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("0 of 300 beta minutes left", { timeout: 30_000 });
    // The next month's, say; this page was open all the time.
    await stub.config({ clear: ["beta"], beta: [{ email: user.email!, user_id: user.id, activated_ago_s: 60 }] });
    expect((await meOf(stub, user)).minutes!.remaining).toBe(300);
    await chooseFile(page, await mp4(stub, "wieder.mp4"));
    await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style", { timeout: 30_000 });
    await expect(page.getByTestId("start-pick-error")).toHaveCount(0);
  });

  test("used up elsewhere meanwhile: the server's no opens a dialog in the closed beta's words, no way to plans in it", TAG, async ({ page, stub }) => {
    const user = await approved(page, stub);
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("300 of 300 beta minutes left", { timeout: 30_000 });
    // Another device of the account took them all; this page can't know.
    await stub.config({ beta: [{ email: user.email!, user_id: user.id, activated_ago_s: 19 * DAY, used_seconds: MONTH_S }] });
    const next = await short(page, (await meOf(stub, user)).minutes!.period_end);
    const why = `You have used up your beta minutes. You get 300 new ones on ${next}.`;
    // Refused as the upload starts, before "Let's go".
    await chooseFile(page, await mp4(stub, "spaet.mp4"));
    const dialog = page.getByTestId("dialog-paywall");
    await expect(dialog).toBeVisible({ timeout: 30_000 });
    await expect(dialog).toContainText("Not enough minutes left");
    await expect(dialog).toContainText(why);
    await expect(dialog.getByRole("link")).toHaveCount(0);
    await expect(dialog.getByRole("button")).toHaveText(["Close"]);
    await dialog.getByTestId("dialog-close").click();
    await expect(dialog).toHaveCount(0);
    // The upload says the same where it stands, and in Projects.
    await expect(page.getByTestId("start-upload-failed")).toContainText(why);
    await page.goto("/app");
    await expect(jobCard(page, "spaet.mp4")).toContainText(why, { timeout: 30_000 });
    // What the page knew of the minutes was old: asked again.
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toHaveText("0 of 300 beta minutes left", { timeout: 30_000 });
  });

  test("taken off the list during an upload: its reason names the closed beta, and /app/new shows the panel", TAG, async ({ page, stub }) => {
    const user = await approved(page, stub);
    await page.goto("/app/new");
    await expect(page.getByTestId("start-minutes")).toBeVisible({ timeout: 30_000 });
    await stub.admin("/admin/beta/remove", { emails: [user.email] });
    await chooseFile(page, await mp4(stub, "zuspaet.mp4"));
    // (The refusal, as the upload starts, makes the page ask /me again.)
    await expect(panel(page)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await page.goto("/app");
    await expect(jobCard(page, "zuspaet.mp4")).toContainText(
      "CleoCuts is a closed beta right now. Only approved accounts can upload and export videos.",
      { timeout: 30_000 },
    );
  });
});

test.describe("the closed beta: fair use reached (the cost guard's 429)", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  /** The account caused 30 USD within a day: over its budget. */
  const overBudget = (stub: Stub, user: TestUser) => stub.config({ spend: [{ owner: user.id, usd: 30, ago_s: 3600 }] });
  /** "work again from {time}", as the refused request's answer says it. */
  const until = async (page: Page, url: RegExp, act: () => Promise<unknown>) => {
    const answered = page.waitForResponse((r) => url.test(r.url()) && r.status() === 429, { timeout: 45_000 });
    await act();
    const body = (await (await answered).json()) as { code: string; params: { resets_at: string } };
    expect(body.code).toBe("usage_limit");
    // (30 dollars an hour ago hold the day's budget for 23 hours more:
    // until tomorrow, said with its date. In the hour after midnight that
    // is still today, and the time alone says it. A minute that has begun
    // isn't over: the next one is named.)
    const at = new Date(Math.ceil(Date.parse(body.params.resets_at) / 60_000) * 60_000).toISOString();
    const today = await page.evaluate((v) => new Date(v).toDateString() === new Date().toDateString(), at);
    const time = await said(page, at, { ...(today ? {} : DAY_MONTH), hour: "numeric", minute: "2-digit" });
    return `Your account has used a lot of processing power. New uploads and exports work again from ${time}. Editing and downloads still work.`;
  };

  test("an upload says from when on it works again", TAG, async ({ page, stub }) => {
    const user = await approved(page, stub);
    await overBudget(stub, user);
    await page.goto("/app/new");
    const video = await mp4(stub, "viel.mp4");
    // Refused as it starts: before "Let's go", with nothing sent.
    const text = await until(page, /\/(jobs|uploads\/.*)$/, () => chooseFile(page, video));
    await expect(page.getByTestId("start-upload-failed")).toContainText(text, { timeout: 20_000 });
    // Later the same video may go: it can be tried again, no dialog.
    await expect(page.getByTestId("start-retry")).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });

  test("an export too, and the project stays as it is", TAG, async ({ page, stub }) => {
    const user = await approved(page, stub);
    const job = await stub.seed("review", { owner: user.id, filename: "export.mp4" });
    await overBudget(stub, user);
    await page.goto(`/app/p/${job.id}`);
    await expect(page.getByTestId("preview")).toBeVisible({ timeout: 45_000 });
    const text = await until(page, /\/render$/, () => page.getByTestId("preview-finish").click());
    await expect(page.getByTestId("preview-error")).toHaveText(text);
    expect((await stub.job(job.id))?.status).toBe("awaiting_review");
  });
});

test.describe("the closed beta: the owner", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("everything without a word of minutes: the card, the account page, Settings", TAG, async ({ page }) => {
    await signedIn(page, OWNER);
    await page.goto("/app/new");
    await expect(card(page)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("start-minutes")).toHaveCount(0);
    await page.goto("/app/account");
    const access = page.getByTestId("account-access");
    await expect(access).toHaveText("Full access, no minute limit", { timeout: 30_000 });
    await expect(access).toHaveAttribute("data-access", "owner");
    await expect(page.getByRole("progressbar")).toHaveCount(0);
    await page.goto("/app/settings");
    await expect(page.getByTestId("settings-account-info")).toContainText("Full access, no minute limit", { timeout: 30_000 });
  });
});

test.describe("the closed beta: nobody is locked out by mistake", () => {
  test.beforeEach(({ stub }) => stub.closedBeta());

  test("/me fails: the upload card is there, and asking again doesn't take it away", PHONE, async ({ page, stub }) => {
    await approved(page, stub);
    let asked = 0;
    await page.route(`${API}/me`, (route) => {
      if (route.request().method() === "OPTIONS") return route.continue();
      asked++;
      return route.fulfill({ status: 500, headers: { "access-control-allow-origin": "*" }, body: "{}" });
    });
    await page.goto("/app/new");
    await expect(card(page)).toBeVisible({ timeout: 30_000 });
    await expect(panel(page)).toHaveCount(0);
    // It is asked again by itself after a while: the card stays put.
    await page.evaluate(() => {
      const w = window as unknown as { __gone: number };
      w.__gone = 0;
      new MutationObserver(() => {
        if (!document.querySelector('[data-testid="upload-dropzone"]')) w.__gone++;
      }).observe(document.body, { childList: true, subtree: true });
    });
    const before = asked;
    await expect.poll(() => asked, { timeout: 30_000 }).toBeGreaterThan(before);
    await page.waitForTimeout(500);
    expect(await page.evaluate(() => (window as unknown as { __gone: number }).__gone)).toBe(0);
  });

  test("/me doesn't answer: the page's skeleton for a few seconds, then the card", TAG, async ({ page, stub }) => {
    await approved(page, stub);
    await page.route(`${API}/me`, () => {});
    await page.goto("/app/new");
    await expect(page.getByTestId("start-loading")).toBeVisible({ timeout: 30_000 });
    await expect(card(page)).toHaveCount(0);
    await expect(card(page)).toBeVisible({ timeout: 10_000 });
  });

  test("an older backend, without the access part: the card, as before", TAG, async ({ page }) => {
    await signedIn(page, { email: testEmail() });
    await page.route(`${API}/me`, async (route) => {
      const res = await route.fetch();
      const older = (await res.json()) as Me;
      delete older.access;
      delete older.admin;
      delete older.minutes;
      return route.fulfill({ response: res, json: older });
    });
    await page.goto("/app/new");
    await expect(card(page)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("start-minutes")).toHaveCount(0);
  });

  test("an account that isn't approved never sees the card first", TAG, async ({ page }) => {
    await signedIn(page, { email: testEmail() });
    await page.addInitScript(() => {
      const w = window as unknown as { __card: number };
      w.__card = 0;
      new MutationObserver(() => {
        if (document.querySelector('[data-testid="upload-dropzone"]')) w.__card++;
      }).observe(document, { childList: true, subtree: true });
    });
    await page.route(`${API}/me`, async (route) => {
      await new Promise((r) => setTimeout(r, 1500));
      await route.continue();
    });
    await page.goto("/app/new");
    await expect(page.getByTestId("start-loading")).toBeVisible({ timeout: 30_000 });
    await expect(panel(page)).toBeVisible();
    expect(await page.evaluate(() => (window as unknown as { __card: number }).__card)).toBe(0);
  });
});

test.describe("the closed beta on the pages around the app", () => {
  test("the landing: its one button signs in; the price question and the closing section say it is a closed beta", PHONE, async ({ page }) => {
    await page.goto("/");
    const main = page.getByRole("main");
    const hero = main.getByRole("link", { name: "Sign in" }).first();
    await expect(hero).toHaveAttribute("href", "/sign-in");
    // The button is the page's sign-in: no second one in the header.
    await expect(page.locator("header").getByRole("link", { name: "Sign in" }).filter({ visible: true })).toHaveCount(0);
    const price = page.locator("details").filter({ hasText: "What does it cost?" });
    await price.locator("summary").click();
    await expect(price).toContainText(
      "CleoCuts is a closed beta right now, and there are no plans to buy yet. Uploading only works with an approved email address.",
    );
    await expect(main).toContainText("Closed beta: only for approved email addresses.");
    await expect(page.locator("body")).not.toContainText(/open beta|start free|free account/i);
    await hero.click();
    await expect(page).toHaveURL(`${WEB}/sign-in`);
    await expect(page.getByTestId("closed-beta-note")).toBeVisible();
  });

  test("the landing signed in, and in German", TAG, async ({ page }) => {
    await page.goto("/de");
    await expect(page.getByRole("main").getByRole("link", { name: "Anmelden" }).first()).toHaveAttribute("href", "/sign-in");
    await expect(page.getByRole("main")).toContainText(/Geschlossene Beta: nur für freigeschaltete E.Mail-Adressen\./);
    await expect(page.locator("body")).not.toContainText(/offene[nr]? Beta|kostenlos|gratis/i);
    const gone = page.locator("details").filter({ hasText: "Kann ich meine Videos löschen?" });
    await gone.locator("summary").click();
    await expect(gone).toContainText("Dein ganzes Konto löschst du in den Einstellungen unter „Deine Daten“.");
    await signedIn(page);
    await page.goto("/de");
    await expect(page.getByRole("main").getByRole("link", { name: "Editor öffnen" }).first()).toHaveAttribute("href", "/app");
    // The header has the account's own menu then.
    await expect(page.locator("header").getByTestId("mock-user-button")).toBeVisible();
  });

  test("the pricing page: nothing to buy yet, and no search result", TAG, async ({ page }) => {
    await page.goto("/pricing");
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { level: 1 })).toHaveText("Pricing");
    await expect(main).toContainText("Closed beta");
    await expect(main).toContainText("There are no plans to buy yet.");
    await expect(main).not.toContainText(/free|month|coming soon/i);
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  });

  test("before the owner has started the sale: nobody else sees a plan or a price", TAG, async ({ page, stub }) => {
    // The public answer says that there are plans then (and who they are for);
    // GET /me says it to each account (backend/billing.py enabled_for).
    await stub.closedBeta();
    let asked = 0;
    await page.route(`${API}/billing/config`, async (route) => {
      asked++;
      const plans = [{ id: "pro", name: "Pro", minutes: 240, price: 2999, price_formatted: "€29.99", currency: "EUR", interval: "month", available: true }];
      await route.fulfill({ json: { enabled: true, enforce: false, test_mode: true, testers_only: true, plans, sale: { open: true, reason: null } } });
    });
    const nothingSold = async (path: string, there: Locator) => {
      asked = 0;
      await page.goto(path);
      await expect(there).toBeVisible({ timeout: 30_000 });
      await expect.poll(() => asked).toBeGreaterThan(0);
      await expect(page.locator('a[href="/pricing"]')).toHaveCount(0);
      await expect(page.locator("body")).not.toContainText(/29\.99|test mode|no plan yet|choose a plan/i);
    };
    const beta = page.getByRole("main").getByText("There are no plans to buy yet.");
    await nothingSold("/", page.getByRole("main").getByRole("link", { name: "Sign in" }).first());
    await nothingSold("/pricing", beta);
    await approved(page, stub);
    await nothingSold("/", page.locator("header").getByTestId("mock-user-button"));
    await nothingSold("/pricing", beta);
    await nothingSold("/app/new", card(page));
    await nothingSold("/app/account", page.getByTestId("account-access"));
    await expect(page.getByTestId("account-access")).toHaveAttribute("data-access", "beta");
  });

  for (const [lang, terms, privacy] of [
    [
      "en",
      ["CleoCuts is in a closed beta: only accounts whose e-mail address we have approved can upload and export videos.",
        "An approved e-mail address gets 300 minutes every month for 12 months, counted from the first sign-in with that address.",
        "What counts is the length of the videos you upload, at least 1 minute per video; editing and exporting cost no minutes.",
        "You can export each video 3 times. Failed and cancelled exports don't count.",
        "For a new version you upload the video again; its length then counts again.",
        "We may withdraw an approval at any time."],
      ["Beta list: for the closed beta we keep, in our database, a list of the e-mail addresses we have approved",
        "including those of people who have no account yet",
        "An approved e-mail address stays on the list until the closed beta ends, you delete your account or you ask us to take it off.",
        // The exports are counted per account, so the policy says so.
        "how many minutes of video you upload each month, how often you export a video",
        // What the button does, and where it is (account-delete.spec.ts).
        "You can delete your account yourself at any time: in the settings, under “Your data”.",
        "We then delete without delay your sign-in, all projects and videos, your remembered settings, the counted minutes of video and your entry on the beta list (more on that below).",
        "Once you delete your account, the costs no longer say whose they are.",
        "If another account has been using the same entry since, for example with your Gmail address spelled another way, it therefore stays when you delete yours.",
        "loads that check (Turnstile) from Cloudflare"],
    ],
    [
      "de",
      ["CleoCuts befindet sich in einer geschlossenen Beta: Videos hochladen und exportieren können nur Konten, deren E-Mail-Adresse wir freigeschaltet haben.",
        "Eine freigeschaltete E-Mail-Adresse bekommt 12 Monate lang jeden Monat 300 Minuten, gerechnet ab der ersten Anmeldung mit dieser Adresse.",
        "Gezählt wird die Länge der hochgeladenen Videos, mindestens 1 Minute pro Video; Bearbeiten und Exportieren kosten keine Minuten.",
        "Jedes Video kannst du 3-mal exportieren. Fehlgeschlagene und abgebrochene Exporte zählen nicht.",
        "Für eine neue Version lädst du das Video noch einmal hoch; seine Länge zählt dann erneut.",
        "Wir können eine Freischaltung jederzeit zurücknehmen."],
      ["Beta-Liste: Für die geschlossene Beta führen wir in unserer Datenbank eine Liste der E-Mail-Adressen",
        "auch von Personen, die noch kein Konto haben",
        "Eine freigeschaltete E-Mail-Adresse bleibt auf der Liste, bis die geschlossene Beta endet, du dein Konto löschst oder dich streichen lässt.",
        "wie viele Videominuten du je Monat hochlädst, wie oft du ein Video exportierst",
        "Dein Konto kannst du jederzeit selbst löschen: in den Einstellungen unter „Deine Daten“.",
        "Dann löschen wir umgehend deine Anmeldung, alle Projekte und Videos, deine gemerkten Einstellungen, die gezählten Videominuten und deinen Eintrag auf der Beta-Liste (dazu unten mehr).",
        "Löschst du dein Konto, steht bei den Kosten nicht mehr, von wem sie sind.",
        "Nutzt inzwischen ein anderes Konto denselben Eintrag, etwa mit deiner Gmail-Adresse in anderer Schreibweise, bleibt er deshalb stehen, wenn du deines löschst.",
        "lädt diese Prüfung (Turnstile) von Cloudflare"],
    ],
  ] as const) {
    test(`terms and privacy (${lang}): the closed beta, its minutes, the list of addresses; no plans, no payments`, PHONE, async ({ page }) => {
      await page.goto("/robots.txt");
      await page.evaluate((l) => localStorage.setItem("cleocuts.lang", l), lang);
      await page.goto("/terms");
      const text = page.locator(`article[data-legal-lang="${lang}"]`);
      await expect(text).toBeVisible();
      for (const s of terms) await expect(text).toContainText(s);
      await expect(text).not.toContainText(/open beta|offenen Beta|Stripe/);
      await expect(text.getByRole("heading", { level: 2 })).toHaveCount(12);
      // (Safari: the header's language picker ran past the screen's edge; a
      // small phone: the German titles did, each one long word.)
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
      await page.goto("/privacy");
      await expect(text).toBeVisible();
      for (const s of privacy) await expect(text).toContainText(s);
      expect(await horizontalOverflow(page)).toBeLessThanOrEqual(0);
      // The policy describes what is switched on: accounts, no payments.
      await expect(text).toContainText("Clerk");
      await expect(text).not.toContainText(/Stripe|link\.com|Merchant of Record/);
    });
  }
});
