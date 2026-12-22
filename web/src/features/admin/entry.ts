/**
 * The way into the owner's dashboard: its address, its name and the row's
 * line in Einstellungen (./OwnerRow). Apart from the dashboard's own words
 * (./messages), which load only with it.
 */
import type { Lang } from "@/i18n";

/** The dashboard is for one reader: German, and English as everywhere the
 *  fallback (the other languages of the app read it in English). */
export type DashLang = "de" | "en";
export const dashLang = (lang: Lang): DashLang => (lang === "de" ? "de" : "en");

export const ADMIN_PATH = "/app/admin";
/** The same word in both languages. */
export const ADMIN_TITLE = "Admin";
export const OWNER_ROW: Record<DashLang, string> = {
  en: "Beta list, costs, videos · only for you",
  de: "Beta-Liste, Kosten, Videos · nur für dich",
};
