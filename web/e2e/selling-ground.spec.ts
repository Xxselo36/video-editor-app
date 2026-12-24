/**
 * What the selling pages stand on, without a page of theirs (E2E_MODE=selling):
 * the web's own calls (lib/selling, features/admin/contracts) made in the
 * browser by /__test__/selling, answered by the real server of the stub, with
 * its page in the place of Stripe's and the mails that went out. The pages
 * have suites of their own; when one of them fails, this one says whether the
 * ground gave way.
 */
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import type { Page } from "@playwright/test";
import { accessOf, minutesOf } from "../src/lib/access";
import type { Sale } from "../src/features/admin/types";
import type { Me } from "../src/lib/account";
import { NOINDEX_PATHS, orderHref, withdrawHref } from "../src/lib/paths";
import type { CancelForm, OrderPage } from "../src/lib/selling/types";
import type { WaysOut } from "../src/lib/selling/waysOut";
import { WEB } from "./support/env";
import { expect, OWNER, signedIn, signedInCustomer, test, testAccount, testEmail } from "./support/fixtures";

type Modules = typeof import("../src/lib/selling/orders") &
  typeof import("../src/lib/selling/forms") &
  typeof import("../src/features/admin/contracts") &
  typeof import("../src/lib/selling/terms") &
  Pick<typeof import("../src/lib/selling/ask"), "newToken"> &
  Pick<typeof import("../src/lib/account"), "refreshMe"> &
  Pick<typeof import("../src/lib/api"), "authHeaders">;
type Calls = { [K in keyof Modules as Modules[K] extends (...args: never[]) => unknown ? K : never]: Modules[K] };
type Refused = { status: number; code: string; params: Record<string, unknown> };

async function run(page: Page, name: string, args: unknown[]): Promise<{ answer?: unknown; refused?: Refused }> {
  return page.evaluate(
    async ({ name, args }) => {
      const calls = window.__selling as unknown as Record<string, (...args: unknown[]) => unknown>;
      try {
        return { answer: await calls[name](...args) };
      } catch (e) {
        const { status, code, params } = e as Refused;
        if (!code) throw e;
        return { refused: { status, code, params } };
      }
    },
    { name, args },
  );
}

/** One of the calls, made in the page: its answer. */
async function call<K extends keyof Calls>(page: Page, name: K, ...args: Parameters<Calls[K]>) {
  const { answer, refused } = await run(page, name, args);
  expect(refused, name).toBeUndefined();
  return answer as Awaited<ReturnType<Calls[K]>>;
}

/** … the refusal it ends in. */
async function refusal<K extends keyof Calls>(page: Page, name: K, ...args: Parameters<Calls[K]>) {
  const { refused } = await run(page, name, args);
  expect(refused, `${name} wasn't refused`).toBeDefined();
  return refused!;
}

const NEITHER: WaysOut = { cancel: false, withdraw: null };
const BOTH: WaysOut = { cancel: true, withdraw: "button" };

/** The calls are there, and the hooks say this much of what they say. */
async function open(page: Page, says: { forSale: boolean; user: string | null; ways: WaysOut }) {
  await page.goto("/__test__/selling");
  await expect
    .poll(async () => JSON.parse((await page.getByTestId("selling-state").textContent())!))
    .toMatchObject(says);
}

/** Which terms a page on the server gets: the day they last changed. */
const termsOnTheServer = (page: Page) => page.getByTestId("selling-terms");
const A_GERMAN_DAY = /^\d+\.\s\p{L}+\s\d{4}$/u;

const allTicked = ({ ticks }: OrderPage) => Object.fromEntries(ticks.map((t) => [t.key, true]));
const me = async (page: Page): Promise<Me> => (await call(page, "refreshMe"))!;

const lena = (email: string, token: string): CancelForm => ({
  name: "Lena Beispiel",
  email,
  type: "ordinary",
  end: "soon",
  lang: "de",
  token,
});

