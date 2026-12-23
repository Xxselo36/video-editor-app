// Moved from app/app/page.tsx (UX4).
import { useLang, useT } from "@/i18n";
import { accessOf, isOwner, minutesOf } from "@/lib/access";
import { fmtMinutes, useBillingConfig, useMe } from "@/lib/account";
import { useDeEn, type DeEn } from "@/lib/i18n/deEn";
import { ACCOUNT_PATH } from "@/lib/paths";
import { wayToPay } from "@/lib/selling/wayToPay";

/** A plan is ordered already: nobody is asked to choose one again. (In German
 *  and English, as everything around an order is.) */
const ORDERED: Record<DeEn, { open: string; paid: string }> = {
  en: { open: "Your order isn't paid yet", paid: "Your plan starts in a moment" },
  de: { open: "Deine Bestellung ist noch nicht bezahlt", paid: "Dein Tarif startet gleich" },
};

/** Where a video is picked: the minutes left (→ account), in the closed
 *  beta "Noch 214 von 300 Beta-Minuten", with a plan those of its period;
 *  or, when uploads need a plan, the way to one (wayToPay). Null for the
 *  owner (none to run out of) and wherever minutes aren't counted. `lang`:
 *  what the text is written in, where that isn't the app's language. */
export function useMinutesHint(): { href: string; text: string; lang?: DeEn } | null {
  const t = useT();
  const lang = useLang();
  const own = useDeEn();
  const { me } = useMe();
  const billing = useBillingConfig();
  const minutes = minutesOf(me);
  if (minutes) {
    const left = fmtMinutes(minutes.left, lang);
    return {
      href: "/app/account",
      text:
        accessOf(me) === "beta"
          ? t("app.billing.betaMinutesLeft", { left, total: fmtMinutes(minutes.total, lang) })
          : t("app.billing.minutesLeft", { n: left }),
    };
  }
  if (billing?.enabled && me?.billing?.enabled && me.billing.enforce && !me.plan && !isOwner(me)) {
    const state = me.order?.state;
    if (state === "paid") return { href: ACCOUNT_PATH, text: ORDERED[own].paid, lang: own };
    if (state === "open") return { href: wayToPay(me), text: ORDERED[own].open, lang: own };
    return { href: wayToPay(me), text: t("app.billing.choosePlan") };
  }
  return null;
}
