import fs from "node:fs";
import path from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { cssFont, ensureFonts, faceChain, type FontLoader } from "../fonts";
import { fontTables, getFont, parseUnicodeRange, type Face } from "../metrics";
import { resolveStyle } from "../presets";
import { hasShapingFont, shaperReady } from "../shape-hb";
import type { CaptionStyle } from "../types";
import { FONTS_DIR, loadRealFonts } from "./helpers";

const style = (id: string) => resolveStyle(id, {}, { W: 1080, H: 1920 }) as CaptionStyle;

function fakeLoader(fail: string[] = []) {
  const calls: string[] = [];
  const loader: FontLoader = {
    async load(face: Face) {
      calls.push(face.key);
      if (fail.includes(face.key)) throw new Error("network");
    },
    async bytes(face: Face) {
      return fs.readFileSync(path.join(FONTS_DIR, face.file));
    },
  };
  return { loader, calls };
}

beforeAll(() => {
  loadRealFonts();
});

describe("fonts.json manifest", () => {
  it("lists the ten launch fonts, the four of wave 2, the eight of wave 3a, their subsets and the deferred CJK fonts", () => {
    const t = fontTables()!;
    expect(Object.keys(t.fonts).sort()).toEqual(
      [
        "anton-400",
        "bangers-400",
        "inter-display-700",
        "luckiest-guy-400",
        "montserrat-800",
        "montserrat-900",
        "elegant-serif-800i",
        "poppins-800",
        "poppins-900",
        "rubik-800",
        // wave 2
        "oswald-700",
        "instrument-serif-400",
        "baloo-2-800",
        "native-sans-700",
        // wave 3a
        "montserrat-300",
        "instrument-serif-400i",
        "pacifico-400",
        "gloria-hallelujah-400",
        "fraunces-900s",
        "courier-prime-700",
        "jersey-10-400",
        "vt323-400",
      ].sort(),
    );
    expect(Object.keys(t.deferred).sort()).toEqual(["noto-sans-jp-800", "noto-sans-kr-800", "noto-sans-sc-800"]);
    for (const [id, f] of Object.entries(t.fonts)) {
      expect(f.subsets.latin, id).toBeDefined();
      for (const s of Object.values(f.subsets)) {
        expect(fs.existsSync(path.join(FONTS_DIR, s.file)), s.file).toBe(true);
        expect(fs.statSync(path.join(FONTS_DIR, s.file)).size).toBe(s.bytes);
      }
    }
    expect(Object.keys(t.fonts["montserrat-900"].subsets)).toEqual(["latin", "cyrillic"]);
    expect(Object.keys(t.fonts["poppins-800"].subsets)).toEqual(["latin", "devanagari"]);
    expect(Object.keys(t.fonts["bangers-400"].subsets)).toEqual(["latin"]);
    expect(Object.keys(t.fonts["oswald-700"].subsets)).toEqual(["latin", "cyrillic"]);
    expect(Object.keys(t.fonts["instrument-serif-400"].subsets)).toEqual(["latin"]);
    expect(Object.keys(t.fonts["baloo-2-800"].subsets)).toEqual(["latin", "devanagari"]);
    expect(Object.keys(t.fonts["native-sans-700"].subsets)).toEqual(["latin", "cyrillic"]);
    expect(Object.keys(t.fonts["montserrat-300"].subsets)).toEqual(["latin", "cyrillic"]);
    expect(Object.keys(t.fonts["pacifico-400"].subsets)).toEqual(["latin", "cyrillic"]);
    for (const id of ["instrument-serif-400i", "gloria-hallelujah-400", "fraunces-900s", "courier-prime-700", "jersey-10-400", "vt323-400"])
      expect(Object.keys(t.fonts[id].subsets), id).toEqual(["latin"]);
    // no Vietnamese subset in this wave: no latin subset carries Ạ…ỹ (U+1EA0-1EF9) or Ơ / Ư
    for (const f of Object.values(t.fonts)) {
      const cps = parseUnicodeRange(f.subsets.latin.unicodeRange);
      expect([0x1ea0, 0x1ef9, 0x01a0, 0x01af].some((cp) => cps.has(cp)), f.name).toBe(false);
    }
  });

  it("serves no file, family or font id under a Reserved Font Name, and serves every licence", () => {
    const t = fontTables()!;
    // a Reserved Font Name (Playfair Display), and no platform name either (CC Native Sans)
    const reserved = /playfair|tiktok/i;
    for (const [id, f] of Object.entries(t.fonts)) {
      expect(id).not.toMatch(reserved);
      expect(f.name).not.toMatch(reserved);
      for (const s of Object.values(f.subsets)) {
        expect(s.family).not.toMatch(reserved);
        expect(s.file).not.toMatch(reserved);
      }
    }
    // the licence files go with the fonts (OFL / Apache)
    const licences = fs.readdirSync(path.join(FONTS_DIR, "LICENSES"));
    expect(licences).toContain("LuckiestGuy-LICENSE.txt");
    expect(licences).toContain("PlayfairDisplay-OFL.txt");
    expect(licences.length).toBeGreaterThanOrEqual(11);
    // and a notice of what each served file is and how it was changed (OFL; Apache-2.0 §4(b))
    const notice = fs.readFileSync(path.join(FONTS_DIR, "LICENSES", "NOTICE.txt"), "utf8");
    const lucky = notice.split("\n\n").find((b) => b.startsWith("luckiest-guy-400:"));
    expect(lucky).toContain("luckiest-guy-400.latin.woff2");
    expect(lucky).toContain("Licence: Apache-2.0, LuckiestGuy-LICENSE.txt");
    expect(lucky).toMatch(/\n {2}Modified: subset to latin/);
    for (const id of Object.keys(fontTables()!.fonts)) expect(notice, id).toContain(`\n${id}: `);
  });

  it("keeps the budgets: default style ≤ 60 KB, all latin tile fonts ≤ 600 KB", () => {
    const t = fontTables()!;
    expect(t.fonts[t.defaultFont].subsets.latin.bytes).toBeLessThanOrEqual(60 * 1024);
    const latin = Object.values(t.fonts).reduce((s, f) => s + f.subsets.latin.bytes, 0);
    expect(latin).toBeLessThanOrEqual(600 * 1024);
  });
});

