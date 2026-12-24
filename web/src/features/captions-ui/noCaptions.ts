/**
 * A video in a language without captions (Thai, Arabic …: lib/captions
 * hasCaptions): cut and exported like any other, only without them. The app
 * says so where somebody would look for them: under the spoken language they
 * pick, under the Vorschau's frame, and in the editor's two tabs.
 */
import type { TFn } from "@/i18n";
import { hasCaptions } from "@/lib/captions/scripts";
import { languageInText } from "@/features/start/languages";

/** That sentence for `lang` (a code), in the UI language `ui`; null for a language with captions. */
export function noCaptionsText(lang: string | null | undefined, t: TFn, ui: string): string | null {
  return !lang || lang === "auto" || hasCaptions(lang) ? null : t("app.captions.noneFor", { lang: languageInText(lang, ui) });
}
