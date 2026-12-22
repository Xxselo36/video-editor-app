// The least a video counts, in the account card's note.
import { describe, expect, it } from "vitest";
import { inMinutes } from "./inMinutes";

describe("inMinutes", () => {
  it("whole words, on one line", () => {
    expect(inMinutes(60, "de")).toBe("1\u00a0Minute");
    expect(inMinutes(120, "de")).toBe("2\u00a0Minuten");
    expect(inMinutes(90, "en")).toBe("1.5\u00a0minutes");
    expect(inMinutes(60, "ja")).toBe("1分");
  });
});
