"use client";
import { SectionLabel } from "@/components/ui/Card";
import { useLang, useT } from "@/i18n";
import { fmtDate, fmtMinutes, type MeAccess } from "@/lib/account";

/** The closed beta's grant: its minutes every month, and until when. An
 *  account can have it beside a plan. */
export function BetaBlock({ beta }: { beta: NonNullable<MeAccess["beta"]> }) {
  const t = useT();
  const lang = useLang();
  const until = fmtDate(beta.until, lang);
  return (
    <div data-testid="account-beta">
      <SectionLabel className="mb-1">{t("app.account.betaAccess")}</SectionLabel>
      {beta.minutes_per_month !== undefined && (
        <div className="text-balance text-2xl font-bold">
          {t("app.account.betaMonthly", { n: fmtMinutes(beta.minutes_per_month, lang) })}
        </div>
      )}
      {until && <div className="mt-1 text-sm text-[var(--text-body)]">{t("app.account.betaUntil", { date: until })}</div>}
    </div>
  );
}
