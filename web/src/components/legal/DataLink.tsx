"use client";
/**
 * "Wo deine Daten liegen" in the footer of the legal pages (an <li> of its
 * list), while plans are for sale: then the terms point there, too
 * (backend/terms_text.py DATA_PAGE). Until then nothing links to it.
 */
import Link from "next/link";
import { FOOTER_LINK } from "@/components/site/SiteFooter";
import { useBillingEnabled } from "@/lib/account";
import { useDeEn } from "@/lib/i18n/deEn";
import { DATA_TITLE } from "@/lib/legal";
import { DATA_PATH } from "@/lib/paths";

export function DataLink() {
  const lang = useDeEn();
  if (!useBillingEnabled()) return null;
  return (
    <li>
      <Link href={DATA_PATH} lang={lang} className={FOOTER_LINK}>
        {DATA_TITLE[lang]}
      </Link>
    </li>
  );
}
