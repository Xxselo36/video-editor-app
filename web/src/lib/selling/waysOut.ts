/**
 * Who sees "Verträge hier kündigen" and "Vertrag widerrufen" in the footer,
 * the account and the settings. The law wants both easy to find for whoever
 * may have a contract, and nobody who never ordered should think they have
 * one:
 *
 *   billing off                                neither
 *   the server hasn't said whether it's on     who has ordered both, else
 *                                              neither
 *   it can't be asked, in a build that sells   as if it had said yes
 *   only testers can order (testers_only)      as signed in, else neither
 *   not signed in                              both
 *   signed in, never ordered                   neither
 *   signed in, has ordered (legal_buttons)     both
 *   signed in, GET /me can't be read           both
 *
 * Withdrawing is a button while something can still be withdrawn and in
 * doubt; after the last day a plain link in the footer, and none in the
 * account. The server's answer decides; the build's word (BILLING_COPY)
 * counts only while there is none to be had, as on the forms themselves.
 * Nor is there any when it takes too long (useLate).
 */
import { useEffect, useState } from "react";
import {
  BILLING_COPY,
  toMs,
  useAuthState,
  useBillingConfig,
  useBillingLoadFailed,
  useMe,
  type BillingConfig,
  type Me,
  type MeState,
} from "@/lib/account";
import type { AuthState } from "@/lib/auth";
import { serverNow } from "@/lib/serverClock";

export type WaysOut = { cancel: boolean; withdraw: "button" | "link" | null };

const NEITHER: WaysOut = { cancel: false, withdraw: null };
const BOTH: WaysOut = { cancel: true, withdraw: "button" };

/** Longer than anybody has to withdraw a contract that is over: 14 days, and
 *  the next working day after holidays. */
const PAST_WITHDRAWING_MS = 21 * 86_400_000;

type Sale = Pick<BillingConfig, "enabled" | "testers_only">;

/** What the server says of the sale, or the build where it can't be asked. */
export const saleOrBuild = (config: Sale | null, failed: boolean, copy: boolean = BILLING_COPY): Sale | null =>
  config ?? (failed && copy ? { enabled: true, testers_only: false } : null);

export function waysOut(
  config: Sale | null,
  auth: Pick<AuthState, "loaded" | "failed" | "signedIn">,
  { status, me, again }: MeState,
  now: number = serverNow(),
): WaysOut {
  if (config ? !config.enabled : !(auth.signedIn && me?.legal_buttons)) return NEITHER;
  // (A sign-in that can't load, blocked or offline, leaves nobody signed in.)
  if (!auth.signedIn) return config?.testers_only || !(auth.loaded || auth.failed) ? NEITHER : BOTH;
  if (!me && status !== "error" && !again) return NEITHER; // it is on its way
  if (me?.legal_buttons === undefined) return config?.testers_only ? NEITHER : BOTH;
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

const PATIENCE_MS = 4_000;

/** Have the answers taken too long since this came up? A server that hangs
 *  must not keep anybody from the way out, nor from the form behind it
 *  (features/contract/FormRoute): from then on it can't be asked. */
export function useLate(): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    const id = setTimeout(() => setLate(true), PATIENCE_MS);
    return () => clearTimeout(id);
  }, []);
  return late;
}

export function useWaysOut(): WaysOut {
  const sale = useBillingConfig();
  const failed = useBillingLoadFailed();
  const auth = useAuthState();
  const account = useMe();
  const late = useLate();
  return waysOut(
    saleOrBuild(sale, failed || late),
    { ...auth, failed: auth.failed || late },
    late && !account.me ? { ...account, status: "error" } : account,
  );
}
