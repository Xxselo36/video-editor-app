"use client";
/**
 * The row of "Alle meine Projekte löschen" while its chunk (./DeleteAll,
 * with the jobs store) loads: the same size, not ready yet. Kept apart so
 * the screen's first load doesn't carry the store.
 */
import { Trash2 } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { Label } from "./parts";
import s from "./settings.module.css";

/** Deine Daten's title: it takes the focus once the row is disabled. */
export const DATA_TITLE_ID = "settings-data-h";

export function DeleteAllRowShell() {
  const t = useT();
  return (
    <button type="button" className={s.row} data-tone="danger" disabled data-testid="settings-delete-all">
      <span className={s.tile} data-tone="danger" aria-hidden="true">
        <Icon icon={Trash2} />
      </span>
      <Label name={t("app.settings.deleteAll")} />
    </button>
  );
}
