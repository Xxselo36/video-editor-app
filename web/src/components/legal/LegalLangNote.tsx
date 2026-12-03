"use client";
/**
 * The legal pages exist in German and English only: visitors with
 * another UI language read the English text, with this note (in their
 * language) above it. On the terms it also gives their key points in
 * that language: by uploading you confirm that you are at least 16 and
 * have the rights to your video (§ 3 and § 5). The upload screen names
 * only the terms ("Mit dem Hochladen akzeptierst du die AGB."), and its
 * link leads here.
 */
import { useLang, useT } from "@/i18n";
import type { LegalDoc } from "@/lib/legal";

export function LegalLangNote({ doc }: { doc: LegalDoc }) {
  const lang = useLang();
  const t = useT();
  if (lang === "en" || lang === "de") return null;
  return (
    <div
      role="note"
      data-testid="legal-lang-note"
      className="mb-6 rounded-xl px-4 py-3 text-sm"
      style={{ background: "var(--surface-2)", border: "1px solid var(--border)", color: "var(--text-body)" }}
    >
      <p>{t("legal.onlyDeEn")}</p>
      {doc === "terms" && (
        <p className="mt-2 font-medium" style={{ color: "var(--text-strong)" }} data-testid="legal-key-points">
          {t("legal.termsKeyPoints")}
        </p>
      )}
    </div>
  );
}
