"use client";
/**
 * The one list of plans: on /pricing, and as the first step of a change
 * (/app/account/plan). Names, minutes and prices are the server's (GET
 * /billing/config). It only chooses: the button leads to the plan's order
 * page, which says everything that counts before anything is ordered; signed
 * out, by way of signing up.
 *
 * For places where plans are for sale (lib/account useForSale). When nothing
 * can be ordered for the moment (`sale`), the list stays and says so.
 */
import { useId, useState, type ReactNode } from "react";
import Link from "next/link";
import { CONTROL_TOUCH, EMPTY_TINT } from "@/components/EmptyState";
import { buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { GermanOnly } from "@/features/order/GermanOnly";
import { useSay } from "@/features/order/messages";
import { pickOf, planRows, rememberPick, type PlanRow } from "@/features/order/plans";
import { useLang, useT } from "@/i18n";
import {
  fmtMinutes,
  loadBillingConfig,
  useAuthState,
  useBillingConfig,
  useBillingLoadFailed,
  useMe,
  type BillingConfig,
  type PlanId,
} from "@/lib/account";
import { signUpHref } from "@/lib/auth";
import { fmtCount } from "@/lib/i18n/plural";
import { changeHref, orderHref } from "@/lib/paths";
import { contractDayShort, fmtCents } from "@/lib/selling/format";
import { Unbroken } from "./Unbroken";
import s from "./planPicker.module.css";

/** What a short and a long video is filmed, in minutes (videosKey says it). */
const SHORT = 3;
const LONG = 30;

/** `children`: what stands under the button; without any, what has to be
 *  said before an order begins (BeforeOrdering). */
export function PlanPicker({ children }: { children?: ReactNode }) {
  const config = useBillingConfig();
  const failed = useBillingLoadFailed();
  if (config) return <Picker config={config}>{children}</Picker>;
  return failed ? <Failed /> : <PlanPickerSkeleton />;
}

function Picker({ config, children }: { config: BillingConfig; children: ReactNode }) {
  const t = useT();
  const lang = useLang();
  const { say, lang: own } = useSay();
  const auth = useAuthState();
  const { me } = useMe();
  const group = useId();
  const [wanted, setWanted] = useState<PlanId | null>(null);

  const rows = planRows(config, me);
  const open = config.sale?.open === true;
  const pick = open ? pickOf(rows, wanted) : null;
  const hasPlan = rows.some((r) => r.state === "current");

  const choose = (plan: PlanId) => {
    setWanted(plan);
    rememberPick(plan);
  };

  // Signed out: an account first, and from there to the order page. (Not
  // known yet: the order page asks for it itself.)
  const next = (plan: PlanId) =>
    me?.contract
      ? changeHref(plan)
      : auth.loaded && !auth.signedIn
        ? signUpHref(`${window.location.origin}${orderHref(plan)}`)
        : orderHref(plan);

  const words = ({ plan, state }: PlanRow) => (
    <>
      <span className={s.name}>
        {plan.name}{" "}
        {state === "current" && <span className={s.tag}>{t("site.pricing.current")}</span>}
        {state === "booked" && (
          <span className={s.tag} lang={own}>
            {say("booked", { date: contractDayShort(me?.contract?.change?.starts_at, own) })}
          </span>
        )}
        {state === "unavailable" && <span className={s.tag}>{t("site.pricing.unavailable")}</span>}
        {state === "open" && open && plan.id === "pro" && !hasPlan && (
          <span className={s.tag}>{t("site.pricing.recommended")}</span>
        )}
      </span>{" "}
      {typeof plan.price === "number" && (
        <>
          <span className={s.price}>{fmtCents(plan.price, lang, plan.currency ?? undefined)}</span>{" "}
          <span className={s.per}>{t("site.pricing.perMonth")}</span>
        </>
      )}{" "}
      <span className={s.minutes}>{t("site.pricing.minutes", { minutes: fmtMinutes(plan.minutes, lang) })}</span>{" "}
      <span className={s.videos}>
        {t("site.pricing.videos", {
          short: fmtCount(Math.floor(plan.minutes / SHORT), lang),
          long: fmtCount(Math.floor(plan.minutes / LONG), lang),
        })}
      </span>
    </>
  );

  if (!open) {
    return (
      <div className={s.picker}>
        <ul className={cx(s.list, s.still)}>
          {rows.map((row) => (
            <li key={row.plan.id} className={s.plan}>
              {words(row)}
            </li>
          ))}
        </ul>
        <p className={s.key}>{t("site.pricing.videosKey")}</p>
        <p className={s.closed} lang={own}>
          {say("closed.text")}
        </p>
      </div>
    );
  }
  return (
    <div className={s.picker}>
      <fieldset className={s.list}>
        <legend className="sr-only">{t("app.account.plan")}</legend>
        {rows.map((row) => (
          <label key={row.plan.id} className={s.plan}>
            <input
              type="radio"
              name={group}
              value={row.plan.id}
              checked={row.plan.id === pick?.id}
              disabled={row.state !== "open"}
              onChange={() => choose(row.plan.id)}
              className={s.radio}
            />
            <span className={s.dot} aria-hidden="true" />
            {words(row)}
          </label>
        ))}
      </fieldset>
      <p className={s.key}>{t("site.pricing.videosKey")}</p>
      {pick && (
        <>
          <Link href={next(pick.id)} className={cx(buttonClass("primary", "lg"), CONTROL_TOUCH, s.go)}>
            {t("site.pricing.continue", { plan: pick.name })}
          </Link>
          <div className={s.under}>{children ?? <BeforeOrdering config={config} change={!!me?.contract} />}</div>
        </>
      )}
    </div>
  );
}

/** The law wants the ways to pay and who can order said where an order
 *  begins (§ 312j BGB), in the server's words. Whoever changes a plan has
 *  ordered before. */
function BeforeOrdering({ config, change }: { config: BillingConfig; change: boolean }) {
  const t = useT();
  return (
    <>
      <p>{t("site.pricing.note")}</p>
      <GermanOnly />
      {!change && config.notes && (
        <div lang="de">
          <p>
            <Unbroken>{config.notes.pay}</Unbroken>
          </p>
          <p>
            <Unbroken>{config.notes.countries}</Unbroken>
          </p>
        </div>
      )}
    </>
  );
}

function Failed() {
  const t = useT();
  return (
    <div role="alert" className={s.failed}>
      <p>{t("site.pricing.loadFailed")}</p>
      <button type="button" className={EMPTY_TINT} onClick={() => void loadBillingConfig()}>
        {t("app.errors.tryAgain")}
      </button>
    </div>
  );
}

/** The list's place while the plans, or whose they are, aren't known. */
export function PlanPickerSkeleton() {
  // (One line more under the button: GermanOnly.)
  const more = useLang() !== "de";
  return (
    <div className={s.picker} aria-hidden="true">
      <div className={s.list}>
        {[0, 1, 2].map((i) => (
          <div key={i} className={cx("skeleton", s.skPlan)} />
        ))}
      </div>
      <div className={cx("skeleton", s.skKey)} />
      <div className={cx("skeleton", s.skGo)} />
      <div className={cx("skeleton", s.skUnder)} data-more={more ? "" : undefined} />
    </div>
  );
}
