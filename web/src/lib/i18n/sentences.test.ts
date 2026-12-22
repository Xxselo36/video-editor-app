import { describe, expect, it } from "vitest";
import { sentences } from "./sentences";

describe("sentences", () => {
  it("joins them as the language does, leaves out what doesn't hold", () => {
    expect(sentences("de", "Eins.", null, "Zwei.")).toBe("Eins. Zwei.");
    expect(sentences("ja", "一。", "二。")).toBe("一。二。");
    expect(sentences("en", "One.", null)).toBe("One.");
    expect(sentences("en", null)).toBe("");
  });
});
