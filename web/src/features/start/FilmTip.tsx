"use client";
/**
 * The filming tip above New video's card, shown once per device
 * (./tipDue): film in 1080p at 30 fps, why, and where an iPhone sets it.
 * That such a video may also be longer is said only where it may (GET
 * /config: two length caps, lib/uploadLimits). The path is Apple's own
 * words; on a computer "iPhone:" stands before it, Android gets the tip
 * without it.
 */
import { ChevronRight, Smartphone } from "lucide-react";
import type { MouseEvent } from "react";
import { Button, PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useLang, useT } from "@/i18n";
import { fmtMinutes } from "@/lib/account";
import type { Limits } from "@/lib/config";
import { twoLengths } from "@/lib/uploadLimits";
import { tipPath } from "./tipDue";
import s from "./start.module.css";

const TITLE_ID = "film-tip-h";

export function FilmTip({ limits, onOk }: { limits: Limits; onOk: (e: MouseEvent<HTMLButtonElement>) => void }) {
  const t = useT();
  const lang = useLang();
  const two = twoLengths(limits);
  // (Only ever rendered in the browser: useTipDue.)
  const path = tipPath(navigator);
  const steps = t("app.start.tip.path").split("›");
  return (
    <section aria-labelledby={TITLE_ID} className={s.tip} data-testid="film-tip">
      <h2 id={TITLE_ID} className={s.tipTitle}>
        <Icon icon={Smartphone} size={20} />
        <span className="min-w-0">{t("app.start.tip.title")}</span>
      </h2>
      <p className={s.tipText}>
        {two
          ? t("app.start.tip.text", { light: fmtMinutes(two.light, lang), max: fmtMinutes(two.other, lang) })
          : t("app.start.tip.textShort")}
      </p>
      {path !== "none" && (
        // (role: Safari drops a list's meaning with its bullets.)
        <ol role="list" className={s.tipPath} data-testid="film-tip-path">
          {steps.map((step, i) => (
            <li key={step}>
              {i === 0 && path === "iphone" && <span className={s.tipFor}>{t("app.start.tip.iphone")} </span>}
              {step.trim()}
              {i < steps.length - 1 && <Icon icon={ChevronRight} size={14} />}
            </li>
          ))}
        </ol>
      )}
      <Button variant="tint" className={cx("min-h-11", PRESS, s.tipOk)} onClick={onOk} data-testid="film-tip-ok">
        {t("app.start.tip.ok")}
      </Button>
    </section>
  );
}
