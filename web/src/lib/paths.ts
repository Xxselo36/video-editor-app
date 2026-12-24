/**
 * Addresses of the pages that sell and end a contract. The first four are
 * fixed: the server names them too (backend/operator_data.py), in mails, in
 * printed contracts and in the notice of the right to withdraw, and Stripe
 * sends people back to them.
 *
 * What a page is about stands in its path, not in search params: Next 16.2
 * files a static page under its path together with the whole address it was
 * loaded with, and leads later links to that path there. Whoever had loaded
 * /pricing/order?plan=pro got it for Studio, too, and "Zurück" to the list of
 * plans led nowhere. (Mended in Next 16.3. What Stripe's way back says is
 * heard once: components/billing/OrderCard.)
 */
import type { PlanId } from "@/lib/account";

/** A placed order that isn't paid; below it the order page of each plan. */
export const ORDER_PATH = "/pricing/order";
/** "Verträge hier kündigen" and "Vertrag widerrufen", open to everybody. */
export const CANCEL_PATH = "/cancel";
export const WITHDRAW_PATH = "/withdraw";
export const ACCOUNT_PATH = "/app/account";
/** The account right after paying: Stripe sends people there, and a bigger
 *  plan that is paid without a page of Stripe's goes there, too. */
export const PAID_HREF = `${ACCOUNT_PATH}?billing=success`;
/** Pick another plan; below it the order page of the change to each. */
export const PLAN_PATH = "/app/account/plan";
/** "Wo deine Daten liegen", which the terms point to. */
export const DATA_PATH = "/data";

/** Not for search engines, and in no sitemap: the header next.config.ts sends
 *  with them, and with what is below them, says so (PLAN_PATH:
 *  app/app/layout.tsx). */
export const NOINDEX_PATHS: readonly string[] = [ORDER_PATH, CANCEL_PATH, WITHDRAW_PATH];

export const orderHref = (plan: PlanId): string => `${ORDER_PATH}/${plan}`;
export const changeHref = (plan: PlanId): string => `${PLAN_PATH}/${plan}`;
/** Who has such a page: every plan (lib/account PLAN_ORDER, which a page on
 *  the server can't read). */
export const PLAN_PAGES: { plan: PlanId }[] = [{ plan: "starter" }, { plan: "pro" }, { plan: "studio" }];

/** The form to take one order back, a change of plan: a page of its own beside
 *  the one for whatever there is. (The order itself isn't in the path: that
 *  much of an address goes into error reports and analytics.) */
export const withdrawHref = (order: string): string => `${WITHDRAW_PATH}/change?order=${encodeURIComponent(order)}`;
