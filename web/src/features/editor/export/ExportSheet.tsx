"use client";
/**
 * The export sheet of the v2 editor (UX11; DF mock "Desktop-Export" /
 * "Handy-Export"): a modal on desktop, a bottom sheet on the phone.
 *
 *   confirm    what is exported ("9:16 · 0:28"), its quality (720p,
 *              1080p: up to the video's own) and how often this video can
 *              still be exported (ExportsNote, the Vorschau's own line;
 *              none where no limit holds). With accounts on the export
 *              waits for that answer: nobody uses the last one unasked.
 *              None left: the box that says so and the last version's
 *              download, no Export. The same once the time to edit is over
 *              (an editor left open past its last day): from the date
 *              alone, whatever is left. A word the captions can't show
 *              (`cantShow`): that and the way to it, no Export either (it
 *              could only fail). Footage without its text so far
 *              (`noText`): that it gets no captions
 *   saving /   progress with the stage; "You can leave" (the project
 *   rendering  page and its card show the rest)
 *   done       only its title ("Exportiert", the success check) for the
 *              moment the editor leaves to the Vorschau, whose
 *              "Exportiert" screen has the rest (useExportFlow hands
 *              over); × goes there too
 *   failed     the cause, Try again (not where that changes nothing); the
 *              edit is intact. The 2nd failure in a row says so ("We've
 *              been notified": the backend reports every render failure
 *              to Sentry). Refused because none is left (exported in
 *              another tab meanwhile): that, then the box above
 */
import { CircleCheck, Download, X } from "lucide-react";
import { useEffect, useId, useRef } from "react";
import { useBackdrop } from "@/components/ui/backdrop";
import { useLang, useT } from "@/i18n";
import { useMediaReady } from "@/lib/api";
import { AUTH_ENABLED } from "@/lib/auth";
import { fmtLength } from "@/lib/clock";
import { useNow } from "@/lib/useNow";
import { editingOver, toMsTime } from "@/features/jobs/days";
import { stageText } from "@/lib/errors";
import { sentences } from "@/lib/i18n/sentences";
import { formatPct } from "@/lib/percent";
import { workLine } from "@/features/jobs/workProgress";
import { downloadHref } from "@/features/project/done/useShareFile";
import { useExportProgress } from "@/features/project/exportProgress";
import { exportLine } from "@/features/project/exportsInfo";
import { ExportsNote } from "@/features/project/ExportsNote";
import { QualityPicker } from "@/features/project/quality/QualityPicker";
import { qualitiesOf } from "@/features/project/quality/quality";
import type { ExportFlow } from "./useExportFlow";
import s from "./exportSheet.module.css";

/** The day its time to edit ends may end while the sheet is open. */
const DAY_CHECK_MS = 60_000;

