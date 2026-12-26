"use client";
/**
 * The Vorschau's video before the export (PR2, plan D13; mockup
 * docs/mockups/start/4-vorschau), in its player (ExportedVideo.tsx), with
 * the export's captions drawn over it by the editor's caption layer,
 * read-only: what Fertigstellen renders.
 *
 * - The server's cut of the stored timeline (GET /preview-video?v=, no
 *   captions): one file with the cuts in it.
 * - With direct playback switched on (proxyPlays.ts playsProxy: the server
 *   says `has_proxy`): the proxy (GET /proxy-video: the whole video, small),
 *   played along the stored timeline by the editor's own player (lib/
 *   editPlayback): cuts, order, speed, volume, fades. Nothing is built for
 *   it, so a change made in the editor is there at once, and one stored
 *   meanwhile (another device) comes in as it plays. The server's cut still
 *   for a proxy that failed here, or clips with volumes an iPhone can't
 *   give them (soundsRight; `onProxyFailed`: useJobPoll then asks for it).
 * - A file that doesn't load is tried again by itself (lib/videoRetry);
 *   meanwhile the frame is busy and says so.
 * - Captions (player.ts previewCaptions): the doc as the editor shows it
 *   (docFetch withRenderStyle), its words mapped through the stored
 *   clips (edit_segments) as in the editor's preview mode. A project on
 *   the v1 engine, or without a doc, says under the frame that its
 *   captions come with the export; one in a language without captions
 *   says that (captions-ui/noCaptions). A film that was copied only in
 *   part says so before either.
 * - Each segment of the server's preview plays at its clip's speed, as in
 *   the editor (the file has the clips' volume and fades, not their speed).
 * - Only a preview that shows the stored timeline plays (jobPoll
 *   previewOutdated), in review and while Fertigstellen runs: while the
 *   server builds it (in review the page's poll asks for it) the frame
 *   is busy and plays nothing of the old cut; the new file comes in once
 *   it is there. A change waits while the video plays: a newer file (or
 *   none) comes in at the next pause or at the end; the file on screen
 *   and the segments its time maps through change together. The length
 *   and the captions follow the stored timeline at once. The build
 *   failed twice (`failed`, useJobPoll), or failed while Fertigstellen
 *   runs (no build then): a note.
 * - The doc is read again once the editor's last saves settled
 *   (`settled`, useJobPoll) and when the stored timeline changes.
 *
 * It comes in the Vorschau's chunk (PreviewScreen, loaded with
 * next/dynamic): the caption layer, the doc store and the caption engine
 * stay out of the route's first load.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLang, useT } from "@/i18n";
import { mediaUrl, useMediaUrl } from "@/lib/api";
import { buildPlan, EditPlayer, serverAnswers, soundsRight } from "@/lib/editPlayback";
import { audioWarningText } from "@/lib/errors";
import { useIsDesktop } from "@/lib/useIsDesktop";
import { retryVideo, type VideoRetry } from "@/lib/videoRetry";
import CaptionLayer from "@/features/captions-ui/CaptionLayer";
import { useCaptionsV2 } from "@/features/captions-ui/flag";
import { videoToSource } from "@/features/captions-ui/interim";
import type { MissingWord } from "@/features/captions-ui/missing";
import { noCaptionsText } from "@/features/captions-ui/noCaptions";
import { previewSpeedAt, previewTimeOf, proxyGrid } from "@/features/editor/session/previewSync";
import { playsProxy } from "@/features/editor/session/proxyPlays";
import { fetchDoc, withRenderStyle, type Fetched } from "@/features/editor/state/docFetch";
import { createDocStore } from "@/features/editor/state/store";
import { removedOf } from "@/features/editor/v2/useCuts";
import type { JobStatus, SavedSeg } from "@/features/jobs/types";
import { Player } from "./ExportedVideo";
import { previewOutdated } from "./jobPoll";
import { editSegsOf, isWide, previewCaptions, usePlayback } from "./player";
import s from "./player.module.css";

/** Read-only: no undo steps. */
const NO_EDIT = () => false;
const NO_SEGS: [number, number][] = [];

/** EditPlayer's gain ramp around a jump (ms), as in the editor. */
const SEEK_RAMP_MS = 15;
/** The proxy failed this often in a row: it can't be played here. */
const PROXY_TRIES = 2;
/** The server's preview failed this often in a row: the note says so (the tries go on). */
const PREVIEW_TRIES = 4;

type Shown = { v: number; segs: [number, number][] };

