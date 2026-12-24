"use client";
/**
 * The export's captions as files (UX11, F8): SRT and VTT, in output
 * time. A row of the quick actions on the screen after an export
 * (done/QuickActions).
 */
import { Captions } from "lucide-react";
import { PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { track } from "@/lib/analytics";
import { fileUrl } from "@/lib/api";
import type { JobStatus } from "@/features/jobs/types";
import s from "../preview.module.css";

export function CaptionFiles({ job }: { job: Pick<JobStatus, "id" | "has_captions_file" | "download_token"> }) {
  const t = useT();
  if (!job.has_captions_file) return null;
  return (
    <div className={cx(s.row, s.rowStatic)} data-testid="done-captions">
      <Icon icon={Captions} size={18} className={s.rowIcon} />
      <span className={s.rowLabel}>{t("app.done.captionFiles")}</span>
      <span className={s.chips}>
        {(["srt", "vtt"] as const).map((kind) => (
          <a
            key={kind}
            href={fileUrl(job.id, `captions.${kind}`, job.download_token)}
            download
            onClick={() => track("srt_downloaded", { kind })}
            className={cx(s.chip, PRESS)}
            data-testid={`done-${kind}`}
          >
            {/* "SRT", not "srt": a screen reader spells the format out. */}
            {kind.toUpperCase()}
          </a>
        ))}
      </span>
    </div>
  );
}
