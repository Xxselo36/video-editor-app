/**
 * Catalogue v2, wave 2: the ten new presets (Headline, Sticker, Banner,
 * Comic, Word Pills, Scribble, Follow Along, Chat, News Bar, Cinema) as
 * the approved catalogue specifies them: ids after wave 1, the picker
 * sections, the looks' key data, Word Pills' chip text that follows its
 * colour, per-language availability (catalogue §10) and every state of
 * every look inside its pageBounds in the languages it captions. The
 * engine rules they use are pinned on synthetic styles in
 * catalogue-v2-wave2.test.ts; the 18 existing presets don't change.
 */
import { createCanvas, GlobalFonts } from "@napi-rs/canvas";
import { beforeAll, describe, expect, it } from "vitest";
import { pageBounds } from "../draw";
import { ANIM_STEPS, drawCaptions } from "../engine";
import { ensureFonts } from "../fonts";
import { buildPages } from "../layout";
import { nodeFontLoader } from "../node/fonts";
import { PRESET_NAMES } from "../presetNames";
import { LAUNCH_PRESETS, PRESET_GROUPS, SHIPPED_PRESETS, getPreset, listPresets, onChipDark, resolveStyle } from "../presets";
import samples from "../samples.json";
import { presetSupport } from "../scripts";
import type { Ctx2D, PresetId } from "../types";
import { FONTS_DIR, loadRealFonts, timed } from "./helpers";

const NEW = ["headline", "sticker", "banner", "comic", "pills", "scribble", "card", "chat", "news", "cinema"] as const;
const W = 540;
const H = 960;
const LANGS = ["de", "ru", "hi"] as const;
type Ctx = Ctx2D & { getImageData(x: number, y: number, w: number, h: number): { data: Uint8ClampedArray } };
const loader = nodeFontLoader(GlobalFonts, { fontsDir: FONTS_DIR });
/** The first eight words of the language's sample line (umlauts, ß, Ё, Devanagari matras). */
const wordsOf = (lang: string) => (samples.samples as Record<string, string>)[lang].split(/\s+/).slice(0, 8).join(" ");

beforeAll(async () => {
  loadRealFonts();
  for (const id of NEW) {
    for (const lang of LANGS) {
      if (presetSupport(id, lang).level === "unavailable") continue;
      const st = await ensureFonts(resolveStyle(id, {}, { W, H })!, { lang, text: wordsOf(lang).split(" "), loader });
      expect(st.ok, `${id} ${lang}`).toBe(true);
    }
  }
}, 120_000);

describe("catalogue v2 presets (wave 2)", () => {
  it("append the ten after wave 1, the shipped twelve unchanged", () => {
    // wave 3a appended nine after these (catalogue-v2-wave3a-presets.test.ts); Cyber is dropped for good
    expect(LAUNCH_PRESETS.slice(18, 28)).toEqual(NEW);
    expect(SHIPPED_PRESETS).toEqual(LAUNCH_PRESETS.slice(0, 12));
    expect(LAUNCH_PRESETS as readonly string[]).not.toContain("cyber");
  });

  it("sit in the catalogue's sections at their picker places", () => {
    const where = (id: PresetId) => {
      const g = PRESET_GROUPS.find((x) => x.presets.includes(id))!;
      return `${g.id}:${g.presets.indexOf(id) + 1}`;
    };
    expect(NEW.map(where)).toEqual([
      "hook:5", // Headline after Color Edge
      "hook:7", // Sticker after 3D
      "hook:8",
      "hook:9",
      "sync:5", // Word Pills after Highlight Box
      "sync:8", // Scribble after Underline
      "read:3", // Follow Along after Minimal
      "read:4",
      "read:5",
      "read:6",
    ]);
    // wave 3a: Light & Bold ends In sync, six looks join Elegant, 8-Bit and Terminal end Effects
    expect(PRESET_GROUPS.map((g) => g.presets.length)).toEqual([9, 9, 6, 7, 6]);
  });

  it("draw with the catalogue's faces, surfaces and markings, every box sized from the ink", () => {
    const look = (id: PresetId) => {
      const s = getPreset(id)!;
      return [s.font.id, s.box?.mode ?? "-", s.highlight.mode, s.boxFit];
    };
    expect(Object.fromEntries(NEW.map((id) => [id, look(id)]))).toEqual({
      headline: ["oswald-700", "line", "color", "ink"],
      sticker: ["baloo-2-800", "-", "color", "ink"],
      banner: ["montserrat-900", "line", "color", "ink"],
      comic: ["bangers-400", "page", "color", "ink"],
      pills: ["poppins-800", "word", "box", "ink"],
      scribble: ["montserrat-800", "-", "circle", "ink"],
      card: ["native-sans-700", "page", "color", "ink"],
      chat: ["native-sans-700", "page", "color", "ink"],
      news: ["oswald-700", "band", "color", "ink"],
      cinema: ["instrument-serif-400", "band", "none", "ink"],
    });
    // Headline: black on white strips, one per line, the spoken word red; nothing around the letters
    const headline = getPreset("headline")!;
    expect([headline.fill.color, headline.box!.color, headline.box!.opacity, headline.highlight.color]).toEqual(["#0E0E12", "#FFFFFF", 1, "#E5161C"]);
    expect([headline.stroke, headline.glow, headline.shadow]).toEqual([undefined, undefined, undefined]);
    expect(getPreset("comic")!.box!.shadow).toEqual({ color: "#111111", dx: 0.1, dy: 0.12 });
    expect(getPreset("chat")!.box!.tail).toBe("left");
    expect(getPreset("news")!.box!.accent).toEqual({ color: "#E5262D", height: 0.12 });
    expect(getPreset("card")!.upcoming).toEqual({ opacity: 0.38 });
    expect(getPreset("sticker")!.shadows).toEqual([{ color: "#000000", opacity: 0.5, dx: 0.03, dy: 0.06 }]);
    expect(getPreset("scribble")!.animation.wordIn).toBe("wipe");
    // the shipped box looks keep the cap band (no doc-version gate in this wave)
    for (const id of LAUNCH_PRESETS.slice(0, 18)) expect(getPreset(id)!.boxFit, id).toBeUndefined();
  });

  it("offer a highlight row on all but Cinema; News Bar colours numbers", () => {
    const info = Object.fromEntries(listPresets().map((p) => [p.id, p]));
    for (const id of NEW) expect(info[id].hasHighlight, id).toBe(id !== "cinema");
    expect(NEW.filter((id) => info[id].hasEmphasis)).toEqual(["news"]);
  });

  it("have German and English names from the catalogue", () => {
    expect(NEW.map((id) => PRESET_NAMES.de[id].name)).toEqual(
      ["Schlagzeile", "Sticker", "Banner", "Comic", "Wort-Chips", "Kringel", "Mitlesen", "Chat", "News-Balken", "Kino"],
    );
    expect(NEW.map((id) => PRESET_NAMES.en[id].name)).toEqual(
      ["Headline", "Sticker", "Banner", "Comic", "Word Pills", "Scribble", "Follow Along", "Chat", "News Bar", "Cinema"],
    );
  });
});