export function ExportSheet({
  flow,
  phone,
  aspect,
  seconds,
  offline,
  reexport,
  cantShow = null,
  onShowWord,
  noText = false,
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
  /** A word no caption font can draw, in words (captions-ui/missing). */
  cantShow?: string | null;
  /** The way to that word. */
  onShowWord?: () => void;
  /** Footage brought back plays without its text so far: no captions there. */
  noText?: boolean;
}) {
  const t = useT();
  const lang = useLang();
  const mediaReady = useMediaReady();
  const titleId = useId();
  const noteId = useId();
  const box = useRef<HTMLDivElement>(null);
  const lastVersion = useRef<HTMLAnchorElement>(null);
  const { phase, job } = flow;
  // While it renders: the percent and the time left (exportProgress.ts).
  const run = useExportProgress(phase === "rendering" ? job : null, flow.quality);
  const line = job ? exportLine(job, t, lang) : null;
  const now = useNow(DAY_CHECK_MS);
  // (An export that began in time and broke off may be tried again.)
  const over = editingOver({ editUntil: toMsTime(job?.edit_until) }, now) && (phase === "confirm" || (phase === "failed" && flow.final));
  const usedUp = over || (line?.kind === "none" && (phase === "confirm" || phase === "failed"));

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
  // Refused because none is left or its time is over: "Export now" went away with the focus,
  // on to what the box offers instead (read with the box's own words).
  const refused = usedUp && phase === "failed";
  useEffect(() => {
    if (!refused) return;
    const at = document.activeElement;
    if (at && at !== document.body && at !== box.current) return;
    lastVersion.current?.focus({ preventScroll: true });
  }, [refused]);

  // A click beside it closes it before the export and after a failed one.
  const backdrop = useBackdrop(phase !== "closed", phase === "confirm" || phase === "failed" ? flow.close : null);

  if (phase === "closed") return null;

  // With accounts on it may be the last one: the button waits for the answer.
  const waiting = AUTH_ENABLED && !flow.checked;
  const frame = aspect ?? job?.output_aspect ?? null;
  const summary = [frame && frame !== "original" ? frame : null, fmtLength(seconds)].filter(Boolean).join(" · ");

  const title =
    phase === "done"
      ? t("app.done.title")
      : phase === "confirm" || usedUp
        ? t("app.export.title")
        : phase === "failed"
          ? t("app.export.failedTitle")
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

  // To the word instead of an export that can't succeed.
  const showWord = cantShow && (
    <button
      type="button"
      className={s.primary}
      onClick={() => {
        flow.close();
        onShowWord?.();
      }}
      aria-describedby={noteId}
      data-testid="export-show-word"
    >
      {t("app.captions.showWord")}
    </button>
  );

  return (
    <div
      className={s.scrim}
      data-phone={phone}
      {...backdrop}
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

        {usedUp && (
          <>
            {over ? (
              <p id={noteId} className={s.line} data-testid="export-over">
                {t("app.errors.notEditable")}
              </p>
            ) : (
              line && <ExportsNote line={line} id={noteId} />
            )}
            <div className={s.actions}>
              <button type="button" className={s.ghost} onClick={flow.close} data-testid="export-cancel">
                {t("editor.close")}
              </button>
              {job?.has_output && (
                <a
                  ref={lastVersion}
                  className={s.primary}
                  href={mediaReady ? downloadHref(job, "primary") : undefined}
                  download={job.download_names?.primary ?? true}
                  aria-describedby={noteId}
                  data-testid="export-last-version"
                >
                  <Download size={16} strokeWidth={1.75} aria-hidden />
                  {t("app.export.lastVersion")}
                </a>
              )}
            </div>
          </>
        )}

        {phase === "confirm" && !usedUp && (
          <>
            <div className={s.summary}>
              <p className={s.line} style={{ fontVariantNumeric: "tabular-nums" }} data-testid="export-summary">
                {summary}
              </p>
              {!cantShow && (
                <QualityPicker offered={qualitiesOf(job)} value={flow.quality} onChange={flow.pickQuality} className={s.quality} />
              )}
              {cantShow ? (
                <p id={noteId} className={`${s.muted} ${s.warn}`} data-testid="export-missing">
                  {sentences(lang, cantShow, t("app.captions.cantShowWay"))}
                </p>
              ) : line ? (
                <ExportsNote line={line} id={noteId} />
              ) : waiting ? (
                <p className={s.muted} data-testid="export-checking">
                  {t("app.projects.badge.checking")}
                </p>
              ) : null}
              {noText && !cantShow && (
                <p className={`${s.muted} ${s.warn}`} data-testid="export-no-text">
                  {t("editor.exportNoText")}
                </p>
              )}
              {reexport && !cantShow && <p className={s.muted}>{t("app.export.previousStays")}</p>}
              {offline && <p className={`${s.muted} ${s.warn}`}>{t("editor.exportOffline")}</p>}
            </div>
            <div className={s.actions}>
              <button type="button" className={s.ghost} onClick={flow.close} data-testid="export-cancel">
                {t("app.export.cancel")}
              </button>
              {cantShow ? (
                showWord
              ) : (
                <button
                  type="button"
                  className={s.primary}
                  onClick={flow.confirm}
                  disabled={offline || waiting}
                  aria-describedby={line ? noteId : undefined}
                  data-testid="export-confirm"
                >
                  <Download size={16} strokeWidth={1.75} aria-hidden />
                  {t("app.export.exportNow")}
                </button>
              )}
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

        {phase === "failed" && !usedUp && (
          <>
            <p className={s.error} role="alert" data-testid="export-error">
              {/* the real reason first (a 429 / 503 says what to do) */}
              {flow.error ?? (flow.failures >= 2 ? t("app.export.failedAgain") : t("app.export.editsSafe"))}
            </p>
            {(flow.failures >= 2 || flow.error) && !flow.final && (
              <p className={s.muted} style={{ marginTop: 8 }}>
                {t("app.export.editsSafe")}
              </p>
            )}
            <div className={s.actions}>
              <button type="button" className={s.ghost} onClick={flow.close}>
                {t("editor.close")}
              </button>
              {!flow.final && (
                <button type="button" className={s.primary} onClick={flow.retry} disabled={offline} data-testid="export-retry">
                  {t("app.export.tryAgain")}
                </button>
              )}
              {flow.final && showWord}
            </div>
          </>
        )}

      </div>
    </div>
  );
}
