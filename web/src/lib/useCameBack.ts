import { useEffect, useEffectEvent } from "react";

/** The page comes back from the browser's cache as it was left, on the way to
 *  one of Stripe's: with a button that waits, and what it said about the order
 *  or the contract. */
export function useCameBack(then: () => void): void {
  const back = useEffectEvent(then);
  useEffect(() => {
    const shown = (e: PageTransitionEvent) => {
      if (e.persisted) back();
    };
    window.addEventListener("pageshow", shown);
    return () => window.removeEventListener("pageshow", shown);
  }, []);
}
