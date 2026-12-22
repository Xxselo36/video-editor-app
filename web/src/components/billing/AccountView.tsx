"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useLang, useT, type TFn } from "@/i18n";
import {
  fmtDate,
  fmtMinutes,
  openPortal,
  planName,
  refreshMe,
  useAuthState,
  useBillingConfig,
  useMe,
  type Me,
  type MeAccess,
} from "@/lib/account";
import { accessOf, exportsPerVideo, isClosedOut, minutesOf, type MinutesLeft } from "@/lib/access";
import { track } from "@/lib/analytics";
import { useConfig } from "@/lib/config";
import { inMinutes } from "@/lib/i18n/inMinutes";
import { fmtCount } from "@/lib/i18n/plural";
import { sentences } from "@/lib/i18n/sentences";
import { minimumCharge } from "@/lib/minutes";
import { AppPage } from "@/components/AppPage";
import { PageTitle } from "@/components/PageTitle";
import { useInShell } from "@/components/shell/useShell";
import { SectionLabel } from "@/components/ui/Card";
import { cx } from "@/components/ui/cx";
import { PHRASES } from "@/components/ui/phrases";
import { SubpageHeader } from "./SubpageHeader";

/** Subscription status → one line (and whether it needs attention). */
function statusLine(me: Me, t: TFn, lang: string): { text: string; warn: boolean } | null {
  const s = me.subscription;
  if (me.comp) return { text: t("app.account.status.comp"), warn: false };
  if (!s) return null;
  const renews = fmtDate(s.renews_at, lang);
  const ends = fmtDate(s.ends_at, lang);
  switch (s.status) {
    case "active":
      return {
        text: renews ? t("app.account.status.active", { date: renews }) : t("app.account.status.activeNoDate"),
        warn: false,
      };
    case "on_trial":
      return {
        text: renews ? t("app.account.status.trial", { date: renews }) : t("app.account.status.activeNoDate"),
        warn: false,
      };
    case "cancelled":
      return { text: t("app.account.status.cancelled", { date: ends || renews }), warn: true };
    case "past_due":
    case "unpaid":
      return { text: t("app.account.status.pastDue"), warn: true };
    case "paused":
      return { text: t("app.account.status.paused"), warn: true };
    case "expired":
      return { text: t("app.account.status.expired"), warn: true };
    default:
      return { text: s.status, warn: false };
  }
}

// The card of this page: its blocks under each other.
const CARD = cx(
  "flex flex-col gap-6 rounded-2xl border border-[var(--border)] bg-[var(--surface-1)] p-5 shadow-[var(--shadow-sm)] sm:p-6",
  PHRASES,
);
const HEADLINE = "text-balance text-2xl font-bold";

/** The closed beta's grant: its minutes every month, and until when. */
function BetaBlock({ beta }: { beta: NonNullable<MeAccess["beta"]> }) {
  const t = useT();
  const lang = useLang();
  const until = fmtDate(beta.until, lang);
  return (
    <div data-testid="account-beta">
      <SectionLabel className="mb-1">{t("app.account.betaAccess")}</SectionLabel>
      {beta.minutes_per_month !== undefined && (
        <div className={HEADLINE}>{t("app.account.betaMonthly", { n: fmtMinutes(beta.minutes_per_month, lang) })}</div>
      )}
      {until && <div className="mt-1 text-sm text-[var(--text-body)]">{t("app.account.betaUntil", { date: until })}</div>}
    </div>
  );
}

/** The minutes used in the running period; `renews` words the day new ones
 *  come (none in the beta's last month). */
function MinutesBlock({
  minutes,
  renews,
}: {
  minutes: MinutesLeft;
  renews: "app.account.resetsOn" | "app.account.betaNext";
}) {
  const t = useT();
  const lang = useLang();
  const usedPct = minutes.total > 0 ? Math.min(100, (minutes.used / minutes.total) * 100) : 0;
  const usage = t("app.account.usageOf", {
    used: fmtMinutes(minutes.used, lang),
    limit: fmtMinutes(minutes.total, lang),
  });
  const next = fmtDate(minutes.renewsAt, lang);
  return (
    <div data-testid="account-minutes">
      <SectionLabel className="mb-2">{t("app.account.usage")}</SectionLabel>
      <div className="mb-2 text-sm tabular-nums" style={{ color: "var(--text-body)" }}>
        {usage}
      </div>
      <div
        className="h-2 w-full overflow-hidden rounded-full"
        style={{ background: "var(--surface-2)" }}
        role="progressbar"
        aria-label={t("app.account.usage")}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(usedPct)}
        aria-valuetext={usage}
      >
        <div
          className="h-full rounded-full"
          style={{
            width: `${usedPct}%`,
            background: usedPct >= 90 ? "var(--warn)" : "var(--brand)",
          }}
        />
      </div>
      {next && (
        <div className="mt-2 text-xs" style={{ color: "var(--text-muted)" }}>
          {t(renews, { date: next })}
        </div>
      )}
    </div>
  );
}

