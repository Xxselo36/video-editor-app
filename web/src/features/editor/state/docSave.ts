/**
 * Autosave of the edit document (UX8): PATCH /jobs/{id}/doc, debounced
 * 800 ms, with the doc's revision rule (backend/doc.py apply_patch):
 * base_rev = the rev the server has, rev = a newer one. The client picks
 * revs that are unique to the request (microseconds since 1970 plus a
 * random part, see uniqueRev), so a 409 stale_rev whose server rev is
 * the rev we sent can only mean OUR write committed and its answer was
 * lost: a retry resends the identical body, and that 409 counts as the
 * success it is (no false "changed in another tab").
 *
 * - Only what changed is sent (diffWords: upserts + deletes, style and
 *   format when they changed). A body stays under PATCH_LIMIT: a bigger
 *   change (a replace-all over a long transcript) goes as several
 *   PATCHes in a row, each a valid doc on its own.
 * - Unload (pagehide): everything the server is not known to have goes
 *   at once with keepalive (the browser's keepalive budget is 64 KB;
 *   review D4), on the last acknowledged rev — never on the assumed
 *   result of a request still in flight.
 * - 409 stale_rev at a rev this saver knows (one it had, or its own
 *   request's): nobody else saved. The server confirms a save that changes
 *   nothing without writing it, and names the stored rev again once it was
 *   started anew. The save goes on from there (goOnFrom), as the
 *   timeline's does (session/timelineSave.ts).
 * - 409 stale_rev at any other (another tab or device saved): state
 *   "conflict", the autosave stops and the local doc stays as it is until
 *   the editor reloads it (review F3) — nothing is overwritten silently.
 * - Network errors and 5xx: "retrying" with backoff (and at once when
 *   the browser is back online); other refusals: "failed".
 * - What the server isn't known to have (known, local and the requests
 *   whose answer never came, unacked) is what the editor's session keeps
 *   on the device when a save doesn't get through (session/unsavedDoc.ts).
 *
 * Framework-free (fetch and timers injected) so it is unit-tested; the
 * editor's useDocSession wires it to the store.
 */
import { renameCaptionKeys } from "@/features/captions-ui/adjusted";
import { diffWords, mergeWords, type DocFormat, type DocStyle, type DocWord, type EditDoc } from "./doc";

/** Bytes per PATCH body: under the server's 64 KB and the keepalive budget. */
export const PATCH_LIMIT = 60_000;
export const DEBOUNCE_MS = 800;
const BACKOFF_MS = [1000, 2000, 5000, 10_000, 20_000];
/** So many of the states the server had are kept (goOnFrom), … */
const PAST_MAX = 20;
/** … and a save goes on from one of them this often in a row. */
const GO_ON_MAX = 3;

export type DocSaveState = "saved" | "saving" | "retrying" | "failed" | "conflict";

type Saved = { words: DocWord[]; style: DocStyle; format: DocFormat; rev: number };

export type PatchBody = {
  base_rev: number;
  rev: number;
  style?: DocStyle;
  format?: DocFormat;
  words?: { upsert: DocWord[]; delete: string[] };
};

export type DocSaverDeps = {
  jobId: string;
  /** apiFetch-like. */
  fetch: (path: string, init: RequestInit & { unloading?: boolean }) => Promise<Response>;
  onState?: (s: DocSaveState) => void;
  /** Every request promise (lib/pendingSaves trackSave). */
  track?: (p: Promise<unknown>) => void;
  /** New ids were given to unsaved words (serverIds): rename them in the editor. */
  onRename?: (map: Map<string, string>) => void;
  /**
   * The server refused a word (400 bad_word, e.g. a limit the client
   * missed): repair it in the editor (an edit, which schedules a save).
   * Each word gets one repair; a second refusal of it is "failed".
   */
  onRejected?: (wordId: string) => void;
  /** Every word id the editor made (doc.ts IdPool). */
  pool?: Set<string>;
  /** The rev for a PATCH on `base` (default uniqueRev). */
  nextRev?: (base: number) => number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (h: unknown) => void;
  debounceMs?: number;
};

/** A rev newer than `base` that no other tab or request picks: µs since
 *  1970 plus a random part (exact in a double; also a timestamp, which
 *  the v1 /phrases reconcile compares with, see reconcile.ts). `base` may
 *  come from a device whose clock is ahead of this one's: then up to a
 *  second after it, by chance, too - two tabs would pick the same next one. */
