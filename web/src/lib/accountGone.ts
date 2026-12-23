/**
 * "The account of this browser was deleted", from that moment until the page
 * that says so (/deleted) has said it. Clerk signs the account out by itself
 * sooner or later, in every tab, and the app sends whoever is signed out to
 * the sign-in page: nobody who has just deleted their account may end up
 * there without a word (components/auth/AppGate,
 * features/settings/leaveAccount).
 *
 * The mark is in this tab's memory and in localStorage: that is where other
 * tabs hear of it ("storage"), and a tab the phone had put away finds it.
 */
export const DELETED_PATH = "/deleted";
export const GONE_KEY = "cleocuts.deletedAccount";

/** Whose account it was; `plan`: one ended with it. */
export type Gone = { id: string | null; plan: boolean };

let here: Gone | null = null;

export function markGone(gone: Gone): void {
  here = gone;
  try {
    localStorage.setItem(GONE_KEY, JSON.stringify(gone));
  } catch {
    /* storage blocked: this tab knows it */
  }
}

export function goneOf(text: string | null): Gone | null {
  try {
    const it = JSON.parse(text ?? "null") as Partial<Gone> | null;
    return it && typeof it === "object" ? { id: typeof it.id === "string" ? it.id : null, plan: it.plan === true } : null;
  } catch {
    return null;
  }
}

export function readGone(): Gone | null {
  if (here) return here;
  try {
    return goneOf(localStorage.getItem(GONE_KEY));
  } catch {
    return null;
  }
}

/** The page that says it; null: no account was deleted here. */
export function farewell(): string | null {
  const gone = readGone();
  return gone && `${DELETED_PATH}${gone.plan ? "?plan=1" : ""}`;
}

/** It was said, or somebody else is signed in: from here on this browser is
 *  like any other. */
export function forgetGone(): void {
  here = null;
  try {
    localStorage.removeItem(GONE_KEY);
  } catch {
    /* storage blocked: there is none */
  }
}
