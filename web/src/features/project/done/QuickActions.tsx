"use client";
/**
 * The list of quick actions on the screen after an export: Neues Video,
 * Weiter bearbeiten (POST /reopen, then the editor: PreviewScreen's
 * refineExport), one Herunterladen per file `downloads` lists (the main
 * one only where "Teilen" is the big button), the caption files. Rows of
 * 52 px or more; labels wrap, never truncate.
 *
 * Weiter bearbeiten says how many exports are left; with none, or after
 * the time to edit, it is greyed out and says why (exportsInfo
 * editAgain). It stays in the tab order (aria-disabled): the reason is
 * its own text, read with it, not a tooltip.
 */
import Link from "next/link";
import { ChevronRight, Download, Pencil, Plus } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import { useLang, useT } from "@/i18n";
import { useMediaReady } from "@/lib/api";
import type { JobStatus } from "@/features/jobs/types";
import { toMsTime } from "@/features/jobs/days";
import { downloadLabel, editAgain } from "../exportsInfo";
import { renderedQuality } from "../quality/quality";
import { CaptionFiles } from "./CaptionFiles";
import { downloadHref, type ExportFile } from "./useShareFile";
import s from "../preview.module.css";

export function QuickActions({
  job,
  now,
  downloads,
  opening,
  onEditAgain,
}: {
  job: JobStatus;
  /** Whether its time to edit is over. */
  now: number;
  /** The files with a row of their own. */
  downloads: ExportFile[];
  /** "Weiter bearbeiten" is reopening the project. */
  opening: boolean;
  onEditAgain: () => void;
}) {
  const t = useT();
  const lang = useLang();
  const mediaReady = useMediaReady();
  const again = editAgain(job, { editUntil: toMsTime(job.edit_until), now }, t, lang);
  const off = opening || !again.possible;
  return (
    <div className={s.list} data-testid="done-actions">
      <Link href="/app/new" className={s.row} data-testid="done-new-video">
        <Icon icon={Plus} size={18} className={s.rowIcon} />
        <span className={s.rowLabel}>{t("app.done.newVideo")}</span>
        <Icon icon={ChevronRight} size={16} className={s.rowEnd} />
      </Link>
      <button
        type="button"
        className={s.row}
        data-off={!again.possible || undefined}
        aria-disabled={off || undefined}
        onClick={off ? undefined : onEditAgain}
        data-testid="preview-refine"
      >
        <Icon icon={Pencil} size={18} className={s.rowIcon} />
        <span className={s.rowLabel}>
          {t(opening ? "app.header.opening" : "app.done.editAgain")}
          {again.note && <span className={s.rowNote}>{again.note}</span>}
        </span>
        {again.possible && <Icon icon={ChevronRight} size={16} className={s.rowEnd} />}
      </button>
      {downloads.map((d) => (
        <a
          key={d.format}
          className={s.row}
          href={mediaReady ? downloadHref(job, d.format) : undefined}
          download={job.download_names?.[d.format] ?? true}
          data-testid="done-download"
          data-format={d.format}
        >
          <Icon icon={Download} size={18} className={s.rowIcon} />
          <span className={s.rowLabel}>{t("app.done.download")}</span>
          <span className={s.rowMeta}>{downloadLabel(d.format, d.bytes, job.output_aspect ?? null, t, lang, renderedQuality(job))}</span>
        </a>
      ))}
      <CaptionFiles job={job} />
    </div>
  );
}
