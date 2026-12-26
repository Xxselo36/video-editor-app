import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { EditorSeg } from "@/features/editor/timeline/mechanics";
import { removedRanges } from "@/features/editor/v2/model";
import {
  aiCutsOf,
  bulkPieces,
  commandPhrases,
  countKinds,
  cutBy,
  cutEdges,
  cutRange,
  cutWords,
  exportCaptionSource,
  gapKind,
  ownCuts,
  labelRemoved,
  menuCounts,
  MIN_ISLAND_S,
  MIN_REMOVAL_S,
  restoreKind,
  restoreRange,
  restoreWord,
  restoreWords,
  LONG_WORD_S,
  planCutWords,
  realTakes,
  seamIsCut,
  splitSuggestions,
  SUGGESTION_SLACK_S,
  textMarks,
  tidy,
  wordSafeEdge,
  type Piece,
} from "./cuts";
import type { DocWord } from "./doc";
import { peaksFromBytes, snapEdge } from "./snap";

const seg = (id: string, start: number, end: number, x: Partial<EditorSeg> = {}): EditorSeg => ({ id, start, end, ...x });
const spans = (segs: EditorSeg[]) => segs.filter((s) => !s.disabled).map((s) => [+s.start.toFixed(3), +s.end.toFixed(3)]);

