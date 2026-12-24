/**
 * A case of the contracts' list in words: what happened, what to do and what
 * it comes to, with its buttons (viewOf); what is asked before money moves
 * (questionOf); what is said afterwards (doneOf), or when the server refuses
 * (refusalOf); one line for what was (recentOf). The kinds are the server's
 * (./types NEEDS, what each means: OPERATIONS.md), the buttons only those it
 * names in `actions`. The sections draw it (./sections/Contracts,
 * ./sections/ContractCase).
 *
 * A sentence claims nothing the answer doesn't say: a contract that is over
 * doesn't "end on" a day, and a missing amount moves no money.
 */
import {
  ArrowLeftRight,
  BanknoteArrowUp,
  BanknoteX,
  CalendarClock,
  CalendarX2,
  CircleQuestionMark,
  Gauge,
  Landmark,
  Layers,
  Link2,
  Mail,
  MailX,
  SearchX,
  Settings2,
  Tag,
  TriangleAlert,
  Undo2,
  UserSearch,
  UserX,
  type LucideIcon,
} from "lucide-react";
import { translate } from "@/i18n";
import { PLAN_ORDER, planName, type PlanId } from "@/lib/account";
import { plural } from "@/lib/i18n/plural";
import { Refusal, refusedWith } from "@/lib/selling/ask";
import { contractDayShort, contractToday, contractUntil, fmtCents, unbroken } from "@/lib/selling/format";
import type { DashLang } from "./entry";
import { day, moment, ms } from "./format";
import type { AdminKey, Say } from "./messages";
import type { Buyer, Case, CaseAction, Need, Proposal, UserRow } from "./types";

export type Words = { t: Say; lang: DashLang; /** When the list was made. */ now: number };

/** A sentence; each {name} of `bold` is still in it, for an amount that
 *  stands out. */
export type Line = { text: string; bold?: Record<string, string> };

/** What a button does: one of the case's actions, or here in the page. */
export type CaseButton = { does: CaseAction | "write" | "minutes"; label: string; /** It opens the question first. */ asks?: boolean };

/** One of several contracts the declaration fits; `amount`: what it comes to,
 *  or which it is. */
export type Choice = { id: string; label: string; amount: string };

export type CaseView = {
  icon: LucideIcon;
  tone: "warn" | "danger" | "plain";
  title: string;
  facts: string[];
  /** The reason somebody gave, as they typed it. */
  quote: string | null;
  lines: Line[];
  deadline: { text: string; soon: boolean } | null;
  choices: Choice[];
  /** The recommended one first, unless there is none (`recommended`). */
  buttons: CaseButton[];
  recommended: boolean;
};

const DAY = 86_400_000;
/** Money of a withdrawal has to be back this long after it arrived (§ 357
 *  BGB); from a week before that day on it stands out. */
const PAY_BACK = 14 * DAY;
const SOON = 7 * DAY;

const LOOKS: Record<Need, [LucideIcon, CaseView["tone"]]> = {
  signed_out: [Undo2, "warn"],
  late: [Undo2, "warn"],
  after_change: [Undo2, "warn"],
  several: [Layers, "warn"],
  similar: [UserSearch, "warn"],
  no_contract: [CircleQuestionMark, "plain"],
  extraordinary: [CalendarX2, "warn"],
  change_withdrawn: [ArrowLeftRight, "warn"],
  refund_failed: [BanknoteX, "danger"],
  stripe_failed: [TriangleAlert, "danger"],
  mail_failed: [MailX, "danger"],
  mail_held: [Mail, "plain"],
  not_unlocked: [CalendarClock, "danger"],
  order_lost: [SearchX, "danger"],
  foreign_refund: [BanknoteArrowUp, "warn"],
  dispute_lost: [Landmark, "warn"],
  sign_in_gone: [UserX, "danger"],
  outside_change: [ArrowLeftRight, "plain"],
  charged_after_end: [BanknoteArrowUp, "plain"],
  invoice_open: [Link2, "warn"],
  guard_stopped: [Gauge, "danger"],
  portal_open: [Settings2, "danger"],
  price_wrong: [Tag, "danger"],
  stripe_broken: [TriangleAlert, "danger"],
};
/** One this page doesn't know yet. */
const UNKNOWN: (typeof LOOKS)[Need] = [CircleQuestionMark, "plain"];

