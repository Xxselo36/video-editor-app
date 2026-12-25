/**
 * What the editor asks of the server while somebody edits, with the real
 * autosaves, against a server that counts as ours does (backend/main.py
 * "What saves may write"): every save writes the project's whole row again,
 * one account may write so many MB a minute, and a save over that is told
 * to wait (429).
 *
 * The rates found here are the ones the server's own tests count with
 * (backend/tests/test_save_limits.py, test_limits.py).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Phrase } from "@/features/editor/legacy/buildPhrases";
import { PhraseSaver } from "@/features/editor/legacy/phraseSave";
import { captionSource, editWord, mergeWords, type EditDoc } from "@/features/editor/state/doc";
import { DocSaver, type PatchBody } from "@/features/editor/state/docSave";
import type { EditorSeg } from "@/features/editor/timeline/mechanics";
import type { TimelineSeg } from "@/lib/editSave";
import { TimelineSaver } from "./timelineSave";

/** The row of an hour's video of somebody who talks fast. */
const ROW_MB = 0.8;
/** What one account may write in a minute (CLEO_SAVE_MB_PER_MIN). */
const MB_PER_MIN = 120;
/** An edit this long after the one before is saved by itself: the fastest
 *  there is, as an edit any sooner only puts the save off. */
const FASTEST_MS = 801;

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const DOC: EditDoc = {
  v: 2,
  language: "en",
  words: Array.from({ length: 40 }, (_, i) => ({ id: `w${i + 1000}`, text: `word${i}`, start: i / 2, end: i / 2 + 0.4 })),
  clips: null,
  style: { presetId: "power", overrides: {} },
  format: { aspect: "9:16" },
  rev: 0,
};
const CLIPS: EditorSeg[] = [
  { id: "a", start: 0, end: 5 },
  { id: "b", start: 6, end: 20 },
];

/** An open editor and its server. */
function editor() {
  const srv = {
    words: DOC.words,
    docRev: 0,
    lines: null as Phrase[] | null,
    linesRev: 0,
    clips: CLIPS.map(({ start, end }) => ({ start, end })) as TimelineSeg[],
    clipsRev: 0,
    /** Requests by what they are. */
    asked: { doc: 0, phrases: 0, timeline: 0, looks: 0 },
    refused: 0,
    /** Every save is refused with this (0: only what is over the budget). */
    down: 0,
  };
  let left = MB_PER_MIN;
  let at = Date.now();
  const budget = (wrote = 0) => {
    left = Math.min(MB_PER_MIN, left + ((Date.now() - at) / 60_000) * MB_PER_MIN) - wrote;
    at = Date.now();
    return left;
  };
  const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
  const fetch = async (path: string, init: RequestInit = {}): Promise<Response> => {
    const what = !init.method ? "looks" : path.endsWith("/doc") ? "doc" : path.endsWith("/phrases") ? "phrases" : "timeline";
    srv.asked[what]++;
    await sleep(50);
    if (what === "looks") return json(200, { edit_rev: srv.clipsRev, status: "awaiting_review" });
    if (srv.down || budget() <= 0) {
      srv.refused++;
      const status = srv.down || 429;
      return json(status, { detail: status === 429 ? "too_many_requests" : "server_busy" });
    }
    const body = JSON.parse(String(init.body));
    if (what === "doc") {
      const b = body as PatchBody;
      if (b.base_rev !== srv.docRev) return json(409, { detail: "stale_rev", rev: srv.docRev });
      srv.words = mergeWords(srv.words, b.words?.upsert ?? [], b.words?.delete ?? []);
      srv.docRev = b.rev;
    } else if (what === "phrases") {
      if (body.rev >= srv.linesRev) srv.lines = body.phrases;
      srv.linesRev = Math.max(srv.linesRev, body.rev);
    } else {
      if (body.base_rev !== srv.clipsRev) return json(409, { detail: "stale_rev", rev: srv.clipsRev });
      srv.clips = body.segments;
      srv.clipsRev = body.rev;
      budget(ROW_MB); // the preview built for it is written too
    }
    budget(ROW_MB);
    await sleep(200);
    return json(200, { rev: body.rev, edit_rev: body.rev, preview_status: "building" });
  };
  let doc = DOC;
  let clips = CLIPS;
  const lines = () => captionSource(doc.words).phrases as Phrase[];
  const text = new DocSaver(doc, 0, { jobId: "j", fetch });
  const phrases = new PhraseSaver("j", { fetch });
  const timeline = new TimelineSaver(0, srv.clips, { jobId: "j", duration: 3600, fetch });
  return {
    srv,
    /** As useDocSession does: the document, and its lines for the old editor. */
    editText(i: number) {
      doc = editWord(doc, `w${1000 + (i % 40)}`, `said${i}`);
      text.schedule(doc);
      phrases.schedule(lines(), false);
    },
    editTimeline(i: number) {
      clips = [CLIPS[0], { ...CLIPS[1], end: 10 + (i % 9) }];
      timeline.schedule(clips);
    },
    /** Is what is on screen what the server has? */
    stored: () => ({
      text: JSON.stringify(srv.words) === JSON.stringify(doc.words) && !text.dirty && text.status === "saved",
      lines: JSON.stringify(srv.lines) === JSON.stringify(lines()),
      timeline: srv.clips[1].end === clips[1].end && !timeline.dirty && timeline.status === "saved",
    }),
  };
}

