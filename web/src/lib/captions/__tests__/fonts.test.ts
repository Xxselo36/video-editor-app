import fs from "node:fs";
import path from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { chainFontIds, cssFont, ensureFonts, faceChain, highlightFontId, type FontLoader } from "../fonts";
import { fontTables, getFont, measureText, parseUnicodeRange, type Face } from "../metrics";
import { LAUNCH_PRESETS, resolveStyle } from "../presets";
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
  it("lists the ten launch fonts, the four of wave 2, the eight of wave 3a, the last resort, their subsets and the deferred CJK fonts", () => {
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
        // behind every chain (last-resort.test.ts)
        "last-resort-700",
      ].sort(),
    );
    expect(Object.keys(t.deferred).sort()).toEqual(["noto-sans-jp-800", "noto-sans-kr-800", "noto-sans-sc-800"]);
    for (const [id, f] of Object.entries(t.fonts)) {
      expect(f.subsets[id === "last-resort-700" ? "letters" : "latin"], id).toBeDefined();
      for (const s of Object.values(f.subsets)) {
        expect(fs.existsSync(path.join(FONTS_DIR, s.file)), s.file).toBe(true);
        expect(fs.statSync(path.join(FONTS_DIR, s.file)).size).toBe(s.bytes);
      }
    }
    // "vietnamese" (wave 3b): the fonts with every Vietnamese letter
    expect(Object.keys(t.fonts["montserrat-900"].subsets)).toEqual(["latin", "cyrillic", "vietnamese"]);
    expect(Object.keys(t.fonts["poppins-800"].subsets)).toEqual(["latin", "devanagari"]);
    expect(Object.keys(t.fonts["bangers-400"].subsets)).toEqual(["latin", "vietnamese"]);
    expect(Object.keys(t.fonts["oswald-700"].subsets)).toEqual(["latin", "cyrillic", "vietnamese"]);
    expect(Object.keys(t.fonts["instrument-serif-400"].subsets)).toEqual(["latin"]);
    expect(Object.keys(t.fonts["baloo-2-800"].subsets)).toEqual(["latin", "devanagari", "vietnamese"]);
    expect(Object.keys(t.fonts["native-sans-700"].subsets)).toEqual(["latin", "cyrillic", "vietnamese"]);
    expect(Object.keys(t.fonts["montserrat-300"].subsets)).toEqual(["latin", "cyrillic", "vietnamese"]);
    expect(Object.keys(t.fonts["pacifico-400"].subsets)).toEqual(["latin", "cyrillic", "vietnamese"]);
    for (const id of ["fraunces-900s", "vt323-400"]) expect(Object.keys(t.fonts[id].subsets), id).toEqual(["latin", "vietnamese"]);
    for (const id of ["instrument-serif-400i", "gloria-hallelujah-400", "courier-prime-700", "jersey-10-400"])
      expect(Object.keys(t.fonts[id].subsets), id).toEqual(["latin"]);
    // the latin subsets still carry none of Ạ…ỹ (U+1EA0-1EF9) or Ơ / Ư (they'd cost every Latin user);
    // the Vietnamese ones carry all of them and no letter the latin subset has
    const VI = [0x1a0, 0x1a1, 0x1af, 0x1b0, ...Array.from({ length: 0x1efa - 0x1ea0 }, (_, i) => 0x1ea0 + i)];
    for (const [id, f] of Object.entries(t.fonts)) {
      if (id === "last-resort-700") continue; // its two files hold what no style's font has
      const latin = parseUnicodeRange(f.subsets.latin.unicodeRange);
      expect(VI.some((cp) => latin.has(cp)), f.name).toBe(false);
      if (!f.subsets.vietnamese) continue;
      const vi = parseUnicodeRange(f.subsets.vietnamese.unicodeRange);
      expect(VI.every((cp) => vi.has(cp)), f.name).toBe(true);
      expect([...vi].filter((cp) => latin.has(cp)), f.name).toEqual([]);
    }
  });

  it("every Cyrillic face has Ukrainian's Ґ ґ Є є І і Ї ї (the faces of every style offered for Ukrainian)", () => {
    const t = fontTables()!;
    const uk = [..."ҐґЄєІіЇї"].map((c) => c.codePointAt(0)!);
    const cyrillic = Object.entries(t.fonts).filter(([, f]) => f.subsets.cyrillic);
    expect(cyrillic.length).toBeGreaterThan(8);
    for (const [id, f] of cyrillic) {
      const cps = parseUnicodeRange(f.subsets.cyrillic.unicodeRange);
      expect(uk.filter((cp) => !cps.has(cp)), id).toEqual([]);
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
    const latin = Object.values(t.fonts).reduce((s, f) => s + (f.subsets.latin?.bytes ?? 0), 0);
    expect(latin).toBeLessThanOrEqual(600 * 1024);
    // the last resort, loaded only by a text that needs it
    const { signs, letters } = t.fonts["last-resort-700"].subsets;
    expect(signs.bytes).toBeLessThanOrEqual(20 * 1024);
    expect(signs.bytes + letters.bytes).toBeLessThanOrEqual(90 * 1024);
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

  it("loads a font's Vietnamese face only for the Vietnamese letters the latin face lacks", async () => {
    const { loader, calls } = fakeLoader();
    const st = await ensureFonts(style("power"), { lang: "vi", text: "Được thôi, cảm ơn!", loader });
    expect([st.ok, st.uncovered]).toEqual([true, []]);
    expect(calls.sort()).toEqual(["montserrat-900:latin", "montserrat-900:vietnamese"]);
    // Vietnamese without those letters (đ, ô are Latin Extended-A / Latin-1): the latin face alone
    const plain = fakeLoader();
    await ensureFonts(style("power"), { lang: "vi", text: "Đi thôi", loader: plain.loader });
    expect(plain.calls).toEqual(["montserrat-900:latin"]);
    // a tile before the transcript: the Vietnamese face too
    const tile = fakeLoader();
    await ensureFonts(style("elegant"), { lang: "vi", loader: tile.loader });
    expect(tile.calls.sort()).toEqual(["elegant-serif-800i:latin", "elegant-serif-800i:vietnamese"]);
    // a face without the letters (Karaoke: Poppins): the last resort's, never another font's Vietnamese face
    const none = await ensureFonts(style("karaoke"), { lang: "vi", text: "cảm ơn", loader: fakeLoader().loader });
    expect([none.uncovered, none.loaded]).toEqual([[], ["last-resort-700:letters"]]);
  });

  it("measures a Vietnamese word as runs of the latin and the Vietnamese face, kerned inside each", () => {
    const chain = faceChain("montserrat-900", "vi", "latin");
    expect(chain.map((f) => f.key).slice(0, 3)).toEqual(["montserrat-900:latin", "montserrat-900:cyrillic", "montserrat-900:vietnamese"]);
    const m = getFont("montserrat-900")!;
    const run = (t: string) => [...t].reduce((a, ch, i, all) => a + m.advance(ch.codePointAt(0)!)! + (i ? m.kern(all[i - 1].codePointAt(0)!, ch.codePointAt(0)!) : 0), 0);
    // "được": đ (latin) | ượ (vietnamese) | c (latin)
    expect(measureText("được", chain)).toEqual({ em: run("đ") / m.upm + run("ượ") / m.upm + run("c") / m.upm, approximate: false });
    expect(measureText("Đi", chain).em).toBeCloseTo(run("Đi") / m.upm, 12);
  });

  it("loads HarfBuzz and the bytes of a shaped face (Script's Pacifico); a tile can lay it out without", async () => {
    const tile = fakeLoader();
    const quick = await ensureFonts(style("script"), { lang: "de", text: "Größe, Straße", loader: tile.loader, unshaped: true });
    expect([quick.ok, tile.calls]).toEqual([true, ["pacifico-400:latin"]]);
    expect(hasShapingFont("pacifico-400:latin")).toBe(false);
    const { loader, calls } = fakeLoader();
    const st = await ensureFonts(style("script"), { lang: "de", text: "Größe, Straße", loader });
    expect([st.ok, calls]).toEqual([true, ["pacifico-400:latin"]]);
    expect(shaperReady()).toBe(true);
    expect(hasShapingFont("pacifico-400:latin")).toBe(true);
  });

  it("no style of the 28 before wave 3a reaches a shaped face (their words keep their table widths)", () => {
    for (const id of LAUNCH_PRESETS.slice(0, 28)) {
      for (const docVersion of [2, 3]) {
        const s = resolveStyle(id, {}, undefined, { docVersion })!;
        const alt = highlightFontId(s);
        const ids = [...chainFontIds(s.font.id, s.font.fallbacks), ...(alt ? chainFontIds(alt) : [])];
        for (const fid of ids) expect(getFont(fid)!.faces.some((f) => f.shaped), `${id} ${fid}`).toBe(false);
      }
    }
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
