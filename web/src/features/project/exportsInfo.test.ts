// What the Vorschau, the editor's export sheet and the screen after an
// export say about a video's exports (three, then none), and the Done
// view's survey rhythm.
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { LANGS, loadLang, translate, type Lang, type TFn } from "@/i18n";
import type { ExportFields } from "@/features/jobs/types";
import {
  aroundFigures,
  downloadLabel,
  editAgain,
  exportLine,
  exportsLeftOf,
  sizeText,
} from "./exportsInfo";

const tEn: TFn = (key, vars) => translate("en", key, vars);
const tDe: TFn = (key, vars) => translate("de", key, vars);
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

/** A video with so many of its three exports left. */
const left = (n: number): ExportFields => ({ exports_limit: 3, exports_left: n });
/** No limit holds: accounts off, the owner; a server from before it says nothing. */
const NO_LIMIT: ExportFields[] = [{ exports_limit: null, exports_left: null }, {}];

describe("exportLine: under Exportieren", () => {
  it("3 and 2 left: how many", () => {
    expect(exportLine(left(3), tDe, "de")).toEqual({ kind: "left", text: "Noch 3 von 3 Exporten", hint: null });
    expect(exportLine(left(2), tDe, "de")).toEqual({ kind: "left", text: "Noch 2 von 3 Exporten", hint: null });
    expect(exportLine(left(2), tEn, "en")?.text).toBe("2 of 3 exports left");
  });

  it("the last one, and what to do first", () => {
    expect(exportLine(left(1), tDe, "de")).toEqual({
      kind: "last",
      text: "Letzter Export für dieses Video.",
      hint: "Schau es dir vorher ganz an.",
    });
    expect(exportLine(left(1), tEn, "en")).toEqual({
      kind: "last",
      text: "Last export for this video.",
      hint: "Watch it all the way through first.",
    });
  });

  it("none left: that, and the way to a new version", () => {
    expect(exportLine(left(0), tDe, "de")).toEqual({
      kind: "none",
      text: "Alle 3 Exporte genutzt",
      hint: "Für eine neue Version lade das Video noch einmal hoch.",
    });
    expect(exportLine(left(0), tEn, "en")?.text).toBe("All 3 exports used");
  });

  it("no number from the server: no line", () => {
    for (const job of NO_LIMIT) expect(exportLine(job, tDe, "de")).toBeNull();
    expect(exportsLeftOf({ exports_limit: 3 })).toBeNull();
    expect(exportsLeftOf({ exports_limit: 3, exports_left: -1 })).toEqual({ left: 0, total: 3 });
  });

  it("another limit reads as well", () => {
    expect(exportLine({ exports_limit: 5, exports_left: 4 }, tDe, "de")?.text).toBe("Noch 4 von 5 Exporten");
    expect(exportLine({ exports_limit: 1, exports_left: 1 }, tDe, "de")?.kind).toBe("last");
  });

  it("every language says each of them, no placeholder left over", () => {
    for (const lang of LANG_CODES) {
      const t: TFn = (key, vars) => translate(lang, key, vars);
      for (const n of [3, 2, 1, 0]) {
        const line = exportLine(left(n), t, lang)!;
        for (const text of [line.text, line.hint ?? ""]) expect(text, `${lang} ${n}`).not.toMatch(/[{}]|app\./);
        if (n > 1) expect(line.text, lang).toContain(String(n));
        if (n !== 1) expect(line.text, lang).toContain("3");
      }
    }
  });
});

describe("aroundFigures: what is set off", () => {
  it("the figures with the word in front, or alone after the noun", () => {
    expect(aroundFigures("Noch 2 von 3 Exporten")).toEqual(["", "Noch 2 von 3", " Exporten"]);
    expect(aroundFigures("2 of 3 exports left")).toEqual(["", "2 of 3", " exports left"]);
    expect(aroundFigures("Esportazioni rimaste: 2 su 3")).toEqual(["Esportazioni rimaste: ", "2 su 3", ""]);
    expect(aroundFigures("書き出しは残り2回（全3回）")).toEqual(["書き出しは残り", "2回（全3回）", ""]);
    expect(aroundFigures("nothing")).toEqual(["nothing", "", ""]);
  });

  it("puts every language's line back together", () => {
    for (const lang of LANG_CODES) {
      const { text } = exportLine(left(2), (key, vars) => translate(lang, key, vars), lang)!;
      expect(aroundFigures(text).join(""), lang).toBe(text);
      expect(aroundFigures(text)[1], lang).toMatch(/\d.*\d/);
    }
  });
});

