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
 *
 * While plans are sold it also has the two ways out of a contract
 * (./ContractLinks), above the others, between them and the copyright where
 * the footer itself (not the screen: the app's sidebar takes a part of it)
 * has room for one line. `children`: more entries of the list (<li>), what
 * only some pages link to.
 */
import type { ReactNode } from "react";
import Link from "next/link";
import { cx } from "@/components/ui/cx";
import { useT } from "@/i18n";
import { COPYRIGHT } from "@/lib/legal";
import { ContractLinks, useFooterWays } from "./ContractLinks";

export const FOOTER_LINK = "inline-flex min-h-11 items-center underline-offset-2 hover:underline sm:min-h-0";

export function SiteFooter({ className = "", children }: { className?: string; children?: ReactNode }) {
  const t = useT();
  const ways = useFooterWays();
  return (
    <footer
      // The app shell lifts it above its tab bar (app/globals.css).
      data-site-footer=""
      className={cx(
        "relative z-10 px-4 pb-5 text-xs sm:px-6",
        // (mt-auto: a short screen of the app has it at its end.)
        ways ? "@container mt-auto pt-[18px]" : "pt-1.5 sm:pt-5",
        className,
      )}
      style={{ borderTop: "1px solid var(--border)", color: "var(--text-muted)" }}
    >
      <div
        className={cx(
          "mx-auto flex max-w-5xl flex-col items-center",
          ways
            ? "@min-[50rem]:flex-row @min-[50rem]:justify-between @min-[50rem]:gap-6"
            : "sm:flex-row sm:gap-2 sm:justify-between",
        )}
      >
        <nav aria-label={t("common.footer.legalAria")}>
          <ul
            className={cx(
              "flex flex-wrap items-center justify-center gap-x-5 sm:gap-y-1",
              // (Under each other they stay as high as on a phone.)
              ways && "[&_a]:min-h-11 @min-[50rem]:[&_a]:min-h-0",
            )}
          >
            <li>
              <Link href="/imprint" className={FOOTER_LINK}>
                {t("site.footer.imprint")}
              </Link>
            </li>
            <li>
              <Link href="/privacy" className={FOOTER_LINK}>
                {t("site.footer.privacy")}
              </Link>
            </li>
            <li>
              <Link href="/terms" className={FOOTER_LINK}>
                {t("site.footer.terms")}
              </Link>
            </li>
            {children}
          </ul>
        </nav>
        {ways && (
          <ContractLinks
            ways={ways}
            className="-order-1 mb-1.5 @min-[50rem]:order-none @min-[50rem]:mb-0 @min-[50rem]:min-h-11 @min-[50rem]:flex-row"
          />
        )}
        <p>{COPYRIGHT}</p>
      </div>
    </footer>
  );
}
