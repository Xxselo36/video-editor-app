import { describe, expect, it } from "vitest";
import { arrivalDays, entered, letterField, minutesTyped, videoIn, wrongIn, type Letter } from "./typed";

const TODAY = "2026-12-23";
const letter = (over: Partial<Letter> = {}): Letter => ({
  kind: "withdraw",
  day: "2026-12-22",
  name: " Lena Beispiel ",
  email: "lena@example.com",
  type: "ordinary",
  reason: "",
  soon: true,
  date: "",
  ...over,
});

describe("a letter that arrived", () => {
  it("is sent with the day it arrived, its receipt in German", () => {
    expect(wrongIn(letter(), TODAY)).toEqual({});
    expect(entered(letter(), "t0")).toEqual({ kind: "withdraw", received_on: "2026-12-22", name: "Lena Beispiel", email: "lena@example.com", lang: "de", token: "t0" });
  });

  it("a cancellation says how and when; a reason only for good cause", () => {
    const c = letter({ kind: "cancel", reason: "left over", date: "2027-01-31" });
    expect(entered(c, "t")).toMatchObject({ kind: "cancel", type: "ordinary", end: "soon" });
    expect(entered(c, "t")).not.toHaveProperty("reason");
    expect(entered({ ...c, type: "extraordinary", soon: false }, "t")).toMatchObject({ type: "extraordinary", reason: "left over", end: "2027-01-31" });
  });

  it("says field by field what is wrong", () => {
    expect(wrongIn(letter({ day: "", name: "  ", email: "" }), TODAY)).toEqual({ day: "enter.dayWrong", name: "enter.nameMissing", email: "enter.emailWrong" });
    // Not a day to come, nor one of years ago.
    expect(["2026-12-23", "2026-12-24", "2025-12-22", "2025-12-21", "22.12.2026"].map((day) => "day" in wrongIn(letter({ day }), TODAY))).toEqual([false, true, false, true, true]);
    expect(["lena", "lena@example.com, tom@example.com", "Lena <lena@example.com>"].map((email) => "email" in wrongIn(letter({ email }), TODAY))).toEqual([true, true, false]);
    expect(entered(letter({ email: "Lena <lena@example.com>" }), "t").email).toBe("lena@example.com");
  });

  it("wants a reason and a day only where they are asked for", () => {
    expect(wrongIn(letter({ type: "extraordinary", soon: false }), TODAY)).toEqual({});
    const c = letter({ kind: "cancel", type: "extraordinary", soon: false });
    expect(wrongIn(c, TODAY)).toEqual({ reason: "enter.reasonMissing", date: "enter.dateWrong" });
    expect(wrongIn({ ...c, reason: "Export", date: "2026-12-22" }, TODAY)).toEqual({ date: "enter.dateWrong" });
    expect(wrongIn({ ...c, reason: "Export", date: "2026-12-23" }, TODAY)).toEqual({});
  });

  it("the server's refusals are about the same fields", () => {
    expect(["received_on", "name", "email", "reason", "end", "type", undefined].map(letterField)).toEqual(["day", "name", "email", "reason", "date", null, null]);
    expect(arrivalDays(TODAY)).toEqual({ min: "2025-12-22", max: TODAY });
  });
});

describe("at a user's row", () => {
  it("minutes are whole ones, from 1 to 1000", () => {
    expect(["30", " 1 ", "1000", "0", "1001", "", "2,5", "-3", "30 Minuten"].map(minutesTyped)).toEqual([30, 1, 1000, null, null, null, null, null, null]);
  });

  it("a video is found in the link somebody sends", () => {
    const id = "8f2c41d7a0b3";
    for (const link of [`https://cleocuts.com/app/p/${id}`, ` https://cleocuts.com/app/p/${id}?tab=preview#x `, `cleocuts.com/app/edit/${id}/`, `https://api.cleocuts.com/jobs/${id}/download`, id]) {
      expect(videoIn(link), link).toBe(id);
    }
    for (const link of ["", "https://cleocuts.com/app/p/", "https://cleocuts.com/app", "https://example.com/watch?v=1", "lena@example.com"]) expect(videoIn(link), link).toBeNull();
  });
});
