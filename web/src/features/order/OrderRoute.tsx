"use client";
/**
 * /pricing/order?plan=: ordering a plan, for whom plans are for sale and who
 * has an account (signed out: to the sign-in, and back here). Everybody else
 * finds no such page, as the server answers them (lib/account useForSale).
 */
import { Suspense } from "react";
import { notFound, useSearchParams } from "next/navigation";
import { AppGate } from "@/components/auth/AppGate";
import { useForSale } from "@/lib/account";
import { OrderView, useOrderViewSoon } from "./lazy";
import { useSay } from "./messages";
import { planOf } from "./plans";
import { SaleUnknown } from "./SaleUnknown";

export function OrderRoute() {
  useOrderViewSoon();
  const forSale = useForSale();
  if (forSale === false) notFound();
  if (forSale === null) return <SaleUnknown />;
  return (
    <AppGate>
      <Suspense fallback={<SaleUnknown />}>
        <Asked />
      </Suspense>
    </AppGate>
  );
}

function Asked() {
  const { say } = useSay();
  const plan = planOf(useSearchParams().get("plan"));
  return <OrderView key={plan} plan={plan} change={false} crumb={say("crumb")} />;
}
