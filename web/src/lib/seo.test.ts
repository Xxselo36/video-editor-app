import { describe, expect, it } from "vitest";
import robots from "@/app/robots";
import sitemap from "@/app/sitemap";
import { LANDING_LANGUAGES, landingMetadata, pageMetadata } from "./seo";
import { SHARE_IMAGE_ALT, SITE_TITLE, SITE_URL } from "./site";

describe("search and share metadata of the public pages", () => {
  it("a subpage names itself: canonical, og:url, its own title and description, the share image", () => {
    const m = pageMetadata({ path: "/privacy", title: "Privacy policy – Datenschutz", description: "How CleoCuts processes your data." });
    expect(m.title).toBe("Privacy policy – Datenschutz");
    expect(m.alternates).toEqual({ canonical: "/privacy" });
    expect(m.openGraph).toMatchObject({
      url: "/privacy",
      title: "Privacy policy – Datenschutz · CleoCuts",
      description: "How CleoCuts processes your data.",
      siteName: "CleoCuts",
      locale: "en_US",
      images: [{ url: "/opengraph-image", width: 1200, height: 630, alt: SHARE_IMAGE_ALT }],
    });
    expect(m.openGraph).not.toHaveProperty("alternateLocale");
    expect(m.twitter).toMatchObject({
      card: "summary_large_image",
      title: "Privacy policy – Datenschutz · CleoCuts",
      images: [{ url: "/twitter-image" }],
    });
  });

  it("the landing: / and /de list each other (en, de, x-default /), each its own locale", () => {
    expect(LANDING_LANGUAGES).toEqual({ en: "/", de: "/de", "x-default": "/" });
    const en = landingMetadata("en", SITE_TITLE, "English description");
    expect(en.title).toEqual({ absolute: SITE_TITLE });
    expect(en.alternates).toEqual({ canonical: "/", languages: LANDING_LANGUAGES });
    expect(en.openGraph).toMatchObject({ url: "/", title: SITE_TITLE, locale: "en_US", alternateLocale: ["de_DE"] });
    const de = landingMetadata("de", "CleoCuts: sprachgesteuerter Video-Editor für Kurzvideos", "Deutsche Beschreibung");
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
