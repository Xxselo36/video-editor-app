import { useState } from "react";
import type { DeEn } from "@/lib/i18n/deEn";
import { contractToday } from "@/lib/selling/format";
import { saveContract } from "@/lib/selling/orders";
import type { Order } from "@/lib/selling/types";

/** What stands there while it is saved, and when it wasn't. */
const SAID: Record<DeEn, { saving: string; failed: string }> = {
  en: { saving: "Saving…", failed: "Saving didn't work. Try again." },
  de: { saving: "Wird gespeichert…", failed: "Das Speichern hat nicht geklappt. Versuch es noch einmal." },
};

/** The contract of an order as a file in the downloads, named so that one
 *  finds it again ("CleoCuts-Vertrag-2026-12-15.pdf"); then `then`, with the
 *  order as it is now: a plan that waited for its mail starts with the file.
 *  One at a time. */
export function useSaveContract(lang: DeEn, then: (order: Order) => Promise<unknown>) {
  /** The order whose contract is on its way. */
  const [saving, setSaving] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const save = async (what: { id: string; orderedAt: string; change: boolean }) => {
    if (saving) return;
    setSaving(what.id);
    setFailed(false);
    try {
      const day = contractToday(Date.parse(what.orderedAt));
      await then(await saveContract(what.id, `CleoCuts-${what.change ? "Tarifwechsel" : "Vertrag"}-${day}`));
    } catch {
      setFailed(true);
    }
    setSaving(null);
  };
  return { save, saving, failed, said: SAID[lang] };
}
