import { describe, expect, it } from "vitest";
import { mapToOutput, resolveStyle } from "@/lib/captions";
import type { DocWord } from "@/features/editor/state/doc";
import { adjustedWordIds } from "./adjusted";
import { changedOf, clipsOf, frameOf, ownsEscape, nextLine, nextSize, outputTime, shownWords, snapLines, snapY, tileOrder } from "./live";

const W = (id: string, text: string, start: number, end: number, extra: Partial<DocWord> = {}): DocWord => ({
  id,
  text,
  start,
  end,
  ...extra,
});

describe("live captions: words and time (the export's, backend/captions_v2.py)", () => {
  it("drops hidden words and carries their forced break to the next shown word", () => {
    const words = [
      W("w1", "Nobody", 0, 0.3),
      W("w2", "äh", 0.35, 0.5, { hidden: true, filler: true, breakBefore: true }),
      W("w3", "waits", 0.55, 0.8),
      W("w4", " ", 0.85, 0.9),
      W("w5", "ten", 0.95, 1.1, { breakBefore: true }),
    ];
    expect(shownWords(words)).toEqual([
      { id: "w1", text: "Nobody", start: 0, end: 0.3 },
      { id: "w3", text: "waits", start: 0.55, end: 0.8, breakBefore: true },
      { id: "w5", text: "ten", start: 0.95, end: 1.1, breakBefore: true },
    ]);
  });

  it("clips: enabled segments in play order, with speed", () => {
    const clips = clipsOf([
      { id: "a", start: 0, end: 2 },
      { id: "b", start: 2, end: 3, disabled: true },
      { id: "c", start: 5, end: 7, speed: 2 },
    ]);
    expect(clips).toEqual([
      { id: "a", start: 0, end: 2, speed: 1 },
      { id: "c", start: 5, end: 7, speed: 2 },
    ]);
  });

  it("output time of the playing frame agrees with mapToOutput's word times", () => {
    const clips = clipsOf([
      { id: "a", start: 0, end: 2 },
      { id: "c", start: 5, end: 7, speed: 2 },
      { id: "d", start: 1, end: 1.5 }, // a repeat of a moment of "a"
    ]);
    expect(outputTime(clips, 1, null)).toBeCloseTo(1);
    expect(outputTime(clips, 6, null)).toBeCloseTo(2.5);
    expect(outputTime(clips, 3, null)).toBeNull(); // cut away
    expect(outputTime(clips, 1.2, "d")).toBeCloseTo(3.2); // the player is in the repeat
    const tl = mapToOutput(clips, [{ id: "x", text: "six", start: 6, end: 6.4 }]);
    expect(tl.words[0].start).toBeCloseTo(outputTime(clips, 6, null)!);
  });

  it("the frame shown right after a cut's jump (10–28 ms before the clip's start) is that clip's start, no caption blink (preview-10)", () => {
    const clips = clipsOf([
      { id: "a", start: 0, end: 7.0 },
      { id: "b", start: 7.322, end: 15 },
    ]);
    // measured: mediaTime 7.312 for the jump to 7.322
    expect(outputTime(clips, 7.312, "b")).toBeCloseTo(7.0, 9);
    // not for another clip, and not beyond a frame
    expect(outputTime(clips, 7.25, "b")).toBeNull();
    expect(outputTime(clips, 7.312, null)).toBeNull();
    expect(outputTime(clips, 7.312, "a")).toBeNull();
  });
});

describe("dragging", () => {
  it("snaps to the mock's lines and the style's own y", () => {
    expect(snapLines(0.68)).toEqual([0.56, 0.68, 0.79]); // Power: its own y is the middle line
    expect(snapLines(0.85)).toEqual([0.56, 0.7, 0.79, 0.85]); // 16:9
    expect(snapY(0.69, snapLines(0.68))).toEqual({ y: 0.68, line: 0.68 });
    expect(snapY(0.4, snapLines(0.68))).toEqual({ y: 0.4, line: null });
    expect(snapY(1.2, [])).toEqual({ y: 0.95, line: null });
  });

  it("a click on a handle steps through the lines and the sizes", () => {
    const lines = snapLines(0.68);
    expect(nextLine(0.68, lines)).toBe(0.79);
    expect(nextLine(0.79, lines)).toBe(0.56);
    expect(nextSize(1)).toBe(1.15);
    expect(nextSize(1.15)).toBe(0.9);
    expect(nextSize(0.9)).toBe(1);
  });
});

