// What Neues Video says about the limits, and the legal line at its card's
// foot. The card used to carry a limits line ("MP4 · MOV · WebM · bis 30
// Min. und 5 GB") and a three-line terms sentence; the owner found it too
// much text (Dec 2026). Now one caption names the length limit ("bis 30
// Min."), the refusals name whichever limit a video breaks (the size cap
// included: the caption no longer says it), and the legal line is short:
// the terms (they hold the minimum age and the rights to the video) and a
// separate privacy link.
import { describe, expect, it } from "vitest";
import { deApp } from "@/i18n/messages/de/app";
import { enApp } from "@/i18n/messages/en/app";
import { esApp } from "@/i18n/messages/es/app";
import { frApp } from "@/i18n/messages/fr/app";
import { hiApp } from "@/i18n/messages/hi/app";
import { idApp } from "@/i18n/messages/id/app";
import { itApp } from "@/i18n/messages/it/app";
import { jaApp } from "@/i18n/messages/ja/app";
import { koApp } from "@/i18n/messages/ko/app";
import { nlApp } from "@/i18n/messages/nl/app";
import { plApp } from "@/i18n/messages/pl/app";
import { ptApp } from "@/i18n/messages/pt/app";
import { ruApp } from "@/i18n/messages/ru/app";
import { trApp } from "@/i18n/messages/tr/app";

const APPS: Record<string, Partial<Record<keyof typeof enApp, string>>> = {
  de: deApp,
  en: enApp,
  es: esApp,
  fr: frApp,
  hi: hiApp,
  id: idApp,
  it: itApp,
  ja: jaApp,
  ko: koApp,
  nl: nlApp,
  pl: plApp,
  pt: ptApp,
  ru: ruApp,
  tr: trApp,
};

describe("the caption under the button", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: the length limit only, its number kept with its unit`, () => {
      const v = app["app.start.maxLength"];
      expect(v).toBeTruthy();
      expect(v).toContain("{minutes}");
      // No formats and no size cap any more (a refusal names the size).
      expect(v).not.toMatch(/MP4|MOV|WebM|GB|Go|ГБ/);
      // "30" never ends a line with "Min." on the next: a no-break space
      // or none (Japanese and Korean write the unit on).
      expect(v!.match(/\{minutes\} /g), v).toBeNull();
      // A caption, not a sentence.
      expect(v!.replace("{minutes}", "30").length, v).toBeLessThanOrEqual(16);
    });
  }
});

describe("the legal line", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: one short clause with the terms link, the privacy link a word of its own`, () => {
      const terms = app["app.upload.terms"]!;
      const privacy = app["app.upload.privacy"]!;
      // The link once, wherever the language puts it.
      expect(terms.split("{terms}")).toHaveLength(2);
      // Short: no age, no rights (both are in the terms), no full stop.
      expect(terms, terms).not.toMatch(/16|[.。।]$/);
      expect(terms.replace("{terms}", app["app.upload.termsLink"]!).length, terms).toBeLessThanOrEqual(46);
      // The privacy notice is linked, never accepted: not in the sentence.
      expect(privacy.length, privacy).toBeLessThanOrEqual(18);
      expect(terms.toLowerCase()).not.toContain(privacy.toLowerCase());
    });
  }
});

describe("a refusal names the limit it hit", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: too long, too large and (iOS) an original over the cap`, () => {
      expect(app["app.errors.videoTooLong"]).toContain("{max}");
      expect(app["app.errors.fileTooLarge"]).toContain("{max}");
      expect(app["app.start.pickTooBig"]).toContain("{max}");
    });
  }
});

describe("a limit's number and its unit", () => {
  const KEYS = ["app.errors.videoTooShort", "app.errors.videoTooLong", "app.errors.fileTooLarge"] as const;
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: never a plain space between them`, () => {
      for (const key of KEYS) {
        const v = app[key];
        expect(v, key).toMatch(/\{(min|max)\}/);
        // A no-break space, or none (Korean writes the unit on).
        expect(v!.match(/\{(min|max)\} /g), `${key}: ${v}`).toBeNull();
        // Japanese sets no space around a number in its sentence.
        if (lang === "ja") expect(v!.match(/ \{(min|max)\}/g), `${key}: ${v}`).toBeNull();
      }
    });
  }
});
