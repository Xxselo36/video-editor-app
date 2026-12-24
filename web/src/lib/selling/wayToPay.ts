/**
 * Where somebody goes who needs a plan, or more minutes than theirs has: on
 * with the order that waits (its page leads to the account once it is paid),
 * to another plan, or to the first one. While nothing is sold it is /pricing,
 * which says so.
 */
import type { TFn } from "@/i18n";
import { PLAN_ORDER, type Me } from "@/lib/account";
import { ACCOUNT_PATH, ORDER_PATH, PLAN_PATH } from "@/lib/paths";
import type { Blocked, Order } from "./types";

export function wayToPay(me: Me | null): string {
  const { order, contract } = me ?? {};
  if (unsettled(order)) return order.kind === "new" ? ORDER_PATH : ACCOUNT_PATH;
  return contract ? PLAN_PATH : "/pricing";
}

/** An order that goes on by itself, or waits for the customer. */
export const unsettled = (order: Order | null | undefined): order is Order => order?.state === "open" || order?.state === "paid";

/** How such an order stands, for whoever made it:
 *    unpaid     nobody has paid it, for certain
 *    checking   it may be paid: we don't know yet
 *    starting   paid, its contract mail is on its way
 *    save       paid, and that mail is stuck: with the contract as a file it
 *               starts as well */
export type Standing = "unpaid" | "checking" | "starting" | "save";

/** … in the app's words. */
export const ORDER_STANDS = {
  unpaid: "app.billing.orderUnpaid",
  checking: "app.billing.orderChecking",
  starting: "app.billing.orderStarting",
  save: "app.billing.orderSave",
} as const satisfies Record<Standing, Parameters<TFn>[0]>;

/** An answer older than this doesn't say any more that nobody has paid. */
export const FRESH_MS = 10_000;

export function standingOf(order: Order | null | undefined): Standing | null {
  if (!unsettled(order)) return null;
  if (order.state === "open") return order.unpaid ? "unpaid" : "checking";
  return order.mail === "failed" ? "save" : "starting";
}

/** There is a bigger plan than the one they have. */
export const canGrow = (me: Me | null): boolean => me?.contract?.plan !== PLAN_ORDER.at(-1);

/** Why the plan can't be changed now, as far as GET /me tells: the server's
 *  reasons in the server's order (backend/plan_change.py). null: it can, or
 *  only the server knows better. */
export function blockedBy({ contract, order }: Me): Blocked | null {
  if (!contract) return null;
  if (!contract.active_at || order?.state === "paid") return "waiting";
  if (contract.status !== "active") return contract.status;
  return order?.state === "open" ? "pending" : null;
}
