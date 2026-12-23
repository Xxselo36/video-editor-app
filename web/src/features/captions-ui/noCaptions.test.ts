// A video in a language without captions: what the app says (noCaptions), and what the FAQ promises.
import { beforeAll, describe, expect, it } from "vitest";
import { LANGS, loadLang, translate, type Lang, type TFn } from "@/i18n";
import { hasCaptions, SUPPORT } from "@/lib/captions/scripts";
import { noCaptionsText } from "./noCaptions";

const UI = Object.keys(LANGS) as Lang[];
const tDe: TFn = (key, vars) => translate("de", key, vars);

beforeAll(async () => {
  for (const l of UI) expect(await loadLang(l)).toBe(true);
});

describe("noCaptionsText", () => {
  it("names the language, and what goes all the same", () => {
    expect(noCaptionsText("th", tDe, "de")).toBe("Für Thailändisch gibt es noch keine Untertitel. Schnitt und Export gehen trotzdem.");
    expect(noCaptionsText("ar", tDe, "de")).toMatch(/^Für Arabisch /);
  });

  it("nothing for a language with captions, for „Erkennt Cleo von selbst“ and before the language is known", () => {
    for (const lang of ["de", "el", "kk", "hi", "ja", "auto", "", null, undefined]) expect(noCaptionsText(lang, tDe, "de"), String(lang)).toBeNull();
  });

  it("in every language of the app the name stands in the sentence as words, not as a code", () => {
    const without = Object.keys(SUPPORT.languages).filter((l) => !hasCaptions(l));
    expect(without.length).toBeGreaterThan(15);
    for (const ui of UI) {
      const t: TFn = (key, vars) => translate(ui, key, vars);
      for (const lang of without) {
        const text = noCaptionsText(lang, t, ui)!;
        const name = new Intl.DisplayNames([ui], { type: "language" }).of(lang)!;
        expect(name, `${ui} ${lang}`).not.toBe(lang);
        expect(text, `${ui} ${lang}`).toContain(name);
        expect(text).not.toMatch(/[{}]/);
      }
    }
  });
});

describe("the FAQ's answer („alle Sprachen mit lateinischen, kyrillischen oder griechischen Buchstaben sowie …“)", () => {
  // The alphabets a language is written in, from the platform's own data, not from our table.
  const CAPTIONED = new Set(["Latn", "Cyrl", "Grek", "Deva", "Hans", "Hant", "Jpan", "Kore"]);

  it.each(Object.keys(SUPPORT.languages))("holds for %s", (lang) => {
    expect(hasCaptions(lang)).toBe(CAPTIONED.has(new Intl.Locale(lang).maximize().script!));
  });
});
