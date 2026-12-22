import type { MetadataRoute } from "next";
import { BILLING_COPY } from "@/lib/auth";
import { LANDING_LANGUAGES } from "@/lib/seo";
import { SITE_URL } from "@/lib/site";

// The public pages. /pricing only once there are plans to buy (a 404 with
// accounts off; in the closed beta it says there are none). The landing's
// two languages (/ and /de) list each other as alternates, as their
// hreflang links do.
export default function sitemap(): MetadataRoute.Sitemap {
  const page = (path: string, priority: number, changeFrequency: "weekly" | "monthly" | "yearly") => ({
    url: `${SITE_URL}${path}`,
    changeFrequency,
    priority,
  });
  const landing = {
    alternates: {
      languages: Object.fromEntries(Object.entries(LANDING_LANGUAGES).map(([lang, path]) => [lang, `${SITE_URL}${path}`])),
    },
  };
  return [
    { ...page("/", 1, "weekly"), ...landing },
    { ...page("/de", 1, "weekly"), ...landing },
    ...(BILLING_COPY ? [page("/pricing", 0.8, "monthly")] : []),
    page("/terms", 0.3, "yearly"),
    page("/privacy", 0.3, "yearly"),
    page("/imprint", 0.2, "yearly"),
  ];
}
