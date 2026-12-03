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
import { useEffect, useId, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { Button, PRESS, buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Dialog } from "@/components/ui/Dialog";
import { Icon } from "@/components/ui/Icon";
import { useLang, useT } from "@/i18n";
import { AUTH_ENABLED } from "@/lib/auth";
import { plural } from "@/lib/i18n/plural";
import { useProjects } from "@/features/jobs/jobsStore";
import type { DeleteAllProgress, DeleteAllResult } from "./deleteAll";
import { DATA_TITLE_ID } from "./DeleteAllShell";
import { Label } from "./parts";
import s from "./settings.module.css";

// The dialog's actions: compact, 44 px to a finger, pressed they give a
// little; a row that wraps rather than overflows (as ProjectDialogs).
const ACTION = cx(PRESS, "pointer-coarse:min-h-11 touch-manipulation select-none");

export function DeleteAllRow() {
  const t = useT();
  const { serverLoaded, projects } = useProjects();
  // With an account the count is known once the account's list is here.
  const known = !AUTH_ENABLED || serverLoaded;
  const count = projects.length;
  const [open, setOpen] = useState(false);
  // All deleted here: the row says so until projects come again.
  const [cleared, setCleared] = useState(false);
  const empty = known && count === 0;

  const close = (deleted: boolean) => {
    setOpen(false);
    if (!deleted) return;
    setCleared(true);
    // The row is disabled now: the focus to the group's title, not lost
    // to the page (the dialog gives it back to the row first, which
    // can't take it).
    requestAnimationFrame(() => {
      const at = document.activeElement;
      if (at && at !== document.body) return;
      document.getElementById(DATA_TITLE_ID)?.focus({ preventScroll: true });
    });
  };

  return (
    <>
      <button
        type="button"
        className={s.row}
        data-tone="danger"
        disabled={!known || empty}
        onClick={() => setOpen(true)}
        data-testid="settings-delete-all"
      >
        <span className={s.tile} data-tone="danger" aria-hidden="true">
          <Icon icon={Trash2} />
        </span>
        <Label
          name={t("app.settings.deleteAll")}
          sub={empty ? t(cleared ? "app.settings.deleteAll.done" : "app.settings.deleteAll.none") : undefined}
          subTestId="settings-delete-all-note"
        />
      </button>
      <p role="status" className="sr-only" data-testid="settings-delete-all-announce">
        {cleared && empty ? t("app.settings.deleteAll.done") : ""}
      </p>
      {open && <DeleteAllDialog ids={projects.map((p) => p.id)} count={count} onClose={close} />}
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
      panelClassName="w-full max-w-sm rounded-2xl p-5"
      panelStyle={{ background: "var(--surface-1)", border: "1px solid var(--border-hover)" }}
    >
      <div className="flex flex-col gap-3">
        <h2 id={titleId} className="text-base font-semibold" style={{ color: "var(--text-strong)" }}>
          {t("app.settings.deleteAll.title")}
        </h2>
        <p className="text-sm" style={{ color: "var(--text-body)" }} data-testid="delete-all-body">
          {t(plural(lang, count, { one: "app.settings.deleteAll.bodyOne", other: "app.settings.deleteAll.bodyOther" }), { count })}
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
          {/* Dark text on the red: white on --danger is 3.0:1, --surface-0 6.5:1 (AA). */}
          <Button
            size="sm"
            disabled={running}
            onClick={() => void confirm()}
            data-testid="delete-all-confirm"
            className={cx(ACTION, "!bg-[var(--danger)] !text-[var(--surface-0)]")}
          >
            {t("app.settings.deleteAll.confirm")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
