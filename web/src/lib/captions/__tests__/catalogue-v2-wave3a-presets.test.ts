/**
 * Catalogue v2, wave 3a: the nine new presets (Light & Bold, Serif Mix,
 * Magazine, Script, Notes, Retro, Typewriter, 8-Bit, Terminal) as the
 * approved catalogue specifies them: ids after wave 2, the picker
 * sections, the looks' key data, lower case and the spoken word in
 * another face where the catalogue asks for them, per-language
 * availability (catalogue §10) and every state of every look inside its
 * pageBounds in the languages it captions. The engine rules they use are
 * pinned on synthetic styles in highlight-font.test.ts and layout.test.ts;
 * the 28 existing presets don't change.
 */
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";
import { beforeAll, describe, expect, it } from "vitest";
import { drawPage, pageBounds } from "../draw";
import { ANIM_STEPS, drawCaptions } from "../engine";
import { cssFont, ensureFonts, faceChain } from "../fonts";
import { buildPages, layoutPage } from "../layout";
import { nodeFontLoader } from "../node/fonts";
import { PRESET_NAMES } from "../presetNames";
import { LAUNCH_PRESETS, PRESET_GROUPS, SHIPPED_PRESETS, getPreset, listPresets, resolveStyle } from "../presets";
import samples from "../samples.json";
import { presetSupport } from "../scripts";
import type { Ctx2D, PresetId } from "../types";
import { FONTS_DIR, loadRealFonts, timed } from "./helpers";

const NEW = ["lightbold", "serifmix", "magazine", "script", "notes", "retro", "typewriter", "pixel", "terminal"] as const;
const W = 540;
const H = 960;
const LANGS = ["en", "de", "ru"] as const;
type Ctx = Ctx2D & { getImageData(x: number, y: number, w: number, h: number): { data: Uint8ClampedArray } };
const loader = nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR });
/** The first eight words of the language's sample line (umlauts, ß, Ё). */
const wordsOf = (lang: string) => (samples.samples as Record<string, string>)[lang].split(/\s+/).slice(0, 8).join(" ");
const offered = (id: string, lang: string) => presetSupport(id, lang).level !== "unavailable";

beforeAll(async () => {
  loadRealFonts();
  for (const id of NEW) {
    for (const lang of LANGS) {
      if (!offered(id, lang)) continue;
      const st = await ensureFonts(resolveStyle(id, {}, { W, H })!, { lang, text: wordsOf(lang).split(" "), loader });
      expect(st.ok, `${id} ${lang}`).toBe(true);
      expect(st.uncovered, `${id} ${lang}`).toEqual([]);
    }
  }
}, 120_000);

