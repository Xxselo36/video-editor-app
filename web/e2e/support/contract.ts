/** What the suites about a contract share (e2e/contract-*.spec.ts). */
import type { Locator, Page } from "@playwright/test";
import type { Me } from "../../src/lib/account";
import { contractToday } from "../../src/lib/selling/format";
import type { Contract } from "../../src/lib/selling/types";
import { LANG_KEY } from "./app";
import { API } from "./env";
import { expect, type Stub, type TestUser } from "./fixtures";

/** Plans for sale (E2E_MODE=selling), and what a phone depends on: also on an
 *  iPhone's WebKit. */
export const SALE = { tag: "@selling" };
export const PHONE = { tag: ["@selling", "@safari"] };

/** The next page, on WebKit once this one has everything it was loading:
 *  Playwright's sometimes fails a goto that cuts loads off ("internal
 *  error"). */
export async function visit(page: Page, path: string) {
  if (page.context().browser()?.browserType().name() === "webkit") await page.waitForLoadState("networkidle");
  await page.goto(path);
}

/** The app's language from the next page on. */
export async function inLanguage(page: Page, lang: string) {
  await visit(page, "/robots.txt"); // our origin, without the app
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [LANG_KEY, lang]);
}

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

export const cancelLink = (root: Page | Locator, name = "Verträge hier kündigen") => root.getByRole("link", { name, exact: true });
export const withdrawLink = (root: Page | Locator, name = "Vertrag widerrufen") => root.getByRole("link", { name, exact: true });

/** At least 44 px high (measured: a hair less is rounding). */
export async function tappable(...controls: Locator[]) {
  for (const c of controls) expect(Math.round((await c.boundingBox())!.height), String(c)).toBeGreaterThanOrEqual(44);
}
