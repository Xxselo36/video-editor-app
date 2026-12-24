"use client";
/**
 * /pricing: the plans with their one list (./PlanPicker) and what every plan
 * includes, for whom plans are for sale (the server's answer, useForSale);
 * for everybody else today's closed beta. Until the server has answered, the
 * build says which of the two it will be (BILLING_COPY): the beta's page has
 * no word about plans.
 */
import Link from "next/link";
import { Check } from "lucide-react";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { SiteFooter } from "@/components/site/SiteFooter";
import { useT } from "@/i18n";
import { GermanOnly } from "@/features/order/GermanOnly";
import type { MessageKey } from "@/i18n/messages/en";
import {
  BILLING_COPY,
  loadBillingConfig,
  useBillingConfig,
  useBillingLoadFailed,
  useForSale,
} from "@/lib/account";
import { PlanPicker } from "./PlanPicker";
import { SubpageHeader } from "./SubpageHeader";
import { Unbroken } from "./Unbroken";
import s from "./pricing.module.css";

export function PricingView() {
  const t = useT();
  const config = useBillingConfig();
  const forSale = useForSale();
  return (
    <div className="relative flex min-h-screen flex-col" style={{ color: "var(--text-strong)" }}>
      <SubpageHeader homeHref="/" title={t("common.auth.pricing")} />
      {(forSale === null ? BILLING_COPY : forSale && config?.plans.length) ? <Plans /> : <ClosedBeta />}
      <SiteFooter />
    </div>
  );
}

/** What every plan includes: the numbers of the terms (backend/
 *  contract_texts.py), which the server doesn't sell without. */
const EVERY: [MessageKey, MessageKey][] = [
  ["site.pricing.exports", "site.pricing.exportsText"],
  ["site.pricing.edit", "site.pricing.editText"],
  ["site.pricing.length", "site.pricing.lengthText"],
  ["site.pricing.all", "site.pricing.allText"],
];

function Plans() {
  const t = useT();
  const config = useBillingConfig();
  return (
    <main className={cx("phase-fade", s.page)}>
      <h1 className={s.title}>{t("site.pricing.title")}</h1>
      <p className={s.lead}>{t("site.pricing.subtitle")}</p>
      {config?.testers_only && <p className={s.test}>{t(config.test_mode ? "site.pricing.testMode" : "site.pricing.notStarted")}</p>}
      <div className={s.cols}>
        <PlanPicker>
          <p>{t("site.pricing.note")}</p>
          <GermanOnly />
          {config?.notes && (
            <p lang="de">
              <Unbroken>{config.notes.pay}</Unbroken>
            </p>
          )}
        </PlanPicker>
        <section aria-labelledby="every-plan" className={s.every}>
          <h2 id="every-plan">{t("site.pricing.every")}</h2>
          <ul>
            {EVERY.map(([name, text]) => (
              <li key={name}>
                <Icon icon={Check} size={18} className={s.check} />
                <div>
                  <b>{t(name)}</b>
                  <span>{t(text)}</span>
                </div>
              </li>
            ))}
          </ul>
          {config ? (
            config.notes && (
              <div className={s.fine} lang="de">
                <p>
                  <Unbroken>{config.notes.minutes}</Unbroken>
                </p>
                <p>
                  <Unbroken>{config.notes.countries}</Unbroken>
                </p>
              </div>
            )
          ) : (
            <div className={s.fine} aria-hidden="true">
              <div className={cx("skeleton", s.skFine)} />
            </div>
          )}
        </section>
      </div>
    </main>
  );
}

function ClosedBeta() {
  const t = useT();
  const known = useForSale() !== null;
  const loadFailed = useBillingLoadFailed();
  return (
    <main className="phase-fade relative z-10 mx-auto w-full max-w-5xl flex-1 px-5 py-12">
      <h1 className="mb-10 text-4xl font-bold tracking-tight sm:text-5xl">{t("common.auth.pricing")}</h1>
      {known ? (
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
      ) : loadFailed ? (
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
      )}
    </main>
  );
}