export const daysText = (count: number, { t, lang }: Pick<Words, "t" | "lang">) =>
  t(plural<AdminKey>(lang, count, { one: "c.days.one", other: "c.days.other" }), { count });

const has = (c: Case, action: CaseAction) => c.actions.includes(action);

/** Has the contract ended? */
export function isOver(c: Case, now: number): boolean {
  return [c.ended_at, c.ends_at].some((iso) => {
    const at = ms(iso);
    return at !== null && at <= now;
  });
}

/** Declared while the running month wasn't paid: end_now ends the contract
 *  before anybody has to pay for it, and `proposal` is what was charged for
 *  it since (all of it goes back by itself). */
const unpaidMonth = (c: Case) => has(c, "end_now") && c.needs !== "not_unlocked" && c.proposal !== null && !c.proposal.month_days;

/** Which of the contracts it fits, or may fit, a declaration is about: the
 *  picked one, else the first. (The other cases know theirs.) */
export const orderOf = (c: Case, picked?: string) =>
  c.needs === "several" || c.needs === "similar" ? (c.orders.find((o) => o.order_id === picked) ?? c.orders[0]) : undefined;

/** What a button comes to; null: the server can't say. */
export function sumOf(c: Case, action: CaseAction, picked?: string): Proposal | null {
  if (action !== "withdraw_now") return c.proposal;
  if (c.needs === "several") return orderOf(c, picked)?.proposal ?? null;
  return unpaidMonth(c) ? (c.orders.length === 1 ? c.orders[0].proposal : null) : c.proposal;
}

const same = (a: string | null, b: string | null) => (a ?? "").trim().replace(/\s+/g, " ").toLowerCase() === (b ?? "").trim().replace(/\s+/g, " ").toLowerCase();

/** Who stands in the contract: the name, and the address if it isn't the one
 *  that was typed. */
const inContract = (buyer: Buyer | null, c: Case) =>
  [buyer?.name, buyer?.name && same(buyer.email, c.email) ? null : buyer?.email].filter(Boolean).join(", ") || "–";

/** Whose contract an account has that the owner looked for, as far as its
 *  address doesn't say it; null: there is nothing to add. */
export function boughtAs({ email, buyer }: Pick<UserRow, "email" | "buyer">, t: Say): string | null {
  const other = buyer?.email && !same(buyer.email, email) ? buyer.email : null;
  if (buyer?.name) return t("c.buyer", { buyer: [buyer.name, other].filter(Boolean).join(", ") });
  return other && t("users.orderedWith", { email: other });
}

function factsOf(c: Case, words: Words, at = true): string[] {
  const { t, lang, now } = words;
  const received = ms(c.received_at);
  // The sentence names the buyer already.
  const named = c.needs === "signed_out" || c.needs === "several";
  const other = c.buyer && !named && ((c.buyer.name && c.name && !same(c.buyer.name, c.name)) || (c.buyer.email && c.email && !same(c.buyer.email, c.email)));
  return [
    c.name,
    c.email,
    c.needs === "price_wrong" ? null : planName(c.plan),
    other ? t("c.buyer", { buyer: inContract(c.buyer, c) }) : null,
    at && received !== null ? moment(received, now, t, lang) : null,
  ].filter((x): x is string => Boolean(x));
}

/** The last day the money can go back, 14 after the German day the withdrawal
 *  came in. Counted in days: 14 times 24 hours are another one in the two
 *  weeks before the clocks change. */
const payBackBy = (received: number): string => new Date(Date.parse(contractToday(received)) + PAY_BACK).toISOString();

/** When the contract ends, to the minute: what the owner writes to the person
 *  is read as it stands. */
const endOf = ({ ends_at }: Case, lang: DashLang): string => contractUntil(ends_at, lang, (key, vars) => translate(lang, key, vars));

