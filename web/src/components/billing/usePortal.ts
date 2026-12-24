import { useState } from "react";
import { openPortal, refreshMe } from "@/lib/account";
import { useCameBack } from "@/lib/useCameBack";

/** "Abo verwalten": to Stripe's customer portal. Back from there the account
 *  is asked for anew: that is where a cancellation is taken back, or a payment
 *  made. */
export function usePortal(): { open: () => void; busy: boolean; failed: boolean } {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  useCameBack(() => {
    setBusy(false);
    void refreshMe();
  });
  const open = async () => {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try {
      await openPortal(); // leaves the page: it stays busy until then
    } catch {
      setBusy(false);
      setFailed(true);
    }
  };
  return { open: () => void open(), busy, failed };
}
