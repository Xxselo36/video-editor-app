/**
 * Where somebody goes who needs a plan, or more minutes than theirs has: on
 * with the order that waits (its page leads to the account once it is paid),
 * to another plan, or to the first one. While nothing is sold it is /pricing,
 * which says so.
 */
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
