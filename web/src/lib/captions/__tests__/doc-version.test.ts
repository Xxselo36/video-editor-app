/**
 * The doc version picks the rules (catalogue v2 §4, wave 3b): docs of
 * version 2 — every project made before — resolve the twelve shipped
 * presets exactly as bbe16a6 (caption wave 2) did, with every override
 * set the parity suites use; docs of version 3 get the new rules.
 */
import { createHash } from "node:crypto";
import { beforeAll, describe, expect, it } from "vitest";
import { ensureFonts, faceChain, type FontLoader } from "../fonts";
import { buildPages, layoutPage } from "../layout";
import {
  DOC_VERSION,
  LAUNCH_PRESETS,
  LEGACY_DOC_VERSION,
  SHIPPED_PRESETS,
  docRules,
  getPreset,
  listPresets,
  resolveStyle,
} from "../presets";
import { presetSupport } from "../scripts";
import type { StyleOverrides } from "../types";
import fixture from "./shipped-v2-bbe16a6.json";
import { loadRealFonts, timed } from "./helpers";

const canon = (v: unknown): string =>
  Array.isArray(v)
    ? `[${v.map(canon).join(",")}]`
    : v && typeof v === "object"
      ? `{${Object.keys(v)
          .sort()
          .map((k) => `${JSON.stringify(k)}:${canon((v as Record<string, unknown>)[k])}`)
          .join(",")}}`
      : JSON.stringify(v);
const digest = (v: unknown) => createHash("sha256").update(canon(v)).digest("hex").slice(0, 16);

const F = fixture as { sets: StyleOverrides[]; frames: { W: number; H: number }[]; cells: Record<string, string> };

describe("docs of version 2 keep the twelve shipped presets as bbe16a6 drew them", () => {
  it("covers every shipped preset × override set × frame", () => {
    expect(Object.keys(F.cells)).toHaveLength(SHIPPED_PRESETS.length * F.sets.length * F.frames.length);
  });

  it.each(SHIPPED_PRESETS)("%s", (id) => {
    for (const [i, o] of F.sets.entries()) {
      for (const f of F.frames) {
        const key = `${id}|${i}|${f.W}x${f.H}`;
        // explicitly version 2, and the default (a caller without a doc)
        expect(digest(resolveStyle(id, o, f, { docVersion: 2 })), key).toBe(F.cells[key]);
        expect(digest(resolveStyle(id, o, f)), key).toBe(F.cells[key]);
      }
    }
  });

  it("a doc without a version, or an older or malformed one, follows the rules of version 2", () => {
    expect([undefined, null, 1, 2, 2.5, "3", Number.NaN].map(docRules)).toEqual([2, 2, 2, 2, 2, 2, 2]);
    expect([3, 4].map(docRules)).toEqual([3, 3]);
    expect(LEGACY_DOC_VERSION).toBe(2);
    expect(DOC_VERSION).toBe(3);
  });
});

