/**
 * What /app/new shows an account: the upload card ("open"), or in the
 * closed beta the panel of an account that isn't approved ("none",
 * ./NoAccessPanel), and until GET /me says which the page's skeleton
 * ("wait"), so the card never shows first and then goes.
 *
 * Nobody is locked out by mistake: only the server's own no reads "none"
 * (lib/access isClosedOut). /me failing, from an older backend, or slower
 * than PATIENCE_MS is "open", as before accounts; the server refuses what
 * it has to before a byte goes up. Once open, only that no closes the card
 * again: a retry of a failed /me must not take a pick off the screen.
 * Accounts off: "open" from the first render, nothing is waited for.
 */
import { useEffect, useState } from "react";
import { isClosedOut } from "@/lib/access";
import { useMe } from "@/lib/account";
import { AUTH_ENABLED } from "@/lib/auth";

export type StartGate = "open" | "wait" | "none";

/** How long the skeleton waits for /me (usually there within half a
 *  second; the card's own chunk loads meanwhile). */
const PATIENCE_MS = 4_000;

export function useStartGate(): StartGate {
  const { me, status } = useMe();
  const [settled, setSettled] = useState(!AUTH_ENABLED);
  if (!settled && (me !== null || status === "error")) setSettled(true);
  useEffect(() => {
    if (settled) return;
    const id = setTimeout(() => setSettled(true), PATIENCE_MS);
    return () => clearTimeout(id);
  }, [settled]);
  if (isClosedOut(me)) return "none";
  return settled ? "open" : "wait";
}
