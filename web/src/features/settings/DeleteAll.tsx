"use client";
/**
 * Deine Daten: "Alle meine Projekte löschen" and its dialog. A chunk of
 * its own (SettingsPage loads it after the screen): it reads the projects
 * from the jobs store (this device's list, the account's with accounts on)
 * and loads the run itself (./deleteAll) only when confirmed.
 *
 * Safe by design: one confirmation that names the count and says it can't
 * be undone (the focus starts on Cancel); Cancel, Escape and the backdrop
 * delete nothing; one run however often "Delete all" is tapped; while it
 * runs the dialog stays (nothing to cancel any more) and counts. All gone:
 * the dialog closes, the row says so and the focus goes to the group's
 * title (the row is disabled now). Some left: the dialog stays and says
 * how many of how many, with the button to try again.
 */
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { RotateCw, Trash2 } from "lucide-react";
import { Button, PRESS, buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Dialog } from "@/components/ui/Dialog";
import { Icon } from "@/components/ui/Icon";
import { registerEnglish, useLang, useT } from "@/i18n";
import { enDeleting } from "@/i18n/messages/en/deleting";
import { AUTH_ENABLED } from "@/lib/auth";
import { plural } from "@/lib/i18n/plural";
import { refreshProjects, useLocalJobs, useProjects } from "@/features/jobs/jobsStore";
import type { DeleteAllProgress, DeleteAllResult } from "./deleteAll";
import { deleteAllIds, deleteAllRowState } from "./deleteAllState";
import { DATA_TITLE_ID } from "./DeleteAllShell";
import { Label } from "./parts";
import s from "./settings.module.css";

registerEnglish(enDeleting);

// The dialog's actions: compact, 44 px to a finger, pressed they give a
// little; a row that wraps rather than overflows (as ProjectDialogs).
const ACTION = cx(PRESS, "pointer-coarse:min-h-11 touch-manipulation select-none");

export function DeleteAllRow() {
  const t = useT();
  const { ready, serverLoaded, projects } = useProjects();
  // This browser's list, read at once: the projects' snapshot fills in
  // only after their first status check (which may be slow, or hang).
  const local = useLocalJobs();
  const ids = useMemo(() => deleteAllIds(projects.map((p) => p.id), local.map((j) => j.jobId)), [projects, local]);
  const count = ids.length;
  const state = deleteAllRowState({ accounts: AUTH_ENABLED, ready, serverLoaded, count });
  const [open, setOpen] = useState(false);
  // All deleted here: the row says so until projects come again.
  const [cleared, setCleared] = useState(false);
  const empty = state === "none";
  const rowRef = useRef<HTMLButtonElement>(null);

  const ask = () => {
    setCleared(false);
    setOpen(true);
  };
  const close = (deleted: boolean) => {
    setOpen(false);
    if (deleted) setCleared(true);
  };
  // All deleted: the row is disabled now (or about to be), so the focus
  // goes to the group's title, not lost to the page. Once the dialog is
  // gone and has given it back to the row, which can't keep it: an effect,
  // as the next frame can come before that on a busy phone.
  useEffect(() => {
    if (open || !cleared) return;
    const at = document.activeElement;
    if (at && at !== document.body && at !== rowRef.current) return;
    document.getElementById(DATA_TITLE_ID)?.focus({ preventScroll: true });
  }, [open, cleared]);

  return (
    <>
      <button
        ref={rowRef}
        type="button"
        className={s.row}
        data-tone="danger"
        disabled={state !== "ready"}
        onClick={ask}
        data-testid="settings-delete-all"
      >
        <span className={s.tile} data-tone="danger" aria-hidden="true">
          <Icon icon={Trash2} />
        </span>
        <Label
          name={t("app.settings.deleteAll")}
          sub={
            empty
              ? t(cleared ? "app.settings.deleteAll.done" : "app.settings.deleteAll.none")
              : state === "listFailed"
                ? t("app.projects.loadFailed")
                : undefined
          }
          subTestId="settings-delete-all-note"
        />
      </button>
      {state === "listFailed" && (
        // The account's list didn't load: nothing to count, and nothing
        // would be deleted. Ask again (the store doesn't by itself).
        <button type="button" className={s.row} onClick={() => refreshProjects()} data-testid="settings-delete-all-retry">
          <span className={s.tile} aria-hidden="true">
            <Icon icon={RotateCw} />
          </span>
          <Label name={t("app.projects.retry")} />
        </button>
      )}
      <p role="status" className="sr-only" data-testid="settings-delete-all-announce">
        {cleared && empty ? t("app.settings.deleteAll.done") : ""}
      </p>
      {open && <DeleteAllDialog ids={ids} count={count} onClose={close} />}
    </>
  );
}

