/**
 * /__test__/selling — what the selling pages stand on, without a page: every
 * call of theirs on `window` and what the hooks say (SellingCalls), for
 * e2e/selling-ground.spec.ts, which proves them against the stub backend.
 *
 * Only with NEXT_PUBLIC_TEST_PAGES=1; a 404 otherwise, as ../captions (which
 * says why the folder's name is what it is).
 */
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import SellingCalls from "./SellingCalls";

export const metadata: Metadata = {
  title: "Selling calls test",
  robots: { index: false, follow: false },
};

export default function SellingTestPage() {
  if (process.env.NEXT_PUBLIC_TEST_PAGES !== "1") notFound();
  return <SellingCalls />;
}
