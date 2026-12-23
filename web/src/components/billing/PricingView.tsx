"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { IconCheck } from "@/components/Icons";
import { useLang, useT } from "@/i18n";
import { CLOSED_BETA, signUpHref } from "@/lib/auth";
import { orderHref } from "@/lib/paths";
import {
  fmtMinutes,
  loadBillingConfig,
  openPortal,
  PLAN_ORDER,
  useAuthState,
  useBillingConfig,
  useBillingLoadFailed,
  useForSale,
  useMe,
  type BillingPlan,
  type PlanId,
} from "@/lib/account";
import { SiteFooter } from "@/components/site/SiteFooter";
import { cx } from "@/components/ui/cx";
import { SubpageHeader } from "./SubpageHeader";

/**
 * /pricing — plans and prices come from GET /billing/config (never
 * hard-coded). A plan leads to its order page, signed out after signing up;
 * already subscribed → the Stripe customer portal.
 */
export function PricingView() {
  const t = useT();
  const lang = useLang();
  const router = useRouter();
  const config = useBillingConfig();
  const open = useForSale();
  const loadFailed = useBillingLoadFailed();
  const auth = useAuthState();
  const { me } = useMe();
  const [busy, setBusy] = useState<PlanId | null>(null);
  const [error, setError] = useState<string | null>(null);

  // A plan subscribed via Stripe (comp accounts have a plan but
  // usually no subscription behind it and may still buy one; if they do
  // have one — or a paused / unpaid one — the order page's answer is 409).
  const subscribedPlan = me?.subscription && me.plan && !me.comp ? me.plan : null;

  const choose = async (p: BillingPlan) => {
    if (!subscribedPlan) {
      const order = orderHref(p.id);
      router.push(auth.signedIn ? order : signUpHref(`${window.location.origin}${order}`));
      return;
    }
    setBusy(p.id);
    setError(null);
    try {
      await openPortal();
      // Navigating away — leave the button in its busy state.
    } catch {
      setError(t("app.account.portalFailed"));
      setBusy(null);
    }
  };

  const plans = config
    ? [...config.plans].sort((a, b) => PLAN_ORDER.indexOf(a.id) - PLAN_ORDER.indexOf(b.id))
    : [];
  const forSale = open === true && plans.length > 0;
  // The closed beta sells no plans: the words about them come only with them.
  const planWords = forSale || !CLOSED_BETA;

  return (
    <div className="relative flex min-h-screen flex-col" style={{ color: "var(--text-strong)" }}>
      <SubpageHeader homeHref="/" title={t("common.auth.pricing")} />

      <main className="phase-fade relative z-10 mx-auto w-full max-w-5xl flex-1 px-5 py-12">
        <h1 className={cx("text-4xl font-bold tracking-tight sm:text-5xl", planWords ? "mb-3" : "mb-10")}>
          {t(planWords ? "site.pricing.title" : "common.auth.pricing")}
        </h1>
        {planWords && (
          <p className="mb-10 max-w-xl text-base" style={{ color: "var(--text-body)" }}>
            {t("site.pricing.subtitle")}
          </p>
        )}

        {config === null || open === null ? (
          loadFailed ? (
            <div className="flex flex-col items-start gap-3">
              <p className="text-sm" style={{ color: "var(--text-body)" }}>
                {t("site.pricing.loadFailed")}
              </p>
              <button
                onClick={() => void loadBillingConfig()}
                className="rounded-full px-5 py-2 text-sm font-semibold"
                style={{ background: "var(--brand-solid)", color: "white" }}
              >
                {t("app.errors.tryAgain")}
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              {[0, 1, 2].map((i) => (
                <div key={i} className="skeleton h-80 rounded-2xl" />
              ))}
            </div>
          )
        ) : !forSale ? (
          <div
            className="max-w-xl rounded-2xl p-6"
            style={{ background: "var(--surface-1)", border: "1px solid var(--border)" }}
          >
            <div className="mb-2 text-lg font-bold">{t("site.pricing.betaTitle")}</div>
            <p className="mb-5 text-sm" style={{ color: "var(--text-body)" }}>
              {t("site.pricing.betaBody")}
            </p>
            <Link
              href="/app"
              className="inline-flex rounded-full px-5 py-2 text-sm font-semibold"
              style={{ background: "var(--brand-solid)", color: "white" }}
            >
              {t("site.header.openEditor")}
            </Link>
          </div>
        ) : (
          <>
            {config.test_mode && (
              <div
                className="mb-4 inline-flex rounded-full px-3 py-1 text-[11px] font-semibold"
                style={{ background: "var(--accent-tint)", color: "var(--accent)" }}
              >
                {t("site.pricing.testMode")}
              </div>
            )}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              {plans.map((p) => (
                <PlanCard
                  key={p.id}
                  plan={p}
                  popular={p.id === "pro"}
                  current={subscribedPlan === p.id || (!subscribedPlan && me?.plan === p.id)}
                  subscribed={Boolean(subscribedPlan)}
                  busy={busy === p.id}
                  disabled={busy !== null}
                  onChoose={() => void choose(p)}
                  lang={lang}
                />
              ))}
            </div>
            {error && (
              <p className="mt-4 text-sm" style={{ color: "var(--danger)" }}>
                {error}
              </p>
            )}
            <div className="mt-8 flex max-w-2xl flex-col gap-2 text-xs" style={{ color: "var(--text-muted)" }}>
              <p>{t("site.pricing.minutesHint")}</p>
              <p>{t("site.pricing.vatNote")}</p>
            </div>
          </>
        )}
      </main>

      <SiteFooter />
    </div>
  );
}

