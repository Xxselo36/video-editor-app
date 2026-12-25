"use client";
/**
 * /app/edit/[jobId] with the v1 editor (ReviewScreen): loads the job and
 * its transcript, then edits and exports it (moved from Home's
 * resumeJob / onApplyRender in app/app/page.tsx, UX5). A reload, the
 * back button and a shared link all land here.
 *
 *   404            the project is gone: the error view, and its card
 *                  (if any) says so too
 *   not in review  /app/p/[jobId] shows where it is (replace)
 *   in review      the editor; a project exported before (UX11 re-edit)
 *                  says its export stays until the next one
 *
 * UX11: the v2 editor exports in its export sheet (useExportFlow) and
 * stays on the page; the v1 editor goes to the dashboard as before.
 *
 * Back (D14): the v2 editor returns to the Vorschau, as the history entry
 * before it when its Feinschliff opened the editor (no second Vorschau
 * entry), else pushed; so does leaving its export sheet while the export
 * runs. Once the export is done the editor hands over to the Vorschau's
 * "Exportiert" screen: back to it when Feinschliff opened the editor,
 * else the Vorschau replaces the editor in the history (Back from there
 * would open the editor of a done project, which itself replaces to the
 * Vorschau: a flash and a loop). A project deleted meanwhile leads to
 * Projects. The v1 editor goes to the dashboard as before.
 */
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { AppPage } from "@/components/AppPage";
import { Toast } from "@/components/ui/Toast";
import { registerEnglish, useT, type TFn } from "@/i18n";
import { enEditor } from "@/i18n/messages/en/editor";
import { updateActiveJob } from "@/lib/activeJobs";
import { track } from "@/lib/analytics";
import { apiFetch, whenMediaReady } from "@/lib/api";
import { AUTH_ENABLED } from "@/lib/auth";
import { audioWarningText, cardError, warningText } from "@/lib/errors";
import { waitForSaves } from "@/lib/pendingSaves";
import { serverNow } from "@/lib/serverClock";
import { editingOver, toMsTime } from "@/features/jobs/days";
import type { JobStatus } from "@/features/jobs/types";
import { ErrorView } from "@/features/project/ErrorView";
import { exportRefusal } from "@/features/project/refusals";
import { clearRefine, isRefine } from "@/features/project/nav";
import { useCaptionsV2 } from "@/features/captions-ui/flag";
import { applyRender, startRender } from "./applyRender";
import { useExportFlow } from "@/features/editor/export/useExportFlow";
import type { V1Edits } from "@/features/editor/state/reconcile";
import type { ExportSource } from "@/features/editor/v2/EditorShell";
import { phrasesFromSubtitlesResponse, type Phrase, type Subtitle } from "./buildPhrases";
import { ReviewScreen } from "./ReviewScreen";
import { usePhraseAutosave } from "./usePhraseAutosave";

// Both editors' words: they come with this page and no other.
registerEnglish(enEditor);

// UX7: the v2 editor shell (its own chunk, never loaded while the flag
// is off). Dark placeholder while the chunk loads.
const EditorV2 = dynamic(() => import("@/features/editor/v2/EditorV2"), {
  ssr: false,
  loading: () => <div style={{ position: "fixed", inset: 0, zIndex: 40, background: "#0d0d10" }} />,
});

/** An error's message, worded at render: the load answers before the
 *  viewer's language has loaded (useT words in English until then), and
 *  a language switch in the header rewords it. */
type Wording = (t: TFn) => string;

type Load =
  | { state: "loading" }
  | { state: "ready"; job: JobStatus }
  | { state: "error"; message: Wording; gone?: boolean };

/** `v2`: show the v2 editor shell (features/editor/v2) instead of
 *  ReviewScreen — same job data and callbacks (EditorRoute decides). */
