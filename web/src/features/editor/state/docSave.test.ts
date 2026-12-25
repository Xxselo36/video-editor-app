import { describe, expect, it } from "vitest";
import { diffWords, editWord, hideWords, mergeWords, setBreak, type DocWord, type EditDoc } from "./doc";
import { DocSaver, PATCH_LIMIT, patchBodies, rebaseDoc, renameWords, serverIds, uniqueRev, type DocSaveState, type PatchBody } from "./docSave";

function docOf(n: number, text = (i: number) => `word${i}`): EditDoc {
  return {
    v: 2,
    language: "en",
    words: Array.from({ length: n }, (_, i) => ({
      id: `w${String(i + 1).padStart(4, "0")}`,
      text: text(i),
      start: i * 0.5,
      end: i * 0.5 + 0.4,
    })),
    clips: null,
    style: { presetId: "power", overrides: {} },
    format: { aspect: "9:16" },
    rev: 0,
  };
}

/** A fake PATCH /jobs/{id}/doc with the server's revision rule and merge. */
function fakeServer(doc: EditDoc) {
  const srv = {
    words: doc.words,
    rev: 0,
    bodies: [] as PatchBody[],
    fail: null as null | "net" | 500 | 409 | 400 | "lost",
    /** The next request never answers (and never reaches the server). */
    hold: false,
    /** Refuse an upsert of this word id (400 bad_word), like validate_word. */
    rejectId: null as string | null,
    /** What happens on the server right after it refused a rev. */
    after: null as (() => void) | null,
    inits: [] as RequestInit[],
  };
  const fetch = async (_path: string, init: RequestInit & { unloading?: boolean }) => {
    srv.inits.push(init);
    if (srv.hold) {
      srv.hold = false;
      return new Promise<Response>(() => undefined);
    }
    const body = JSON.parse(String(init.body)) as PatchBody;
    srv.bodies.push(body);
    if (srv.fail === "net") throw new TypeError("offline");
    if (srv.fail === 500) return new Response("{}", { status: 500 });
    if (srv.fail === 400) return new Response(JSON.stringify({ detail: "bad_word" }), { status: 400 });
    if (srv.fail === 409 || body.base_rev !== srv.rev || body.rev <= srv.rev) {
      const refused = new Response(JSON.stringify({ detail: "stale_rev", rev: srv.rev }), { status: 409 });
      srv.after?.();
      return refused;
    }
    if (body.words) srv.words = mergeWords(srv.words, body.words.upsert, body.words.delete);
    for (let i = 1; i < srv.words.length; i++) if (srv.words[i].start < srv.words[i - 1].start) throw new Error("words_not_monotonic");
    srv.rev = body.rev;
    if (srv.rejectId && body.words?.upsert.some((w) => w.id === srv.rejectId)) {
      // (checked before the merge: a refused patch changes nothing)
      srv.rev = body.base_rev;
      return new Response(JSON.stringify({ detail: "bad_word", id: srv.rejectId, field: "text" }), { status: 400 });
    }
    if (srv.fail === "lost") {
      // committed, but the answer never arrives (a drop, a proxy 502)
      srv.fail = null;
      throw new TypeError("connection reset");
    }
    return new Response(JSON.stringify({ rev: body.rev }), { status: 200 });
  };
  return { srv, fetch };
}

function timers() {
  const q: { fn: () => void; ms: number; id: number }[] = [];
  let n = 0;
  return {
    setTimer: (fn: () => void, ms: number) => {
      q.push({ fn, ms, id: ++n });
      return n;
    },
    clearTimer: (h: unknown) => {
      const i = q.findIndex((t) => t.id === h);
      if (i >= 0) q.splice(i, 1);
    },
    /** Run every pending timer (and what they schedule) once. */
    async tick() {
      const now = q.splice(0);
      for (const t of now) t.fn();
      for (let i = 0; i < 20; i++) await Promise.resolve();
      await new Promise((r) => setTimeout(r, 0));
    },
    get pending() {
      return q.map((t) => t.ms);
    },
  };
}

