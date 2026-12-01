/**
 * Search and share metadata of the public pages (/, /de, /imprint,
 * /privacy, /terms): each one names its own canonical URL and has its
 * own Open Graph / X card (URL, title, description) — inherited from the
 * root layout, a shared /privacy link would preview as the homepage.
 *
 * Next merges metadata shallowly: a page that sets `openGraph` drops the
 * share image the root layout's opengraph-image.tsx adds, so every page
 * names that image itself. Server-side only (page and layout metadata).
 */
import type { Metadata } from "next";
import { LANDING_PATHS } from "@/i18n/langs";
import { SHARE_IMAGE_ALT, SITE_NAME, screenTitle } from "@/lib/site";

const IMAGE = { width: 1200, height: 630, type: "image/png", alt: SHARE_IMAGE_ALT };

/** og:locale per language that has pages of its own. */
const OG_LOCALE = { en: "en_US", de: "de_DE" } as const;

/** The landing's hreflang alternates, the same on each of its pages: one
 *  URL per language that has one, and / for everyone else. */
export const LANDING_LANGUAGES = { ...LANDING_PATHS, "x-default": LANDING_PATHS.en };

export function pageMetadata({
  path,
  title,
  description,
  lang = "en",
  languages,
}: {
  /** The page's path ("/privacy"): its canonical URL and og:url. */
  path: string;
  /** The page's own name ("Privacy"; the root layout's template makes it
   *  "Privacy · CleoCuts"), or a whole title ({ absolute }: the landing). */
  title: string | { absolute: string };
  description: string;
  /** The page's language (og:locale). */
  lang?: keyof typeof OG_LOCALE;
  /** hreflang alternates (the landing's languages). */
  languages?: Record<string, string>;
}): Metadata {
  const shareTitle = typeof title === "string" ? screenTitle(title) : title.absolute;
  return {
    title,
    description,
    alternates: { canonical: path, ...(languages && { languages }) },
    openGraph: {
      type: "website",
      siteName: SITE_NAME,
      url: path,
      title: shareTitle,
      description,
      locale: OG_LOCALE[lang],
      ...(languages && {
        alternateLocale: Object.values(OG_LOCALE).filter((l) => l !== OG_LOCALE[lang]),
      }),
      images: [{ url: "/opengraph-image", ...IMAGE }],
    },
    twitter: {
      card: "summary_large_image",
      title: shareTitle,
      description,
      images: [{ url: "/twitter-image", ...IMAGE }],
    },
  };
}

/** The landing in `lang`: / (English) or /de, with both as alternates. */
export function landingMetadata(lang: keyof typeof OG_LOCALE, title: string, description: string): Metadata {
  return pageMetadata({
    path: LANDING_PATHS[lang],
    title: { absolute: title },
    description,
    lang,
    languages: LANDING_LANGUAGES,
  });
}
