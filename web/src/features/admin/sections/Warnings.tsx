"use client";
/** Warnings: what is wrong and what to do about it (../warnings), and while
 *  the closed beta is rolled out, the switches it still waits for. */
import { CircleAlert, CircleCheck, TriangleAlert } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import r from "@/features/settings/settings.module.css";
import s from "../admin.module.css";
import { Load, Section, useDashboard, useSnapshot, useStrings } from "../parts";
import { SkeletonRows } from "../Skeleton";
import { overviewOf } from "../store";
import { shownWarnings, switchLine } from "../warnings";

export function Warnings() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const part = overviewOf(useSnapshot(store.overview));
  const open = part.data ? shownWarnings(part.data, lang) : [];
  return (
    <Section id="warnings" title={t("warnings.title")} meta={open.length ? t("warnings.open", { count: open.length }) : undefined}>
      <Load part={part} retry={store.overview.load} skeleton={<SkeletonRows count={1} tile />}>
        {(overview) => {
          const switches = switchLine(overview, lang);
          return (
            <>
              {switches && (
                <p className={s.switches} data-testid="admin-switches">
                  {switches}
                </p>
              )}
              <div className={r.card}>
                {open.length ? (
                  // role="list": Safari drops the semantics of a list without bullets.
                  <ul className={s.list} role="list">
                    {open.map((w) => (
                      <li key={w.id} className={s.warning} data-testid="admin-warning" data-code={w.id}>
                        <span className={r.tile} data-tone={w.level} aria-hidden="true">
                          <Icon icon={w.level === "danger" ? CircleAlert : TriangleAlert} />
                        </span>
                        <div className={s.warningText}>
                          <h3 className={s.warningTitle}>{w.title}</h3>
                          <p className={s.warningBody}>{w.body}</p>
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className={r.row} data-testid="admin-quiet">
                    <span className={r.tile} data-tone="done" aria-hidden="true">
                      <Icon icon={CircleCheck} />
                    </span>
                    <span className={r.label}>
                      <span className={r.name}>{t("warnings.none")}</span>
                      <span className={r.sub}>{t("warnings.noneBody")}</span>
                    </span>
                  </div>
                )}
              </div>
            </>
          );
        }}
      </Load>
    </Section>
  );
}
