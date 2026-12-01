"use client";
/**
 * The terms where an upload starts (§ 305 Abs. 2 BGB: named expressly
 * when the contract is made, before a file is picked): "Mit dem
 * Hochladen akzeptierst du die AGB und bestätigst, dass du mindestens 16
 * bist und die Rechte an deinem Video hast", "AGB" a link to /terms (the
 * terms exist in German and English; every language links there). On
 * Neues Video inside the card, on the v1 flow's picker and file screen.
 */
import Link from "next/link";
import { useT } from "@/i18n";

// Stands for the link in the translated sentence, so it sits wherever
// the language puts it.
const SLOT = "\u0000";

export function TermsNotice({ id, className, linkClassName }: { id?: string; className?: string; linkClassName?: string }) {
  const t = useT();
  const [before, after = ""] = t("app.upload.terms", { terms: SLOT }).split(SLOT);
  return (
    <p id={id} className={className} data-testid="upload-terms">
      {before}
      <Link href="/terms" className={linkClassName} data-testid="upload-terms-link">
        {t("app.upload.termsLink")}
      </Link>
      {after}
    </p>
  );
}
