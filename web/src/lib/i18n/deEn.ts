/**
 * Words that are there in German and English alone, apart from the app's own
 * messages (src/i18n: 14 languages, English in every page's first load). They
 * load with the pages that say them: those around an order and a contract, in
 * the two languages of the server's mails and files about them, and the
 * owner's dashboard. All the other languages read English.
 */
import { useLang, type Lang } from "@/i18n";

export type DeEn = "de" | "en";
export const deEn = (lang: Lang): DeEn => (lang === "de" ? "de" : "en");
/** Which of the two this page speaks: what stands around such words (amounts,
 *  days, a button of the app's) has to be in the same one. */
export const useDeEn = (): DeEn => deEn(useLang());

/** The words by their key, "{name}" filled in. */
export type Say<Key extends string> = (key: Key, vars?: Record<string, string | number>) => string;

export const sayIn =
  <Key extends string>(messages: Record<Key, string>): Say<Key> =>
  (key, vars) => {
    let text = messages[key];
    if (vars) for (const [name, value] of Object.entries(vars)) text = text.split(`{${name}}`).join(String(value));
    return text;
  };