/** A tiny seeded PRNG (mulberry32), so property runs are reproducible. */
function rng(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Removals and kept islands of a clip list (source order). */
function shapes(segs: EditorSeg[], duration: number) {
  const kept = segs.filter((s) => !s.disabled).map((s) => [s.start, s.end] as const).sort((a, b) => a[0] - b[0]);
  const removals = removedRanges(segs, duration, 1e-6).map((r) => r.end - r.start);
  const islands = kept.filter(([s, e]) => {
    const left = s > 1e-3 && !kept.some(([a, b]) => a < s - 1e-3 && b > s - 1e-3);
    const right = e < duration - 1e-3 && !kept.some(([a, b]) => b > e + 1e-3 && a < e + 1e-3);
    return left && right;
  });
  return { removals, islands: islands.map(([s, e]) => e - s) };
}

// ── snapping (testdata/snap_vectors.json, shared with the backend) ──

type SnapVector = { name: string; peaks: number[]; t: number; expected: number; window?: number };
const SNAP = JSON.parse(
  fs.readFileSync(fileURLToPath(new URL("../../../../../testdata/snap_vectors.json", import.meta.url)), "utf8"),
) as { window: number; rate: number; vectors: SnapVector[] };

describe("snapEdge (testdata/snap_vectors.json, twin of audio_analysis.snap_edge)", () => {
  it.each(SNAP.vectors.map((v) => [v.name, v] as const))("%s", (_n, v) => {
    expect(snapEdge(v.t, v.peaks, v.window ?? SNAP.window, SNAP.rate)).toBeCloseTo(v.expected, 9);
  });

  it("no peaks: unchanged", () => {
    expect(snapEdge(1.234, null)).toBe(1.234);
    expect(snapEdge(1.234, [])).toBe(1.234);
  });

  it("reads peaks.bin bytes", () => {
    expect([...peaksFromBytes(new Int8Array([0, 5, 127, -3]).buffer)]).toEqual([0, 5, 127, 0]);
  });

  it("a snapped edge lies within ±120 ms at a local energy minimum", () => {
    const r = rng(7);
    const peaks = Array.from({ length: 1000 }, () => Math.floor(r() * 128));
    for (let k = 0; k < 300; k++) {
      const t = 0.2 + r() * 9.5;
      const s = snapEdge(t, peaks);
      expect(Math.abs(s - t)).toBeLessThanOrEqual(0.12 + 1e-9);
      const i = Math.round(s * 100 - 0.5);
      for (let f = Math.max(0, Math.floor((t - 0.12) * 100 - 0.5)); f <= Math.ceil((t + 0.12) * 100 - 0.5); f++) {
        if (Math.abs((f + 0.5) / 100 - t) <= 0.12 + 1e-9) expect(peaks[i]).toBeLessThanOrEqual(peaks[f]);
      }
    }
  });
});

// ── the words an export leaves out (testdata/cut_words_vectors.json, shared with the backend) ──

type CutWordsVector = {
  name: string;
  words: DocWord[];
  removed: [number, number][];
  cut: string[];
  units: [string, number, number][];
};
const CUT_WORDS = JSON.parse(
  fs.readFileSync(fileURLToPath(new URL("../../../../../testdata/cut_words_vectors.json", import.meta.url)), "utf8"),
) as { vectors: CutWordsVector[] };

describe("cut words (testdata/cut_words_vectors.json, twin of exports.cut_by and doc_units)", () => {
  it.each(CUT_WORDS.vectors.map((v) => [v.name, v] as const))("%s", (_n, v) => {
    const removed = v.removed.map(([start, end]) => ({ start, end }));
    const cut = cutBy(removed);
    expect(v.words.filter((w) => cut?.(w) ?? false).map((w) => w.id)).toEqual(v.cut);
    const { units } = exportCaptionSource(v.words, removed);
    expect(units.map((u) => [u.text, u.original_start, u.original_end])).toEqual(v.units);
  });
});

// ── kinds ───────────────────────────────────────────────────────────

describe("what was removed and why", () => {
  const words: DocWord[] = [
    { id: "w1", text: "Hello", start: 0.3, end: 0.7 },
    { id: "w2", text: "um", start: 1.2, end: 1.5, filler: true, hidden: true },
    { id: "w3", text: "world.", start: 2.0, end: 2.4 },
  ];

  it("old jobs: a cut with a filler word is a filler, else a pause", () => {
    const ai = aiCutsOf([{ id: 1, start: 0.9, end: 1.9 }, { id: 0, start: 0, end: 0.2 }], words);
    expect(ai).toEqual([
      { start: 0, end: 0.2, kind: "silence" },
      { start: 0.9, end: 1.9, kind: "filler" },
    ]);
    expect(aiCutsOf([{ id: 0, start: 3, end: 4, kind: "voice_cmd" }, { id: 1, start: 5, end: 4 }], words)).toEqual([
      { start: 3, end: 4, kind: "voice_cmd" },
    ]);
  });

  it("removed ranges split by the analysis cuts; the rest is the user's", () => {
    const ai = aiCutsOf(
      [
        { id: 0, start: 1, end: 2, kind: "silence" },
        { id: 1, start: 4, end: 6, kind: "voice_cmd" },
        { id: 2, start: 5, end: 7, kind: "silence" },
      ],
      [],
    );
    const pieces = labelRemoved([{ start: 0.5, end: 2 }, { start: 4, end: 8 }], ai);
    expect(pieces).toEqual([
      { start: 0.5, end: 1, kind: "user" },
      { start: 1, end: 2, kind: "silence" },
      { start: 4, end: 6, kind: "voice_cmd" }, // the stronger reason where they overlap
      { start: 6, end: 7, kind: "silence" },
      { start: 7, end: 8, kind: "user" },
    ]);
    expect(countKinds(pieces)).toEqual({ silence: 2, filler: 0, voice_cmd: 1, bad_take: 0, user: 2 });
    expect(gapKind(pieces, 4, 8)).toBe("voice_cmd");
    expect(gapKind(pieces, 9, 10)).toBe("user");
  });
});

describe("suggested cuts (a command before any “Cleo start” that would remove over a minute)", () => {
  const D = 100;
  const sugg = [{ id: 0, start: 10, end: 80, kind: "voice_cmd" }];
  const pause = aiCutsOf([{ id: 0, start: 30, end: 31, kind: "silence" }], []);
  const segs = [seg("a", 0, 30), seg("b", 31, D)]; // the pause 30-31 is cut

  it("is offered while it plays; the cuts inside it keep their reason", () => {
    const removed = removedRanges(segs, D);
    // what still plays of it: 70 s less the pause cut inside it (review R10)
    expect(splitSuggestions(sugg, removed)).toEqual({ open: [{ start: 10, end: 80, plays: 69 }], taken: [] });
    expect(labelRemoved(removed, pause)).toEqual([{ start: 30, end: 31, kind: "silence" }]);
  });

  it("one tap cuts it: a Cleo-cut take then; the clips before it offer it again (undo)", () => {
    const next = cutRange(segs, 10, 80, D);
    expect(spans(next)).toEqual([
      [0, 10],
      [80, 100],
    ]);
    const removed = removedRanges(next, D);
    const { open, taken } = splitSuggestions(sugg, removed);
    expect(open).toEqual([]);
    expect(taken).toEqual([{ start: 10, end: 80, kind: "voice_cmd" }]);
    expect(labelRemoved(removed, [...pause, ...taken])).toEqual([{ start: 10, end: 80, kind: "voice_cmd" }]);
    expect(splitSuggestions(sugg, removedRanges(segs, D)).open).toHaveLength(1);
  });

  it("counts as taken with no more than SUGGESTION_SLACK_S still playing", () => {
    const almost = [seg("a", 0, 10), seg("b", 80 - SUGGESTION_SLACK_S / 2, D)];
    expect(splitSuggestions(sugg, removedRanges(almost, D)).taken).toHaveLength(1);
    const partly = [seg("a", 0, 40), seg("b", 79, D)];
    expect(splitSuggestions(sugg, removedRanges(partly, D)).open).toEqual([{ start: 10, end: 80, plays: 31 }]);
  });

  it("none on old jobs; broken ones are dropped", () => {
    expect(splitSuggestions(undefined, [])).toEqual({ open: [], taken: [] });
    expect(splitSuggestions([{ id: 1, start: 5, end: 5 }, { id: 2, start: Number.NaN, end: 9 }], [])).toEqual({
      open: [],
      taken: [],
    });
  });
});

describe("which take chips are botched takes (review R5)", () => {
  const w = (id: string, text: string, start: number, end: number, x: Partial<DocWord> = {}): DocWord => ({
    id,
    text,
    start,
    end,
    ...x,
  });
  // a take, "Cleo keep." (cut on its own with the pause after it), a
  // take, "Cleo cut." with its take, the phrase of a suggested cut
  const words = [
    w("a", "Hallo", 0.5, 0.9),
    w("b", "Leute.", 0.9, 1.4),
    w("c", "Cleo", 2.0, 2.3),
    w("d", "keep.", 2.3, 2.6),
    w("e", "Das", 4.0, 4.3),
    w("f", "war", 4.3, 4.6),
    w("g", "nix.", 4.6, 5.0),
    w("h", "Cleo", 5.5, 5.8),
    w("i", "cut.", 5.8, 6.1),
    w("j", "Neu.", 7.0, 7.4),
    w("k", "äh", 8.0, 8.2, { filler: true }),
    w("l", "Cleo", 8.4, 8.7),
    w("m", "cut.", 8.7, 9.0),
  ];
  const phrases = commandPhrases([
    { type: "keep", start: 2.0, end: 2.6, raw_text: "x" },
    { type: "restart", start: 5.5, end: 6.1 },
    { type: "restart", start: 8.4, end: 9.0 },
    { type: "bad" },
    null,
  ]);
  const pieces: Piece[] = [
    { start: 1.9, end: 3.9, kind: "voice_cmd" }, // the keep phrase and the pause after it
    { start: 3.9, end: 6.2, kind: "voice_cmd" }, // the take "Das war nix." and its "Cleo cut."
    { start: 7.9, end: 9.1, kind: "voice_cmd" }, // a filler and a suggested cut's phrase
    { start: 9.5, end: 12.0, kind: "bad_take" }, // no words at all
    { start: 0.4, end: 1.5, kind: "silence" }, // not a take kind
  ];

  it("counts a take with a spoken word outside the command phrases, never the phrase alone", () => {
    expect(phrases).toEqual([
      { start: 2.0, end: 2.6 },
      { start: 5.5, end: 6.1 },
      { start: 8.4, end: 9.0 },
    ]);
    expect(realTakes(pieces, words, phrases)).toEqual([pieces[1]]);
  });

  it("on a job without scene events every take piece with a word counts", () => {
    expect(realTakes(pieces, words, commandPhrases(undefined))).toEqual([pieces[0], pieces[1], pieces[2]]);
  });

  it("the cuts menu counts and restores the botched takes only, never a lone command phrase (review F4)", () => {
    const takes = realTakes(pieces, words, phrases);
    const user: Piece = { start: 12.5, end: 13, kind: "user" };
    const all = [...pieces, user];
    // "Restore Cleo-cut takes 1" (the note's "1 botched take"), not 3
    expect(menuCounts(all, takes)).toEqual({ silence: 1, filler: 0, voice_cmd: 1, bad_take: 0, user: 1, ai: 5 });
    expect(bulkPieces(all, takes, "voice_cmd")).toEqual([pieces[1]]);
    expect(bulkPieces(all, takes, "bad_take")).toEqual([]);
    expect(bulkPieces(all, takes, "silence")).toEqual([pieces[4]]);
    // "Restore all AI cuts": every analysis cut, never the user's
    expect(bulkPieces(all, takes, "ai")).toEqual(pieces);
    // as one op: the take comes back, the keep's and the suggestion's phrases stay cut
    const D = 14;
    const clips = [seg("a", 0, 0.4), seg("b", 1.5, 1.9), seg("c", 6.2, 7.9), seg("d", 9.1, 9.5), seg("e", 12, 12.5), seg("f", 13, D)];
    const back = removedRanges(restoreKind(clips, bulkPieces(all, takes, "voice_cmd"), "voice_cmd", D), D);
    expect(back.map((r) => [r.start, r.end])).toEqual([
      [0.4, 1.5],
      [1.9, 3.9],
      [7.9, 9.1],
      [9.5, 12],
      [12.5, 13],
    ]);
  });
});

// ── ops ─────────────────────────────────────────────────────────────

describe("cut and restore", () => {
  const D = 20;
  const clips = [seg("a", 0, 5), seg("b", 6, 12), seg("c", 13, 20)];

  it("cutting inside a clip splits it; restoring the range returns the original clips", () => {
    const cut = cutRange(clips, 7, 8.5, D);
    expect(spans(cut)).toEqual([
      [0, 5],
      [6, 7],
      [8.5, 12],
      [13, 20],
    ]);
    expect(new Set(cut.map((s) => s.id)).size).toBe(cut.length);
    expect(restoreRange(cut, 7, 8.5, D)).toEqual(clips);
  });

  it("a removal under MIN_REMOVAL_S is not made", () => {
    expect(cutRange(clips, 7, 7 + MIN_REMOVAL_S - 0.01, D)).toBe(clips);
    expect(restoreRange(clips, 1, 2, D)).toBe(clips); // nothing removed there
  });

  it("a kept island under MIN_ISLAND_S between two removals goes with them", () => {
    // 6–6.2 would stay between the cut and the gap before clip b
    expect(spans(cutRange(clips, 6.2, 8, D))).toEqual([
      [0, 5],
      [8, 12],
      [13, 20],
    ]);
  });

  it("a short removal left next to a restore closes", () => {
    // restoring 5.05–6 would leave 5–5.05 removed: the clips meet instead
    const cut = restoreRange(clips, 5.05, 6, D);
    expect(spans(cut)).toEqual([
      [0, 12],
      [13, 20],
    ]);
  });

  it("restoring a gap between two clips merges them (effects kept apart)", () => {
    expect(spans(restoreRange(clips, 5, 6, D))).toEqual([
      [0, 12],
      [13, 20],
    ]);
    const fx = [seg("a", 0, 5, { speed: 2 }), seg("b", 6, 12)];
    const out = restoreRange(fx, 5, 6, D);
    expect(out.map((s) => [s.id, s.start, s.end, s.speed])).toEqual([
      ["a", 0, 6, 2],
      ["b", 6, 12, undefined],
    ]);
  });

  it("restoring a hole no clip touches makes a clip of its own, in source order", () => {
    const out = restoreRange(clips, 5.3, 5.7, D);
    expect(spans(out)).toEqual([
      [0, 5],
      [5.3, 5.7],
      [6, 12],
      [13, 20],
    ]);
  });

  it("restoreWord pads a short word so it can't vanish as an island", () => {
    const um = { start: 5.4, end: 5.55 };
    const out = restoreWord(clips, um, D);
    const island = out.find((s) => s.start <= 5.4 && s.end >= 5.55)!;
    expect(island.end - island.start).toBeGreaterThanOrEqual(MIN_ISLAND_S);
  });

  it("never cuts the last clip away", () => {
    const one = [seg("a", 0, 5)];
    expect(cutRange(one, 0, 5, 5)).toBe(one);
  });

  it("cutWords snaps both edges to the quietest moment", () => {
    const words: DocWord[] = [
      { id: "w1", text: "one", start: 1.0, end: 1.4 },
      { id: "w2", text: "two", start: 1.5, end: 2.0 },
      { id: "w3", text: "three", start: 2.1, end: 2.6 },
    ];
    const peaks = new Array(400).fill(80);
    peaks[146] = 2; // 1.465 s: the quiet gap before "two"
    peaks[205] = 3; // 2.055 s: after it
    const out = cutWords([seg("a", 0, 4)], words, 1, 1, 4, peaks);
    expect(spans(out)).toEqual([
      [0, 1.465],
      [2.055, 4],
    ]);
    // without peaks: the word's own times
    expect(spans(cutWords([seg("a", 0, 4)], words, 1, 1, 4))).toEqual([
      [0, 1.5],
      [2, 4],
    ]);
  });

  it("a snapped edge stays in the gap to the neighbouring word (review 14)", () => {
    // joined speech: "it's really good" with 20 ms joins
    const words: DocWord[] = [
      { id: "w1", text: "it's", start: 1.0, end: 1.18 },
      { id: "w2", text: "really", start: 1.2, end: 1.6 },
      { id: "w3", text: "good", start: 1.62, end: 2.0 },
    ];
    const peaks = new Array(400).fill(80);
    peaks[110] = 1; // 1.105 s: a stop closure inside "it's"
    peaks[119] = 20; // 1.195 s: the join (louder than the closure)
    peaks[165] = 1; // 1.655 s: inside "good"
    peaks[155] = 5; // 1.555 s: inside "really" (its own tail)
    peaks[161] = 30; // 1.615 s: the join after it
    const [a, b] = cutEdges(words, 1, 1, peaks);
    expect(a).toBeCloseTo(1.195, 9);
    expect(b).toBeCloseTo(1.615, 9);
    const out = cutWords([seg("x", 0, 4)], words, 1, 1, 4, peaks);
    expect(spans(out)).toEqual([
      [0, 1.195],
      [1.615, 4],
    ]);
    // the neighbours stay (their middles are kept), so they are neither struck nor dropped
    const removed = [{ start: 1.195, end: 1.615 }];
    const cut = cutBy(removed)!;
    expect(words.map(cut)).toEqual([false, true, false]);
    // no gap at all (words touch, 94 % of Whisper's pairs): the quietest
    // moment around the join, at most 40 % into either word — Whisper's
    // join drifts, its own time left tails audible (wordcuts-4)
    const touching: DocWord[] = [
      { id: "a", text: "a", start: 1.0, end: 1.2 },
      { id: "b", text: "b", start: 1.2, end: 1.6 },
      { id: "c", text: "c", start: 1.6, end: 2.0 },
    ];
    const [ta, tb] = cutEdges(touching, 1, 1, peaks);
    expect(ta).toBeCloseTo(1.195, 9);
    expect(tb).toBeCloseTo(1.655, 9); // 55 ms into "c", far from its middle
    expect(touching.map(cutBy([{ start: ta, end: tb }])!)).toEqual([false, true, false]);
    // without peaks: the join itself
    expect(cutEdges(touching, 1, 1)).toEqual([1.2, 1.6]);
    // the first word: no neighbour before it, so 120 ms back (all equal: the nearest frame)
    expect(cutEdges(words, 0, 0, peaks)[0]).toBeCloseTo(0.995, 9); // (an edge only moves outward)
  });

  it("random words and peaks: next to a gap an edge stays in it; between touching words it never reaches a middle", () => {
    let seed = 7;
    const r = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff);
    const mid = (w: DocWord) => (w.start + w.end) / 2;
    let touchingSeen = 0;
    for (let n = 0; n < 400; n++) {
      const words: DocWord[] = [];
      let t = 0.2;
      for (let i = 0; i < 8; i++) {
        // half the pairs touch (Whisper's contiguous times), some overlap
        const s0 = r() < 0.5 ? t - (r() < 0.2 ? r() * 0.05 : 0) : t + r() * 0.08;
        const e0 = s0 + 0.08 + r() * 0.4;
        words.push({ id: `w${i}`, text: "w", start: +s0.toFixed(3), end: +e0.toFixed(3) });
        t = e0;
      }
      const peaks = Array.from({ length: Math.ceil(t * 100) + 20 }, () => Math.floor(r() * 100));
      const first = 1 + Math.floor(r() * 5);
      const last = first + Math.floor(r() * (6 - first));
      const [a, b] = cutEdges(words, first, last, peaks);
      const prev = words[first - 1];
      const next = words[last + 1];
      if (words[first].start - prev.end > 0.015) {
        expect(a).toBeGreaterThanOrEqual(prev.end - 1e-9);
        expect(a).toBeLessThanOrEqual(words[first].start + 1e-9);
      } else touchingSeen++;
      if (next.start - words[last].end > 0.015) {
        expect(b).toBeGreaterThanOrEqual(words[last].end - 1e-9);
        expect(b).toBeLessThanOrEqual(next.start + 1e-9);
      }
      // what the text strikes: the cut words, never a neighbour
      expect(a).toBeGreaterThan(mid(prev));
      expect(a).toBeLessThan(mid(words[first]));
      expect(b).toBeGreaterThan(mid(words[last]));
      expect(b).toBeLessThan(mid(next));
      expect(Math.abs(a - words[first].start)).toBeLessThanOrEqual(0.15 + 1e-9);
    }
    expect(touchingSeen).toBeGreaterThan(50);
  });
});