function DeleteAllDialog({ ids, count, onClose }: { ids: string[]; count: number; onClose: (deleted: boolean) => void }) {
  const t = useT();
  const lang = useLang();
  const titleId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const errorRef = useRef<HTMLDivElement>(null);
  const [phase, setPhase] = useState<"ask" | "running" | "failed">("ask");
  const [progress, setProgress] = useState<DeleteAllProgress>({ done: 0, total: count });
  const [result, setResult] = useState<DeleteAllResult | null>(null);
  // Set within the tap, before React draws the disabled button: a second
  // tap of the same moment finds it.
  const runningRef = useRef(false);

  useEffect(() => {
    if (phase === "running") statusRef.current?.focus({ preventScroll: true });
    if (phase === "failed") errorRef.current?.focus({ preventScroll: true });
  }, [phase]);

  const confirm = async () => {
    if (runningRef.current) return;
    runningRef.current = true;
    setResult(null);
    setProgress({ done: 0, total: count });
    setPhase("running");
    let r: DeleteAllResult;
    try {
      const { deleteAllProjects } = await import("./deleteAll");
      r = await deleteAllProjects(ids, { onProgress: setProgress });
    } catch {
      // Its code didn't load (offline): nothing was deleted.
      r = { kind: "listFailed" };
    }
    runningRef.current = false;
    if (r.kind === "done" && r.failed === 0) return onClose(true);
    setResult(r);
    setPhase("failed");
  };

  const running = phase === "running";
  const error =
    result?.kind === "listFailed"
      ? t("app.settings.deleteAll.notNow")
      : result?.kind === "done"
        ? t(plural(lang, result.failed, { one: "app.settings.deleteAll.failedOne", other: "app.settings.deleteAll.failedOther" }), {
            failed: result.failed,
            total: result.total,
          })
        : null;

  return (
    <Dialog
      // Nothing to cancel once it runs: the dialog stays until it is done.
      onClose={() => !runningRef.current && onClose(false)}
      labelledBy={titleId}
      testId="dialog-delete-all"
      initialFocus={cancelRef}
      panelClassName={cx("w-full max-w-sm rounded-2xl p-5", s.dialog)}
      panelStyle={{ background: "var(--surface-1)", border: "1px solid var(--border-hover)" }}
    >
      <div className="flex flex-col gap-3">
        <h2 id={titleId} className="text-base font-semibold" style={{ color: "var(--text-strong)" }}>
          {t("app.settings.deleteAll.title")}
        </h2>
        <p className="text-sm" style={{ color: "var(--text-body)" }} data-testid="delete-all-body">
          {/* Without an account: this browser's projects (others' stay). */}
          {t(
            plural(
              lang,
              count,
              AUTH_ENABLED
                ? { one: "app.settings.deleteAll.bodyOne", other: "app.settings.deleteAll.bodyOther" }
                : { one: "app.settings.deleteAll.bodyBrowserOne", other: "app.settings.deleteAll.bodyBrowserOther" },
            ),
            { count },
          )}
        </p>
        {running && (
          <p
            ref={statusRef}
            tabIndex={-1}
            role="status"
            className="text-sm tabular-nums outline-none"
            style={{ color: "var(--text-muted)" }}
            data-testid="delete-all-progress"
          >
            {t("app.settings.deleteAll.running", { done: progress.done, total: progress.total })}
          </p>
        )}
        {error && (
          <div ref={errorRef} tabIndex={-1} role="alert" className="flex flex-col gap-1 text-sm outline-none" data-testid="delete-all-error">
            <p style={{ color: "var(--danger)" }}>{error}</p>
            {result?.kind === "done" && result.elsewhere && <p style={{ color: "var(--text-body)" }}>{t("app.settings.deleteAll.elsewhere")}</p>}
          </div>
        )}
        <div className="mt-1 flex flex-wrap justify-end gap-2">
          <button
            ref={cancelRef}
            type="button"
            className={cx(buttonClass("tint", "sm"), "disabled:opacity-60", ACTION)}
            disabled={running}
            onClick={() => onClose(false)}
          >
            {t("app.projects.cancel")}
          </button>
          <Button
            variant="danger"
            size="sm"
            disabled={running}
            onClick={() => void confirm()}
            data-testid="delete-all-confirm"
            className={ACTION}
          >
            {t("app.settings.deleteAll.confirm")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
