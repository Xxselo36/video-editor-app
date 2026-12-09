import { describe, expect, it } from "vitest";
import { DOC_VERSION, LAUNCH_PRESETS, getPreset, type PresetId } from "@/lib/captions";
import { LIGHT_SET, SWATCHES, highlightFollowsText, setSwatches, styleSwatch } from "./swatches";

describe("Customize swatches (catalogue v2 §8)", () => {
  it("the style's own colour comes first; the light set fills the row without repeating it", () => {
    const own = styleSwatch(getPreset("power"), "highlight");
    expect(own).toEqual({ color: "#FFE600", background: "#FFE600", gradient: false });
    const rest = setSwatches("power", "highlight", own);
    expect(rest).toEqual(["#FFFFFF", "#22E55B", "#38BDF8", "#FF5CA8", "#FF8A00"]);
    expect(rest.length + 1).toBe(SWATCHES);
  });

  it("a set colour that looks like the style's own is left out (Marker's pink, Karaoke's yellow)", () => {
    const marker = styleSwatch(getPreset("marker"), "highlight");
    expect(marker.color).toBe("#FF3EA5");
    expect(setSwatches("marker", "highlight", marker)).not.toContain("#FF5CA8");
    const karaoke = styleSwatch(getPreset("karaoke"), "highlight");
    expect(setSwatches("karaoke", "highlight", karaoke)).not.toContain("#FFE600");
  });

  it("a set colour that looks like the outline is left out: Color Edge's yellow and orange would melt into its yellow edge", () => {
    const edge = getPreset("edge")!;
    expect(edge.stroke?.color).toBe("#FFD400");
    for (const row of ["text", "highlight"] as const) {
      const rest = setSwatches("edge", row, styleSwatch(edge, row));
      expect(rest, row).not.toContain("#FFE600");
      expect(rest, row).not.toContain("#FF8A00");
      // a red (and on the text row a violet) that reads inside the edge keeps the row full
      expect(rest, row).toContain("#FF3B3B");
      expect(rest.length + 1, row).toBe(SWATCHES);
    }
    expect(setSwatches("edge", "text", styleSwatch(edge, "text"))).toEqual(["#22E55B", "#38BDF8", "#FF5CA8", "#FF3B3B", "#8B5CF6"]);
    expect(setSwatches("edge", "highlight", styleSwatch(edge, "highlight"))).toEqual(["#FFFFFF", "#22E55B", "#38BDF8", "#FF5CA8", "#FF3B3B"]);
  });

  it("no style offers a swatch within reach of its own outline", () => {
    const near = (a: string, b: string) => {
      const n = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
      const [x, y] = [n(a), n(b)];
      return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]) < 80;
    };
    for (const id of LAUNCH_PRESETS) {
      const outline = getPreset(id)?.stroke?.color;
      if (!outline) continue;
      for (const row of ["text", "highlight"] as const) {
        for (const c of setSwatches(id, row, styleSwatch(getPreset(id), row))) expect(near(c, outline), `${id} ${row} ${c}`).toBe(false);
      }
    }
  });

  it("a gradient is its own first swatch (Sunset, Metal's silver and gold); the set stays whole", () => {
    const text = styleSwatch(getPreset("metal"), "text");
    expect(text.gradient).toBe(true);
    expect(text.background).toBe("linear-gradient(180deg, #FFFFFF 0%, #BFC8DC 50%, #262B47 53%, #DCE3F2 100%)");
    expect(setSwatches("metal", "text", text)).toEqual(LIGHT_SET.slice(0, SWATCHES - 1));
    expect(styleSwatch(getPreset("metal"), "highlight")).toMatchObject({ gradient: true, color: "#FFF7D6" });
    expect(styleSwatch(getPreset("gradient"), "text").background).toBe("linear-gradient(180deg, #FFD36E 0%, #FF5E62 100%)");
  });

  it("box, bar and word highlights show the colour that marks the spoken word", () => {
    expect(styleSwatch(getPreset("boxed"), "highlight").color).toBe("#7C3AED");
    expect(styleSwatch(getPreset("underline"), "highlight").color).toBe("#FFE600");
    expect(styleSwatch(getPreset("edge"), "highlight").color).toBe("#111111");
    // no colour of its own: the spoken word keeps the text's white
    expect(styleSwatch(getPreset("extrude"), "highlight").color).toBe("#FFFFFF");
    expect(styleSwatch(null, "text").color).toBe("#FFFFFF");
  });

  it("a spoken word with no colour of its own keeps the text's look: its row starts with the text's colour", () => {
    // Minimal, Subtitle Bar and Elegant get their highlight row in docs of version 3 (no colour until one is picked)
    for (const id of ["minimal", "subtitle", "elegant"] as const) {
      const p = getPreset(id, DOC_VERSION);
      expect(styleSwatch(p, "highlight"), id).toEqual(styleSwatch(p, "text"));
      // with a text colour picked, the spoken word wears it too, and that colour is not offered twice
      const own = styleSwatch(p, "highlight", "#ffe600");
      expect(own).toEqual({ color: "#FFE600", background: "#FFE600", gradient: false });
      expect(setSwatches(id, "highlight", own)).not.toContain("#FFE600");
      expect(setSwatches(id, "highlight", own)).toContain("#FFFFFF");
    }
    // Sunset's spoken word grows in the text's gradient; a colour replaces it
    const sunset = getPreset("gradient");
    expect(styleSwatch(sunset, "highlight")).toEqual(styleSwatch(sunset, "text"));
    expect(styleSwatch(sunset, "highlight").gradient).toBe(true);
    // the text row is always the style's own; a colour of its own is never replaced
    expect(styleSwatch(getPreset("minimal", DOC_VERSION), "text", "#FFE600").color).toBe("#FFFFFF");
    expect(styleSwatch(getPreset("power"), "highlight", "#38BDF8").color).toBe("#FFE600");
    expect(styleSwatch(getPreset("metal"), "highlight", "#38BDF8").gradient).toBe(true);
  });

  it("names the highlight row's first swatch after the text where the spoken word keeps the text's colour", () => {
    // "Same as the text": the swatch is the text's colour, picked or the style's own
    for (const id of ["minimal", "subtitle", "elegant", "gradient", "extrude", "lightbold", "serifmix", "magazine"] as const) {
      expect(highlightFollowsText(getPreset(id, DOC_VERSION)), id).toBe(true);
    }
    // a spoken word with its own colour, box, bar or gradient: "The style's color"
    for (const id of ["power", "boxed", "underline", "marker", "metal", "karaoke"] as const) {
      expect(highlightFollowsText(getPreset(id, DOC_VERSION)), id).toBe(false);
    }
    expect(highlightFollowsText(null)).toBe(false);
  });

  it("every launch style has a full row in both, but Banner and Chat (three colours read on their surface)", () => {
    for (const id of LAUNCH_PRESETS) {
      for (const row of ["text", "highlight"] as const) {
        const own = styleSwatch(getPreset(id), row);
        const want = id === "banner" || id === "chat" ? 2 : 4;
        expect(setSwatches(id, row, own).length, `${id} ${row}`).toBeGreaterThanOrEqual(want);
      }
    }
  });

  describe("text on a surface of its own (wave 2): only colours with 3:1 against it", () => {
    const rows = (id: PresetId) =>
      (["text", "highlight"] as const).map((row) => {
        const own = styleSwatch(getPreset(id), row);
        return [own.color, ...setSwatches(id, row, own)];
      });
    const contrast = (a: string, b: string) => {
      const L = (h: string) => {
        const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
      };
      const [x, y] = [L(a), L(b)].sort((p, q) => q - p);
      return (x + 0.05) / (y + 0.05);
    };

    it("Follow Along, Comic and Word Pills' text: the dark set on their light card, box and pills", () => {
      expect(rows("card")).toEqual([
        ["#16141C", "#1D4ED8", "#B91C1C", "#047857", "#6D28D9", "#C2410C"],
        ["#6D28D9", "#16141C", "#1D4ED8", "#B91C1C", "#047857", "#C2410C"],
      ]);
      // Comic's red is its own; the set's darker red and its burnt orange would look the same
      expect(rows("comic")[1]).toEqual(["#E5262D", "#16141C", "#1D4ED8", "#047857", "#6D28D9"]);
      expect(rows("pills")[0]).toEqual(["#141414", "#1D4ED8", "#B91C1C", "#047857", "#6D28D9", "#C2410C"]);
      const surface = { card: "#FFFFFF", comic: "#FFD60A", pills: "#FFFFFF" } as const;
      for (const [id, bg] of Object.entries(surface)) {
        for (const c of rows(id as PresetId)[0]) expect(contrast(c, bg), `${id} ${c}`).toBeGreaterThanOrEqual(3);
      }
    });

    it("Banner and Chat: white, yellow and near-black only", () => {
      expect(rows("banner")).toEqual([
        ["#FFFFFF", "#FFE600", "#16141C"],
        ["#FFE600", "#FFFFFF", "#16141C"],
      ]);
      // Chat's own yellow stands in for the set's
      expect(rows("chat")).toEqual([
        ["#FFFFFF", "#FFE600", "#16141C"],
        ["#FFE34D", "#FFFFFF", "#16141C"],
      ]);
      for (const c of rows("banner").flat()) expect(contrast(c, "#E5262D"), `banner ${c}`).toBeGreaterThanOrEqual(3);
      for (const c of rows("chat").flat()) expect(contrast(c, "#1F7AFF"), `chat ${c}`).toBeGreaterThanOrEqual(3);
    });

    it("Sticker: the saturated set against its white border", () => {
      const [text, highlight] = rows("sticker");
      expect(text).toEqual(["#FF3E9A", "#2D7BFF", "#7C3AED", "#E5262D", "#0A9B5C", "#F25C05"]);
      expect(highlight[0]).toBe("#2D7BFF");
      for (const c of [...text, ...highlight]) expect(contrast(c, "#FFFFFF"), `sticker ${c}`).toBeGreaterThanOrEqual(3);
    });

    it("Word Pills' spoken-word pill: no white and no yellow", () => {
      expect(rows("pills")[1]).toEqual(["#FF3EA5", "#FF8A00", "#22E55B", "#38BDF8", "#6D28D9", "#16141C"]);
    });

    it("Headline, Scribble, News Bar and Cinema sit on the video or a dark band: the light set", () => {
      for (const id of ["headline", "scribble", "news", "cinema"] as const) {
        const rest = setSwatches(id, "text", styleSwatch(getPreset(id), "text"));
        expect(rest.length, id).toBe(SWATCHES - 1);
        for (const c of rest) expect(LIGHT_SET as readonly string[], `${id} ${c}`).toContain(c);
      }
    });
  });

  describe("wave 3a", () => {
    const rows = (id: PresetId) =>
      (["text", "highlight"] as const).map((row) => {
        const own = styleSwatch(getPreset(id), row);
        return [own.color, ...setSwatches(id, row, own)];
      });
    const contrast = (a: string, b: string) => {
      const L = (h: string) => {
        const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
      };
      const [x, y] = [L(a), L(b)].sort((p, q) => q - p);
      return (x + 0.05) / (y + 0.05);
    };

    it("Typewriter: dark ink on its cream strips (the set's near-black is its own)", () => {
      expect(rows("typewriter")[0]).toEqual(["#161412", "#1D4ED8", "#B91C1C", "#047857", "#6D28D9", "#C2410C"]);
      for (const c of rows("typewriter")[0]) expect(contrast(c, "#F4EFE3"), c).toBeGreaterThanOrEqual(3);
    });

    it("Terminal: its own green, then the light set without the green next to it, in both rows", () => {
      const want = ["#3BFF6E", "#FFFFFF", "#FFE600", "#38BDF8", "#FF5CA8", "#FF8A00"];
      expect(rows("terminal")).toEqual([want, want]);
      // the chip's dark text reads on every chip colour offered; the light text on the dark strip too
      for (const c of want) {
        expect(contrast(c, "#050A06"), c).toBeGreaterThanOrEqual(4.5);
      }
    });

    it("the face-changing looks offer colours for the spoken word, starting from the text's white", () => {
      for (const id of ["lightbold", "serifmix", "magazine"] as const) {
        expect(rows(id)[1], id).toEqual(["#FFFFFF", "#FFE600", "#22E55B", "#38BDF8", "#FF5CA8", "#FF8A00"]);
      }
    });

    it("a set colour next to the style's own is left out (Retro's cream, Notes' yellow, 8-Bit's cyan)", () => {
      expect(rows("retro")[0]).toEqual(["#FFF1D6", "#FFE600", "#22E55B", "#38BDF8", "#FF5CA8", "#FF8A00"]);
      expect(rows("notes")[1]).toEqual(["#FFE14D", "#FFFFFF", "#22E55B", "#38BDF8", "#FF5CA8", "#FF8A00"]);
      expect(rows("pixel")[1]).toEqual(["#3DF5FF", "#FFFFFF", "#FFE600", "#22E55B", "#FF5CA8", "#FF8A00"]);
    });
  });
});
