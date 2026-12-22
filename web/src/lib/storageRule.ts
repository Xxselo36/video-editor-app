/**
 * The storage rule as GET /config says it (backend/jobs.py storage_dates):
 * days a project can be edited after its upload, and days its finished
 * video stays after the last export. For the texts that name these days;
 * a project's own dates are the server's (features/jobs/deadlines).
 */
import { useEffect, useState } from "react";
import { currentConfig, DEFAULT_CONFIG, getConfig, type AppConfig } from "@/lib/config";

export type StorageRule = { edit: number; keep: number };

/** The rule of a config, null while it is off. */
export function storageRuleOf(config: AppConfig): StorageRule | null {
  const { edit_days: edit, keep_days: keep } = config.storage ?? {};
  return typeof edit === "number" && typeof keep === "number" ? { edit, keep } : null;
}

/** The rule for a text that names its days: undefined until the server (or
 *  its last answer on this device) has said whether it holds. No days are
 *  named meanwhile, never the wrong ones for a moment. */
export function useStorageRule(): StorageRule | null | undefined {
  const [rule, setRule] = useState<StorageRule | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    // (The defaults: nobody has answered yet, or the server can't be reached.)
    const say = (c: AppConfig) => {
      if (alive && c !== DEFAULT_CONFIG) setRule(storageRuleOf(c));
    };
    // Deliberately after mount: the server render has no storage.
    say(currentConfig());
    void getConfig().then(say);
    return () => {
      alive = false;
    };
  }, []);
  return rule;
}
