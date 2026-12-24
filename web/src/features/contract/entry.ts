/**
 * The two ways out of a contract by name. Apart from the words of the pages
 * behind them (./messages), which load only with those: these stand in the
 * footer of every page.
 */
import type { DeEn } from "@/lib/i18n/deEn";

/** The German words are the law's (§ 312k and § 356a BGB): never reword
 *  them, and put nothing else into such a link. */
export const WAYS_OUT: Record<DeEn, { cancel: string; withdraw: string }> = {
  en: { cancel: "Cancel contracts here", withdraw: "Withdraw from contract" },
  de: { cancel: "Verträge hier kündigen", withdraw: "Vertrag widerrufen" },
};
