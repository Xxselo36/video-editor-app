// What Neues Video says about the limits (and, once per device, how best to
// film), and the legal line at its card's foot. The card used to carry a limits line ("MP4 · MOV · WebM · bis 30
// Min. und 5 GB") and a three-line terms sentence; the owner found it too
// much text (Dec 2026). Now one caption names the length limit ("bis 30
// Min."), the refusals name whichever limit a video breaks (the size cap
// included: the caption no longer says it), and the legal line is short:
// the terms (they hold the minimum age and the rights to the video) and a
// separate privacy link. The terms are in German and English only: /terms
// gives every other language their key points (the age, the rights) in
// that language.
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
import { deSite } from "@/i18n/messages/de/site";
import { enSite } from "@/i18n/messages/en/site";
import { esSite } from "@/i18n/messages/es/site";
import { frSite } from "@/i18n/messages/fr/site";
import { hiSite } from "@/i18n/messages/hi/site";
import { idSite } from "@/i18n/messages/id/site";
import { itSite } from "@/i18n/messages/it/site";
import { jaSite } from "@/i18n/messages/ja/site";
import { koSite } from "@/i18n/messages/ko/site";
import { nlSite } from "@/i18n/messages/nl/site";
import { plSite } from "@/i18n/messages/pl/site";
import { ptSite } from "@/i18n/messages/pt/site";
import { ruSite } from "@/i18n/messages/ru/site";
import { trSite } from "@/i18n/messages/tr/site";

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

const SITES: Record<string, Partial<Record<keyof typeof enSite, string>>> = {
  de: deSite,
  en: enSite,
  es: esSite,
  fr: frSite,
  hi: hiSite,
  id: idSite,
  it: itSite,
  ja: jaSite,
  ko: koSite,
  nl: nlSite,
  pl: plSite,
  pt: ptSite,
  ru: ruSite,
  tr: trSite,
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

describe("the caption where a video in 1080p at 30 fps may be longer", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: both limits, short, their numbers kept with their units`, () => {
      const light = app["app.start.maxLengthLight"]!;
      const other = app["app.start.maxLengthOther"]!;
      expect(light).toMatch(/1080p/);
      expect(light).toMatch(/30/);
      for (const v of [light, other]) {
        expect(v).toContain("{minutes}");
        expect(v.match(/(\{minutes\}|30) /g), v).toBeNull();
      }
      // Each stays on one line (start.module.css .limit), also on a narrow
      // phone, and both together on most.
      const length = (v: string) => v.replace("{minutes}", "60").length;
      expect(length(light), light).toBeLessThanOrEqual(34);
      expect(length(light) + length(other), `${light} · ${other}`).toBeLessThanOrEqual(56);
    });
  }
});

describe("the filming tip", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: 1080p at 30 fps, the longer limit only where there is one, four steps on the iPhone`, () => {
      const title = app["app.start.tip.title"]!;
      const text = app["app.start.tip.text"]!;
      const short = app["app.start.tip.textShort"]!;
      const path = app["app.start.tip.path"]!;
      for (const v of [title, path]) {
        expect(v).toMatch(/1080p/);
        // "30 fps" is one word to the line.
        expect(v.match(/30 /g), v).toBeNull();
      }
      expect(text).toContain("{light}");
      expect(text).toContain("{max}");
      expect(short, short).not.toMatch(/[{}]|60/);
      // Both name what comes out in the end.
      for (const v of [text, short]) expect(v).toMatch(/1080p/);
      const steps = path.split("›").map((s) => s.trim());
      expect(steps, path).toHaveLength(4);
      for (const step of steps) expect(step).not.toBe("");
      expect(steps[3]).toMatch(/1080p/);
      // A phone's line holds the longest step (FilmTip wraps between them).
      expect(Math.max(...steps.map((s) => s.length)), path).toBeLessThanOrEqual(26);
      expect(app["app.start.tip.iphone"]).toMatch(/iPhone/);
      expect(app["app.start.tip.ok"]!.length).toBeLessThanOrEqual(14);
    });
  }
});

describe("the time an upload still takes", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: says it is about the upload, one line, no sentence`, () => {
      const about = [app["app.start.uploadLeftOne"]!, app["app.start.uploadLeftOther"]!];
      for (const v of about) {
        expect(v).toContain("{n}");
        expect(v.match(/\{n\} /g), v).toBeNull();
      }
      const soon = app["app.start.uploadLeftSoon"]!;
      expect(soon).not.toMatch(/[{}]/);
      // It stands above the line with the account's minutes: never its words.
      const minutes = app["app.start.usesMinutes"]!;
      for (const v of [...about, soon]) {
        expect(v.length, v).toBeLessThanOrEqual(44);
        expect(minutes.startsWith(v.slice(0, 8)), v).toBe(false);
      }
    });
  }
});

describe("what stands while the connection is gone, and while an upload resumes", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: one line of the upload strip, on a small phone too`, () => {
      for (const v of [app["app.upload.paused"]!, app["app.start.uploadResumed"]!]) {
        // (What fits is measured in e2e/upload-hints.spec; a Chinese, Japanese
        // or Korean letter is about two Latin ones wide.)
        const wide = [...v].reduce((n, c) => n + (/[\u3000-\u9fff\uac00-\ud7af]/.test(c) ? 2 : 1), 0);
        expect(wide, v).toBeLessThanOrEqual(50);
      }
    });
  }
});

