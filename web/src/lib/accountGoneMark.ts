/** What the mark of ./accountGone says, and who sets it and takes it away. */
import { DELETED_PATH, GONE_KEY } from "./accountGone";

/** Whose account it was; `plan`: one ended with it. */
export type Gone = { id: string | null; plan: boolean };

/** What another tab has said already stays: whose, and that a plan ended. */
export function markGone({ id, plan }: Gone): void {
  const known = readGone();
  try {
    localStorage.setItem(GONE_KEY, JSON.stringify({ id: known?.id ?? id, plan: plan || known?.plan === true }));
  } catch {
    /* no room, or storage blocked: this tab knows it (leaveAccount) */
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
  try {
    return goneOf(localStorage.getItem(GONE_KEY));
  } catch {
    return null;
  }
}

/** The page that says so, and that a plan ended with it. */
export const deletedPage = (plan = false): string => (plan || readGone()?.plan ? `${DELETED_PATH}?plan=1` : DELETED_PATH);

/** It was said: from here on this browser is like any other. */
export function forgetGone(): void {
  try {
    localStorage.removeItem(GONE_KEY);
  } catch {
    /* storage blocked: there is none */
  }
}

/** `userId` is signed in: what was to be said of another account is over. */
export function signedInAfter(userId: string): void {
  const gone = readGone();
  if (gone && gone.id !== userId) forgetGone();
}
