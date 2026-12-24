/**
 * "The account of this browser was deleted", from that moment until the page
 * that says so (/deleted) has said it. Clerk signs the account out by itself
 * sooner or later, in every tab, and the app sends whoever is signed out to
 * the sign-in page: nobody who has just deleted their account may end up
 * there without a word (components/auth/AppGate).
 *
 * A mark in localStorage: there other tabs hear of it ("storage"), and a tab
 * the phone had put away finds it. Here is only what every screen of the app
 * loads first; what the mark says is ./accountGoneMark.
 */
export const DELETED_PATH = "/deleted";
export const GONE_KEY = "cleocuts.deletedAccount";

export function isGone(): boolean {
  try {
    return localStorage.getItem(GONE_KEY) !== null;
  } catch {
    return false; // storage blocked: nobody can be signed in either
  }
}