describe("the owner's flow round: trims, touching words, stretched words", () => {
  const D = 20;
  const mid = (w: DocWord) => (w.start + w.end) / 2;
  const playsAt = (segs: EditorSeg[], t: number) => segs.some((x) => !x.disabled && x.start <= t && x.end >= t);

  it("a later text cut never closes the user's own small trim next to it (state-4)", () => {
    // clip a trimmed from 10.00 to 9.92 to drop a breath (a 0.08 s gap)
    const segs = [seg("a", 0, 9.92), seg("b", 10, 20)];
    const words: DocWord[] = [
      { id: "w1", text: "eins", start: 9.4, end: 9.9 },
      { id: "w2", text: "zwei", start: 10.05, end: 10.3 },
      { id: "w3", text: "drei", start: 10.3, end: 10.8 },
      { id: "w4", text: "vier", start: 10.8, end: 11.4 },
    ];
    const out = cutWords(segs, words, 2, 2, D);
    expect(spans(out)).toEqual([
      [0, 9.92],
      [10, 10.3],
      [10.8, 20],
    ]);
    // a short removal the op itself leaves still closes (C11)
    expect(spans(restoreRange([seg("a", 0, 5), seg("b", 6, 12)], 5.05, 6, 12))).toEqual([[0, 12]]);
  });

  it("restoring a struck stretched word brings back its sound, not the pause it spans (state-7)", () => {
    // Whisper stretched "so" (9.6–16) over a pause that was cut (10–20 removed)
    const segs = [seg("a", 0, 10), seg("b", 20, 30)];
    const words: DocWord[] = [
      { id: "w1", text: "gut", start: 9.0, end: 9.6 },
      { id: "w2", text: "so", start: 9.6, end: 16.0 },
      { id: "w3", text: "weiter", start: 20.1, end: 20.6 },
    ];
    // its sound is at its head, which plays: it is not struck at all
    const removed = removedRanges(segs, 30);
    expect(cutBy(removed)!(words[1])).toBe(false);
    expect(textMarks(words, labelRemoved(removed, []), 30).removed[1]).toBe(0);
    // with the head cut too, it is struck; restoring it brings back at most LONG_WORD_S
    const cut = [seg("a", 0, 9.6), seg("b", 20, 30)];
    expect(textMarks(words, [{ start: 9.6, end: 20, kind: "user" }], 30).removed[1]).toBe(1);
    const back = restoreWords(cut, words, 1, 1, 30);
    expect(spans(back)).toEqual([
      [0, +(9.6 + LONG_WORD_S).toFixed(3)],
      [20, 30],
    ]);
    // a Cleo take or a pause after it stays removed
    expect(playsAt(back, 12)).toBe(false);
    // no clip touches it: the louder end (peaks) is its sound
    const peaks = new Array(3100).fill(5);
    for (let i = 1480; i < 1600; i++) peaks[i] = 90; // 14.8–16: the voice
    const alone = [seg("a", 0, 9), seg("b", 20, 30)];
    const tail = restoreWords(alone, words, 1, 1, 30, peaks);
    expect(playsAt(tail, 15.5)).toBe(true);
    expect(playsAt(tail, 11)).toBe(false);
  });

  it("cut, then restore, of a word between touching words: the same edges, no fragment of a struck neighbour (wordcuts-4/6)", () => {
    const words: DocWord[] = [
      { id: "w1", text: "I", start: 6.3, end: 6.56 },
      { id: "w2", text: "show", start: 6.56, end: 6.96 },
      { id: "w3", text: "you", start: 6.96, end: 7.3 },
    ];
    // the true sound of "show" is 6.671–7.080: quiet at 6.66, loud before / after
    const peaks = new Array(1000).fill(70);
    peaks[666] = 3;
    peaks[707] = 4;
    const clips = [seg("a", 0, 20)];
    const cut = cutWords(clips, words, 1, 1, D, peaks);
    expect(spans(cut)).toEqual([
      [0, 6.665],
      [7.075, 20],
    ]);
    expect(restoreWords(cut, words, 1, 1, D, peaks)).toEqual(clips);
    // all three struck, then the middle one back: its neighbours stay struck
    const all = cutWords(clips, words, 0, 2, D, peaks);
    const one = restoreWords(all, words, 1, 1, D, peaks);
    expect(playsAt(one, mid(words[1]))).toBe(true);
    expect(playsAt(one, mid(words[0]))).toBe(false);
    expect(playsAt(one, mid(words[2]))).toBe(false);
    // a word overlapping the next one: cutting it never strikes that one (state-7)
    const over: DocWord[] = [
      { id: "x1", text: "a", start: 1.0, end: 2.0 },
      { id: "x2", text: "b", start: 2.0, end: 3.5 },
      { id: "x3", text: "c", start: 3.0, end: 3.6 },
    ];
    const [, b] = cutEdges(over, 1, 1);
    expect(b).toBeLessThan(mid(over[2]));
    expect(b).toBeGreaterThan(mid(over[1]));
  });

  it("a single short word between touching words is cut, growing into its neighbours, not silently skipped (wordcuts-8)", () => {
    const words: DocWord[] = [
      { id: "w1", text: "und", start: 5.0, end: 5.3 },
      { id: "w2", text: "ja", start: 5.3, end: 5.38 },
      { id: "w3", text: "dann", start: 5.38, end: 5.8 },
    ];
    const out = cutWords([seg("a", 0, 10)], words, 1, 1, 10);
    expect(out).not.toEqual([seg("a", 0, 10)]);
    const gap = removedRanges(out, 10, 1e-6);
    expect(gap).toHaveLength(1);
    expect(gap[0].end - gap[0].start).toBeGreaterThanOrEqual(MIN_REMOVAL_S);
    // its neighbours still play (their middles stay)
    expect(playsAt(out, mid(words[0]))).toBe(true);
    expect(playsAt(out, mid(words[2]))).toBe(true);
    // no room at all (neighbours as short as it): nothing changes, the caller says so
    const tiny: DocWord[] = [
      { id: "t1", text: "a", start: 5.0, end: 5.04 },
      { id: "t2", text: "b", start: 5.04, end: 5.08 },
      { id: "t3", text: "c", start: 5.08, end: 5.12 },
    ];
    const clips = [seg("a", 0, 10)];
    expect(cutWords(clips, tiny, 1, 1, 10)).toBe(clips);
  });

  it("after a reorder, restored footage plays after the clip before it in the source (state-10)", () => {
    // C moved to the front: C, A, B; then a pause 12–18 inside the removed 10–20 comes back
    const order = [seg("C", 30, 40), seg("A", 0, 10), seg("B", 20, 25)];
    const out = restoreRange(order, 12, 18, 40);
    expect(out.map((x) => x.id)).toEqual(["C", "A", out[2].id, "B"]);
    expect(spans(out)[2]).toEqual([12, 18]);
    // footage before every clip in the source (nothing plays before it):
    // right before its source successor — here A, not at the list's start
    const late = [seg("C", 30, 40), seg("A", 5, 10), seg("B", 20, 25)];
    const first = restoreRange(late, 1, 4, 40);
    expect(first.map((x) => x.id)).toEqual(["C", first[1].id, "A", "B"]);
    expect(spans(first)[1]).toEqual([1, 4]);
    expect(first[1].id).not.toMatch(/^[ABC]$/);
  });
});

