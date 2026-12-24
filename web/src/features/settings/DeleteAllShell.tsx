"use client";
/**
 * The rows of "Alle meine Projekte löschen" and "Konto löschen" while their
 * chunks (./DeleteAll, with the jobs store; ./DeleteAccount) load: the same
 * size, not ready yet. Kept apart so the screen's first load doesn't carry
 * them.
 */
import dynamic from "next/dynamic";
import { Trash2, UserX, type LucideIcon } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { Label } from "./parts";
import s from "./settings.module.css";

/** Deine Daten's title: it takes the focus once the row is disabled. */
export const DATA_TITLE_ID = "settings-data-h";

function RowShell({ icon, name, testId }: { icon: LucideIcon; name: MessageKey; testId: string }) {
  const t = useT();
  return (
    <button type="button" className={s.row} data-tone="danger" disabled data-testid={testId}>
      <span className={s.tile} data-tone="danger" aria-hidden="true">
        <Icon icon={icon} />
      </span>
      <Label name={t(name)} />
    </button>
  );
}

export const DeleteAllRow = dynamic(() => import("./DeleteAll").then((m) => m.DeleteAllRow), {
  ssr: false,
  loading: () => <RowShell icon={Trash2} name="app.settings.deleteAll" testId="settings-delete-all" />,
});

/** Also on the account's page, for browsers without this screen. */
export const DeleteAccountRow = dynamic(() => import("./DeleteAccount").then((m) => m.DeleteAccountRow), {
  ssr: false,
  loading: () => <RowShell icon={UserX} name="app.settings.deleteAccount" testId="settings-delete-account" />,
});
