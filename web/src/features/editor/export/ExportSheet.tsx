"use client";
/**
 * The export sheet of the v2 editor (UX11; DF mock "Desktop-Export" /
 * "Handy-Export"): a modal on desktop, a bottom sheet on the phone.
 *
 *   confirm    what is exported ("9:16 · 0:28"), its quality (720p,
 *              1080p, 4K: up to the video's own) and what it costs —
 *              exportsInfo.costLine: "Free", the free exports left, or
 *              the minutes it records; "ready instantly" when nothing
 *              changed since the analysis (speculative render)
 *   saving /   progress with the stage; "You can leave" (the project
 *   rendering  page and its card show the rest)
 *   done       only its title ("Exportiert", the success check) for the
 *              moment the editor leaves to the Vorschau, whose
 *              "Exportiert" screen has the rest (useExportFlow hands
 *              over); × goes there too
 *   failed     the cause, Try again; the edit is intact. The 2nd failure
 *              in a row says so ("We've been notified": the backend
 *              reports every render failure to Sentry)
 */
import { CircleCheck, CircleHelp, Download, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useLang, useT } from "@/i18n";
import { useMe } from "@/lib/account";
import { stageText } from "@/lib/errors";
import { formatPct } from "@/lib/percent";
import { workLine } from "@/features/jobs/workProgress";
import { useExportProgress } from "@/features/project/exportProgress";
import { clock, costHelp, costLine } from "@/features/project/exportsInfo";
import { QualityPicker } from "@/features/project/quality/QualityPicker";
import { qualitiesOf } from "@/features/project/quality/quality";
import type { ExportFlow } from "./useExportFlow";
import s from "./exportSheet.module.css";