describe("Word Pills: the chip's text follows its colour", () => {
  it("dark text without an outline on a light chip, white on a dark one", () => {
    const orange = resolveStyle("pills", { highlightColor: "#FF8A00" })!.highlight;
    expect([orange.boxColor, orange.textColor, orange.stroke]).toEqual(["#FF8A00", "#111111", "none"]);
    const green = resolveStyle("pills", { highlightColor: "#22E55B" })!.highlight;
    expect(green.textColor).toBe("#111111");
    const violet = resolveStyle("pills", { highlightColor: "#6D28D9" })!.highlight;
    expect([violet.boxColor, violet.textColor, violet.stroke]).toEqual(["#6D28D9", "#FFFFFF", undefined]);
    // the preset's own pink keeps its white text
    expect(resolveStyle("pills")!.highlight.textColor).toBe("#FFFFFF");
    expect([onChipDark("#FFFFFF"), onChipDark("#16141C"), onChipDark("#FFE600")]).toEqual([true, false, true]);
  });

  it("Highlight Box keeps white text with its outline on any chip (shipped behaviour)", () => {
    const h = resolveStyle("boxed", { highlightColor: "#FFE600" })!.highlight;
    expect([h.boxColor, h.textColor, h.stroke, h.textFollows]).toEqual(["#FFE600", "#FFFFFF", undefined, undefined]);
  });
});

describe("per-language availability (catalogue §10)", () => {
  const level = (id: string, lang: string) => presetSupport(id, lang).level[0].toUpperCase();
  it.each([
    // id        ru   uk   hi   ja   ko   zh   vi   ro
    ["headline", "N", "N", "U", "U", "U", "U", "N", "N"],
    ["sticker", "F", "F", "N", "F", "F", "F", "N", "N"],
    ["banner", "N", "N", "U", "F", "F", "F", "N", "N"],
    ["comic", "U", "U", "U", "F", "F", "F", "N", "N"],
    ["pills", "F", "F", "N", "F", "F", "F", "U", "N"],
    ["scribble", "N", "N", "U", "F", "F", "F", "N", "N"],
    ["card", "N", "N", "F", "F", "F", "F", "N", "N"],
    ["chat", "N", "N", "F", "F", "F", "F", "N", "N"],
    ["news", "N", "N", "U", "F", "F", "F", "N", "N"],
    ["cinema", "U", "U", "U", "F", "F", "F", "U", "N"],
  ])("%s", (id, ...want) => {
    expect(["ru", "uk", "hi", "ja", "ko", "zh", "vi", "ro"].map((l) => level(id, l))).toEqual(want);
  });

  it("name the fallback faces", () => {
    expect(presetSupport("sticker", "ru").font).toBe("montserrat-800");
    expect(presetSupport("pills", "ru").font).toBe("montserrat-800");
    expect(presetSupport("card", "hi").font).toBe("poppins-800");
    expect(presetSupport("chat", "hi").font).toBe("poppins-800");
    expect(presetSupport("news", "ja")).toMatchObject({ font: "noto-sans-jp-800", deferred: true });
  });

  it("offer Vietnamese where every face of the style has its letters (wave 3b: the Vietnamese subsets)", () => {
    // Luckiest Guy (Mega), Poppins (Karaoke, Word by Word, Sunset, Marker) and Rubik (Neon, 3D, Metal) lack them
    const lacking = ["mega", "karaoke", "reveal", "neon", "gradient", "extrude", "marker", "metal"];
    for (const id of LAUNCH_PRESETS.slice(0, 18)) {
      expect(presetSupport(id, "vi").level, id).toBe(lacking.includes(id) ? "unavailable" : "native");
    }
  });
});

describe("drawing", () => {
  const canvas = createCanvas(W, H);
  const ctx = canvas.getContext("2d") as unknown as Ctx;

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
      if (presetSupport(id, lang).level === "unavailable") continue;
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
          // (a full-width band runs edge to edge by design)
          if (style.box?.mode !== "band") {
            expect(ink.x0, msg).toBeGreaterThan(0);
            expect(ink.x1, msg).toBeLessThan(W - 1);
          }
        }
      }
    }
    expect(drawn).toBeGreaterThan(20);
  }, 120_000);
});
