"use client";
/**
 * The terms where an upload starts (§ 305 Abs. 2 BGB: named expressly
 * when the contract is made, before a file is picked): "Mit dem
 * Hochladen akzeptierst du die AGB", "AGB" a link to /terms (the terms
 * exist in German and English; every language links there). The age
 * (16+) and the rights to the video are in the terms themselves (§ 3 and
 * § 5), so the line names only them. What follows it on a screen comes
 * as `children` (Neues Video: "· Datenschutz"). On Neues Video at the
 * card's foot, on the v1 flow's picker and file screen.
 */
import Link from "next/link";
import type { ReactNode } from "react";
import { useT } from "@/i18n";

// Stands for the link in the translated sentence, so it sits wherever
// the language puts it.
const SLOT = "\u0000";

export function TermsNotice({
  id,
  className,
  linkClassName,
  children,
}: {
  /** The sentence's own id (a control it describes points at it;
   *  `children` are not part of it). */
  id?: string;
  className?: string;
  linkClassName?: string;
  children?: ReactNode;
}) {
  const t = useT();
  const [before, after = ""] = t("app.upload.terms", { terms: SLOT }).split(SLOT);
  return (
    <p className={className} data-testid="upload-terms">
      <span id={id}>
        {before}
        <Link href="/terms" className={linkClassName} data-testid="upload-terms-link">
          {t("app.upload.termsLink")}
        </Link>
        {after}
      </span>
      {children}
    </p>
  );
}