describe("seams after a reorder (review 2/8)", () => {
  // review_speech's first clips: c1 dragged to the front
  const c0 = seg("c0", 0, 13.656);
  const c1 = seg("c1", 15.156, 16.56);
  const c2 = seg("c2", 17.063, 20);
  it("a forward jump across a clip that still plays is a move, not a cut", () => {
    const order = [c1, c0, c2];
    expect(seamIsCut(order, c1.end, c0.start)).toBe(false); // backwards
    expect(seamIsCut(order, c0.end, c2.start)).toBe(false); // across c1
    // in source order both gaps are cuts
    const plain = [c0, c1, c2];
    expect(seamIsCut(plain, c0.end, c1.start)).toBe(true);
    expect(seamIsCut(plain, c1.end, c2.start)).toBe(true);
    // contiguous split pieces moved: [A, C, B] — no cut at either seam
    const [A, B, C] = [seg("A", 0, 2), seg("B", 2, 4), seg("C", 4, 6)];
    expect(seamIsCut([A, C, B], A.end, C.start)).toBe(false);
    expect(seamIsCut([A, C, B], C.end, B.start)).toBe(false);
  });

  it("a cut seam's Restore changes only that gap's two clips", () => {
    // c1 moved to the end: the seam c0 → c2 jumps across it (a move);
    // a real cut seam elsewhere restores only its own gap
    const d = seg("d", 25, 30);
    const order = [c0, c2, d, c1];
    expect(seamIsCut(order, c0.end, c2.start)).toBe(false);
    expect(seamIsCut(order, c2.end, d.start)).toBe(true);
    const out = restoreRange(order, c2.end, d.start, 40);
    expect(out.find((s) => s.id === "c1")).toEqual(c1);
    expect(out.find((s) => s.id === "c0")).toEqual(c0);
    expect(spans(out)).toEqual([
      [0, 13.656],
      [17.063, 30],
      [15.156, 16.56],
    ]);
  });
});

