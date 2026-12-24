import { describe, expect, it } from "vitest";
import { deEn, sayIn } from "./deEn";

describe("words in German and English alone", () => {
  it("every language but German reads English", () => {
    expect((["de", "en", "fr", "ja"] as const).map(deEn)).toEqual(["de", "en", "en", "en"]);
  });
  it("fills in what a sentence leaves open, wherever and however often", () => {
    const say = sayIn({ two: "{a} and {b}, {a} again", none: "Nothing" });
    expect(say("two", { a: 1, b: "$&" })).toBe("1 and $&, 1 again");
    expect(say("two", { a: "x" })).toBe("x and {b}, x again");
    expect(say("none")).toBe("Nothing");
  });
});
