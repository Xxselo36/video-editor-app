"use client";
/**
 * /pricing/order/[plan]: ordering a plan, for whom plans are for sale and who
 * has an account (signed out: to the sign-in, and back here); without a plan
 * the order that waits for its payment. Everybody else finds no such page, as
 * the server answers them (lib/account useNothingForSale).
 */
import { notFound } from "next/navigation";
import { AppGate } from "@/components/auth/AppGate";
import { useForSale, useNothingForSale } from "@/lib/account";
import { OrderView, useOrderViewSoon } from "./lazy";
import { useSay } from "./messages";
import { planOf } from "./plans";
import { SaleUnknown } from "./SaleUnknown";

export function OrderRoute({ plan: asked }: { plan?: string }) {
  useOrderViewSoon();
  const { say } = useSay();
  const forSale = useForSale();
  if (useNothingForSale()) notFound();
  if (forSale === null) return <SaleUnknown />;
  const plan = planOf(asked);
  return (
    <AppGate>
      <OrderView key={plan} plan={plan} change={false} crumb={say("crumb")} />
    </AppGate>
  );
}
