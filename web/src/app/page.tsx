// /: the landing (features/landing/LandingPage, a Client Component) in
// English, and in place in every language without a URL of its own;
// German has /de (app/de). This Server Component carries its search and
// share metadata: canonical /, hreflang alternates en / de / x-default.
// proxy.ts sends German visitors to /de before this static page is served.
import type { Metadata } from "next";
import { LandingPage } from "@/features/landing/LandingPage";
import { landingMetadata } from "@/lib/seo";
import { SITE_DESCRIPTION, SITE_TITLE } from "@/lib/site";

export const metadata: Metadata = landingMetadata("en", SITE_TITLE, SITE_DESCRIPTION);

export default function Home() {
  return <LandingPage />;
}
