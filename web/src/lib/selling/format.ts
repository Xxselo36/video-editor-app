/**
 * Money and days of a contract, as they are shown. A contract's days are
 * German ones, wherever the customer is, so the page says the same as the
 * mails and the PDF (backend/contract_texts.py, mail_texts.py).
 *
 * All of it is for the screen alone: amounts, units and dates come with
 * no-break spaces, so nothing of it may be sent back or compared. Compare
 * cents, ISO strings and `version`. (No React in here: a page on the server
 * writes dates, too.)
 */

import type { TFn } from "@/i18n";
import type { DeEn } from "@/lib/i18n/deEn";
import { serverNow } from "@/lib/serverClock";

/** An ISO string of the server's: a moment, or a day ("2026-12-30"). */
type At = string | null | undefined;

const NBSP = "\u00a0";
/** British English: "15 December 2026", as the English mails say it. */
const locale = (lang: string) => (lang === "en" ? "en-GB" : lang);

/** 2999 → "29,99 €" ("€29.99"), 0 → "0 €". */
export function fmtCents(cents: number, lang: string, currency = "EUR"): string {
  const digits = cents === 0 ? 0 : 2;
  return new Intl.NumberFormat(lang, {
    style: "currency",
    currency,
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(cents / 100);
}

function german(at: At, lang: string, parts: Intl.DateTimeFormatOptions): string {
  const ms = Date.parse(at ?? "");
  if (Number.isNaN(ms)) return "";
  return new Intl.DateTimeFormat(locale(lang), { timeZone: "Europe/Berlin", ...parts }).format(ms).replace(/\s/g, NBSP);
}

const DAY = { day: "numeric", month: "long" } as const;

/** "15. Dezember 2026" of a moment or a day ("2026-12-15"); "" without one. */
export const contractDay = (at: At, lang: string): string => german(at, lang, { ...DAY, year: "numeric" });

/** "15. Dezember": where the year goes without saying. */
export const contractDayShort = (at: At, lang: string): string => german(at, lang, DAY);

const clock = (at: At, lang: string): string => {
  const time = german(at, lang, { hour: "2-digit", minute: "2-digit" });
  return time && lang === "de" ? `${time}${NBSP}Uhr` : time;
};

const WHOSE: Record<DeEn, string> = { de: `(deutsche${NBSP}Zeit)`, en: `(German${NBSP}time)` };

/** "15. Dezember 2026, 10:12 Uhr (deutsche Zeit)", as the mails and the PDF
 *  say it: when a declaration arrived, until when an order can be paid, when
 *  a contract ends. */
export function contractMoment(at: At, lang: DeEn): string {
  const time = clock(at, lang);
  return time && `${contractDay(at, lang)}, ${time} ${WHOSE[lang]}`;
}

/** "1. Februar, 00:05 Uhr", for a line of the account: a contract ends at the
 *  hour it was ordered, not with the day. Whose time it is only for whoever
 *  lives by another. */
export function contractUntil(at: At, lang: string, t: TFn): string {
  const time = clock(at, lang);
  if (!time) return "";
  const ms = Date.parse(at ?? "");
  const said = `${contractDayShort(at, lang)}${/^(ja|ko)/.test(lang) ? NBSP : ", "}${time}`;
  return dayAndTime(ms) === dayAndTime(ms, "Europe/Berlin") ? said : t("app.account.germanTime", { time: said });
}

/** What the clocks show at a moment, there or where the viewer is.
 *  (Sweden writes dates as ISO does.) */
const dayAndTime = (ms: number, timeZone?: string): string =>
  new Intl.DateTimeFormat("sv-SE", { timeZone, dateStyle: "short", timeStyle: "short" }).format(ms);

/** Today in Germany as a form's field has it ("2026-12-23"). */
export const contractToday = (now: number = serverNow()): string => dayAndTime(now, "Europe/Berlin").slice(0, 10);

/** … and where the viewer is. */
export const ownToday = (now: number = serverNow()): string => dayAndTime(now).slice(0, 10);

/** The first day a contract can be wished to end: today, by the viewer's own
 *  calendar where it isn't that day there yet. No earlier than the server
 *  takes (backend/contract_math.py earliest_today). */
export function wishedFrom(now: number = serverNow()): string {
  const [first] = [contractToday(now), ownToday(now)].sort();
  const taken = contractToday(now - 12 * 3_600_000);
  return first < taken ? taken : first;
}

const UNIT = /(\d) (?=(?:€|GB|fps|Uhr|Minuten?|Stunden?|Tage?n?|Monate?n?|Exporte?n?)(?!\p{L}))/gu;
const ZONE = /\((deutsche) (Zeit)\)/g;
const DATE = /(\d\.) (Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)(?: (\d{4}))?/g;

/** The server's German words for the screen: an amount, a number with its
 *  unit, a date and the names of two ways to pay stay in one line. */
export function unbroken(text: string): string {
  return text
    .replace(UNIT, `$1${NBSP}`)
    .replace(ZONE, `($1${NBSP}$2)`)
    .replace(DATE, (_, day, month, year) => [day, month, year].filter(Boolean).join(NBSP))
    .replace(/(Apple|Google) Pay/g, `$1${NBSP}Pay`);
}
