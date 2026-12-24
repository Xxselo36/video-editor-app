/**
 * An e-mail address as somebody types or pastes it, without what isn't part
 * of it: the invisible signs that come along when it is copied (a contacts
 * app puts direction marks around it, a web page soft hyphens into it), a
 * "mailto:", spaces around it; and its apostrophe an apostrophe, whatever a
 * phone or a word processor made of it. Refused for one of these it would
 * look right, and nobody could tell why. The server does the same
 * (backend/identity.py as_typed), but takes no invisible sign out of the
 * middle of an address.
 */
export const typedEmail = (text: string): string =>
  text
    .replace(/[\u2019\u2018\u02BC\u00B4]/g, "'")
    .normalize("NFKC")
    .replace(/\p{Cf}/gu, "")
    .trim()
    .replace(/^mailto:\s*/i, "");