export function uniqueRev(base: number): number {
  return Math.max(Math.floor(base) + 1 + Math.floor(Math.random() * 1_000_000), Date.now() * 1000 + Math.floor(Math.random() * 1000));
}

const sizeOf = (v: unknown) => new TextEncoder().encode(JSON.stringify(v)).length;

/**
 * The PATCH bodies that bring the server from `base` to `next`, each
 * under `limit` bytes (revs filled in by the caller).
 */
export function patchBodies(base: Saved, next: EditDoc, limit = PATCH_LIMIT): Omit<PatchBody, "base_rev" | "rev">[] {
  const head: Omit<PatchBody, "base_rev" | "rev"> = {};
  if (JSON.stringify(next.style) !== JSON.stringify(base.style)) head.style = next.style;
  if (JSON.stringify(next.format) !== JSON.stringify(base.format)) head.format = next.format;
  const { upsert, delete: del } = diffWords(base.words, next.words);
  if (!upsert.length && !del.length) return head.style || head.format ? [head] : [];
  const out: Omit<PatchBody, "base_rev" | "rev">[] = [];
  const room = limit - 200; // revs and keys
  let cur = { ...head, words: { upsert: [] as DocWord[], delete: [] as string[] } };
  let size = sizeOf(head);
  const push = () => {
    out.push(cur);
    cur = { words: { upsert: [], delete: [] } };
    size = 0;
  };
  for (const id of del) {
    const n = sizeOf(id) + 1;
    if (size + n > room && (cur.words.delete.length || cur.words.upsert.length)) push();
    cur.words.delete.push(id);
    size += n;
  }
  for (const w of upsert) {
    const n = sizeOf(w) + 1;
    if (size + n > room && (cur.words.delete.length || cur.words.upsert.length)) push();
    cur.words.upsert.push(w);
    size += n;
  }
  if (cur.words.delete.length || cur.words.upsert.length) out.push(cur);
  return out;
}

const MAX_ID = 40; // backend/doc.py _WORD_ID

/**
 * New ids for the words the server doesn't have yet, so its merge
 * (mergeWords: a new "<parent>.<k>" goes right after its parent, other
 * new words by start) puts them exactly where they are here: each one
 * becomes a child of the nearest word before it that the server has
 * (the first such word for words in front of all of them). A word that
 * already is such a child keeps its id. Without this, a word whose
 * parent was deleted meanwhile, or a long chain of splits, could land
 * elsewhere (and break the server's start order) or outgrow the id
 * limit. Returns old id → new id (empty: nothing to rename).
 */
export function serverIds(
  saved: readonly DocWord[],
  latest: readonly DocWord[],
  pool?: Set<string>,
): Map<string, string> {
  const onServer = new Set(saved.map((w) => w.id));
  // pool: every id this editor made (undo may bring one back)
  const taken = pool ?? new Set<string>();
  for (const id of onServer) taken.add(id);
  for (const w of latest) taken.add(w.id);
  const firstOld = latest.find((w) => onServer.has(w.id))?.id ?? null;
  const out = new Map<string, string>();
  let anchor: string | null = null;
  let free = 0;
  const fresh = (base: string) => {
    let k = 1;
    while (taken.has(`${base}.${k}`)) k++;
    const id = `${base}.${k}`;
    taken.add(id);
    return id;
  };
  for (const w of latest) {
    if (onServer.has(w.id)) {
      anchor = w.id;
      continue;
    }
    const parent = anchor ?? firstOld;
    const dot = w.id.lastIndexOf(".");
    const mine = dot >= 0 ? w.id.slice(0, dot) : null;
    if (parent !== null && mine === parent && w.id.length <= MAX_ID) continue;
    let id: string;
    if (parent !== null && parent.length + 6 <= MAX_ID) id = fresh(parent);
    else {
      // no word the server has (or too long an id): placed by its start
      do id = `n${(free++).toString(36)}`;
      while (taken.has(id));
      taken.add(id);
    }
    out.set(w.id, id);
  }
  return out;
}

