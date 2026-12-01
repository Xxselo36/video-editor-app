import type { ResolvingMetadata } from "next";
import { describe, expect, it } from "vitest";
import robots from "@/app/robots";
import sitemap from "@/app/sitemap";
import { LANDING_LANGUAGES, landingMetadata, pageMetadata } from "./seo";
import { SHARE_IMAGE_ALT, SITE_TITLE, SITE_URL } from "./site";

/** The root's share images as Next resolves them for a page's parent
 *  (app/opengraph-image.tsx, twitter-image.tsx): the URL carries the
 *  build's hash. */
const OG_IMAGE = { url: `${SITE_URL}/opengraph-image?0a1b2c`, width: 1200, height: 630, type: "image/png", alt: SHARE_IMAGE_ALT };
const X_IMAGE = { url: `${SITE_URL}/twitter-image?3d4e5f`, width: 1200, height: 630, type: "image/png", alt: SHARE_IMAGE_ALT };
const parent = Promise.resolve({ openGraph: { images: [OG_IMAGE] }, twitter: { images: [X_IMAGE] } }) as unknown as ResolvingMetadata;

describe("search and share metadata of the public pages", () => {
  it("a subpage names itself: canonical, og:url, its own title and description, the share image", async () => {
    const m = await pageMetadata({ path: "/privacy", title: "Privacy policy – Datenschutz", description: "How CleoCuts processes your data." })({}, parent);
    expect(m.title).toBe("Privacy policy – Datenschutz");
    expect(m.alternates).toEqual({ canonical: "/privacy" });
    expect(m.openGraph).toMatchObject({
      url: "/privacy",
      title: "Privacy policy – Datenschutz · CleoCuts",
      description: "How CleoCuts processes your data.",
      siteName: "CleoCuts",
      locale: "en_US",
    });
    expect(m.openGraph).not.toHaveProperty("alternateLocale");
    expect(m.twitter).toMatchObject({ card: "summary_large_image", title: "Privacy policy – Datenschutz · CleoCuts" });
  });

  it("keeps the root's share image with its hashed URL (a page's own openGraph would drop it)", async () => {
    const m = await pageMetadata({ path: "/terms", title: "Terms", description: "Terms." })({}, parent);
    expect(m.openGraph?.images).toEqual([OG_IMAGE]);
    expect(m.twitter?.images).toEqual([X_IMAGE]);
    const de = await landingMetadata("de", "Titel", "Beschreibung")({}, parent);
    expect(de.openGraph?.images).toEqual([OG_IMAGE]);
  });

  it("the landing: / and /de list each other (en, de, x-default /), each its own locale", async () => {
    expect(LANDING_LANGUAGES).toEqual({ en: "/", de: "/de", "x-default": "/" });
    const en = await landingMetadata("en", SITE_TITLE, "English description")({}, parent);
    expect(en.title).toEqual({ absolute: SITE_TITLE });
    expect(en.alternates).toEqual({ canonical: "/", languages: LANDING_LANGUAGES });
    expect(en.openGraph).toMatchObject({ url: "/", title: SITE_TITLE, locale: "en_US", alternateLocale: ["de_DE"] });
    const de = await landingMetadata("de", "CleoCuts: sprachgesteuerter Video-Editor für Kurzvideos", "Deutsche Beschreibung")({}, parent);
    expect(de.alternates).toEqual({ canonical: "/de", languages: LANDING_LANGUAGES });
    expect(de.openGraph).toMatchObject({
      url: "/de",
      title: "CleoCuts: sprachgesteuerter Video-Editor für Kurzvideos",
      description: "Deutsche Beschreibung",
      locale: "de_DE",
      alternateLocale: ["en_US"],
    });
  });
});

describe("robots.txt and the sitemap", () => {
  it("crawlers may read /app (its pages say noindex); only the test pages are closed", () => {
    expect(robots().rules).toEqual({ userAgent: "*", allow: "/", disallow: ["/__test__"] });
  });

  it("the sitemap lists /de next to /, each with both languages as alternates", () => {
    const entries = sitemap();
    const urls = entries.map((e) => e.url);
    expect(urls).toEqual(expect.arrayContaining([`${SITE_URL}/`, `${SITE_URL}/de`, `${SITE_URL}/imprint`]));
    const languages = { en: `${SITE_URL}/`, de: `${SITE_URL}/de`, "x-default": `${SITE_URL}/` };
    for (const url of [`${SITE_URL}/`, `${SITE_URL}/de`]) {
      expect(entries.find((e) => e.url === url)?.alternates?.languages).toEqual(languages);
    }
  });
});
