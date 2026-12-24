"use client";
/**
 * /deleted: the account is gone, said once, to whoever was signed in with it
 * (lib/accountGone). `?plan=1`: a plan ended with it. Whoever comes here and
 * is signed in with an account that is there goes to the app.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { PRIMARY_BUTTON, PRIMARY_STYLE, SiteShell } from "@/components/site/SiteShell";
import { registerEnglish, useT } from "@/i18n";
import { enDeleting } from "@/i18n/messages/en/deleting";
import { useAuthState } from "@/lib/account";
import { forgetGone, readGone, type Gone } from "@/lib/accountGoneMark";
import { screenTitle } from "@/lib/title";

// (Before anything renders: these aren't in every page's English.)
registerEnglish(enDeleting);

const noSubscription = () => () => {};
const planEnded = () => new URLSearchParams(window.location.search).has("plan");
/** The page takes the mark away once it has read it: it is kept here. */
let mark: Gone | null = null;
function markRead(): Gone | null {
  const now = readGone();
  if (now && (now.id !== mark?.id || now.plan !== mark.plan)) mark = now;
  return mark;
}

/** Is it to be said? null: nobody knows yet who is signed in. */
function useToBeSaid(gone: Gone | null): boolean | null {
  const { loaded, failed, signedIn, userId } = useAuthState();
  // (Clerk may still know the account for a moment. Another one that is signed
  // in by now has nothing to do with it.)
  if (gone && !(signedIn && gone.id && gone.id !== userId)) return true;
  if (signedIn) return false;
  // Signed out, and no mark: it found no room, or it was said before.
  return loaded || failed ? true : null;
}

export function AccountDeletedView() {
  const t = useT();
  const router = useRouter();
  const asked = useSyncExternalStore(noSubscription, planEnded, () => false);
  const gone = useSyncExternalStore(noSubscription, markRead, () => null);
  const say = useToBeSaid(gone);
  useDocumentTitle(screenTitle(t("common.accountDeleted.title")));
  useEffect(() => {
    if (say) forgetGone();
    else if (say === false) router.replace("/app");
  }, [say, router]);
  return (
    <SiteShell>
      {say ? (
        <>
          <h1 className="mb-3 text-balance text-3xl font-bold tracking-tight">{t("common.accountDeleted.title")}</h1>
          <div className="mb-8 flex flex-col gap-3 text-pretty text-base" style={{ color: "var(--text-body)" }}>
            <p>{t("common.accountDeleted.body")}</p>
            {(asked || gone?.plan) && <p>{t("common.accountDeleted.plan")}</p>}
          </div>
          <Link href="/" className={PRIMARY_BUTTON} style={PRIMARY_STYLE}>
            {t("common.backHome")}
          </Link>
        </>
      ) : (
        <div aria-busy="true" className="flex flex-col items-center gap-4">
          <div className="skeleton h-9 w-64 max-w-full" />
          <div className="skeleton h-12 w-72 max-w-full" />
        </div>
      )}
    </SiteShell>
  );
}
