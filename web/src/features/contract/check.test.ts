import { describe, expect, it } from "vitest";
import { dayProblem, isEmail, lastDay } from "./check";

describe("an address", () => {
  it("is told from what isn't one, without being clever about it", () => {
    for (const ok of ["lena@example.com", "lena.b+cleo@mail.example.co.uk", "lena@müller.example"]) {
      expect(isEmail(ok), ok).toBe(true);
    }
    for (const no of ["", "lena", "lena@example", "@example.com", "lena@example.", "lena@.com", "le na@example.com", "a@b@c.de"]) {
      expect(isEmail(no), no).toBe(false);
    }
  });
});

describe("the day a contract should end", () => {
  const today = "2026-12-23";
  it("is one from today on, at most five years away", () => {
    expect(dayProblem(today, today)).toBeNull();
    expect(dayProblem("2027-01-31", today)).toBeNull();
    expect(dayProblem("2026-12-22", today)).toBe("early");
    expect(dayProblem("2031-12-23", today)).toBeNull();
    expect(dayProblem("2031-12-24", today)).toBe("late");
  });

  it("not one that isn't typed to the end, or with a slip in its year", () => {
    expect(dayProblem("", today)).toBe("early");
    expect(dayProblem("31.01.2027", today)).toBe("early");
    expect(dayProblem("20270-01-31", today)).toBe("late");
  });

  it("the last one is the server's, also on a 29 February", () => {
    expect(lastDay("2026-12-23")).toBe("2031-12-23");
    expect(lastDay("2028-02-29")).toBe("2033-02-28");
    expect(lastDay("2026-12-31")).toBe("2031-12-28");
  });
});