describe("bulk restore", () => {
  const D = 30;
  const ai = aiCutsOf(
    [
      { id: 0, start: 2, end: 3, kind: "silence" },
      { id: 1, start: 6, end: 6.6, kind: "filler" },
      { id: 2, start: 10, end: 14, kind: "voice_cmd" },
      { id: 3, start: 18, end: 19, kind: "silence" },
    ],
    [],
  );
  const clips = [seg("a", 0, 2), seg("b", 3, 6), seg("c", 6.6, 10), seg("d", 14, 18), seg("e", 19, 30)];
  // the user also cut 22–24
  const edited = cutRange(clips, 22, 24, D);
  const pieces = (segs: EditorSeg[]): Piece[] => labelRemoved(removedRanges(segs, D), ai);

  it.each(["silence", "filler", "voice_cmd"] as const)("restoreKind(%s) restores exactly that kind", (kind) => {
    const before = pieces(edited);
    const out = restoreKind(edited, before, kind, D);
    const after = pieces(out);
    expect(after.filter((p) => p.kind === kind)).toEqual([]);
    expect(after).toEqual(before.filter((p) => p.kind !== kind));
  });

  it("restore all AI cuts keeps the user's cut", () => {
    const out = restoreKind(edited, pieces(edited), "ai", D);
    expect(pieces(out)).toEqual([{ start: 22, end: 24, kind: "user" }]);
  });
});

