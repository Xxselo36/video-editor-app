/**
 * /__test__/order-card — the card on top of the account (components/billing/
 * OrderCard) without the account around it, for e2e/order-card.spec.ts: every
 * state it has, whatever the page below it shows.
 *
 * Only with NEXT_PUBLIC_TEST_PAGES=1; a 404 otherwise, as ../captions (which
 * says why the folder's name is what it is).
 */
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import CardAlone from "./CardAlone";

export const metadata: Metadata = {
  title: "Order card test",
  robots: { index: false, follow: false },
};

export default function OrderCardTestPage() {
  if (process.env.NEXT_PUBLIC_TEST_PAGES !== "1") notFound();
  return <CardAlone />;
}