/** nextRev null: the saver's default (unique revs). */
function setup(doc = docOf(8), nextRev: ((b: number) => number) | null = (b) => b + 1) {
  const { srv, fetch } = fakeServer(doc);
  const tm = timers();
  const states: DocSaveState[] = [];
  let present = doc;
  const saver = new DocSaver(doc, 0, {
    jobId: "j1",
    fetch,
    onState: (s) => states.push(s),
    onRename: (map) => {
      present = { ...present, words: renameWords(present.words, map) };
    },
    setTimer: tm.setTimer,
    clearTimer: tm.clearTimer,
    nextRev: nextRev ?? undefined,
  });
  const edit = (op: (d: EditDoc) => EditDoc) => {
    present = op(present);
    saver.schedule(present);
  };
  return { srv, tm, states, saver, edit, get present() {
    return present;
  } };
}

describe("DocSaver", () => {
  it("debounces edits into one PATCH with the rev rule", async () => {
    const t = setup();
    t.edit((d) => editWord(d, "w0002", "two"));
    t.edit((d) => hideWords(d, ["w0003"], true));
    expect(t.tm.pending).toEqual([800]);
    expect(t.saver.status).toBe("saving");
    await t.tm.tick();
    expect(t.srv.bodies).toHaveLength(1);
    expect(t.srv.bodies[0]).toMatchObject({ base_rev: 0, rev: 1 });
    expect(t.srv.bodies[0].words!.upsert.map((w) => w.id)).toEqual(["w0002", "w0003"]);
    expect(t.srv.bodies[0].style).toBeUndefined();
    expect(t.saver.status).toBe("saved");
    expect(t.srv.words.map((w) => w.text)).toEqual(t.present.words.map((w) => w.text));
    // a second edit builds on rev 1
    t.edit((d) => setBreak(d, "w0005", true));
    await t.tm.tick();
    expect(t.srv.bodies[1]).toMatchObject({ base_rev: 1, rev: 2 });
    expect(t.srv.bodies[1].words!.upsert).toHaveLength(1);
  });

  it("409 stale_rev: conflict, autosave stops, nothing more is sent", async () => {
    const t = setup();
    t.srv.rev = 5; // another tab saved
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    expect(t.saver.status).toBe("conflict");
    t.edit((d) => editWord(d, "w0003", "three"));
    await t.tm.tick();
    await t.saver.flush();
    expect(t.saver.flushUnload()).toBe(false);
    expect(t.srv.bodies).toHaveLength(1);
    // reload: a fresh doc, saving again
    t.saver.reset(docOf(8), 5);
    expect(t.saver.status).toBe("saved");
    t.saver.schedule(editWord(docOf(8), "w0001", "one"));
    await t.tm.tick();
    expect(t.srv.bodies[1]).toMatchObject({ base_rev: 5, rev: 6 });
  });

  it("a committed PATCH whose answer was lost: the retry's 409 is our own write, not a conflict", async () => {
    const t = setup(docOf(8), null); // unique revs (the default)
    t.srv.fail = "lost";
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    expect(t.saver.status).toBe("retrying");
    const first = t.srv.bodies[0];
    t.edit((d) => editWord(d, "w0004", "four")); // typed meanwhile
    await t.tm.tick(); // the retry: same body (same rev) → 409 with that rev
    expect(t.srv.bodies[1]).toEqual(first);
    await t.tm.tick(); // then the rest
    expect(t.saver.status).toBe("saved");
    expect(t.srv.words.map((w) => w.text)).toEqual(t.present.words.map((w) => w.text));
    expect(t.srv.bodies.map((b) => b.rev > 1e15)).toEqual(t.srv.bodies.map(() => true));
  });

  it("unique revs: another tab's save on the same base is still a conflict", async () => {
    const t = setup(docOf(8), null);
    t.srv.rev = 1700000000000123; // another tab, also built on rev 0
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    expect(t.saver.status).toBe("conflict");
  });

  // A save that changes nothing isn't written: the server confirms its rev
  // and remembers in memory which stored one it stands for (backend/main.py
  // _Unwritten). Started anew, it names the stored one.
  it("unique revs also where this device's clock is behind the one that saved last", async () => {
    const ahead = (Date.now() + 3_600_000) * 1000; // saved by a phone an hour ahead
    const t = setup(docOf(8), null);
    t.srv.rev = ahead;
    t.saver.reset(t.present, ahead);
    t.edit((d) => editWord(d, "w0002", "two"));
    // another tab saved on the same rev meanwhile
    t.srv.rev = uniqueRev(ahead);
    await t.tm.tick();
    expect(t.saver.status).toBe("conflict");
    expect(new Set(Array.from({ length: 50 }, () => uniqueRev(ahead))).size).toBeGreaterThan(45);
    expect(Math.min(...Array.from({ length: 50 }, () => uniqueRev(ahead)))).toBeGreaterThan(ahead);
  });

  it("409 at a rev it had before: goes on from there, with everything changed since", async () => {
    const t = setup(docOf(8), null);
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    const stored = t.srv.rev;
    // confirmed, but not written
    t.edit((d) => editWord(d, "w0003", "three"));
    await t.tm.tick();
    expect(t.saver.status).toBe("saved");
    t.srv.rev = stored;
    t.edit((d) => editWord(d, "w0004", "four"));
    await t.tm.tick();
    expect(t.states).not.toContain("conflict");
    expect(t.saver.status).toBe("saved");
    expect(t.srv.bodies.map((b) => b.base_rev)).toEqual([0, stored, t.srv.bodies[1].rev, stored]);
    // Whatever it lacks of the saves in between goes along.
    expect(t.srv.bodies[3].words!.upsert.map((w) => w.text)).toEqual(["three", "four"]);
    expect(t.srv.words.map((w) => w.text)).toEqual(t.present.words.map((w) => w.text));
    expect(t.saver.rev).toBe(t.srv.rev);
    expect(t.saver.unacked).toEqual([]);
  });

  it("… but another tab's save in between is still a conflict, and stays as it is", async () => {
    const t = setup(docOf(8), null);
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    const stored = t.srv.rev;
    t.edit((d) => editWord(d, "w0003", "three"));
    await t.tm.tick();
    // the server back at the stored rev, and the other tab saves on it while
    // our refused save is on its way back
    t.srv.rev = stored;
    const theirs = t.srv.words.map((w) => (w.id === "w0006" ? { ...w, text: "THEIRS" } : w));
    t.srv.after = () => {
      t.srv.after = null;
      t.srv.words = theirs;
      t.srv.rev = stored + 7;
    };
    t.edit((d) => editWord(d, "w0004", "four"));
    await t.tm.tick();
    expect(t.saver.status).toBe("conflict");
    expect(t.srv.words).toEqual(theirs);
    expect(t.srv.rev).toBe(stored + 7);
    expect(t.srv.bodies).toHaveLength(4);
  });

  it("a server that names a known rev whatever is sent: a conflict in the end, no endless loop", async () => {
    const t = setup(docOf(8), null);
    t.srv.fail = 409;
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    expect(t.saver.status).toBe("conflict");
    expect(t.srv.bodies.length).toBeLessThan(6);
  });

  // A page that goes away sends once more, on what the server is known to
  // have, while a save is on the wire: one of the two is refused.
  it.each(["the save on the wire", "the page's last request"])("back on that page, %s stored first: no conflict, both edits are in", async (which) => {
    const doc = docOf(8);
    const { srv, fetch } = fakeServer(doc);
    const tm = timers();
    const states: DocSaveState[] = [];
    let go: () => void = () => undefined;
    const held = new Promise<void>((r) => (go = r));
    let n = 0;
    const saver = new DocSaver(doc, 0, {
      jobId: "j1",
      // the first request: its answer, or itself, is slow
      fetch: async (path, init) => {
        if (n++) return fetch(path, init);
        if (which === "the page's last request") await held;
        const r = await fetch(path, init);
        await held;
        return r;
      },
      onState: (s) => states.push(s),
      setTimer: tm.setTimer,
      clearTimer: tm.clearTimer,
    });
    const two = editWord(doc, "w0002", "two");
    saver.schedule(two);
    await tm.tick();
    const four = editWord(two, "w0004", "four");
    saver.schedule(four);
    expect(saver.flushUnload()).toBe(true);
    await new Promise((r) => setTimeout(r, 5));
    go();
    await new Promise((r) => setTimeout(r, 10));
    expect(states).not.toContain("conflict");
    expect(saver.status).toBe("saved");
    expect(saver.unacked).toEqual([]);
    expect(srv.words.map((w) => w.text)).toEqual(four.words.map((w) => w.text));
  });

  it("a word the server refuses is repaired once, the autosave carries on", async () => {
    const { srv, fetch } = fakeServer(docOf(6));
    const tm = timers();
    let present = docOf(6);
    const rejected: string[] = [];
    const saver: DocSaver = new DocSaver(present, 0, {
      jobId: "j1",
      fetch,
      setTimer: tm.setTimer,
      clearTimer: tm.clearTimer,
      nextRev: (b) => b + 1,
      onRejected: (id) => {
        rejected.push(id);
        present = editWord(present, id, ""); // the session's repair: an edit
        srv.rejectId = null;
        saver.schedule(present);
      },
    });
    srv.rejectId = "w0002";
    present = editWord(editWord(present, "w0002", "two"), "w0004", "four");
    saver.schedule(present);
    await tm.tick(); // refused
    expect(rejected).toEqual(["w0002"]);
    expect(saver.status).not.toBe("failed");
    await tm.tick(); // the repaired doc
    expect(saver.status).toBe("saved");
    expect(srv.words.map((w) => w.text)).toEqual(present.words.map((w) => w.text));
    expect(srv.words.map((w) => w.text)).toContain("four");
  });

  it("a word refused again after its repair: failed, no endless loop", async () => {
    const { srv, fetch } = fakeServer(docOf(4));
    const tm = timers();
    let present = docOf(4);
    let calls = 0;
    const saver: DocSaver = new DocSaver(present, 0, {
      jobId: "j1",
      fetch,
      setTimer: tm.setTimer,
      clearTimer: tm.clearTimer,
      nextRev: (b) => b + 1,
      onRejected: () => {
        calls++;
        saver.schedule(present); // a "repair" the server still refuses
      },
    });
    srv.rejectId = "w0002";
    present = editWord(present, "w0002", "two");
    saver.schedule(present);
    await tm.tick();
    await tm.tick();
    await tm.tick();
    expect(calls).toBe(1);
    expect(saver.status).toBe("failed");
  });

  it("close(): retries a transient failure, then stops — no orphaned retries afterwards", async () => {
    const t = setup();
    t.srv.fail = 500;
    t.edit((d) => editWord(d, "w0002", "two"));
    let closed = false;
    const done = t.saver.close(2).then(() => (closed = true));
    for (let i = 0; i < 10 && !closed; i++) await t.tm.tick();
    await done;
    expect(t.saver.status).toBe("retrying"); // never got through
    const sent = t.srv.bodies.length;
    expect(sent).toBeGreaterThanOrEqual(2);
    expect(t.tm.pending).toEqual([]);
    // later edits and timers do nothing
    t.srv.fail = null;
    t.edit((d) => editWord(d, "w0003", "three"));
    await t.tm.tick();
    expect(t.srv.bodies.length).toBe(sent);
  });

  it("close(): a successful flush stops at once", async () => {
    const t = setup();
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.saver.close();
    expect(t.srv.rev).toBe(1);
    expect(t.tm.pending).toEqual([]);
  });

  it("network error: retrying with backoff, then saved", async () => {
    const t = setup();
    t.srv.fail = "net";
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    expect(t.saver.status).toBe("retrying");
    expect(t.tm.pending).toEqual([1000]);
    await t.tm.tick();
    expect(t.tm.pending).toEqual([2000]);
    t.srv.fail = null;
    await t.tm.tick();
    expect(t.saver.status).toBe("saved");
    expect(t.srv.rev).toBe(1);
  });

  it("unacked: a request whose answer never came stays (it may be stored); answered, refused or refused as a conflict, it goes", async () => {
    const t = setup(docOf(8), null);
    t.srv.fail = "net";
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    expect(t.saver.status).toBe("retrying");
    expect(t.saver.unacked.map((b) => b.rev)).toEqual([t.srv.bodies[0].rev]);
    t.srv.fail = null;
    await t.tm.tick();
    expect(t.saver.status).toBe("saved");
    expect(t.saver.unacked).toEqual([]);
    t.srv.fail = 400;
    t.edit((d) => editWord(d, "w0003", "three"));
    await t.tm.tick();
    expect(t.saver.status).toBe("failed");
    expect(t.saver.unacked).toEqual([]);
    const c = setup();
    c.srv.rev = 5; // another tab saved
    c.edit((d) => editWord(d, "w0002", "two"));
    await c.tm.tick();
    expect(c.saver.status).toBe("conflict");
    expect(c.saver.unacked).toEqual([]);
  });

  it("other refusals: failed; Retry (flush) sends again", async () => {
    const t = setup();
    t.srv.fail = 400;
    t.edit((d) => editWord(d, "w0002", "two"));
    await t.tm.tick();
    expect(t.saver.status).toBe("failed");
    t.srv.fail = null;
    await t.saver.flush();
    expect(t.saver.status).toBe("saved");
  });

  it("unload: one keepalive PATCH under 64 KB carrying everything the server is known not to have", async () => {
    const t = setup();
    t.srv.hold = true; // the debounced PATCH never leaves the page (aborted on unload)
    t.edit((d) => editWord(d, "w0002", "two"));
    void t.tm.tick();
    for (let i = 0; i < 5; i++) await Promise.resolve();
    t.edit((d) => editWord(d, "w0004", "four"));
    expect(t.saver.flushUnload()).toBe(true);
    await new Promise((r) => setTimeout(r, 10));
    const last = t.srv.inits[t.srv.inits.length - 1];
    expect(last.keepalive).toBe(true);
    expect(new TextEncoder().encode(String(last.body)).length).toBeLessThan(64 * 1024);
    const body = t.srv.bodies[t.srv.bodies.length - 1];
    expect(body).toMatchObject({ base_rev: 0, rev: 1 });
    expect(body.words!.upsert.map((w) => w.id)).toEqual(["w0002", "w0004"]);
    // both edits reached the server although the in-flight one never did
    expect(t.srv.rev).toBe(1);
    expect(t.srv.words.map((w) => w.text)).toEqual(t.present.words.map((w) => w.text));
  });

  it("hidden (iOS app switch, no pagehide): the pending edit goes at once; after one in flight, no false conflict (save-4)", async () => {
    const t = setup();
    t.edit((d) => editWord(d, "w0002", "two"));
    expect(t.srv.bodies).toHaveLength(0);
    t.saver.flushHidden();
    await new Promise((r) => setTimeout(r, 10));
    expect(t.srv.bodies).toHaveLength(1);
    expect(t.srv.inits[0].keepalive).toBe(true);
    expect(t.tm.pending).toEqual([]);
    expect(t.saver.status).toBe("saved");
    // the next edit, the page hidden while a save is on the wire
    t.edit((d) => editWord(d, "w0003", "three"));
    void t.tm.tick();
    t.edit((d) => editWord(d, "w0004", "four"));
    t.saver.flushHidden();
    await new Promise((r) => setTimeout(r, 10));
    expect(t.saver.status).toBe("saved");
    expect(t.srv.words.map((w) => w.text)).toEqual(t.present.words.map((w) => w.text));
  });

  it("unload right after the debounce fired: no double send", async () => {
    const t = setup();
    t.edit((d) => editWord(d, "w0002", "two"));
    void t.tm.tick();
    expect(t.saver.flushUnload()).toBe(true);
    await new Promise((r) => setTimeout(r, 10));
    expect(t.srv.bodies).toHaveLength(1);
    expect(t.saver.status).toBe("saved");
  });

  it("a big change goes as several PATCHes, each under the limit", async () => {
    const big = docOf(3000, (i) => `w${i}`);
    const t = setup(big);
    t.edit((d) => ({ ...d, words: d.words.map((w) => ({ ...w, text: `${w.text}-edited-text` })) }));
    await t.tm.tick();
    expect(t.srv.bodies.length).toBeGreaterThan(1);
    for (const b of t.srv.bodies) expect(new TextEncoder().encode(JSON.stringify(b)).length).toBeLessThan(PATCH_LIMIT);
    expect(t.srv.bodies.map((b) => b.rev)).toEqual(t.srv.bodies.map((_, i) => i + 1));
    expect(t.srv.words.map((w) => w.text)).toEqual(t.present.words.map((w) => w.text));
    expect(t.saver.status).toBe("saved");
  });

  it("style and format changes are sent alone", () => {
    const d = docOf(3);
    const s = { words: d.words, style: d.style, format: d.format, rev: 0 };
    expect(patchBodies(s, { ...d, style: { presetId: "mega", overrides: {} } })).toEqual([{ style: { presetId: "mega", overrides: {} } }]);
    expect(patchBodies(s, d)).toEqual([]);
  });
});

