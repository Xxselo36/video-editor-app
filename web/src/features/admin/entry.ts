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
/** On the page itself while the server can't tell who is signed in. */
export const WHO_UNKNOWN: Record<DashLang, string> = {
  en: "Who you are can't be checked right now. We'll try again by ourselves in a minute.",
  de: "Wer du bist, lässt sich gerade nicht prüfen. In einer Minute versuchen wir es von selbst noch mal.",
};
export const OWNER_ROW: Record<DashLang, string> = {
  en: "Beta list, costs, videos · only for you",
  de: "Beta-Liste, Kosten, Videos · nur für dich",
};
