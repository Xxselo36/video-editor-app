"use client";
/**
 * Minimal i18n for the web app — no dependency.
 *
 * - English is the default and the source of truth (messages/en). It is
 *   bundled with every page, but for what only a few screens show: the
 *   landing's, the editor's and the deleting dialogs' words come with those
 *   (registerEnglish). Every other language is its own chunk, loaded on
 *   first use (loadLang) — a page carries one language, not 14.
 * - A route whose URL fixes its language (/de, langs.ts LANDING_PATHS)
 *   brings that language in its own bundle (registerLang) and wraps its
 *   page in <RouteLang>: its server render and hydration are in that
 *   language already, no English first.
 * - First visit: the browser's language, if we have it (langs.ts
 *   detectLang); otherwise English.
 * - The user picks a language in the LanguageSwitcher; the choice is
 *   stored in localStorage and in the `cleo_lang` cookie (for the server:
 *   emails, proxy.ts sending German visitors of / to /de), shared across
 *   tabs/pages.
 * - <html lang> follows: set before the first paint by the root
 *   layout's inline script (LANG_INIT_SCRIPT), then on every change.
 * - Until a language's messages arrive, useT() answers in English (the
 *   same as the server render); missing keys fall back to English too.
 *
 * Usage:  const t = useT();  t("app.dashboard.newVideo")
 *         t("app.card.pct", { pct: 42 })   // "{pct}" placeholders
 * Counts: lib/i18n/plural.ts.
 */
import { createContext, use, useCallback, useEffect, useSyncExternalStore, type ReactNode, type Ref } from "react";
import { LANGS, LANG_COOKIE, LANG_COOKIE_ATTRS, LANG_STORAGE_KEY, detectLang, isLang, pathLang, type Lang } from "./langs";
import { en, type Dict, type MessageKey } from "./messages/en";

export { LANGS, type Lang };

type Loader = () => Promise<Dict>;

// One chunk per language (webpackChunkName-free: the bundler names them).
const LOADERS: Record<Exclude<Lang, "en">, Loader> = {
  de: () => import("./messages/de").then((m) => m.de),
  es: () => import("./messages/es").then((m) => m.es),
  fr: () => import("./messages/fr").then((m) => m.fr),
  pt: () => import("./messages/pt").then((m) => m.pt),
  it: () => import("./messages/it").then((m) => m.it),
  tr: () => import("./messages/tr").then((m) => m.tr),
  pl: () => import("./messages/pl").then((m) => m.pl),
  nl: () => import("./messages/nl").then((m) => m.nl),
  ru: () => import("./messages/ru").then((m) => m.ru),
  ja: () => import("./messages/ja").then((m) => m.ja),
  ko: () => import("./messages/ko").then((m) => m.ko),
  id: () => import("./messages/id").then((m) => m.id),
  hi: () => import("./messages/hi").then((m) => m.hi),
};

// Loaded dictionaries; English always.
const DICTS: Partial<Record<Lang, Dict>> = { en };
// English strings a screen brings itself (kept out of `en`, so that no other
// page carries them).
const EN_EXTRA: Dict = {};

/** Add English strings that aren't in `en` (call at module level). */
export function registerEnglish(messages: Dict): void {
  Object.assign(EN_EXTRA, messages);
}
const pending = new Map<Lang, Promise<boolean>>();
const dictListeners = new Set<() => void>();

function dictsChanged(): void {
  // For tests and debugging: <html data-i18n="en de"> lists the
  // languages whose messages are here.
  if (typeof document !== "undefined") document.documentElement.dataset.i18n = Object.keys(DICTS).join(" ");
  dictListeners.forEach((f) => f());
}

/** Load a language's messages (once); resolves true when they are there.
 *  A failed load (offline) is retried by the next call. */
export function loadLang(lang: Lang): Promise<boolean> {
  if (DICTS[lang]) return Promise.resolve(true);
  let p = pending.get(lang);
  if (!p) {
    p = LOADERS[lang as Exclude<Lang, "en">]()
      .then((dict) => {
        DICTS[lang] = dict;
        dictsChanged();
        return true;
      })
      .catch(() => false)
      .finally(() => pending.delete(lang));
    pending.set(lang, p);
  }
  return p;
}