test.describe("while plans are for sale", () => {
  test(
    "a plan is ordered here, paid at Stripe's, its contract comes by mail and as a file, and is cancelled",
    { tag: ["@selling", "@safari"] },
    async ({ page, stub }) => {
      await stub.selling();
      const email = testEmail();
      const { id } = await signedIn(page, { email });
      await open(page, { forSale: true, user: id, ways: NEITHER });
      await expect(termsOnTheServer(page)).toHaveText(A_GERMAN_DAY);

      const shown = await call(page, "getOrderPage", "pro");
      const [token, ticks] = [await call(page, "newToken"), allTicked(shown)];
      const [first, second] = shown.ticks.map((t) => t.key);
      expect(await refusal(page, "placeOrder", shown, { [first]: true }, token)).toMatchObject({
        code: "tick_missing",
        params: { tick: second },
      });
      const { order, url } = await call(page, "placeOrder", shown, ticks, token);
      // A second tap is the same click.
      expect((await call(page, "placeOrder", shown, ticks, token)).order.id).toBe(order.id);
      expect(await call(page, "currentOrder")).toMatchObject({ id: order.id, kind: "new", state: "open", due: 2999 });

      // Stripe's page: refused there, and back again.
      await page.goto(url!);
      await page.getByTestId("stripe-refused").click();
      await expect(page.getByTestId("stripe-said")).toContainText("declined");
      await page.getByTestId("stripe-back").click();
      await page.waitForURL(`${WEB}${orderHref("pro")}`);

      // Ordered is ordered: from now on there are ways out. Paid at last,
      // after the bank has asked.
      await open(page, { forSale: true, user: id, ways: BOTH });
      await page.goto(await call(page, "payAgain"));
      await page.getByTestId("stripe-bank").click();
      await page.getByTestId("stripe-pay").click();
      await page.waitForURL(`${WEB}/app/account?billing=success`);

      await open(page, { forSale: true, user: id, ways: BOTH });
      const paid = await me(page);
      expect(accessOf(paid)).toBe("plan");
      expect(minutesOf(paid)).toMatchObject({ left: 240, total: 240, renewsTo: 240 });
      expect(paid.contract).toMatchObject({ order_id: order.id, status: "active", withdraw: [{ order_id: order.id }] });

      // The contract's mail has the terms and the notice of the right to
      // withdraw with it, the very files the order page links to.
      const [received, contract] = await stub.mails(email);
      expect(received.attachments).toEqual([]);
      const linked = [];
      for (const name of ["terms", "withdrawal"]) linked.push(await call(page, "fetchDocument", `/billing/documents/${name}.pdf`));
      expect(contract.attachments.map((a) => a.sha256)).toEqual(linked.map((f) => f.sha256));
      // The whole contract is one file, and all of it arrives.
      const { sha256 } = await call(page, "fetchContract", order.id);
      const [file] = await Promise.all([page.waitForEvent("download"), call(page, "saveContract", order.id, "Vertrag")]);
      expect(file.suggestedFilename()).toBe("Vertrag.pdf");
      expect(createHash("sha256").update(await readFile(await file.path())).digest("hex")).toBe(sha256);

      const over = await call(page, "cancelContract", lena(email, await call(page, "newToken")));
      expect(over.effect).toMatchObject({ code: "ends", ends_at: paid.contract!.next_payment_at });
      expect((await me(page)).contract).toMatchObject({ status: "ending", next_payment_at: null });
      expect((await stub.books(id)).stripe).toMatchObject([{ status: "active", paid: 2999, back: 0, ends_at: over.effect.ends_at }]);
      const receipt = await page.request.get(await call(page, "receiptUrl", over));
      expect(receipt.headers()["content-type"]).toBe("application/pdf");
      expect(await stub.mails(email)).toHaveLength(3);
    },
  );

  test("paid, but the contract's mail is stuck: the plan starts once the file is saved", { tag: "@selling" }, async ({ page, stub }) => {
    await stub.selling();
    const { id, order } = await signedInCustomer(page, stub, "paid");
    await stub.config({ selling: { mail: { down: true } } });
    await open(page, { forSale: true, user: id, ways: BOTH });
    expect(await call(page, "currentOrder")).toMatchObject({ id: order, state: "paid", notice: null, mail: "queued" });
    expect((await stub.books(id)).plan).toBeNull();
    const [, sha256] = await Promise.all([page.waitForEvent("download"), call(page, "saveContract", order, "Vertrag")]);
    // The file alone starts nothing: the server hears of it.
    expect((await stub.books(id)).plan).toBeNull();
    expect(await call(page, "contractSaved", order, sha256)).toMatchObject({ id: order, state: "done", notice: "pdf" });
    expect((await stub.books(id)).plan).toBe("pro");
  });

  test("an order nobody pays is over after a day, and nothing is owed", { tag: "@selling" }, async ({ page, stub }) => {
    await stub.selling();
    const { id } = await signedInCustomer(page, stub, "open");
    await open(page, { forSale: true, user: id, ways: BOTH });
    expect((await me(page)).order).toMatchObject({ state: "open", texts: { pay: "Jetzt bezahlen" } });
    await stub.loop(90_000);
    // Whoever has ordered once keeps the ways out.
    expect(await me(page)).toMatchObject({ order: null, contract: null, legal_buttons: true });
    expect(await stub.books(id)).toMatchObject({ plan: null, orders: [{ state: "closed", end_reason: "unpaid" }], stripe: [] });
  });

  test("a contract is withdrawn: over at once, all but the days used goes back", { tag: ["@selling", "@safari"] }, async ({ page, stub }) => {
    await stub.selling();
    const { id, email } = await signedInCustomer(page, stub, "active", { days: 7 });
    await open(page, { forSale: true, user: id, ways: BOTH });
    const { effect } = await call(page, "withdrawContract", { email, lang: "de", token: await call(page, "newToken") });
    expect(effect).toMatchObject({ code: "refund", price: 2999, days: 7 });
    expect(effect.back! + effect.kept!).toBe(effect.price);
    expect(Math.abs(effect.kept! - (2999 * 7) / effect.month_days!)).toBeLessThan(1);
    expect(await stub.books(id)).toMatchObject({
      plan: null,
      stripe: [{ status: "canceled", paid: 2999, back: effect.back }],
    });
    const after = await me(page);
    expect([after.contract, accessOf(after)]).toEqual([null, "none"]);
    // The receipt went out, and the contract can still be had.
    expect(await stub.mails(email)).toHaveLength(1);
    const [old] = after.documents!;
    expect((await call(page, "fetchContract", old.order_id)).sha256).toHaveLength(64);
  });

  test("a bigger plan starts when the bank has approved it, a smaller one with the next month", { tag: "@selling" }, async ({ page, stub }) => {
    await stub.selling();
    const { id } = await signedInCustomer(page, stub, "active", { plan: "pro" });
    await stub.config({ selling: { stripe: { needs_approval: true } } });
    await open(page, { forSale: true, user: id, ways: BOTH });
    const order = async (plan: "starter" | "studio") => {
      const shown = await call(page, "getChangePage", plan);
      return call(page, "placeOrder", shown, allTicked(shown), await call(page, "newToken"));
    };

    const bigger = await order("studio");
    expect(bigger.order).toMatchObject({ kind: "upgrade", state: "open" });
    expect(await refusal(page, "getChangePage", "starter")).toMatchObject({ code: "change_blocked", params: { reason: "pending" } });
    await page.goto(bigger.url!);
    await page.getByTestId("stripe-approve").click();
    await expect(page.getByText("Invoice paid")).toBeVisible();

    await open(page, { forSale: true, user: id, ways: BOTH });
    expect(await call(page, "currentOrder")).toMatchObject({ id: bigger.order.id, state: "done" });
    expect(minutesOf(await me(page))).toMatchObject({ total: 630, renewsTo: 630 });

    const smaller = await order("starter");
    expect(smaller).toMatchObject({ url: null, order: { kind: "downgrade", state: "booked", due: 0 } });
    const now = await me(page);
    expect(now.contract).toMatchObject({ plan: "studio", change: { plan: "starter", starts_at: now.contract!.next_payment_at } });
    expect(minutesOf(now)).toMatchObject({ total: 630, renewsTo: 90 });
  });

  test("signed out both forms work and say nothing about any contract", { tag: "@selling" }, async ({ page, stub }) => {
    const [customer, stranger] = [testAccount("customer"), testEmail("stranger")];
    await stub.selling({ customers: [{ id: customer, state: "active" }] });
    await open(page, { forSale: true, user: null, ways: BOTH });
    for (const email of [testEmail("customer"), stranger]) {
      const { effect } = await call(page, "cancelContract", lena(email, await call(page, "newToken")));
      expect(effect).toMatchObject({ code: "in_mail", ends_at: null, back: null });
      expect(await stub.mails(email)).toHaveLength(1);
    }
    expect((await stub.books(customer)).stripe[0].ends_at).not.toBeNull();
    const bad = await refusal(page, "withdrawContract", { name: "", email: stranger, lang: "en", token: await call(page, "newToken") });
    expect(bad).toMatchObject({ code: "invalid_payload", params: { field: "name" } });
    // What belongs to an account asks for the sign-in.
    expect((await refusal(page, "getOrderPage", "pro")).status).toBe(401);
  });

  test("the owner lets a late withdrawal through, gives minutes back and deletes an account", { tag: "@selling" }, async ({ page, stub }) => {
    const customer = `user_${testAccount("customer")}`; // Clerk's: the test sign-in's can't be deleted
    const { cases } = await stub.selling({ customers: [{ id: customer, state: "active" }], cases: ["late"] });
    const { id } = await signedIn(page, OWNER);
    await open(page, { forSale: true, user: id, ways: NEITHER });

    const waiting = await call(page, "getCases", "open");
    expect(waiting).toMatchObject({ open: 1, strangers: 0, cases: [{ id: cases.late, needs: "late", kind: "withdraw", plan: "pro" }] });
    const [late] = waiting.cases;
    expect(late.actions).toEqual(["withdraw_now", "dismiss"]);
    expect(late.proposal!.back + late.proposal!.kept).toBe(2999);
    expect(await call(page, "act", late.id, "withdraw_now")).toMatchObject({
      actions: [],
      handled_by: id,
      refund: { state: "done", amount: late.proposal!.back },
    });
    // Somebody was faster: here the same click again.
    expect(await refusal(page, "act", late.id, "withdraw_now")).toMatchObject({ status: 409, code: "conflict" });
    expect((await call(page, "getCases", "open")).cases).toEqual([]);
    expect((await call(page, "getCases", "recent")).cases.map((c) => c.id)).toContain(late.id);

    // Sent twice (its answer got lost), it is given once.
    const form = await call(page, "newToken");
    for (let i = 0; i < 2; i++) {
      const credits = await call(page, "giveMinutes", customer, 60, "now", "Export abgebrochen", form);
      expect(credits).toMatchObject([{ minutes: 60, period: "now" }]);
    }
    expect(await call(page, "deleteAccount", customer)).toMatchObject({ done: true, subscriptions: 1 });
    expect((await stub.books(customer)).stripe).toMatchObject([{ status: "canceled" }]);
  });

  test("with a test key only its testers may order, and nobody else hears of plans", { tag: "@selling" }, async ({ page, stub }) => {
    const tester = testAccount("tester");
    await stub.selling({ on: "sandbox", env: { CLEO_BILLING_TESTERS: tester } });
    await open(page, { forSale: false, user: null, ways: NEITHER });
    const { id: other } = await signedIn(page, { id: "other", email: testEmail("other") });
    await open(page, { forSale: false, user: other, ways: NEITHER });
    expect(await refusal(page, "getOrderPage", "starter")).toMatchObject({ status: 403, code: "test_mode_testers_only" });
    await signedIn(page, { id: "tester", email: testEmail("tester") });
    await open(page, { forSale: true, user: tester, ways: NEITHER });
    const shown = await call(page, "getOrderPage", "starter");
    await call(page, "placeOrder", shown, allTicked(shown), await call(page, "newToken"));
    await open(page, { forSale: true, user: tester, ways: BOTH });
    // The terms are a draft for the public, not for them.
    await expect(termsOnTheServer(page)).toHaveText("none");
    expect((await call(page, "getTerms", { headers: await call(page, "authHeaders") }))?.version).toMatch(/^\d{4}-\d\d-\d\d$/);
    expect((await call(page, "fetchDocument", "/billing/documents/terms.pdf")).sha256).toHaveLength(64);
  });
});