export function viewOf(c: Case, words: Words, picked?: string): CaseView {
  const { t, lang, now } = words;
  const [icon, tone] = c.needs && Object.hasOwn(LOOKS, c.needs) ? LOOKS[c.needs] : UNKNOWN;
  const date = contractDayShort(c.ends_at, lang);
  const over = isOver(c, now);
  const plan = planName(c.plan);
  // (Of several contracts one may be settled since: then it isn't a choice.)
  const several = c.needs === "several" && (c.kind !== "withdraw" || c.orders.length > 1);
  const buyer = inContract(orderOf(c)?.buyer ?? c.buyer, c);
  const cents = (n: number | null | undefined) => fmtCents(n ?? 0, lang);

  const lines: Line[] = [];
  const buttons: (CaseButton | null)[] = [];
  let title = "";
  let choices: Choice[] = [];
  let withDeadline = false;
  let recommended = true;
  let look: CaseView["icon"] = icon;
  let paint: CaseView["tone"] = tone;

  const say = (key: AdminKey, vars?: Record<string, string | number>, bold?: Line["bold"]) => lines.push({ text: t(key, vars), bold });
  const dismiss = (key: AdminKey, asks = false): CaseButton | null => (has(c, "dismiss") ? { does: "dismiss", label: t(key, { date }), asks } : null);
  /** Nothing to do: it ends by itself. */
  const letItEnd = () => dismiss(over || !date ? "c.do.seen" : "c.do.monthEnd");
  const does = (action: CaseAction, label: string, asks = false): CaseButton | null => (has(c, action) ? { does: action, label, asks } : null);
  /** Not a question about an answer that is owed any more. */
  const settledOnly = () => {
    recommended = false;
    buttons.push(dismiss("c.do.settled"));
  };
  const nothing = () => dismiss("c.do.nothing", true);
  /** The money button of a withdrawal: it names its amount. */
  const giveBack = (sum: Proposal | null) =>
    sum && does("withdraw_now", sum.back > 0 ? t("c.do.back", { amount: cents(sum.back) }) : t("c.do.end"), true);
  const moneyLine = (sum: Proposal, plain = false) => {
    const bold = { back: cents(sum.back), kept: cents(sum.kept) };
    if (!sum.kept) say("c.moneyAll", undefined, { back: bold.back });
    else if (plain) say("c.moneyPlain", undefined, bold);
    else say("c.money", { days: daysText(sum.days, words) }, bold);
  };
  /** Ends the month nobody has paid yet; what was charged for it since goes
   *  back whole. */
  const endUnpaid = (several: boolean) => {
    const back = c.proposal?.back ?? 0;
    if (several) say("c.several.cancel.open", { buyer });
    else if (back > 0) say("c.signed_out.cancel.paid", { buyer }, { back: cents(back) });
    else say("c.signed_out.cancel.body", { buyer });
    buttons.push(does("end_now", t("c.do.endNow"), true));
  };

  const withdrawal = (heading: AdminKey, body: () => void, plain = false) => {
    title = t(heading);
    if (unpaidMonth(c)) {
      const sum = sumOf(c, "withdraw_now", picked);
      endUnpaid(several);
      buttons.push(sum && sum.back > 0 ? giveBack(sum) : null, nothing());
    } else if (c.needs === "late" || !has(c, "withdraw_now")) {
      const sum = c.proposal;
      say(over || !date ? "c.late.over" : "c.late.body", { date: endOf(c, lang) });
      buttons.push(nothing(), sum && sum.back > 0 ? does(has(c, "withdraw_now") ? "withdraw_now" : "end_now", t("c.do.backAnyway"), true) : null);
    } else {
      const sum = sumOf(c, "withdraw_now", picked);
      body();
      if (several) choices = c.orders.map((o) => ({ id: o.order_id, label: unbroken(o.label), amount: o.proposal ? t("c.done.back", { amount: cents(o.proposal.back) }) : "" }));
      else if (sum) moneyLine(sum, plain);
      if (!sum) {
        say("c.noNumbers");
        recommended = false;
      }
      withDeadline = true;
      buttons.push(giveBack(sum), nothing());
    }
  };

  switch (c.needs) {
    case "signed_out":
    case "several":
      if (c.kind === "withdraw") {
        withdrawal(several ? "c.several" : "c.signed_out.withdraw", () =>
          several ? say("c.several.withdraw.body", { count: c.orders.length }) : say("c.signed_out.withdraw.body", { buyer }),
        );
      } else {
        title = t(c.needs === "several" ? "c.several" : "c.signed_out.cancel");
        if (has(c, "end_now")) {
          look = CalendarX2;
          endUnpaid(c.needs === "several");
          buttons.push(letItEnd());
        } else {
          paint = "plain";
          say("c.several.cancel.body");
          buttons.push(dismiss("c.do.seen"));
        }
      }
      break;
    case "late":
      withdrawal("c.late", () => {});
      break;
    case "after_change":
      withdrawal("c.after_change", () => say("c.after_change.body"), true);
      break;
    case "similar":
      title = t(c.kind === "withdraw" ? "c.similar.withdraw" : "c.similar.cancel");
      if (has(c, "assign")) {
        if (c.orders.length > 1) {
          say("c.similar.several");
          choices = c.orders.map((o) => ({ id: o.order_id, label: inContract(o.buyer, c), amount: unbroken(o.label) }));
        } else say("c.similar.body", { buyer });
        buttons.push(does("assign", t("c.do.assign"), true), dismiss("c.do.settled"));
      } else {
        say("c.similar.over");
        buttons.push(dismiss("c.do.seen"));
      }
      break;
    case "no_contract":
      title = t("c.no_contract");
      say("c.no_contract.body");
      settledOnly();
      break;
    case "extraordinary":
      title = t("c.extraordinary");
      if (over) {
        say("c.extraordinary.over");
        settledOnly();
      } else {
        say(unpaidMonth(c) ? "c.extraordinary.open" : "c.extraordinary.body", { date: endOf(c, lang) });
        if (c.proposal) buttons.push(does("end_now", t("c.do.endToday"), true));
        else {
          say("c.noNumbers");
          recommended = false;
        }
        buttons.push(letItEnd());
      }
      break;
    case "change_withdrawn": {
      const sum = c.proposal;
      title = t("c.change_withdrawn", { plan });
      withDeadline = true;
      if (!sum?.plan) {
        say("c.change_withdrawn.byHand");
        settledOnly();
        break;
      }
      const old = planName(sum.plan);
      say(isBigger(sum.plan, c.plan) ? "c.change_withdrawn.down" : "c.change_withdrawn.body", { old });
      if (sum.back + sum.kept > 0) moneyLine(sum);
      buttons.push(does("undo_change", t("c.do.change", { old }), true), dismiss("c.do.settled"));
      break;
    }
    case "foreign_refund":
    case "dispute_lost": {
      const byBank = c.needs === "dispute_lost";
      title = t(byBank ? "c.dispute_lost" : "c.foreign_refund", { amount: cents(c.amount) });
      if (has(c, "end_now")) {
        say(byBank ? "c.dispute_lost.body" : "c.foreign_refund.body");
        buttons.push(dismiss("c.do.goOn"), c.proposal && does("end_now", t("c.do.end"), true));
      } else {
        say(byBank ? "c.dispute_lost.over" : "c.foreign_refund.over");
        buttons.push(dismiss("c.do.seen"));
      }
      break;
    }
    case "sign_in_gone":
      title = t("c.sign_in_gone");
      if (has(c, "end_now")) {
        say("c.sign_in_gone.body");
        buttons.push(c.proposal && does("end_now", t("c.do.end"), true), c.email ? { does: "write", label: t("c.do.write") } : null, dismiss("c.do.settled"));
      } else {
        say("c.sign_in_gone.over");
        buttons.push(dismiss("c.do.seen"));
      }
      break;
    case "refund_failed":
      title = t("c.refund_failed");
      say(c.why === "waiting" ? "c.refund_failed.waiting" : "c.refund_failed.body", undefined, { amount: cents(c.refund?.amount ?? c.amount) });
      buttons.push(does("retry", t("c.do.again")), dismiss("c.do.settled"));
      break;
    case "stripe_failed":
      title = t("c.stripe_failed");
      say("c.stripe_failed.body");
      buttons.push(does("retry", t("c.do.again")), dismiss("c.do.settled"));
      break;
    case "mail_failed":
      // It came back; or it arrived, and the next ones won't.
      title = t(c.why === "bounced" ? "c.mail_failed.back" : c.why === "complained" ? "c.mail_failed.spam" : "c.mail_failed");
      say(c.why === "bounced" ? "c.mail_failed.back.body" : c.why === "complained" ? "c.mail_failed.spam.body" : "c.mail_failed.body");
      buttons.push(does("retry", t("c.do.sendAgain")), dismiss("c.do.settled"));
      break;
    case "not_unlocked":
      title = t("c.not_unlocked");
      say("c.not_unlocked.body", { date: contractDayShort(c.start_by, lang) });
      buttons.push(does("retry", t("c.do.again")), c.proposal && does("end_now", t("c.do.back", { amount: cents(c.proposal.back) }), true), dismiss("c.do.settled"));
      break;
    case "guard_stopped":
      title = t("c.guard_stopped");
      say(c.why === "breaker" ? "c.guard_stopped.breaker" : "c.guard_stopped.body");
      buttons.push(c.email ? { does: "write", label: t("c.do.write") } : null, c.user_id ? { does: "minutes", label: t("users.give") } : null, dismiss("c.do.settled"));
      break;
    case "order_lost":
      title = t("c.order_lost");
      say("c.order_lost.body");
      settledOnly();
      break;
    case "price_wrong":
      title = t("c.price_wrong", { plan });
      say(isPriceProblem(c.why) ? `c.price_wrong.${c.why}` : "c.price_wrong.other");
      settledOnly();
      break;
    case "portal_open":
      title = t("c.portal_open");
      say("c.portal_open.body");
      settledOnly();
      break;
    case "stripe_broken":
      title = t("c.stripe_broken");
      say("c.stripe_broken.body");
      settledOnly();
      break;
    case "outside_change":
      title = t("c.outside_change");
      if (c.why === "price_unknown") say("c.outside_change.unknown");
      else if (c.why) say("c.outside_change.open");
      else say("c.outside_change.body", { plan });
      buttons.push(dismiss("c.do.seen"));
      break;
    case "charged_after_end":
      title = t("c.charged_after_end");
      say("c.charged_after_end.body", undefined, { amount: cents(c.amount) });
      buttons.push(dismiss("c.do.seen"));
      break;
    case "invoice_open":
      title = t("c.invoice_open");
      say("c.invoice_open.body");
      buttons.push(does("retry", t("c.do.again")), dismiss("c.do.settled"));
      break;
    case "mail_held":
      title = t("c.mail_held");
      say("c.mail_held.body");
      buttons.push(dismiss("c.do.seen"));
      break;
    default:
      title = t("c.unknown", { code: c.needs ?? "" });
      say("c.unknown.body");
      settledOnly();
  }
  if (c.receipt_held && c.needs !== "mail_held") say("c.receiptHeld");

  const received = ms(c.received_at);
  return {
    icon: look,
    tone: paint,
    title,
    facts: factsOf(c, words),
    quote: c.declared?.reason || null,
    lines,
    deadline:
      withDeadline && received !== null
        ? { text: t("c.deadline", { date: contractDayShort(payBackBy(received), lang) }), soon: received + PAY_BACK - now < SOON }
        : null,
    choices,
    buttons: buttons.filter((b): b is CaseButton => Boolean(b)),
    recommended,
  };
}

