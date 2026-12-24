"use client";
import { useState } from "react";
import Link from "next/link";
import { useLang, useT } from "@/i18n";
import { plansOffered, useMe, type Paywall } from "@/lib/account";
import { tooFewText } from "@/lib/minutes";
import { ACCOUNT_PATH } from "@/lib/paths";
import { useOrderStanding } from "@/lib/selling/useOrderStanding";
import { canGrow, ORDER_STANDS, wayToPay } from "@/lib/selling/wayToPay";
import { cx } from "@/components/ui/cx";
import { Dialog } from "@/components/ui/Dialog";
import { PHRASES } from "@/components/ui/phrases";

/** What to do about an order that waits. */
const ORDERED = {
  unpaid: "app.paywall.unpaidBody",
  checking: "app.paywall.checkingBody",
  starting: "app.paywall.startingBody",
  save: "app.paywall.saveBody",
} as const;

/** Upload refused with 402: no plan, or not enough minutes left. In the
 *  closed beta nothing is sold, so only the minutes can be missing (the
 *  pick-time check usually said so already, on the card): how many, when
 *  new ones come, and no way to the plans. Nor for whoever has the biggest
 *  one. Who has ordered a plan already isn't asked to choose one: how the
 *  order stands, and that the plan runs when it starts meanwhile. The way on
 *  closes it: it lies over every /app page (features/upload/UploadPaywall),
 *  the next one, too. */
export function PaywallDialog({ paywall, onClose }: { paywall: Paywall; onClose: () => void }) {
  const t = useT();
  const lang = useLang();
  const { me } = useMe();

  const quota = paywall.code === "quota_exceeded";
  const standing = useOrderStanding(me);
  // (A plan that was known before and is refused all the same is over.)
  const [had] = useState(Boolean(me?.plan));
  const started = !quota && !had && Boolean(me?.plan);
  const order = quota || started ? null : standing;
  const plans = quota ? plansOffered(me) && canGrow(me) : !started && !order;
  const way =
    order === "unpaid"
      ? { href: wayToPay(me), text: t("app.paywall.toOrder") }
      : order
        ? { href: ACCOUNT_PATH, text: t("app.paywall.toAccount") }
        : plans
          ? { href: wayToPay(me), text: t(me?.contract ? "app.account.changePlan" : "app.paywall.seePlans") }
          : null;
  const [title, body] = started
    ? (["app.paywall.startedTitle", "app.paywall.startedBody"] as const)
    : order
      ? [ORDER_STANDS[order], ORDERED[order]]
      : (["app.paywall.subscriptionTitle", "app.paywall.subscriptionBody"] as const);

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
      <div aria-live="polite">
        <div
          id="paywall-title"
          className="mb-2 text-balance text-lg font-bold"
          style={{ color: "var(--text-strong)" }}
        >
          {t(quota ? "app.paywall.quotaTitle" : title)}
        </div>
        <p className="mb-6 text-pretty text-sm leading-relaxed" style={{ color: "var(--text-body)" }}>
          {quota ? tooFewText(paywall, me, t, lang) : t(body)}
        </p>
      </div>
      <div className="flex flex-col gap-2 sm:flex-row-reverse">
        {way && (
          <Link
            href={way.href}
            onClick={onClose}
            className="flex-1 rounded-xl px-4 py-3 text-center text-sm font-semibold"
            style={{ background: "var(--brand-solid)", color: "white" }}
          >
            {way.text}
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
          {t(way ? "app.paywall.close" : "common.videoModal.close")}
        </button>
      </div>
    </Dialog>
  );
}
