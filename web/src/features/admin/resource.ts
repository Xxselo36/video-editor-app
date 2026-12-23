/**
 * One answer of the server that a part of the dashboard shows, asked again
 * and again: the last good answer stays while a newer one is on its way or
 * didn't come, and only the newest question counts (an answer that a later
 * one overtook is dropped). Outside React, so it is tested without one;
 * components read it with useSyncExternalStore (./parts useSnapshot).
 */

export type Snapshot<T, Q = unknown> = {
  /** What is asked now (a filter, how many rows). */
  query: Q;
  /** The last good answer. */
  data: T | null;
  /** It answers another question than the one asked now (another filter). */
  other: boolean;
  loading: boolean;
  /** The last question got no answer. */
  failed: boolean;
};

export type Resource<T, Q> = {
  get: () => Snapshot<T, Q>;
  subscribe: (changed: () => void) => () => void;
  /** Ask (again). Resolves once this question is answered, failed or overtaken. */
  load: () => Promise<void>;
  /** Ask another question from now on. */
  ask: (query: Q) => Promise<void>;
  /** Change what is shown at once (a removed address), until the next answer. */
  patch: (change: (data: T) => T) => void;
  /** Keep what is shown as it is, until the returned function is called:
   *  somebody answers a question about a row, which must not move or change
   *  under the finger. An answer on its way is dropped and `load` asks
   *  nothing; `ask` does. */
  hold: () => () => void;
  /** Drop what is on its way; nothing changes any more. */
  stop: () => void;
};

/** A question the server doesn't answer in this time has failed (a phone
 *  that slept can leave one hanging). Well under the reload's minute. */
export const TIMEOUT_MS = 30_000;

export function createResource<A, T, Q>({
  fetch,
  settle,
  query,
}: {
  fetch: (query: Q, signal: AbortSignal) => Promise<A>;
  /** What to show from an answer, and the one shown before it. */
  settle: (answer: A, before: T | null) => T;
  query: Q;
}): Resource<T, Q> {
  let snapshot: Snapshot<T, Q> = { query, data: null, other: false, loading: false, failed: false };
  let turn = 0;
  let held = 0;
  let running: AbortController | null = null;
  const listeners = new Set<() => void>();

  const set = (part: Partial<Snapshot<T, Q>>) => {
    snapshot = { ...snapshot, ...part };
    listeners.forEach((f) => f());
  };

  const drop = () => {
    turn++;
    running?.abort();
    running = null;
  };

  const send = async () => {
    const mine = ++turn;
    running?.abort();
    const controller = new AbortController();
    running = controller;
    const timeout = setTimeout(() => controller.abort(), TIMEOUT_MS);
    set({ loading: true });
    try {
      const answer = await fetch(snapshot.query, controller.signal);
      if (mine === turn) set({ data: settle(answer, snapshot.data), other: false, loading: false, failed: false });
    } catch {
      // Rows of another filter would read as this one's: gone rather than wrong.
      if (mine === turn) set({ loading: false, failed: true, ...(snapshot.other ? { data: null, other: false } : null) });
    } finally {
      clearTimeout(timeout);
    }
  };

  return {
    get: () => snapshot,
    subscribe: (changed) => {
      listeners.add(changed);
      return () => {
        listeners.delete(changed);
      };
    },
    load: () => (held ? Promise.resolve() : send()),
    ask: (next) => {
      set({ query: next, other: snapshot.data !== null });
      return send();
    },
    patch: (change) => {
      if (snapshot.data !== null) set({ data: change(snapshot.data) });
    },
    hold: () => {
      held++;
      if (snapshot.loading) {
        drop();
        set({ loading: false });
      }
      let mine = true;
      return () => {
        if (mine) held--;
        mine = false;
      };
    },
    stop: drop,
  };
}

/** The dashboard's clock: `load` now and every minute while the page is in
 *  view. A hidden page asks nothing; back in view it asks at once if a
 *  minute has gone by. Returns what stops it. */
export function reloadWhileVisible(load: () => void, every = 60_000): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let last = 0;
  const run = () => {
    last = Date.now();
    load();
    schedule();
  };
  const schedule = () => {
    clearTimeout(timer);
    if (document.visibilityState === "visible") timer = setTimeout(run, Math.max(0, last + every - Date.now()));
  };
  document.addEventListener("visibilitychange", schedule);
  run();
  return () => {
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", schedule);
  };
}
