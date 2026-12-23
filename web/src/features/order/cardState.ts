/**
 * Which card stands on top of the account (components/billing/OrderCard): at
 * most one, by what has become of the newest order.
 *
 *   a new plan      open     back from paying: "checking", for a minute at
 *                            most; else "Bestellt, noch nicht bezahlt"
 *                   paid     "waiting" for the contract's mail; after 20 s, or
 *                            when it failed, the contract as a "file"
 *                   done     "done", for whoever was here before it was
 *                   closed   "late": it had ended before it was paid
 *   a bigger plan   the same from "paid" on; before that
 *                   open     "approve": the bank wants to be asked
 *                   closed   "over", when nobody did (GET /me names it), as
 *                            long as it can be tried again
 *   a smaller plan  open     "changing": Stripe hasn't answered yet
 */
import type { Me } from "@/lib/account";
import type { Order } from "@/lib/selling/types";
import { blockedBy } from "@/lib/selling/wayToPay";

export type CardState = "checking" | "open" | "waiting" | "file" | "done" | "late" | "approve" | "over" | "changing";

export type Visit = {
  /** They came here from paying (PAID_HREF). */
  back: boolean;
  /** The server was asked on this visit: what is settled now wasn't then. */
  asked: boolean;
  /** It was asked, and doesn't answer. */
  lost: boolean;
  /** It has been as it is for longer than it should take. */
  long: boolean;
  me: Me;
};

/** The account knows of it, too: the plan holds and its minutes are there. */
export const started = (order: Order, { contract }: Me): boolean =>
  contract?.plan === order.plan && contract.active_at !== null;

export function cardOf(order: Order | null, { back, asked, lost, long, me }: Visit): CardState | null {
  // (The account knows of a plan that runs without that answer.)
  const checking = back && !asked && !(lost && me.contract?.active_at);
  if (!order) return checking ? "checking" : null;
  const { kind, state } = order;
  if (kind === "downgrade") return state === "open" ? "changing" : null;
  switch (state) {
    case "open":
      if (kind === "upgrade") return "approve";
      return order.texts && (long || !back) ? "open" : "checking";
    case "paid":
      return long || order.mail === "failed" ? "file" : "waiting";
    case "done":
      if (!asked) return checking ? "checking" : null;
      return started(order, me) ? "done" : "waiting";
    case "closed":
      if (kind === "new") return asked ? "late" : null;
      return me.order?.id === order.id && me.order.state === "closed" && me.contract && !blockedBy(me) ? "over" : null;
    default:
      return null;
  }
}
