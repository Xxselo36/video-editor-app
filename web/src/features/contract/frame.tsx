/**
 * The two frames of these pages. A form has nothing around it that leads
 * elsewhere (BGH, 16 July 2026, on § 312k BGB: the page to cancel on may
 * hold nothing but what cancelling needs): the logo, no link, and below it
 * only the links every page must have. Its receipt is a page like the
 * others again.
 */
import Link from "next/link";
import type { ReactNode } from "react";
import { LogoWord } from "@/components/Logo";
import { SiteFooter } from "@/components/site/SiteFooter";
import { useLang, useT } from "@/i18n";
import s from "./contract.module.css";

export function BarePage({ children }: { children: ReactNode }) {
  const t = useT();
  return (
    <div className={s.site} lang={useLang()}>
      <header className={s.head}>
        <LogoWord />
      </header>
      <main className={s.main}>
        {children}
        <p className={s.foot}>
          <Link href="/imprint">{t("site.footer.imprint")}</Link>
          <span aria-hidden="true">·</span>
          <Link href="/privacy">{t("site.footer.privacy")}</Link>
        </p>
      </main>
    </div>
  );
}

/** `children`: the page's <main>. */
export function SitePage({ children }: { children: ReactNode }) {
  const t = useT();
  return (
    <div className={s.site} lang={useLang()}>
      <header className={s.head} data-line="">
        <Link href="/" className={s.home} aria-label={t("site.header.homeAria")}>
          <LogoWord />
        </Link>
      </header>
      {children}
      <SiteFooter />
    </div>
  );
}
