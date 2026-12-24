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
  // another tab), and what was just declared is done at Stripe after the
  // answer: asked again when this shows, once more a little later, and when
  // its tab is looked at again.
  useEffect(() => {
    const ask = () => {
      if (document.visibilityState === "visible") void refreshMe();
    };
    ask();
    const again = setTimeout(ask, 5_000);
    document.addEventListener("visibilitychange", ask);
    return () => {
      clearTimeout(again);
      document.removeEventListener("visibilitychange", ask);
    };
  }, []);
  return (
    <>
      <OrderCard me={me} order={me.order ?? null} />
      <PlanCard me={me} />
      <ContractSection me={me} />
    </>
  );
}
