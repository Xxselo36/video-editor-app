// Until when a project can be edited and how long its finished video
// stays: which line is picked, in which words and colour, and the days
// counted as the viewer's calendar counts them.
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { LANGS, loadLang, translate, type Lang, type TFn } from "@/i18n";
import { daysUntil, editingOver, toMsTime } from "./days";
import { dayText, deadlineOf, deadlinesOf, deadlineText, isSoon, type Dated } from "./deadlines";

const LANG_CODES = Object.keys(LANGS) as Lang[];

const zone = process.env.TZ;
beforeAll(async () => {
  process.env.TZ = "Europe/Berlin";
  for (const lang of LANG_CODES) expect(await loadLang(lang), lang).toBe(true);
});
afterAll(() => {
  if (zone === undefined) delete process.env.TZ;
  else process.env.TZ = zone;
});

const inLang =
  (lang: Lang): TFn =>
  (key, vars) =>
    translate(lang, key, vars);
/** A moment in the viewer's own time. */
const at = (y: number, m: number, d: number, h = 14, min = 20) => new Date(y, m - 1, d, h, min).getTime();
const DAY = 86_400_000;

const NOW = at(2026, 12, 22);
const p = (o: Partial<Dated> = {}): Dated => ({ state: "ready", editUntil: at(2027, 1, 21), keepUntil: null, hasOutput: false, ...o });
/** Exported before: its finished video is there. */
const exported = (o: Partial<Dated> = {}): Dated => p({ state: "exported", hasOutput: true, keepUntil: at(2027, 3, 22), ...o });

/** A row's line as it reads, "!" in front where it is orange. */
const line = (x: Dated, o: { now?: number; left?: number | null; lang?: Lang } = {}) => {
  const lang = o.lang ?? "de";
  const d = deadlineOf(x, o.now ?? NOW, o.left ?? null);
  return d && `${isSoon(d) ? "! " : ""}${deadlineText(d, inLang(lang), lang).join(" ").replace(/\u00a0/g, " ")}`;
};
/** The lines at the video. */
const lines = (x: Dated, o: { now?: number; left?: number | null; lang?: Lang } = {}) =>
  deadlinesOf(x, o.now ?? NOW, o.left ?? null).map((d) =>
    `${isSoon(d) ? "! " : ""}${deadlineText(d, inLang(o.lang ?? "de"), o.lang ?? "de", "video").join(" ").replace(/\u00a0/g, " ")}`,
  );

describe("toMsTime", () => {
  it("takes Unix seconds or ms; anything else is no time", () => {
    expect(toMsTime(1_800_000_000)).toBe(1_800_000_000_000);
    expect(toMsTime(1_800_000_000_000)).toBe(1_800_000_000_000);
    for (const v of [null, undefined, "2026-12-22", Number.NaN]) expect(toMsTime(v), String(v)).toBeNull();
  });
});

