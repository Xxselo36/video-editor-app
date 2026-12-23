import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

// The test pages are no content for search engines. The editor (/app)
// isn't either, but it stays crawlable: its pages say noindex themselves
// (app/app/layout.tsx), and a crawler kept out would never read that —
// it could still list the URLs the landing links to, without a snippet.
// The same for the order page and the forms to end a contract, which get
// their noindex as a header (next.config.ts, lib/paths NOINDEX_PATHS).
export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/__test__"],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
