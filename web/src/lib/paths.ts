/**
 * Addresses of the pages that sell and end a contract. The first four are
 * fixed: the server names them too (backend/operator_data.py), in mails, in
 * printed contracts and in the notice of the right to withdraw, and Stripe
 * sends people back to them.
 */

/** The order page of a plan (`?plan=`), and a placed order that isn't paid. */
export const ORDER_PATH = "/pricing/order";
/** "Verträge hier kündigen" and "Vertrag widerrufen", open to everybody. */
export const CANCEL_PATH = "/cancel";
export const WITHDRAW_PATH = "/withdraw";
export const ACCOUNT_PATH = "/app/account";
/** The account right after paying: Stripe sends people there, and a bigger
 *  plan that is paid without a page of Stripe's goes there, too. */
export const PAID_HREF = `${ACCOUNT_PATH}?billing=success`;
/** Pick another plan, then (`?plan=`) the order page of the change. */
export const PLAN_PATH = "/app/account/plan";
/** "Wo deine Daten liegen", which the terms point to. */
export const DATA_PATH = "/data";

/** Not for search engines, and in no sitemap: the header next.config.ts sends
 *  with them says so (PLAN_PATH: app/app/layout.tsx). */
export const NOINDEX_PATHS: readonly string[] = [ORDER_PATH, CANCEL_PATH, WITHDRAW_PATH];

export const orderHref = (plan: string): string => `${ORDER_PATH}?plan=${encodeURIComponent(plan)}`;
export const changeHref = (plan: string): string => `${PLAN_PATH}?plan=${encodeURIComponent(plan)}`;
