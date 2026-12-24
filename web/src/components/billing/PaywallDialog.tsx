"use client";
import Link from "next/link";
import { orderedOf } from "@/features/order/ordered";
import { useLang, useT } from "@/i18n";
import { plansOffered, useMe, type Paywall } from "@/lib/account";
import { useDeEn } from "@/lib/i18n/deEn";
import { tooFewText } from "@/lib/minutes";
import { canGrow, wayToPay } from "@/lib/selling/wayToPay";
import { cx } from "@/components/ui/cx";
import { Dialog } from "@/components/ui/Dialog";
import { PHRASES } from "@/components/ui/phrases";

/** Upload refused with 402: no plan, or not enough minutes left. In the
 *  closed beta nothing is sold, so only the minutes can be missing (the
 *  pick-time check usually said so already, on the card): how many, when
 *  new ones come, and no way to the plans. Nor for whoever has the biggest
 *  one. Whoever has ordered a plan already is told how that stands. The way
 *  on closes it: it lies over every /app page (features/upload/UploadPaywall),
 *  the next one, too. */
export function PaywallDialog({ paywall, onClose }: { paywall: Paywall; onClose: () => void }) {
  const t = useT();
  const lang = useLang();
  const { me } = useMe();
  const ordered = orderedOf(me, useDeEn());

  const quota = paywall.code === "quota_exceeded";
  const plans = !quota || (plansOffered(me) && canGrow(me));
  const waits = quota ? null : ordered;

  return (
    <Dialog
      onClose={onClose}
      labelledBy="paywall-title"
      testId="dialog-paywall"
      panelClassName={cx("w-full max-w-sm rounded-2xl p-6", PHRASES)}
      panelStyle={{
        background: "var(--surface-1)",
        border: "1px solid var(--border-hover)",
        boxShadow: "var(--shadow-glow)",
      }}
    >
      <div
        id="paywall-title"
        lang={waits?.lang}
        className="mb-2 text-lg font-bold"
        style={{ color: "var(--text-strong)" }}
      >
        {waits ? waits.title : t(quota ? "app.paywall.quotaTitle" : "app.paywall.subscriptionTitle")}
      </div>
      <p lang={waits?.lang} className="mb-6 text-pretty text-sm leading-relaxed" style={{ color: "var(--text-body)" }}>
        {waits ? waits.text : quota ? tooFewText(paywall, me, t, lang) : t("app.paywall.subscriptionBody")}
      </p>
      <div className="flex flex-col gap-2 sm:flex-row-reverse">
        {plans && (
          <Link
            href={ordered?.href ?? wayToPay(me)}
            onClick={onClose}
            lang={ordered?.lang}
            className="flex-1 rounded-xl px-4 py-3 text-center text-sm font-semibold"
            style={{ background: "var(--brand-solid)", color: "white" }}
          >
            {ordered?.go ?? t(me?.contract ? "app.account.changePlan" : "app.paywall.seePlans")}
          </Link>
        )}
        <button
          onClick={onClose}
          data-testid="dialog-close"
          className="flex-1 rounded-xl px-4 py-3 text-sm"
          style={{
            background: "var(--surface-2)",
            color: "var(--text-body)",
            border: "1px solid var(--border)",
          }}
        >
          {t(plans ? "app.paywall.close" : "common.videoModal.close")}
        </button>
      </div>
    </Dialog>
  );
}
