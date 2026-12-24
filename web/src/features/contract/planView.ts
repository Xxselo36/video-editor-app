/**
 * The plan card of the account in words (./PlanCard), from GET /me: which
 * plan, what about it, what becomes of the minutes, and what can be done.
 * What is shown is the contract, never Stripe's subscription, whose plan can
 * be ahead of it. Days are German ones, without their year; the end with its
 * hour, for the minutes stop with it.
 */
import type { TFn } from "@/i18n";
import { minutesOf } from "@/lib/access";
import { planName, toMs, type ApiTime, type BillingConfig, type Me } from "@/lib/account";
import { contractDayShort, contractUntil, fmtCents } from "@/lib/selling/format";
import { blockedBy, unsettled } from "@/lib/selling/wayToPay";

export type PlanView = {
  /** null: no plan (then there is one to choose). */
  name: string | null;
  status: { text: string; warn?: boolean }[];
  /** The booked smaller plan, to be taken back: its order. */
  undo: string | null;
  /** Below the minutes: when new ones come, or that these hold until the end. */
  minutes: string | null;
  /** "Tarif wechseln". */
  change: boolean;
  /** "Abo verwalten", null: nothing to manage. The way to pay while a month
   *  isn't paid: the view's main button then, unless an order's card has one. */
  manage: "main" | "quiet" | null;
  hint: string | null;
};

/** null: no card. An order that isn't paid, or a plan that hasn't started,
 *  has a card of its own (components/billing/OrderCard). */
export function planView(me: Me, t: TFn, lang: string, config: BillingConfig | null): PlanView | null {
  const { contract, order } = me;
  const day = (at: ApiTime) => {
    const ms = toMs(at);
    return ms === null ? "" : contractDayShort(new Date(ms).toISOString(), lang);
  };
  if (contract ? !contract.active_at : order?.kind === "new" && order.state !== "closed") return null;

  const minutes = minutesNote(me, t, day);
  const none = { status: [], undo: null, minutes, change: false, manage: null, hint: null };
  if (!contract) {
    if (!me.plan) return { ...none, name: null };
    // A plan without a contract: given for free; or the server couldn't read
    // its contracts (they are missing from the answer).
    const unread = contract === undefined && !me.comp && Boolean(me.subscription);
    return {
      ...none,
      name: planName(me.plan, config),
      status: me.comp ? [{ text: t("app.account.status.comp") }] : [],
      manage: unread ? "quiet" : null,
      hint: unread ? t("app.account.manageHint") : null,
    };
  }

  const { status, withdrawal } = contract;
  // (One that would only start when the contract is over never does.)
  const change = contract.change?.starts_at ? contract.change : null;
  const price = (cents: number) => fmtCents(cents, lang, contract.currency);
  const pays = contract.next_payment_at;
  const lines: PlanView["status"] = [];
  if (status === "unpaid") lines.push({ text: t("app.account.status.pastDue"), warn: true });
  if (status === "ending") lines.push({ text: t("app.account.status.cancelled", { date: contractUntil(contract.ends_at, lang, t) }), warn: true });
  if (change) {
    const { plan_name: plan, amount, starts_at: at } = change;
    lines.push({ text: t("app.account.status.next", { date: day(at), plan, price: price(amount) }) });
  } else if (pays) {
    // (Also when it ends with a later month than the paid one.)
    lines.push({ text: t("app.account.status.active", { price: price(contract.amount), date: day(pays) }) });
  }
  return {
    name: contract.plan_name,
    status: lines,
    undo: change?.order_id ?? null,
    minutes,
    change: !blockedBy(me),
    manage: status === "unpaid" && !unsettled(order) ? "main" : "quiet",
    hint: t(status === "ending" && !withdrawal?.ends ? "app.account.manageHintCancelled" : "app.account.manageHint"),
  };
}

function minutesNote(me: Me, t: TFn, day: (at: ApiTime) => string): string | null {
  const minutes = minutesOf(me);
  if (!minutes) return null;
  const date = day(minutes.renewsAt);
  if (date) {
    const { renewsTo: next, total } = minutes;
    return next === undefined || next === total
      ? t("app.account.betaNext", { date })
      : t("app.account.nextMinutes", { date, minutes: next });
  }
  // None come: these hold as long as the plan does (its end stands above).
  return me.contract?.status === "ending" ? t("app.account.minutesUntil") : null;
}
