"use client";

/**
 * The landing page (UX15 redesign, concept "take strip"; direction
 * contract in .impeccable/surfaces; v2 polish in October 2026). One
 * recording of one example creator: the hero's tape loses its bad parts
 * and becomes a captioned 9:16 video. Then the command words, what is
 * cut automatically, the caption styles live, the 9:16 reframe, bonus
 * clips, what the editor leaves to the creator, questions and the
 * closing call. Every video frame shows the same recording (scene/).
 *
 * One primary action per view: the hero's button; once it has scrolled
 * away, the header (desktop: the pill slides in at the right edge while
 * the other actions glide aside) or a bottom bar (phones) carries it,
 * until the closing section's own button is clear of the bottom edge.
 *
 * Between the demos the page never sits still: every section below the
 * hero enters once (useEntrances below).
 *
 * Two URLs (app/page.tsx, app/de/page.tsx): / in English — and in place
 * in every language without a URL of its own — and /de, German from the
 * server render on (RouteLang). The language switcher moves between them.
 */
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { LogoWord } from "@/components/Logo";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { LanguageSwitcher, registerEnglish, setLang, useRouteLang, useT, type Lang } from "@/i18n";
import { landingPath } from "@/i18n/langs";
import { enLanding } from "@/i18n/messages/en/landing";
import { useAuthState, useBillingEnabled } from "@/lib/account";
import { track } from "@/lib/analytics";
import { CLOSED_BETA } from "@/lib/auth";
import { COPYRIGHT } from "@/lib/legal";
import { AccountMenu, PricingLink } from "@/components/auth/AccountMenu";
import { FooterContractLinks } from "@/components/site/ContractLinks";
import { cx } from "@/components/ui/cx";
import { HeroTitle } from "@/features/landing/hero/HeroTitle";
import { TakeStrip } from "@/features/landing/hero/TakeStrip";

// Everything below the hero: server-rendered as usual, its code in
// separate chunks, so the first load carries only the hero.
const CommandRowsSection = dynamic(() => import("@/features/landing/sections/CommandRows").then((m) => m.CommandRowsSection));
const AutoCleanupSection = dynamic(() => import("@/features/landing/sections/AutoCleanup").then((m) => m.AutoCleanupSection));
const CaptionPlayerSection = dynamic(() => import("@/features/landing/captions/CaptionPlayer").then((m) => m.CaptionPlayerSection));
const ReframeSection = dynamic(() => import("@/features/landing/sections/ReframeDemo").then((m) => m.ReframeSection));
const BonusClipsSection = dynamic(() => import("@/features/landing/sections/BonusClips").then((m) => m.BonusClipsSection));
const ControlSection = dynamic(() => import("@/features/landing/Sections").then((m) => m.ControlSection));
const FaqSection = dynamic(() => import("@/features/landing/Sections").then((m) => m.FaqSection));
const FinalSection = dynamic(() => import("@/features/landing/Sections").then((m) => m.FinalSection));
import { CtaLink, useInView } from "@/features/landing/shared";
import styles from "@/features/landing/Landing.module.css";

// The landing's English strings live outside the shared `en` bundle.
registerEnglish(enLanding);

/* ── Section entrances ── */

/** Every section below the hero enters once (features/landing/
 *  entrances.ts, a lazy chunk: it only moves what is below the fold, so
 *  it can wait for the page to be up). */
function useEntrances(mainRef: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    const main = mainRef.current;
    if (!main || typeof IntersectionObserver === "undefined" || typeof main.animate !== "function") return;
    let stop: (() => void) | null = null;
    let gone = false;
    void import("@/features/landing/entrances").then((m) => {
      if (!gone) stop = m.startEntrances(main, styles.hero);
    });
    return () => {
      gone = true;
      stop?.();
    };
  }, [mainRef]);
}

/* ── Language ── */

// A pick that moved to the other page (/ ↔ /de) mounts a new header: its
// switcher takes the focus back, so a keyboard or screen-reader user
// stays on the control, as with a switch in place. The path it went to.
let refocusOn: string | null = null;
// The page a pick is on its way to, until it is up: a second pick before
// then decides from there (the last pick wins — the router drops the
// first move when a second one starts).
let goingTo: string | null = null;

/**
 * The switcher's pick on the landing: the choice is stored as everywhere
 * (setLang); English and German have a page each, so a pick between them
 * goes there — replacing this page in the history, at the same scroll
 * position. Every other language switches in place on /.
 */
function useLangPick(here: string, switcher: React.RefObject<HTMLSelectElement | null>) {
  const router = useRouter();
  useEffect(() => {
    goingTo = null;
    if (refocusOn !== here) return;
    refocusOn = null;
    switcher.current?.focus({ preventScroll: true });
  }, [here, switcher]);
  return useCallback(
    (lang: Lang) => {
      setLang(lang);
      const there = landingPath(lang);
      if (there === (goingTo ?? here)) return;
      // Back to this page while a move is on its way: it stays (no new
      // header, the focus is still here).
      goingTo = refocusOn = there === here ? null : there;
      router.replace(there, { scroll: false });
    },
    [here, router],
  );
}

