/**
 * What the owner's routes answer (GET /admin/…, backend/admin_api.py: its
 * docstrings are the reference), as far as the dashboard shows it. Times
 * are ISO strings in UTC, amounts US dollars (a contract's: cents). A block
 * of the overview that couldn't be read is null and named in `unavailable`.
 */
import type { PlanId } from "@/lib/account";
import type { CancelForm, Effect, WithdrawForm } from "@/lib/selling/types";

export type Switch = "off" | "shadow" | "on";

/** The windows' sums: `providers` is everything (Groq, Claude, Modal),
 *  `owner` and `tests` are parts of it, `railway_est` is in no sum. */
export type CostWindow = { providers: number; railway_est: number; owner: number; tests: number };

export type Costs = {
  today: CostWindow;
  last_24h: CostWindow;
  last_7d: CostWindow;
  last_30d: CostWindow;
  /** 30 days per stage, the largest first (analyze, render, span, spec_render). */
  by_stage_30d: { stage: string; providers: number }[];
  /** The last 30 local days, oldest first; `date` is YYYY-MM-DD. */
  daily: { date: string; providers: number }[];
  /** The first booking of all; before it nothing was counted. */
  ledger_since: string | null;
  /** Our estimate of this calendar month (UTC) at Modal and the limit there,
   *  as far as we know it; null: not watched. (A server from before it sends
   *  none.) */
  modal_month?: { usd: number; limit_usd: number } | null;
};

export type Guard = {
  /** The cost brake per account (CLEO_COST_GUARD). */
  mode: Switch | null;
  /** The emergency brake for everyone: what its sum says, whatever the mode. */
  breaker: {
    state: "open" | "uploads" | "all" | null;
    /** 24 hours without the owner's and the cost tests' spend. */
    usd_24h: number | null;
    /** null: switched off. */
    level_usd: number | null;
  };
  /** At half a limit or more, those at one included. */
  users_over_half: number | null;
  users_at_limit: number | null;
  shadow_refusals_24h: number | null;
};

/** The overview's blocks: each one can be missing (null) on its own. */
export type Blocks = {
  switches: { auth: "clerk" | "test" | "off"; access_gate: Switch | null; cost_guard: Switch | null; billing: string };
  identity: { source: "clerk" | "test" | "none"; owner_configured: boolean; lookup_failures_1h: number };
  costs: Costs;
  guard: Guard;
  access: { gate: Switch | null; shadow_refusals_24h: number; shadow_by_code_24h: { code: string; count: number }[] };
  jobs: { running: number; queued: number; failed_24h: number; ours_24h: number };
  beta: { active: number; pending: number };
  users: { total: number; with_access: number };
};
export type BlockName = keyof Blocks;

export type Warning = { code: string; level: "danger" | "warn"; count?: number; detail?: string };

export type Overview = { [K in BlockName]: Blocks[K] | null } & {
  as_of: string;
  warnings: Warning[];
  revenue: { enabled: boolean; reason?: string };
  /** Only while billing is on: how many cases wait and since when, and how
   *  many declarations that fit nobody we know. */
  contracts?: { open: number; oldest_at: string | null; strangers: number } | null;
  /** Only while there is a key of Stripe's. */
  sale?: Sale | null;
  unavailable: string[];
};

/** Can plans be ordered, and by whom?
 *    missing  `missing` says what has to be done first
 *    ready    nobody but the owner and his testers sees plans; he can start
 *    open     for everybody
 *    paused   nobody can order; contracts go on
 *    test     a key of Stripe's sandbox: for testers, without real money
 *  (backend/orders.py sale_block; ./contracts setSale) */
export type Sale = {
  mode: "live" | "test";
  state: "missing" | "ready" | "open" | "paused" | "test";
  /** He has started it: with something missing it stands still. */
  started: boolean;
  missing: SaleMissing[];
  /** Worth doing, and nothing waits for it. */
  hints?: SaleHint[];
  /** Since when it is open or paused. */
  since: string | null;
};
/** mail_read: the mail service's key may only send, so nobody hears of a
 *  contract that came back. */
export const SALE_HINTS = ["mail_read"] as const;
export type SaleHint = (typeof SALE_HINTS)[number];
/** Ours first, then what only a person can do at Stripe (stripe_managed:
 *  Managed Payments isn't switched on; stripe_terms: the address of the terms
 *  is missing there; stripe_account: Stripe hasn't activated the account;
 *  stripe_key, stripe_rights: it refuses the key; stripe_other: the key's
 *  account isn't the one our customers are in) and what the server is at. */
