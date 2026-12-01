import { unstable_doesMiddlewareMatch, getRedirectUrl } from "next/experimental/testing/server";
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import { config, proxy } from "./proxy";

/** Where the proxy sends a request for `url` (null: it serves the page). */
function target(url: string, headers: Record<string, string> = {}): string | null {
  return getRedirectUrl(proxy(new NextRequest(url, { headers })));
}

describe("proxy: / → /de for German visitors", () => {
  it("German first in Accept-Language and no pick stored → /de (307), the query kept", () => {
    const res = proxy(new NextRequest("https://cleocuts.com/", { headers: { "accept-language": "de-DE,de;q=0.9,en;q=0.8" } }));
    expect(res.status).toBe(307);
    expect(getRedirectUrl(res)).toBe("https://cleocuts.com/de");
    expect(target("https://cleocuts.com/?utm_source=x", { "accept-language": "de-AT" })).toBe("https://cleocuts.com/de?utm_source=x");
  });

  it("the cookie (a pick) decides over Accept-Language", () => {
    expect(target("https://cleocuts.com/", { cookie: "cleo_lang=de", "accept-language": "en-US" })).toBe("https://cleocuts.com/de");
    expect(target("https://cleocuts.com/", { cookie: "cleo_lang=en", "accept-language": "de-DE" })).toBeNull();
    expect(target("https://cleocuts.com/", { cookie: "cleo_lang=fr", "accept-language": "de-DE" })).toBeNull();
    // Not one of our languages: as if nothing were stored.
    expect(target("https://cleocuts.com/", { cookie: "cleo_lang=xx", "accept-language": "de" })).toBe("https://cleocuts.com/de");
  });

  it("everyone else stays on /: no Accept-Language (crawlers), English or another language first", () => {
    expect(target("https://cleocuts.com/")).toBeNull();
    expect(target("https://cleocuts.com/", { "accept-language": "en-US,en;q=0.9,de;q=0.8" })).toBeNull();
    expect(target("https://cleocuts.com/", { "accept-language": "fr-FR,de;q=0.8" })).toBeNull();
    expect(target("https://cleocuts.com/", { "accept-language": "sv-SE" })).toBeNull();
  });

  it("runs on page loads of / only: /de, the app, the legal pages and assets never see it", () => {
    const matches = (url: string) => unstable_doesMiddlewareMatch({ config, url });
    expect(matches("/")).toBe(true);
    expect(matches("/?utm_source=x")).toBe(true);
    for (const url of ["/de", "/app", "/app/new", "/imprint", "/privacy", "/sitemap.xml", "/_next/static/chunks/a.js", "/opengraph-image"]) {
      expect(matches(url), url).toBe(false);
    }
  });

  it("leaves the client router's requests for / alone (a link to / inside the site shows it in place)", () => {
    const matches = (headers: Record<string, string>) => unstable_doesMiddlewareMatch({ config, url: "/?_rsc=abc", headers });
    expect(matches({ rsc: "1" })).toBe(false);
    expect(matches({ rsc: "1", "next-router-prefetch": "1" })).toBe(false);
    expect(matches({ "accept-language": "de-DE" })).toBe(true);
  });
});
