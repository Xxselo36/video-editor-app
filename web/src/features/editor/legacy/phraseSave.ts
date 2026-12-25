/**
 * Autosave of the transcript's lines (POST /jobs/{id}/phrases): the whole
 * list, debounced, with an increasing revision. The server ignores a list
 * older than the one it has, so requests that overtake each other can't
 * bring back old text.
 *
 * A list that didn't get through (offline, 5xx, a server that asks to wait:
 * 429) goes again until it or a newer one is in. Once the editor is gone,
 * close() tries a few more times and then stops, as DocSaver's does.
 *
 * Framework-free (fetch and timers injected) so it is unit-tested;
 * usePhraseAutosave wires it to the editor.
 */
import type { Phrase } from "./buildPhrases";

export const PHRASE_DEBOUNCE_MS = 800;
const BACKOFF_MS = [1000, 2000, 5000, 10_000, 20_000];

/**
 * The POST of a phrase save. `keepalive` only while the page unloads,
 * only under 60 000 bytes, and only when allowed: the browser's 64 KiB
 * keepalive budget is shared by every request of the unload, and in the
 * v2 editor with an edit doc the doc's own keepalive PATCH carries the
 * edit (UX8) — the phrase copy must not crowd it out.
 */
export function phraseSaveInit(list: Phrase[], rev: number, unloading: boolean, allowKeepalive = true) {
  const body = JSON.stringify({ phrases: list, rev });
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    keepalive: unloading && allowKeepalive && body.length < 60_000,
    unloading,
  };
}

export type PhraseSaverDeps = {
  /** apiFetch-like. */
  fetch: (path: string, init: RequestInit & { unloading?: boolean }) => Promise<Response>;
  /** Every request's outcome (lib/pendingSaves trackSave). */
  track?: (p: Promise<unknown>) => void;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (h: unknown) => void;
  now?: () => number;
};

/** A list on its way. `rev`: given when it is first sent, and kept: sent
 *  again it is still no newer than what was saved after it. */
type Pending = { phrases: Phrase[]; keepalive: boolean; rev?: number };

export class PhraseSaver {
  /** Waits for its debounce, or for its next try. */
  private next: Pending | null = null;
  private timer: unknown = null;
  /** The newest list's revision. */
  private rev = 0;
  /** Tries in a row that didn't get through. */
  private failed = 0;
  private last: Promise<void> = Promise.resolve();
  private readonly d: Required<Omit<PhraseSaverDeps, "track">> & Pick<PhraseSaverDeps, "track">;

  constructor(
    readonly jobId: string,
    deps: PhraseSaverDeps,
  ) {
    this.d = {
      setTimer: (fn, ms) => setTimeout(fn, ms),
      clearTimer: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
      now: () => Date.now(),
      ...deps,
    };
  }

  /** The lines changed: saved PHRASE_DEBOUNCE_MS after the last change. */
  schedule(phrases: Phrase[], keepalive = true): void {
    this.next = { phrases, keepalive };
    this.wait(PHRASE_DEBOUNCE_MS);
  }

  /** What waits goes now. Resolves with the answer to the newest request. */
  flush(unloading = false): Promise<void> {
    this.clear();
    const list = this.next;
    if (list) {
      this.next = null;
      this.last = this.send(list, unloading);
      this.d.track?.(this.last);
    }
    return this.last;
  }

  /** The editor goes: up to `tries` more tries, a second apart, then none. */
  async close(tries = 5): Promise<void> {
    await this.flush();
    for (let i = 0; i < tries && this.next; i++) {
      this.clear();
      await new Promise<void>((done) => this.d.setTimer(done, 1000));
      await this.flush();
    }
    this.clear();
    this.next = null;
  }

  private wait(ms: number) {
    this.clear();
    this.timer = this.d.setTimer(() => void this.flush(), ms);
  }

  private clear() {
    if (this.timer !== null) this.d.clearTimer(this.timer);
    this.timer = null;
  }

  private async send(list: Pending, unloading: boolean): Promise<void> {
    const rev = (list.rev ??= Math.max(this.rev + 1, this.d.now()));
    this.rev = rev;
    let through = false;
    try {
      const init = phraseSaveInit(list.phrases, rev, unloading, list.keepalive);
      const { status } = await this.d.fetch(`/jobs/${this.jobId}/phrases`, init);
      through = status < 500 && status !== 408 && status !== 429;
    } catch {
      /* offline */
    }
    // (A newer list went meanwhile, or is about to: it has everything.)
    if (rev !== this.rev || this.next) return;
    if (through) {
      this.failed = 0;
      return;
    }
    this.next = list;
    this.wait(BACKOFF_MS[Math.min(this.failed++, BACKOFF_MS.length - 1)]);
  }
}
