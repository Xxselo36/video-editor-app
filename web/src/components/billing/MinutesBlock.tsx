"use client";
/**
 * The minutes used in the running period: how many, a bar, and below it when
 * new ones come or until when these hold (`note`). The closed beta's card and
 * the plan's (features/contract/PlanCard) each word their own.
 */
import { SectionLabel } from "@/components/ui/Card";
import { useLang, useT } from "@/i18n";
import type { MinutesLeft } from "@/lib/access";
import { fmtMinutes } from "@/lib/account";

export function MinutesBlock({ minutes, label, note }: { minutes: MinutesLeft; label: string; note?: string | null }) {
  const t = useT();
  const lang = useLang();
  const usedPct = minutes.total > 0 ? Math.min(100, (minutes.used / minutes.total) * 100) : 0;
  const usage = t("app.account.usageOf", {
    used: fmtMinutes(minutes.used, lang),
    limit: fmtMinutes(minutes.total, lang),
  });
  return (
    <div data-testid="account-minutes">
      <SectionLabel className="mb-2">{label}</SectionLabel>
      <div className="mb-2 text-sm tabular-nums" style={{ color: "var(--text-body)" }}>
        {usage}
      </div>
      <div
        className="h-2 w-full overflow-hidden rounded-full"
        style={{ background: "var(--surface-2)" }}
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(usedPct)}
        aria-valuetext={usage}
      >
        <div
          className="h-full rounded-full"
          style={{
            width: `${usedPct}%`,
            background: usedPct >= 90 ? "var(--warn)" : "var(--brand)",
          }}
        />
      </div>
      {note && (
        <div className="mt-2 text-xs" style={{ color: "var(--text-muted)" }}>
          {note}
        </div>
      )}
    </div>
  );
}
