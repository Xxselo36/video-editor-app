import { describe, expect, it } from "vitest";
import { LAUNCH_PRESETS, getPreset } from "@/lib/captions";
import { LIGHT_SET, SWATCHES, setSwatches, styleSwatch } from "./swatches";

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

  it("every launch style has a full row in both", () => {
    for (const id of LAUNCH_PRESETS) {
      for (const row of ["text", "highlight"] as const) {
        const own = styleSwatch(getPreset(id), row);
        expect(setSwatches(id, row, own).length, `${id} ${row}`).toBeGreaterThanOrEqual(4);
      }
    }
  });
});