describe("serverIds: the server's merge puts every word where the editor has it", () => {
  it("random edit sequences (orphaned splits, long chains) stay in order", () => {
    let seed = 3;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff), seed / 0x7fffffff);
    const vocab = ["a", "bb", "ccc", "the", "x.", "Why?", "ok"];
    for (let round = 0; round < 400; round++) {
      const d0 = docOf(10, (i) => vocab[i % vocab.length]);
      let d = d0;
      const pool = new Set<string>();
      for (let k = 0; k < 12; k++) {
        if (!d.words.length) break;
        const i = Math.floor(rnd() * d.words.length);
        const n = Math.floor(rnd() * 4);
        const text = Array.from({ length: n }, () => vocab[Math.floor(rnd() * vocab.length)]).join(" ");
        const kind = rnd();
        if (kind < 0.75) d = editWord(d, d.words[i].id, text, pool);
        else if (kind < 0.9) d = hideWords(d, [d.words[i].id], true);
        else d = setBreak(d, d.words[i].id, true);
      }
      const map = serverIds(d0.words, d.words, pool);
      const words = renameWords(d.words, map);
      for (const w of words) expect(w.id.length).toBeLessThanOrEqual(40);
      expect(new Set(words.map((w) => w.id)).size).toBe(words.length);
      const p = diffWords(d0.words, words);
      const merged = mergeWords(d0.words, p.upsert, p.delete);
      expect(merged.map((w: DocWord) => w.id), `round ${round}`).toEqual(words.map((w) => w.id));
    }
  });

  it("keeps ids that are already right", () => {
    const d0 = docOf(3);
    const d = editWord(d0, "w0002", "two more");
    expect(serverIds(d0.words, d.words).size).toBe(0);
  });
});

