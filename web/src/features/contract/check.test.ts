import { describe, expect, it } from "vitest";
import { dayProblem, howItEnds, isEmail, lastDay, whoIs, wrongEnd, wrongEnds, wrongWho } from "./check";
import { SAY } from "./messages";

describe("an address", () => {
  it("is told from what isn't one, without being clever about it", () => {
    for (const ok of ["lena@example.com", "lena.b+cleo@mail.example.co.uk", "lena@müller.example", "jane.o'neil@example.com"]) {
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

describe("a form as it is sent", () => {
  const today = "2026-12-23";
  const form = (typed: Record<string, string>) => {
    const data = new FormData();
    for (const [name, value] of Object.entries(typed)) data.set(name, value);
    return data;
  };

  it("has no reason without good cause, and no day but the one that is wished", () => {
    const both = { reason: " Der Export bricht ab. ", end: "2027-01-31" };
    expect(howItEnds(form({ type: "ordinary", when: "soon", ...both }))).toEqual({ type: "ordinary", end: "soon" });
    expect(howItEnds(form({ type: "extraordinary", when: "day", ...both }))).toEqual({
      type: "extraordinary",
      reason: "Der Export bricht ab.",
      end: "2027-01-31",
    });
  });

  it("each field that is wrong has its words", () => {
    const how = howItEnds(form({ type: "extraordinary", reason: " ", when: "day", end: "" }));
    expect(wrongEnds(how, today)).toEqual(["reason", "end"]);
    const say = (field: "reason" | "end", end: string) => wrongEnd(field, { ...how, end }, today, SAY.de, "de").replace(/\s/g, " ");
    expect(say("reason", "")).toBe("Schreib kurz den Grund dazu.");
    // (Never "today": somebody in Los Angeles may read it a day earlier.)
    expect(say("end", "2026-12-22")).toBe("Wähle ein Datum ab dem 23. Dezember 2026.");
    expect(say("end", "")).toBe("Wähle ein Datum ab dem 23. Dezember 2026.");
    expect(say("end", "2040-01-01")).toBe("Wähle ein Datum bis 23. Dezember 2031.");
    expect(wrongEnds({ type: "ordinary", end: "soon" }, today)).toEqual([]);
  });

  it("asks nobody for a name who is known by the sign-in", () => {
    const nobody = whoIs(form({ email: "lena@example" }));
    expect(wrongWho(nobody, false)).toEqual(["name", "email"]);
    expect(wrongWho(nobody, true)).toEqual(["email"]);
    expect(wrongWho(whoIs(form({ name: " Lena ", email: " lena@example.com " })), false)).toEqual([]);
  });

  // Copied, an address brings signs along that nobody sees; and a phone
  // writes an apostrophe of its own. It looks right, so it is.
  it("takes an address as it looks", () => {
    const LENA = "lena.beispiel@example.com";
    for (const pasted of [
      `\u202a${LENA}\u202c`, // a contacts app's direction marks
      `\u2068${LENA}\u2069`,
      `\ufeff${LENA}\u200b`,
      `\u00a0${LENA}\u200e`,
      "lena.beispiel@exam\u00adple.com", // a web page's soft hyphen
      `mailto:${LENA}`,
      "lena.beispiel\uff20example.com", // a Japanese keyboard's @
    ]) {
      const who = whoIs(form({ name: "Lena", email: pasted }));
      expect(who.email, JSON.stringify(pasted)).toBe(LENA);
      expect(wrongWho(who, false), JSON.stringify(pasted)).toEqual([]);
    }
    for (const apostrophe of ["'", "\u2019", "\u2018", "\u02bc", "\u00b4"]) {
      expect(whoIs(form({ email: `Jane.O${apostrophe}Neil@example.com` })).email).toBe("Jane.O'Neil@example.com");
    }
    expect(wrongWho(whoIs(form({ email: "\u202alena beispiel@example.com" })), true)).toEqual(["email"]);
  });
});
