import { useEffect, useRef, useState } from "react";
import type { DeEn } from "@/lib/i18n/deEn";
import { outcomeUnknown, refusedWith } from "@/lib/selling/ask";
import { contractToday } from "@/lib/selling/format";
import { contractSaved, saveContract } from "@/lib/selling/orders";
import type { Order } from "@/lib/selling/types";

/** What stands there while it is saved, when it wasn't, and when it is and
 *  the plan that waits for it hasn't heard. */
const SAID: Record<DeEn, { saving: string; failed: string; starting: string }> = {
  en: {
    saving: "Saving…",
    failed: "Saving didn't work. Try again.",
    starting: "Your contract is saved. Your plan starts in a moment.",
  },
  de: {
    saving: "Wird gespeichert…",
    failed: "Das Speichern hat nicht geklappt. Versuch es noch einmal.",
    starting: "Dein Vertrag ist gespeichert. Dein Tarif startet gleich.",
  },
};

const AGAIN_MS = 2_000;
const SELDOM_MS = 30_000;

/** The contract of an order as a file in the downloads, named so that one
 *  finds it again ("CleoCuts-Vertrag-2026-12-15.pdf"); then the server hears
 *  that it is there, and `then` gets the order as it is now. One at a time.
 *  `waits`: the plan starts with the file, so the server has to hear of it:
 *  told again and again until it has. For any other it is no news. */
export function useSaveContract(lang: DeEn, then: (order: Order) => Promise<unknown>) {
  /** The order whose contract is on its way. */
  const [saving, setSaving] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [starting, setStarting] = useState(false);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);
  // (Another one can be on its way by the time this one is through.)
  const done = (id: string) => setSaving((now) => (now === id ? null : now));

  const tell = async (id: string, sha256: string, waits: boolean) => {
    for (let wait = AGAIN_MS; here.current; wait = Math.min(2 * wait, SELDOM_MS)) {
      try {
        await then(await contractSaved(id, sha256));
        return setStarting(false);
      } catch (e) {
        // (What it has isn't what was saved: then it wasn't.)
        if (refusedWith(e, "file_mismatch")) setFailed(true);
        if (!waits || !outcomeUnknown(e)) return setStarting(false);
        setStarting(true);
        done(id);
      }
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
  };

  const save = async (what: { id: string; orderedAt: string; change: boolean; waits: boolean }) => {
    if (saving) return;
    setSaving(what.id);
    setFailed(false);
    try {
      const day = contractToday(Date.parse(what.orderedAt));
      const sha256 = await saveContract(what.id, `CleoCuts-${what.change ? "Tarifwechsel" : "Vertrag"}-${day}`);
      await tell(what.id, sha256, what.waits);
    } catch {
      setFailed(true);
    }
    done(what.id);
  };
  return { save, saving, failed, starting, said: SAID[lang] };
}
