/**
 * "Konto löschen": the question to the server (POST /me/delete, backend/
 * account_deletion.py) and what its answer means for the dialog
 * (./DeleteAccount).
 */
import { accessOf } from "@/lib/access";
import type { Me } from "@/lib/account";
import { CLOSED_BETA } from "@/lib/auth";
import { deEn } from "@/lib/i18n/deEn";
import { ask, post, Refusal } from "@/lib/selling/ask";
import { ownToday } from "@/lib/selling/format";
import type { Contract } from "@/lib/selling/types";
import type { Lang } from "@/i18n";

/** The plan that ends with the account, and what else can be done about it. */
export type RunningPlan = {
  /** false: paid, and it waits for its contract's e-mail. Then all of the
   *  money goes back. */
  started: boolean;
  /** Its last moment when it is cancelled instead, or was already
   *  (`cancelled`); null while a payment is open. */
  ends_at: string | null;
  cancelled: boolean;
  /** This month isn't paid: cancelled instead, it ends at once as well. */
  unpaid: boolean;
  /** It can still be withdrawn, until that day (null: the days to do so
   *  haven't begun). */
  withdraw: boolean;
  withdraw_until: string | null;
};

/** As the page knows it before it asks (GET /me): the same as the server
 *  says when it is asked (409 plan_running). */
export function runningPlan(contract: Contract | null | undefined): RunningPlan | null {
  if (!contract) return null;
  // (Not a change that hasn't begun: it ends with the account, and what was
  // paid for it goes back.)
  const days = contract.withdraw.filter((it) => it.order_id !== contract.change?.order_id).map((it) => it.until);
  return {
    started: contract.active_at !== null,
    ends_at: contract.ends_at ?? contract.next_payment_at,
    cancelled: contract.ends_at !== null,
    unpaid: contract.status === "unpaid",
    withdraw: days.length > 0,
    withdraw_until: days.includes(null) ? null : (days as string[]).sort().at(-1) ?? null,
  };
}

/** Until which day, as the dialog names it. The last one holds until noon of
 *  the next, German time (backend/contract_math.py in_time): then no day is
 *  named that is over for whoever reads it. */
export const dayToWithdraw = ({ withdraw_until }: RunningPlan, today: string = ownToday()): string | null =>
  withdraw_until !== null && withdraw_until >= today ? withdraw_until : null;

/** The closed beta let this account in, and nothing else would: its address
 *  is off the list then. */
export const losesBeta = (me: Me | null): boolean =>
  me ? accessOf(me) === "beta" && me.access?.gate === "on" && !me.billing?.enabled : CLOSED_BETA;

export type Asked =
  /** The account is gone, or goes by itself from here on. */
  | "gone"
  /** A plan runs that the page didn't know of, or has started since: only
   *  with a clear yes. */
  | RunningPlan
  /** Stripe or the sign-in service doesn't answer: nothing has begun. */
  | "notNow"
  /** No answer, or none of ours: it may have begun. Asked again, the server
   *  goes on with it or says that the account is gone. */
  | "noAnswer"
  | "failed";

/** Longer than the server takes for its own questions and its first steps. */
const ANSWER_MS = 60_000;

/** `plan`: what the dialog has said that ends with it. */
export async function deleteAccount({ plan, lang }: { plan: Pick<RunningPlan, "started"> | null; lang: Lang }): Promise<Asked> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), ANSWER_MS);
  try {
    // (`lang`: of the e-mail that says that the plan has ended. `started`: all
    // of the money was promised back; if the plan has started since, that is
    // asked first.)
    const yes = { confirm: true, end_plan: plan !== null, ...(plan?.started === false && { started: false }), lang: deEn(lang) };
    await ask("/me/delete", { ...post(yes), signal: stop.signal });
    return "gone";
  } catch (e) {
    if (!(e instanceof Refusal)) return "failed";
    switch (e.code) {
      case "account_deleted":
        return "gone";
      case "plan_running":
        return e.body?.params as RunningPlan;
      case "bad_gateway":
      case "clerk_unavailable":
        return "notNow";
      case "connection_lost":
      case "server_no_response":
        return "noAnswer";
      default:
        return "failed";
    }
  } finally {
    clearTimeout(timer);
  }
}
