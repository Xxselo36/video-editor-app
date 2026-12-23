"use client";
/**
 * The account while plans are sold: the order that isn't settled, the plan,
 * "Dein Vertrag". A chunk of its own (components/billing/AccountView): the
 * closed beta's account never loads it.
 */
import { useEffect } from "react";
import { OrderCard } from "@/components/billing/OrderCard";
import { refreshMe, type Me } from "@/lib/account";
import { ContractSection } from "./ContractSection";
import { PlanCard } from "./PlanCard";

export function AccountPlan({ me }: { me: Me }) {
  // A contract goes on elsewhere, too (a month passes, Stripe's pages in
  // another tab): asked again when this shows and when its tab is looked at
  // again.
  useEffect(() => {
    const ask = () => {
      if (document.visibilityState === "visible") void refreshMe();
    };
    ask();
    document.addEventListener("visibilitychange", ask);
    return () => document.removeEventListener("visibilitychange", ask);
  }, []);
  return (
    <>
      <OrderCard me={me} order={me.order ?? null} />
      <PlanCard me={me} />
      <ContractSection me={me} />
    </>
  );
}
