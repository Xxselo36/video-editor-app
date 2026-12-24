/**
 * How the account's order stands, for the pages that aren't the account:
 * where a video is picked, and the window that says why one can't go up (the
 * account's card asks for itself: components/billing/OrderCard).
 *
 * GET /me reads an order that isn't settled from Stripe before it answers. So
 * it is asked again when its answer is older than a moment, when somebody
 * looks at the page again (they may have paid in another tab), and for a
 * while meanwhile, as long as the order goes on by itself.
 */
import { useEffect, useState } from "react";
import { meAgeMs, refreshMe, type Me } from "@/lib/account";
import { FRESH_MS, standingOf, type Standing } from "./wayToPay";

const AGAIN_MS = 5_000;
/** Two minutes: after that it is something only time or the account's card
 *  helps with. */
const TIMES = 24;

export function useOrderStanding(me: Me | null): Standing | null {
  const standing = standingOf(me?.order);
  // What this page was opened with, when that was heard a while ago: nobody
  // is told on its word that they haven't paid.
  const [old] = useState(() => (meAgeMs() > FRESH_MS ? me : null));
  const waits = standing !== null;
  const stale = waits && me === old;
  const goesOn = standing === "checking" || standing === "starting";
  useEffect(() => {
    if (!waits) return;
    const look = () => {
      if (document.visibilityState === "visible") void refreshMe();
    };
    if (stale) look();
    let left = goesOn ? TIMES : 0;
    const timer = setInterval(() => (left-- > 0 ? look() : clearInterval(timer)), AGAIN_MS);
    document.addEventListener("visibilitychange", look);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [waits, stale, goesOn]);
  return stale && standing === "unpaid" ? "checking" : standing;
}
