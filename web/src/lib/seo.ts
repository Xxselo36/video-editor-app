/**
 * Search and share metadata of the public pages (/, /de, /imprint,
 * /privacy, /terms): each one names its own canonical URL and has its
 * own Open Graph / X card (URL, title, description) — inherited from the
 * root layout, a shared /privacy link would preview as the homepage.
 *
 * Next merges metadata shallowly: a page that sets `openGraph` drops the
 * share image the root layout's opengraph-image.tsx adds. So each page
 * exports these as generateMetadata, which takes that image over from
 * the root as Next resolved it: its URL carries the build's hash
 * (/opengraph-image?…), so link previews fetch a changed image again
 * instead of keeping the old one under the same URL. Still static (no
 * request data). Server-side only.
 */
import type { Metadata, ResolvingMetadata } from "next";
import { LANDING_PATHS } from "@/i18n/langs";
import { SITE_NAME, screenTitle } from "@/lib/site";

/** og:locale per language that has pages of its own. */
const OG_LOCALE = { en: "en_US", de: "de_DE" } as const;

/** The landing's hreflang alternates, the same on each of its pages: one
 *  URL per language that has one, and / for everyone else. */
export const LANDING_LANGUAGES = { ...LANDING_PATHS, "x-default": LANDING_PATHS.en };

/** A page's generateMetadata (it reads no params). */
export type GenerateMetadata = (props: unknown, parent: ResolvingMetadata) => Promise<Metadata>;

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
}): GenerateMetadata {
  const shareTitle = typeof title === "string" ? screenTitle(title) : title.absolute;
  return async (_props, parent) => {
    // The root's share image (app/opengraph-image.tsx, twitter-image.tsx)
    // with its size, type and alt text, as the parent segment has it.
    const { openGraph, twitter } = await parent;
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
        images: openGraph?.images,
      },
      twitter: {
        card: "summary_large_image",
        title: shareTitle,
        description,
        images: twitter?.images,
      },
    };
  };
}

/** The landing in `lang`: / (English) or /de, with both as alternates. */
export function landingMetadata(lang: keyof typeof OG_LOCALE, title: string, description: string): GenerateMetadata {
  return pageMetadata({
    path: LANDING_PATHS[lang],
    title: { absolute: title },
    description,
    lang,
    languages: LANDING_LANGUAGES,
  });
}
