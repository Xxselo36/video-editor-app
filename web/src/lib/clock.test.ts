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

  it("a row, the Vorschau, the export window and the editor (fmtClock) say the same of one video", () => {
    for (const s of [0, 28.6, 28.99, 59, 59.6, 60, 104.4, 754.4]) expect(fmtLength(s)).toBe(fmtClock(s));
  });

  it("a sum of clips that just misses its whole second reads as the server's length, which is stored to 1 ms", () => {
    // (4.5 + 6.2 + 4.3 s, as the browser adds them up)
    const sum = [[0.8, 5.3], [6.4, 12.6], [13.4, 17.7]].reduce((n, [a, b]) => n + (b - a), 0);
    expect(sum).toBeLessThan(15);
    for (const fmt of [fmtLength, fmtClock]) {
      expect(fmt(sum)).toBe("0:15");
      expect(fmt(14.9996)).toBe("0:15");
      expect(fmt(14.999)).toBe("0:14");
    }
  });
});

describe("fmtClock", () => {
  it("m:ss, past an hour the minutes go on: what an upload uses of the account's minutes", () => {
    expect(fmtClock(3600)).toBe("60:00");
    expect(fmtClock(4000)).toBe("66:40");
    expect(fmtClock(-1)).toBe("0:00");
  });
});