test("the owner starts the sale: before that he alone sees plans, paused nobody can order", { tag: "@selling" }, async ({ page, stub }) => {
  await stub.selling({ on: "ready" });
  await open(page, { forSale: false, user: null, ways: NEITHER });
  const { id } = await signedIn(page, { email: testEmail() });
  await open(page, { forSale: false, user: id, ways: NEITHER });
  await signedIn(page, OWNER);
  await open(page, { forSale: true, user: testAccount(OWNER.id), ways: NEITHER });
  expect((await call(page, "getOrderPage", "pro")).plan).toBe("pro");
  const sale = async () => (await stub.admin<{ sale: Sale }>("/admin/overview")).sale;
  expect(await sale()).toEqual({ mode: "live", state: "ready", started: false, missing: [], hints: [], since: null });
  expect(await call(page, "setSale", true)).toMatchObject({ state: "open", missing: [] });

  await signedIn(page, { email: testEmail() });
  await open(page, { forSale: true, user: id, ways: NEITHER });
  expect((await call(page, "getOrderPage", "pro")).plan).toBe("pro");

  await stub.admin("/admin/sale", { open: false });
  await open(page, { forSale: true, user: id, ways: NEITHER });
  expect(await refusal(page, "getOrderPage", "pro")).toMatchObject({ status: 503, code: "sale_closed", params: { reason: "paused" } });
  // Nothing is started while something is missing.
  await stub.config({ selling: { env: { CLEO_OPERATOR_PHONE: null } } });
  expect(await sale()).toMatchObject({ state: "missing", started: true, missing: ["operator"] });
  await signedIn(page, OWNER);
  await open(page, { forSale: true, user: testAccount(OWNER.id), ways: NEITHER });
  expect(await refusal(page, "setSale", true)).toMatchObject({ status: 409, code: "conflict", params: { missing: ["operator"] } });
});

