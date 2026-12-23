/**
 * The dashboard while it loads: every section in its own shape, at its
 * place. Also what the page shows until /me says who is there (./AdminPage),
 * so it carries no words of the dashboard's own.
 */
import type { CSSProperties } from "react";
import { cx } from "@/components/ui/cx";
import r from "@/features/settings/settings.module.css";
import s from "./admin.module.css";
import f from "./contracts.module.css";

const bone = (width: CSSProperties["width"], height: number) => <span className="skeleton" style={{ display: "block", width, height }} />;

/** Rows of two lines; `tile`: with the square some lists have before them. */
export function SkeletonRows({ count, tile = false }: { count: number; tile?: boolean }) {
  return (
    <div className={cx(r.card, s.bones)} aria-hidden="true" data-testid="admin-skeleton">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className={s.skeletonRow}>
          {tile && <span className={cx("skeleton", s.skeletonTile)} />}
          <span className={s.skeletonLines}>
            {bone(`${62 - ((i * 13) % 24)}%`, 12)}
            {bone(`${88 - ((i * 17) % 30)}%`, 12)}
          </span>
        </div>
      ))}
    </div>
  );
}

/** The sale while it runs, as mostly. */
export function SkeletonSale() {
  return (
    <div className={cx(r.card, s.bones)} aria-hidden="true" data-testid="admin-skeleton">
      <div className={cx(s.skeletonRow, f.saleBones)}>
        <span className={cx("skeleton", s.skeletonTile)} />
        <span className={s.skeletonLines}>
          {bone("35%", 14)}
          {bone("70%", 12)}
        </span>
      </div>
    </div>
  );
}

/** The contracts when nothing waits, as mostly. */
export function SkeletonContracts() {
  return (
    <div className={cx(r.card, s.bones)} aria-hidden="true" data-testid="admin-skeleton">
      <div className={cx(s.skeletonRow, f.caseBones)}>
        <span className={cx("skeleton", s.skeletonTile)} />
        <span className={s.skeletonLines}>
          {bone("35%", 14)}
          {bone("90%", 12)}
          {bone("60%", 12)}
        </span>
      </div>
      <div className={s.skeletonRow} style={{ minHeight: 49 }}>
        {bone("46%", 14)}
      </div>
      <div className={s.skeletonRow} style={{ minHeight: 48 }}>
        {bone("40%", 14)}
      </div>
    </div>
  );
}

export function SkeletonCosts() {
  return (
    <div className={cx(r.card, s.bones)} aria-hidden="true" data-testid="admin-skeleton">
      <div className={s.figures}>
        {[0, 1, 2].map((i) => (
          <div key={i} className={s.figure}>
            {bone("50%", 14)}
            {bone("80%", 24)}
          </div>
        ))}
      </div>
      <div className={s.chart}>{bone("100%", 176)}</div>
    </div>
  );
}

const heading = (width: number) => <div className={s.sectionHead}>{bone(width, 22)}</div>;

/** The top of the page, before the dashboard's own code is there. */
export function SkeletonPage() {
  return (
    <>
      <div className={s.skeletonStrip} aria-hidden="true">
        {[124, 108, 82, 90].map((width) => (
          <span key={width} className={cx("skeleton", s.skeletonJump)} style={{ width }} />
        ))}
      </div>
      <div className={s.grid} data-testid="admin-loading">
        <div className={s.left}>
          <div className={s.section}>
            {heading(104)}
            <SkeletonRows count={1} tile />
          </div>
          <div className={s.section}>
            {heading(88)}
            <div className={cx(r.card, s.add, s.bones)} aria-hidden="true">
              {bone("45%", 16)}
              <div style={{ marginBlock: 9 }}>{bone("100%", 44)}</div>
              {bone("80%", 32)}
            </div>
            <SkeletonRows count={4} />
          </div>
        </div>
        <div className={s.section}>
          {heading(64)}
          <SkeletonCosts />
        </div>
      </div>
    </>
  );
}
