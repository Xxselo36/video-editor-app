// Moved from app/app/page.tsx (UX4).
import { useLang, useT } from "@/i18n";
import { accessOf, isOwner, minutesOf } from "@/lib/access";
import { fmtMinutes, useBillingConfig, useMe } from "@/lib/account";
import { ACCOUNT_PATH } from "@/lib/paths";
import { useOrderStanding } from "@/lib/selling/useOrderStanding";
import { ORDER_STANDS, wayToPay } from "@/lib/selling/wayToPay";

/** Where a video is picked: the minutes left (→ account), in the closed
 *  beta "Noch 214 von 300 Beta-Minuten", with a plan those of its period;
 *  or, when uploads need a plan, the way to one (wayToPay), and how the
 *  order stands that somebody has made already. Null for the owner (none to
 *  run out of) and wherever minutes aren't counted. */
export function useMinutesHint(): { href: string; text: string } | null {
  const t = useT();
  const lang = useLang();
  const { me } = useMe();
  const order = useOrderStanding(me);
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
    if (!order) return { href: wayToPay(me), text: t("app.billing.choosePlan") };
    return { href: order === "unpaid" ? wayToPay(me) : ACCOUNT_PATH, text: t(ORDER_STANDS[order]) };
  }
  return null;
}
