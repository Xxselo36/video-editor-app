"use client";
import { Fragment, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LogoMark } from "@/components/Logo";
import { useT } from "@/i18n";
import { useAuthState } from "@/lib/account";
import { DELETED_PATH, GONE_KEY, farewell, forgetGone, goneOf, readGone } from "@/lib/accountGone";
import { ACCOUNT_DELETED_EVENT } from "@/lib/api";
import { getAuthState, signInHref } from "@/lib/auth";

/** The account was deleted: forget it here, sign out and say so. */
function leaveAccount(): void {
  import("@/features/settings/leaveAccount").then(
    (m) => m.leaveAccount(),
    () => window.location.assign(DELETED_PATH),
  );
}

/**
 * /app/* with accounts on: signed-out visitors are sent to sign-in and
 * come back to the exact URL (so /app/edit/… reopens that project).
 * Whose account was deleted, in this tab or in another one, goes to the
 * page that says so instead (lib/accountGone).
 * Only mounted when AUTH_ENABLED (see app/app/layout.tsx).
 */
export function AppGate({ children }: { children: React.ReactNode }) {
  const t = useT();
  const auth = useAuthState();
  const router = useRouter();
  const needsSignIn = auth.loaded && !auth.signedIn && !auth.failed;
  const goodbye = needsSignIn ? farewell() : null;

  useEffect(() => {
    if (needsSignIn) router.replace(farewell() ?? signInHref(window.location.href));
  }, [needsSignIn, router]);

  // Somebody else is signed in here by now.
  useEffect(() => {
    const gone = auth.signedIn ? readGone() : null;
    if (gone && gone.id !== auth.userId) forgetGone();
  }, [auth.signedIn, auth.userId]);

  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      const { signedIn, userId } = getAuthState();
      if (e.key === GONE_KEY && signedIn && goneOf(e.newValue)?.id === userId) leaveAccount();
    };
    window.addEventListener(ACCOUNT_DELETED_EVENT, leaveAccount);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(ACCOUNT_DELETED_EVENT, leaveAccount);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  // Keyed by user: switching accounts must not keep the last user's
  // editor state around.
  if (auth.signedIn) return <Fragment key={auth.userId ?? ""}>{children}</Fragment>;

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
      ) : needsSignIn && !goodbye ? (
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
