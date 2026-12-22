/**
 * Clerk's words for the sign-in form that also makes an account (its
 * "combined" form, ./ClerkAuthForm). Where a language has no title for
 * that form Clerk shows an English one: the plain form's title instead.
 * And no subtitle, as in Clerk's English: some languages say "welcome
 * back" there, to somebody who may be here for the first time.
 */
import type { LocalizationResource } from "@clerk/nextjs/types";

export function combinedWords(res: LocalizationResource): LocalizationResource {
  const start = res.signIn?.start;
  return {
    ...res,
    signIn: { ...res.signIn, start: { ...start, titleCombined: start?.titleCombined ?? start?.title, subtitleCombined: "" } },
  };
}
