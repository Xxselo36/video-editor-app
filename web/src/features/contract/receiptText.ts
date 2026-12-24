/**
 * What the page says once a declaration has arrived: what was declared, line
 * by line, and what follows, by the effect the server names (EFFECTS in
 * lib/selling/types; the mail says the same, backend/mail_texts.py). Signed
 * out it is always the same, whether or not there is a contract.
 */
import { toMs, type Me } from "@/lib/account";
import type { DeEn } from "@/lib/i18n/deEn";
import { plural } from "@/lib/i18n/plural";
import { contractDay, contractMoment, fmtCents, unbroken } from "@/lib/selling/format";
import type { Declared } from "@/lib/selling/types";
import { afterChange, changeTo } from "./contracts";
import { SAY } from "./messages";

/** What the page knew when the button was pressed, and the answer doesn't
 *  say: when the order was placed that nobody had paid, and the plan the
 *  account has. */
export type Known = { orderedAt?: string; plan?: string };
export const knownOf = (me: Me | null): Known => ({ orderedAt: me?.order?.ordered_at, plan: me?.contract?.plan_name });

export type Row = { id: string; term: string; text: string; strong?: boolean };

export function receiptRows({ kind, received_at, declared, effect }: Declared, lang: DeEn): Row[] {
  const say = SAY[lang];
  const row = (id: string, term: string, text: string | null): Row[] => (text ? [{ id, term, text }] : []);
  const at = contractMoment(received_at, lang);
  const contract = row("contract", say("contract"), oneLineDates(declared.contract));
  const name = row("name", say("name"), declared.name);
  if (kind === "withdraw") {
    return [
      ...row("declaration", say("row.declaration"), say("row.declared")),
      ...contract,
      ...name,
      ...row("received", say("row.received"), at),
    ];
  }
  const type = say(declared.type === "extraordinary" ? "cancel.extraordinary" : "cancel.ordinary");
  const day = declared.end === "soon" ? "" : contractDay(declared.end, lang);
  const ends = effect.code === "ends" ? contractMoment(effect.ends_at, lang) : null;
  return [
    ...row("ends", say("row.ends"), ends).map((r) => ({ ...r, strong: true })),
    ...contract,
    ...row("kind", say("row.kind"), day ? say("row.onDate", { kind: type, date: day }) : say("row.soon", { kind: type })),
    ...row("reason", say("cancel.reason"), declared.reason),
    ...name,
    ...row("received", say("row.received"), say("row.receivedCancel", { at })),
  ];
}

/** What happens next, a paragraph each. */
export function whatNext({ kind, received_at, declared, effect }: Declared, known: Known, lang: DeEn): string[] {
  const say = SAY[lang];
  const { email } = declared;
  const latest = effect.ends_at ? [say("next.endsLatest", { date: contractMoment(effect.ends_at, lang) })] : [];
  const change = changeTo(declared.contract);
  switch (effect.code) {
    case "in_mail":
      return [kind === "cancel" ? say("next.inMail") : say("next.check", { email })];
    case "ends": {
      const reason = declared.type === "extraordinary" ? [say("next.checkReason", { email })] : [];
      // (By the server's clock: the device's may be wrong.)
      if ((toMs(effect.ends_at) ?? 0) <= (toMs(received_at) ?? 0)) return [say("next.over"), ...reason];
      // Paid, and there is nothing yet to go on with.
      if (effect.start_by && !effect.later) return [say("next.notStarted", { date: contractDay(effect.start_by, lang) }), ...reason];
      return [say(effect.later ? "next.later" : "next.asBefore"), say("next.projects"), say("next.videos"), ...reason];
    }
    case "ends_latest":
      return [...latest, say("next.checkReason", { email })];
    case "order_over": {
      const at = contractMoment(known.orderedAt, lang);
      const paidNothing = effect.unsure === false;
      if (!at) return [say(paidNothing ? "next.anOrderOver" : "next.anOrderOverUnsure")];
      return [say(paidNothing ? "next.orderOver" : "next.orderOverUnsure", { at })];
    }
    case "refund":
      return [refund(effect, lang), ...(effect.back ? [say("next.bank")] : []), say("next.after")];
    case "change_undone":
      return [say("next.changeUndone", { plan: change ?? "", after: afterChange(known.plan, contractMoment(effect.ends_at, lang), say) })];
    case "check":
      // A change that is looked at: the plan goes on until then. Otherwise
      // the contract no longer renews, whatever comes of it.
      return change && known.plan && !effect.ends_at
        ? [say("next.changeCheck", { email, plan: known.plan })]
        : [say("next.check", { email }), ...latest];
    case "none":
      return [say("next.none")];
    default: // one this page doesn't know yet: the mail says it
      return [];
  }
}

function refund(effect: Declared["effect"], lang: DeEn): string {
  const say = SAY[lang];
  const { back, kept, price, days } = effect;
  const money = (cents: number) => fmtCents(cents, lang, effect.currency ?? undefined);
  if (!back) return say("next.ended");
  // (More than one plan's payments, or a full refund: no sum to show.)
  if (price !== null && back === price) return say("next.refundFull", { price: money(price) });
  if (price === null || !days || back + (kept ?? 0) !== price) return say("next.refundSum", { amount: money(back) });
  const key = plural(lang, days, { one: "next.refund.one", other: "next.refund.other" } as const);
  return say(key, { amount: money(back), price: money(price), days });
}

/** The server's name of the contract, its day in one line in either
 *  language. */
const oneLineDates = (label: string): string =>
  unbroken(label).replace(/(\d{1,2}) (\p{Lu}\p{Ll}+) (\d{4})/gu, "$1\u00a0$2\u00a0$3");
