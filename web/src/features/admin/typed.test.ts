import { describe, expect, it } from "vitest";
import { arrivalDays, letterOf, minutesTyped, videoIn, wrongIn } from "./typed";

const TODAY = "2026-12-23";
/** The form as it is filled in: a withdrawal, or `over`. */
function form(over: Record<string, string> = {}): FormData {
  const data = new FormData();
  const typed = { kind: "withdraw", received_on: "2026-12-22", name: " Lena Beispiel ", email: "lena@example.com", ...over };
  for (const [name, value] of Object.entries(typed)) data.set(name, value);
  return data;
}
const wrong = (over: Record<string, string> = {}) => wrongIn(letterOf(form(over), "t"), TODAY);

describe("a letter that arrived", () => {
  it("is sent with the day it arrived, its receipt in German", () => {
    expect(wrong()).toEqual([]);
    expect(letterOf(form(), "t0")).toEqual({ kind: "withdraw", received_on: "2026-12-22", name: "Lena Beispiel", email: "lena@example.com", lang: "de", token: "t0" });
  });

  it("a cancellation says how and when, as the page to cancel on does", () => {
    expect(letterOf(form({ kind: "cancel", type: "ordinary", reason: "left over", when: "soon", end: "2027-01-31" }), "t")).toEqual({
      kind: "cancel",
      received_on: "2026-12-22",
      name: "Lena Beispiel",
      email: "lena@example.com",
      lang: "de",
      token: "t",
      type: "ordinary",
      end: "soon",
    });
    expect(letterOf(form({ kind: "cancel", type: "extraordinary", reason: " Export ", when: "day", end: "2027-01-31" }), "t")).toMatchObject({ type: "extraordinary", reason: "Export", end: "2027-01-31" });
  });

  it("says which fields are wrong", () => {
    expect(wrong({ received_on: "", name: "  ", email: "" })).toEqual(["received_on", "name", "email"]);
    // Not a day to come, nor one of years ago.
    expect(["2026-12-23", "2026-12-24", "2025-12-22", "2025-12-21", "22.12.2026"].map((received_on) => wrong({ received_on }).length)).toEqual([0, 1, 0, 1, 1]);
    expect(arrivalDays(TODAY)).toEqual({ min: "2025-12-22", max: TODAY });
    expect(["lena", "lena@example.com, tom@example.com", "Lena <lena@example.com>"].map((email) => wrong({ email }))).toEqual([["email"], ["email"], []]);
    expect(letterOf(form({ email: "Lena <lena@example.com>" }), "t").email).toBe("lena@example.com");
    expect(letterOf(form({ email: "\u202alena@example.com\u202c" }), "t").email).toBe("lena@example.com");
    // A reason and a day only where they are asked for.
    expect(wrong({ type: "extraordinary", when: "day" })).toEqual([]);
    expect(wrong({ kind: "cancel", type: "extraordinary", when: "day" })).toEqual(["reason", "end"]);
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
