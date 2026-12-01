// The Vorschau's shape while it (or its job) loads (ProjectPage), and
// while the Vorschau tab finds the project it opens (PreviewRoute).
import type { ReactNode } from "react";
import s from "./preview.module.css";

/** The two buttons' shapes. */
export function ButtonSkeletons() {
  return (
    <>
      <div className={s.buttonSkeleton} />
      <div className={s.buttonSkeleton} />
    </>
  );
}

/** The Vorschau's shape while it (or its job) loads: frame, title, buttons.
 *  `children` take the buttons' place (ProjectPage: what it says while the
 *  server can't be reached); they speak for themselves, so the shape isn't
 *  marked busy then (a live region in a busy subtree may go unheard). */
export function PreviewSkeleton({ testId = "project-loading", children }: { testId?: string; children?: ReactNode }) {
  return (
    <div className={s.root} data-testid={testId} aria-busy={children ? undefined : "true"}>
      <div className={s.watch} data-shape="tall">
        <div className={s.media}>
          <div className={s.frameSkeleton} />
        </div>
        <div className={s.info}>
          <div className={s.titleSkeleton} />
          <div className={s.acts}>{children ?? <ButtonSkeletons />}</div>
        </div>
      </div>
    </div>
  );
}
