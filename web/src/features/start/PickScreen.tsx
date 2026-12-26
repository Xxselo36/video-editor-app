"use client";
/**
 * "Neues Video" (mockup 1-video): one big card that is the chooser's
 * button (on desktop also a drop zone), and on it only what a pick
 * needs: example frames like the landing's (./ExampleFrames; on a phone
 * only as large as the card's room allows), "Video wählen" with one
 * quiet caption under it (the length limit, or both where a video in
 * 1080p at 30 fps may be longer; on desktop "oder hier ablegen" before
 * it), then what the pick has to say ("Video wird vorbereitet…" with the
 * iPhone hint, why iOS's video didn't come, why the video can't go up:
 * the pick-time check, which names the limit it hit; the minutes left),
 * and at the card's foot one small line: the terms that apply to an
 * upload (./TermsNotice) and the privacy notice ("Mit dem Hochladen
 * akzeptierst du die AGB. Datenschutz"). Formats and the size cap are not
 * listed: the chooser offers videos, and a file over a limit is refused
 * with that limit. An interrupted upload of this browser is offered above
 * the card; it goes on through "Untertitel wählen" like a new pick. Above
 * the card of a device that never picked a video here: the filming tip
 * (./FilmTip), out of the way while the card talks of a pick.
 */
import { ChevronRight, RotateCw, Upload } from "lucide-react";
import Link from "next/link";
import { useRef, useState, type MouseEvent } from "react";
import { PageTitle } from "@/components/PageTitle";
import { Button, buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { PHRASES } from "@/components/ui/phrases";
import { Sentences } from "@/components/ui/Sentences";
import { useResumableUploads } from "@/features/upload/useResumable";
import { useLang, useT } from "@/i18n";
import { fmtMinutes } from "@/lib/account";
import { AUTH_ENABLED } from "@/lib/auth";
import type { Limits } from "@/lib/config";
import { formatPct } from "@/lib/percent";
import { twoLengths } from "@/lib/uploadLimits";
import { discardResumable } from "@/lib/uploadResume";
import { ChooserTap } from "./ChooserTap";
import { ExampleFrames } from "./ExampleFrames";
import { FilmTip } from "./FilmTip";
import { useStartActions } from "./pendingStart";
import { PickMissedHint } from "./PickMissedHint";
import { TermsNotice } from "./TermsNotice";
import { endTip, useTipDue } from "./tipDue";
import { useMinutesHint } from "./useMinutesHint";
import { resumeWithAny } from "./videoPicker";
import s from "./start.module.css";

/** The card's button: focus comes back here after X. */
export const DROP_ID = "start-choose";
/** The caption's length limit (or two) and the terms sentence: they
 *  describe the card's button (a screen reader hears them before the
 *  pick). */
const LIMIT_ID = "start-limits";
const OTHER_LIMIT_ID = "start-limits-other";
const TERMS_ID = "start-terms";

/** The "·" between the parts of a line (not read out), drawn on a space:
 *  where the line wraps there, both go. */
function Dot() {
  return (
    <span aria-hidden className={s.dot}>
      {" "}
    </span>
  );
}

/** What the pick has to say (StartScreen owns the inputs and the checks). */
export type PickStatus = {
  ios: boolean;
  /** "Video wird vorbereitet…": the chooser closed and the file hasn't
   *  come, or checking it takes a moment. */
  preparing: boolean;
  /** … the first of the two: the device is at it. */
  onDevice: boolean;
  /** Preparing for a while already. */
  slow: boolean;
  /** The picked file lets wait: it is still in the cloud. Another video can
   *  be picked meanwhile. */
  slowRead: boolean;
  /** iOS: no word for a long while ("Immer noch nichts?"). */
  stalled: boolean;
  /** iOS gave up on the video. */
  missed: boolean;
  /** "Trotzdem wählen" gave something that isn't a video. */
  pickError: string | null;
  /** iOS: the original is over the upload cap. */
  tooBig: string | null;
  /** The pick-time check refused the video. */
  refusal: string | null;
};

export function PickScreen({ status, limits }: { status: PickStatus; limits: Limits }) {
  const t = useT();
  const lang = useLang();
  const { choose, chooseAny, drop } = useStartActions();
  const minutes = useMinutesHint();
  // The newest interrupted upload of this browser with bytes left to send
  // (one whose bytes are all stored isn't offered here: picked again, it
  // goes on with its choices all the same).
  const resume = useResumableUploads()?.find((r) => !r.completed) ?? null;
  const [discarding, setDiscarding] = useState(false);
  const [over, setOver] = useState(false);
  const dragDepth = useRef(0);
  const { ios, preparing } = status;

  const discard = async (fp: string) => {
    setDiscarding(true);
    try {
      await discardResumable(fp);
    } finally {
      setDiscarding(false);
    }
  };

  // "bis 30 Min.", or "1080p mit 30 fps: bis 60 Min. · sonst bis 30 Min."
  // (none without a length limit).
  const two = twoLengths(limits);
  const limit = two
    ? t("app.start.maxLengthLight", { minutes: fmtMinutes(two.light, lang) })
    : limits.max_seconds !== null
      ? t("app.start.maxLength", { minutes: fmtMinutes(limits.max_seconds / 60, lang) })
      : null;
  // iOS's large hint when its video didn't come, wasn't one, or is over
  // the cap: "Trotzdem wählen" opens the chooser without a format filter
  // (./videoPicker; the card's own lists the original formats first).
  const hint = ios && !preparing && Boolean(status.missed || status.pickError || status.tooBig);
  // The filming tip: not beside an upload to go on with (this device has
  // picked a video), nor while the card talks of a pick (a short phone has
  // no room for both).
  const tip = useTipDue() && !resume && !preparing && !hint && !status.refusal;
  const tipRead = (e: MouseEvent<HTMLButtonElement>) => {
    // Its button goes: a focus it had moves on to the card's.
    const focused = document.activeElement === e.currentTarget;
    endTip(true);
    if (focused) document.getElementById(DROP_ID)?.focus();
  };
  // One filled button per view: with the resume card's, the card's is tint.
  const pill = resume ? "tint" : "primary";
  // The terms, named before a file is picked or dropped, and the privacy
  // notice: one small line inside the card (on a phone the page under it
  // is behind the tab bar). The sentence ends before the privacy link, so
  // the link is never part of what it accepts. Its links take the tap;
  // the rest is the card's.
  const legal = (
    <TermsNotice id={TERMS_ID} className={s.terms}>
      {" "}
      <Link href="/privacy" className={s.privacy} data-testid="upload-privacy">
        {t("app.upload.privacy")}
      </Link>
    </TermsNotice>
  );

  return (
    <div className={cx("phase-fade", s.pick, tip && s.tipped)}>
      <PageTitle bar={t("app.start.title")}>{t("app.start.title")}</PageTitle>

      {tip && <FilmTip limits={limits} onOk={tipRead} />}

      {resume && (
        <div role="region" aria-labelledby="start-resume-text" data-testid="start-resume" className={s.resume}>
          <p id="start-resume-text" className={s.resumeText}>
            <Icon icon={RotateCw} />
            <span className="min-w-0">{t("app.start.resumeCard", { name: resume.name, pct: formatPct(resume.pct, lang) })}</span>
          </p>
          <div className={s.resumeActions}>
            <Button
              // Picked with "Pick anyway" (iOS converted it): that chooser
              // again, the other one hands over different bytes.
              onClick={resumeWithAny(ios, resume.source) ? () => chooseAny(false) : choose}
              data-testid="start-resume-choose"
              className="relative inline-flex min-h-11 items-center gap-2"
            >
              <Icon icon={Upload} />
              <span>
                {t("app.start.resumeChoose")}
                <ChooserTap />
              </span>
            </Button>
            <button
              type="button"
              onClick={() => void discard(resume.fp)}
              disabled={discarding}
              data-testid="start-resume-discard"
              className={s.resumeDiscard}
            >
              {t("app.start.resumeDiscard")}
            </button>
          </div>
        </div>
      )}

      <div
        className={s.drop}
        data-testid="upload-dropzone"
        data-over={over || undefined}
        // over the card: counted from enter and leave (each element entered
        // inside it is left again), not from leave's relatedTarget — Safari
        // gave none, so crossing onto a link inside the card read as leaving
        // it, and the example frames closed and opened again
        onDragEnter={(e) => {
          e.preventDefault();
          dragDepth.current += 1;
          setOver(true);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => {
          dragDepth.current = Math.max(0, dragDepth.current - 1);
          if (dragDepth.current === 0) setOver(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          dragDepth.current = 0;
          setOver(false);
          drop(e.dataTransfer.files);
        }}
      >
        <button
          type="button"
          id={DROP_ID}
          className={s.dropButton}
          aria-label={t("app.start.choose")}
          aria-describedby={cx(limit && LIMIT_ID, two && OTHER_LIMIT_ID, TERMS_ID)}
          onClick={choose}
        />
        <ChooserTap onTap={choose} />
        {/* The frames' room: on a phone what the card has left, so what
            the card says and the legal line stay above the tab bar. */}
        <div className={s.stills}>
          <ExampleFrames />
        </div>
        <div className={s.face} aria-hidden>
          <span className={cx(buttonClass(pill, "lg"), s.pill)} data-variant={pill}>
            {t("app.start.choose")}
          </span>
        </div>
        {/* The one quiet caption: its text is the card's (it describes
            the card's button). */}
        <div className={s.caption} data-testid="start-caption">
          <span className={s.or} aria-hidden>
            {t("app.start.drop")}
            {limit && <Dot />}
          </span>
          {limit && (
            <span aria-hidden className={two ? s.limits : undefined} data-testid="start-limits">
              <span id={LIMIT_ID} className={s.limit}>
                {limit}
              </span>
              {two && (
                <>
                  <Dot />
                  <span id={OTHER_LIMIT_ID} className={s.limit} data-testid="start-limits-other">
                    {t("app.start.maxLengthOther", { minutes: fmtMinutes(two.other, lang) })}
                  </span>
                </>
              )}
            </span>
          )}
        </div>
        {/* iOS's large hint is a panel of its own with a pick of its own
            ("Trotzdem wählen"): the legal line comes before it, so it is
            in view with that pick also where the hint reaches under a
            short phone's tab bar. */}
        {hint && legal}
        <div className={s.extras}>
          {minutes && (
            <Link href={minutes.href} data-testid="start-minutes" className={s.minutes}>
              {minutes.text}
              <Icon icon={ChevronRight} size={14} />
            </Link>
          )}
          {preparing ? (
            <>
              <div role="status">
                <p className={s.preparing} data-testid="start-preparing">
                  {t("app.start.preparing")}
                </p>
                {status.slowRead ? (
                  <p className={s.note} data-testid="start-slow-read">
                    <Sentences parts={[t("app.start.fileLoading"), t("app.start.fileLoadingOther")]} />
                  </p>
                ) : (
                  status.slow && (
                    <p className={s.note} data-testid="start-preparing-slow">
                      {t("app.start.preparingSlow")}
                    </p>
                  )
                )}
                {ios && status.onDevice && (
                  <p className={s.note} data-testid="start-ios-hint">
                    {t("app.start.iosHint")}
                  </p>
                )}
              </div>
              {ios && status.stalled && (
                // No word from iOS for a long while: maybe it gave up
                // without saying so. Softly: it may still deliver.
                <p className={s.note} data-testid="pick-stalled">
                  {t("app.start.stillNothing")}{" "}
                  <button type="button" onClick={() => chooseAny(true)} data-testid="pick-anyway" className={s.quiet}>
                    {t("app.start.pickAnyway")}
                    <ChooserTap />
                  </button>
                </p>
              )}
            </>
          ) : (
            hint && (
              <PickMissedHint
                variant="screen"
                className="w-full"
                onPickAnyway={() => chooseAny(true)}
                error={status.pickError}
                tooBig={status.tooBig}
              />
            )
          )}
          {status.refusal && (
            // (PHRASES: the minutes' refusal is two sentences long.)
            <p role="alert" data-testid="start-pick-error" className={cx(s.pickError, AUTH_ENABLED && PHRASES)}>
              {status.refusal}
            </p>
          )}
        </div>
        {/* Else at the card's foot. */}
        {!hint && legal}
      </div>
    </div>
  );
}
