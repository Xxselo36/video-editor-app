/**
 * The UI languages and how the first visit picks one — no React, no
 * "use client": the root layout (a Server Component) renders
 * LANG_INIT_SCRIPT from here, i18n/index.tsx uses detectLang, proxy.ts
 * acceptLanguages and LANDING_PATHS.
 */

export const LANGS = {
  en: "English",
  de: "Deutsch",
  es: "Español",
  fr: "Français",
  pt: "Português",
  it: "Italiano",
  tr: "Türkçe",
  pl: "Polski",
  nl: "Nederlands",
  ru: "Русский",
  ja: "日本語",
  ko: "한국어",
  id: "Bahasa Indonesia",
  hi: "हिन्दी",
} as const;
export type Lang = keyof typeof LANGS;

/** localStorage key of the language the user picked. */
export const LANG_STORAGE_KEY = "cleocuts.lang";
/** The same choice as a cookie, for the server (emails, proxy.ts sending
 *  German visitors of / to /de) and as the fallback when localStorage is
 *  blocked. */
export const LANG_COOKIE = "cleo_lang";
/** The cookie's attributes (i18n setLang, LANG_INIT_SCRIPT): the whole
 *  site, a year. */
export const LANG_COOKIE_ATTRS = "path=/; max-age=31536000; samesite=lax";

export function isLang(value: unknown): value is Lang {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(LANGS, value);
}

/**
 * The landing's URL per language. / is English, and every language
 * without a URL of its own switches in place there (after the
 * hydration); /de is German from the server render on — there the URL
 * decides the language, not the stored choice or the browser's. The
 * hreflang alternates, the sitemap, the landing's language switcher and
 * proxy.ts read this; app/de renders the German one.
 */
export const LANDING_PATHS = { en: "/", de: "/de" } as const satisfies Partial<Record<Lang, string>>;

/** Where `lang`'s landing is: its own URL, else / (in place). */
export function landingPath(lang: Lang): string {
  return (LANDING_PATHS as Partial<Record<Lang, string>>)[lang] ?? LANDING_PATHS.en;
}

/** The languages whose URL decides the page's language (de: /de). */
const PATH_LANGS = (Object.keys(LANDING_PATHS) as Lang[]).filter((l) => landingPath(l) === `/${l}`);

/** The language a path fixes: "de" on /de, null elsewhere (the stored
 *  choice, else the browser's language) — below /de too: nothing lives
 *  there, and its 404 is in the visitor's language like any other. */
export function pathLang(pathname: string): Lang | null {
  const path = pathname.replace(/\/+$/, "");
  return PATH_LANGS.find((l) => path === `/${l}`) ?? null;
}

/**
 * The languages of an Accept-Language header, the most preferred first
 * ("en;q=0.5, de-DE" → ["de-DE", "en"]); "*" and q=0 left out. For
 * detectLang, which takes the first one we have — the same rule as the
 * browser's own list on the client.
 */
export function acceptLanguages(header: string | null | undefined): string[] {
  return (header ?? "")
    .split(",")
    .map((part, i) => {
      const [tag, ...params] = part.split(";").map((s) => s.trim());
      const q = params.find((p) => /^q=/i.test(p));
      const weight = q === undefined ? 1 : Number(q.slice(2));
      return { tag, weight: Number.isFinite(weight) ? weight : 0, i };
    })
    .filter((e) => e.tag && e.tag !== "*" && e.weight > 0)
    .sort((a, b) => b.weight - a.weight || a.i - b.i)
    .map((e) => e.tag);
}

/**
 * The language to show: the one the user picked (stored), else the
 * first of the browser's preferred languages we have ("de-AT" → de,
 * "pt-BR" → pt), else English. The detected language is not stored, so
 * it follows the browser until the user picks one.
 */
export function detectLang(stored: string | null | undefined, preferred: readonly string[] | undefined): Lang {
  if (isLang(stored)) return stored;
  for (const tag of preferred ?? []) {
    const base = String(tag || "").toLowerCase().split(/[-_]/)[0];
    if (isLang(base)) return base;
  }
  return "en";
}

/**
 * Runs in <head> before anything renders (root layout): sets
 * <html lang> to detectLang's answer, so screen readers use the right
 * voice from the first paint and the legal pages show the right text
 * (globals.css). On a path that fixes the language (/de, pathLang) the
 * URL decides; elsewhere the same rules as detectLang (the stored choice:
 * localStorage, else the cookie; then the browser's), in plain ES5.
 *
 * It also writes a stored pick's cookie again on every page load, /de
 * included: proxy.ts (and the server's emails) see only the cookie, and
 * a browser can drop a cookie set from script long before the stored
 * pick (Safari: after 7 days) — the proxy would then send a visitor who
 * picked English back to /de. Only a pick is written, never the
 * browser's language or the one a URL fixes.
 *
 * The root layout's own <html lang="en"> stays static: rendering it per
 * request (or per route, with one root layout each) would make every
 * route dynamic or turn every / ↔ /de move into a full page load. /de
 * marks its content German in its HTML instead (LandingPage).
 */
export const LANG_INIT_SCRIPT = `(function(){try{var L=${JSON.stringify(
  Object.keys(LANGS),
)},P=${JSON.stringify(PATH_LANGS)},f=location.pathname.replace(/\\/+$/,"").slice(1),s=null,l=null,p,i,b,c;try{s=localStorage.getItem(${JSON.stringify(
  LANG_STORAGE_KEY,
)})}catch(e){}if(L.indexOf(s)<0){try{c=document.cookie.match(/(?:^|;\\s*)${LANG_COOKIE}=([^;]*)/)}catch(e){c=null}s=c?c[1]:null}if(L.indexOf(s)>=0)try{document.cookie=${JSON.stringify(
  `${LANG_COOKIE}=`,
)}+s+${JSON.stringify(
  `; ${LANG_COOKIE_ATTRS}`,
)}}catch(e){}if(P.indexOf(f)>=0)l=f;else if(L.indexOf(s)>=0)l=s;else{p=navigator.languages&&navigator.languages.length?navigator.languages:[navigator.language||""];for(i=0;i<p.length&&!l;i++){b=String(p[i]||"").toLowerCase().split(/[-_]/)[0];if(L.indexOf(b)>=0)l=b}}document.documentElement.lang=l||"en"}catch(e){}})();`;
