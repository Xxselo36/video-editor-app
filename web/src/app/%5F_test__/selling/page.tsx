/**
 * /__test__/selling — what the selling pages stand on, without a page: every
 * call of theirs on `window` and what the hooks say (SellingCalls), and the
 * terms as a page on the server gets them, for e2e/selling-ground.spec.ts,
 * which proves them against the stub backend.
 *
 * Only with NEXT_PUBLIC_TEST_PAGES=1; a 404 otherwise, as ../captions (which
 * says why the folder's name is what it is).
 */
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { contractDay } from "@/lib/selling/format";
import { getTerms } from "@/lib/selling/terms";
import SellingCalls from "./SellingCalls";

export const metadata: Metadata = {
  title: "Selling calls test",
  robots: { index: false, follow: false },
};

export default async function SellingTestPage() {
  if (process.env.NEXT_PUBLIC_TEST_PAGES !== "1") notFound();
  const terms = await getTerms({ cache: "no-store" });
  return (
    <>
      <p data-testid="selling-terms">{terms ? contractDay(terms.version, "de") : "none"}</p>
      <SellingCalls />
    </>
  );
}