export function renameWords(words: readonly DocWord[], map: ReadonlyMap<string, string>): DocWord[] {
  if (!map.size) return words as DocWord[];
  return words.map((w) => (map.has(w.id) ? { ...w, id: map.get(w.id)! } : w));
}

/**
 * This device's unsaved changes (from `base`, what the server was known to
 * have, to `mine`) on top of a newer doc another tab or device saved
 * (`theirs`), round 3: word by word, what this device changed or added
 * wins and what it deleted goes; every other word is theirs. Style and
 * format are this device's where it changed them, else theirs. A word
 * this device added under an id the other device used for a word of its
 * own gets a new id (both stay). Nothing typed here is lost; nothing of
 * theirs this device didn't touch is replaced. `pool`: ids in use (the
 * new ones join it).
 */
export function rebaseDoc(
  base: Pick<EditDoc, "words" | "style" | "format">,
  mine: EditDoc,
  theirs: EditDoc,
  pool?: Set<string>,
): EditDoc {
  const { upsert, delete: del } = diffWords(base.words, mine.words);
  const inBase = new Set(base.words.map((w) => w.id));
  const theirsById = new Map(theirs.words.map((w) => [w.id, w]));
  const taken = new Set<string>([...(pool ?? []), ...inBase, ...theirsById.keys(), ...mine.words.map((w) => w.id)]);
  const rename = new Map<string, string>();
  for (const w of upsert) {
    const t = theirsById.get(w.id);
    if (inBase.has(w.id) || !t || JSON.stringify(t) === JSON.stringify(w)) continue;
    const dot = w.id.lastIndexOf(".");
    const parent = dot >= 0 ? w.id.slice(0, dot) : w.id;
    let id = "";
    for (let k = 1; !id || taken.has(id); k++) id = parent.length + 6 <= MAX_ID ? `${parent}.${k}` : `n${k.toString(36)}`;
    taken.add(id);
    pool?.add(id);
    rename.set(w.id, id);
  }
  const ups = upsert.map((w) => (rename.has(w.id) ? { ...w, id: rename.get(w.id)! } : w));
  const changed = (a: unknown, b: unknown) => JSON.stringify(a) !== JSON.stringify(b);
  const style = changed(mine.style, base.style) ? renameCaptionKeys(mine.style, rename) : theirs.style;
  return {
    ...theirs,
    words: mergeWords(theirs.words, ups, del),
    style,
    format: changed(mine.format, base.format) ? mine.format : theirs.format,
  };
}

/** The server's doc after a body (what it stores; see mergeWords). */
function after(base: Saved, body: PatchBody): Saved {
  return {
    words: body.words ? mergeWords(base.words, body.words.upsert, body.words.delete) : base.words,
    style: body.style ?? base.style,
    format: body.format ?? base.format,
    rev: body.rev,
  };
}

export class DocSaver {
  private saved: Saved;
  /** What the server had before that, the newest last … */
  private past: Saved[] = [];
  /** … and how often in a row a save went on from there (goOnFrom). */
  private wentOn = 0;
  private latest: EditDoc;
  private timer: unknown = null;
  private inflight: { body: PatchBody; done: Promise<void> } | null = null;
  private attempt = 0;
  private state: DocSaveState = "saved";
  private stopped = false;
  private chain: Promise<void> = Promise.resolve();
  /** A body whose answer never came: resent as it is (same rev). */
  private retryBody: PatchBody | null = null;
  /** Bodies sent without an answer yet, or whose answer never came: the
   *  server may have stored them (unacked). */
  private sent = new Set<PatchBody>();
  /** Words the server refused once (onRejected). */
  private rejected = new Set<string>();
  private readonly d: Required<Omit<DocSaverDeps, "onState" | "track" | "onRename" | "pool" | "onRejected">> &
    Pick<DocSaverDeps, "onState" | "track" | "onRename" | "pool" | "onRejected">;

  constructor(doc: EditDoc, rev: number, deps: DocSaverDeps) {
    this.saved = { words: doc.words, style: doc.style, format: doc.format, rev };
    this.latest = doc;
    this.d = {
      ...deps,
      debounceMs: deps.debounceMs ?? DEBOUNCE_MS,
      nextRev: deps.nextRev ?? uniqueRev,
      setTimer: deps.setTimer ?? ((fn, ms) => setTimeout(fn, ms)),
      clearTimer: deps.clearTimer ?? ((h) => clearTimeout(h as ReturnType<typeof setTimeout>)),
    };
  }