export const SALE_MISSING = [
  "operator",
  "mail",
  "rules",
  "terms",
  "stripe_setting_up",
  "stripe_key",
  "stripe_other",
  "stripe_rights",
  "stripe_managed",
  "stripe_terms",
  "stripe_account",
  "stripe_page",
  "stripe_prices",
  "stripe_webhook",
  "stripe_settings",
  "price_missing",
  "price_unknown",
  "price_tax",
  "price_currency",
  "price_interval",
] as const;
export type SaleMissing = (typeof SALE_MISSING)[number];

export type BetaStatus = "active" | "pending" | "expired" | "removed";
export type BetaEmail = {
  email: string;
  status: BetaStatus;
  added_at: string | null;
  /** The first sign-in with it: its months start then. */
  activated_at: string | null;
  removed_at: string | null;
  /** When its months end (null before the first sign-in). */
  until: string | null;
};
export type BetaList = {
  as_of: string;
  /** Newest added first, removed and expired ones included. */
  emails: BetaEmail[];
  counts: Record<BetaStatus, number>;
};

/** An account in the lists; null where a video has none (anonymous). */
export type Owner = { id: string; email: string | null } | null;

export type RunningJob = {
  id: string;
  owner: Owner;
  kind: "analysis" | "render";
  /** In line, not at work yet. */
  waiting: boolean;
  progress: number;
  queue_position: number | null;
  /** Of the work, or of the wait. */
  age_s: number | null;
  video_minutes: number | null;
  output_minutes: number | null;
  test: boolean;
};
export type RunningJobs = {
  as_of: string;
  /** At most `limit` of them; `total` counts all. */
  jobs: RunningJob[];
  total: number;
  counts: { analysis: number; render: number; waiting: number };
};

export type Fault = "ours" | "file" | "account";
export type FailureGroup = {
  code: string;
  kind: "analysis" | "render";
  fault: Fault;
  count: number;
  last_at: string | null;
  last_owner: Owner;
};
export type Failures = {
  as_of: string;
  counts: { "24h": Record<Fault | "total", number>; "7d": Record<Fault | "total", number> };
  /** The last 24 hours per code and kind, the most frequent first. */
  groups_24h: FailureGroup[];
};

export type AccessSource = "owner" | "plan" | "beta";
export type UserRow = {
  id: string;
  email: string | null;
  email_verified: boolean | null;
  created_at: string | null;
  /** Written at most once an hour. */
  last_seen_at: string | null;
  /** What grants access; empty: nothing does. */
  access: { sources: AccessSource[] };
  /** Its deletion has begun: nobody can use it, and the rest goes by itself. */
  deleting: boolean;
  /** Of the running period; null without anything that grants minutes. */
  minutes: { unlimited: boolean; used_seconds: number | null; limit_seconds: number | null } | null;
  usd: { today: number; last_24h: number; last_7d: number; last_30d: number };
  /** The cost limits (null: none, as the owner) and how much of them is
   *  used, in percent: the spend of every account of one approved address. */
  budget: {
    day_usd: number | null;
    month_usd: number | null;
    day_pct: number | null;
    month_pct: number | null;
    /** Until when the cost brake holds the account back (at a budget or a
     *  ceiling, so under 100 % too); null: it doesn't. */
    limited_until?: string | number | null;
  };
  jobs: { total: number | null; running: number | null; failed_7d: number | null };
  /** In a search only: who bought with it, null without an order. */
  buyer?: Buyer | null;
};
export type UserFilter = "all" | "plan" | "beta" | "none";
export type Users = {
  as_of: string;
  /** The most expensive 30 days first, at most the asked number of rows. */
  users: UserRow[];
  /** Accounts the filter matches. */
  total: number;
  /** Of all of them; in a search, of those it finds. */
  counts: Record<UserFilter | "owner", number>;
};

/** POST /admin/beta: how many, and what became of each address by its place
 *  in the request. */
export type ApproveResult = "added" | "reactivated" | "already" | "invalid";

// ── contracts, only while billing is on (./contracts) ────────────────

/** Why something is on the list; OPERATIONS.md says of each what happened
 *  and what to do. */
