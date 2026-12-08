"use client"; // Error boundaries must be Client Components

import { useEffect, useState } from "react";
import { useT } from "@/i18n";
import { reportError } from "@/components/ErrorReporting";
import {
  PRIMARY_BUTTON,
  PRIMARY_STYLE,
  SECONDARY_BUTTON,
  SECONDARY_STYLE,
  SiteShell,
} from "@/components/site/SiteShell";
import { hasPendingSaves, waitForAllSaves } from "@/lib/pendingSaves";
import { reloadForNewVersion, reloadsFor, whenNoUpload } from "@/lib/chunkReload";

type SaveState = "none" | "saving" | "saved" | "unsaved";

/**
 * The editor, library or account page crashed. The editor sends its
 * last, still-debounced edit when it unmounts (flushOnLeave) — this
 * boundary lets those saves finish before it offers the reload, so
 * reloading loads what the user last did. The legal footer comes from
 * app/app/layout.tsx.
 *
 * A chunk of the build in the browser that is gone (a new version went
 * live meanwhile, lib/chunkReload) is no crash: the page reloads into the
 * new version by itself, once the saves are out and no upload runs in it,
 * and shows nothing of this page meanwhile (the error page only while an
 * upload holds the reload back).
 */
export default function AppError({
  error,
  unstable_retry,
}: {
  error: Error & { digest?: string };
  unstable_retry: () => void;
}) {
  const t = useT();
  const [saves, setSaves] = useState<SaveState>("none");
  // Decided once, as the boundary mounts (the guard against a loop is
  // written just before the reload).
  const [reload] = useState(() => reloadsFor(error));
  const [quiet] = useState(() => reload && !document.documentElement.hasAttribute("data-uploading"));

  useEffect(() => {
    console.error(error);
    // A new version, not a bug: nothing to report.
    if (!reload) reportError(error);
  }, [error, reload]);

  useEffect(() => {
    if (!reload) return;
    let alive = true;
    void waitForAllSaves()
      .then(() => whenNoUpload())
      .then(() => {
        if (alive) reloadForNewVersion();
      });
    return () => {
      alive = false;
    };
  }, [reload]);

  useEffect(() => {
    // Runs after the crashed editor's cleanup queued its last save.
    if (!hasPendingSaves()) return;
    let alive = true;
    // Deliberately in the effect, not a lazy initial state: the crashed
    // editor's cleanup queues its last save before this runs, not before
    // the first render.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSaves("saving");
    void waitForAllSaves().then((ok) => {
      if (alive) setSaves(ok ? "saved" : "unsaved");
    });
    return () => {
      alive = false;
    };
  }, []);

  if (quiet) return <div aria-busy="true" className="min-h-[60svh]" data-testid="app-reloading" />;
  const saving = saves === "saving";
  return (
    <SiteShell footer={false}>
      <h1 className="mb-3 text-3xl font-bold tracking-tight">{t("common.error.title")}</h1>
      {saves !== "none" && (
        <p
          role="status"
          className="mb-3 text-sm font-medium"
          style={{ color: saves === "unsaved" ? "var(--warn)" : "var(--text-body)" }}
        >
          {saving ? t("app.crash.saving") : saves === "saved" ? t("app.crash.saved") : t("app.crash.unsaved")}
        </p>
      )}
      <p className="mb-8 text-base" style={{ color: "var(--text-body)" }}>
        {t("app.crash.body")}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-3">
        <button
          type="button"
          onClick={() => window.location.reload()}
          disabled={saving}
          className={`${PRIMARY_BUTTON} disabled:opacity-60 disabled:hover:scale-100`}
          style={PRIMARY_STYLE}
        >
          {t("app.crash.reload")}
        </button>
        <button
          type="button"
          onClick={() => unstable_retry()}
          disabled={saving}
          className={`${SECONDARY_BUTTON} disabled:opacity-60`}
          style={SECONDARY_STYLE}
        >
          {t("common.error.retry")}
        </button>
      </div>
      {error.digest && (
        <p className="mt-8 font-mono text-xs" style={{ color: "var(--text-muted)" }}>
          {t("common.error.ref", { id: error.digest })}
        </p>
      )}
    </SiteShell>
  );
}