const PRICE_PROBLEMS = ["price_tax", "price_currency", "price_interval", "price_missing"] as const;
const isPriceProblem = (why: string | null): why is (typeof PRICE_PROBLEMS)[number] => (PRICE_PROBLEMS as readonly (string | null)[]).includes(why);

const isBigger = (a: PlanId, b: PlanId | null) => b !== null && PLAN_ORDER.indexOf(a) > PLAN_ORDER.indexOf(b);

// ── before money moves ───────────────────────────────────────────────

export type Question = {
  title: string;
  facts: string[];
  text: string;
  /** Paid, kept, what goes back: the last one is the sum. */
  sum: { label: string; amount: string }[];
  /** A field beside the text: how much goes back, or a note. */
  field: { kind: "amount"; start: string; hint: string } | { kind: "note" } | null;
  /** What the solid button says, for the cents that go back; null: what is
   *  typed is no amount. */
  yes: (cents: number | null) => string;
};

/** The question a button with `asks` opens. */
export function questionOf(c: Case, action: CaseAction, words: Words, picked?: string): Question {
  const { t, lang, now } = words;
  const sum = sumOf(c, action, picked);
  const cents = (n: number) => fmtCents(n, lang);
  const over = isOver(c, now);
  const date = endOf(c, lang);
  // (Of several contracts this one, by the server's name for it.)
  const label = action === "withdraw_now" ? orderOf(c, picked)?.label : undefined;
  const chosen = label && unbroken(label);
  const facts = chosen ? [...factsOf({ ...c, plan: null }, words, false), chosen] : factsOf(c, words, false);

  if (action === "dismiss") {
    return { title: t("c.ask.nothing"), facts, text: over || !date ? t("c.ask.nothing.over") : t("c.ask.nothing.text", { date }), sum: [], field: { kind: "note" }, yes: () => t("c.do.nothing") };
  }

  if (action === "assign") {
    const it = orderOf(c, picked);
    return {
      title: t("c.ask.assign"),
      facts: it ? [inContract(it.buyer, c), unbroken(it.label)] : [],
      text: t(c.kind === "withdraw" ? "c.ask.assign.withdraw" : "c.ask.assign.cancel"),
      sum: [],
      field: null,
      yes: () => t("c.do.assign"),
    };
  }

  const { back = 0, kept = 0, days = 0, month_days = null } = sum ?? {};
  const keptLabel =
    c.needs === "after_change"
      ? t("c.ask.keptBoth")
      : // More than one payment, or a contract we only have the name of.
        chosen || (action === "withdraw_now" && sum?.price !== undefined && sum.price !== back + kept)
        ? t("c.ask.keptDays", { days: daysText(days, words) })
        : t("c.ask.kept", { days: daysText(days, words), plan: planName(c.plan) });
  const goesBack = { label: t("c.ask.goesBack"), amount: cents(back) };
  const rows = (paid: AdminKey): Question["sum"] =>
    kept > 0 ? [{ label: t(paid), amount: cents(back + kept) }, { label: keptLabel, amount: `−\u00a0${cents(kept)}` }, goesBack] : [];

  if (action === "undo_change") {
    const old = planName(sum?.plan);
    const count = sum?.credit_days ?? 0;
    return {
      title: t("c.ask.change", { old }),
      facts,
      text: count ? t(plural<AdminKey>(lang, count, { one: "c.ask.change.text.one", other: "c.ask.change.text.other" }), { old, count }) : t("c.ask.change.now", { old }),
      // (Neither the title nor the button says how much.)
      sum: kept === 0 && back > 0 ? [goesBack] : rows("c.ask.paidChange"),
      field: null,
      yes: () => t("c.do.change", { old }),
    };
  }

  // Nobody declared anything: the server writes to nobody then. (But for what
  // never started: whoever paid for it hears that the money comes back.)
  const endText = t(c.kind === "case" ? "c.ask.end.textCase" : "c.ask.end.text");
  if (c.needs === "not_unlocked") {
    const old = sum?.plan;
    return {
      title: t("c.ask.back", { amount: cents(back) }),
      facts,
      text: old ? t("c.ask.back.change", { old: planName(old) }) : t("c.ask.back.text"),
      sum: [],
      field: null,
      yes: () => t("c.do.back", { amount: cents(back) }),
    };
  }
  if (action === "withdraw_now") {
    const giving = back > 0;
    return {
      title: giving ? t("c.ask.back", { amount: cents(back) }) : t("c.ask.end"),
      facts,
      text: !giving ? endText : t(over ? "c.ask.back.over" : "c.ask.back.text"),
      sum: rows("c.ask.paid"),
      field: null,
      yes: () => (giving ? t("c.do.back", { amount: cents(back) }) : t("c.do.end")),
    };
  }
  const left = month_days ? month_days - days : 0;
  return {
    title: t("c.ask.end"),
    facts,
    text: endText,
    sum: [],
    field: month_days
      ? {
          kind: "amount",
          start: typed(back, lang),
          hint: t(plural<AdminKey>(lang, left, { one: "c.ask.end.hint.one", other: "c.ask.end.hint.other" }), { count: left }),
        }
      : null,
    yes: (n) => {
      const amount = month_days ? n : back;
      return amount === 0 ? t("c.do.endToday") : t("c.ask.end.button", { amount: amount === null ? "…" : cents(amount) });
    },
  };
}

