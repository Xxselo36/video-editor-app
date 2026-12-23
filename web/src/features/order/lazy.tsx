"use client";
/**
 * The order page as a chunk of its own: whoever finds no such page never loads
 * it, and the list of plans before it (./ChangeRoute) is there without it. It
 * is on its way while the server is asked whether plans are for sale.
 */
import dynamic from "next/dynamic";
import { useEffect } from "react";
import { Frame, OrderSkeleton } from "./Frame";

const load = () => import("./OrderView").then((m) => m.OrderView);

export const OrderView = dynamic(load, {
  ssr: false,
  loading: () => (
    <Frame>
      <OrderSkeleton />
    </Frame>
  ),
});

/** Have it ready for the next step. */
export function useOrderViewSoon(): void {
  useEffect(() => {
    void load().catch(() => {}); // asked for again when it is needed
  }, []);
}
