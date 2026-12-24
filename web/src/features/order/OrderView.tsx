"use client";
/**
 * An order page from its address on: what it finds there (./look), the page
 * itself, and what became of it. The same for a new contract and for a
 * change; who may see it, the routes say (./OrderRoute, ./ChangeRoute).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { notFound, useRouter } from "next/navigation";
import { MessagePage } from "@/components/billing/Message";
import { useDocumentTitle } from "@/components/DocumentTitle";
import type { PlanId } from "@/lib/account";
import { PAID_HREF, PLAN_PATH } from "@/lib/paths";
import type { Order } from "@/lib/selling/types";
import { screenTitle } from "@/lib/title";
import { useCameBack } from "@/lib/useCameBack";
import { Frame, OrderSkeleton } from "./Frame";
import { InsteadOf } from "./InsteadOf";
import { look, type Found } from "./look";
import { OpenOrder } from "./OpenOrder";
import { OrderForm, type Notice } from "./OrderForm";
import { rememberPick } from "./plans";
import { useAsking } from "./useOrder";

/** Every answer of ./look is a new view: empty ticks, a new token. */
type View = { found: Found; notice?: Notice; nth: number };

/** Key it by the plan. */
export function OrderView({ plan, change, crumb }: { plan: PlanId | null; change: boolean; crumb: string }) {
  const router = useRouter();
  const [view, setView] = useState<View | null>(null);
  const nth = useRef(0);

  // What was there stays until the answer is.
  const open = useCallback(
    async (notice?: Notice) => {
      const mine = ++nth.current;
      const found = await look(plan, change);
      if (mine !== nth.current) return;
      if (found.kind === "go") router.replace(found.to);
      else setView({ found, notice, nth: mine });
    },
    [plan, change, router],
  );
  useEffect(() => {
    void open();
    return () => {
      nth.current += 1; // too late for an answer
    };
  }, [open]);
  useEffect(() => {
    if (plan) rememberPick(plan);
  }, [plan]);
  // "Back" at Stripe can show this page as it was left: there is an order now.
  useCameBack(() => void open());
  useDocumentTitle(screenTitle(crumb));

  const found = view?.found;
  if (found?.kind === "off") notFound();
  return (
    <Frame crumb={crumb}>
      {!found || found.kind === "go" ? (
        <OrderSkeleton />
      ) : found.kind === "page" ? (
        <OrderForm
          key={view.nth}
          page={found.page}
          back={change ? PLAN_PATH : "/pricing"}
          notice={view.notice}
          onChanged={() => void open("changed")}
        />
      ) : (
        <MessagePage key={view.nth} instead={view.notice !== undefined}>
          {found.kind === "open" ? (
            <Watched order={found.order} onOver={() => void open("late")} />
          ) : (
            <InsteadOf
              what={found}
              change={change}
              onRetry={() => {
                setView(null);
                void open();
              }}
            />
          )}
        </MessagePage>
      )}
    </Frame>
  );
}

/** "Bestellt, noch nicht bezahlt": it may be paid in another tab, or end. */
function Watched({ order, onOver }: { order: Order; onOver: () => void }) {
  const router = useRouter();
  const [open, setOpen] = useState(true);
  useAsking(open, (now) => {
    const same = now?.id === order.id;
    if (same && now.state === "open") return;
    setOpen(false);
    if (same && now.state !== "closed") router.replace(PAID_HREF);
    else onOver();
  });
  return order.texts && <OpenOrder texts={order.texts} onOver={onOver} />;
}
