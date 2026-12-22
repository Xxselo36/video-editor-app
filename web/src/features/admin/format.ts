/**
 * The dashboard's numbers and times as text, in German or English: "3,42 $"
 * and "$3.42", "heute, 13:05", "3. Dez.". Times are the reader's own; what
 * "today" and "ago" mean is counted from the answer's own time (`now`), so
 * an old answer doesn't age on the screen.
 */
import type { DashLang } from "./entry";
import { fmtClock } from "@/lib/clock";
import type { Say } from "./messages";

const cache = new Map<string, Intl.NumberFormat | Intl.DateTimeFormat>();
function format<T extends Intl.NumberFormat | Intl.DateTimeFormat>(key: string, make: () => T): T {
  let f = cache.get(key) as T | undefined;
  if (!f) {
    f = make();
    cache.set(key, f);
  }
  return f;
}

/** An amount in US dollars, with cents; "–" where there is none. */
export function usd(value: number | null | undefined, lang: DashLang): string {
  if (value === null || value === undefined) return "–";
  return format(`usd2 ${lang}`, () => new Intl.NumberFormat(lang, { style: "currency", currency: "USD" })).format(value);
}

/** A headline amount: from 100 $ on without cents (three stand side by side on a phone). */
export const usdHead = (value: number, lang: DashLang): string => (value >= 100 ? usdRound(Math.round(value), lang) : usd(value, lang));

/** A limit or a step of the scale: whole dollars without cents ("45 $", "22,50 $"). */
export function usdRound(value: number, lang: DashLang): string {
  if (!Number.isInteger(value)) return usd(value, lang);
  return format(`usd0 ${lang}`, () => new Intl.NumberFormat(lang, { style: "currency", currency: "USD", maximumFractionDigits: 0 })).format(value);
}

/** Seconds as minutes: whole ones, tenths below ten. */
export function minutes(seconds: number, lang: DashLang): string {
  const value = Math.max(0, seconds) / 60;
  const digits = value < 10 ? 1 : 0;
  return format(`min${digits} ${lang}`, () => new Intl.NumberFormat(lang, { maximumFractionDigits: digits })).format(value);
}

export function percent(value: number, lang: DashLang): string {
  return format(`pct ${lang}`, () => new Intl.NumberFormat(lang, { style: "percent", maximumFractionDigits: 0 })).format(value / 100);
}

/** The length of a video: "12:40 min". */
export function videoLength(videoMinutes: number, t: Say): string {
  return t("videos.length", { clock: fmtClock(Math.round(videoMinutes * 60)) });
}

/** How long something has been going on: "40 s", "3 min", "2 h 5 min". */
export function duration(seconds: number, t: Say): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return t("time.seconds", { n: s });
  const m = Math.floor(s / 60);
  if (m < 60) return t("time.minutes", { n: m });
  return t("time.hours", { h: Math.floor(m / 60), m: m % 60 });
}

export function ms(iso: string | number | null | undefined): number | null {
  if (iso === null || iso === undefined || iso === "") return null;
  if (typeof iso === "number") return iso < 1e12 ? iso * 1000 : iso;
  const at = Date.parse(iso);
  return Number.isNaN(at) ? null : at;
}

/** "09:33", "9:33 AM" */
export function clockTime(at: number, lang: DashLang): string {
  return format(`time ${lang}`, () => new Intl.DateTimeFormat(lang, { hour: lang === "de" ? "2-digit" : "numeric", minute: "2-digit" })).format(at);
}

/** "3. Dez." */
export function day(at: number, lang: DashLang): string {
  return format(`day ${lang}`, () => new Intl.DateTimeFormat(lang, { day: "numeric", month: "short" })).format(at);
}

/** "3. Dez. 2027" */
export function dayYear(at: number, lang: DashLang): string {
  return format(`dayYear ${lang}`, () => new Intl.DateTimeFormat(lang, { day: "numeric", month: "short", year: "numeric" })).format(at);
}

/** A local day of the API ("2026-12-16") as a moment of that day here. */
export function localDay(date: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12).getTime() : null;
}

/** Whole local days from `at` to `now`. */
function daysBefore(at: number, now: number): number {
  const midnight = (x: number) => new Date(x).setHours(0, 0, 0, 0);
  return Math.round((midnight(now) - midnight(at)) / 86_400_000);
}

/** A moment that was, the closer the finer: "heute, 13:05", "gestern,
 *  18:20", "16. Dez.", with the year once it is another one. */
export function moment(at: number, now: number, t: Say, lang: DashLang): string {
  const ago = daysBefore(at, now);
  if (ago === 0) return t("time.today", { time: clockTime(at, lang) });
  if (ago === 1) return t("time.yesterday", { time: clockTime(at, lang) });
  return new Date(at).getFullYear() === new Date(now).getFullYear() ? day(at, lang) : dayYear(at, lang);
}

/** A moment of the last day: "12:21", "gestern, 18:20". */
export const withinDay = (at: number, now: number, t: Say, lang: DashLang): string =>
  daysBefore(at, now) === 0 ? clockTime(at, lang) : moment(at, now, t, lang);

/** A moment to come, always with its time: "heute, 18:40", "morgen, 09:15",
 *  "3. Jan., 09:15". */
export function upcoming(at: number, now: number, t: Say, lang: DashLang): string {
  const time = clockTime(at, lang);
  const inDays = -daysBefore(at, now);
  if (inDays <= 0) return t("time.today", { time });
  if (inDays === 1) return t("time.tomorrow", { time });
  return t("time.dayTime", { day: day(at, lang), time });
}

/** When an account was last here. The server writes it at most once an hour,
 *  so the last hour is as near as it gets. */
export function lastSeen(at: number | null, now: number, t: Say, lang: DashLang): string {
  if (at === null) return t("time.never");
  return now - at < 3_600_000 ? t("time.lastHour") : moment(at, now, t, lang);
}