export default function PreviewVideo({
  job,
  settled,
  failed,
  proxyFailed,
  onProxyFailed,
  onMissing,
}: {
  job: JobStatus;
  /** useJobPoll's: grows once the editor's last saves settled. */
  settled: number;
  /** useJobPoll's: the preview of the stored timeline couldn't be built. */
  failed: boolean;
  /** useJobPoll's: the proxy can't be played here, and who hears that. Stable. */
  proxyFailed: boolean;
  onProxyFailed: () => void;
  /** The caption layer's: words no caption font can draw. Stable. */
  onMissing: (words: readonly MissingWord[]) => void;
}) {
  const t = useT();
  const lang = useLang();
  const videoRef = useRef<HTMLVideoElement>(null);
  const wantsProxy = !proxyFailed && playsProxy(job) && !!job.edit_segments?.length;
  const playback = usePlayback(videoRef, wantsProxy);
  const optIn = useCaptionsV2();
  const phone = !useIsDesktop();

  // The proxy, or the server's preview: decided anew only while it stands
  // (a server may say it has a proxy after an update).
  const [onProxy, setOnProxy] = useState(wantsProxy);
  if (onProxy !== wantsProxy && (proxyFailed || !playback.playing)) setOnProxy(wantsProxy);
  const proxySrc = useMediaUrl(job.id, "proxy-video");

  // The preview on screen and the segments its time maps through (null:
  // none shows the stored timeline yet); a change waits while it plays.
  const behind = previewOutdated(job);
  // No preview of it to come: given up in review (useJobPoll), or failed
  // while Fertigstellen runs (only a job in review can build one).
  const gaveUp = failed || (job.status !== "awaiting_review" && job.preview_status === "failed");
  const version = job.preview_version ?? 0;
  const current = (): Shown | null => (behind ? null : { v: version, segs: job.preview_segments ?? NO_SEGS });
  const [shown, setShown] = useState(current);
  if ((shown?.v ?? null) !== (behind ? null : version) && !playback.playing) setShown(current());
  const previewSrc = useMediaUrl(job.id, "preview-video", { v: shown?.v ?? version });
  const poster = useMediaUrl(job.id, "poster");

  // The doc as stored: read again once the editor's last saves settled
  // and when the stored timeline changes; a failed read keeps the one
  // shown.
  const editRev = job.edit_rev ?? 0;
  const [doc, setDoc] = useState<Fetched | "none" | null>(null);
  useEffect(() => {
    let live = true;
    fetchDoc(job.id).then(
      (res) => {
        if (live) setDoc((cur) => res ?? (cur && cur !== "none" ? cur : "none"));
      },
      () => {
        if (live) setDoc((cur) => cur ?? "none");
      },
    );
    return () => {
      live = false;
    };
  }, [job.id, settled, editRev]);
  const captions = previewCaptions(doc, optIn, !!job.captions_off);
  // None, and it isn't for want of a style picked: the language has none.
  const noneFor = captions === null && doc && doc !== "none" ? noCaptionsText(doc.doc.language, t, lang) : null;
  // Copied only in part: said here, where its short length is seen first.
  const cutOff = job.audio_warning_codes?.includes("video_incomplete");
  // The doc with the style an export draws now, for the caption layer.
  const store = useMemo(
    () =>
      captions === "live" && doc && doc !== "none" ? createDocStore(withRenderStyle(doc.doc, doc.renderStyle)) : null,
    [captions, doc],
  );

  // The poll brings a new job every 2 s while it runs: new clips only
  // when they change (the layer pages the captions again on new clips).
  const segsJson = JSON.stringify(job.edit_segments ?? []);
  const editSegs = useMemo(() => editSegsOf(JSON.parse(segsJson) as SavedSeg[]), [segsJson]);
  const duration = job.duration ?? 0;
  const removed = useMemo(() => removedOf(editSegs, duration), [editSegs, duration]);
  useEffect(() => {
    if (wantsProxy && !soundsRight(editSegs)) onProxyFailed();
  }, [wantsProxy, editSegs, onProxyFailed]);
  const segs = shown?.segs ?? NO_SEGS;
  const toSource = useCallback(
    (time: number) => videoToSource(time, onProxy ? "proxy" : "preview", segs, duration),
    [onProxy, segs, duration],
  );

  // The proxy along the stored timeline: the editor's player.
  const playerRef = useRef<EditPlayer | null>(null);
  const fadeRef = useRef<HTMLDivElement>(null);
  const segRef = useRef<string | null>(null);
  const playingSeg = useCallback(() => segRef.current, []);
  const progress = useCallback(() => playerRef.current?.progress() ?? 0, []);
  const { fps, proxy_fps } = job;
  const grid = useMemo(() => proxyGrid({ fps, proxy_fps }), [fps, proxy_fps]);
  const plan = useMemo(() => buildPlan(editSegs, duration), [editSegs, duration]);
  const planned = useRef(plan);
  useEffect(() => {
    const v = videoRef.current;
    // (only once the element has its src: loading one resets it)
    if (!v || !onProxy || !proxySrc) return;
    const player = new EditPlayer(v, {
      onSegment: (id) => {
        segRef.current = id;
      },
      fadeEl: fadeRef.current,
      seekRampMs: SEEK_RAMP_MS,
      ...grid,
    });
    player.setPlan(planned.current);
    playerRef.current = player;
    return () => {
      player.destroy();
      playerRef.current = null;
      segRef.current = null;
    };
  }, [onProxy, proxySrc, grid]);
  useEffect(() => {
    if (planned.current === plan) return;
    planned.current = plan;
    const player = playerRef.current;
    const v = videoRef.current;
    if (!player || !v) return;
    player.setPlan(plan);
    // Not played yet: still at the start of the edit, the new one's.
    if (v.paused && !v.played.length && plan.length) player.seek(plan[0].start, plan[0].id);
  }, [plan]);

  // A file that didn't load or broke off: tried again by itself, back
  // where it was (source time; the file may be another one by then).
  const [lost, setLost] = useState<"trying" | "failed" | null>(null);
  const retryRef = useRef<VideoRetry | null>(null);
  const now = useRef({ onProxy, shown, toSource });
  useEffect(() => {
    now.current = { onProxy, shown, toSource };
  });
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    let at: number | null = null;
    const retry = retryVideo(v, {
      url: () => {
        const { onProxy, shown } = now.current;
        if (onProxy) return mediaUrl(job.id, "proxy-video");
        return shown ? mediaUrl(job.id, "preview-video", { v: shown.v }) : null;
      },
      answers: async () => !now.current.onProxy || serverAnswers(mediaUrl(job.id, "proxy-video")),
      failed: (n, time) => {
        const { onProxy, toSource } = now.current;
        at ??= toSource(time);
        setLost(!onProxy && n >= PREVIEW_TRIES ? "failed" : "trying");
        if (!onProxy || n < PROXY_TRIES) return;
        onProxyFailed();
        return false;
      },
      back: () => {
        setLost(null);
        const { onProxy, shown } = now.current;
        const source = at ?? 0;
        at = null;
        if (onProxy) playerRef.current?.seek(source, segRef.current);
        else v.currentTime = previewTimeOf(source, shown?.segs ?? NO_SEGS) ?? 0;
      },
    });
    retryRef.current = retry;
    return () => {
      retry.stop();
      retryRef.current = null;
    };
  }, [job.id, onProxyFailed]);
  const playNow = useCallback(() => retryRef.current?.now(true), []);

  // Each segment of the server's preview at its clip's speed
  // (useEditSession's preview mode, preview-5).
  useEffect(() => {
    const v = videoRef.current;
    if (!v || onProxy) return;
    const apply = () => {
      const want = Math.min(16, Math.max(0.0625, previewSpeedAt(segs, editSegs, v.currentTime)));
      if (Math.abs(v.playbackRate - want) > 1e-3) v.playbackRate = want;
    };
    apply();
    if (!editSegs.some((x) => (x.speed ?? 1) !== 1)) return;
    let raf = 0;
    const tick = () => {
      apply();
      raf = v.paused ? 0 : requestAnimationFrame(tick);
    };
    const onPlay = () => {
      if (!raf) raf = requestAnimationFrame(tick);
    };
    if (!v.paused) onPlay();
    const events = ["play", "seeked", "loadedmetadata", "timeupdate"] as const;
    for (const e of events) v.addEventListener(e, e === "play" ? onPlay : apply);
    return () => {
      cancelAnimationFrame(raf);
      for (const e of events) v.removeEventListener(e, e === "play" ? onPlay : apply);
    };
  }, [onProxy, editSegs, segs]);

  const src = onProxy ? proxySrc : shown ? previewSrc : null;
  const held =
    (onProxy || shown) && lost !== "failed"
      ? lost
        ? "building"
        : undefined
      : lost === "failed" || gaveUp
        ? "failed"
        : "building";
  return (
    <Player
      videoRef={videoRef}
      playback={playback}
      src={src}
      poster={job.has_poster ? (poster ?? undefined) : undefined}
      wide={isWide(job)}
      kind="preview"
      held={held}
      onHeldPlay={playNow}
      progress={onProxy ? progress : undefined}
      fadeRef={fadeRef}
      overlay={
        store && (onProxy || shown) ? (
          <CaptionLayer
            videoRef={videoRef}
            doc={store}
            apply={NO_EDIT}
            editSegs={editSegs}
            toSource={toSource}
            playingSeg={playingSeg}
            removed={removed}
            phone={phone}
            readOnly
            onMissing={onMissing}
          />
        ) : null
      }
      note={
        cutOff ? (
          <p className={s.note} data-note="2" data-testid="preview-incomplete">
            {audioWarningText("video_incomplete", t)}
          </p>
        ) : captions === "after" ? (
          <p className={s.note} data-note data-testid="preview-captions-after">
            {t("app.preview.captionsAfter")}
          </p>
        ) : noneFor ? (
          <p className={s.note} data-note="2" data-testid="preview-captions-none">
            {noneFor}
          </p>
        ) : null
      }
    />
  );
}
