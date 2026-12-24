/**
 * An order that isn't settled, watched and paid: for the page "Bestellt, noch
 * nicht bezahlt" and the card on top of the account.
 */
import { useEffect, useEffectEvent, useState } from "react";
import { translate } from "@/i18n";
import { describeError } from "@/lib/errors";
import { Refusal, refusedWith } from "@/lib/selling/ask";
import { currentOrder, payAgain } from "@/lib/selling/orders";
import type { Order } from "@/lib/selling/types";
import { useCameBack } from "@/lib/useCameBack";
import { useSay } from "./messages";

const FIRST_MINUTE_MS = 60_000;
const OFTEN_MS = 2_000;
const SELDOM_MS = 10_000;
/** One failure is a hiccup, a sign-in that is renewed for example. */
const HICCUPS = 3;

/** Asks what has become of the account's order while `on`: every 2 s in the
 *  first minute, then every 10 s, only while the page is in view, and at once
 *  when it comes back into view (from the bank's app, from another tab).
 *  `lost`: several times in a row there was no answer. */
export function useAsking(on: boolean, hear: (order: Order | null) => void | Promise<void>, lost?: () => void): void {
  const heard = useEffectEvent(hear);
  const silence = useEffectEvent(() => lost?.());
  useEffect(() => {
    if (!on) return;
    const since = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let asking = false;
    let over = false;
    let failures = 0;
    const ask = async () => {
      clearTimeout(timer);
      if (asking || over || document.hidden) return;
      asking = true;
      let again = true;
      try {
        const order = await currentOrder();
        failures = 0;
        if (!over) await heard(order);
      } catch (e) {
        // Most failures pass, and the next answer says how it stands. Not
        // when nobody is signed in any more, or billing went off.
        failures += 1;
        if (failures >= HICCUPS && !over) {
          silence();
          again = !(e instanceof Refusal && [401, 403, 404].includes(e.status));
        }
      }
      asking = false;
      if (again && !over && !document.hidden) {
        timer = setTimeout(ask, Date.now() - since < FIRST_MINUTE_MS ? OFTEN_MS : SELDOM_MS);
      }
    };
    const look = () => void ask();
    look();
    document.addEventListener("visibilitychange", look);
    return () => {
      over = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [on]);
}

/** "Jetzt bezahlen" and "Zahlung freigeben": to Stripe's page of the order.
 *  `over`: it can't be paid any more. */
export function usePay(over: () => void): { pay: () => void; busy: boolean; said: string | null } {
  const { say, lang } = useSay();
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  useCameBack(() => setBusy(false));
  const pay = async () => {
    setBusy(true);
    setSaid(null);
    try {
      // The button stays busy until the other page is there.
      window.location.assign(await payAgain());
    } catch (e) {
      setBusy(false);
      if (refusedWith(e, "order_ended") || refusedWith(e, "no_order")) over();
      else if (refusedWith(e, "order_busy")) setSaid(say("busy"));
      else setSaid(describeError(e, (key, vars) => translate(lang, key, vars), { lang }));
    }
  };
  return { pay: () => void pay(), busy, said };
}
