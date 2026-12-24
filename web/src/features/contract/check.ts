/**
 * What the page checks itself before it sends a form (the server checks the
 * same and has the last word: backend/declarations.py read_form). Refused is
 * only what somebody can put right there and then.
 */
import { contractDay } from "@/lib/selling/format";
import type { CancelForm } from "@/lib/selling/types";
import type { DeEn } from "@/lib/i18n/deEn";
import { typedEmail } from "@/lib/typedEmail";
import type { Say } from "./messages";

/** A field of a form as it is sent. */
export const typed = (data: FormData, name: string): string => String(data.get(name) ?? "").trim();

/** Written like an address: one @, no space, a dot in what follows it. */
export const isEmail = (text: string): boolean => /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/.test(text);

/** Who declares it (./parts WhoFields), and which of it is wrong. `nameless`:
 *  the form asks for no name (./useWho). */
export const whoIs = (data: FormData) => ({ name: typed(data, "name"), email: typedEmail(typed(data, "email")) });
export const wrongWho = ({ name, email }: { name?: string; email: string }, nameless: boolean): ("name" | "email")[] => [
  ...(!nameless && !name ? (["name"] as const) : []),
  ...(!isEmail(email) ? (["email"] as const) : []),
];

// (`first`: the first day a contract can be wished to end, lib/selling/format
// wishedFrom.)

/** The last day a contract can be wished to end ("2031-12-23"): the server
 *  takes none further away than five years. */
export function lastDay(first: string): string {
  const [year, month, day] = first.split("-");
  return `${Number(year) + 5}-${month}-${String(Math.min(Number(day), 28)).padStart(2, "0")}`;
}

/** What is wrong with a wished day, null: nothing. An empty or a half typed
 *  date is "". */
export function dayProblem(day: string, first: string): "early" | "late" | null {
  if (!/^\d{4}-\d\d-\d\d$/.test(day)) return /^\d{5,}-/.test(day) ? "late" : "early";
  return day < first ? "early" : day > lastDay(first) ? "late" : null;
}

export type HowItEnds = Pick<CancelForm, "type" | "reason" | "end">;

/** What ./CancelFields say, as it is sent. */
export function howItEnds(data: FormData): HowItEnds {
  const forCause = data.get("type") === "extraordinary";
  return {
    type: forCause ? "extraordinary" : "ordinary",
    ...(forCause && { reason: typed(data, "reason") }),
    end: data.get("when") === "day" ? typed(data, "end") : "soon",
  };
}

/** What is said at one of these fields when it is refused, by the page or by
 *  the server. */
export function wrongEnd(field: "reason" | "end", { end }: HowItEnds, first: string, say: Say, lang: DeEn): string {
  if (field === "reason") return say("cancel.reasonMissing");
  return dayProblem(end, first) === "late"
    ? say("cancel.dateTooFar", { date: contractDay(lastDay(first), lang) })
    : say("cancel.dateInvalid", { date: contractDay(first, lang) });
}

/** Which of them are wrong, in the form's order. */
export const wrongEnds = ({ type, reason, end }: HowItEnds, first: string): ("reason" | "end")[] => [
  ...(type === "extraordinary" && !reason ? (["reason"] as const) : []),
  ...(end !== "soon" && dayProblem(end, first) ? (["end"] as const) : []),
];
