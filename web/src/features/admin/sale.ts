/**
 * What the sale's card says and offers (./sections/Sale), from the server's
 * `sale` (backend/orders.py sale_block).
 */
import { FlaskConical, ListChecks, Pause, Store, TriangleAlert, type LucideIcon } from "lucide-react";
import { dayYear, ms } from "./format";
import type { DashLang } from "./entry";
import type { AdminKey, Say } from "./messages";
import { SALE_HINTS, type Overview, type Sale, type SaleMissing } from "./types";

/** Not the server's: this build of the site still says "closed beta"
 *  (lib/auth BILLING_COPY). */
export type Needed = SaleMissing | "site";

export type SaleView = {
  icon: LucideIcon;
  /** The tile's colour (settings.module.css); plain: the brand's. */
  tone?: "done" | "warn" | "danger";
  title: string;
  text: string | null;
  /** What has to be done first, a sentence each. */
  needs: string[];
  /** What is worth doing beside it, whether or not anybody sells. */
  hints: string[];
  /** Its one button. `asks`: not without a question. */
  button: { open: boolean; label: string; strong: boolean; asks?: { title: string; text: string; yes: string } } | null;
};

/** Is the card there? Until the overview has said so: for whom plans are sold. */
export const saleShown = (overview: Overview | undefined | null, selling: boolean): boolean => (overview ? Boolean(overview.sale) : selling);

/** The five things a price can have wrong are one to the owner. */
const wordsFor = (need: Needed): AdminKey => (need.startsWith("price_") ? "sale.needs.price" : (`sale.needs.${need}` as AdminKey));

/** `siteReady`: the site speaks of plans, not of a closed beta. */
export function saleView(sale: Sale, { t, lang, siteReady, sellsToMe }: { t: Say; lang: DashLang; siteReady: boolean; sellsToMe: boolean }): SaleView {
  const start = { title: t("sale.ask.start"), text: t("sale.ask.startBody"), yes: t("sale.ask.startYes") };
  const pause = { open: false, label: t("sale.pause"), strong: false, asks: { title: t("sale.ask.pause"), text: t("sale.ask.pauseBody"), yes: t("sale.pause") } };
  const at = ms(sale.since);
  const date = at === null ? null : dayYear(at, lang);
  // The site is the last thing to change, right before the start.
  const waits: Needed[] = sale.state === "ready" && !siteReady ? ["site"] : sale.missing;
  const needs = [...new Set(waits.map((need) => t(wordsFor(need))))];
  const hints = SALE_HINTS.filter((hint) => sale.hints?.includes(hint)).map((hint) => t(`sale.hints.${hint}`));

  if (needs.length) {
    return sale.started
      ? { icon: TriangleAlert, tone: "danger", title: t("sale.still"), text: t("sale.stillBody"), needs, hints, button: pause }
      : { icon: ListChecks, title: t("sale.missing"), text: sellsToMe ? t("sale.onlyYou") : null, needs, hints, button: null };
  }
  switch (sale.state) {
    case "open":
      return { icon: Store, tone: "done", title: t("sale.open"), text: date && t("sale.openBody", { date }), needs, hints, button: pause };
    case "paused":
      return {
        icon: Pause,
        tone: "warn",
        title: t("sale.paused"),
        text: date ? t("sale.pausedSince", { date }) : t("sale.pausedBody"),
        needs,
        hints,
        button: { open: true, label: t("sale.resume"), strong: true },
      };
    case "test":
      return { icon: FlaskConical, title: t("sale.test"), text: t("sale.testBody"), needs, hints, button: null };
    default:
      return { icon: Store, title: t("sale.ready"), text: t("sale.readyBody"), needs, hints, button: { open: true, label: t("sale.start"), strong: true, asks: start } };
  }
}