test(
  "with billing off there is none of it: every call is refused, and both ways out stay away",
  { tag: ["@selling", "@safari"] },
  async ({ page, stub }) => {
    // (The test before this one may have sold: its settings went with it.)
    expect((await stub.info()).selling).toEqual({ on: null, sale: null });
    const { id } = await signedIn(page, { email: testEmail() });
    await open(page, { forSale: false, user: id, ways: NEITHER });
    const form = lena(testEmail(), await call(page, "newToken"));
    for (const refused of [
      await refusal(page, "getOrderPage", "pro"),
      await refusal(page, "getChangePage", "pro"),
      await refusal(page, "currentOrder"),
      await refusal(page, "payAgain"),
      await refusal(page, "fetchContract", "o_1"),
      await refusal(page, "cancelContract", form),
      await refusal(page, "withdrawContract", form),
      await refusal(page, "giveExport", "job", form.token),
    ]) {
      expect(refused).toMatchObject({ status: 404, code: "billing_disabled" });
    }
    await expect(termsOnTheServer(page)).toHaveText("none");
    expect(await call(page, "getTerms")).toBeNull();
    for (const field of ["legal_buttons", "order", "contract", "documents", "new_minutes"]) {
      expect(await me(page)).not.toHaveProperty(field);
    }
  },
);

test("search engines leave the order pages and the forms alone", { tag: "@selling" }, async ({ page }) => {
  const sitemap = await (await page.request.get("/sitemap.xml")).text();
  for (const path of [...NOINDEX_PATHS, orderHref("pro"), withdrawHref("o_1")]) {
    const answer = await page.request.get(path);
    expect([answer.status(), answer.headers()["x-robots-tag"]], path).toEqual([200, "noindex"]);
    expect(sitemap).not.toContain(`${path}<`);
  }
  expect((await page.request.get("/pricing")).headers()["x-robots-tag"]).toBeUndefined();
});
