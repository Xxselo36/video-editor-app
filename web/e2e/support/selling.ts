/** What the suites of the selling pages share (@selling). */
import type { Locator, Page } from "@playwright/test";
import type { BillingConfig, Me } from "../../src/lib/account";
import { contractDayShort, contractMoment, contractToday } from "../../src/lib/selling/format";
import { TEST_USER_KEY } from "../../src/components/auth/testUser";
import type { Contract } from "../../src/lib/selling/types";
import { LANG_KEY } from "./app";
import { API, WEB } from "./env";
import { expect, type Stub, type TestUser } from "./fixtures";

/** Plans for sale (E2E_MODE=selling); and what a phone depends on: also on an
 *  iPhone's WebKit. */
export const SALE = { tag: "@selling" };
export const PHONE = { tag: ["@selling", "@safari"] };

// ── what the server knows ────────────────────────────────────────────

/** The plans and the notes as every visitor gets them. */
export const saleOf = async (stub: Stub): Promise<BillingConfig> => (await stub.api.get("/billing/config")).json();

/** GET /me as the account's browser gets it. */
export async function meOf(stub: Stub, user: Pick<TestUser, "header">): Promise<Me> {
  const r = await stub.api.get("/me", { headers: { "X-Test-User": user.header } });
  expect(r.status()).toBe(200);
  return r.json();
}

/** … and its contract, that has to be there. */
export async function contractOf(stub: Stub, user: Pick<TestUser, "header">): Promise<Contract> {
  const { contract } = await meOf(stub, user);
  expect(contract, "no contract").toBeTruthy();
  return contract!;
}

/** The day `days` from the server's today, "2026-12-23": a run may have it
 *  live on another day than this browser, and its answers carry its time. */
export async function serverDay(stub: Stub, days = 0): Promise<string> {
  const now = Date.parse((await stub.api.get("/billing/config")).headers()["date"]);
  return contractToday(now + days * 86_400_000);
}

/** When a contract ends, as the account and the dashboard say it to a reader
 *  in Germany: "15. Januar, 10:12 Uhr" ("": it doesn't). */
export const endsAt = (at: string | null, lang: "de" | "en" = "de"): string =>
  at ? `${contractDayShort(at, lang)}, ${contractMoment(at, lang).split(", ")[1].replace(/ \(.*$/, "")}` : "";

// ── in the browser ───────────────────────────────────────────────────

/** Every page opened after this is set as wide as on a phone: SF Pro (iPhone)
 *  has Inter's widths, Roboto (Android) about Liberation Sans'. A Linux
 *  without either falls back to DejaVu Sans (GitHub's machines), wider than any
 *  phone's face: what is said of a phone's screen isn't measured with that. */
export async function phoneFont(page: Page) {
  await page.addInitScript(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync('* { font-family: Inter, "Liberation Sans", Arial, sans-serif !important; }');
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  });
}

/** Nothing has loaded for a moment: also what the router asks for ahead. */
export async function quiet(page: Page) {
  await page.waitForLoadState("networkidle"); // (this happens once: what came after it)
  const quietFor = () =>
    page.evaluate(() => {
      const loaded = performance.getEntriesByType("resource") as PerformanceResourceTiming[];
      return performance.now() - Math.max(0, ...loaded.map((r) => r.responseEnd));
    });
  await expect.poll(quietFor).toBeGreaterThan(500);
}

/** On WebKit: it is quiet. Playwright's sometimes fails the way to the next
 *  page when it cuts loads off ("internal error"), and after a click there is
 *  no more to it than a page that stays. */
export async function settled(page: Page) {
  if (page.context().browser()?.browserType().name() === "webkit") await quiet(page);
}

/** The next page. */
export async function visit(page: Page, path: string) {
  await settled(page);
  await page.goto(path);
}

/** This one, loaded again. */
export async function reload(page: Page) {
  await settled(page);
  await page.reload();
}

/** The app's language from the next page on. */
export async function speak(page: Page, lang: string) {
  if (!page.url().startsWith(WEB)) await visit(page, "/robots.txt"); // our origin, without the app
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [LANG_KEY, lang]);
}

/** Another account signs in (null: nobody is any more) in a tab that has our
 *  origin open: the other tabs hear of it, as with Clerk. */
