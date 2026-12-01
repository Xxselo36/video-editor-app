import { describe, expect, it } from "vitest";
import { LANG_INIT_SCRIPT, acceptLanguages, detectLang, landingPath, pathLang } from "./langs";

describe("acceptLanguages (the proxy's view of the browser's list)", () => {
  it("orders by q, keeps the header's order on a tie, drops q=0 and *", () => {
    expect(acceptLanguages("de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7")).toEqual(["de-DE", "de", "en-US", "en"]);
    expect(acceptLanguages("en;q=0.5, de-AT")).toEqual(["de-AT", "en"]);
    expect(acceptLanguages("fr;q=0.8,it;q=0.8")).toEqual(["fr", "it"]);
    expect(acceptLanguages("*;q=0.1, de;q=0, nl")).toEqual(["nl"]);
    expect(acceptLanguages("es; Q=0.2 , pt")).toEqual(["pt", "es"]);
  });

  it("is empty without a header (crawlers)", () => {
    expect(acceptLanguages(null)).toEqual([]);
    expect(acceptLanguages(undefined)).toEqual([]);
    expect(acceptLanguages("")).toEqual([]);
  });

  it("feeds detectLang: the first language we have wins, like the browser's list on the client", () => {
    expect(detectLang(null, acceptLanguages("de-DE,de;q=0.9,en;q=0.8"))).toBe("de");
    expect(detectLang(null, acceptLanguages("en-US,en;q=0.9,de;q=0.8"))).toBe("en");
    expect(detectLang(null, acceptLanguages("sv-SE,fr;q=0.9,de;q=0.8"))).toBe("fr");
    expect(detectLang(null, acceptLanguages("sv-SE"))).toBe("en");
    // A stored pick wins over the header.
    expect(detectLang("en", acceptLanguages("de-DE"))).toBe("en");
  });
});

describe("the landing's URLs", () => {
  it("English at /, German at /de, every other language in place at /", () => {
    expect(landingPath("en")).toBe("/");
    expect(landingPath("de")).toBe("/de");
    expect(landingPath("fr")).toBe("/");
    expect(landingPath("ja")).toBe("/");
  });

  it("only /de fixes the language (below it is a 404 in the visitor's language)", () => {
    expect(pathLang("/de")).toBe("de");
    expect(pathLang("/de/")).toBe("de");
    expect(pathLang("/de/anything")).toBeNull();
    expect(pathLang("/")).toBeNull();
    expect(pathLang("/app/new")).toBeNull();
    expect(pathLang("/demo")).toBeNull();
    expect(pathLang("/en")).toBeNull();
    expect(pathLang("/fr")).toBeNull();
  });
});

type BrowserState = { stored?: string; cookie?: string; languages?: string[]; cookiesBlocked?: boolean };

/** LANG_INIT_SCRIPT run on `path` with this browser state: <html lang>
 *  and the cookies it wrote. */
function runInit(path: string, opts: BrowserState = {}): { lang: string; written: string[] } {
  const written: string[] = [];
  const document = {
    documentElement: { lang: "" },
    get cookie() {
      if (opts.cookiesBlocked) throw new Error("SecurityError");
      return opts.cookie ?? "";
    },
    set cookie(value: string) {
      if (opts.cookiesBlocked) throw new Error("SecurityError");
      written.push(value);
    },
  };
  const localStorage = { getItem: () => opts.stored ?? null };
  const navigator = { languages: opts.languages ?? [], language: (opts.languages ?? [])[0] ?? "" };
  const location = { pathname: path };
  new Function("document", "localStorage", "navigator", "location", LANG_INIT_SCRIPT)(document, localStorage, navigator, location);
  return { lang: document.documentElement.lang, written };
}

/** <html lang> after LANG_INIT_SCRIPT ran on `path` with this browser state. */
const initLang = (path: string, opts: BrowserState = {}) => runInit(path, opts).lang;

describe("LANG_INIT_SCRIPT (<html lang> before the first paint)", () => {
  it("on /de the URL decides, whatever was picked or the browser says", () => {
    expect(initLang("/de", { stored: "en", languages: ["en-US"] })).toBe("de");
    expect(initLang("/de", { cookie: "cleo_lang=fr", languages: ["fr"] })).toBe("de");
    expect(initLang("/de/", {})).toBe("de");
  });

  it("below /de (a 404) the visitor's language applies, as anywhere else", () => {
    expect(initLang("/de/gibt-es-nicht", { stored: "en", languages: ["de-DE"] })).toBe("en");
    expect(initLang("/de/x", { languages: ["fr-FR"] })).toBe("fr");
  });

  it("elsewhere: the stored pick, else the cookie, else the browser's language, else English", () => {
    expect(initLang("/", { stored: "fr", languages: ["de-DE"] })).toBe("fr");
    expect(initLang("/app", { cookie: "a=1; cleo_lang=ja", languages: ["de-DE"] })).toBe("ja");
    expect(initLang("/", { languages: ["sv", "de-AT"] })).toBe("de");
    expect(initLang("/imprint", {})).toBe("en");
    expect(initLang("/demo", { languages: ["it-IT"] })).toBe("it");
  });
});

describe("LANG_INIT_SCRIPT renews a pick's cookie (proxy.ts sees only the cookie)", () => {
  const cookie = (lang: string) => `cleo_lang=${lang}; path=/; max-age=31536000; samesite=lax`;

  it("a pick in localStorage writes its cookie again on every page load, /de included", () => {
    // A browser dropped the cookie (Safari keeps one set from script 7
    // days): without it the proxy would send this English pick to /de.
    expect(runInit("/", { stored: "en", languages: ["de-DE"] })).toEqual({ lang: "en", written: [cookie("en")] });
    expect(runInit("/de", { stored: "en", languages: ["de-DE"] })).toEqual({ lang: "de", written: [cookie("en")] });
    expect(runInit("/app/new", { stored: "fr", cookie: "cleo_lang=de" })).toEqual({ lang: "fr", written: [cookie("fr")] });
  });

  it("a pick only in the cookie (localStorage blocked) keeps it alive too", () => {
    expect(runInit("/imprint", { cookie: "a=1; cleo_lang=ja" })).toEqual({ lang: "ja", written: [cookie("ja")] });
  });

  it("without a pick nothing is written: neither the browser's language nor the URL's is a pick", () => {
    expect(runInit("/", { languages: ["de-DE"] })).toEqual({ lang: "de", written: [] });
    expect(runInit("/de", { languages: ["en-US"] })).toEqual({ lang: "de", written: [] });
    expect(runInit("/", { stored: "xx", cookie: "cleo_lang=yy", languages: ["it"] })).toEqual({ lang: "it", written: [] });
  });

  it("cookies blocked: <html lang> is set all the same", () => {
    expect(runInit("/", { stored: "fr", cookiesBlocked: true })).toEqual({ lang: "fr", written: [] });
    expect(runInit("/de", { cookiesBlocked: true, languages: ["en-US"] })).toEqual({ lang: "de", written: [] });
    expect(runInit("/", { cookiesBlocked: true, languages: ["pl"] })).toEqual({ lang: "pl", written: [] });
  });
});
