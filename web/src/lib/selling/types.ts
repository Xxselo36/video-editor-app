/**
 * What the server answers about ordering, the contract and both forms while
 * billing is on (the docstrings of backend/orders_api.py, change_api.py,
 * contract_api.py and orders.py me_fields are the reference). Times are ISO
 * strings in UTC, days are German ones ("2026-12-30"), amounts cents: they
 * are worded with ./format.
 */
import type { PlanId } from "@/lib/account";
import type { DeEn } from "@/lib/i18n/deEn";

// ── the order page, the page of a change ─────────────────────────────

export type OrderKind = "new" | "upgrade" | "downgrade";
/** Words, or a link in them (hrefOf in ./orders makes its address). */
export type TextPart = string | { text: string; href: string };
export type TickKey = "start_now" | "exports" | "deletion";

/** The page as the server wrote it, in German: shown as it comes, in this
 *  order. `version` goes back with the click, so what was shown is what is
 *  ordered. */
export type OrderPage = {
  kind: OrderKind;
  plan: PlanId;
  lang: "de";
  title: string;
  steps: { lead: string; text: string };
  /** `label` "": the line below the others. */
  facts: { key: string; label: string; parts: TextPart[] }[];
  /** Every one has to be ticked, none is when the page opens; `note` is no
   *  part of what is agreed to. */
  ticks: { key: TickKey; title: string; text: string; note?: string }[];
  /** Below a tick that is missing. */
  tick_missing: string;
  /** Right above the button, nothing between them. */
  box: { title: string; lines: string[]; prices: string[] };
  button: string;
  under: string;
  version: string;
};

/** An order: a new contract or a change of plan.
 *    open    ordered, not paid; a change: the bank wants to be asked
 *    paid    the contract mail (`mail`) isn't out, so nothing has started
 *    booked  a smaller plan that starts with the next month (effective_at)
 *    done    started
 *    closed  over before it began, or undone */
export type Order = {
  id: string;
  kind: OrderKind;
  state: "open" | "paid" | "booked" | "done" | "closed";
  plan: PlanId;
  plan_name: string;
  /** A month of it, and what the click itself charges. */
  amount: number;
  due: number;
  currency: string;
  ordered_at: string;
  pay_until: string | null;
  effective_at: string | null;
  /** How the customer got the contract, null: not yet. */
  notice: "mail" | "pdf" | null;
  /** Where the mail with it is, null before there is one. "failed": it isn't
   *  out in a moment, though it is tried on and on. */
  mail: "queued" | "accepted" | "failed" | null;
  /** Of a paid one: it starts by then, or everything goes back. */
  start_by: string | null;
  /** Of a closed one: the cents that go back because it was paid and never
   *  started. */
  back: number | null;
  /** Stripe has just said that nobody has paid an open one. Without that it
   *  may be paid (Stripe doesn't answer us, the money is on its way): then
   *  nobody is told that it isn't, nor asked to pay. */
  unpaid: boolean;
  /** "Bestellt, noch nicht bezahlt" in the server's words, only for a new
   *  contract that is so (`unpaid`). */
  texts: { title: string; text: string; pay: string; other: string; note: string } | null;
};

/** Why the plan can't be changed now (change_blocked): cancelled; the month
 *  isn't paid; another change is under way; the contract mail isn't out; the
 *  days credited after a withdrawn change run first. */
export const BLOCKED = ["ending", "unpaid", "pending", "waiting", "credited"] as const;
export type Blocked = (typeof BLOCKED)[number];

/** What a click made: the order, and Stripe's page to go to (null: nothing is
 *  to be paid or approved there). */
export type Placed = { order: Order; url: string | null };

// ── the contract (GET /me) ───────────────────────────────────────────

/** A contract that can be had as a file (./orders saveContract). */
export type ContractFile = { order_id: string; label: string; ordered_at: string };

export type Contract = {
  order_id: string;
  /** The order its plan comes from now: the contract's own, or a change that
   *  has begun and wasn't withdrawn. */
  plan_order_id: string;
  plan: PlanId;
  plan_name: string;
  amount: number;
  currency: string;
  /** unpaid: the month is over and the next one's payment didn't go through. */
  status: "active" | "ending" | "unpaid";
  ordered_at: string;
  /** null: paid, not started yet (`order` says what it waits for). */
  active_at: string | null;
  next_payment_at: string | null;
  ends_at: string | null;
  /** Who bought it, for the forms. */
  name: string | null;
  email: string | null;
  /** A smaller plan is booked. `starts_at` null: the contract ends before. */
  change: {
    order_id: string;
    plan: PlanId;
    plan_name: string;
    amount: number;
    starts_at: string | null;
    minutes: number;
  } | null;
  /** A change of plan has begun, also if it was withdrawn again: the days
   *  belong to two plans, and the owner looks at a withdrawal of all of it. */
  changed: boolean;
  /** A withdrawal has arrived and the owner looks at it: of a change
   *  (`order_id`), or of the whole contract. `ends`: the contract only ends
   *  because of it, nobody has cancelled. */
  withdrawal: { order_id: string; received_at: string; ends: boolean } | null;
  /** What can still be withdrawn, newest first; `until` null: the days to do
   *  so haven't begun. */
  withdraw: { order_id: string; label: string; until: string | null }[];
  documents: ContractFile[];
};

