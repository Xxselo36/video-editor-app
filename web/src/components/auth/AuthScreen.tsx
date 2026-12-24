"use client";
import type { ClipboardEvent } from "react";
import { KeyRound } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { WriteTo } from "@/components/billing/WriteTo";
import { LogoWord } from "@/components/Logo";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { PHRASES } from "@/components/ui/phrases";
import { LanguageSwitcher, useT } from "@/i18n";
import { useAuthState } from "@/lib/account";
import { SiteFooter } from "@/components/site/SiteFooter";
import { AUTH_TEST, CLOSED_BETA } from "@/lib/auth";
import { typedEmail } from "@/lib/typedEmail";

/** The form's place, as tall as Clerk's card: what stands below it doesn't
 *  jump when that comes. */
const PLACE = { "sign-in": "grid min-h-[313px]", "sign-up": "grid min-h-[386px]" };
const CardSkeleton = () => <div className="skeleton rounded-3xl" />;
const ClerkAuthForm = dynamic(() => import("./ClerkAuthForm"), { ssr: false, loading: CardSkeleton });
// Test auth (NEXT_PUBLIC_AUTH_TEST=1): a test-user picker instead of Clerk.
const MockSignIn = AUTH_TEST
  ? dynamic(() => import("./MockAuthProvider").then((m) => m.MockSignIn), { ssr: false })
  : null;

// Stands for the bold lead in the translated sentence (as TermsNotice's link).
const SLOT = "\u0000";

/** The closed beta, before anyone makes an account for nothing: an account
 *  alone can't upload. It offers no way to ask for access (there is none:
 *  the owner approves addresses). */
function ClosedBetaNote() {
  const t = useT();
  const [before, after = ""] = t("app.auth.closedBeta", { title: SLOT }).split(SLOT);
  return (
    <p
      data-testid="closed-beta-note"
      className={cx(
        "flex items-start gap-3 text-pretty rounded-2xl border border-[color-mix(in_srgb,var(--brand)_35%,var(--border))] bg-[color-mix(in_srgb,var(--brand)_8%,var(--surface-1))] px-4 py-3.5 text-sm leading-normal text-[var(--text-body)]",
        PHRASES,
      )}
    >
      <Icon icon={KeyRound} size={18} className="mt-0.5 text-[var(--brand-hover)]" />
      <span className="min-w-0">
        {before}
        <strong className="font-semibold text-[var(--text-strong)]">{t("app.auth.closedBetaTitle")}</strong>
        {after}
      </span>
    </p>
  );
}

/** Under the form: for somebody who looks for "forgot password" (there is
 *  none to forget), or waits for a code that doesn't come. */
function CodeHelp() {
  const t = useT();
  return (
    <p
      data-testid="sign-in-help"
      className={cx("text-pretty px-4 text-center text-[13px] leading-normal text-[var(--text-muted)]", PHRASES)}
    >
      <WriteTo>{t("app.auth.help")}</WriteTo>
    </p>
  );
}

/** An address pasted into the form goes in as it looks (lib/typedEmail): one
 *  that ends in a sign nobody sees doesn't fit the pattern of Clerk's field,
 *  and all the browser says is that its format is wrong. (By a command: to
 *  Clerk, and to "undo", it is typed.) Any other paste is the browser's. */
function pasteAsItLooks(e: ClipboardEvent) {
  const { target } = e;
  if (!(target instanceof HTMLInputElement) || (target.type !== "email" && target.inputMode !== "email")) return;
  const text = e.clipboardData.getData("text/plain");
  const clean = typedEmail(text);
  if (clean !== text && document.execCommand("insertText", false, clean)) e.preventDefault();
}

/** Page shell around Clerk's <SignIn>/<SignUp> (sign-in / sign-up routes),
 *  with the legal footer (imprint, privacy and terms before signing up). */
export function AuthScreen({ mode }: { mode: "sign-in" | "sign-up" }) {
  const t = useT();
  const auth = useAuthState();
  return (
    <div className="relative z-10 flex min-h-screen flex-col" style={{ color: "var(--text-strong)" }}>
      <header
        className="flex items-center justify-between gap-3 px-4 py-4 sm:px-6"
        style={{ borderBottom: "1px solid var(--border)" }}
      >
        <Link href="/" className="shrink-0 transition-opacity hover:opacity-80" aria-label={t("site.header.homeAria")}>
          <LogoWord />
        </Link>
        <LanguageSwitcher />
      </header>
      <main className="flex flex-1 items-start justify-center px-4 py-10 sm:items-center">
        {auth.failed ? (
          <p className="max-w-sm text-center text-sm" style={{ color: "var(--text-body)" }}>
            {t("app.auth.loadFailed")}
          </p>
        ) : (
          // One column, as wide as the form (25rem at most).
          <div className="flex w-full max-w-[400px] flex-col gap-4" onPasteCapture={pasteAsItLooks}>
            {CLOSED_BETA && <ClosedBetaNote />}
            <div className={PLACE[mode]}>
              {MockSignIn ? <MockSignIn mode={mode} /> : <ClerkAuthForm mode={mode} fallback={<CardSkeleton />} />}
            </div>
            <CodeHelp />
          </div>
        )}
      </main>
      <SiteFooter />
    </div>
  );
}
