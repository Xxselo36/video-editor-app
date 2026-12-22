// Lengths as m:ss, and a limit as long as it takes.
import { describe, expect, it } from "vitest";
import { fmtClock, fmtLimit } from "./clock";

describe("fmtLimit", () => {
  it("m:ss, from an hour on h:mm:ss, never longer than it is", () => {
    expect(fmtLimit(4000)).toBe("1:06:40");
    expect(fmtLimit(3600)).toBe("1:00:00");
    expect(fmtLimit(3599.9)).toBe("59:59");
    expect(fmtLimit(150)).toBe("2:30");
    expect(fmtLimit(9.99)).toBe("0:09");
    expect(fmtLimit(-1)).toBe("0:00");
  });

  it("reads as the length next to it does", () => {
    for (const s of [0, 59, 60, 754.4]) expect(fmtLimit(s)).toBe(fmtClock(s));
  });
});
