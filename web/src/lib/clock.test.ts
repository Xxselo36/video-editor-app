// A video's length, the same wherever it stands, and a limit of one.
import { describe, expect, it } from "vitest";
import { fmtClock, fmtLength } from "./clock";

describe("fmtLength", () => {
  it("m:ss, from an hour on h:mm:ss, never longer than it is", () => {
    expect(fmtLength(4000)).toBe("1:06:40");
    expect(fmtLength(3725)).toBe("1:02:05");
    expect(fmtLength(3600)).toBe("1:00:00");
    expect(fmtLength(3599.9)).toBe("59:59");
    expect(fmtLength(150)).toBe("2:30");
    expect(fmtLength(9.99)).toBe("0:09");
    expect(fmtLength(0)).toBe("0:00");
    expect(fmtLength(-1)).toBe("0:00");
  });

  it("a row, the export window and the Vorschau or the editor (fmtClock) say the same of one video", () => {
    for (const s of [0, 28.6, 28.99, 59, 59.6, 60, 104.4, 754.4]) expect(fmtLength(s)).toBe(fmtClock(s));
  });
});