  get status(): DocSaveState {
    return this.state;
  }
  get rev(): number {
    return this.saved.rev;
  }
  /** What the server is known to have: the base of this device's unsaved changes. */
  get known(): Readonly<Saved> {
    return this.saved;
  }
  /** The doc as this device has it (unsaved changes included). */
  get local(): EditDoc {
    return this.latest;
  }
  /** Something not yet acknowledged by the server. */
  get dirty(): boolean {
    return this.inflight !== null || patchBodies(this.saved, this.latest).length > 0;
  }
  /** Requests sent whose answer never came: the server may be at one of
   *  their revs (the device copy, session/unsavedDoc.ts). */
  get unacked(): readonly PatchBody[] {
    return [...this.sent];
  }
  /** Revs the server had before `rev`: it may name one of them again (module doc). */
  get before(): readonly number[] {
    return this.past.map((s) => s.rev);
  }

  /**
   * The server refused a request, it is at `rev`. True where this saver
   * knows what it has there: with the next request everything changed since
   * goes on top of that. False: another tab or device saved, and only a
   * reload tells what (or the server names that rev whatever is sent).
   */
  goOnFrom(rev: number | null): boolean {
    const had = (r: number | null) => [this.saved, ...this.past].find((s) => s.rev === r);
    const ours = [...this.sent].find((b) => b.rev === rev);
    const base = ours && had(ours.base_rev);
    const at = had(rev) ?? (base && after(base, ours));
    if (!at || this.wentOn >= GO_ON_MAX) return false;
    this.wentOn++;
    this.has(at);
    return true;
  }

  /** The server is known to have `s`. */
  private has(s: Saved) {
    if (s.rev !== this.saved.rev) this.past = [...this.past.filter((p) => p.rev !== s.rev), this.saved].slice(-PAST_MAX);
    this.saved = s;
  }

  private set(s: DocSaveState) {
    if (s === this.state) return;
    this.state = s;
    this.d.onState?.(s);
  }

  /** The doc changed: save it after the debounce. */
  schedule(doc: EditDoc): void {
    this.latest = doc;
    if (this.stopped || this.state === "conflict" || this.state === "failed") return;
    this.clear();
    this.timer = this.d.setTimer(() => {
      this.timer = null;
      void this.run();
    }, this.d.debounceMs);
    if (this.state === "saved") this.set("saving");
  }

  /** Send now (leaving the editor, back online, Retry). */
  flush(): Promise<void> {
    this.clear();
    if (this.state === "conflict" || this.stopped) return Promise.resolve();
    if (this.state === "failed") this.set("saving");
    this.attempt = 0;
    return this.run();
  }

  /**
   * Send what's pending and say whether the server has all of it now
   * (an export reads the doc: UT5 review 14). A transient failure gets
   * `tries - 1` more immediate tries; a conflict or a refusal is false.
   */
  async settle(tries = 2): Promise<boolean> {
    for (let i = 0; i < tries; i++) {
      await this.flush();
      if (this.state === "saved" && !this.dirty) return true;
      if (this.state === "conflict" || this.stopped) return false;
    }
    return this.state === "saved" && !this.dirty;
  }

  /**
   * The page is going away: the pending change in ONE keepalive request
   * (on top of a request still in flight). True when something was sent.
   */
  flushUnload(): boolean {
    this.clear();
    if (this.state === "conflict" || this.stopped) return false;
    const prev = this.inflight;
    // Built on what the server is KNOWN to have, so it carries the
    // in-flight change too: that ordinary fetch may never leave the page
    // (aborted on unload, still waiting for an auth token). If it did
    // commit first, this request gets a 409 and only the last edit is
    // lost — not both.
    const base = this.saved;
    this.normalize(base);
    const bodies = patchBodies(base, this.latest);
    if (!bodies.length) return false;
    const body: PatchBody = { ...bodies[0], base_rev: base.rev, rev: this.d.nextRev(base.rev) };
    const text = JSON.stringify(body);
    this.sent.add(body);
    const res = this.request(text, new TextEncoder().encode(text).length < PATCH_LIMIT);
    // Its answer is applied after the one in flight (page restored from
    // the back/forward cache: the autosave carries on from there).
    const done = (prev ? prev.done : Promise.resolve()).then(() => this.handle(body, res));
    this.inflight = { body, done };
    this.chain = this.chain.then(() => done).catch(() => undefined);
    this.d.track?.(done);
    return true;
  }

