/**
 * What the owner types into the dashboard's forms, read and checked before
 * it is sent (./sections/EnterForm, ./sections/AccountActions): a letter that
 * arrived, minutes to give, the video a link leads to. The server checks all
 * of it again.
 */
import type { CancelForm } from "@/lib/selling/types";
import type { AdminKey } from "./messages";
import { parseEmails } from "./parseEmails";
import type { Entered } from "./types";

/** A declaration that came by letter or e-mail, as it is typed. */
export type Letter = {
  kind: "withdraw" | "cancel";
  /** The day it arrived. */
  day: string;
  name: string;
  email: string;
  type: CancelForm["type"];
  reason: string;
  /** End it as soon as possible, or on `date`. */
  soon: boolean;
  date: string;
};
export type LetterField = "day" | "name" | "email" | "reason" | "date";
export const LETTER_FIELDS: readonly LetterField[] = ["day", "name", "email", "reason", "date"];

/** How far back a day may lie (backend/declarations.py received_on). */
const DAYS_BACK = 366;
const DAY = /^\d{4}-\d\d-\d\d$/;

/** The first and the last day a letter can have arrived. */
export const arrivalDays = (today: string): { min: string; max: string } => ({
  min: new Date(Date.parse(today) - DAYS_BACK * 86_400_000).toISOString().slice(0, 10),
  max: today,
});

/** What is wrong with it, field by field. `today`: in Germany
 *  (lib/selling/format contractToday). */
export function wrongIn(x: Letter, today: string): Partial<Record<LetterField, AdminKey>> {
  const { min, max } = arrivalDays(today);
  const wrong: Partial<Record<LetterField, AdminKey>> = {};
  if (!DAY.test(x.day) || x.day < min || x.day > max) wrong.day = "enter.dayWrong";
  if (!x.name.trim()) wrong.name = "enter.nameMissing";
  const { valid, invalid } = parseEmails(x.email);
  if (valid.length !== 1 || invalid.length) wrong.email = "enter.emailWrong";
  if (x.kind === "cancel") {
    if (x.type === "extraordinary" && !x.reason.trim()) wrong.reason = "enter.reasonMissing";
    if (!x.soon && (!DAY.test(x.date) || x.date < today)) wrong.date = "enter.dateWrong";
  }
  return wrong;
}

/** The field a refusal of the server's is about (params.field). */
export const letterField = (theirs: string | undefined): LetterField | null =>
  theirs === "received_on" ? "day" : theirs === "end" ? "date" : ((["name", "email", "reason"] as const).find((f) => f === theirs) ?? null);

/** … as it is sent. The receipt is in German, as the contract is. */
export function entered(x: Letter, token: string): Entered {
  const who = { received_on: x.day, name: x.name.trim(), email: parseEmails(x.email).valid[0] ?? "", lang: "de" as const, token };
  if (x.kind === "withdraw") return { kind: "withdraw", ...who };
  return {
    kind: "cancel",
    ...who,
    type: x.type,
    ...(x.type === "extraordinary" ? { reason: x.reason.trim() } : null),
    end: x.soon ? "soon" : x.date,
  };
}

/** Minutes to give: a whole number from 1 to 1000, else null. */
export function minutesTyped(text: string): number | null {
  const n = /^\d{1,4}$/.test(text.trim()) ? Number(text) : 0;
  return n >= 1 && n <= 1000 ? n : null;
}

/** The video a link leads to, as somebody copies it out of the address bar
 *  (or its bare number). */
export function videoIn(link: string): string | null {
  const text = link.trim();
  return /\/(?:app\/(?:p|edit)|jobs)\/([\w-]+)/.exec(text)?.[1] ?? (/^[0-9a-f]{12}$/.test(text) ? text : null);
}
