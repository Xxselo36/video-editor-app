// Money and days as the server's mails say them, on one line.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { contractDay, contractDayShort, contractMoment, contractToday, fmtCents, unbroken } from "./format";

/** No-break spaces to look at. */
const seen = (s: string) => s.replaceAll("\u00a0", "~");

describe("fmtCents", () => {
  it("as the order page has it", () => {
    expect(seen(fmtCents(2999, "de"))).toBe("29,99~€");
    expect(seen(fmtCents(1000, "de"))).toBe("10,00~€");
    expect(seen(fmtCents(0, "de"))).toBe("0~€");
    expect(seen(fmtCents(123456, "de"))).toBe("1.234,56~€");
  });

  it("in English as the English mails have it", () => {
    expect(fmtCents(2709, "en")).toBe("€27.09");
    expect(fmtCents(0, "en")).toBe("€0");
  });
});

describe("a contract's days are German ones", () => {
  it("whatever the clock says elsewhere", () => {
    // 15 December, 23:30 in London is the 16th in Germany.
    expect(seen(contractDay("2026-12-15T23:30:00Z", "de"))).toBe("16.~Dezember~2026");
    expect(seen(contractMoment("2026-12-15T23:30:00Z", "de"))).toBe("16.~Dezember~2026, 00:30~Uhr");
    // Whoever reads it in English may live by another clock.
    expect(seen(contractMoment("2026-07-15T08:12:00Z", "en"))).toBe("15~July~2026, 10:12 (German time)");
  });

  it("a day without a time is that day", () => {
    expect(seen(contractDay("2026-12-30", "de"))).toBe("30.~Dezember~2026");
    expect(seen(contractDay("2026-12-30", "en"))).toBe("30~December~2026");
    expect(seen(contractDayShort("2026-12-30", "de"))).toBe("30.~Dezember");
    expect(seen(contractDayShort("2027-01-01T00:00:00Z", "en"))).toBe("1~January");
  });

  it("nothing without one", () => {
    expect([contractDay(null, "de"), contractDayShort(undefined, "de"), contractMoment("", "en")]).toEqual(["", "", ""]);
  });

  it("today, for the field of the wished end", () => {
    expect(contractToday(Date.UTC(2026, 11, 31, 22, 59))).toBe("2026-12-31");
    expect(contractToday(Date.UTC(2026, 11, 31, 23, 1))).toBe("2027-01-01");
  });
});

describe("unbroken", () => {
  it("keeps amounts, units and dates together, and nothing else", () => {
    expect(seen(unbroken("Heute 46,77 € (69,99 € minus 23,22 € für 24 nicht genutzte Tage Pro)"))).toBe(
      "Heute 46,77~€ (69,99~€ minus 23,22~€ für 24 nicht genutzte Tage Pro)",
    );
    expect(seen(unbroken("Pro Video bis 60 Minuten in 1080p mit 30 fps, sonst bis 30. Höchstens 10 GB."))).toBe(
      "Pro Video bis 60~Minuten in 1080p mit 30~fps, sonst bis 30. Höchstens 10~GB.",
    );
    expect(seen(unbroken("vom 23. Dezember 2026, 07:33 Uhr, am 3. März und in 24 Stunden"))).toBe(
      "vom 23.~Dezember~2026, 07:33~Uhr, am 3.~März und in 24~Stunden",
    );
    expect(seen(unbroken("Karte, Apple Pay, Google Pay oder Link; Laufzeit 1 Monat, 3 Exporte pro Video"))).toBe(
      "Karte, Apple~Pay, Google~Pay oder Link; Laufzeit 1~Monat, 3~Exporte pro Video",
    );
    expect(unbroken("höchstens 3-mal pro Video, 2 Tageslimits")).toBe("höchstens 3-mal pro Video, 2 Tageslimits");
  });

  it("knows the server's months", () => {
    const python = readFileSync(new URL("../../../../backend/contract_texts.py", import.meta.url), "utf8");
    const months = [.../^_MONTHS = \(([\s\S]*?)\)/m.exec(python)![1].matchAll(/"(.+?)"/g)].map((m) => m[1]);
    expect(months).toHaveLength(12);
    for (const m of months) expect(seen(unbroken(`am 1. ${m} 2027`))).toBe(`am 1.~${m}~2027`);
  });
});
