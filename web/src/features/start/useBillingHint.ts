// Moved from app/app/page.tsx (UX4).
import { useLang, useT } from "@/i18n";
import { isOwner, minutesOf } from "@/lib/access";
import { fmtMinutes, useBillingConfig, useMe } from "@/lib/account";

/** Billing on: minutes left this period (→ account), or — when uploads
 *  need a plan — the way to one (→ pricing). Null otherwise. */
export function useBillingHint(): { href: string; text: string } | null {
  const t = useT();
  const lang = useLang();
  const { me } = useMe();
  const billing = useBillingConfig();
  if (!billing?.enabled || !me?.billing?.enabled) return null;
  const minutes = minutesOf(me);
  if (minutes) {
    return {
      href: "/app/account",
      text: t("app.billing.minutesLeft", { n: fmtMinutes(minutes.left, lang) }),
    };
  }
  // (The owner needs no plan.)
  if (!me.plan && me.billing.enforce && !isOwner(me)) return { href: "/pricing", text: t("app.billing.choosePlan") };
  return null;
}
