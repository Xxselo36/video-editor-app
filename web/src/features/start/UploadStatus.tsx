"use client";
/**
 * The picked video's upload on "Untertitel wählen" (D2): "Wird
 * hochgeladen · 42 %", the file name, X (gives the video up: nothing was
 * started), and a thin bar in the uploading hue; under it when it will be
 * done ("Fertig hochgeladen in etwa 6 Min.", features/upload/uploadSpeed;
 * or that it waits for the connection, or resumes), and apart from that,
 * quieter, the minutes this video uses. The first of the two lines has its
 * room from the start, so nothing under the strip moves when it comes or
 * goes. Done: "Hochgeladen". X goes once POST /jobs is out, unless it
 * waits for the connection. Failed: "Upload gestoppt", why, "Nochmal
 * versuchen", or "Anderes Video wählen" when the server refused the video
 * itself (the screen's one primary action then: the go button rests).
 * On phones a strip that sticks to the top, opaque with a line once it
 * does; on desktop under the preview.
 */
import { RotateCw, Upload, X } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useLocalJobs } from "@/features/jobs/jobsStore";
import { useLiveUpload } from "@/features/upload/uploadState";
import { useUploadLeft } from "@/features/upload/useUploadLeft";
import { useLang, useT } from "@/i18n";
import { minutesOf } from "@/lib/access";
import { fmtMinutes, useMe } from "@/lib/account";
import { describeError, refusesVideo } from "@/lib/errors";
import { plural } from "@/lib/i18n/plural";
import { chargedSeconds, minimumCharge } from "@/lib/minutes";
import { formatPct } from "@/lib/percent";
import { useIsDesktop } from "@/lib/useIsDesktop";
import { useBarHeight } from "./barHeight";
import { useStartActions, useStartView } from "./pendingStart";
import s from "./start.module.css";

/** m:ss of `seconds`. */
function clock(seconds: number): string {
  const sec = Math.max(0, Math.round(seconds));
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}

// Stands for the percentage in the translated status, so it can be set
// in bold wherever the language puts it.
const SLOT = "\u0000";

/** The stopped upload's "Upload gestoppt" and reason (the resting go
 *  button is described by them) and its way on ("Nochmal versuchen", or
 *  "Anderes Video wählen"). */
export const STOPPED_ID = "start-upload-stopped";
export const REASON_ID = "start-upload-reason";
export const RETRY_ID = "start-retry";

/** Why the upload stopped (its record's code: the jobs store keeps it),
 *  and the way on. A refusal of the video itself (no sound track, too
 *  long, unreadable …) is the same answer for the same file every time:
 *  "Anderes Video wählen" gives this one up and opens the chooser.
 *  Anything else (the connection, a full server) may go later: "Nochmal
 *  versuchen". */
function Failure({ tempId }: { tempId: string }) {
  const t = useT();
  const { cancel, choose, retry } = useStartActions();
  const upload = useLocalJobs().find((j) => j.jobId === tempId)?.upload;
  const code = upload?.errorCode ?? null;
  const another = refusesVideo(code);
  return (
    <>
      {code && (
        <p id={REASON_ID} className={s.reason}>
          {describeError({ code, params: upload?.errorParams }, t, { v2: true })}
        </p>
      )}
      <Button
        id={RETRY_ID}
        size="sm"
        className={cx("inline-flex min-h-11 items-center gap-1.5", s.retry)}
        onClick={
          another
            ? () => {
                // (Within the tap: a browser opens the chooser only then.)
                cancel();
                choose();
              }
            : retry
        }
        data-testid={another ? "start-another" : "start-retry"}
      >
        <Icon icon={another ? Upload : RotateCw} />
        {t(another ? "app.errors.tryAnotherVideo" : "app.projects.retry")}
      </Button>
    </>
  );
}

