/**
 * The owner's routes for contracts, minutes given back and deleting an
 * account (backend/admin_contracts.py, admin_credits.py, admin_accounts.py).
 * They are there while billing is on, deleting an account always. Unlike
 * ./api a refusal keeps its code and field (a Refusal of lib/selling):
 * conflict (somebody was faster, or it can't be done), sign_in_back (nothing
 * to end: the customer can sign in again), invalid_payload with `field`,
 * bad_gateway or clerk_unavailable (Stripe or Clerk doesn't answer, nothing
 * was done). Addresses go in the body, never in a URL.
 */
import type { ApiInit } from "@/lib/api";
import { refreshMe } from "@/lib/account";
import { ask, post, Refusal } from "@/lib/selling/ask";
import type { Declared } from "@/lib/selling/types";
import { serverNow } from "@/lib/serverClock";
import type { AccountGone, Case, CaseAction, Cases, Entered, MinuteCredit, Sale } from "./types";

async function owner<T>(path: string, init?: ApiInit): Promise<T> {
  try {
    return await ask<T>(path, init);
  } catch (e) {
    // Not the owner any more, as for every route of theirs (./api).
    if (e instanceof Refusal && e.status === 404) void refreshMe();
    throw e;
  }
}

/** The list, dated here: the answer doesn't say when it was made. */
export async function getCases(view: "open" | "recent", signal?: AbortSignal): Promise<Cases> {
  const got = await owner<Omit<Cases, "as_of">>(`/admin/contracts?view=${view}`, { signal });
  if (!Array.isArray(got.cases)) throw new Error("admin: unknown answer");
  return { ...got, as_of: new Date(serverNow()).toISOString() };
}

/** How a case stands, when the answer to a button got lost. null: that can't
 *  be had either. */
export async function caseNow(id: string): Promise<Case | null> {
  try {
    return (await getCases("recent")).cases.find((c) => c.id === id) ?? null;
  } catch {
    return null;
  }
}

/** Fits nobody we know, and anybody can have filled in the form: such a case
 *  doesn't wait for the owner, it stands apart (Cases `strangers`). */
export const isStranger = (c: Case): boolean => c.needs === "no_contract" && c.via === "web";

/** One of the case's `actions`; the case as it is then. `order_id`: which
 *  contract withdraw_now is about; `amount`: the cents end_now gives back
 *  (without it none, or all if the plan never started). A retry that fails
 *  again leaves the case open (`handled_at` null), or a new one takes its
 *  place (a refund's, a mail's). */
export const act = (id: string, action: CaseAction, more: { order_id?: string; amount?: number; note?: string } = {}) =>
  owner<Case>("/admin/contracts/act", post({ id, action, ...more }));

/** Enter a letter or an e-mail as if it had been sent with the form that day. */
export const enterDeclaration = (it: Entered) => owner<Declared>("/admin/contracts/enter", post(it));

/** Start the sale for everybody, pause it or go on with it. conflict with
 *  `missing`: that has to be done first. */
export const setSale = (open: boolean) => owner<Sale>("/admin/sale", post({ open }));

/** All credits of the account. no_contract: it has no plan whose month they
 *  could count in. `token`, here and below: newToken() of the open form, so
 *  what is sent twice is given once. */
export const giveMinutes = async (user_id: string, minutes: number, period: MinuteCredit["period"], reason: string, token: string) =>
  (await owner<{ credits: MinuteCredit[] }>("/admin/credits/minutes", post({ user_id, minutes, period, reason, token }))).credits;

/** One export more for a video; how many it has left (null: no limit holds). */
export const giveExport = async (job_id: string, token: string) =>
  (await owner<{ exports_left: number | null }>("/admin/credits/export", post({ job_id, token }))).exports_left;

/** End the account's subscription, then delete it with everything in it. It
 *  can't be taken back: whoever calls this has asked first. */
export const deleteAccount = (user_id: string) =>
  owner<AccountGone>("/admin/accounts/delete", post({ user_id, confirm: true }));