describe("catalogue v2 presets (wave 3a)", () => {
  it("append the nine after wave 2, the shipped twelve unchanged", () => {
    expect(LAUNCH_PRESETS.slice(28)).toEqual(NEW);
    expect(LAUNCH_PRESETS).toHaveLength(37);
    expect(SHIPPED_PRESETS).toEqual(LAUNCH_PRESETS.slice(0, 12));
    expect(LAUNCH_PRESETS as readonly string[]).not.toContain("cyber");
  });

  it("sit in the catalogue's sections at their picker places", () => {
    const where = (id: PresetId) => {
      const g = PRESET_GROUPS.find((x) => x.presets.includes(id))!;
      return `${g.id}:${g.presets.indexOf(id) + 1}`;
    };
    expect(NEW.map(where)).toEqual([
      "sync:8", // Light & Bold after Scribble
      "style:2", // Serif Mix … Typewriter after Elegant
      "style:3",
      "style:4",
      "style:5",
      "style:6",
      "style:7",
      "fx:5", // 8-Bit and Terminal after Glitch
      "fx:6",
    ]);
    expect(PRESET_GROUPS.map((g) => g.presets.length)).toEqual([10, 8, 6, 7, 6]);
  });

  it("draw with the catalogue's faces, cases, surfaces and markings, every box sized from the ink", () => {
    const look = (id: PresetId) => {
      const s = getPreset(id)!;
      return [s.font.id, s.font.case, s.box?.mode ?? "-", s.highlight.mode, s.reveal, s.boxFit];
    };
    expect(Object.fromEntries(NEW.map((id) => [id, look(id)]))).toEqual({
      lightbold: ["montserrat-300", "lower", "-", "font", "page", "ink"],
      serifmix: ["instrument-serif-400i", "none", "-", "font", "page", "ink"],
      magazine: ["montserrat-800", "upper", "line", "font", "page", "ink"],
      script: ["pacifico-400", "none", "-", "color", "page", "ink"],
      notes: ["gloria-hallelujah-400", "lower", "-", "color", "page", "ink"],
      retro: ["fraunces-900s", "none", "-", "color", "page", "ink"],
      typewriter: ["courier-prime-700", "none", "line", "none", "word", "ink"],
      pixel: ["jersey-10-400", "upper", "-", "color", "page", "ink"],
      terminal: ["vt323-400", "none", "line", "box", "word", "ink"],
    });
    // the spoken word's faces; Magazine's is the shipped elegant serif under its production id
    expect(NEW.map((id) => getPreset(id)!.highlight.fontId ?? "-")).toEqual(
      ["montserrat-800", "oswald-700", "elegant-serif-800i", "-", "-", "-", "-", "-", "-"],
    );
    // the share of its width the spoken word keeps at least (catalogue §1 #5): Light & Bold 95 %,
    // the others the default 90 % (Magazine's serif is narrower than its capitals anyway)
    expect(NEW.map((id) => getPreset(id)!.highlight.keep ?? "-")).toEqual([0.95, "-", "-", "-", "-", "-", "-", "-", "-"]);
    const src = fs.readFileSync(fileURLToPath(new URL("../presets.ts", import.meta.url)), "utf8");
    expect(/playfair/i.test(src)).toBe(false);
    expect(getPreset("retro")!.shadows).toEqual([
      { color: "#7A2414", opacity: 1, dx: 0.075, dy: 0.075 },
      { color: "#F08A2C", opacity: 1, dx: 0.04, dy: 0.04 },
    ]);
    expect(getPreset("retro")!.animation.pageIn).toBe("rise");
    expect(getPreset("pixel")!.animation.pageIn).toBe("pop");
    // typed in word by word
    for (const id of ["typewriter", "terminal"] as const) {
      expect(getPreset(id)!.animation, id).toMatchObject({ pageIn: "none", wordIn: "wipe" });
    }
    // Terminal's chip keeps its dark text on any highlight colour (every swatch it offers is light)
    const t = resolveStyle("terminal", { highlightColor: "#FFE600" })!.highlight;
    expect([t.boxColor, t.textColor, t.textFollows]).toEqual(["#FFE600", "#050A06", undefined]);
  });

  it("offer a highlight row on all but Typewriter; none colours numbers", () => {
    const info = Object.fromEntries(listPresets().map((p) => [p.id, p]));
    for (const id of NEW) expect(info[id].hasHighlight, id).toBe(id !== "typewriter");
    expect(NEW.filter((id) => info[id].hasEmphasis)).toEqual([]);
  });

  it("a highlight colour colours the spoken word of a face-changing look, nothing moves", () => {
    const own = resolveStyle("lightbold")!;
    const pink = resolveStyle("lightbold", { highlightColor: "#FF5CA8" })!;
    expect(pink.highlight).toEqual({ mode: "font", fontId: "montserrat-800", keep: 0.95, color: "#FF5CA8" });
    const words = timed(wordsOf("de"));
    const a = layoutPage(buildPages(words, own, { W, H, lang: "de" })[0], own, { W, H, lang: "de" });
    const b = layoutPage(buildPages(words, pink, { W, H, lang: "de" })[0], pink, { W, H, lang: "de" });
    expect(b.lines).toEqual(a.lines);
  });

  it("lower the text of Light & Bold and Notes (Turkish with its own dotless ı), keep ß", () => {
    const text = (id: PresetId, lang: string, line: string) => {
      const s = resolveStyle(id, {}, { W, H })!;
      const page = buildPages(timed(line), s, { W, H, lang })[0];
      return layoutPage(page, s, { W, H, lang }).lines.flatMap((l) => l.words.map((w) => w.text));
    };
    expect(text("lightbold", "de", "GROSSE Straße")).toEqual(["grosse", "straße"]);
    expect(text("notes", "tr", "IŞIK İstanbul")).toEqual(["ışık", "istanbul"]);
    expect(text("lightbold", "en", "İstanbul")).toEqual(["istanbul"]);
    // the other seven keep their case
    expect(text("script", "en", "Hello World")).toEqual(["Hello", "World"]);
    expect(text("pixel", "en", "Hello World")).toEqual(["HELLO", "WORLD"]);
  });

  it("have German and English names from the catalogue", () => {
    expect(NEW.map((id) => PRESET_NAMES.de[id].name)).toEqual(
      ["Leicht & Fett", "Serifen-Mix", "Magazin", "Schreibschrift", "Notizen", "Retro", "Schreibmaschine", "8-Bit", "Terminal"],
    );
    expect(NEW.map((id) => PRESET_NAMES.en[id].name)).toEqual(
      ["Light & Bold", "Serif Mix", "Magazine", "Script", "Notes", "Retro", "Typewriter", "8-Bit", "Terminal"],
    );
  });
});

