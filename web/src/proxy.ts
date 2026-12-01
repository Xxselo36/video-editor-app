/**
 * The landing's language before the first byte (Next 16 Proxy, formerly
 * Middleware). / is a static English page that switches to the visitor's
 * language only after it hydrates; German has its own page, /de, German
 * in its HTML. A page load of / goes to /de (307) when the visitor picked
 * German (the `cleo_lang` cookie, i18n setLang) or, with no pick stored,
 * when Accept-Language puts German first among our languages — the same
 * rule as the client (langs.ts detectLang).
 *
 * Everyone else stays on /: a visitor who picked English (cookie "en")
 * or any other language, and requests without Accept-Language (search
 * engine crawlers, which then index / and find /de through hreflang).
 * Only page loads of / run this (config.matcher); / itself stays
 * prerendered. A link to / inside the site (the logo, "back to the
 * start") is a client navigation that already knows the language: it
 * shows / in place. Redirected, its prefetch would be cached as /de and
 * still send there a visitor who has picked English since.
 */
import { NextResponse, type NextRequest } from "next/server";
import { LANG_COOKIE, acceptLanguages, detectLang, landingPath } from "@/i18n/langs";

export function proxy(request: NextRequest): NextResponse {
  const lang = detectLang(
    request.cookies.get(LANG_COOKIE)?.value,
    acceptLanguages(request.headers.get("accept-language")),
  );
  const there = landingPath(lang);
  if (there === request.nextUrl.pathname) return NextResponse.next();
  const url = request.nextUrl.clone();
  url.pathname = there;
  return NextResponse.redirect(url);
}

export const config = {
  // Page loads of / only: the client router's requests (navigations and
  // prefetches) carry an `RSC` header.
  matcher: [{ source: "/", missing: [{ type: "header", key: "rsc" }] }],
};