describe("Text tab marker and Style panel", () => {
  it("marks the words with their own caption values", () => {
    expect([...adjustedWordIds({ captions: { w3: { y: 0.3 } }, y: 0.5 })]).toEqual(["w3"]);
    expect(adjustedWordIds({}).size).toBe(0);
    expect(adjustedWordIds(null).size).toBe(0);
  });

  it("tiles: recommended first (live and available only), the rest by section in picker order", () => {
    const en = tileOrder(null, ["power", "punch", "karaoke"], "en");
    expect(en.recommended.map((t) => t.id)).toEqual(["power", "punch", "karaoke"]);
    // 12 shipped + 25 catalogue v2 presets (waves 1, 2 and 3a), 3 of them on top (was 25 of 28 before wave 3a)
    expect(en.rest).toHaveLength(34);
    expect(en.rest.every((t) => t.available)).toBe(true);
    expect(en.groups.map((g) => g.id)).toEqual(["hook", "sync", "read", "style", "fx"]);
    expect(en.groups[0].tiles.map((t) => t.id)).toEqual(
      ["mega", "clipper", "edge", "headline", "extrude", "sticker", "banner", "comic"],
    );
    expect(en.groups[1].tiles.map((t) => t.id)).toEqual(
      ["reveal", "boxed", "pills", "marker", "underline", "scribble", "lightbold"],
    );
    expect(en.groups[2].tiles.map((t) => t.id)).toEqual(["subtitle", "minimal", "card", "chat", "news", "cinema"]);
    expect(en.groups[3].tiles.map((t) => t.id)).toEqual(
      ["elegant", "serifmix", "magazine", "script", "notes", "retro", "typewriter"],
    );
    expect(en.groups[4].tiles.map((t) => t.id)).toEqual(["neon", "gradient", "metal", "glitch", "pixel", "terminal"]);
    expect(en.rest.map((t) => t.id)).toEqual(en.groups.flatMap((g) => g.tiles.map((t) => t.id)));
    // Russian: Mega, Clipper, One Word, Color Edge, Comic, Cinema and six of wave 3a's faces can't caption
    // Cyrillic — greyed, never recommended
    const ru = tileOrder(null, ["clipper", "power"], "ru");
    expect(ru.recommended.map((t) => t.id)).toEqual(["power"]);
    expect(ru.rest.filter((t) => !t.available).map((t) => t.id)).toEqual(
      ["mega", "clipper", "punch", "edge", "comic", "cinema", "serifmix", "notes", "retro", "typewriter", "pixel", "terminal"],
    );
    // Vietnamese: the styles whose faces lack its letters are greyed (Luckiest Guy: Mega; Rubik: 3D, Neon,
    // Metal; Poppins: Karaoke, Word by Word, Word Pills, Marker, Sunset; Instrument Serif: Cinema, Serif Mix;
    // Notes, Typewriter, 8-Bit); the others draw them from their faces' Vietnamese subsets
    const vi = tileOrder(null, ["cinema", "news"], "vi");
    expect(vi.recommended.map((t) => t.id)).toEqual(["news"]);
    expect(vi.rest.filter((t) => !t.available).map((t) => t.id)).toEqual(
      ["mega", "extrude", "karaoke", "reveal", "pills", "marker", "cinema", "serifmix", "notes", "typewriter", "neon", "gradient", "metal", "pixel"],
    );
    // Romanian: Notes' handwriting has Ș but no Ț, Mega's Luckiest Guy neither (wave 3b)
    const ro = tileOrder(null, [], "ro");
    expect(ro.rest.filter((t) => !t.available).map((t) => t.id)).toEqual(["mega", "notes"]);
    // Ukrainian (a doc of version 3): One Word and Color Edge in Oswald, which has Ґ Є І Ї
    const uk = tileOrder(null, [], "uk", 3);
    expect(uk.rest.find((t) => t.id === "punch")).toMatchObject({ available: true, fallback: true });
    expect(tileOrder(null, [], "uk").rest.find((t) => t.id === "punch")).toMatchObject({ available: false });
    // only live presets; a section without live presets is left out
    const narrow = tileOrder(["power", "clipper", "metal", "none"], [], "en");
    expect([...narrow.recommended, ...narrow.rest].map((t) => t.id)).toEqual(["power", "clipper", "metal"]);
    expect(narrow.groups.map((g) => g.id)).toEqual(["hook", "fx"]);
    // a section whose only tile is recommended goes too (Elegant was Style's only tile before wave 3a)
    expect(tileOrder(["power", "elegant", "none"], ["elegant"], "en").groups.map((g) => g.id)).toEqual(["hook"]);
    expect(tileOrder(null, ["elegant"], "en").groups.map((g) => g.id)).toEqual(["hook", "sync", "read", "style", "fx"]);
  });
});