/** 2225 as one types it: "22,25". */
const typed = (cents: number, lang: DashLang) => (cents / 100).toFixed(2).replace(".", lang === "de" ? "," : ".");

/** What was typed as cents ("22,25", "22.25 €", "22"), or null. */
export function parseCents(text: string): number | null {
  const m = /^(\d{1,5})(?:[.,](\d{0,2}))?$/.exec(text.replace(/[\s€]/g, ""));
  return m ? Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0")) : null;
}

// ── afterwards ───────────────────────────────────────────────────────

/** What came of a button; `write`: the owner should write to the person, the
 *  server doesn't. */
export type Done = { title: string; text: string | null; write: boolean };

/** `after`: the case as the server answered; `cents`: what goes back. */
export function doneOf(c: Case, button: Pick<CaseButton, "does" | "asks">, after: Case, cents: number, words: Words): Done {
  const { t, lang, now } = words;
  const amount = fmtCents(cents, lang);
  const [email, mailed] = [c.email ?? "", (c.kind !== "case" || c.needs === "not_unlocked") && c.email !== null];
  switch (button.does) {
    case "undo_change":
      return {
        title: t("c.done.change", { old: planName(c.proposal?.plan) }),
        text: cents > 0 ? t("c.done.change.text", { amount, email }) : t("c.done.mail", { email }),
        write: false,
      };
    case "withdraw_now":
    case "end_now":
      // (Of a change that never started only that is over.)
      if (c.needs === "not_unlocked" && c.proposal?.plan && mailed) return { title: t("c.done.back", { amount }), text: t("c.done.mail", { email }), write: false };
      if (cents > 0) return { title: t("c.done.back", { amount }), text: mailed ? t("c.done.back.text", { email }) : t("c.done.back.write"), write: !mailed };
      return { title: t("c.done.end"), text: mailed ? t("c.done.mail", { email }) : t("c.done.writeNow"), write: !mailed };
    case "retry":
      if (c.needs === "invoice_open") return { title: t("c.done.settled"), text: null, write: false };
      return { title: t("c.done.again"), text: t(c.why === "bounced" ? "c.done.again.back" : "c.done.again.text"), write: false };
    default: {
      if (button.asks) return { title: t("c.done.nothing"), text: t("c.done.writeNow"), write: true };
      const goesOn = (c.needs === "foreign_refund" || c.needs === "dispute_lost" || c.needs === "sign_in_gone") && has(c, "end_now");
      const ends = c.kind === "cancel" && !isOver(after, now) ? endOf(after, lang) : "";
      return { title: t("c.done.settled"), text: goesOn ? t("c.done.goesOn") : ends ? t("c.done.ends", { date: ends }) : null, write: false };
    }
  }
}