// ── properties ──────────────────────────────────────────────────────

describe("properties (seeded random op sequences)", () => {
  const D = 60;
  function randomClips(r: () => number): EditorSeg[] {
    // clean like an analysis after C11: removals ≥ 0.3 s, clips ≥ 1 s
    const out: EditorSeg[] = [];
    let t = r() < 0.3 ? 0 : 0.3 + r() * 2;
    let i = 0;
    while (t < D - 2) {
      const len = 1 + r() * 6;
      let end = Math.min(D, t + len);
      if (D - end < 0.3) end = D;
      out.push(seg(`s${i++}`, +t.toFixed(3), +end.toFixed(3)));
      t += len + 0.3 + r() * 2;
    }
    return out;
  }

  it("cutRange then restoreRange returns the original clips", () => {
    const r = rng(1);
    for (let k = 0; k < 300; k++) {
      const clips = randomClips(r);
      const c = clips[Math.floor(r() * clips.length)];
      if (c.end - c.start < 1.5) continue;
      // strictly inside the clip, away from its edges (no C11 rule applies)
      const a = c.start + 0.3 + r() * (c.end - c.start - 1.2);
      const b = Math.min(c.end - 0.3, a + MIN_REMOVAL_S + r() * 2);
      if (b - a < MIN_REMOVAL_S) continue;
      const cut = cutRange(clips, a, b, D);
      expect(cut).not.toBe(clips);
      expect(restoreRange(cut, a, b, D)).toEqual(clips);
    }
  });

  it("no removal < MIN_REMOVAL_S and no island < MIN_ISLAND_S near what an op touched", () => {
    const r = rng(2);
    for (let run = 0; run < 60; run++) {
      let segs = randomClips(r);
      for (let step = 0; step < 25; step++) {
        const a = r() * (D - 1);
        const b = Math.min(D, a + 0.05 + r() * 3);
        segs = r() < 0.6 ? cutRange(segs, a, b, D) : restoreRange(segs, a, b, D);
        const { removals, islands } = shapes(segs, D);
        // the op's window is clean: the generator itself never makes short ones
        for (const x of removals) expect(x).toBeGreaterThanOrEqual(MIN_REMOVAL_S - 1e-6);
        for (const x of islands) expect(x).toBeGreaterThanOrEqual(MIN_ISLAND_S - 1e-6);
        expect(segs.length).toBeGreaterThan(0);
        expect(new Set(segs.map((s) => s.id)).size).toBe(segs.length);
      }
    }
  });
});