describe("per-language availability (catalogue §10)", () => {
  const level = (id: string, lang: string) => presetSupport(id, lang).level[0].toUpperCase();
  it.each([
    // id          ru   uk   hi   ja   ko   zh   vi   ro
    // vi (wave 3b): the five whose faces have every Vietnamese letter draw them from the faces'
    // Vietnamese subsets; the other four faces lack them (catalogue §10)
    ["lightbold", "N", "N", "U", "U", "U", "U", "N", "N"],
    ["serifmix", "U", "U", "U", "U", "U", "U", "U", "N"],
    ["magazine", "N", "N", "U", "U", "U", "U", "N", "N"],
    ["script", "N", "N", "U", "U", "U", "U", "N", "N"],
    ["notes", "U", "U", "U", "U", "U", "U", "U", "U"],
    ["retro", "U", "U", "U", "U", "U", "U", "N", "N"],
    ["typewriter", "U", "U", "U", "F", "F", "F", "U", "N"],
    ["pixel", "U", "U", "U", "U", "U", "U", "U", "N"],
    ["terminal", "U", "U", "U", "F", "F", "F", "N", "N"],
  ])("%s", (id, ...want) => {
    expect(["ru", "uk", "hi", "ja", "ko", "zh", "vi", "ro"].map((l) => level(id, l))).toEqual(want);
  });

  it("caption CJK in Typewriter and Terminal with the job's Noto subset", () => {
    expect(presetSupport("typewriter", "ja")).toMatchObject({ level: "fallback", font: "noto-sans-jp-800", deferred: true });
    expect(presetSupport("terminal", "ko")).toMatchObject({ level: "fallback", font: "noto-sans-kr-800", deferred: true });
  });

  it("every Latin language of the UI is offered in all nine (Notes too: Romanian is a gap, not a UI language)", () => {
    for (const id of NEW) {
      for (const lang of ["en", "de", "es", "fr", "it", "pt", "nl", "pl", "tr", "id"]) {
        expect(presetSupport(id, lang).level, `${id} ${lang}`).toBe("native");
      }
    }
  });
});

