"use client";
import { Fragment, useEffect, useState } from "react";
import Link from "next/link";
import { notFound, usePathname, useRouter } from "next/navigation";
import { LogoMark } from "@/components/Logo";
import { useT } from "@/i18n";
import { useAuthState, useBillingLoadFailed, useForSale, useNothingForSale } from "@/lib/account";
import { GONE_KEY, isGone } from "@/lib/accountGone";
import { deletedPage } from "@/lib/accountGoneMark";
import { ACCOUNT_DELETED_EVENT } from "@/lib/api";
import { signInHref } from "@/lib/auth";
import { PLAN_PATH } from "@/lib/paths";

/** The account was deleted: forget it here, sign out and say so. */
function leave(): void {
  import("@/features/settings/leaveAccount").then(
    (m) => m.leaveAccount(),
    // Safari stops what a page still loads as soon as it goes to another. So
    // the dialog may be on its way already, and this takes the place of that:
    // it has to be the same page, the plan included.
    () => window.location.assign(deletedPage()),
  );
}

/**
 * /app/* with accounts on: signed-out visitors are sent to sign-in and
 * come back to the exact URL (so /app/edit/… reopens that project).
 * Whose account was deleted, in this tab or in another one, goes to the
 * page that says so instead (lib/accountGone). And a page for whom plans are
 * for sale isn't there while nothing is: nobody signs in to be told so.
 * Only mounted when AUTH_ENABLED (see app/app/layout.tsx).
 */
export function AppGate({ children }: { children: React.ReactNode }) {
  const t = useT();
  const auth = useAuthState();
  const router = useRouter();
  const needsSignIn = auth.loaded && !auth.signedIn && !auth.failed;
  // The account was deleted: the server says so, or another tab.
  const [told, setTold] = useState(false);
  const goodbye = told || (needsSignIn && isGone());
  const selling = usePathname().startsWith(PLAN_PATH);
  const nothing = useNothingForSale();
  const forSale = useForSale();
  const failed = useBillingLoadFailed();
  const unknown = forSale === null && !failed;
  const toSignIn = needsSignIn && !goodbye && !(selling && (nothing || unknown));

  useEffect(() => {
    const tell = () => setTold(true);
    const onStorage = (e: StorageEvent) => {
      if (e.key === GONE_KEY && e.newValue) tell();
    };
    window.addEventListener(ACCOUNT_DELETED_EVENT, tell);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(ACCOUNT_DELETED_EVENT, tell);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  useEffect(() => {
    if (goodbye) leave();
    else if (toSignIn) router.replace(signInHref(window.location.href));
  }, [goodbye, toSignIn, router]);

  // Keyed by user: switching accounts must not keep the last user's
  // editor state around.
  if (auth.signedIn) return <Fragment key={auth.userId ?? ""}>{children}</Fragment>;
  if (needsSignIn && !goodbye && selling && nothing) notFound();

  return (
    <main
      className="relative z-10 flex min-h-screen flex-col items-center justify-center gap-4 px-6 text-center"
      style={{ color: "var(--text-strong)" }}
    >
      <LogoMark size={36} />
      {auth.failed ? (
        <>
          <p className="max-w-sm text-sm" style={{ color: "var(--text-body)" }}>
            {t("app.auth.loadFailed")}
          </p>
          <button
            onClick={() => window.location.reload()}
            className="rounded-full px-5 py-2 text-sm font-semibold"
            style={{ background: "var(--brand-solid)", color: "white" }}
          >
            {t("app.errors.tryAgain")}
          </button>
        </>
      ) : toSignIn ? (
        <>
          <p className="max-w-sm text-sm" style={{ color: "var(--text-body)" }}>
            {t("app.auth.signInToContinue")}
          </p>
          <Link
            href={signInHref()}
            className="rounded-full px-5 py-2 text-sm font-semibold"
            style={{ background: "var(--brand-solid)", color: "white" }}
          >
            {t("common.auth.signIn")}
          </Link>
        </>
      ) : (
        <div className="skeleton h-3 w-24" />
      )}
    </main>
  );
}
