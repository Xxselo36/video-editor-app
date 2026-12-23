/**
 * Who sees "Verträge hier kündigen" and "Vertrag widerrufen" in the footer,
 * the account and the settings. The law wants both easy to find for whoever
 * may have a contract, and nobody who never ordered should think they have
 * one:
 *
 *   billing off, or the server hasn't said     neither
 *   only testers can order (testers_only)      as signed in, else neither
 *   not signed in                              both
 *   signed in, never ordered                   neither
 *   signed in, has ordered (legal_buttons)     both
 *   signed in, GET /me can't be read           both
 *
 * Withdrawing is a button while something can still be withdrawn and in
 * doubt; after the last day a plain link in the footer, and none in the
 * account. The server's answer decides, never the build (BILLING_COPY).
 */
import { toMs, useAuthState, useBillingConfig, useMe, type BillingConfig, type Me, type MeState } from "@/lib/account";
import type { AuthState } from "@/lib/auth";

export type WaysOut = { cancel: boolean; withdraw: "button" | "link" | null };

const NEITHER: WaysOut = { cancel: false, withdraw: null };
const BOTH: WaysOut = { cancel: true, withdraw: "button" };

/** Longer than anybody has to withdraw a contract that is over: 14 days, and
 *  the next working day after holidays. */
const PAST_WITHDRAWING_MS = 21 * 86_400_000;

export function waysOut(
  config: Pick<BillingConfig, "enabled" | "testers_only"> | null,
  auth: Pick<AuthState, "loaded" | "failed" | "signedIn">,
  { status, me }: MeState,
  now: number = Date.now(),
): WaysOut {
  if (!config?.enabled) return NEITHER;
  // (A sign-in that can't load, blocked or offline, leaves nobody signed in.)
  if (!auth.signedIn) return config.testers_only || !(auth.loaded || auth.failed) ? NEITHER : BOTH;
  if (!me && status !== "error") return NEITHER; // it is on its way
  if (me?.legal_buttons === undefined) return config.testers_only ? NEITHER : BOTH;
  if (!me.legal_buttons) return NEITHER;
  return { cancel: true, withdraw: canWithdraw(me, now) ? "button" : "link" };
}

function canWithdraw(me: Me, now: number): boolean {
  // (A change that lapsed is still named for some days: nothing was ordered.)
  if (me.order && me.order.state !== "closed") return true;
  if (me.contract) return me.contract.withdraw.length > 0;
  // Nothing runs: an order that was never paid, or a contract that is over.
  // The server names no last day for either.
  const newest = toMs(me.documents?.[0]?.ordered_at);
  return newest === null || now - newest < PAST_WITHDRAWING_MS;
}

export function useWaysOut(): WaysOut {
  return waysOut(useBillingConfig(), useAuthState(), useMe());
}
