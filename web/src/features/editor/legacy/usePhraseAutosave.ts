// Moved from Home in app/app/page.tsx (UX4).
import { useEffect, useRef } from "react";
import { apiFetch } from "@/lib/api";
import { trackSave } from "@/lib/pendingSaves";
import type { Phrase } from "./buildPhrases";
import { PhraseSaver } from "./phraseSave";

/**
 * Transcript edits are saved (debounced) so they survive leaving the
 * job; GET /subtitles hands them back as `phrases` on re-entry.
 * schedulePhraseSave debounces a job's edited transcript (800 ms);
 * flushPhraseSave sends a pending one now (also when the page hides).
 * One that doesn't get through is sent again (phraseSave.ts).
 */
export function usePhraseAutosave(): {
  flushPhraseSave: (unloading?: boolean) => void;
  schedulePhraseSave: (jobId: string, list: Phrase[], opts?: { keepalive?: boolean }) => void;
} {
  const saverRef = useRef<PhraseSaver | null>(null);
  const goneRef = useRef(false);
  const flushPhraseSave = (unloading = false) => {
    void saverRef.current?.flush(unloading);
  };
  const close = () => {
    const saver = saverRef.current;
    saverRef.current = null;
    if (saver) trackSave(saver.jobId, saver.close());
  };
  const schedulePhraseSave = (jobId: string, list: Phrase[], opts: { keepalive?: boolean } = {}) => {
    if (saverRef.current?.jobId !== jobId) {
      close();
      saverRef.current = new PhraseSaver(jobId, { fetch: apiFetch, track: (p) => trackSave(jobId, p) });
    }
    saverRef.current!.schedule(list, opts.keepalive !== false);
    // (An answer the editor waited for as it was left: goes at once.)
    if (goneRef.current) close();
  };
  useEffect(() => {
    goneRef.current = false;
    const onHide = () => flushPhraseSave(true);
    window.addEventListener("pagehide", onHide);
    return () => {
      window.removeEventListener("pagehide", onHide);
      goneRef.current = true;
      close();
    };
  }, []);

  return { flushPhraseSave, schedulePhraseSave };
}
