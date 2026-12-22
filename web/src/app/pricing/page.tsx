import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { AUTH_ENABLED, CLOSED_BETA } from "@/lib/auth";
import { PricingView } from "@/components/billing/PricingView";

export const metadata: Metadata = CLOSED_BETA
  ? // Nothing to buy yet: no search result.
    { title: "Pricing", description: "CleoCuts is a closed beta right now.", robots: { index: false } }
  : {
      title: "Pricing",
      description: "CleoCuts plans: minutes of video per month for cuts, captions and 9:16 reframing. Monthly, cancel any time.",
    };

// Public. No accounts → no billing → no page (as in the open beta); in the
// closed beta it says there are no plans yet.
export default function PricingPage() {
  if (!AUTH_ENABLED) notFound();
  return <PricingView />;
}
