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
 *                   closed   "over", when nobody did (GET /me names it)
 *   a smaller plan  open     "changing": Stripe hasn't answered yet
 */
import type { Me } from "@/lib/account";
import type { Order } from "@/lib/selling/types";

export type CardState = "checking" | "open" | "waiting" | "file" | "done" | "late" | "approve" | "over" | "changing";

export type Visit = {
  /** They came here from paying (PAID_HREF). */
  back: boolean;
  /** The server was asked on this visit: what is settled now wasn't then. */
  asked: boolean;
  /** It has been as it is for longer than it should take. */
  long: boolean;
  me: Me;
};

/** It goes on by itself, or waits for the customer. */
export const unsettled = (order: Order | null): order is Order => order?.state === "open" || order?.state === "paid";

/** The account knows of it, too: the plan holds and its minutes are there. */
export const started = (order: Order, { contract }: Me): boolean =>
  contract?.plan === order.plan && contract.active_at !== null;

export function cardOf(order: Order | null, { back, asked, long, me }: Visit): CardState | null {
  if (!order) return back && !asked ? "checking" : null;
  const { kind, state } = order;
  if (kind === "downgrade") return state === "open" ? "changing" : null;
  switch (state) {
    case "open":
      if (kind === "upgrade") return "approve";
      return order.texts && (long || !back) ? "open" : "checking";
    case "paid":
      return long || order.mail === "failed" ? "file" : "waiting";
    case "done":
      if (!asked) return back ? "checking" : null;
      return started(order, me) ? "done" : "waiting";
    case "closed":
      if (kind === "new") return asked ? "late" : null;
      return me.order?.id === order.id && me.order.state === "closed" ? "over" : null;
    default:
      return null;
  }
}
