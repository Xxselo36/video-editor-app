"use client";
/**
 * The account while plans are sold: the order that isn't settled, the plan,
 * "Dein Vertrag". A chunk of its own (components/billing/AccountView): the
 * closed beta's account never loads it.
 */
import { OrderCard } from "@/components/billing/OrderCard";
import type { Me } from "@/lib/account";
import { ContractSection } from "./ContractSection";
import { PlanCard } from "./PlanCard";

export function AccountPlan({ me }: { me: Me }) {
  return (
    <>
      <OrderCard me={me} order={me.order ?? null} />
      <PlanCard me={me} />
      <ContractSection me={me} />
    </>
  );
}