export function LegacyEditorPage({ jobId, v2 = false }: { jobId: string; v2?: boolean }) {
  const t = useT();
  const router = useRouter();
  // Opened by the Vorschau's Feinschliff, once (a reload or the next visit
  // pushes the Vorschau).
  const [fromRefine] = useState(() => isRefine(jobId));
  useEffect(clearRefine, []);
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [phrases, setPhrases] = useState<Phrase[]>([]);
  const [captionPreset, setCaptionPreset] = useState("clean");
  // The job's word units (GET /subtitles): what the render gets, matched
  // to the edited sentences by phrasesToUnits (UX2).
  const unitsRef = useRef<Subtitle[]>([]);
  // v1 transcript edits as saved (/phrases) and when: the v2 editor
  // applies them to the edit doc when they are newer (UX8 reconcile).
  const [v1Edits, setV1Edits] = useState<V1Edits>(null);
  // The v2 editor's render payload, built when the export starts (UX10:
  // the edit doc's captions without the words cut from the video).
  const exportSourceRef = useRef<ExportSource | null>(null);
  const setExportSource = useCallback((build: ExportSource | null) => {
    exportSourceRef.current = build;
  }, []);
  const { flushPhraseSave, schedulePhraseSave } = usePhraseAutosave();
  const flushRef = useRef(flushPhraseSave);
  useEffect(() => {
    flushRef.current = flushPhraseSave;
  });
  // v2: the top bar's back, and the export sheet's leave (D14).
  const backToPreview = () => {
    flushPhraseSave();
    if (fromRefine) router.back();
    else router.push(`/app/p/${jobId}`);
  };
  // v2: the export is done, on to the Vorschau in the editor's place.
  // Back only once: the sheet's × after done comes here again.
  const wentBack = useRef(false);
  const toExported = () => {
    flushPhraseSave();
    if (fromRefine && !wentBack.current) {
      wentBack.current = true;
      router.back();
    } else router.replace(`/app/p/${jobId}`);
  };
  const [attempt, setAttempt] = useState(0);
  // UT4 opt-in: this browser asks for the v2 export captions.
  const captionsV2 = useCaptionsV2();
  // UX11: the v2 editor's export sheet.
  const exportFlow = useExportFlow({
    jobId,
    render: (quality) => {
      // v2 with an edit doc (UX10): the captions of the words that play
      const src = exportSourceRef.current?.();
      return startRender(jobId, src?.phrases ?? phrases, src?.units ?? unitsRef.current, captionPreset, {
        captionsV2,
        client: "v2",
        quality,
      });
    },
    onLeave: backToPreview,
    onExported: toExported,
  });

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        // A save from the last visit may still be in flight — load the
        // state the user actually left.
        await waitForSaves(jobId, 8_000);
        // (Never what the browser kept of it: a tab brought back the next
        // day would show yesterday's cut.)
        const r = await apiFetch(`/jobs/${jobId}`, { cache: "no-store" });
        if (cancelled) return;
        if (r.status === 404) {
          updateActiveJob(jobId, cardError({ code: "media_expired" }));
          setLoad({ state: "error", message: (tt) => tt("app.errors.expired"), gone: true });
          return;
        }
        if (!r.ok) {
          // 401: sign-in opens (apiFetch); the job itself is fine.
          const key = r.status === 401 ? "app.errors.signInRequired" : "app.notice.loadFailed";
          setLoad({ state: "error", message: (tt) => tt(key) });
          return;
        }
        const s: JobStatus = await r.json();
        if (cancelled) return;
        // Analysing, exporting, done or failed: its project view. (Its time
        // to edit over: there too, the server exports it no more. v1's
        // sends a project in review right back here.)
        const over = v2 && editingOver({ editUntil: toMsTime(s.edit_until) }, serverNow());
        if (s.status !== "awaiting_review" || over) {
          router.replace(`/app/p/${jobId}`);
          return;
        }
        // The editor's <video> needs the media token (accounts on) — a
        // tokenless first load would fail for good. Usually there within
        // the wait; if not, the editor sets its src once it arrives.
        if (AUTH_ENABLED) await whenMediaReady();
        let lines: Phrase[] = [];
        const subsRes = await apiFetch(`/jobs/${jobId}/subtitles`, { cache: "no-cache" });
        if (subsRes.ok) {
          const sd = await subsRes.json();
          unitsRef.current = sd.subtitles ?? [];
          if (!cancelled)
            setV1Edits(
              Array.isArray(sd.phrases)
                ? { phrases: sd.phrases, rev: typeof sd.phrases_rev === "number" ? sd.phrases_rev : 0 }
                : null,
            );
          lines = phrasesFromSubtitlesResponse(sd);
          if (!cancelled) setPhrases(lines);
        }
        if (cancelled) return;
        // The caption style this job renders with.
        if (s.caption_preset) setCaptionPreset(s.caption_preset);
        setLoad({ state: "ready", job: s });
        track("editor_opened", { lines: lines.length });
      } catch {
        if (!cancelled) setLoad({ state: "error", message: (tt) => tt("app.notice.offline") });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [jobId, router, attempt, v2]);

  // Leaving the route (back, a link): the last edit goes now.
  useEffect(() => () => flushRef.current(), []);

  // v1, and a v2 project that is gone: Projects.
  const leave = () => {
    flushPhraseSave();
    router.push("/app");
  };

  const onApply = async () => {
    if (load.state !== "ready") return;
    flushPhraseSave();
    if (v2) {
      // The export sheet renders in place (the timeline is stored).
      exportFlow.start();
      return;
    }
    try {
      // v2 with an edit doc (UX10): the captions of the words that play
      const src = exportSourceRef.current?.();
      const started = await applyRender(jobId, src?.phrases ?? phrases, src?.units ?? unitsRef.current, captionPreset, {
        captionsV2,
      });
      // Already exporting or finished (409): its project view shows which.
      if (started === "not_in_review") router.replace(`/app/p/${jobId}`);
      // Back to the dashboard — the card shows the export.
      else router.push("/app");
    } catch (err) {
      setLoad({ state: "error", message: (tt) => exportRefusal(err, tt) });
    }
  };

  if (load.state === "error") {
    return (
      <AppPage width="md">
        <ErrorView
          message={load.message(t)}
          actionLabel={load.gone ? t("app.picker.backToDashboard") : undefined}
          onReset={() => {
            if (load.gone) router.push("/app");
            else {
              setLoad({ state: "loading" });
              setAttempt((n) => n + 1);
            }
          }}
        />
      </AppPage>
    );
  }
  if (load.state === "loading") {
    if (v2) return <EditorV2 loading onBack={backToPreview} />;
    return (
      <AppPage width="3xl">
        <Toast compact>{t("app.header.opening")}</Toast>
        <div className="h-[60vh] animate-pulse rounded-xl bg-[var(--surface-1)]" data-testid="editor-loading" />
      </AppPage>
    );
  }
  const job = load.job;
  // UX11: an exported project opened again (POST /reopen).
  const exportedBefore = Boolean(job.has_output);
  if (v2) {
    return (
      <EditorV2
        key={job.id}
        jobId={job.id}
        filename={job.filename}
        savedSegments={job.edit_segments ?? []}
        editRev={job.edit_rev ?? 0}
        previewSegments={job.preview_segments ?? []}
        previewVersion={job.preview_version ?? 0}
        hasProxy={job.has_proxy}
        phrases={phrases}
        units={unitsRef}
        captionPreset={captionPreset}
        audioWarnings={[
          ...(job.audio_warning_codes ?? job.audio_warnings ?? []).map((w) => audioWarningText(w, t)),
          ...(job.format_warning ? [warningText(job.format_warning, t)].filter((w): w is string => w !== null) : []),
        ]}
        hasPoster={job.has_poster === true}
        cutRanges={job.cut_ranges ?? []}
        cutSuggestions={job.cut_suggestions}
        sceneEvents={job.scene_events}
        duration={job.duration ?? 0}
        fps={job.fps ?? null}
        proxyFps={job.proxy_fps ?? null}
        filmstrip={job.filmstrip ?? null}
        onExportSource={setExportSource}
        onChange={(next) => {
          setPhrases(next);
          schedulePhraseSave(job.id, next);
        }}
        // UX8: with an edit document the captions come from its words:
        // the preview and the render payload at once, the legacy
        // /phrases save (v1, social caption) after an edit.
        v1Edits={v1Edits}
        onCaptionSource={(next, units, edited) => {
          unitsRef.current = units;
          setPhrases(next);
          // the doc's keepalive PATCH carries the edit on unload: this
          // copy doesn't take its keepalive budget (an older /phrases is
          // never applied over a newer doc, state/reconcile.ts)
          if (edited) schedulePhraseSave(job.id, next, { keepalive: false });
        }}
        onApply={onApply}
        onBack={backToPreview}
        onExit={leave}
        exportFlow={exportFlow}
        // A project pinned to the v1 burn keeps that look (UT4 F11): the
        // v2 Style tab doesn't change its export.
        reedit={exportedBefore ? { captionsKept: job.caption_engine === "v1" } : null}
      />
    );
  }
  return (
    <AppPage width="3xl">
      {exportedBefore && (
        <p
          className="mb-3 rounded-lg border border-[var(--border)] bg-[var(--surface-1)] px-3 py-2 text-sm text-[var(--text-body)]"
          role="note"
          data-testid="reedit-banner"
        >
          {t("app.reedit.banner")}
        </p>
      )}
      <ReviewScreen
        key={job.id}
        jobId={job.id}
        savedSegments={job.edit_segments ?? []}
        editRev={job.edit_rev ?? 0}
        previewSegments={job.preview_segments ?? []}
        previewVersion={job.preview_version ?? 0}
        hasProxy={job.has_proxy}
        phrases={phrases}
        units={unitsRef}
        captionPreset={captionPreset}
        audioWarnings={job.audio_warning_codes ?? job.audio_warnings ?? []}
        formatWarning={job.format_warning ? warningText(job.format_warning, t) : null}
        cutRanges={job.cut_ranges ?? []}
        duration={job.duration ?? 0}
        fps={job.fps ?? null}
        proxyFps={job.proxy_fps ?? null}
        onChange={(next) => {
          setPhrases(next);
          schedulePhraseSave(job.id, next);
        }}
        onApply={onApply}
        onBack={leave}
      />
    </AppPage>
  );
}