export function UploadStatus() {
  const t = useT();
  const lang = useLang();
  const desktop = useIsDesktop();
  const { start, limits } = useStartView();
  const { cancel } = useStartActions();
  const live = useLiveUpload(start.tempId);
  const left = useUploadLeft(start.tempId);
  const { me } = useMe();
  const sentinel = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const [stuck, setStuck] = useState(false);
  useBarHeight(strip, "--start-strip-h");

  useEffect(() => {
    const mark = sentinel.current;
    const bar = strip.current;
    if (desktop || !mark || !bar) return;
    // Stuck once the spot it started from is above its sticky top.
    const top = parseFloat(getComputedStyle(bar).top) || 0;
    const io = new IntersectionObserver(
      ([e]) => setStuck(!e.isIntersecting && e.boundingClientRect.top < top + 1),
      { rootMargin: `${-(top + 1)}px 0px 0px 0px` },
    );
    io.observe(mark);
    return () => io.disconnect();
  }, [desktop]);

  const name = start.file.name;
  // (POST /jobs out: also once the job exists, on the way to Projects.)
  const done = Boolean(live?.uploaded || live?.starting || start.starting);
  const pct = done ? 100 : (live?.pct ?? 0);
  const state = live?.paused ? "paused" : done ? "uploaded" : live?.resuming ? "resuming" : "uploading";
  const shownPct = formatPct(pct, lang);
  const text = done ? t("app.processing.step.uploaded") : t("app.start.uploadingPct", { pct: shownPct });
  const [before, after = ""] = t("app.start.uploadingPct", { pct: SLOT }).split(SLOT);
  // X until POST /jobs is out, unless it waits for the connection.
  const canCancel = live ? !live.starting || Boolean(live.paused) : !start.starting;
  // An account with minutes: what this video takes of those left, as the
  // server will charge it, and why a short one takes more than its length.
  const duration = start.probe?.duration ?? null;
  const minutesLeft = minutesOf(me)?.left ?? null;
  const least = minimumCharge(limits);
  const x = (
    <button type="button" className={s.x} aria-label={t("app.start.cancelUpload")} data-testid="start-cancel" onClick={cancel}>
      <Icon icon={X} size={16} />
    </button>
  );
  const file = (
    <span className={s.file} title={name}>
      {name}
    </span>
  );

  return (
    <>
      {!desktop && <div ref={sentinel} aria-hidden className={s.sentinel} />}
      <div ref={strip} className={s.status} data-testid="start-upload" data-stuck={stuck || undefined}>
        {start.failed ? (
          <div role="alert" data-testid="start-upload-failed">
            <div className={s.statusRow}>
              <span id={STOPPED_ID} className={s.statusText} data-testid="start-upload-status" data-state="failed">
                {t("app.projects.badge.uploadFailed")}
              </span>
              <span className={s.statusEnd}>
                {file}
                {x}
              </span>
            </div>
            <Failure tempId={start.tempId} />
          </div>
        ) : (
          <>
            <div className={s.statusRow}>
              <span className={s.statusText} data-testid="start-upload-status" data-state={state}>
                {done ? (
                  text
                ) : (
                  <>
                    {before}
                    <span className={s.pct}>{shownPct}</span>
                    {after}
                  </>
                )}
              </span>
              <span className={s.statusEnd}>
                {file}
                {canCancel && x}
              </span>
            </div>
            <div
              className={s.track}
              role="progressbar"
              aria-label={t("app.start.uploading")}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(pct)}
              aria-valuetext={text}
            >
              <span className={s.fill} style={{ "--p": pct / 100 } as CSSProperties} />
            </div>
            <div className={s.lines}>
              <div className={s.when}>
                {live?.paused ? (
                  <p role="status" className={s.warn} data-testid="start-paused">
                    {t("app.upload.paused")}
                  </p>
                ) : left !== null && !done ? (
                  <p className={s.left} data-testid="start-left">
                    {left === 0
                      ? t("app.start.uploadLeftSoon")
                      : t(plural(lang, left, { one: "app.start.uploadLeftOne", other: "app.start.uploadLeftOther" }), {
                          n: fmtMinutes(left, lang),
                        })}
                  </p>
                ) : (
                  state === "resuming" && <p data-testid="start-resuming">{t("app.upload.resuming")}</p>
                )}
              </div>
              {duration !== null && minutesLeft !== null && (
                <p data-testid="start-uses">
                  {t("app.start.usesMinutes", {
                    used: clock(chargedSeconds(duration, limits)),
                    left: fmtMinutes(minutesLeft, lang),
                  })}
                  {duration < least && (
                    <>
                      {/* (Japanese puts no space between two sentences.) */}
                      {lang === "ja" ? "" : " "}
                      {t("app.start.countsAtLeast", { minutes: fmtMinutes(least / 60, lang) })}
                    </>
                  )}
                </p>
              )}
            </div>
          </>
        )}
      </div>
    </>
  );
}
