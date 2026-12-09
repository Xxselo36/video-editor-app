import { describe, expect, it } from "vitest";
import { chosenQuality, qualitiesOf, qualityLabel, renderedQuality } from "./quality";

describe("the export's quality", () => {
  it("offers what the server offers, lowest first; nothing from a server without the choice", () => {
    expect(qualitiesOf({ export_qualities: ["720", "1080"] })).toEqual(["720", "1080"]);
    expect(qualitiesOf({ export_qualities: ["720", "1080", "2160", "8k"] })).toEqual(["720", "1080", "2160"]);
    expect(qualitiesOf({})).toEqual([]);
    expect(qualitiesOf(null)).toEqual([]);
  });

  it("the server's default (1080p, or the video's own when lower) until the user picks one it offers", () => {
    const phone = { export_qualities: ["720", "1080"], export_quality_default: "1080" };
    expect(chosenQuality(phone, null)).toBe("1080");
    expect(chosenQuality(phone, "720")).toBe("720");
    // a pick the job doesn't offer (a 4K pick on a 1080p video): the default
    expect(chosenQuality(phone, "2160")).toBe("1080");
    expect(chosenQuality({ export_qualities: ["720"], export_quality_default: "720" }, null)).toBe("720");
    // a default it doesn't offer: the highest it does
    expect(chosenQuality({ export_qualities: ["720", "1080"], export_quality_default: "2160" }, null)).toBe("1080");
    expect(chosenQuality({}, "720")).toBeNull();
    expect(chosenQuality(null, null)).toBeNull();
  });

  it("names: 720p, 1080p, 4K; the latest export's only when known", () => {
    expect([qualityLabel("720"), qualityLabel("1080"), qualityLabel("2160")]).toEqual([
      "app.export.quality720",
      "app.export.quality1080",
      "app.export.quality2160",
    ]);
    expect(renderedQuality({ render_quality: "720" })).toBe("720");
    expect(renderedQuality({ render_quality: null })).toBeNull();
    expect(renderedQuality({ render_quality: "max" })).toBeNull();
  });
});