describe("drawing", () => {
  const canvas = createCanvas(W, H);
  const ctx = canvas.getContext("2d") as unknown as Ctx;

  it("Script: every word is laid out at the width the canvas draws it (HarfBuzz widths, wave 3b)", async () => {
    const style = resolveStyle("script", {}, { W, H })!;
    for (const lang of ["en", "de", "ru", "vi"]) {
      const words = lang === "en" ? timed("Nobody waits ten seconds for you, così? où, il el") : timed((samples.samples as Record<string, string>)[lang]);
      const st = await ensureFonts(style, { lang, text: words.map((w) => w.text), loader });
      expect(st.ok, lang).toBe(true);
      for (const page of buildPages(words, style, { W, H, lang })) {
        const l = layoutPage(page, style, { W, H, lang });
        expect(l.approximate, lang).toBe(false);
        for (const r of l.lines.flatMap((x) => x.words)) {
          ctx.font = cssFont(faceChain(style.font.id, lang, page.words[r.k].script), r.px);
          // the drawn width is the slot the layout gave it (the canvas's own HarfBuzz, the served .ttf)
          expect(Math.abs(ctx.measureText!(r.text).width - r.width), `${lang} ${r.text}`).toBeLessThan(0.05);
        }
      }
    }
  });

  function inkBounds(d: Uint8ClampedArray) {
    let x0 = W,
      y0 = H,
      x1 = -1,
      y1 = -1;
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        if (d[(y * W + x) * 4 + 3] === 0) continue;
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
      }
    }
    return x1 < 0 ? null : { x0, y0, x1, y1 };
  }

  it.each(NEW)("%s: every state of every page inside pageBounds, in each language it captions", (id) => {
    const style = resolveStyle(id, {}, { W, H })!;
    const A = style.animation;
    let drawn = 0;
    for (const lang of LANGS) {
      if (!offered(id, lang)) continue;
      const words = timed(wordsOf(lang));
      const pages = buildPages(words, style, { W, H, lang });
      for (const w of words) {
        for (let k = 0; k <= ANIM_STEPS; k++) {
          const t = w.start + (k < ANIM_STEPS ? ((k + 0.5) / ANIM_STEPS) * Math.max(A.pageInSec, A.wordInSec, 0.01) : 0.25);
          ctx.clearRect(0, 0, W, H);
          const res = drawCaptions(ctx, pages, t, style, { W, H, lang });
          if (!res) continue;
          const ink = inkBounds(ctx.getImageData(0, 0, W, H).data);
          if (!ink) continue;
          drawn++;
          const b = pageBounds(res.layout, style);
          const msg = `${id} ${lang} t=${t.toFixed(3)} ${JSON.stringify(ink)} in ${JSON.stringify(b)}`;
          expect(ink.x0, msg).toBeGreaterThanOrEqual(b.x);
          expect(ink.y0, msg).toBeGreaterThanOrEqual(b.y);
          expect(ink.x1, msg).toBeLessThan(b.x + b.w);
          expect(ink.y1, msg).toBeLessThan(b.y + b.h);
          // inside the frame, with room: nothing of a 9:16 caption is cut at the frame's edge
          expect(ink.x0, msg).toBeGreaterThan(0);
          expect(ink.x1, msg).toBeLessThan(W - 1);
        }
      }
    }
    expect(drawn).toBeGreaterThan(20);
  }, 120_000);

  it("Typewriter types each word in: the strip holds only the words already spoken, the new one typed from the left", () => {
    const style = resolveStyle("typewriter", {}, { W, H })!;
    const words = timed("one two three four");
    const pages = buildPages(words, style, { W, H, lang: "en" });
    // the dark letters on the cream strip (the strip itself is opaque everywhere it reaches)
    const inkAt = (t: number) => {
      ctx.clearRect(0, 0, W, H);
      drawCaptions(ctx, pages, t, style, { W, H, lang: "en" });
      const d = ctx.getImageData(0, 0, W, H).data;
      let n = 0;
      for (let i = 0; i < d.length; i += 4) n += d[i + 3] > 200 && d[i] < 96 ? 1 : 0;
      return n;
    };
    const settled = words.map((w) => inkAt(w.start + 0.3));
    for (let i = 1; i < settled.length; i++) expect(settled[i], `word ${i}`).toBeGreaterThan(settled[i - 1]);
    // halfway through the wipe the word is partly typed
    const mid = inkAt(words[1].start + style.animation.wordInSec / 2);
    expect(mid).toBeGreaterThan(settled[0]);
    expect(mid).toBeLessThan(settled[1]);
  });

  it.each(["typewriter", "terminal"] as const)("%s: the line's strip ends where the spoken word is typed to, growing with it", (id) => {
    const style = resolveStyle(id, {}, { W, H })!;
    const [page] = buildPages(timed("one two three four"), style, { W, H, lang: "en" });
    const layout = layoutPage(page, style, { W, H, lang: "en" });
    const r = layout.lines[0].words[3];
    const padX = style.box!.padX * layout.px;
    // the strip's right edge on a row through the middle of the letters, left of any later word
    const rightEdge = (wordP: number) => {
      ctx.clearRect(0, 0, W, H);
      drawPage(ctx, page, layout, style, { active: 3, pageP: 1, wordP }, "en");
      const y = Math.round(r.baseline - r.px * 0.3);
      const d = ctx.getImageData(0, y, W, 1).data;
      let x1 = -1;
      for (let x = 0; x < W; x++) if (d[x * 4 + 3] > 0) x1 = x;
      return x1;
    };
    const steps = Array.from({ length: ANIM_STEPS }, (_, k) => (k + 0.5) / ANIM_STEPS).concat(1);
    const edges = steps.map(rightEdge);
    steps.forEach((p, i) => {
      // the box's antialiased edge: within a pixel of where the letters are typed to, plus the padding
      expect(Math.abs(edges[i] + 1 - (r.x + r.width * p + padX)), `${id} wordP=${p}`).toBeLessThanOrEqual(1.5);
      if (i) expect(edges[i], `${id} grows`).toBeGreaterThan(edges[i - 1]);
    });
  });
});