/** What a refused button has to say. `gone`: the case isn't as the page has it
 *  any more, the list is asked again; `failed`: nothing has happened, and it
 *  stays; `wrong`: the amount. Null: the server didn't say why, or whether. */
export type Refused = { gone?: string; failed?: string; wrong?: string };

export function refusalOf(e: unknown, { t, lang }: Pick<Words, "t" | "lang">): Refused | null {
  if (refusedWith(e, "bad_gateway")) return { failed: t("c.fail.stripe") };
  if (refusedWith(e, "clerk_unavailable")) return { failed: t("c.fail.clerk") };
  if (refusedWith(e, "sign_in_back")) return { gone: t("c.fail.signInBack") };
  if (refusedWith(e, "conflict") || refusedWith(e, "not_found")) return { gone: t("c.fail.gone") };
  if (refusedWith(e, "invalid_payload") && e.params.field === "amount") {
    return { wrong: e.params.max === undefined ? t("c.ask.end.wrong") : t("c.ask.end.tooMuch", { amount: fmtCents(Number(e.params.max), lang) }) };
  }
  return e instanceof Refusal && e.status === 400 ? { gone: t("c.fail.changed") } : null;
}

// ── what was ─────────────────────────────────────────────────────────

/** One line of the last 90 days: what it was and what came of it, who, when,
 *  by whom. */