/** The account where no plan is needed or sold (the closed beta; the
 *  owner's): what lets it in, and its minutes. Nothing to choose or to buy
 *  here. */
function AccessCard({ me }: { me: Me }) {
  const t = useT();
  const lang = useLang();
  const config = useConfig();
  const who = accessOf(me);
  if (who === "owner") {
    // (No minutes to run out of, no plan to miss.)
    return (
      <div className={CARD} data-testid="account-access" data-access={who}>
        <div className={HEADLINE}>{t("app.account.owner")}</div>
      </div>
    );
  }
  if (isClosedOut(me)) {
    return (
      <div className={CARD} data-testid="account-access" data-access={who}>
        <div>
          <h2 className={HEADLINE}>{t("app.access.title")}</h2>
          <p className="mt-2 max-w-[65ch] text-pretty text-sm leading-relaxed text-[var(--text-body)]">{t("app.access.body")}</p>
        </div>
      </div>
    );
  }
  const beta = me.access?.beta?.active ? me.access.beta : null;
  const minutes = minutesOf(me);
  // What counts, and how often a video can be exported: each only where
  // the server says it holds.
  const least = minimumCharge(config.limits);
  const exports = exportsPerVideo(me, config);
  const note = sentences(
    lang,
    least > 0 ? t("app.account.betaNoteMin", { min: inMinutes(least, lang) }) : t("app.account.betaNote"),
    exports === null ? null : t("app.account.betaNoteExports", { n: fmtCount(exports, lang) }),
  );
  return (
    <div className={CARD} data-testid="account-access" data-access={who}>
      {beta && <BetaBlock beta={beta} />}
      {minutes ? (
        <>
          <MinutesBlock minutes={minutes} renews="app.account.betaNext" />
          <p className="text-pretty text-xs leading-normal text-[var(--text-muted)]" data-testid="account-access-note">
            {note}
          </p>
        </>
      ) : (
        !beta && <p className="text-sm text-[var(--text-body)]">{t("app.settings.closedBeta")}</p>
      )}
    </div>
  );
}

/**
 * /app/account — plan, status, minutes used this period, and the ways
 * to the Stripe customer portal and /pricing; in the closed beta, where
 * no plans are sold, what lets the account in and its minutes (AccessCard).
 * Back from checkout with ?billing=success: wait for the webhook to land
 * (poll /me, ~30 s).
 */
