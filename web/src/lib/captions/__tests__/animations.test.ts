/**
 * Customize's animation choices (catalogue v2 §6 anim-page / anim-wipe, §8):
 * None / Pop / Fade / Rise / Bounce / Stomp for a style whose page comes
 * in at once, None / Pop / Fade / Typing for a word-by-word style; a
 * style's own wipe stays with an entrance and goes with "None".
 */
import { describe, expect, it } from "vitest";
import {
  DOC_VERSION,
  LEGACY_DOC_VERSION,
  PAGE_ANIMATIONS,
  PRESET_IDS,
  WORD_ANIMATIONS,
  animationChoice,
  getPreset,
  ownAnimation,
  resolveStyle,
} from "../presets";
import type { CaptionStyle, PresetId } from "../types";

const IDS = PRESET_IDS.filter((id): id is Exclude<PresetId, "none"> => id !== "none");
const anim = (id: string, animation?: string, docVersion = LEGACY_DOC_VERSION) =>
  resolveStyle(id, animation === undefined ? {} : { animation: animation as never }, undefined, { docVersion })!.animation;
const wordByWord = (id: PresetId) => getPreset(id)!.reveal === "word";

/** The mapping before wave 3b (f051cba presets.ts), for the three choices it had. */
function before(s: CaptionStyle, o: "none" | "pop" | "fade"): CaptionStyle["animation"] {
  const a = { ...s.animation };
  if (s.reveal === "word") {
    a.pageIn = "none";
    a.wordIn = o;
  } else {
    a.wordIn = a.wordIn === "pop" && o === "pop" ? "pop" : a.wordIn === "wipe" && o !== "none" ? "wipe" : "none";
    a.pageIn = o;
    a.pageInSec = o === "pop" ? Math.max(a.pageInSec, 0.12) : 0.1;
  }
  return a;
}

describe("Customize animations", () => {
  it("None, Pop and Fade resolve exactly as before on every style, in both doc versions", () => {
    for (const v of [LEGACY_DOC_VERSION, DOC_VERSION]) {
      for (const id of IDS) {
        for (const o of ["none", "pop", "fade"] as const) {
          expect(anim(id, o, v), `${id} ${o} v${v}`).toEqual(before(getPreset(id, v)!, o));
        }
        // no choice: the style's own
        expect(anim(id, undefined, v)).toEqual(getPreset(id, v)!.animation);
      }
    }
  });

  it("the page entrances: Rise, Bounce and Stomp come in like the styles that have them", () => {
    expect(anim("power", "rise")).toMatchObject({ pageIn: "rise", pageInSec: 0.22, wordIn: "none" });
    expect(anim("power", "bounce")).toMatchObject({ pageIn: "bounce", pageInSec: 0.24 });
    expect(anim("punch", "stomp")).toMatchObject({ pageIn: "stomp", pageInSec: 0.18 });
    // a style's own entrance keeps its own pace (Retro rises in 0.2 s, Sticker bounces in 0.24 s)
    expect(anim("retro", "rise")).toEqual(getPreset("retro")!.animation);
    expect(anim("sticker", "bounce")).toEqual(getPreset("sticker")!.animation);
    // Mega's spoken word pops only with Pop
    expect(anim("mega", "pop").wordIn).toBe("pop");
    expect(anim("mega", "bounce").wordIn).toBe("none");
  });

  it("a style's own wipe (Marker, Underline, Scribble) stays with every entrance and goes with None", () => {
    for (const id of ["marker", "underline", "scribble"] as const) {
      expect(getPreset(id)!.animation.wordIn).toBe("wipe");
      for (const o of ["pop", "fade", "rise", "bounce", "stomp"]) {
        expect(anim(id, o), `${id} ${o}`).toMatchObject({ pageIn: o, wordIn: "wipe", wordInSec: getPreset(id)!.animation.wordInSec });
      }
      expect(anim(id, "none")).toMatchObject({ pageIn: "none", wordIn: "none" });
    }
  });

  it("a word-by-word style: Typing types each word on (the word-in wipe), at Typewriter's pace or slower", () => {
    const words = IDS.filter(wordByWord);
    expect(words).toEqual(expect.arrayContaining(["reveal", "elegant", "typewriter", "terminal"]));
    for (const id of words) {
      const a = anim(id, "typing");
      expect(a.pageIn, id).toBe("none");
      expect(a.wordIn, id).toBe("wipe");
      expect(a.wordInSec, id).toBe(Math.max(getPreset(id)!.animation.wordInSec, 0.2));
    }
    // Typewriter and Terminal already type: Typing is their own look
    expect(anim("typewriter", "typing")).toEqual(getPreset("typewriter")!.animation);
    expect(anim("terminal", "typing")).toEqual(getPreset("terminal")!.animation);
  });

  it("each style's row offers its kind's choices, and its own animation is one of them", () => {
    expect(PAGE_ANIMATIONS).toEqual(["none", "pop", "fade", "rise", "bounce", "stomp"]);
    expect(WORD_ANIMATIONS).toEqual(["none", "pop", "fade", "typing"]);
    for (const id of IDS) {
      const s = getPreset(id)!;
      const row: readonly string[] = wordByWord(id) ? WORD_ANIMATIONS : PAGE_ANIMATIONS;
      expect(row, id).toContain(ownAnimation(s));
    }
    expect(ownAnimation(getPreset("power")!)).toBe("pop");
    expect(ownAnimation(getPreset("sticker")!)).toBe("bounce");
    expect(ownAnimation(getPreset("cinema")!)).toBe("fade");
    expect(ownAnimation(getPreset("lightbold")!)).toBe("none");
    expect(ownAnimation(getPreset("reveal")!)).toBe("pop");
    expect(ownAnimation(getPreset("elegant")!)).toBe("fade");
    expect(ownAnimation(getPreset("typewriter")!)).toBe("typing");
  });

  it("a stored choice the style does not offer maps to the nearest one (a style change keeps the overrides)", () => {
    expect(animationChoice("stomp", true)).toBe("pop");
    expect(animationChoice("rise", true)).toBe("pop");
    expect(animationChoice("typing", false)).toBe("fade");
    expect(animationChoice("bounce", false)).toBe("bounce");
    expect(animationChoice(undefined, false)).toBeNull();
    expect(animationChoice("wipe", false)).toBeNull();
    expect(animationChoice("wipe", true)).toBeNull();
    expect(anim("reveal", "bounce")).toMatchObject({ pageIn: "none", wordIn: "pop" });
    expect(anim("power", "typing")).toMatchObject({ pageIn: "fade", pageInSec: 0.1, wordIn: "none" });
    expect(anim("marker", "typing")).toMatchObject({ pageIn: "fade", wordIn: "wipe" });
    // anything else is ignored: the style's own
    expect(anim("power", "wipe")).toEqual(getPreset("power")!.animation);
    expect(anim("power", "Rise")).toEqual(getPreset("power")!.animation);
  });

  it("the band styles take every entrance (the band itself never scales: draw.ts)", () => {
    for (const id of ["news", "cinema"] as const) {
      for (const o of ["rise", "bounce", "stomp"]) expect(anim(id, o).pageIn).toBe(o);
    }
  });
});