/** What GET /me adds while billing is on. */
export type MeSelling = {
  /** Has clicked "Zahlungspflichtig bestellen" once (./waysOut). */
  legal_buttons: boolean;
  /** The order that isn't settled (open, paid), as Stripe says it stands; or,
   *  `closed`, one that ended by itself: a bigger plan nobody approved in time
   *  (named for three days), or what was paid and never started (`back`, for
   *  two weeks). */
  order: Order | null;
  /** The running contract, also one that hasn't started. */
  contract: Contract | null;
  /** Of every contract there ever was, newest first. */
  documents: ContractFile[];
  /** When new minutes come and how many; null: none do (after a
   *  cancellation, while a payment is open). */
  new_minutes: { at: string; minutes: number } | null;
};

// ── the sale (GET /billing/config) ───────────────────────────────────

/** What GET /billing/config adds while billing is on. */
export type ConfigSelling = {
  /** `reason`: why nothing can be ordered (backend/orders.py sale_problem). */
  sale: { open: boolean; reason: string | null };
  /** The lines of the price page, in German. */
  notes: { pay: string; countries: string; minutes: string };
  operator: { name: string; address: string; phone: string; hours: string; email: string };
  /** How long an order can be paid. */
  order_hours: number;
};

// ── cancelling and withdrawing ───────────────────────────────────────

/** What follows from a declaration: the page has a sentence for each.
 *    in_mail     signed out, always: it says nothing about any contract
 *    order_over  nobody had paid: over, nothing is owed
 *    ends        ends at `ends_at` (it may lie in the past)
 *    ends_latest the same at the latest: the owner looks at the reason
 *    refund      withdrawn: over now, `back` goes back
 *    change_undone  a booked smaller plan is off again; the plan there is
 *                goes on, or ends at `ends_at`
 *    check       the owner looks at it and writes
 *    none        no contract */
export const EFFECTS = [
  "order_over",
  "ends",
  "ends_latest",
  "refund",
  "change_undone",
  "check",
  "none",
  "in_mail",
] as const;
export type Effect = (typeof EFFECTS)[number];

export type CancelForm = {
  name: string;
  email: string;
  type: "ordinary" | "extraordinary";
  /** Only, and always, for an extraordinary one. */
  reason?: string;
  /** "soon", or the day it should end ("2027-01-31", from today on: ./format
   *  wishedFrom). */
  end: string;
  /** The receipt's, too. */
  lang: DeEn;
  token: string;
};

export type WithdrawForm = {
  /** May be missing when signed in. */
  name?: string;
  email: string;
  /** Which of the account's orders (Contract.withdraw); without one the newest
   *  that can be. */
  order?: string;
  /** The receipt's, too. */
  lang: DeEn;
  token: string;
};

/** What was declared, and what follows from it. */
export type Declared = {
  kind: "cancel" | "withdraw";
  received_at: string;
  /** For the receipt as a PDF (./forms receiptUrl). */
  receipt: string;
  declared: {
    name: string | null;
    email: string;
    contract: string;
    type: CancelForm["type"] | null;
    reason: string | null;
    /** "soon" or a day; null for a withdrawal. */
    end: string | null;
  };
  effect: {
    code: Effect;
    ends_at: string | null;
    /** Of `price`, `kept` for `days` of `month_days`. */
    back: number | null;
    kept: number | null;
    price: number | null;
    days: number | null;
    month_days: number | null;
    currency: string | null;
    /** It ends with a later month than the paid one: until then it is still
     *  charged. */
    later: boolean | null;
    /** order_over: somebody may have paid a moment ago (then all of it comes
     *  back); false: nothing was paid. */
    unsure: boolean | null;
    /** ends: paid, and the plan hasn't started. It does by then, or all of the
     *  money comes back. */
    start_by: string | null;
  };
};

// ── the terms ────────────────────────────────────────────────────────

/** A heading, a paragraph, an entry of a list; "break" is a new page in the
 *  PDF and nothing on the screen. */
export type TermsBlock = ["h1" | "h2" | "h3" | "p" | "li", string] | ["break"];
/** `key`: the section's anchor on /terms ("widerruf"); the first block is its
 *  title. `version`: the day they last changed ("2026-12-22"). */
export type Terms = { version: string; sections: { key: string; title: string; blocks: TermsBlock[] }[] };
