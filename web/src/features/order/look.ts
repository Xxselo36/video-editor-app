/**
 * What an order page finds when it is opened: the page to order from, the
 * order that waits for its payment, or what stands there instead.
 */
import { refreshMe, type PlanId } from "@/lib/account";
import { ACCOUNT_PATH, changeHref } from "@/lib/paths";
import { currentOrder, getChangePage, getOrderPage } from "@/lib/selling/orders";
import type { Order, OrderPage } from "@/lib/selling/types";
import { insteadOf, type Instead } from "./refusals";

export type Found = { kind: "page"; page: OrderPage } | { kind: "open"; order: Order } | Instead;

/** `change`: of the running contract; else a new one, whose plan may be
 *  missing (the address of an order that waits). */
export const look = (plan: PlanId | null, change: boolean): Promise<Found> =>
  change && plan ? lookChange(plan) : lookNew(plan);

/** /pricing/order, with or without a plan: a new contract. */
async function lookNew(plan: PlanId | null): Promise<Found> {
  const [current, page] = await Promise.allSettled([currentOrder(), plan ? getOrderPage(plan) : null]);
  const order = current.status === "fulfilled" ? current.value : null;
  // Ordered already, and back from Stripe's page: nobody should order the same
  // twice. (Another plan is a new order, which takes the old one's place.)
  if (order?.kind === "new" && (!plan || order.plan === plan)) {
    if (order.state === "open" && order.texts) return { kind: "open", order };
    if (order.state !== "closed") return { kind: "go", to: ACCOUNT_PATH };
  }
  if (page.status === "rejected") {
    const what = insteadOf(page.reason);
    // With a contract it is a change of plan. (Not what was known of the
    // account before: they may have bought it in another tab.)
    if (what.kind === "haveOne" && plan && (await refreshMe())?.contract) return { kind: "go", to: changeHref(plan) };
    return what;
  }
  if (page.value) return { kind: "page", page: page.value };
  return current.status === "rejected" ? insteadOf(current.reason) : { kind: "go", to: "/pricing" };
}

/** /app/account/plan/[plan]: a change of the running one. */
async function lookChange(plan: PlanId): Promise<Found> {
  try {
    return { kind: "page", page: await getChangePage(plan) };
  } catch (e) {
    const what = insteadOf(e);
    // The sentences name days and plans of the contract as it is now.
    if (what.kind === "blocked" || what.kind === "closed") {
      const order = (await refreshMe())?.order;
      // It is this very change that isn't finished: the account shows it.
      if (what.kind === "blocked" && what.reason === "pending" && order?.plan === plan) {
        return { kind: "go", to: ACCOUNT_PATH };
      }
    }
    return what;
  }
}
