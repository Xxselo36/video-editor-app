/**
 * "Alle meine Projekte löschen" (./DeleteAll): what its row can offer, from
 * what the jobs store knows so far.
 *
 *   wait        with an account, its list hasn't come yet (no count yet)
 *   listFailed  with an account, its list didn't load: say so, and offer
 *               to ask again (nothing would be deleted)
 *   none        nothing to delete
 *   ready       `count` projects
 *
 * Without an account the count is this browser's list, read at once: it
 * never waits for the projects' first status check (a slow or hanging
 * request said "No projects to delete." while there were some).
 */
export type DeleteAllRowState = "wait" | "listFailed" | "none" | "ready";

export function deleteAllRowState(o: { accounts: boolean; ready: boolean; serverLoaded: boolean; count: number }): DeleteAllRowState {
  if (o.accounts) {
    if (!o.ready) return "wait";
    if (!o.serverLoaded) return "listFailed";
  }
  return o.count > 0 ? "ready" : "none";
}

/** The projects a run would delete: the ones on screen and this browser's
 *  list (its uploads too), each once. */
export function deleteAllIds(shown: readonly string[], local: readonly string[]): string[] {
  return [...new Set([...shown, ...local])];
}
