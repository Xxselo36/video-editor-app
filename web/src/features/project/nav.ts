/**
 * The way back from Feinschliff (plan D14): the Vorschau marks the job
 * right before it opens the editor; the editor looks for the mark as it
 * is drawn and clears it once it is there. (Not in one: React may draw a
 * screen, drop it and draw it anew before anybody sees it.) Marked, its
 * back button is router.back() (the Vorschau is the entry before it); else
 * it pushes /app/p/{id}. One mark per tab (sessionStorage), and any editor
 * clears it, so a mark never outlives the one it was meant for. Without
 * storage (blocked) nothing is marked: back pushes the Vorschau.
 */
export const REFINE_KEY = "cleocuts.refine.v1";

/** The editor is opened from this job's Vorschau (Feinschliff). */
export const markRefine = (jobId: string): void => mark(REFINE_KEY, jobId);

/** Whether this job's editor was opened from its Vorschau. */
export const isRefine = (jobId: string): boolean => isMarked(REFINE_KEY, jobId);

/** The editor is there. */
export const clearRefine = (): void => clear(REFINE_KEY);

/**
 * The editor's export hands over to the Vorschau: the editor marks the
 * job when its export is done, right before it leaves. Marked, the
 * Vorschau fetches the file ahead (as for an export finished during its
 * own visit), says "Dein Video ist fertig" and puts the focus on Teilen /
 * Herunterladen. Same rules as the refine mark: one per tab, looked for
 * and then cleared by any Vorschau, blocked storage marks nothing (the
 * Vorschau then just shows the export).
 */
export const JUST_EXPORTED_KEY = "cleocuts.justExported.v1";

/** This job's export just finished in the editor, which now leaves to its Vorschau. */
export const markJustExported = (jobId: string): void => mark(JUST_EXPORTED_KEY, jobId);

/** Whether the editor just handed this job's export over. */
export const isJustExported = (jobId: string): boolean => isMarked(JUST_EXPORTED_KEY, jobId);

/** The Vorschau is there. */
export const clearJustExported = (): void => clear(JUST_EXPORTED_KEY);

function mark(key: string, jobId: string): void {
  try {
    sessionStorage.setItem(key, jobId);
  } catch {
    /* storage blocked */
  }
}

function isMarked(key: string, jobId: string): boolean {
  try {
    return sessionStorage.getItem(key) === jobId;
  } catch {
    return false;
  }
}

function clear(key: string): void {
  try {
    sessionStorage.removeItem(key);
  } catch {
    /* storage blocked */
  }
}
