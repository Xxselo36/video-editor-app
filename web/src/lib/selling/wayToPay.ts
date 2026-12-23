/**
 * Where somebody goes who needs a plan, or more minutes than theirs has: on
 * with the order that waits (its page leads to the account once it is paid),
 * to another plan, or to the first one. While nothing is sold it is /pricing,
 * which says so.
 */
import { PLAN_ORDER, type Me } from "@/lib/account";
import { ACCOUNT_PATH, ORDER_PATH, PLAN_PATH } from "@/lib/paths";

export function wayToPay(me: Me | null): string {
  const { order, contract } = me ?? {};
  if (order && (order.state === "open" || order.state === "paid")) return order.kind === "new" ? ORDER_PATH : ACCOUNT_PATH;
  return contract ? PLAN_PATH : "/pricing";
}

/** There is a bigger plan than the one they have. */
export const canGrow = (me: Me | null): boolean => me?.contract?.plan !== PLAN_ORDER.at(-1);