export function ExportSheet({
  flow,
  phone,
  aspect,
  seconds,
  offline,
  reexport,
}: {
  flow: ExportFlow;
  phone: boolean;
  /** The output frame ("9:16"); default: the job's (output_aspect). */
  aspect?: string | null;
  /** The cut's length on screen. */
  seconds: number;
  offline: boolean;
  /** The project was exported before (its export stays until this one). */
  reexport: boolean;
}) {
  const t = useT();
  const lang = useLang();
  const me = useMe().me;
  const titleId = useId();
  const box = useRef<HTMLDivElement>(null);
  const [help, setHelp] = useState(false);
  const { phase, job } = flow;
  // While it renders: the percent and the time left (exportProgress.ts).
  const run = useExportProgress(phase === "rendering" ? job : null, flow.quality);

  const closeRef = useRef(flow.close);
  useEffect(() => {
    closeRef.current = flow.close;
  });
  useEffect(() => {
    if (phase === "closed") return;
    const prev = document.activeElement as HTMLElement | null;
    box.current?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeRef.current();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      prev?.focus?.({ preventScroll: true });
    };
    // once per opening, not per phase
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase === "closed"]);

  if (phase === "closed") return null;

  const remaining =
    me?.minutes != null ? (me.minutes.remaining_seconds ?? Math.round(me.minutes.remaining * 60)) : null;
  const cost = job ? costLine(job, t, lang, remaining) : null;
  const helpText = job ? costHelp(job, t) : null;
  const frame = aspect ?? job?.output_aspect ?? null;
  const summary = [frame && frame !== "original" ? frame : null, clock(seconds)].filter(Boolean).join(" · ");

  const title =
    phase === "done"
      ? t("app.done.title")
      : phase === "failed"
        ? t("app.export.failedTitle")
        : phase === "confirm"
          ? t("app.export.title")
          : t("app.export.exportingTitle");
  const canClose = phase !== "saving";
  const progress = phase === "rendering" ? run.pct : null;
  const leftLine =
    phase !== "rendering" || job?.status !== "processing"
      ? null
      : run.queued
        ? job.queue_position
          ? t("app.export.queued", { n: job.queue_position })
          : null
        : run.left
          ? workLine(run.left, t, lang)
          : null;
  const stage =
    phase === "saving"
      ? t("app.export.saving")
      : (job?.status === "processing" && stageText(job.stage, job.stage_params, t)) || t("app.export.starting");

  return (
    <div
      className={s.scrim}
      data-phone={phone}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && (phase === "confirm" || phase === "failed")) flow.close();
      }}
    >
      <div
        ref={box}
        className={s.dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        data-testid="export-sheet"
        data-phase={phase}
      >
        {phone && <span className={s.handle} aria-hidden />}
        <div className={s.head}>
          <h2 id={titleId} className={s.title}>
            {phase === "done" && <CircleCheck className={s.check} size={18} strokeWidth={2} aria-hidden />}
            {title}
          </h2>
          {canClose && (
            <button
              type="button"
              className={s.icon}
              aria-label={phase === "rendering" ? t("app.export.leave") : t("editor.close")}
              title={phase === "rendering" ? t("app.export.leave") : t("editor.close")}
              onClick={flow.close}
              data-testid="export-close"
            >
              <X size={18} strokeWidth={1.75} aria-hidden />
            </button>
          )}
        </div>

        {phase === "confirm" && (
          <>
            <div className={s.summary}>
              <p className={s.line} style={{ fontVariantNumeric: "tabular-nums" }} data-testid="export-summary">
                {summary}
              </p>
              <QualityPicker offered={qualitiesOf(job)} value={flow.quality} onChange={flow.pickQuality} className={s.quality} />
              <div className={s.cost} data-testid="export-cost">
                <span>{cost ? cost.text : t("app.export.costLoading")}</span>
                {helpText && (
                  <button
                    type="button"
                    className={s.icon}
                    style={{ width: 22, height: 22, marginTop: -2 }}
                    aria-label={t("app.export.costHelpLabel")}
                    title={t("app.export.costHelpLabel")}
                    aria-expanded={help}
                    onClick={() => setHelp((v) => !v)}
                  >
                    <CircleHelp size={14} strokeWidth={1.75} aria-hidden />
                  </button>
                )}
              </div>
              {cost?.note && (
                <p className={`${s.muted} ${cost.note === t("app.export.costOverQuota") ? s.warn : ""}`} data-testid="export-cost-note">
                  {cost.note}
                </p>
              )}
              {help && helpText && <p className={s.help}>{helpText}</p>}
              {reexport && <p className={s.muted}>{t("app.export.previousStays")}</p>}
              {offline && <p className={`${s.muted} ${s.warn}`}>{t("editor.exportOffline")}</p>}
            </div>
            <div className={s.actions}>
              <button type="button" className={s.ghost} onClick={flow.close} data-testid="export-cancel">
                {t("app.export.cancel")}
              </button>
              <button
                type="button"
                className={s.primary}
                onClick={flow.confirm}
                disabled={offline}
                data-testid="export-confirm"
              >
                <Download size={16} strokeWidth={1.75} aria-hidden />
                {t("app.export.exportNow")}
              </button>
            </div>
          </>
        )}

        {(phase === "saving" || phase === "rendering") && (
          <div>
            {/* (the stage is said when it changes; the percent and the
                time left are read where they are, not every second) */}
            <p className={`${s.line} ${s.stageLine}`} data-testid="export-stage">
              <span aria-live="polite">{stage}</span>
              {progress !== null && (
                <span className={s.pct} data-testid="export-pct">
                  {formatPct(progress, lang)}
                </span>
              )}
            </p>
            <div className={s.bar} role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress ?? undefined} aria-label={stage}>
              <div
                className={s.barFill}
                data-indeterminate={progress === null}
                style={progress !== null ? { width: `${progress}%` } : undefined}
              />
            </div>
            {leftLine && (
              <p className={s.left} data-testid="export-eta" data-kind={run.queued ? "queued" : (run.left?.kind ?? "none")}>
                {leftLine}
              </p>
            )}
            <p className={s.muted}>{t("app.export.canLeave")}</p>
          </div>
        )}

        {phase === "failed" && (
          <>
            <p className={s.error} role="alert" data-testid="export-error">
              {/* the real reason first (a 429 / 503 says what to do) */}
              {flow.error ?? (flow.failures >= 2 ? t("app.export.failedAgain") : t("app.export.editsSafe"))}
            </p>
            {(flow.failures >= 2 || flow.error) && (
              <p className={s.muted} style={{ marginTop: 8 }}>
                {t("app.export.editsSafe")}
              </p>
            )}
            <div className={s.actions}>
              <button type="button" className={s.ghost} onClick={flow.close}>
                {t("editor.close")}
              </button>
              <button type="button" className={s.primary} onClick={flow.retry} disabled={offline} data-testid="export-retry">
                {t("app.export.tryAgain")}
              </button>
            </div>
          </>
        )}

      </div>
    </div>
  );
}