describe("face chains", () => {
  it("puts the face of the word's script first", () => {
    const cyr = faceChain("poppins-800", "ru", "cyrillic").map((f) => f.key);
    expect(cyr[0]).toBe("montserrat-800:cyrillic"); // Poppins has no Cyrillic: same-weight fallback
    expect(cyr).toContain("poppins-800:latin");
    const lat = faceChain("poppins-800", "ru", "latin").map((f) => f.key);
    expect(lat[0]).toBe("poppins-800:latin");
    const hi = faceChain("inter-display-700", "hi", "devanagari").map((f) => f.key);
    expect(hi[0]).toBe("poppins-800:devanagari"); // Subtitle/Minimal in Hindi: Poppins
  });

  it("builds a CSS font list with a generic family last", () => {
    const f = cssFont(faceChain("montserrat-900", "en", "latin"), 97.2);
    expect(f.startsWith('97.2px "cc-montserrat-900-latin", "cc-montserrat-900-cyrillic"')).toBe(true);
    expect(f.endsWith(", sans-serif")).toBe(true);
  });
});

describe("ensureFonts", () => {
  it("loads only the faces the text needs", async () => {
    const { loader, calls } = fakeLoader();
    const st = await ensureFonts(style("power"), { lang: "ru", text: ["ПРИВЕТ, КАК ДЕЛА?"], loader });
    expect(st.ok).toBe(true);
    expect(calls).toEqual(["montserrat-900:cyrillic"]);
    const mixed = fakeLoader();
    await ensureFonts(style("power"), { lang: "ru", text: "привет hello", loader: mixed.loader });
    expect(mixed.calls.sort()).toEqual(["montserrat-900:cyrillic", "montserrat-900:latin"]);
  });

  it("lowers the text like the layout does before choosing faces (Customize \"aa\")", async () => {
    const lower = { ...style("power"), font: { ...style("power").font, case: "lower" as const } };
    const { loader, calls } = fakeLoader();
    const st = await ensureFonts(lower, { lang: "tr", text: ["IŞIK İSTANBUL"], loader });
    expect(st.ok).toBe(true);
    expect(st.uncovered).toEqual([]);
    expect(calls).toEqual(["montserrat-900:latin"]);
    // elsewhere İ becomes a plain i: no U+0307 to report as uncovered
    const en = await ensureFonts(lower, { lang: "en", text: "İSTANBUL", loader: fakeLoader().loader });
    expect(en.uncovered).toEqual([]);
  });

  it("without text loads the script's face and Latin", async () => {
    const { loader, calls } = fakeLoader();
    await ensureFonts(style("karaoke"), { lang: "ru", loader });
    expect(calls.sort()).toEqual(["montserrat-800:cyrillic", "poppins-800:latin"]);
  });

  it("loads HarfBuzz and the shaping bytes for Devanagari", async () => {
    const { loader, calls } = fakeLoader();
    const st = await ensureFonts(style("karaoke"), { lang: "hi", text: "नमस्ते दुनिया", loader });
    expect(st.ok).toBe(true);
    expect(calls).toEqual(["poppins-800:devanagari"]);
    expect(shaperReady()).toBe(true);
    expect(hasShapingFont("poppins-800:devanagari")).toBe(true);
  });

  it("reports a deferred CJK font instead of failing", async () => {
    const { loader } = fakeLoader();
    const st = await ensureFonts(style("power"), { lang: "ja", text: "こんにちは", loader });
    expect(st.ok).toBe(true);
    expect(st.deferred).toEqual(["noto-sans-jp-800"]);
    expect(st.uncovered.length).toBe(5);
  });

  it("retries a failed face once, then reports it", async () => {
    const { loader, calls } = fakeLoader(["anton-400:latin"]);
    const st = await ensureFonts(style("punch"), { lang: "en", text: "HELLO", loader });
    expect(st.ok).toBe(false);
    expect(st.failed.map((f) => f.face)).toEqual(["anton-400:latin"]);
    expect(calls).toEqual(["anton-400:latin", "anton-400:latin"]);
  });

  it("the browser's loader is made once: every edit's prepare doesn't add the faces again, a failed one is asked for again (preview-8)", async () => {
    const g = globalThis as unknown as { FontFace?: unknown; fonts?: unknown };
    const made: string[] = [];
    const added: unknown[] = [];
    let failNext = false;
    class FakeFace {
      constructor(public family: string) {
        made.push(family);
      }
      async load() {
        if (failNext) {
          failNext = false;
          throw new Error("network");
        }
        return this;
      }
    }
    const before = { FontFace: g.FontFace, fonts: g.fonts };
    g.FontFace = FakeFace;
    g.fonts = { add: (f: unknown) => added.push(f) };
    try {
      for (let i = 0; i < 5; i++) {
        const st = await ensureFonts(style("power"), { lang: "en", text: `edit ${i}` });
        expect(st.ok).toBe(true);
      }
      expect(made).toHaveLength(1);
      expect(added).toHaveLength(1);
      // a face that fails twice (the load and its retry) is reported, and
      // loaded again on the next call (no cached failure)
      const other = style("punch");
      failNext = true;
      const first = await ensureFonts(other, { lang: "en", text: "HELLO" });
      expect(first.ok).toBe(true); // its one retry got it
      expect(made).toHaveLength(3);
      await ensureFonts(other, { lang: "en", text: "HELLO" });
      expect(made).toHaveLength(3);
    } finally {
      g.FontFace = before.FontFace;
      g.fonts = before.fonts;
    }
  });

  it("does nothing for captions off", async () => {
    const { loader, calls } = fakeLoader();
    const st = await ensureFonts({ presetId: "none", font: style("power").font }, { lang: "en", text: "x", loader });
    expect(st.ok).toBe(true);
    expect(calls).toEqual([]);
    expect(getFont("montserrat-900")).toBeDefined();
  });
});