export function AccountView() {
  const t = useT();
  const lang = useLang();
  const shell = useInShell();
  const auth = useAuthState();
  const { status, me } = useMe();
  const config = useBillingConfig();
  const [banner, setBanner] = useState<"pending" | "done" | "slow" | null>(null);
  const [portalBusy, setPortalBusy] = useState(false);
  const [portalError, setPortalError] = useState(false);

  // window.location, not useSearchParams: no Suspense boundary needed
  // for the static prerender.
  useEffect(() => {
    const url = new URL(window.location.href);
    if (url.searchParams.get("billing") !== "success") return;
    url.searchParams.delete("billing");
    window.history.replaceState(window.history.state, "", url);
    // Stripe Checkout sends buyers here only after a completed payment.
    track("checkout_done");
    setBanner("pending");
    let stopped = false;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      const m = await refreshMe();
      if (stopped) return;
      if (m?.plan && m.subscription && !m.comp) {
        setBanner("done");
        return;
      }
      if (++tries >= 15) {
        setBanner("slow");
        return;
      }
      timer = setTimeout(poll, 2000);
    };
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);

  const manage = async () => {
    setPortalBusy(true);
    setPortalError(false);
    try {
      await openPortal(); // navigates away
    } catch {
      setPortalError(true);
      setPortalBusy(false);
    }
  };

  const email = auth.email ?? me?.user?.email ?? null;
  // Plans, where they are sold; the owner needs none (his own, if he has one).
  const plans = Boolean(me?.billing?.enabled) && (accessOf(me) !== "owner" || Boolean(me?.plan || me?.subscription));
  const status1 = me ? statusLine(me, t, lang) : null;
  const minutes = minutesOf(me);
  const beta = me?.access?.beta?.active ? me.access.beta : null;

  const title = t("app.account.title");
  const content = (
    <>
      {email && (
        <p className="mb-8 break-words text-sm" style={{ color: "var(--text-muted)" }}>
          {t("app.account.signedInAs", { email })}
        </p>
      )}

      {banner && (
        <div
          role="status"
          className="mb-6 rounded-2xl px-4 py-3 text-sm"
          style={{
            background: banner === "slow" ? "var(--surface-2)" : "var(--brand-tint)",
            border: `1px solid ${banner === "slow" ? "var(--border)" : "var(--brand)"}`,
            color: "var(--text-strong)",
          }}
        >
          {banner === "pending"
            ? t("app.account.successPending")
            : banner === "done"
              ? t("app.account.successDone", { plan: planName(me?.plan, config) })
              : t("app.account.successSlow")}
        </div>
      )}

      {!me ? (
        status === "error" ? (
          <p className="text-sm" style={{ color: "var(--text-body)" }}>
            {t("app.account.loadFailed")}
          </p>
        ) : (
          <div className="skeleton h-48 rounded-2xl" />
        )
      ) : !plans ? (
        <AccessCard me={me} />
      ) : (
        <div className={CARD}>
          {beta && <BetaBlock beta={beta} />}
          <div>
            <div className="mb-1 flex items-center gap-2">
              <span
                className="text-[11px] font-semibold uppercase tracking-[0.15em]"
                style={{ color: "var(--text-muted)" }}
              >
                {t("app.account.plan")}
              </span>
              {me.subscription?.test_mode && (
                <span
                  className="rounded-full px-2 py-0.5 text-[10px] font-semibold"
                  style={{ background: "var(--accent-tint)", color: "var(--accent)" }}
                >
                  {t("app.account.testMode")}
                </span>
              )}
            </div>
            <div className="text-2xl font-bold">
              {me.plan ? planName(me.plan, config) : t("app.account.noPlan")}
            </div>
            {status1 && (
              <div
                className="mt-1 text-sm"
                style={{ color: status1.warn ? "var(--warn)" : "var(--text-body)" }}
              >
                {status1.text}
              </div>
            )}
          </div>

          {minutes && <MinutesBlock minutes={minutes} renews="app.account.resetsOn" />}

          <div className="flex flex-wrap gap-2">
            {me.subscription && (
              <button
                onClick={() => void manage()}
                disabled={portalBusy}
                className="rounded-full px-5 py-2 text-sm font-semibold disabled:opacity-60"
                style={{ background: "var(--brand-solid)", color: "white" }}
              >
                {t("app.account.manage")}
              </button>
            )}
            <Link
              href="/pricing"
              className="rounded-full px-5 py-2 text-sm font-semibold"
              style={
                me.subscription
                  ? {
                      background: "var(--surface-2)",
                      color: "var(--text-strong)",
                      border: "1px solid var(--border-hover)",
                    }
                  : { background: "var(--brand-solid)", color: "white" }
              }
            >
              {me.plan ? t("app.account.changePlan") : t("app.account.choosePlan")}
            </Link>
          </div>
          {portalError && (
            <p className="-mt-3 text-xs" style={{ color: "var(--danger)" }}>
              {t("app.account.portalFailed")}
            </p>
          )}
          {me.subscription && (
            <p className="-mt-3 text-xs" style={{ color: "var(--text-muted)" }}>
              {t("app.account.manageHint")}
            </p>
          )}
        </div>
      )}
    </>
  );

  // In the app shell (reached from Einstellungen): its screen, the menu
  // is the way back.
  if (shell) {
    return (
      <AppPage width="2xl">
        <PageTitle bar={title}>{title}</PageTitle>
        <div className="min-[960px]:mt-2">{content}</div>
      </AppPage>
    );
  }
  return (
    <main className="relative flex min-h-screen flex-col" style={{ color: "var(--text-strong)" }}>
      <SubpageHeader homeHref="/app" title={title} />

      <div className="phase-fade relative z-10 mx-auto w-full max-w-2xl flex-1 px-5 py-10">
        <h1 className="mb-1 text-3xl font-bold tracking-tight">{title}</h1>
        {content}
      </div>
    </main>
  );
}
