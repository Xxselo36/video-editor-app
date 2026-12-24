"use client";
/**
 * /app/account/plan: changing the plan, in two steps. First the list of plans,
 * in the app shell; then (/app/account/plan/[plan]) the order page of the
 * change, outside it (./Frame says why). For whom plans are for sale; nobody
 * else finds such a page, signed out neither (components/auth/AppGate).
 */
import { useEffect } from "react";
import { notFound, useRouter } from "next/navigation";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { AppPage } from "@/components/AppPage";
import { MessageCard } from "@/components/billing/Message";
import { PlanPicker, PlanPickerSkeleton } from "@/components/billing/PlanPicker";
import { CONTROL_TOUCH, EMPTY_TINT, EmptyState } from "@/components/EmptyState";
import { PageTitle } from "@/components/PageTitle";
import { AppShell } from "@/components/shell/AppShell";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { refreshMe, useForSale, useMe, useNothingForSale } from "@/lib/account";
import { ACCOUNT_PATH } from "@/lib/paths";
import { blockedBy } from "@/lib/selling/wayToPay";
import { CantChange } from "./CantChange";
import { OrderView, useOrderViewSoon } from "./lazy";
import { planOf } from "./plans";
import { SaleUnknown } from "./SaleUnknown";
import s from "./order.module.css";

export function ChangeRoute({ plan: asked }: { plan?: string }) {
  useOrderViewSoon();
  const t = useT();
  const forSale = useForSale();
  const plan = planOf(asked);
  if (useNothingForSale()) notFound();
  if (forSale === null) return <SaleUnknown />;
  if (plan) return <OrderView key={plan} plan={plan} change crumb={t("app.account.changePlan")} />;
  return (
    <AppShell>
      <PickAnother />
    </AppShell>
  );
}

function PickAnother() {
  const t = useT();
  const router = useRouter();
  const { me, status } = useMe();
  const title = t("app.account.changePlan");
  // Nothing to change: the list on the price page is for a first plan.
  const none = me?.contract === null;
  useEffect(() => {
    if (none) router.replace("/pricing");
  }, [none, router]);
  const blocked = me && blockedBy(me);
  return (
    <AppPage width="2xl">
      <div className={s.change}>
        <Link href={ACCOUNT_PATH} className={cx(CONTROL_TOUCH, s.back)}>
          <Icon icon={ChevronLeft} size={18} />
          {t("app.account.title")}
        </Link>
        <PageTitle bar={title}>{title}</PageTitle>
        {blocked ? (
          <MessageCard>
            <CantChange reason={blocked} />
          </MessageCard>
        ) : me?.contract ? (
          <PlanPicker />
        ) : !none && (me || status === "error") ? (
          <EmptyState testId="plan-unreachable" title={t("app.account.loadFailed")} alert>
            <button type="button" className={EMPTY_TINT} onClick={() => void refreshMe()}>
              {t("app.errors.tryAgain")}
            </button>
          </EmptyState>
        ) : (
          <PlanPickerSkeleton />
        )}
      </div>
    </AppPage>
  );
}
