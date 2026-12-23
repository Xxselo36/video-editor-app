/**
 * An account's contracts for the pages that end one (GET /me): what one is
 * called, which one a cancellation is about, what can be withdrawn and what
 * that means. The server decides (backend/declarations.py); this names the
 * same contract before the button is pressed as the receipt does after it.
 */
import type { Me } from "@/lib/account";
import type { DeEn } from "@/lib/i18n/deEn";
import { contractDay, unbroken } from "@/lib/selling/format";
import type { Contract, ContractFile, Order } from "@/lib/selling/types";
import { SAY } from "./messages";

type Named = { label: string; ordered_at?: string };

// The server's labels are German: "CleoCuts Pro, bestellt am 15. Dezember
// 2026", a change "Wechsel zu CleoCuts Studio, bestellt am …"
// (backend/contract_texts.py order_label); only an English receipt has them
// in English (mail_texts.py label).
const CHANGE = "Wechsel zu ";
const LABEL = /^(Wechsel zu |Change to )?CleoCuts ([^,]+),/;

/** The plan a contract is a change to; undefined: it is no change. */
export function changeTo(label: string): string | undefined {
  const [, change, plan] = LABEL.exec(label) ?? [];
  return change && plan;
}
export const isChange = ({ label }: Named): boolean => changeTo(label) !== undefined;
const planOf = ({ label }: Named): string => LABEL.exec(label)?.[2] ?? "";

/** What was ordered, without the day: "CleoCuts Pro", "Wechsel zu …". */
export function productOf(file: Named, lang: DeEn): string {
  const change = lang === "en" && changeTo(file.label);
  return change ? SAY.en("contract.change", { name: `CleoCuts ${change}` }) : file.label.split(",")[0];
}

/** The whole name, as the receipt in that language has it. */
export function nameOf(file: Named, lang: DeEn): string {
  if (lang === "de") return unbroken(file.label);
  const name = productOf(file, lang);
  return file.ordered_at ? SAY.en("contract.of", { name, date: contractDay(file.ordered_at, "en") }) : name;
}

/** An order that isn't a contract yet, so /me has no file of it. */
const unpaid = (order: Order): ContractFile => ({
  order_id: order.id,
  label: SAY.de("contract.of", {
    name: (order.kind === "new" ? "" : CHANGE) + `CleoCuts ${order.plan_name}`,
    date: contractDay(order.ordered_at, "de"),
  }),
  ordered_at: order.ordered_at,
});

const openOrder = (me: Me): Order | null => (me.order?.state === "open" ? me.order : null);

/** What "Jetzt kündigen" ends: the plan the contract has now, by the order
 *  that brought it (a change that hasn't begun isn't it); without a contract
 *  the order nobody has paid yet, else the last contract there was. null:
 *  the account never had one, or the server couldn't read them. */
export function toCancel(me: Me | null): ContractFile | null {
  if (!me) return null;
  const { contract } = me;
  if (!contract) {
    const order = openOrder(me);
    return order ? unpaid(order) : (me.documents?.find((d) => !isChange(d)) ?? null);
  }
  const begun = contract.documents.filter((d) => d.order_id !== contract.change?.order_id && d.order_id !== me.order?.id);
  return begun[0] ?? contract.documents.at(-1) ?? null;
}

/** One of the contracts a withdrawal can be about. `means`: what follows
 *  from it, "" where there is nothing to choose. */
export type Choice = { order: string; name: string; means: string };

/** What can be withdrawn, newest first. Several: the customer picks one. */
export function toWithdraw(me: Me | null, lang: DeEn): Choice[] {
  if (!me) return [];
  const { contract } = me;
  const order = openOrder(me);
  if (!contract) {
    // (One that is over can still be withdrawn; the server knows its days.)
    const file = order ? unpaid(order) : me.documents?.find((d) => !isChange(d));
    return file ? [{ order: file.order_id, name: nameOf(file, lang), means: "" }] : [];
  }
  const files = contract.withdraw.map((w) => ({
    ...w,
    ordered_at: contract.documents.find((d) => d.order_id === w.order_id)?.ordered_at,
  }));
  // A change that hasn't begun can be taken back however late, and one that
  // waits for its payment has no file yet: both are newer than the rest.
  const waiting = order ? unpaid(order) : contract.documents.find((d) => d.order_id === contract.change?.order_id);
  if (waiting && !files.some((f) => f.order_id === waiting.order_id)) files.unshift({ ...waiting, until: null });
  // All its days are over: the form works all the same.
  if (!files.length && contract.documents[0]) files.push({ ...contract.documents[0], until: null });
  return files.map((f) => ({
    order: f.order_id,
    name: nameOf(f, lang),
    means: files.length > 1 ? meaning(me, contract, f, lang) : "",
  }));
}

function meaning(me: Me, contract: Contract, file: Named & { order_id: string; until: string | null }, lang: DeEn): string {
  const say = SAY[lang];
  const plan = contract.plan_name;
  if (isChange(file)) {
    // Not begun: the plan there is now goes on.
    if (file.order_id === contract.change?.order_id || file.order_id === me.order?.id) return say("pick.change", { plan });
    // Begun: the plan before comes back. Which one that was is only sure
    // when there was just one.
    const older = contract.documents.slice(1 + contract.documents.findIndex((d) => d.order_id === file.order_id));
    return older.length === 1 ? say("pick.changeBack", { plan: planOf(older[0]) }) : say("pick.changeBackOlder");
  }
  if (file.until === null) return say("pick.contractFull");
  const changed = contract.documents.some(
    (d) => isChange(d) && d.order_id !== contract.change?.order_id && d.order_id !== me.order?.id,
  );
  return say(changed ? "pick.contractChanged" : "pick.contract");
}

/** The last days to withdraw the contract and a change of it: null, they
 *  haven't begun (the full price goes back then); undefined, nothing of the
 *  kind can be withdrawn. Of several changes the longest. */
export function withdrawUntil(entries: Contract["withdraw"]): { contract?: string | null; change?: string } {
  const change = entries
    .filter(isChange)
    .map((e) => e.until)
    .filter((day) => day !== null)
    .sort()
    .at(-1);
  return { contract: entries.find((e) => !isChange(e))?.until, change };
}