  /**
   * The page went to the background (iPhone Safari: an app switch or the
   * lock screen fire no pagehide, timers freeze, and a hidden tab may be
   * discarded): what is pending goes now instead of after the debounce.
   * With nothing on the wire, as one keepalive request (flushUnload);
   * with a request in flight or waiting for its retry, after it as usual
   * — a keepalive built on the known rev would read as a conflict once
   * that one commits (the page stays alive here, unlike an unload).
   */
  flushHidden(): void {
    if (this.inflight || this.retryBody) void this.flush();
    // the autosave carries on from its answer ("saved" once it is in)
    else if (this.flushUnload()) void this.run();
  }

  /**
   * A request that changes the server's doc itself (POST /jobs/{id}/
   * transcribe-span), in line with the PATCHes: it runs once everything
   * sent before has its answer, and nothing is sent while it runs.
   * `fn` gets the rev the server is known to have and calls `adopt`
   * with what the server did. null without running it (a conflict, a
   * refusal, stopped). A PATCH waiting for its retry (its answer never
   * came: the server may already be past the known rev) is sent first;
   * while it still doesn't get through, "busy" without running `fn` —
   * built on the old rev it would read as a conflict (try later).
   */
  exclusive<T>(fn: (baseRev: number) => Promise<T>): Promise<T | null | "busy"> {
    const blocked = () => this.stopped || this.state === "conflict" || this.state === "failed";
    const run = this.chain.then(async (): Promise<T | null | "busy"> => {
      if (this.inflight) {
        const out = this.inflight;
        await out.done;
        if (this.inflight === out) this.inflight = null;
      }
      if (blocked()) return null;
      if (this.retryBody) {
        // its backoff timer goes: we hold the line, so send it now
        this.clear();
        await this.drain();
        if (blocked()) return null;
        if (this.retryBody || this.state === "retrying") return "busy";
      }
      return fn(this.saved.rev);
    });
    this.chain = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }

  /**
   * Words the server merged into its doc (inside `exclusive`): the
   * known server state gets them — and `rev`, when the change was made
   * on that state (else the next PATCH tells: 409) — and so does the
   * local doc (the editor's store adds them too: DocStore.addWords).
   */
  adopt(words: readonly DocWord[], rev: number | null): void {
    if (rev !== null) {
      this.has({ ...this.saved, words: mergeWords(this.saved.words, words, []), rev });
      this.wentOn = 0;
    }
    const have = new Set(this.latest.words.map((w) => w.id));
    const fresh = words.filter((w) => !have.has(w.id));
    if (fresh.length) this.latest = { ...this.latest, words: mergeWords(this.latest.words, fresh, []) };
  }

  /** A fresh doc from the server (reload after a conflict). */
  reset(doc: EditDoc, rev: number): void {
    this.clear();
    this.saved = { words: doc.words, style: doc.style, format: doc.format, rev };
    this.past = [];
    this.wentOn = 0;
    this.latest = doc;
    this.attempt = 0;
    this.retryBody = null;
    this.sent.clear();
    this.set("saved");
  }

  stop(): void {
    this.stopped = true;
    this.clear();
  }

  /**
   * The editor closes (in-app navigation): send what's pending, retry a
   * transient failure up to `tries` more times (1 s apart), then stop for good — no
   * orphaned background retries racing the next session on the job.
   * Track the returned promise (pendingSaves), so re-entry waits for it.
   */
  async close(tries = 5): Promise<void> {
    await this.flush();
    for (let i = 0; i < tries && this.state === "retrying" && !this.stopped; i++) {
      this.clear();
      await new Promise<void>((resolve) => {
        this.timer = this.d.setTimer(() => {
          this.timer = null;
          resolve();
        }, 1000);
      });
      await this.flush();
    }
    this.stop();
  }

  private clear() {
    if (this.timer !== null) this.d.clearTimer(this.timer);
    this.timer = null;
  }

