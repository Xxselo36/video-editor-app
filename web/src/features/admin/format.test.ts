import { afterAll, beforeAll, describe, expect, it } from "vitest";
import {
  clockTime,
  day,
  dayYear,
  duration,
  lastSeen,
  localDay,
  minutes,
  moment,
  ms,
  percent,
  upcoming,
  usd,
  usdHead,
  usdRound,
  videoLength,
  withinDay,
} from "./format";
import { SAY } from "./messages";

// The reader's own time zone.
const zone = process.env.TZ;
beforeAll(() => {
  process.env.TZ = "Europe/Berlin";
});
afterAll(() => {
  if (zone === undefined) delete process.env.TZ;
  else process.env.TZ = zone;
});

/** Intl's no-break spaces as plain ones (the amount and its "$" never part). */
const plain = (s: string) => s.replace(/[\u00a0\u202f]/g, " ");
const at = (iso: string) => Date.parse(iso);

describe("amounts", () => {
  it("are US dollars as the language writes them", () => {
    expect(usd(3.42, "de")).toBe("3,42\u00a0$");
    expect(usd(3.42, "en")).toBe("$3.42");
    expect(plain(usd(1234.5, "de"))).toBe("1.234,50 $");
    expect(usd(1234.5, "en")).toBe("$1,234.50");
    expect(plain(usd(0, "de"))).toBe("0,00 $");
    expect(usd(null, "de")).toBe("–");
    expect(usd(undefined, "en")).toBe("–");
  });

  it("lose their cents in a headline from 100 on", () => {
    expect(plain(usdHead(99.99, "de"))).toBe("99,99 $");
    expect(plain(usdHead(114.1, "de"))).toBe("114 $");
    expect(usdHead(1355.4, "en")).toBe("$1,355");
  });

  it("are written plainly as limits", () => {
    expect(plain(usdRound(45, "de"))).toBe("45 $");
    expect(plain(usdRound(22.5, "de"))).toBe("22,50 $");
    expect(usdRound(2000, "en")).toBe("$2,000");
  });
});

describe("minutes, shares and lengths", () => {
  it("are the ones the account's own page shows, to a tenth", () => {
    expect(minutes(212 * 60, "de")).toBe("212");
    expect(minutes(5136, "de")).toBe("85,6");
    expect(minutes(90, "de")).toBe("1,5");
    expect(minutes(90, "en")).toBe("1.5");
    // (85.55 is a hair less in binary: GET /me's 85.5, not 85.6.)
    expect(minutes(5133, "en")).toBe("85.5");
    expect(minutes(599, "en")).toBe("10");
    expect(minutes(0, "de")).toBe("0");
    expect(minutes(-5, "de")).toBe("0");
    expect(minutes(18000, "de")).toBe("300");
  });

  it("write a share and a video's length", () => {
    expect(plain(percent(62, "de"))).toBe("62 %");
    expect(percent(62, "en")).toBe("62%");
    expect(videoLength(12 + 40 / 60, SAY.de)).toBe("12:40 Min.");
    expect(videoLength(0.7, SAY.en)).toBe("0:42 min");
  });

  it("say how long something has been going on", () => {
    expect([0, 40, 59.6, 185, 7500].map((s) => duration(s, SAY.de))).toEqual(["0 s", "40 s", "1 Min.", "3 Min.", "2 Std. 5 Min."]);
    expect(duration(7500, SAY.en)).toBe("2 h 5 min");
  });
});

describe("times, in Berlin", () => {
  const now = at("2026-12-22T13:32:00Z"); // 14:32

  it("are the reader's own", () => {
    expect(clockTime(now, "de")).toBe("14:32");
    expect(plain(clockTime(now, "en"))).toBe("2:32 PM");
    expect(clockTime(at("2026-12-22T08:03:00Z"), "de")).toBe("09:03");
    expect(day(now, "de")).toBe("22. Dez.");
    expect(day(now, "en")).toBe("Dec 22");
    expect(dayYear(now, "de")).toBe("22. Dez. 2026");
  });

  it("a moment that was: the closer the finer", () => {
    expect(moment(at("2026-12-22T12:05:00Z"), now, SAY.de, "de")).toBe("heute, 13:05");
    // Past midnight in Berlin, still the 21st in UTC.
    expect(moment(at("2026-12-21T23:30:00Z"), now, SAY.de, "de")).toBe("heute, 00:30");
    expect(moment(at("2026-12-21T17:20:00Z"), now, SAY.de, "de")).toBe("gestern, 18:20");
    expect(moment(at("2026-12-16T12:00:00Z"), now, SAY.de, "de")).toBe("16. Dez.");
    expect(moment(at("2025-12-16T12:00:00Z"), now, SAY.de, "de")).toBe("16. Dez. 2025");
    expect(plain(moment(at("2026-12-22T12:05:00Z"), now, SAY.en, "en"))).toBe("today, 1:05 PM");
  });

  it("a moment of the last day: today's needs no day", () => {
    expect(withinDay(at("2026-12-22T10:52:00Z"), now, SAY.de, "de")).toBe("11:52");
    expect(withinDay(at("2026-12-21T17:20:00Z"), now, SAY.de, "de")).toBe("gestern, 18:20");
  });

  it("counts days as days, over the change of the clocks too", () => {
    // Clocks went back in the night to 25 October: a day of 25 hours.
    expect(moment(at("2026-10-24T22:30:00Z"), at("2026-10-25T22:45:00Z"), SAY.de, "de")).toBe("heute, 00:30");
    expect(moment(at("2026-10-24T21:30:00Z"), at("2026-10-25T22:45:00Z"), SAY.de, "de")).toBe("gestern, 23:30");
    // … and forward in the night to 28 March 2027: one of 23.
    expect(moment(at("2027-03-27T23:30:00Z"), at("2027-03-28T21:30:00Z"), SAY.de, "de")).toBe("heute, 00:30");
    expect(moment(at("2027-03-27T12:00:00Z"), at("2027-03-28T21:30:00Z"), SAY.de, "de")).toBe("gestern, 13:00");
  });

  it("a moment to come, always with its time", () => {
    expect(upcoming(at("2026-12-22T17:40:00Z"), now, SAY.de, "de")).toBe("heute, 18:40");
    expect(upcoming(at("2026-12-23T08:15:00Z"), now, SAY.de, "de")).toBe("morgen, 09:15");
    expect(upcoming(at("2027-01-03T08:15:00Z"), now, SAY.de, "de")).toBe("3. Jan., 09:15");
  });

  it("last here: no nearer than the hour the server writes", () => {
    expect(lastSeen(at("2026-12-22T13:29:00Z"), now, SAY.de, "de")).toBe("in der letzten Stunde");
    expect(lastSeen(at("2026-12-22T12:05:00Z"), now, SAY.de, "de")).toBe("heute, 13:05");
    expect(lastSeen(null, now, SAY.de, "de")).toBe("nie");
  });

  it("a local day of the server is that day here", () => {
    expect(day(localDay("2026-12-01")!, "de")).toBe("1. Dez.");
    expect(day(localDay("2026-12-31")!, "de")).toBe("31. Dez.");
    expect(localDay("soon")).toBeNull();
  });

  it("reads the server's times, and none", () => {
    expect(ms("2026-12-22T13:32:00Z")).toBe(now);
    expect(ms(now / 1000)).toBe(now);
    for (const none of [null, undefined, "", "soon"]) expect(ms(none)).toBeNull();
  });
});
