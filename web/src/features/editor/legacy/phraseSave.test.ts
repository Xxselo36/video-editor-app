import { describe, expect, it } from "vitest";
import type { Phrase } from "./buildPhrases";
import { PhraseSaver, phraseSaveInit } from "./phraseSave";

const P = (text: string) => ({ start: 0, end: 1, original_start: 0, original_end: 1, text, confidence: 1 });

describe("phrase save request", () => {
  it("keepalive only while unloading and under 60 000 bytes (v1, unchanged)", () => {
    expect(phraseSaveInit([P("a")], 1, true).keepalive).toBe(true);
    expect(phraseSaveInit([P("a")], 1, false).keepalive).toBe(false);
    const big = Array.from({ length: 700 }, () => P("x".repeat(80)));
    expect(phraseSaveInit(big, 1, true).keepalive).toBe(false);
  });

  it("v2 with an edit doc: never keepalive, the doc PATCH keeps the 64 KiB budget", () => {
    const init = phraseSaveInit([P("a")], 1, true, false);
    expect(init.keepalive).toBe(false);
    expect(init.unloading).toBe(true);
    expect(JSON.parse(init.body)).toEqual({ phrases: [P("a")], rev: 1 });
  });
});

/** Timers and answers by hand. */
function setup(answers: (number | "offline" | "never")[] = []) {
  let now = 1_000_000;
  let timers: { at: number; fn: () => void }[] = [];
  const sent: { at: number; texts: string[]; rev: number; unloading?: boolean; answer: (s: number) => void }[] = [];
  const tracked: Promise<unknown>[] = [];
  const saver = new PhraseSaver("j1", {
    now: () => now,
    setTimer: (fn, ms) => {
      const t = { at: now + ms, fn };
      timers.push(t);
      return t;
    },
    clearTimer: (h) => {
      timers = timers.filter((t) => t !== h);
    },
    track: (p) => tracked.push(p),
    fetch: (path, init) => {
      expect(path).toBe("/jobs/j1/phrases");
      const body = JSON.parse(String(init.body)) as { phrases: Phrase[]; rev: number };
      const a = answers.shift() ?? 200;
      return new Promise((resolve, reject) => {
        const answer = (s: number) => resolve(new Response("{}", { status: s }));
        sent.push({ at: now, texts: body.phrases.map((p) => p.text), rev: body.rev, unloading: init.unloading, answer });
        if (a === "offline") reject(new TypeError("Failed to fetch"));
        else if (a !== "never") answer(a);
      });
    },
  });
  const settle = async () => {
    for (let i = 0; i < 12; i++) await Promise.resolve();
  };
  /** Time goes on, timer by timer. */
  const pass = async (ms: number) => {
    const until = now + ms;
    await settle();
    for (;;) {
      const next = timers.filter((t) => t.at <= until).sort((a, b) => a.at - b.at)[0];
      if (!next) break;
      timers = timers.filter((t) => t !== next);
      now = next.at;
      next.fn();
      await settle();
    }
    now = until;
  };
  return { saver, sent, tracked, pass, settle, timers: () => timers.length };
}

describe("PhraseSaver", () => {
  it("saves 800 ms after the last change, one request for all of them", async () => {
    const { saver, sent, tracked, pass, timers } = setup();
    saver.schedule([P("a")]);
    await pass(500);
    saver.schedule([P("ab")]);
    await pass(799);
    expect(sent).toHaveLength(0);
    await pass(1);
    expect(sent.map((s) => s.texts)).toEqual([["ab"]]);
    expect(tracked).toHaveLength(1);
    await pass(60_000);
    expect(sent).toHaveLength(1);
    expect(timers()).toBe(0);
  });

  it("a refused save goes again until it is in, with the revision it had", async () => {
    // 429: what one may save in a minute is used up; 503: the server is busy.
    const { saver, sent, pass, timers } = setup([429, 503, "offline", 408, 200]);
    saver.schedule([P("typed")]);
    await pass(800);
    await pass(40_000);
    expect(sent.map((s) => s.texts)).toEqual(Array(5).fill(["typed"]));
    expect(new Set(sent.map((s) => s.rev)).size).toBe(1);
    expect(sent.map((s) => s.at - sent[0].at)).toEqual([0, 1000, 3000, 8000, 18_000]);
    expect(timers()).toBe(0);
  });

  it("the newest list goes, never an older one after it", async () => {
    const { saver, sent, pass } = setup([429, 200, 200]);
    saver.schedule([P("one")]);
    await pass(800); // refused: waits for its next try
    saver.schedule([P("one two")]);
    await pass(60_000);
    expect(sent.map((s) => s.texts)).toEqual([["one"], ["one two"]]);
    expect(sent[1].rev).toBeGreaterThan(sent[0].rev);
  });

  it("an old request that fails late is not repeated once a newer one went", async () => {
    const { saver, sent, pass } = setup(["never", 200]);
    saver.schedule([P("one")]);
    await pass(800);
    saver.schedule([P("one two")]);
    await pass(800);
    sent[0].answer(503);
    await pass(60_000);
    expect(sent.map((s) => s.texts)).toEqual([["one"], ["one two"]]);
  });

  it("a refusal for good is not repeated", async () => {
    const { saver, sent, pass } = setup([409]);
    saver.schedule([P("a")]);
    await pass(60_000);
    expect(sent).toHaveLength(1);
  });

  it("leaving sends what waits at once, tries a few more times, and stops", async () => {
    const { saver, sent, pass, timers } = setup(Array(20).fill(429));
    saver.schedule([P("last word")]);
    let left = false;
    void saver.close().then(() => (left = true));
    await pass(0);
    expect(sent).toHaveLength(1);
    expect(left).toBe(false);
    await pass(60_000);
    expect(left).toBe(true);
    expect(sent.map((s) => s.at - sent[0].at)).toEqual([0, 1000, 2000, 3000, 4000, 5000]);
    expect(timers()).toBe(0);
  });

  it("leaving while the save is out waits for its answer, and repeats it if it was refused", async () => {
    const { saver, sent, pass } = setup(["never", 200]);
    saver.schedule([P("a")]);
    await pass(800);
    let left = false;
    void saver.close().then(() => (left = true));
    await pass(5000);
    expect(sent).toHaveLength(1);
    expect(left).toBe(false);
    sent[0].answer(429);
    await pass(5000);
    expect(sent.map((s) => s.texts)).toEqual([["a"], ["a"]]);
    expect(left).toBe(true);
  });

  it("nothing to save: leaving asks nothing", async () => {
    const { saver, sent, pass } = setup();
    await saver.close();
    await pass(10_000);
    expect(sent).toHaveLength(0);
  });
});