describe("rebaseDoc: this device's unsaved edits on top of another device's newer doc (round 3)", () => {
  const base = docOf(6);
  const text = (d: EditDoc) => d.words.map((w) => `${w.id}:${w.text}`);

  it("both edits stay: ours where we changed, theirs elsewhere; our deletes go", () => {
    const mine = { ...base, words: base.words.filter((w) => w.id !== "w0005").map((w) => (w.id === "w0002" ? { ...w, text: "MINE" } : w)) };
    const theirs = { ...base, rev: 9, words: base.words.map((w) => (w.id === "w0004" ? { ...w, text: "THEIRS" } : w)) };
    const out = rebaseDoc(base, mine, theirs);
    expect(text(out)).toEqual(["w0001:word0", "w0002:MINE", "w0003:word2", "w0004:THEIRS", "w0006:word5"]);
    expect(out.rev).toBe(9);
  });

  it("the same word edited on both: ours (the newest edit on this screen) wins", () => {
    const mine = { ...base, words: base.words.map((w) => (w.id === "w0003" ? { ...w, text: "mine" } : w)) };
    const theirs = { ...base, words: base.words.map((w) => (w.id === "w0003" ? { ...w, text: "theirs" } : w)) };
    expect(rebaseDoc(base, mine, theirs).words[2].text).toBe("mine");
  });

  it("a word both added under the same new id: both stay (ours gets a new id)", () => {
    const add = (d: EditDoc, t: string) => ({ ...d, words: [...d.words.slice(0, 2), { id: "w0002.1", text: t, start: 0.9, end: 0.95 }, ...d.words.slice(2)] });
    const pool = new Set<string>();
    const out = rebaseDoc(base, add(base, "ours"), add(base, "theirs"), pool);
    const texts = out.words.slice(1, 4).map((w) => w.text);
    expect(texts).toContain("ours");
    expect(texts).toContain("theirs");
    const ours = out.words.find((w) => w.text === "ours")!;
    expect(ours.id).not.toBe("w0002.1");
    expect(pool.has(ours.id)).toBe(true);
    expect(new Set(out.words.map((w) => w.id)).size).toBe(out.words.length);
  });

  it("style / format: ours where we changed them, else theirs", () => {
    const mine = { ...base, style: { presetId: "clean", overrides: {} } };
    const theirs = { ...base, format: { aspect: "16:9" } as EditDoc["format"] };
    const out = rebaseDoc(base, mine, theirs);
    expect(out.style.presetId).toBe("clean");
    expect(out.format).toEqual({ aspect: "16:9" });
    expect(rebaseDoc(base, base, { ...base, style: { presetId: "bold", overrides: {} } }).style.presetId).toBe("bold");
  });

  it("nothing unsaved here: theirs as it is", () => {
    const theirs = { ...base, words: base.words.map((w, i) => (i === 0 ? { ...w, text: "x" } : w)) };
    expect(rebaseDoc(base, base, theirs)).toEqual(theirs);
  });
});
