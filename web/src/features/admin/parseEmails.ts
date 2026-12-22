/**
 * What the owner types or pastes into "Approve email address": one address
 * or several, however they are separated (commas, semicolons, spaces, new
 * lines), with the names and brackets a mail app copies along ("Lena
 * Example <lena@example.com>"). Whether an address really is one is the
 * server's to say (backend/identity.py normalize_email); this only catches
 * what plainly isn't, before anything is sent.
 */

/** At most this many per request (backend/admin_api.py MAX_EMAILS). */
export const MAX_EMAILS = 50;

const MAX_LENGTH = 320;
// Copied along from a web page or a chat: invisible, and no part of an address.
const INVISIBLE = /[\u200B-\u200D\u2060\uFEFF]/g;
// "Name <address>", the name up to the separator before it.
const NAMED = /([^<>,;\n]*)<\s*([^<>\s]+)\s*>/g;
const PLAUSIBLE = /^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$/;

/** The address of a "Name <address>", and any the "name" holds itself
 *  ("a@example.com Tom <tom@example.net>": both). */
const unname = (_: string, name: string, address: string) =>
  ` ${(name.match(/[^\s"']*@[^\s"']*/g) ?? []).join(" ")} ${address} `;

export type ParsedEmails = {
  /** Each address once, as first written. */
  valid: string[];
  /** What isn't one, as written. */
  invalid: string[];
};

export function parseEmails(text: string): ParsedEmails {
  const valid: string[] = [];
  const invalid: string[] = [];
  const seen = new Set<string>();
  const tokens = text
    .replace(INVISIBLE, "")
    .replace(NAMED, unname)
    .split(/[\s,;]+/)
    .map((raw) => raw.replace(/^[<("']+|[>)"'.:]+$/g, "").replace(/^mailto:/i, ""))
    .filter(Boolean);
  for (const token of tokens) {
    const key = token.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    (token.length <= MAX_LENGTH && PLAUSIBLE.test(token) ? valid : invalid).push(token);
  }
  return { valid, invalid };
}