function PlanCard({
  plan,
  popular,
  current,
  subscribed,
  busy,
  disabled,
  onChoose,
  lang,
}: {
  plan: BillingPlan;
  popular: boolean;
  current: boolean;
  subscribed: boolean;
  busy: boolean;
  disabled: boolean;
  onChoose: () => void;
  lang: string;
}) {
  const t = useT();
  const per =
    plan.interval === "year" ? t("site.pricing.perYear") : plan.interval ? t("site.pricing.perMonth") : "";
  const features = [
    t("site.pricing.minutes", { minutes: fmtMinutes(plan.minutes, lang) }),
    t("site.pricing.retention", { days: plan.retention_days }),
    t("site.pricing.featureWorkflows"),
    t("site.pricing.featureVoice"),
  ];
  const label = !plan.available
    ? t("site.pricing.unavailable")
    : busy
      ? t("site.pricing.redirecting")
      : current
        ? subscribed
          ? t("site.pricing.manage")
          : t("site.pricing.current")
        : subscribed
          ? t("site.pricing.switch", { plan: plan.name })
          : t("site.pricing.choose", { plan: plan.name });
  const highlighted = popular || current;

  return (
    <div
      className="relative flex flex-col rounded-2xl p-6"
      style={{
        background: "var(--surface-1)",
        border: `1px solid ${highlighted ? "var(--brand)" : "var(--border)"}`,
        boxShadow: highlighted ? "var(--shadow-glow)" : "var(--shadow-sm)",
      }}
    >
      {(current || popular) && (
        <span
          className="absolute -top-3 left-6 rounded-full px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider"
          style={{ background: "var(--brand-solid)", color: "white" }}
        >
          {current ? t("site.pricing.current") : t("site.pricing.popular")}
        </span>
      )}
      <div className="mb-1 text-lg font-bold">{plan.name}</div>
      <div className="mb-5 flex items-baseline gap-1.5">
        {plan.price_formatted ? (
          <>
            <span className="text-3xl font-bold tracking-tight">{plan.price_formatted}</span>
            <span className="text-sm" style={{ color: "var(--text-muted)" }}>
              {per}
            </span>
          </>
        ) : (
          <span className="text-sm" style={{ color: "var(--text-muted)" }}>
            {t("site.pricing.priceAtCheckout")}
          </span>
        )}
      </div>
      <ul className="mb-6 flex flex-1 flex-col gap-2 text-sm" style={{ color: "var(--text-body)" }}>
        {features.map((f) => (
          <li key={f} className="flex items-start gap-2">
            <span className="mt-0.5 shrink-0" style={{ color: "var(--brand)" }}>
              <IconCheck size={14} strokeWidth={2.5} />
            </span>
            {f}
          </li>
        ))}
      </ul>
      <button
        onClick={onChoose}
        disabled={!plan.available || disabled || (current && !subscribed)}
        className="w-full rounded-xl px-4 py-3 text-sm font-semibold transition-transform hover:scale-[1.01] disabled:opacity-60 disabled:hover:scale-100"
        style={
          highlighted
            ? { background: "var(--brand-solid)", color: "white" }
            : {
                background: "var(--surface-2)",
                color: "var(--text-strong)",
                border: "1px solid var(--border-hover)",
              }
        }
      >
        {label}
      </button>
    </div>
  );
}