describe("the line in the list", () => {
  it("more than 7 days left to edit: until which day (here in the next year)", () => {
    expect(line(p())).toBe("Bearbeiten bis 21. Januar");
    expect(line(exported())).toBe("Bearbeiten bis 21. Januar");
    expect(line(p(), { lang: "en" })).toBe("Edit until January 21");
    // the last day that is still named
    expect(line(p({ editUntil: at(2026, 12, 30) }))).toBe("Bearbeiten bis 30. Dezember");
  });

  it("7 days or fewer, exported before: the days left, in orange", () => {
    const left = (editUntil: number, lang?: Lang) => line(exported({ editUntil }), { lang });
    expect(left(at(2026, 12, 29))).toBe("! Noch 7 Tage bearbeiten");
    expect(left(at(2026, 12, 27))).toBe("! Noch 5 Tage bearbeiten");
    expect(left(at(2026, 12, 23))).toBe("! Noch 1 Tag bearbeiten");
    expect(left(at(2026, 12, 22, 23))).toBe("! Nur noch heute bearbeiten");
    expect(left(at(2026, 12, 23), "en")).toBe("! 1 day left to edit");
    expect(left(at(2026, 12, 24), "en")).toBe("! 2 days left to edit");
  });

  it("7 days or fewer, never exported: it goes, all of it", () => {
    const gone = (editUntil: number, lang?: Lang) => line(p({ editUntil }), { lang });
    expect(gone(at(2026, 12, 29))).toBe("! Wird in 7 Tagen gelöscht. Noch nicht exportiert.");
    expect(gone(at(2026, 12, 24))).toBe("! Wird in 2 Tagen gelöscht. Noch nicht exportiert.");
    expect(gone(at(2026, 12, 23))).toBe("! Wird in 1 Tag gelöscht. Noch nicht exportiert.");
    expect(gone(at(2026, 12, 22, 23))).toBe("! Wird heute gelöscht. Noch nicht exportiert.");
    expect(gone(at(2026, 12, 24), "en")).toBe("! Will be deleted in 2 days. Not exported yet.");
  });

  it("editing is over, the video remains: until when to download it", () => {
    const x = exported({ editUntil: at(2026, 12, 3), keepUntil: at(2027, 2, 3) });
    expect(line(x)).toBe("Herunterladen bis 3. Februar");
    expect(line(x, { lang: "en" })).toBe("Download until February 3");
  });

  it("7 days or fewer until the video goes", () => {
    const x = (keepUntil: number) => exported({ editUntil: at(2026, 11, 3), keepUntil });
    expect(line(x(at(2026, 12, 30)))).toBe("Herunterladen bis 30. Dezember");
    expect(line(x(at(2026, 12, 26)))).toBe("! Wird in 4 Tagen gelöscht.");
    expect(line(x(at(2026, 12, 23)))).toBe("! Wird in 1 Tag gelöscht.");
    // its last day, also after the minute itself has passed
    expect(line(x(at(2026, 12, 22, 23)))).toBe("! Wird heute gelöscht.");
    expect(line(x(at(2026, 12, 22, 1)))).toBe("! Wird heute gelöscht.");
  });

  it("both within 7 days (exported long ago, an old project): that it goes comes first", () => {
    const x = exported({ editUntil: at(2026, 12, 25), keepUntil: at(2026, 12, 25) });
    expect(line(x)).toBe("! Wird in 3 Tagen gelöscht.");
    expect(lines(x)).toEqual(["! Noch 3 Tage bearbeiten", "! Wird in 3 Tagen gelöscht."]);
  });

  it("nothing while it uploads, runs, failed or is gone: the status line is there", () => {
    for (const state of ["uploading", "upload_failed", "unknown", "processing", "exporting", "failed", "expired"] as const) {
      expect(line(exported({ state })), state).toBeNull();
    }
    // (the server sends no dates while it runs)
    expect(line(p({ editUntil: null, keepUntil: null }))).toBeNull();
  });

  it("no rule on the server (no dates at all): nothing, the pages keep what they said", () => {
    expect(line(p({ editUntil: undefined, keepUntil: undefined }))).toBeNull();
    expect(lines(exported({ editUntil: undefined, keepUntil: undefined }))).toEqual([]);
  });
});

describe("the lines at the video", () => {
  it("a finished one has both, a new one only until when to edit it", () => {
    expect(lines(exported())).toEqual(["Bearbeiten bis 21. Januar", "Fertiges Video bis 22. März"]);
    expect(lines(exported(), { lang: "en" })).toEqual(["Edit until January 21", "Finished video until March 22"]);
    expect(lines(p())).toEqual(["Bearbeiten bis 21. Januar"]);
    expect(lines(p({ editUntil: at(2026, 12, 24) }))).toEqual(["! Wird in 2 Tagen gelöscht. Noch nicht exportiert."]);
  });

  it("after the time to edit only the video's", () => {
    expect(lines(exported({ editUntil: at(2026, 12, 3) }))).toEqual(["Fertiges Video bis 22. März"]);
  });

  it("exported as often as it can be: nobody edits for nothing, so that date goes", () => {
    expect(lines(exported(), { left: 0 })).toEqual(["Fertiges Video bis 22. März"]);
    expect(line(exported(), { left: 0 })).toBe("Herunterladen bis 22. März");
    expect(line(exported({ editUntil: at(2026, 12, 24) }), { left: 0 })).toBe("Herunterladen bis 22. März");
    expect(lines(exported(), { left: 1 })).toHaveLength(2);
  });

  it("its finished video is missing: no date to download it by", () => {
    const x = exported({ hasOutput: false });
    expect(lines(x)).toEqual(["Bearbeiten bis 21. Januar"]);
    expect(line(x, { left: 0 })).toBeNull();
    expect(line(exported({ hasOutput: false, editUntil: at(2026, 12, 3) }))).toBeNull();
    // exported before, so what goes soon is the time to edit, not "never exported"
    expect(line(exported({ hasOutput: false, editUntil: at(2026, 12, 24) }))).toBe("! Noch 2 Tage bearbeiten");
  });
});

