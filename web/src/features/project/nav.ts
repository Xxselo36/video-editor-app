/**
 * The way back from Feinschliff (plan D14): the Vorschau marks the job
 * right before it opens the editor; the editor takes the mark once when
 * it mounts. Marked, its back button is router.back() (the Vorschau is
 * the entry before it); else it pushes /app/p/{id}. One mark per tab
 * (sessionStorage), and any take clears it, so a mark never outlives
 * the editor it was meant for. Without storage (blocked) nothing is
 * marked: back pushes the Vorschau.
 */
export const REFINE_KEY = "cleocuts.refine.v1";
const KEY = REFINE_KEY;

/** The editor is opened from this job's Vorschau (Feinschliff). */
export function markRefine(jobId: string): void {
  try {
    sessionStorage.setItem(KEY, jobId);
  } catch {
    /* storage blocked: back pushes the Vorschau */
  }
}

/** Whether this job's editor was opened from its Vorschau; clears the mark. */
export function takeRefine(jobId: string): boolean {
  try {
    const marked = sessionStorage.getItem(KEY);
    if (marked !== null) sessionStorage.removeItem(KEY);
    return marked === jobId;
  } catch {
    return false;
  }
}

/**
 * The editor's export hands over to the Vorschau: the editor marks the
 * job when its export is done, right before it leaves; the Vorschau
 * takes the mark once when it mounts. Marked, it fetches the file ahead
 * (as for an export finished during its own visit), says "Dein Video ist
 * fertig" and puts the focus on Teilen / Herunterladen. Same rules as
 * the refine mark: one per tab, any take clears it, blocked storage
 * marks nothing (the Vorschau then just shows the export).
 */
export const JUST_EXPORTED_KEY = "cleocuts.justExported.v1";

/** This job's export just finished in the editor, which now leaves to its Vorschau. */
export function markJustExported(jobId: string): void {
  try {
    sessionStorage.setItem(JUST_EXPORTED_KEY, jobId);
  } catch {
    /* storage blocked: the Vorschau shows the export without the hand-off */
  }
}

/** Whether the editor just handed this job's export over; clears the mark. */
export function takeJustExported(jobId: string): boolean {
  try {
    const marked = sessionStorage.getItem(JUST_EXPORTED_KEY);
    if (marked !== null) sessionStorage.removeItem(JUST_EXPORTED_KEY);
    return marked === jobId;
  } catch {
    return false;
  }
}