export function LandingPage() {
  const t = useT();
  // /de: German, whatever the visitor's stored or browser language.
  const routeLang = useRouteLang();
  const home = routeLang ? landingPath(routeLang) : "/";
  const switcherRef = useRef<HTMLSelectElement>(null);
  const pickLang = useLangPick(home, switcherRef);
  // The tab title in the language shown (the server's is English on /).
  useDocumentTitle(t("site.meta.title"));
  const billingOn = useBillingEnabled();
  // In the closed beta the page's main button is "Sign in" (useCta): the
  // header has no second one beside it, only the avatar.
  const { signedIn } = useAuthState();
  const accountMenu = signedIn || billingOn || !CLOSED_BETA;
  // The hero's button counts as on screen until measured, and as gone
  // once it is under the sticky header (4rem + its border). The closing
  // button counts once it is clear of the bottom edge (the phone bar
  // leaves before it can cover it).
  const [heroCtaRef, heroCtaVisible] = useInView<HTMLAnchorElement>({ rootMargin: "-65px 0px 0px 0px" }, true);
  // The closing section is a lazy chunk: it reports its button itself.
  const [finalCtaVisible, setFinalCtaVisible] = useState(false);
  const extraShown = !heroCtaVisible && !finalCtaVisible;
  const mainRef = useRef<HTMLElement>(null);
  const toolsRef = useRef<HTMLDivElement>(null);
  const headerCtaRef = useRef<HTMLAnchorElement>(null);

  useEffect(() => {
    track("landing_view");
  }, []);

  useEntrances(mainRef);

  // The header pill's width (it changes with the language and the
  // label) for the glide of the actions beside it (--cta-w).
  useEffect(() => {
    const tools = toolsRef.current;
    const pill = headerCtaRef.current;
    if (!tools || !pill || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => tools.style.setProperty("--cta-w", `${pill.offsetWidth}px`));
    ro.observe(pill);
    return () => ro.disconnect();
  }, []);

  return (
    // On /de the HTML says German itself (the root layout's <html lang>
    // is static); on / the inline script's <html lang> applies.
    <div className={styles.page} lang={routeLang ?? undefined}>
      <a href="#main" className={styles.skip}>
        {t("site.skipToContent")}
      </a>

      <header className={styles.header}>
        <div className={cx(styles.wrap, styles.headerInner)}>
          {/* The narrowest phones show the mark only (room for "Sign in").
              One LogoWord, not two logos: a hidden copy of the mark would
              own the SVG gradient ids and blank the visible one. No
              prefetch: it links to this page. */}
          <Link href={home} prefetch={false} className={cx("shrink-0", styles.logo)} aria-label={t("site.header.homeAria")}>
            <LogoWord />
          </Link>
          <div className={styles.headerActions} data-cta={extraShown}>
            <div ref={toolsRef} className={styles.headerTools}>
              <PricingLink className="mr-2 hidden sm:inline" />
              <LanguageSwitcher ref={switcherRef} onPick={pickLang} />
              {/* Accounts on: "Sign in" (stays visible on phones) or the avatar. */}
              {accountMenu && <AccountMenu returnHere={false} />}
            </div>
            {/* Out of the flow at the right edge; hidden (visibility)
                while another button is on screen. */}
            <CtaLink ref={headerCtaRef} location="header" size="pill" className={styles.headerCta} data-shown={extraShown} />
          </div>
        </div>
      </header>

      <main id="main" ref={mainRef}>
        <section className={styles.hero} aria-labelledby="hero-title">
          <div className={styles.wrap}>
            <div className={styles.heroText}>
              <HeroTitle id="hero-title" />
              {/* A compact pill; the phone bar keeps the wide button. */}
              <div className={styles.heroCta}>
                <CtaLink ref={heroCtaRef} location="hero" size="pillLg" />
              </div>
            </div>
            <TakeStrip />
          </div>
        </section>

        <CommandRowsSection />
        <AutoCleanupSection />
        <CaptionPlayerSection />
        <ReframeSection />
        <BonusClipsSection />
        <ControlSection />
        <FaqSection />
        <FinalSection onCtaInView={setFinalCtaVisible} />
      </main>

      <footer className={styles.footer}>
        <div className={cx(styles.wrap, styles.footerInner)}>
          <LogoWord size={22} />
          <FooterContractLinks className={styles.footerWays} />
          {/* No prefetch: the closing button's route is the likely next
              one, and these would compete with the demos' chunks. */}
          <div className={styles.footerLinks}>
            <Link href="/app" prefetch={false} className={styles.footerLink}>
              {t("site.footer.editor")}
            </Link>
            <Link href="/app/library" prefetch={false} className={styles.footerLink}>
              {t("site.footer.library")}
            </Link>
            {billingOn && (
              <Link href="/pricing" prefetch={false} className={styles.footerLink}>
                {t("site.footer.pricing")}
              </Link>
            )}
            <nav aria-label={t("common.footer.legalAria")}>
              <ul>
                <li>
                  <Link href="/imprint" prefetch={false} className={styles.footerLink}>
                    {t("site.footer.imprint")}
                  </Link>
                </li>
                <li>
                  <Link href="/privacy" prefetch={false} className={styles.footerLink}>
                    {t("site.footer.privacy")}
                  </Link>
                </li>
                <li>
                  <Link href="/terms" prefetch={false} className={styles.footerLink}>
                    {t("site.footer.terms")}
                  </Link>
                </li>
              </ul>
            </nav>
          </div>
          <p className={styles.copyright}>{COPYRIGHT}</p>
        </div>
      </footer>

      <div className={styles.sticky} data-shown={extraShown}>
        <CtaLink location="sticky" wide />
      </div>
    </div>
  );
}
