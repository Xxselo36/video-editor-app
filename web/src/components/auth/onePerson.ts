/**
 * A page is one person's. What it holds in memory is tied to no account (the
 * picked video and its frame, uploads, open editors, lists), and Clerk signs
 * in and out within the page. So it loads anew when somebody else signs in.
 * Whoever signs in again finds everything as it was, a running upload too.
 */
import { registerTokenGetter } from "@/lib/auth";
import { unload } from "@/lib/unload";

let person: string | null = null;
let over = false;

/** `userId` is signed in: is this their page? If not it loads anew. Until
 *  then the app isn't told of them, so it shows them nothing of what is here,
 *  and none of it is sent in their name. */
export function isTheirPage(userId: string): boolean {
  if (over) return false;
  person ??= userId;
  if (person === userId) return true;
  over = true;
  registerTokenGetter(null);
  unload.asks = false;
  // Not reload(): the second one in a tab crashes WebKit 26.0. (With its "#…"
  // the address would only be scrolled to.)
  window.location.replace(window.location.href.split("#")[0]);
  return false;
}
