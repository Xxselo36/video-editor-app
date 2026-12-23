/**
 * /terms: the server's text while plans are sold (./SoldTerms), the beta's
 * until then (./BetaTerms). Terms count as used as soon as they stand on the
 * website, so those for paid plans are public only from the sale on, and the
 * server decides from when (backend/orders_api.py _readable).
 *
 * The page asks it while it is made, and is made again when somebody comes
 * after a while (Next's revalidation): nobody sees one text turn into the
 * other. When the server doesn't answer, the page that was there stays. Always
 * there, with accounts off too: the beta takes uploads without them.
 */
import { cache } from "react";
import { LegalPage } from "@/components/legal/LegalPage";
import { AUTH_ENABLED } from "@/lib/auth";
import { getTerms } from "@/lib/selling/terms";
import type { Terms } from "@/lib/selling/types";
import { pageMetadata, type GenerateMetadata } from "@/lib/seo";
import { BETA_DE, BETA_EN } from "./BetaTerms";
import { SoldTerms } from "./SoldTerms";

/** Seconds a page is served before the server is asked again (the browser
 *  tests can't wait for that). */
const FRESH_S = process.env.NEXT_PUBLIC_TEST_PAGES === "1" ? 1 : 300;

/** The terms for paid plans, null: nothing is sold. */
const soldTerms = cache(async (): Promise<Terms | null> => {
  if (!AUTH_ENABLED) return null;
  try {
    return await getTerms({ next: { revalidate: FRESH_S } });
  } catch (e) {
    // While the site is built there is no page yet to stay.
    if (process.env.NEXT_PHASE === "phase-production-build") return null;
    throw e;
  }
});

export const generateMetadata: GenerateMetadata = async (props, parent) => {
  const sold = await soldTerms();
  return pageMetadata({
    path: "/terms",
    title: sold ? "Terms – AGB" : "Terms – Nutzungsbedingungen",
    description: sold
      ? "Terms of service of CleoCuts: plans, cancellation, the right of withdrawal, your content and how to report illegal content."
      : "Terms of service of CleoCuts (beta): your content and our rights to process it, prohibited content and how to report illegal content.",
  })(props, parent);
};

export default async function TermsPage() {
  const terms = await soldTerms();
  return terms ? <SoldTerms terms={terms} /> : <LegalPage doc="terms" de={BETA_DE} en={BETA_EN} />;
}
