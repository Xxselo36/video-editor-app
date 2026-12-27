"use client";
/**
 * Under the steps after an export: "Ändern" (POST /reopen, then the
 * editor: PreviewScreen's refineExport) and "Neues Video".
 *
 * Ändern says how many exports are left; with none, or after the time to
 * edit, it is muted and says why (exportsInfo editAgain). It stays in the
 * tab order (aria-disabled): the reason is its own text, read with it.
 */
import Link from "next/link";
import { Pencil, Plus } from "lucide-react";
import { PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useLang, useT } from "@/i18n";
import type { JobStatus } from "@/features/jobs/types";
import { toMsTime } from "@/features/jobs/days";
import { editAgain } from "../exportsInfo";
import s from "./steps.module.css";

export function NextTiles({
  job,
  now,
  opening,
  onEditAgain,
}: {
  job: JobStatus;
  /** Whether its time to edit is over. */
  now: number;
  /** "Ändern" is reopening the project. */
  opening: boolean;
  onEditAgain: () => void;
}) {
  const t = useT();
  const lang = useLang();
  const again = editAgain(job, { editUntil: toMsTime(job.edit_until), now }, t, lang);
  const off = opening || !again.possible;
  return (
    <div className={s.tiles} data-testid="done-actions">
      <button
        type="button"
        className={cx(s.tile, !off && PRESS)}
        data-off={!again.possible || undefined}
        aria-disabled={off || undefined}
        onClick={off ? undefined : onEditAgain}
        data-testid="preview-refine"
      >
        <span className={s.tileIcon}>
          <Icon icon={Pencil} size={18} />
        </span>
        <span className={s.tileText}>
          <span className={s.tileName}>{t(opening ? "app.header.opening" : "app.done.change")}</span>
          {again.note && <span className={s.tileNote}>{again.note}</span>}
        </span>
      </button>
      <Link href="/app/new" className={cx(s.tile, PRESS)} data-testid="done-new-video">
        <span className={s.tileIcon}>
          <Icon icon={Plus} size={18} />
        </span>
        <span className={s.tileText}>
          <span className={s.tileName}>{t("app.done.newVideo")}</span>
          <span className={s.tileNote}>{t("app.nav.upload")}</span>
        </span>
      </Link>
    </div>
  );
}