describe("docs of version 3", () => {
  const v3 = (id: string, o: StyleOverrides = {}) => resolveStyle(id, o, undefined, { docVersion: 3 })!;
  const v2 = (id: string, o: StyleOverrides = {}) => resolveStyle(id, o, undefined, { docVersion: 2 })!;

  it("Minimal, Subtitle Bar and Elegant mark the spoken word once a colour is picked", () => {
    for (const id of ["minimal", "subtitle", "elegant"]) {
      // no colour yet: the spoken word looks like the others, as before
      expect(v3(id).highlight, id).toEqual({ mode: "color" });
      expect(v3(id, { highlightColor: "#FF5CA8" }).highlight, id).toEqual({ mode: "color", color: "#FF5CA8" });
      // version 2: a stored colour stays ignored
      expect(v2(id, { highlightColor: "#FF5CA8" }).highlight, id).toEqual({ mode: "none" });
    }
  });

  it("Subtitle Bar's bar and Highlight Box's chip are sized from the real ink", () => {
    expect(v3("subtitle").boxFit).toBe("ink");
    expect(v3("boxed").boxFit).toBe("ink");
    expect(v2("subtitle").boxFit).toBeUndefined();
    expect(v2("boxed").boxFit).toBeUndefined();
  });

  it("Highlight Box's chip text follows the chip: near-black without an outline on light chips", () => {
    const light = v3("boxed", { highlightColor: "#FFE600" }).highlight;
    expect([light.boxColor, light.textColor, light.stroke]).toEqual(["#FFE600", "#111111", "none"]);
    const dark = v3("boxed", { highlightColor: "#1D4ED8" }).highlight;
    expect([dark.textColor, dark.stroke]).toEqual(["#FFFFFF", undefined]);
    // its own violet chip keeps white text with the outline
    const own = v3("boxed").highlight;
    expect([own.boxColor, own.textColor, own.stroke]).toEqual(["#7C3AED", "#FFFFFF", undefined]);
    // version 2: white text with its outline on any chip
    const old = v2("boxed", { highlightColor: "#FFE600" }).highlight;
    expect([old.textColor, old.stroke, old.textFollows]).toEqual(["#FFFFFF", undefined, undefined]);
  });

  it("One Word and Color Edge draw Cyrillic in Oswald; version 2 keeps the last resort", () => {
    for (const id of ["punch", "edge"]) {
      expect(v3(id).font.fallbacks, id).toEqual({ cyrillic: "oswald-700" });
      expect(v2(id).font.fallbacks, id).toBeUndefined();
      expect(presetSupport(id, "ru", 3), id).toMatchObject({ level: "fallback", font: "oswald-700" });
      expect(presetSupport(id, "uk", 3).level, id).toBe("fallback");
      expect(presetSupport(id, "ru", 2).level, id).toBe("unavailable");
      expect(presetSupport(id, "ru").level, id).toBe("unavailable");
    }
  });

  it("every other preset looks the same in both versions", () => {
    const changed = new Set(["minimal", "subtitle", "elegant", "boxed", "punch", "edge"]);
    for (const id of LAUNCH_PRESETS) {
      if (changed.has(id)) continue;
      for (const o of F.sets) expect(v3(id, o), id).toEqual(v2(id, o));
      for (const lang of ["en", "ru", "uk", "hi", "ja", "vi", "ro"]) {
        expect(presetSupport(id, lang, 3), `${id}/${lang}`).toEqual(presetSupport(id, lang, 2));
      }
    }
  });

  it("listPresets: the highlight row of Minimal, Subtitle Bar and Elegant only from version 3", () => {
    const has = (v: number) => Object.fromEntries(listPresets(undefined, v).map((p) => [p.id, p.hasHighlight]));
    const [old, now] = [has(2), has(3)];
    for (const id of ["minimal", "subtitle", "elegant"]) expect([old[id], now[id]], id).toEqual([false, true]);
    for (const id of LAUNCH_PRESETS) if (!["minimal", "subtitle", "elegant"].includes(id)) expect(now[id], id).toBe(old[id]);
    expect(has(LEGACY_DOC_VERSION)).toEqual(Object.fromEntries(listPresets().map((p) => [p.id, p.hasHighlight])));
  });

  it("getPreset gives the version's rules; a rule never leaks into the shared definitions", () => {
    expect(getPreset("minimal", 3)!.highlight).toEqual({ mode: "color" });
    expect(getPreset("minimal")!.highlight).toEqual({ mode: "none" });
    expect(getPreset("boxed", 3)!.highlight.textFollows).toBe(true);
    expect(getPreset("boxed")!.highlight.textFollows).toBeUndefined();
  });
});

describe("the Oswald fallback in layout and font loading (version 3 only)", () => {
  beforeAll(() => {
    loadRealFonts();
  });
  const W = 540;
  const H = 960;
  const words = timed("ПРИВЕТ КАК ДЕЛА ЁЛКА ҐАНОК ЇЖАК");

  it("the face chain draws Cyrillic in Oswald for a version-3 style, Inter Display for version 2", () => {
    const s3 = resolveStyle("punch", {}, { W, H }, { docVersion: 3 })!;
    const s2 = resolveStyle("punch", {}, { W, H }, { docVersion: 2 })!;
    expect(faceChain(s3.font.id, "ru", "cyrillic", s3.font.fallbacks)[0].key).toBe("oswald-700:cyrillic");
    expect(faceChain(s2.font.id, "ru", "cyrillic", s2.font.fallbacks)[0].key).toBe("inter-display-700:cyrillic");
    // the shared chain (no style fallbacks) is untouched by the version-3 one
    expect(faceChain("anton-400", "ru", "cyrillic")[0].key).toBe("inter-display-700:cyrillic");
  });

  it("lays out and loads Ukrainian in Oswald, every letter covered", async () => {
    const style = resolveStyle("edge", {}, { W, H }, { docVersion: 3 })!;
    const calls: string[] = [];
    const loader: FontLoader = { load: async (f) => void calls.push(f.key) };
    const st = await ensureFonts(style, { lang: "uk", text: words.map((w) => w.text), loader });
    expect(st.ok).toBe(true);
    expect(st.uncovered).toEqual([]);
    expect(calls.sort()).toEqual(["oswald-700:cyrillic"]);
    const pages = buildPages(words, style, { W, H, lang: "uk" });
    const l = layoutPage(pages[0], style, { W, H, lang: "uk" });
    expect(l.approximate).toBe(false);
  });
});