// ── the Text tab's marks ────────────────────────────────────────────

describe("textMarks", () => {
  const words: DocWord[] = [
    { id: "w1", text: "Hello", start: 0.5, end: 1.0 },
    { id: "w2", text: "um", start: 2.0, end: 2.3, filler: true, hidden: true },
    { id: "w3", text: "there.", start: 3.0, end: 3.5 },
    { id: "w4", text: "Cleo", start: 4.0, end: 4.3 },
    { id: "w5", text: "cut.", start: 4.3, end: 4.6 },
    { id: "w6", text: "Again.", start: 6.0, end: 6.5 },
  ];
  const pieces: Piece[] = [
    { start: 0, end: 0.45, kind: "silence" },
    { start: 1.2, end: 2.8, kind: "filler" },
    { start: 3.8, end: 5.8, kind: "voice_cmd" },
  ];

  it("struck words, words inside a take, take and pause chips", () => {
    const m = textMarks(words, pieces, 7);
    expect([...m.removed]).toEqual([0, 1, 0, 2, 2, 0]);
    const take = m.chips.get(3)!;
    expect(take).toHaveLength(1);
    expect(take[0]).toMatchObject({ kind: "take", reason: "voice_cmd", start: 3.8 });
    expect(take[0].len).toBeCloseTo(2);
    // before "um": 1.2–2.0 removed (0.8 s ≥ 0.4) · after it: 2.3–2.8 (0.5 s)
    expect(m.chips.get(1)![0]).toMatchObject({ kind: "pause", reason: "filler", ranges: [{ start: 1.2, end: 2.0 }] });
    expect(m.chips.get(2)![0].len).toBeCloseTo(0.5);
    // 0–0.45 before the first word: 0.45 s ≥ 0.4
    expect(m.chips.get(0)![0].len).toBeCloseTo(0.45);
    // nothing after the last word
    expect(m.chips.has(6)).toBe(false);
  });

  it("a chip restores what it stands for", () => {
    const D = 7;
    const clips = [seg("a", 0.45, 1.2), seg("b", 2.8, 3.8), seg("c", 5.8, 7)];
    const m = textMarks(words, labelRemoved(removedRanges(clips, D), aiCutsOf([], words)), D);
    const chip = m.chips.get(1)![0];
    let out = clips;
    for (const r of chip.ranges) out = restoreRange(out, r.start, r.end, D);
    expect(spans(out)[0]).toEqual([0.45, 2]);
  });
});

