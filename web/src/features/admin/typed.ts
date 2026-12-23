/**
 * What the owner types into the dashboard's forms, read and checked before
 * it is sent (./sections/EnterForm, ./sections/AccountActions): a letter that
 * arrived, minutes to give, the video a link leads to. The server checks all
 * of it again.
 */
import { howItEnds, typed, wrongEnds, wrongWho } from "@/features/contract/check";
import { parseEmails } from "./parseEmails";
import type { Entered } from "./types";

/** How far back a day may lie (backend/declarations.py received_on). */
const DAYS_BACK = 366;
const DAY = /^\d{4}-\d\d-\d\d$/;

/** The first and the last day a letter can have arrived. */
export const arrivalDays = (today: string): { min: string; max: string } => ({
  min: new Date(Date.parse(today) - DAYS_BACK * 86_400_000).toISOString().slice(0, 10),
  max: today,
});

/** A declaration that came by letter or e-mail, as it is sent: out of its
 *  form, whose fields have the server's names. The receipt is in German, as
 *  the contract is. */
export function letterOf(data: FormData, token: string): Entered {
  const typedEmail = typed(data, "email");
  const { valid } = parseEmails(typedEmail); // ("Lena Beispiel <lena@example.com>" is one)
  const who = {
    received_on: typed(data, "received_on"),
    name: typed(data, "name"),
    email: valid.length === 1 ? valid[0] : typedEmail,
    lang: "de" as const,
    token,
  };
  return data.get("kind") === "cancel" ? { kind: "cancel", ...who, ...howItEnds(data) } : { kind: "withdraw", ...who };
}

export type LetterField = "received_on" | "name" | "email" | "reason" | "end";

/** Which of its fields are wrong. `today`: in Germany (lib/selling/format
 *  contractToday). */
export function wrongIn(letter: Entered, today: string): LetterField[] {
  const { min, max } = arrivalDays(today);
  const day = letter.received_on;
  return [
    ...(!DAY.test(day) || day < min || day > max ? (["received_on"] as const) : []),
    ...wrongWho(letter, false),
    ...(letter.kind === "cancel" ? wrongEnds(letter, today) : []),
  ];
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
