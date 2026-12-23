/** What the suites of the selling pages share (@selling). */
import type { Page } from "@playwright/test";
import type { BillingConfig, Me } from "../../src/lib/account";
import { API } from "./env";
import { expect, type Stub, type TestUser } from "./fixtures";

/** The button of every order: the law's words (§ 312j BGB). */
export const ORDER = "Zahlungspflichtig bestellen";

/** The plans and the notes as every visitor gets them. */
export const sale = async (stub: Stub): Promise<BillingConfig> => (await stub.api.get("/billing/config")).json();

/** GET /me as the account's browser gets it. */
export async function meOf(stub: Stub, user: Pick<TestUser, "header">): Promise<Me> {
  const r = await stub.api.get("/me", { headers: { "X-Test-User": user.header } });
  expect(r.status()).toBe(200);
  return r.json();
}

/** The app's language, from the next page on (after signedIn, or on any page
 *  of ours). */
export async function speak(page: Page, lang: string): Promise<void> {
  if (!page.url().startsWith("http")) await page.goto("/robots.txt");
  await page.evaluate((l) => localStorage.setItem("cleocuts.lang", l), lang);
}

/** Every tick of an order page, and the click. */
export async function order(page: Page): Promise<void> {
  for (const tick of await page.getByRole("checkbox").all()) await tick.check();
  await page.getByRole("button", { name: ORDER }).click();
}

/** The stub's page in the place of Stripe's. */
export const atStripe = (page: Page) => page.waitForURL((url) => url.href.startsWith(`${API}/`));

/** The text as it is read: no-break spaces are spaces. */
export const read = (text: string): string => text.replace(/\s+/g, " ").trim();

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
