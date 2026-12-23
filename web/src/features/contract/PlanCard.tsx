"use client";
/**
 * The plan in the account: its name, what about it, the minutes, and the ways
 * to another plan and to the customer portal (./planView says which).
 */
import { useState } from "react";
import Link from "next/link";
import { Undo2 } from "lucide-react";
import { BetaBlock } from "@/components/billing/BetaBlock";
import { MinutesBlock } from "@/components/billing/MinutesBlock";
import { Button, PRESS, buttonClass } from "@/components/ui/Button";
import { SectionLabel } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { cx } from "@/components/ui/cx";
import { useLang, useT } from "@/i18n";
import { minutesOf } from "@/lib/access";
import { openPortal, useBillingConfig, type Me } from "@/lib/account";
import { PLAN_PATH, WITHDRAW_PATH } from "@/lib/paths";
import { planView } from "./planView";
import a from "./account.module.css";

export function PlanCard({ me }: { me: Me }) {
  const t = useT();
  const lang = useLang();
  const view = planView(me, t, lang, useBillingConfig());
  const minutes = minutesOf(me);
  const beta = me.access?.beta?.active ? me.access.beta : null;
  const [opening, setOpening] = useState(false);
  const [failed, setFailed] = useState(false);
  if (!view) return null;

  const manage = async () => {
    if (opening) return;
    setOpening(true);
    setFailed(false);
    try {
      await openPortal(); // leaves the page
    } catch {
      setFailed(true);
      setOpening(false);
    }
  };

  return (
    <section className={a.card} aria-labelledby="account-plan" data-testid="account-plan">
      {beta && <BetaBlock beta={beta} />}
      <div>
        <div className="mb-1 flex items-center gap-2">
          <SectionLabel id="account-plan">{t("app.account.plan")}</SectionLabel>
          {me.billing?.test_mode && <span className={a.test}>{t("app.account.testMode")}</span>}
        </div>
        <h2 className={a.name}>{view.name ?? t("app.account.noPlan")}</h2>
        {view.status.map((line) => (
          <Status key={line.text} {...line} />
        ))}
        {view.undo && (
          <Link href={`${WITHDRAW_PATH}?order=${encodeURIComponent(view.undo)}`} className={a.undo}>
            <Icon icon={Undo2} size={16} />
            <span>{t("app.account.undoChange")}</span>
          </Link>
        )}
      </div>

      {minutes && <MinutesBlock minutes={minutes} label={t("app.account.minutes")} note={view.minutes} />}

      {(view.change || view.manage || !view.name) && (
        <div className={a.actions}>
          {!view.name && (
            <Link href="/pricing" className={cx(buttonClass("primary", "md"), PRESS, a.action)}>
              {t("app.account.choosePlan")}
            </Link>
          )}
          {view.change && (
            <Link href={PLAN_PATH} className={cx(buttonClass("tint", "md"), PRESS, a.action)}>
              {t("app.account.changePlan")}
            </Link>
          )}
          {view.manage === "main" ? (
            <Button className={cx(PRESS, a.action)} aria-disabled={opening || undefined} onClick={() => void manage()}>
              {t("app.account.manage")}
            </Button>
          ) : (
            view.manage && (
              <button
                type="button"
                className={cx(PRESS, a.action, a.quiet)}
                aria-disabled={opening || undefined}
                onClick={() => void manage()}
              >
                {t("app.account.manage")}
              </button>
            )
          )}
          {failed && (
            <p role="alert" className={a.failed}>
              {t("app.account.portalFailed")}
            </p>
          )}
          {view.hint && <p className={a.hint}>{view.hint}</p>}
        </div>
      )}
    </section>
  );
}

/** One string of two facts ("29,99 € im Monat · nächste Zahlung am …"): on
 *  phones the second starts a line of its own, and the dot goes. */
function Status({ text, warn }: { text: string; warn?: boolean }) {
  const [first, second] = text.split(" · ");
  return (
    <p className={a.status} data-warn={warn ? "" : undefined}>
      {first}
      {second && (
        <>
          <span className={a.dot}> · </span>
          <span className={a.second}>{second}</span>
        </>
      )}
    </p>
  );
}
