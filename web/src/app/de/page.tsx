// /de: the landing in German, statically rendered (the HTML a German
// visitor, Google and a link preview get is German). proxy.ts sends
// German visitors of / here. Its search and share metadata: German title
// and description, og:locale de_DE, canonical /de and the same hreflang
// alternates as /.
import type { Metadata } from "next";
import { LandingPage } from "@/features/landing/LandingPage";
import { deSite } from "@/i18n/messages/de/site";
import { landingMetadata } from "@/lib/seo";
import { SITE_DESCRIPTION, SITE_TITLE } from "@/lib/site";
import { German } from "./German";

export const metadata: Metadata = landingMetadata(
  "de",
  deSite["site.meta.title"] ?? SITE_TITLE,
  deSite["site.meta.description"] ?? SITE_DESCRIPTION,
);

export default function LandingDe() {
  return (
    <German>
      <LandingPage />
    </German>
  );
}