export const signIn = (page: Page, user: Pick<TestUser, "id" | "email"> | null) =>
  page.evaluate(
    ([key, session]) => (session ? localStorage.setItem(key, session) : localStorage.removeItem(key)),
    [TEST_USER_KEY, user && JSON.stringify({ id: user.id, email: user.email })] as const,
  );

/** `path`, with everything there the ways out of a contract go by: is
 *  anything sold, and what has whoever is signed in ordered. */
export async function openKnown(page: Page, path: string, { signedIn }: { signedIn: boolean }) {
  await visit(page, "about:blank"); // or an answer to the page before would count
  const answered = (url: string) => page.waitForResponse((r) => r.url() === url && r.request().method() === "GET");
  const answers = [answered(`${API}/billing/config`), ...(signedIn ? [answered(`${API}/me`)] : [])];
  await Promise.all([...answers, page.goto(path)]);
  // (What an answer puts on the page is there by then: an absence means something.)
  await page.waitForTimeout(250);
}

/** The button of every order: the law's words (§ 312j BGB). */
export const ORDER = "Zahlungspflichtig bestellen";

/** Every tick of an order page, and the click. */
export async function order(page: Page): Promise<void> {
  for (const tick of await page.getByRole("checkbox").all()) await tick.check();
  await page.getByRole("button", { name: ORDER }).click();
}

/** The stub's page in the place of Stripe's. */
export const atStripe = (page: Page) => page.waitForURL((url) => url.href.startsWith(`${API}/`));

export const cancelLink = (root: Page | Locator, name = "Verträge hier kündigen") => root.getByRole("link", { name, exact: true });
export const withdrawLink = (root: Page | Locator, name = "Vertrag widerrufen") => root.getByRole("link", { name, exact: true });

// ── to compare and to measure ────────────────────────────────────────

/** The text as it is read: no-break spaces are spaces. */
export const read = (text: string): string => text.replace(/\s+/g, " ").trim();

/** In full on the screen, on a phone above the tab bar: a message one can
 *  read where it came up. */
export async function readable(page: Page, el: Locator) {
  await expect(el).toBeVisible();
  await expect(async () => {
    const bar = await page.getByTestId("tabbar").filter({ visible: true }).boundingBox({ timeout: 500 }).catch(() => null);
    const { y, height } = (await el.boundingBox())!;
    expect(y).toBeGreaterThanOrEqual(0);
    expect(Math.floor(y + height)).toBeLessThanOrEqual(bar?.y ?? page.viewportSize()!.height);
  }).toPass({ timeout: 5_000 });
}

/** Where a form's fields and buttons are, and how high. */
export const places = (form: Locator): Promise<[top: number, height: number][]> =>
  form.locator("fieldset, label, button").filter({ visible: true }).evaluateAll((all) =>
    all.map((el) => {
      const { top, height } = el.getBoundingClientRect();
      return [Math.round(top + window.scrollY), Math.round(height)];
    }),
  );

/** The words that are cut in two at the end of a line, though they may only
 *  break at a hyphen or a slash. */
export const brokenWords = (root: Locator): Promise<string[]> =>
  root.evaluate((el) => {
    const broken: string[] = [];
    const texts = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    const topOf = (node: Node, i: number) => {
      range.setStart(node, i);
      range.setEnd(node, i + 1);
      return range.getBoundingClientRect().top;
    };
    while (texts.nextNode()) {
      const node = texts.currentNode;
      for (const { 0: word, index } of node.textContent!.matchAll(/[^\s\u00ad/-]+/g)) {
        if (topOf(node, index + word.length - 1) > topOf(node, index) + 4) broken.push(word);
      }
    }
    return broken;
  });

/** At least 44 px high (measured: a hair less is rounding). */
export async function tappable(...controls: Locator[]) {
  for (const c of controls) expect(Math.round((await c.boundingBox())!.height), String(c)).toBeGreaterThanOrEqual(44);
}

/** How far things moved by themselves while the page came up (CLS); Chromium
 *  alone measures it. */
export const moved = (page: Page): Promise<number> =>
  page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        let sum = 0;
        new PerformanceObserver((list) => {
          for (const e of list.getEntries() as (PerformanceEntry & { value: number; hadRecentInput: boolean })[]) {
            if (!e.hadRecentInput) sum += e.value;
          }
        }).observe({ type: "layout-shift", buffered: true });
        setTimeout(() => resolve(sum), 200);
      }),
  );