describe("days", () => {
  it("are midnights in the viewer's time, not 24 hours each", () => {
    expect(daysUntil(at(2026, 12, 23, 0, 5), at(2026, 12, 22, 23, 55))).toBe(1);
    expect(daysUntil(at(2026, 12, 22, 23, 55), at(2026, 12, 22, 0, 5))).toBe(0);
    expect(daysUntil(at(2026, 12, 21, 23, 55), at(2026, 12, 22, 0, 5))).toBe(-1);
  });

  it("across the new year", () => {
    expect(daysUntil(at(2027, 1, 1, 0, 5), at(2026, 12, 31, 23, 55))).toBe(1);
    expect(daysUntil(at(2027, 1, 21), NOW)).toBe(30);
    expect(line(p({ editUntil: at(2027, 1, 2) }), { now: at(2026, 12, 30) })).toBe("! Wird in 3 Tagen gelöscht. Noch nicht exportiert.");
  });

  it("when the clocks go forward (28 March 2027 has 23 hours)", () => {
    const now = at(2027, 3, 27, 23, 30);
    const then = at(2027, 3, 29, 0, 30);
    expect(then - now).toBe(DAY); // 24 hours, two midnights
    expect(daysUntil(then, now)).toBe(2);
    expect(line(p({ editUntil: then }), { now })).toBe("! Wird in 2 Tagen gelöscht. Noch nicht exportiert.");
    // 30 days after an upload in winter is the day it is called, an hour later on the clock
    const upload = at(2027, 3, 1, 10, 0);
    expect(line(p({ editUntil: upload + 30 * DAY }), { now: upload })).toBe("Bearbeiten bis 31. März");
  });

  it("when the clocks go back (31 October 2027 has 25 hours)", () => {
    const now = at(2027, 10, 30, 23, 30);
    const then = at(2027, 10, 31, 23, 45);
    expect(then - now).toBeGreaterThan(DAY); // 25 hours and more, one midnight
    expect(daysUntil(then, now)).toBe(1);
    expect(line(exported({ editUntil: then, keepUntil: at(2027, 12, 1) }), { now })).toBe("! Noch 1 Tag bearbeiten");
    // still 7 days with an hour more in between
    expect(line(exported({ editUntil: at(2027, 11, 2), keepUntil: at(2027, 12, 20) }), { now: at(2027, 10, 26) })).toBe("! Noch 7 Tage bearbeiten");
  });

  it("the same moment is another day elsewhere", () => {
    const moment = Date.UTC(2027, 0, 20, 23, 30);
    expect(line(p({ editUntil: moment }))).toBe("Bearbeiten bis 21. Januar");
    process.env.TZ = "America/New_York";
    try {
      expect(line(p({ editUntil: moment }))).toBe("Bearbeiten bis 20. Januar");
    } finally {
      process.env.TZ = "Europe/Berlin";
    }
  });
});

describe("editingOver", () => {
  it("from the date alone, once the day it names is over for the viewer", () => {
    const until = at(2027, 1, 21, 14, 3);
    expect(editingOver({ editUntil: until }, at(2027, 1, 21, 14, 2))).toBe(false);
    // "Nur noch heute bearbeiten" holds until midnight
    expect(editingOver({ editUntil: until }, at(2027, 1, 21, 23, 59))).toBe(false);
    expect(editingOver({ editUntil: until }, at(2027, 1, 22, 0, 0))).toBe(true);
    // it runs (null), or no rule (undefined)
    expect(editingOver({ editUntil: null }, NOW)).toBe(false);
    expect(editingOver({}, NOW)).toBe(false);
  });
});

describe("in every language", () => {
  const all = [
    p(),
    p({ editUntil: at(2026, 12, 23) }),
    p({ editUntil: at(2026, 12, 24) }),
    p({ editUntil: at(2026, 12, 22, 23) }),
    exported({ editUntil: at(2026, 12, 23) }),
    exported({ editUntil: at(2026, 12, 27) }),
    exported({ editUntil: at(2026, 12, 22, 23) }),
    exported({ editUntil: at(2026, 12, 3) }),
    exported({ editUntil: at(2026, 12, 3), keepUntil: at(2026, 12, 25) }),
  ];

  it("every line is said, with its figure or its day on one line", () => {
    for (const lang of LANG_CODES) {
      const t = inLang(lang);
      for (const x of all) {
        for (const where of ["list", "video"] as const) {
          for (const d of deadlinesOf(x, NOW)) {
            const text = deadlineText(d, t, lang, where).join(" ");
            expect(text, lang).not.toMatch(/[{}]|undefined|app\./);
            if (d.kind === "edit" || d.kind === "video") expect(text, lang).toContain(dayText(d.at, lang));
          }
        }
      }
      expect(dayText(at(2027, 1, 21), lang), lang).not.toMatch(/ /);
      expect(dayText(at(2027, 1, 21), lang), lang).toMatch(/21/);
    }
  });
});
