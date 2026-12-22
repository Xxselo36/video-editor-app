/**
 * Minutes and times in words where the server says "not now": a video
 * that needs more minutes than are left (tooFewText) and when something
 * works again (fmtWhen). One wording for every place that says it: the
 * upload card (features/start), the dialog of an upload the server
 * refused (components/billing/PaywallDialog) and the failed upload's or
 * job's tile (lib/errors).
 */
import type { TFn } from "@/i18n";
import { fmtMinutes, plansOffered, toMs, type ApiTime, type Me, type TooFewMinutes } from "@/lib/account";
import { plural } from "@/lib/i18n/plural";

/** Seconds as minutes with one decimal: what a video needs rounds up,
 *  what is left rounds down, so "needs" never reads smaller than it is. */
const needs = (seconds: number) => Math.ceil(seconds / 6) / 10;
const leaves = (seconds: number) => Math.floor(Math.max(0, seconds) / 6) / 10;

const DAY = { day: "numeric", month: "short" } as const;
const CLOCK = { hour: "numeric", minute: "2-digit" } as const;

/** `v` in the viewer's language and time, kept on one line inside its
 *  sentence (no-break spaces). "" without one. */
function inWords(v: ApiTime, lang: string, parts: (at: Date) => Intl.DateTimeFormatOptions): string {
  const ms = toMs(v);
  if (ms === null) return "";
  const at = new Date(ms);
  return new Intl.DateTimeFormat(lang, parts(at)).format(at).replace(/\s/g, "\u00a0");
}

/** The day ("3. Jan."): something within the next weeks. */
export const fmtDay = (v: ApiTime, lang: string): string => inWords(v, lang, () => DAY);

/** When something works again: "15:40" today, else "23. Dez., 15:40". */
export const fmtWhen = (v: ApiTime, lang: string): string =>
  inWords(v, lang, (at) => (at.toDateString() === new Date().toDateString() ? CLOCK : { ...DAY, ...CLOCK }));

/** Why the video doesn't fit the minutes left. The closed beta's: how
 *  long it is, what is left, and when new minutes come. An account with a
 *  plan, or where plans are sold (the dialog leads to them), hears of its
 *  period's minutes. */
export function tooFewText(short: TooFewMinutes, me: Me | null, t: TFn, lang: string): string {
  const { remainingSeconds, neededSeconds } = short;
  if (remainingSeconds === null) return t("app.paywall.quotaBodyUnknown");
  const left = leaves(remainingSeconds);
  const vars = { left: fmtMinutes(left, lang), needed: fmtMinutes(needs(neededSeconds ?? 0), lang) };
  if (me?.access?.sources?.includes("plan") || plansOffered(me)) {
    return t(neededSeconds === null ? "app.paywall.quotaBodyUnknown" : "app.paywall.quotaBody", vars);
  }
  const why = left
    ? neededSeconds === null
      ? t("app.paywall.quotaBodyUnknown")
      : t(plural(lang, left, { one: "app.start.betaShortOne", other: "app.start.betaShortOther" }), vars)
    : t("app.start.betaUsedUp");
  const day = fmtDay(short.resetsAt, lang);
  const total = me?.access?.beta?.minutes_per_month;
  if (!day || !total) return why;
  // (Japanese puts no space between two sentences.)
  return why + (lang === "ja" ? "" : " ") + t("app.start.betaRenews", { total: fmtMinutes(total, lang), date: day });
}
