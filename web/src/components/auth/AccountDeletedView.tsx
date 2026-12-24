"use client";
/**
 * /deleted: the account is gone, said once, to whoever was signed in with it
 * (lib/accountGone). `?plan=1`: a plan ended with it.
 */
import Link from "next/link";
import { useEffect, useSyncExternalStore } from "react";
import { useDocumentTitle } from "@/components/DocumentTitle";
import { PRIMARY_BUTTON, PRIMARY_STYLE, SiteShell } from "@/components/site/SiteShell";
import { registerEnglish, useT } from "@/i18n";
import { enDeleting } from "@/i18n/messages/en/deleting";
import { forgetGone } from "@/lib/accountGoneMark";
import { screenTitle } from "@/lib/title";

// (Before anything renders: these aren't in every page's English.)
registerEnglish(enDeleting);

const noSubscription = () => () => {};
const planEnded = () => new URLSearchParams(window.location.search).has("plan");

export function AccountDeletedView() {
  const t = useT();
  const plan = useSyncExternalStore(noSubscription, planEnded, () => false);
  useDocumentTitle(screenTitle(t("common.accountDeleted.title")));
  useEffect(forgetGone, []);
  return (
    <SiteShell>
      <h1 className="mb-3 text-balance text-3xl font-bold tracking-tight">{t("common.accountDeleted.title")}</h1>
      <div className="mb-8 flex flex-col gap-3 text-pretty text-base" style={{ color: "var(--text-body)" }}>
        <p>{t("common.accountDeleted.body")}</p>
        {plan && <p>{t("common.accountDeleted.plan")}</p>}
      </div>
      <Link href="/" className={PRIMARY_BUTTON} style={PRIMARY_STYLE}>
        {t("common.backHome")}
      </Link>
    </SiteShell>
  );
}