  /** Unsaved words get ids the server's merge places right (serverIds). */
  private normalize(base: Saved) {
    const map = serverIds(base.words, this.latest.words, this.d.pool);
    if (!map.size) return;
    this.latest = {
      ...this.latest,
      words: renameWords(this.latest.words, map),
      style: renameCaptionKeys(this.latest.style, map), // UT5: overrides.captions keys
    };
    this.d.onRename?.(map);
  }

  /** Runs drain() after any drain already running (one request at a time). */
  private run(): Promise<void> {
    const next = this.chain.then(() => this.drain());
    this.chain = next.catch(() => undefined);
    return next;
  }

  private async drain(): Promise<void> {
    for (;;) {
      if (this.stopped || this.state === "conflict" || this.state === "failed") return;
      // A debounce or a retry is pending: it runs drain again.
      if (this.timer !== null) return;
      if (this.inflight) {
        // an unload flush is out: build on its answer
        const out = this.inflight;
        await out.done;
        if (this.inflight === out) this.inflight = null;
        continue;
      }
      let body = this.retryBody;
      if (!body) {
        this.normalize(this.saved);
        const bodies = patchBodies(this.saved, this.latest);
        if (!bodies.length) {
          this.set("saved");
          return;
        }
        body = { ...bodies[0], base_rev: this.saved.rev, rev: this.d.nextRev(this.saved.rev) };
      }
      if (this.state === "saved") this.set("saving");
      this.sent.add(body);
      const done = this.handle(body, this.request(JSON.stringify(body), false));
      this.inflight = { body, done };
      this.d.track?.(done);
      await done;
      if (this.inflight?.done !== done) return; // an unload flush went after it
      this.inflight = null;
      if (this.state === "retrying") return;
    }
  }

  private request(text: string, unloading: boolean): Promise<Response> {
    return this.d.fetch(`/jobs/${this.d.jobId}/doc`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: text,
      ...(unloading ? { keepalive: true, unloading: true } : {}),
    });
  }

  /** Applies the answer to a PATCH of `body`. */
  private async handle(body: PatchBody, res: Promise<Response>): Promise<void> {
    let r: Response;
    try {
      r = await res;
    } catch {
      this.retryLater(body);
      return;
    }
    const answered = () => {
      this.sent.delete(body);
      if (this.retryBody === body) this.retryBody = null;
      this.attempt = 0;
      if (this.state === "retrying") this.set("saving");
    };
    const ok = () => {
      this.has(after(this.saved, body));
      this.wentOn = 0;
      answered();
    };
    if (r.ok) {
      ok();
      return;
    }
    let code: string | null = null;
    let serverRev: number | null = null;
    let wordId: string | null = null;
    try {
      const j = (await r.json()) as { detail?: unknown; rev?: unknown; id?: unknown };
      code = typeof j.detail === "string" ? j.detail : null;
      serverRev = typeof j.rev === "number" ? j.rev : null;
      wordId = typeof j.id === "string" ? j.id : null;
    } catch {
      /* no body */
    }
    if (r.status === 409 && code === "stale_rev") {
      // The server is at the rev only this request could have set: our
      // own write committed and its answer was lost.
      if (serverRev === body.rev) {
        ok();
        return;
      }
      answered();
      if (this.goOnFrom(serverRev)) {
        // (a request of the page going away has no drain that goes on)
        void this.run();
        return;
      }
      this.clear();
      this.set("conflict");
      return;
    }
    if (r.status >= 500 || r.status === 408 || r.status === 429) {
      this.retryLater(body);
      return;
    }
    // refused: not stored
    this.sent.delete(body);
    if (this.retryBody === body) this.retryBody = null;
    if (r.status === 400 && code === "bad_word" && wordId && this.d.onRejected && !this.rejected.has(wordId)) {
      // Don't wedge the autosave on one word: repair it and carry on.
      this.rejected.add(wordId);
      this.d.onRejected(wordId);
      return;
    }
    this.clear();
    this.set("failed");
  }

  /** The answer to `body` is unknown (it may have committed): send it again as it is. */
  private retryLater(body: PatchBody) {
    this.retryBody = body;
    this.set("retrying");
    const ms = BACKOFF_MS[Math.min(this.attempt, BACKOFF_MS.length - 1)];
    this.attempt++;
    this.clear();
    this.timer = this.d.setTimer(() => {
      this.timer = null;
      void this.run();
    }, ms);
  }
}