/**
 * A language's messages that a route brings in its own bundle (app/de:
 * German), registered at module level: there before anything renders,
 * in the server render as in the browser, so loadLang has nothing left
 * to fetch. The same for every request — no request state.
 */
export function registerLang(lang: Exclude<Lang, "en">, dict: Dict): void {
  DICTS[lang] = dict;
  dictsChanged();
}

/** Are this language's messages loaded? */
export function isLangLoaded(lang: Lang): boolean {
  return Boolean(DICTS[lang]);
}

const KEY = LANG_STORAGE_KEY;
const EVENT = "cleocuts.lang.change";

/** The browser's preferred languages (read once per page). */
let preferred: readonly string[] | null = null;
function browserLanguages(): readonly string[] {
  if (preferred === null) {
    try {
      preferred = navigator.languages?.length ? navigator.languages : [navigator.language];
    } catch {
      preferred = [];
    }
  }
  return preferred;
}

function cookieLang(): string | null {
  try {
    const m = document.cookie.match(new RegExp(`(?:^|;\\s*)${LANG_COOKIE}=([^;]*)`));
    return m && isLang(m[1]) ? m[1] : null;
  } catch {
    return null;
  }
}

function readLang(): Lang {
  let stored: string | null = null;
  try {
    stored = localStorage.getItem(KEY);
  } catch {
    /* storage blocked */
  }
  return detectLang(isLang(stored) ? stored : cookieLang(), browserLanguages());
}

/** The language the page's URL fixes (/de), or null. (Unit tests stub a
 *  `window` without a path.) */
function urlLang(): Lang | null {
  return pathLang(window.location?.pathname ?? "");
}

/** The page's language outside React: the one its URL fixes (/de), else
 *  the stored choice or the browser's (as LANG_INIT_SCRIPT has it). */
function pageLang(): Lang {
  return urlLang() ?? readLang();
}

function subscribe(cb: () => void): () => void {
  const onStorage = (e: StorageEvent) => {
    if (e.key !== KEY) return;
    // Picked in another tab: this tab's <html lang> follows too (not on
    // /de: there the URL decides).
    document.documentElement.lang = pageLang();
    cb();
  };
  window.addEventListener(EVENT, cb);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(EVENT, cb);
    window.removeEventListener("storage", onStorage);
  };
}

/** The current language outside React (a store, a notification): the
 *  one the page's URL fixes (/de), else the stored choice, else the
 *  browser's; English on the server. */
export function currentLang(): Lang {
  return typeof window === "undefined" ? "en" : pageLang();
}

export function setLang(lang: Lang): void {
  try {
    localStorage.setItem(KEY, lang);
  } catch {
    /* ignore */
  }
  try {
    // (LANG_INIT_SCRIPT writes it again on every page load.)
    document.cookie = `${LANG_COOKIE}=${lang}; ${LANG_COOKIE_ATTRS}`;
  } catch {
    /* ignore */
  }
  // Fetch the messages right away (the switch shows English meanwhile).
  void loadLang(lang);
  document.documentElement.lang = pageLang();
  window.dispatchEvent(new Event(EVENT));
}

// Start loading the visitor's language as soon as this module runs,
// before any component asks for it — not on a page whose URL fixes its
// language (/de): that route brings its messages itself (registerLang),
// whichever of its modules runs first.
if (typeof window !== "undefined" && !urlLang()) void loadLang(readLang());

/** The language the URL fixes for the route below (app/de: "de"), from
 *  the server render on; null elsewhere. */
const RouteLangContext = createContext<Lang | null>(null);

/**
 * A route whose URL fixes its language (/de): everything below it is in
 * `lang` — in the server render, the hydration and after — not in the
 * stored choice or the browser's language. The route registers the
 * language's messages itself (registerLang). <html lang> says so while
 * the route is shown (LANG_INIT_SCRIPT set it before the first paint of
 * a page load; this covers arriving from another page), and goes back
 * to the stored or browser language when the visitor moves on (/app).
 */
export function RouteLang({ lang, children }: { lang: Lang; children: ReactNode }) {
  useEffect(() => {
    document.documentElement.lang = lang;
    // Leaving the route: the stored or browser language again (the next
    // route's own RouteLang, if any, sets its language after this).
    return () => {
      document.documentElement.lang = readLang();
    };
  }, [lang]);
  return <RouteLangContext value={lang}>{children}</RouteLangContext>;
}

