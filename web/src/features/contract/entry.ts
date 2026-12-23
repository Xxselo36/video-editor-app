/**
 * The two ways out of a contract by name, and the language of the pages
 * behind them. Apart from those pages' own words (./messages), which load
 * only with them: these stand in the footer of every page.
 */
import type { Lang } from "@/i18n";
import type { FormLang } from "@/lib/selling/types";

/** Both forms, their receipts and "Dein Vertrag" are there in German and
 *  English, as the legal pages are: the other languages read English. */
export const formLang = (lang: Lang): FormLang => (lang === "de" ? "de" : "en");

/** The German words are the law's (§ 312k and § 356a BGB): never reword
 *  them, and put nothing else into such a link. */
export const WAYS_OUT: Record<FormLang, { cancel: string; withdraw: string }> = {
  en: { cancel: "Cancel contracts here", withdraw: "Withdraw from contract" },
  de: { cancel: "Verträge hier kündigen", withdraw: "Vertrag widerrufen" },
};
