import type { MetadataRoute } from "next";
import { BILLING_COPY } from "@/lib/auth";
import { DATA_PATH } from "@/lib/paths";
import { LANDING_LANGUAGES } from "@/lib/seo";
import { SITE_URL } from "@/lib/site";

// The public pages. /pricing and the page about the data only once there are
// plans to buy (a 404 with accounts off; in the closed beta /pricing says
// there are none). The order page and the forms to end a contract are never
// listed (lib/paths NOINDEX_PATHS). The landing's two languages (/ and /de)
// list each other as alternates, as their hreflang links do.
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
    ...(BILLING_COPY ? [page("/pricing", 0.8, "monthly"), page(DATA_PATH, 0.3, "yearly")] : []),
    page("/terms", 0.3, "yearly"),
    page("/privacy", 0.3, "yearly"),
    page("/imprint", 0.2, "yearly"),
  ];
}
