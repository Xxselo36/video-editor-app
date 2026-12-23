"use client";
/** The card of an order that isn't settled yet, on top of the account. */
import type { Me } from "@/lib/account";
import type { Order } from "@/lib/selling/types";

// eslint-disable-next-line @typescript-eslint/no-unused-vars -- the page that sells puts the card here
export function OrderCard(props: { me: Me; order: Order | null }) {
  return null;
}