describe("the legal line", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: one short sentence with the terms link, the privacy link a word of its own after it`, () => {
      const terms = app["app.upload.terms"]!;
      const privacy = app["app.upload.privacy"]!;
      // The link once, wherever the language puts it.
      expect(terms.split("{terms}")).toHaveLength(2);
      // Short: no age, no rights (both are in the terms).
      expect(terms, terms).not.toMatch(/16/);
      expect(terms.replace("{terms}", app["app.upload.termsLink"]!).length, terms).toBeLessThanOrEqual(47);
      // A whole sentence, full stop included (Dec 2026 review: without it
      // "…akzeptierst du die AGB · Datenschutz" read like a list of what
      // is accepted; the v1 screens show it alone): the privacy link
      // follows after the full stop, never accepted.
      expect(terms, terms).toMatch(lang === "ja" ? /。$/ : lang === "hi" ? /।$/ : /[^.]\.$/);
      expect(privacy.length, privacy).toBeLessThanOrEqual(18);
      expect(terms.toLowerCase()).not.toContain(privacy.toLowerCase());
    });

    it(`${lang}: its links say what the footer says (one word for each page)`, () => {
      const site = SITES[lang];
      const same = (a: string, b: string) => a.toLowerCase().startsWith(b.toLowerCase()) || b.toLowerCase().startsWith(a.toLowerCase());
      // The footer's word, or its first word ("Conditions" for
      // "Conditions d'utilisation"), or Turkish's accusative of it.
      expect(same(site["site.footer.terms"]!, app["app.upload.termsLink"]!), `${app["app.upload.termsLink"]} / ${site["site.footer.terms"]}`).toBe(true);
      expect(app["app.upload.privacy"]).toBe(site["site.footer.privacy"]);
    });
  }
});

describe("the terms' key points where the terms aren't in the reader's language", () => {
  for (const [lang, site] of Object.entries(SITES)) {
    it(`${lang}: the age and the rights to the video, with the terms' sections`, () => {
      const v = site["legal.termsKeyPoints"]!;
      expect(v).toBeTruthy();
      // What the upload screen's line used to say itself: at least 16,
      // the rights to the video (§ 3 and § 5 of the terms).
      expect(v).toMatch(/\b16/);
      expect(v).toMatch(/3/);
      expect(v).toMatch(/5/);
      expect(v).not.toMatch(/[{}]/);
    });
  }
});

describe("a refusal names the limit it hit", () => {
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: too long, too large and (iOS) an original over the cap`, () => {
      for (const key of ["videoTooLong", "videoTooLongLight", "videoTooLongMax", "fileTooLarge", "fileTooLargeMax"] as const) {
        expect(app[`app.errors.${key}`], key).toContain("{max}");
      }
      expect(app["app.start.pickTooBig"]).toContain("{max}");
      // … and what the video is, wherever this browser knows.
      expect(app["app.errors.videoTooLong"]).toMatch(/\{length\}.*\{light\}/);
      expect(app["app.errors.videoTooLongLight"]).toContain("{length}");
      expect(app["app.errors.fileTooLarge"]).toContain("{size}");
      expect(app["app.start.pickTooBig"]).toContain("{size}");
    });
  }
});

describe("a limit's number and its unit", () => {
  const KEYS = [
    "app.errors.videoTooShort",
    "app.errors.timelineTooLong",
    "app.errors.videoTooLong",
    "app.errors.videoTooLongLight",
    "app.errors.videoTooLongMax",
    "app.errors.fileTooLarge",
    "app.errors.fileTooLargeMax",
    "app.start.usesMinutes",
    "app.start.countsAtLeast",
    "app.start.betaMinimum",
  ] as const;
  for (const [lang, app] of Object.entries(APPS)) {
    it(`${lang}: never a plain space between them`, () => {
      for (const key of KEYS) {
        const v = app[key];
        expect(v, key).toMatch(/\{(min|max|minutes|left)\}/);
        // A no-break space, or none (Korean writes the unit on).
        expect(v!.match(/\{(min|max|minutes|length|size|light|left)\} /g), `${key}: ${v}`).toBeNull();
        // Japanese sets no space around a number in its sentence.
        if (lang === "ja") expect(v!.match(/ \{(min|max|minutes|length|size|light)\}/g), `${key}: ${v}`).toBeNull();
      }
    });
  }
});
