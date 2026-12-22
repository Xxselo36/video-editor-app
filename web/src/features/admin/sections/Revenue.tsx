"use client";
/** Revenue: a placeholder until paid plans run and the server counts them
 *  (backend/admin_api.py revenue). No numbers until then. */
import { Euro } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import r from "@/features/settings/settings.module.css";
import s from "../admin.module.css";
import { Load, Section, useDashboard, useSnapshot, useStrings } from "../parts";
import { SkeletonRows } from "../Skeleton";
import { overviewOf } from "../store";

export function Revenue() {
  const { t } = useStrings();
  const { store } = useDashboard();
  const part = overviewOf(useSnapshot(store.overview));
  return (
    <Section id="revenue" title={t("revenue.title")} className={s.wide}>
      <Load part={part} retry={store.overview.load} skeleton={<SkeletonRows count={1} tile />}>
        {({ revenue }) => {
          const off = revenue?.reason !== "not_available_yet";
          return (
            <div className={s.later}>
              <span className={r.tile} aria-hidden="true">
                <Icon icon={Euro} />
              </span>
              <span className={r.label}>
                <span className={r.name}>{t(off ? "revenue.off" : "revenue.later")}</span>
                <span className={r.sub}>{t(off ? "revenue.off.body" : "revenue.later.body")}</span>
              </span>
            </div>
          );
        }}
      </Load>
    </Section>
  );
}