describe("round 2: cuts never take a kept word; refusals say why; trims go between words", () => {
  const mid = (w: DocWord) => (w.start + w.end) / 2;
  const playsAt = (segs: EditorSeg[], t: number) => segs.some((x) => !x.disabled && x.start <= t && x.end >= t);
  // "so" 5.0–5.3 already cut; "a" 5.36–5.5 (short) plays; "big" 5.52–5.9 is cut next
  const words: DocWord[] = [
    { id: "w0", text: "so", start: 5.0, end: 5.3 },
    { id: "w1", text: "a", start: 5.36, end: 5.5 },
    { id: "w2", text: "big", start: 5.52, end: 5.9 },
    { id: "w3", text: "one", start: 6.2, end: 6.6 },
  ];

  it("cutting a word never removes the short kept word next to it (wordcuts-7)", () => {
    const clips = [seg("a", 0, 5.0), seg("b", 5.33, 10)];
    const out = cutWords(clips, words, 2, 2, 10);
    expect(out).not.toBe(clips);
    // "a" (5.36–5.5) is left as a short piece between two removals: it stays
    expect(playsAt(out, mid(words[1]))).toBe(true);
    expect(playsAt(out, mid(words[2]))).toBe(false);
    expect(playsAt(out, mid(words[3]))).toBe(true);
  });

  it("tidy drops only the slivers an op made, never a clip that was there as it is (c11-island)", () => {
    // a user's short clip 7.0–7.2 between two removals: a cut next to the
    // removal after it leaves it alone
    const clips = [seg("a", 0, 6.8), seg("u", 7.0, 7.2), seg("b", 7.6, 12)];
    const out = cutRange(clips, 7.6, 8.0, 12);
    expect(spans(out)).toEqual([
      [0, 6.8],
      [7, 7.2],
      [8, 12],
    ]);
    // a piece the op cut off and that holds no word still goes
    expect(spans(tidy([seg("a", 0, 5), seg("p", 5.2, 5.35), seg("b", 6, 9)], 5.35, 6, 9, [seg("a", 0, 5), seg("p", 5.2, 9)]))).toEqual([
      [0, 5],
      [6, 9],
    ]);
  });

  it("a cut that can't be made says why (F9)", () => {
    const one = [seg("a", 0, 10)];
    // one short word between touching neighbours as short as it: no room
    const tiny: DocWord[] = [
      { id: "t1", text: "a", start: 5.0, end: 5.04 },
      { id: "t2", text: "b", start: 5.04, end: 5.08 },
      { id: "t3", text: "c", start: 5.08, end: 5.12 },
    ];
    expect(planCutWords(one, tiny, 1, 1, 10)).toEqual({ segs: one, refusal: "too_short" });
    // everything that plays: nothing would be left
    const all: DocWord[] = [{ id: "x", text: "all", start: 0, end: 10 }];
    expect(planCutWords([seg("a", 2, 8)], all, 0, 0, 10).refusal).toBe("everything");
    // nothing of it plays any more
    const gone = [seg("a", 0, 5), seg("b", 6, 10)];
    expect(planCutWords(gone, [{ id: "g", text: "gone", start: 5.2, end: 5.8 }], 0, 0, 10).refusal).toBe("already_cut");
    // a normal cut: no refusal
    expect(planCutWords(one, words, 3, 3, 10).refusal).toBeNull();
  });

  it("a released trim edge inside a word goes to the gap next to it, within the radius (drag-9)", () => {
    // inside "big" (5.52–5.9), nearer its end: after it, in the gap to "one"
    const after = wordSafeEdge(5.8, words, 0.25);
    expect(after).toBeGreaterThanOrEqual(5.9);
    expect(after).toBeLessThanOrEqual(6.2);
    // nearer its start: the join with "a" (5.5–5.52), never into "a"'s middle
    const before = wordSafeEdge(5.6, words, 0.25);
    expect(before).toBeLessThanOrEqual(5.52);
    expect(before).toBeGreaterThan(mid(words[1]));
    // between words: exact
    expect(wordSafeEdge(6.0, words, 0.25)).toBe(6.0);
    // zoomed in (a small radius): the user's spot stays
    expect(wordSafeEdge(5.7, words, 0.01)).toBe(5.7);
    // a long (stretched) word: its middle is the pause, exact; its head is sound
    const long: DocWord[] = [{ id: "l", text: "long", start: 10, end: 14 }];
    expect(wordSafeEdge(12, long, 0.25)).toBe(12);
    expect(wordSafeEdge(10.3, long, 0.25)).toBeGreaterThanOrEqual(10.4 - 1e-9);
  });

  it("with peaks the edge lands on the quietest moment of the gap", () => {
    const peaks = new Uint8Array(1000).fill(60);
    // the gap 5.9–6.2 is quietest at 6.005 (frame 600, within the ±120 ms snap of its edge)
    for (let i = 591; i < 620; i++) peaks[i] = 20;
    peaks[600] = 2;
    expect(wordSafeEdge(5.85, words, 0.25, peaks)).toBeCloseTo(6.005, 3);
  });
});

describe("ownCuts: a seam's part the user took out themselves", () => {
  const pieces: Piece[] = [
    { start: 1, end: 2.5, kind: "silence" },
    { start: 2.5, end: 3.2, kind: "user" },
    { start: 3.2, end: 5, kind: "silence" },
    { start: 8, end: 8.2, kind: "user" },
  ];
  it("a deleted scene between two longer pauses: only the scene", () => {
    expect(gapKind(pieces, 1, 5)).toBe("silence");
    expect(ownCuts(pieces, 1, 5)).toEqual([{ start: 2.5, end: 3.2 }]);
  });
  it("a few frames trimmed off, or only the analysis' cuts: none", () => {
    expect(ownCuts(pieces, 8, 8.2)).toEqual([]);
    expect(ownCuts(pieces, 1, 2.5)).toEqual([]);
  });
});
