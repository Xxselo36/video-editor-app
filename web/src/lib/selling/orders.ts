/**
 * Ordering a plan, paying it, changing it, and the contract as a file
 * (backend/orders_api.py, change_api.py: their docstrings name every
 * refusal). The customer orders on our page; Stripe's page only takes the
 * payment. All of it needs the sign-in, and is 404 billing_disabled while
 * billing is off.
 */
import type { PlanId } from "@/lib/account";
import { track } from "@/lib/analytics";
import { backendUrl, type ApiInit } from "@/lib/api";
import { answer, ask, ownRefusal, post, Refusal } from "./ask";
import type { Order, OrderPage, Placed, Terms, TickKey } from "./types";

// ── the page and the click ───────────────────────────────────────────

export const getOrderPage = (plan: PlanId) => ask<OrderPage>(`/billing/order?plan=${plan}`);
/** The page of a change, with today's amounts. */
export const getChangePage = (plan: PlanId) => ask<OrderPage>(`/billing/change?plan=${plan}`);

/** "Zahlungspflichtig bestellen" on `page`. `token`: newToken() of this view
 *  of the page, the same however often it is tapped. texts_changed: load the
 *  page again, with empty ticks. */
export function placeOrder(page: OrderPage, ticks: Partial<Record<TickKey, boolean>>, token: string): Promise<Placed> {
  if (page.kind === "new") track("checkout_started", { plan: page.plan });
  const body = { plan: page.plan, version: page.version, ticks, token };
  return ask<Placed>(page.kind === "new" ? "/billing/orders" : "/billing/change", post(body));
}

/** The order that isn't settled, or the one settled in the last minutes, read
 *  from Stripe (the server looks every 5 s at most): asked every 2 s by the
 *  page after Stripe until it is "done". null: there is none. */
export const currentOrder = async (): Promise<Order | null> =>
  (await ask<{ order: Order | null }>("/billing/orders/current")).order;

/** "Jetzt bezahlen": the address of Stripe's page for the open order, also
 *  the approval of a change. */
export const payAgain = async (): Promise<string> => (await ask<{ url: string }>("/billing/orders/pay", post({}))).url;

// ── files ────────────────────────────────────────────────────────────

export type PdfFile = { blob: Blob; sha256: string };

/** A PDF as a whole: its SHA-256 is the one the server names. A download that
 *  broke off is a Refusal (file_mismatch), never half a file. */
async function pdf(path: string): Promise<PdfFile> {
  const r = await answer(path);
  let bytes: ArrayBuffer;
  try {
    bytes = await r.arrayBuffer();
  } catch {
    throw ownRefusal("connection_lost");
  }
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const sha256 = Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("");
  if (r.headers.get("ETag") !== `"${sha256}"`) throw ownRefusal("file_mismatch");
  return { blob: new Blob([bytes], { type: "application/pdf" }), sha256 };
}

export const fetchContract = (orderId: string) => pdf(`/billing/orders/${encodeURIComponent(orderId)}/contract.pdf`);

/** "I have the whole file": with it the customer has the contract, so a paid
 *  plan starts without its mail. The order as it is then. */
export const contractSaved = async (orderId: string, sha256: string): Promise<Order> =>
  (await ask<{ order: Order }>(`/billing/orders/${encodeURIComponent(orderId)}/saved`, post({ sha256 }))).order;

/** "Vertrag als PDF": the file goes to the downloads as `<name>.pdf`, then
 *  the server hears that it is there. */
export async function saveContract(orderId: string, name: string): Promise<Order> {
  const { blob, sha256 } = await fetchContract(orderId);
  saveFile(blob, `${name}.pdf`);
  return contractSaved(orderId, sha256);
}

/** Hand a file to the browser's downloads. */
export function saveFile(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  // Safari still reads it after the click.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

// ── the terms ────────────────────────────────────────────────────────

/** The terms that count for paid plans; null while they aren't public (404:
 *  billing off, nothing on sale yet, a test key and no tester). The page
 *  keeps the beta's then. Works on the server too (`init`: how long Next
 *  keeps the answer). */
export async function getTerms(init?: ApiInit): Promise<Terms | null> {
  try {
    return await ask<Terms>("/billing/terms", init);
  } catch (e) {
    if (e instanceof Refusal && e.status === 404) return null;
    throw e;
  }
}

/** The address of a link in the server's words: a page of ours stays as it
 *  is, a file is the server's ("/billing/documents/terms.pdf"). */
export const hrefOf = (href: string): string => (href.startsWith("/billing/") ? `${backendUrl()}${href}` : href);

/** Such a file with the sign-in: with a test key the plain link answers
 *  nobody (404), a tester gets it this way. */
export const fetchDocument = (href: string): Promise<PdfFile> => pdf(href);