export const NEEDS = [
  "signed_out",
  "late",
  "after_change",
  "several",
  "similar",
  "no_contract",
  "extraordinary",
  "change_withdrawn",
  "refund_failed",
  "stripe_failed",
  "mail_failed",
  "mail_held",
  "not_unlocked",
  "order_lost",
  "foreign_refund",
  "dispute_lost",
  "sign_in_gone",
  "outside_change",
  "charged_after_end",
  "invoice_open",
  "guard_stopped",
  "portal_open",
  "price_wrong",
  "stripe_broken",
] as const;
export type Need = (typeof NEEDS)[number];

/** The buttons of a case:
 *    withdraw_now  the whole contract is withdrawn after all, money back
 *    end_now       it ends today, with as much money back as named
 *    undo_change   the old plan holds again
 *    assign        it is about this contract, from the day it arrived
 *    retry         what failed, once more
 *    dismiss       seen, nothing more to do */
export const CASE_ACTIONS = ["withdraw_now", "end_now", "undo_change", "assign", "retry", "dismiss"] as const;
export type CaseAction = (typeof CASE_ACTIONS)[number];

/** Whose contract it is. */
export type Buyer = { name: string | null; email: string | null };

/** In cents: `back` of what was paid, `kept` for `days` of `month_days`. */
export type Proposal = {
  back: number;
  kept: number;
  days: number;
  month_days?: number | null;
  paid?: number;
  price?: number;
  /** undo_change: the plan that holds again, for this many days first; end_now
   *  of a change that never started: the plan that goes on. */
  plan?: PlanId;
  credit_days?: number;
  currency?: string;
};

export type Case = {
  id: string;
  /** What somebody declared, or something the server noticed itself. */
  kind: "cancel" | "withdraw" | "case";
  /** null: it went through by itself (only in "recent"). */
  needs: Need | null;
  via: "account" | "web" | "owner" | "system";
  received_at: string;
  user_id: string | null;
  order_id: string | null;
  /** As somebody typed them; `buyer`: as they stand in the contract. */
  name: string | null;
  email: string | null;
  buyer: Buyer | null;
  /** "CleoCuts Pro, bestellt am 16. Dezember 2026" */
  contract: string | null;
  plan: PlanId | null;
  ends_at: string | null;
  ended_at: string | null;
  declared: { type: CancelForm["type"] | null; reason: string | null; end: string | null } | null;
  effect: Effect | null;
  /** new: something is still to be done at Stripe. */
  state: "new" | "applied";
  refund: {
    state: "waiting" | "planned" | "sending" | "pending" | "done" | "covered" | "failed";
    amount: number;
    currency: string;
    failure: string | null;
  } | null;
  /** Paid and not started: by then it does, or all of it goes back. */
  start_by: string | null;
  /** What was paid or given back past us. */
  amount: number | null;
  why: string | null;
  /** The receipt wasn't sent: too many to this address today. */
  receipt_held: boolean;
  /** What withdraw_now, end_now or undo_change comes to; null: only Stripe can
   *  say (then the owner does it there). */
  proposal: Proposal | null;
  /** None once it is dealt with. */
  actions: CaseAction[];
  /** Which contracts withdraw_now can be about, and what each comes to; or
   *  assign (without an amount). */
  orders: { order_id: string; label: string; user_id: string; buyer: Buyer | null; proposal: Proposal | null }[];
  handled_at: string | null;
  /** The id of the owner's account, or "system". */
  handled_by: string | null;
  note: string | null;
};

/** The oldest case first; what fits nobody we know comes last and is counted
 *  as `strangers`. "recent": the last 90 days, the newest first. */
export type Cases = { as_of: string; cases: Case[]; open: number; strangers: number };

/** A declaration that came by letter, by e-mail or through Link's support:
 *  what counts is the day it arrived ("2026-12-22"). */
export type Entered = { received_on: string } & (({ kind: "cancel" } & CancelForm) | ({ kind: "withdraw" } & WithdrawForm));

/** Minutes given back, in the month that runs or in the next paid one. */
export type MinuteCredit = {
  id: string;
  minutes: number;
  period: "now" | "next";
  reason: string;
  created_at: string;
  applied_at: string | null;
};

/** How much went; `done` false: the rest goes by itself (UserRow `deleting`). */
export type AccountGone = { done: boolean; subscriptions: number; projects: number; uploads: number };