/** `minutes` of edits, one every `ms`, each kind in its turn. */
async function edit(minutes: number, ms: number, ...kinds: ((i: number) => void)[]) {
  const n = Math.floor((minutes * 60_000) / ms);
  for (let i = 0; i < n; i++) {
    kinds[i % kinds.length](i);
    await vi.advanceTimersByTimeAsync(ms);
  }
}

const EVERYTHING = { text: true, lines: true, timeline: true };
/** An hour takes a second or two here, on a busy machine more. */
const PATIENCE = { timeout: 60_000 };

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("an hour of editing an hour's video, saved as fast as the editor saves", PATIENCE, () => {
  it("text: 75 saves a minute of the document and of its lines, none refused", async () => {
    const { srv, editText, stored } = editor();
    await edit(60, FASTEST_MS, editText);
    await vi.advanceTimersByTimeAsync(5000);
    expect(srv.refused).toBe(0);
    expect(stored()).toEqual(EVERYTHING);
    expect(srv.asked.doc / 60).toBeGreaterThan(70);
    expect(srv.asked.doc / 60).toBeLessThanOrEqual(75);
    expect(srv.asked.phrases / 60).toBeLessThanOrEqual(75);
    expect(srv.asked.looks).toBe(0);
  });

  it("timeline: 75 saves a minute, none refused, and one look a save whether it is stored", async () => {
    const { srv, editTimeline, stored } = editor();
    await edit(60, FASTEST_MS, editTimeline);
    await vi.advanceTimersByTimeAsync(5000);
    expect(srv.refused).toBe(0);
    expect(stored().timeline).toBe(true);
    expect(srv.asked.timeline / 60).toBeGreaterThan(70);
    expect(srv.asked.timeline / 60).toBeLessThanOrEqual(75);
    expect(srv.asked.looks / 60).toBeLessThanOrEqual(75);
  });

  it("both by turns, an edit a second for an hour: none refused", async () => {
    const { srv, editText, editTimeline, stored } = editor();
    await edit(60, 1000, editText, editTimeline);
    await vi.advanceTimersByTimeAsync(5000);
    expect(srv.refused).toBe(0);
    expect(stored()).toEqual(EVERYTHING);
  });
});

describe("a save the server refuses", PATIENCE, () => {
  it("faster than anybody edits, and more than an account may write: some wait, all are in at the end", async () => {
    const { srv, editText, editTimeline, stored } = editor();
    await edit(15, 401, editText, editTimeline);
    expect(srv.refused).toBeGreaterThan(0);
    await vi.advanceTimersByTimeAsync(45_000);
    expect(stored()).toEqual(EVERYTHING);
  });

  it.each([429, 503])("%i for a minute: nothing of what was edited meanwhile is lost", async (status) => {
    const { srv, editText, editTimeline, stored } = editor();
    srv.down = status;
    await edit(1, 5000, editText, editTimeline);
    expect(stored()).toEqual({ text: false, lines: false, timeline: false });
    srv.down = 0;
    await vi.advanceTimersByTimeAsync(45_000);
    expect(stored()).toEqual(EVERYTHING);
  });
});