describe("editAgain: \"Weiter bearbeiten\" after an export", () => {
  const NOW = new Date(2026, 11, 22, 14).getTime();
  const open = { editUntil: new Date(2027, 0, 19).getTime(), now: NOW };
  const over = { editUntil: new Date(2026, 11, 3, 9).getTime(), now: NOW };
  const plain = (e: { possible: boolean; note: string | null }) => ({ ...e, note: e.note?.replace(/\u00a0/g, " ") ?? null });

  it("says how many are left; the last one too, the hint comes at the export", () => {
    expect(editAgain(left(2), open, tDe, "de")).toEqual({ possible: true, note: "Noch 2 von 3 Exporten" });
    expect(editAgain(left(1), open, tDe, "de")).toEqual({ possible: true, note: "Noch 1 von 3 Exporten" });
    expect(editAgain(left(1), open, tEn, "en")).toEqual({ possible: true, note: "1 of 3 exports left" });
  });

  it("none left: greyed out, and why", () => {
    expect(editAgain(left(0), open, tDe, "de")).toEqual({ possible: false, note: "Alle 3 Exporte genutzt" });
  });

  it("after the time to edit: greyed out with its day, whatever is left", () => {
    for (const job of [left(2), left(0), ...NO_LIMIT]) {
      expect(plain(editAgain(job, over, tDe, "de"))).toEqual({ possible: false, note: "Ging bis 3. Dezember" });
    }
    expect(plain(editAgain(left(2), over, tEn, "en")).note).toBe("Was possible until December 3");
  });

  it("no limit, no storage rule: as ever, nothing under it", () => {
    for (const job of NO_LIMIT) {
      expect(editAgain(job, open, tDe, "de")).toEqual({ possible: true, note: null });
      expect(editAgain(job, { now: NOW }, tDe, "de")).toEqual({ possible: true, note: null });
      expect(editAgain(job, { editUntil: null, now: NOW }, tDe, "de")).toEqual({ possible: true, note: null });
    }
  });
});

describe("downloadLabel / sizeText", () => {
  it("names the frame, not 'Main edit'", () => {
    expect(downloadLabel("primary", 12 * 1024 * 1024, "9:16", tEn, "en")).toBe("9:16 · 12 MB");
    expect(downloadLabel("16:9", 2.5 * 1024 * 1024, "9:16", tEn, "en")).toBe("16:9 · 2.5 MB");
    expect(downloadLabel("primary", null, "original", tEn, "en")).toBe("Video");
    // the export's quality on the main file's row only
    expect(downloadLabel("primary", 12 * 1024 * 1024, "9:16", tEn, "en", "720")).toBe("9:16 · 720p · 12 MB");
    expect(downloadLabel("16:9", 2.5 * 1024 * 1024, "9:16", tEn, "en", "720")).toBe("16:9 · 2.5 MB");
  });

  it("the size in the visitor's language: its comma, its unit", () => {
    const size = (bytes: number, lang: string) => sizeText(bytes, lang).replace(/\s/g, " ");
    expect(size(2 * 1024 ** 3, "en")).toBe("2.0 GB");
    expect(size(1.4 * 1024 ** 2, "en")).toBe("1.4 MB");
    expect(size(300, "en")).toBe("1 kB");
    expect(size(1.4 * 1024 ** 2, "de")).toBe("1,4 MB");
    expect(size(12.3 * 1024 ** 2, "de")).toBe("12 MB");
    expect(size(1.5 * 1024 ** 3, "fr")).toBe("1,5 Go");
    expect(size(1.4 * 1024 ** 2, "ru")).toBe("1,4 МБ");
    expect(size(1.4 * 1024 ** 2, "ko")).toBe("1.4MB");
  });
});

describe("survey rhythm", () => {
  // Page memory: every test gets the module afresh, as a new tab would.
  const fresh = async () => {
    vi.resetModules();
    return import("./exportsInfo");
  };
  const touched: string[] = [];
  const recording = {
    getItem: (k: string) => (touched.push(k), null),
    setItem: (k: string) => void touched.push(k),
    removeItem: (k: string) => void touched.push(k),
  };
  vi.stubGlobal("localStorage", recording);
  vi.stubGlobal("sessionStorage", recording);
  afterEach(() => {
    touched.length = 0;
  });

  it("from the 2nd export seen in this tab on, until it is answered", async () => {
    const { noteExport, surveyAnswered } = await fresh();
    expect(noteExport("a:1")).toBe(false); // the first export
    expect(noteExport("a:1")).toBe(false); // the same one again
    expect(noteExport("b:1")).toBe(true); // the second
    expect(noteExport("a:1")).toBe(true); // still due until answered
    surveyAnswered();
    expect(noteExport("c:1")).toBe(false);
    expect(noteExport("a:2")).toBe(false);
  });

  it("never touches the device's storage: a new tab starts over", async () => {
    const first = await fresh();
    first.noteExport("a:1");
    expect(first.noteExport("b:1")).toBe(true);
    first.surveyAnswered();
    const next = await fresh();
    expect(next.noteExport("c:1")).toBe(false);
    expect(next.noteExport("d:1")).toBe(true);
    expect(touched).toEqual([]);
  });
});