/** The language the route's URL fixes (/de: "de"), or null. */
export function useRouteLang(): Lang | null {
  return use(RouteLangContext);
}

/** Current language: the one the route fixes (RouteLang), else the
 *  stored choice, else the browser's language (langs.ts detectLang).
 *  Elsewhere than /de the server render and the hydration are English,
 *  and the client switches right after. */
export function useLang(): Lang {
  const fixed = use(RouteLangContext);
  const chosen = useSyncExternalStore<Lang>(subscribe, readLang, () => "en");
  return fixed ?? chosen;
}

function subscribeDicts(cb: () => void): () => void {
  dictListeners.add(cb);
  return () => {
    dictListeners.delete(cb);
  };
}

/** The language whose messages are shown: `lang` once loaded, English
 *  until then. On the server and in the hydration that is English, or
 *  the language a route registered (registerLang): the same answer on
 *  both sides. */
function useShownLang(lang: Lang): Lang {
  const shown = (): Lang => (DICTS[lang] ? lang : "en");
  const v = useSyncExternalStore(subscribeDicts, shown, shown);
  useEffect(() => {
    void loadLang(lang);
  }, [lang]);
  return v;
}

/** `key` in `lang` — English when that language isn't loaded (yet) or
 *  lacks the key. */
export function translate(
  lang: Lang,
  key: MessageKey,
  vars?: Record<string, string | number>,
): string {
  let s = DICTS[lang]?.[key] ?? (en as Dict)[key] ?? EN_EXTRA[key] ?? key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) s = s.split(`{${k}}`).join(String(v));
  }
  return s;
}

export type TFn = (key: MessageKey, vars?: Record<string, string | number>) => string;

export function useT(): TFn {
  const shown = useShownLang(useLang());
  return useCallback<TFn>((key, vars) => translate(shown, key, vars), [shown]);
}

/**
 * Compact language picker (native select: works well on phones). On
 * phones it shows only the globe and the language code — the native
 * select sits invisibly on top, so a tap still opens the system list —
 * because the longest name ("Bahasa Indonesia") made the header wider
 * than the screen. (Its name is cut to that size too: in Safari it ran out
 * of the invisible select, and the page could be pushed sideways.)
 *
 * A pick switches in place (setLang); `onPick` replaces that, e.g. on the
 * landing, where English and German have a page each (/ and /de).
 */
export function LanguageSwitcher({
  className = "",
  onPick = setLang,
  ref,
}: {
  className?: string;
  onPick?: (lang: Lang) => void;
  ref?: Ref<HTMLSelectElement>;
}) {
  const lang = useLang();
  const t = useT();
  return (
    <label
      className={`relative inline-flex items-center rounded-full focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[var(--brand-hover)] sm:focus-within:outline-0 ${className}`}
      style={{ background: "var(--surface-2)", color: "var(--text-body)", border: "1px solid var(--border)" }}
    >
      <span className="sr-only">{t("common.language")}</span>
      {/* lucide "globe", inline: lucide-react here would add ~5 KB to every
          route's first load (the switcher is on every page). */}
      <svg
        aria-hidden
        width={14}
        height={14}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
        className="pointer-events-none absolute left-2.5 shrink-0"
      >
        <circle cx="12" cy="12" r="10" />
        <path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" />
        <path d="M2 12h20" />
      </svg>
      <span aria-hidden className="py-1.5 pl-7 pr-3 text-xs font-semibold uppercase tracking-wider sm:hidden">
        {lang}
      </span>
      <select
        ref={ref}
        value={lang}
        onChange={(e) => onPick(e.target.value as Lang)}
        data-testid="language-switcher"
        className="absolute inset-0 cursor-pointer appearance-none overflow-hidden rounded-full bg-transparent py-1.5 pl-7 pr-3 text-base opacity-0 sm:static sm:text-xs sm:opacity-100"
        style={{ color: "var(--text-body)" }}
      >
        {(Object.keys(LANGS) as Lang[]).map((l) => (
          <option key={l} value={l} lang={l}>
            {LANGS[l]}
          </option>
        ))}
      </select>
    </label>
  );
}
