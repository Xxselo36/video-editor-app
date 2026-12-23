/**
 * Shell of the legal pages (imprint, privacy, terms, where the data lies):
 * header with the language switcher, the German and the English text —
 * globals.css shows the one matching <html lang> (German for "de", English
 * otherwise, set before the first paint) — and the legal footer. Server
 * Component: the texts are static HTML, readable without JavaScript (English
 * then).
 */
import Link from "next/link";
import { LogoWord } from "@/components/Logo";
import { LanguageSwitcher } from "@/i18n";
import { SiteFooter } from "@/components/site/SiteFooter";
import { LEGAL_DRAFT, LEGAL_UPDATED, mailto, type LegalDoc } from "@/lib/legal";
import { DataLink } from "./DataLink";
import { LegalAnchors } from "./LegalAnchors";
import { LegalLangNote } from "./LegalLangNote";
import { OperatorCheck } from "./OperatorCheck";

export function LegalPage({ doc, de, en }: { doc: LegalDoc; de: React.ReactNode; en: React.ReactNode }) {
  return (
    <LegalShell doc={doc}>
      <article lang="de" data-legal-lang="de">
        {de}
      </article>
      <article lang="en" data-legal-lang="en">
        {en}
      </article>
    </LegalShell>
  );
}

/** Everything around the texts. */
export function LegalShell({ doc, children }: { doc: LegalDoc; children: React.ReactNode }) {
  return (
    <div className="relative z-10 flex min-h-screen flex-col" style={{ color: "var(--text-body)" }}>
      <header
        className="flex items-center justify-between gap-3 px-4 py-4 sm:px-6"
        style={{ borderBottom: "1px solid var(--border)" }}
      >
        <Link href="/" className="shrink-0 transition-opacity hover:opacity-80">
          <LogoWord />
        </Link>
        <LanguageSwitcher />
      </header>
      <main className="mx-auto w-full max-w-2xl flex-1 px-5 py-10 text-sm leading-relaxed">
        <LegalAnchors />
        <LegalLangNote doc={doc} />
        <OperatorCheck />
        {children}
      </main>
      <SiteFooter>
        <DataLink />
      </SiteFooter>
    </div>
  );
}

/** Page title, subtitle, "Stand" line (LegalHead) and — while the text is a
 *  draft — the draft banner, all of the legal text `doc`. */
export function LegalTitle({
  lang,
  title,
  subtitle,
  doc,
}: {
  lang: "de" | "en";
  title: string;
  subtitle?: string;
  doc: LegalDoc;
}) {
  const draft = LEGAL_DRAFT[doc];
  const updated = LEGAL_UPDATED[doc];
  return (
    <>
      {draft && (
        <p
          className="mb-5 rounded-xl px-4 py-3 text-sm font-semibold"
          style={{
            background: "rgba(245, 158, 11, 0.12)",
            border: "1px solid rgba(245, 158, 11, 0.45)",
            color: "#fcd34d",
          }}
        >
          {lang === "de" ? "Entwurf – anwaltliche Prüfung ausstehend" : "Draft – pending legal review"}
        </p>
      )}
      <LegalHead title={title} subtitle={subtitle} updated={{ lang, day: updated[lang] }} />
    </>
  );
}

/** The title of a legal text, and the day what it says last changed. */
export function LegalHead({
  title,
  subtitle,
  updated,
}: {
  title: string;
  subtitle?: string;
  updated: { lang: "de" | "en"; day: string };
}) {
  return (
    <>
      {/* ("Nutzungsbedingungen" is wider than a small phone, or one with
          large type: a hyphen then, not a page that slides sideways.) */}
      <h1 className="mb-2 hyphens-auto wrap-break-word text-3xl font-bold" style={{ color: "var(--text-strong)" }}>
        {title}
      </h1>
      {subtitle && <p style={{ color: "var(--text-muted)" }}>{subtitle}</p>}
      <p className="mb-2 text-xs" style={{ color: "var(--text-muted)" }}>
        {updated.lang === "de" ? `Stand: ${updated.day}` : `Last updated: ${updated.day}`}
      </p>
    </>
  );
}

/** A section heading. A section other pages link to gets an `id` in each
 *  language and the same `anchor` in both (see LegalAnchors). */
export function H({ children, id, anchor }: { children: React.ReactNode; id?: string; anchor?: string }) {
  return (
    <h2
      id={id}
      data-anchor={anchor}
      className="mb-2 mt-8 scroll-mt-6 font-semibold"
      style={{ color: "var(--text-strong)" }}
    >
      {children}
    </h2>
  );
}

export function Ul({ children }: { children: React.ReactNode }) {
  return <ul className="list-disc space-y-1 pl-5">{children}</ul>;
}

/** A mailto link: the address as its text, or `children` with a
 *  prefilled `mail` (subject and body). */
export function Mail({
  address,
  mail,
  children,
}: {
  address: string;
  mail?: { subject: string; body: string[] };
  children?: React.ReactNode;
}) {
  return address.includes("@") && !address.startsWith("[") ? (
    <a href={mailto(address, mail)} className="underline underline-offset-2">
      {children ?? address}
    </a>
  ) : (
    <>{address}</>
  );
}
