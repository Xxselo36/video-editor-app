"use client";
/**
 * Slim legal footer: imprint, privacy policy and terms one click away
 * from every page (§ 5 DDG: the imprint must always be reachable; the
 * privacy information where videos — personal data — are uploaded).
 * On /app (via app/app/layout.tsx), the library, sign-in / sign-up,
 * pricing, the legal pages and the 404 / error pages. The landing has
 * its own, larger footer with the same links.
 * On phones each link is 44 px high to tap, its height taken out of the
 * footer's space around it.
 */
import Link from "next/link";
import { useT } from "@/i18n";
import { COPYRIGHT } from "@/lib/legal";

const LINK = "inline-flex min-h-11 items-center underline-offset-2 hover:underline sm:min-h-0";

export function SiteFooter({ className = "" }: { className?: string }) {
  const t = useT();
  return (
    <footer
      // The app shell lifts it above its tab bar (app/globals.css).
      data-site-footer=""
      className={`relative z-10 px-4 pt-1.5 pb-5 text-xs sm:px-6 sm:pt-5 ${className}`}
      style={{ borderTop: "1px solid var(--border)", color: "var(--text-muted)" }}
    >
      <div className="mx-auto flex max-w-5xl flex-col items-center sm:flex-row sm:gap-2 sm:justify-between">
        <nav aria-label={t("common.footer.legalAria")}>
          <ul className="flex flex-wrap items-center justify-center gap-x-5 sm:gap-y-1">
            <li>
              <Link href="/imprint" className={LINK}>
                {t("site.footer.imprint")}
              </Link>
            </li>
            <li>
              <Link href="/privacy" className={LINK}>
                {t("site.footer.privacy")}
              </Link>
            </li>
            <li>
              <Link href="/terms" className={LINK}>
                {t("site.footer.terms")}
              </Link>
            </li>
          </ul>
        </nav>
        <p>{COPYRIGHT}</p>
      </div>
    </footer>
  );
}
