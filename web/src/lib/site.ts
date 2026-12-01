/**
 * Site identity for metadata, robots.txt, the sitemap, the manifest and
 * the share images. The landing's title and description come from the
 * messages (site.meta.*): English here, German on /de (app/de), and in
 * place in every other language (the tab title, LandingPage). Per-page
 * search and share metadata: lib/seo.ts.
 */
import { enSite } from "@/i18n/messages/en/site";
import { SITE_NAME, screenTitle } from "./title";

export { SITE_NAME, screenTitle };

/** Canonical origin, no trailing slash. NEXT_PUBLIC_SITE_URL for staging /
 *  previews (frozen at build like every NEXT_PUBLIC_* value). */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://cleocuts.com").replace(/\/+$/, "");

/** <title> of the landing and the default for pages without their own. */
export const SITE_TITLE = enSite["site.meta.title"];

/** Meta / share description — only what the product does today. */
export const SITE_DESCRIPTION = enSite["site.meta.description"];

/** Short line for the share image and the manifest. */
export const SITE_TAGLINE = "You talk. Cleo cuts.";

/** What the share image (app/opengraph-image.tsx, app/twitter-image.tsx)
 *  shows, for its alt text. */
export const SHARE_IMAGE_ALT =
  "CleoCuts: cut pauses, add captions, post in minutes — a talking video turned into a captioned 9:16 short.";
/** The same for /de's German share image (app/de/opengraph-image.tsx). */
export const SHARE_IMAGE_ALT_DE =
  "CleoCuts: Pausen raus, Untertitel drauf, in Minuten posten – aus einem Sprechvideo wird ein 9:16-Short mit Untertiteln.";

/** The root layout's title template: a page's own title "Privacy" shows
 *  as "Privacy · CleoCuts" — the same pattern the client applies to the
 *  tab title in the UI language (screenTitle, components/DocumentTitle). */
export const TITLE_TEMPLATE = screenTitle("%s");