describe("the style's frame (review 5)", () => {
  it("is the video's own size, so a 4:5 video gets the export's position", () => {
    // 337×421 canvas (desktop frame at DPR 1) over a 1080×1350 (4:5) video
    const L = { W: 337, H: 421, vw: 1080, vh: 1350 };
    const preview = resolveStyle("power", {}, frameOf(L))!;
    const exported = resolveStyle("power", {}, { W: 1080, H: 1350 })!;
    expect(preview.layout.y).toBe(exported.layout.y);
    expect(resolveStyle("power", {}, { W: 337, H: 421 })!.layout.y).not.toBe(exported.layout.y); // the old bug
    expect(frameOf({ W: 337, H: 421, vw: 0, vh: 0 })).toEqual({ W: 337, H: 421 });
  });
});

describe("Überall writes only what changed (review 6/11)", () => {
  it("a resize keeps the style's position free, a move its size", () => {
    const now = { y: 0.68, sizeScale: 1 };
    expect(changedOf({ y: 0.68, sizeScale: 1.15 }, now)).toEqual({ sizeScale: 1.15 });
    expect(changedOf({ sizeScale: 1.15 }, now)).toEqual({ sizeScale: 1.15 });
    expect(changedOf({ y: 0.4 }, now)).toEqual({ y: 0.4 });
    expect(changedOf({ y: 0.68 }, now)).toEqual({});
  });
  it("then another preset keeps its own default position", async () => {
    const { setStyleAdjust, buildPages, resolveStyle } = await import("@/lib/captions");
    const fonts = await import("@/lib/captions/__tests__/helpers");
    fonts.loadRealFonts();
    const power = resolveStyle("power", {}, { W: 1080, H: 1920 })!;
    const page = buildPages(fonts.timed("one two three."), power, { W: 1080, H: 1920 })[0];
    const o = setStyleAdjust({}, page, changedOf({ y: power.layout.y, sizeScale: 1.15 }, { y: power.layout.y, sizeScale: 1 }));
    expect(o).toEqual({ sizeScale: 1.15 });
    expect(resolveStyle("minimal", o, { W: 1080, H: 1920 })!.layout.y).toBe(resolveStyle("minimal", {}, { W: 1080, H: 1920 })!.layout.y);
  });
});

describe("Escape (review 8)", () => {
  const inside = { contains: (n: never) => (n as unknown) === "handle" };
  const bar = { contains: (n: never) => (n as unknown) === "bar-button" };
  it("is the layer's only during a drag or with focus on its handles or bar", () => {
    expect(ownsEscape(true, "word-input", inside, bar)).toBe(true);
    expect(ownsEscape(false, "handle", inside, bar)).toBe(true);
    expect(ownsEscape(false, "bar-button", inside, bar)).toBe(true);
    expect(ownsEscape(false, "word-input", inside, bar)).toBe(false);
    expect(ownsEscape(false, null, inside, bar)).toBe(false);
  });
});

describe("preview captions follow the Text tab's rule (preview-11)", () => {
  it("a word shows when its middle plays — no sliver of a cut word", async () => {
    const { cutBy } = await import("@/features/editor/state/cuts");
    const { removedRanges } = await import("@/features/editor/v2/model");
    const words = [W("a", "keep", 1, 1.4), W("b", "cut", 1.5, 2.1), W("c", "this", 2.2, 2.6)];
    // the clip ends 0.1 s into "cut" (a trim): its middle is removed
    const segs = [
      { id: "x", start: 0, end: 1.6 },
      { id: "y", start: 2.15, end: 5 },
    ];
    const removed = removedRanges(segs, 5);
    const any = mapToOutput(clipsOf(segs), shownWords(words)).words.map((w) => w.id);
    expect(any).toContain("b"); // the old any-overlap rule: a 0.1 s sliver showed
    const mid = mapToOutput(clipsOf(segs), shownWords(words, cutBy(removed))).words.map((w) => w.id);
    expect(mid).toEqual(["a", "c"]);
    // its forced break carries to the next shown word, as for a hidden one
    const brk = shownWords([W("a", "keep", 1, 1.4), W("b", "cut", 1.5, 2.1, { breakBefore: true }), W("c", "this", 2.2, 2.6)], cutBy(removed));
    expect(brk.find((w) => w.id === "c")?.breakBefore).toBe(true);
  });
});