export function recentOf(c: Case, words: Words): { title: string; facts: string[]; note: string | null } {
  const { t, lang, now } = words;
  const received = ms(c.received_at);
  const what = c.kind === "withdraw" ? t("contracts.withdrawal") : c.kind === "cancel" ? t("contracts.cancellation") : viewOf(c, words).title;
  const facts = [
    c.name ?? c.email,
    received === null ? null : day(received, lang),
    t(c.handled_by && c.handled_by !== "system" ? "r.byYou" : "r.byItself"),
  ].filter((x): x is string => Boolean(x));
  return { title: `${what}: ${resultOf(c, words, now)}`, facts, note: c.note };
}

function resultOf(c: Case, { t, lang }: Words, now: number): string {
  if (c.kind === "case") return t("r.settled");
  if (c.why === "assigned") return t("r.assigned");
  const refund = c.refund && c.refund.amount > 0 ? t(c.refund.state === "failed" ? "r.refundFailed" : "r.refund", { amount: fmtCents(c.refund.amount, lang) }) : null;
  if (c.effect === "change_undone") return [t("r.changeUndone"), refund].filter(Boolean).join(", ");
  if (refund) return refund;
  if (c.effect === "order_over") return t("r.orderOver");
  if (c.effect === "none") return t("r.nobody");
  const ends = c.ended_at ?? c.ends_at;
  if (!ends) return t("r.settled");
  return t(isOver(c, now) ? "r.ended" : "r.ends", { date: contractDayShort(ends, lang) });
}
