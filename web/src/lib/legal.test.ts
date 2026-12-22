import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { LandingKey } from "@/i18n/messages/en";
import { deLanding } from "@/i18n/messages/de/landing";
import { enLanding } from "@/i18n/messages/en/landing";
import { esLanding } from "@/i18n/messages/es/landing";
import { frLanding } from "@/i18n/messages/fr/landing";
import { hiLanding } from "@/i18n/messages/hi/landing";
import { idLanding } from "@/i18n/messages/id/landing";
import { itLanding } from "@/i18n/messages/it/landing";
import { jaLanding } from "@/i18n/messages/ja/landing";
import { koLanding } from "@/i18n/messages/ko/landing";
import { nlLanding } from "@/i18n/messages/nl/landing";
import { plLanding } from "@/i18n/messages/pl/landing";
import { ptLanding } from "@/i18n/messages/pt/landing";
import { ruLanding } from "@/i18n/messages/ru/landing";
import { trLanding } from "@/i18n/messages/tr/landing";
import { BACKUP_KEEP_DAYS, BETA_GRANT, mailto, NOTICE_MAIL, PROCESSORS, TRANSFER_BASIS } from "./legal";

const LANDINGS: Record<string, Partial<Record<LandingKey, string>>> = {
  de: deLanding,
  en: enLanding,
  es: esLanding,
  fr: frLanding,
  hi: hiLanding,
  id: idLanding,
  it: itLanding,
  ja: jaLanding,
  ko: koLanding,
  nl: nlLanding,
  pl: plLanding,
  pt: ptLanding,
  ru: ruLanding,
  tr: trLanding,
};

describe("PROCESSORS: the transfer basis per provider (Art. 13(1)(f) GDPR)", () => {
  it("names one for every provider, in both languages", () => {
    for (const p of PROCESSORS) {
      const basis = TRANSFER_BASIS[p.transfer];
      expect(basis, p.name).toBeDefined();
      expect(basis.de).toContain("DSGVO");
      expect(basis.en).toContain("GDPR");
    }
  });

  it("uses the clauses for the providers that are not on the DPF list", () => {
    // dataprivacyframework.gov, queried 2026-11-30 and 2026-12-01: Modal
    // Labs, Groq and Anthropic not listed; the others active.
    const scc = PROCESSORS.filter((p) => p.transfer === "scc").map((p) => p.name);
    expect(scc).toEqual(["Modal", "Groq", "Anthropic"]);
  });
});

describe("mailto", () => {
  it("is the plain address without a prefilled mail", () => {
    expect(mailto("a@example.com")).toBe("mailto:a@example.com");
  });

  it("percent-encodes subject and body and joins the lines with CRLF (RFC 6068)", () => {
    const url = mailto("a@example.com", { subject: "Ä & ?", body: ["one: x", "", "two"] });
    expect(url).toBe("mailto:a@example.com?subject=%C3%84%20%26%20%3F&body=one%3A%20x%0D%0A%0D%0Atwo");
    expect(url).not.toMatch(/\s/);
  });
});

describe("NOTICE_MAIL: the Art. 16 DSA notice template", () => {
  it("asks for what Art. 16(2) needs, in both languages", () => {
    for (const lang of ["de", "en"] as const) {
      const { subject, body } = NOTICE_MAIL[lang];
      expect(subject).toContain("Art. 16 DSA");
      const text = body.join("\n");
      // (b) where the content is, (a) why it is illegal, (c) name and
      // e-mail, optional for child sexual abuse material, (d) good faith.
      expect(text).toMatch(lang === "de" ? /Link zum Projekt/ : /Link to the project/);
      expect(text).toMatch(lang === "de" ? /rechtswidrig\?/ : /illegal\?/);
      expect(text).toMatch(lang === "de" ? /Name und E-Mail-Adresse.*freiwillig/ : /Name and e-mail address.*optional/);
      expect(text).toMatch(lang === "de" ? /in gutem Glauben/ : /in good faith/);
    }
    // The same template in both languages.
    expect(NOTICE_MAIL.de.body.length).toBe(NOTICE_MAIL.en.body.length);
  });
});

describe("BACKUP_KEEP_DAYS in the landing FAQ (launch audit: deleting a project)", () => {
  it("is the number of days every language's answer gives for the backups", () => {
    // The FAQ can't read the constant, so it states the number itself; a
    // new backup period has to change all 14 answers (and the privacy
    // policy follows the constant). The number stays with its unit: no
    // plain space after it ("15\u00a0Tagen", "15日"), so a line never ends on it.
    expect(Object.keys(LANDINGS)).toHaveLength(14);
    for (const [lang, landing] of Object.entries(LANDINGS)) {
      const answer = landing["site.faq.delete.a"] ?? "";
      expect(answer, lang).toMatch(new RegExp(`(^|\\D)${BACKUP_KEEP_DAYS}(?![ \\d])`));
    }
  });
});

describe("BETA_GRANT: what the terms promise an approved address (the closed beta)", () => {
  it("is what the backend gives it unless its settings say otherwise", () => {
    const accounts = readFileSync(new URL("../../../backend/accounts.py", import.meta.url), "utf8");
    const byDefault = (name: string) => {
      const m = new RegExp(`os\\.environ\\.get\\("${name}", ""\\)\\.strip\\(\\)\\s+try:\\s+value = \\w+\\(raw\\) if raw else ([\\d.]+)`).exec(accounts);
      expect(m, name).not.toBeNull();
      return Number(m![1]);
    };
    expect(byDefault("CLEO_BETA_MINUTES")).toBe(BETA_GRANT.minutes);
    expect(byDefault("CLEO_BETA_MONTHS")).toBe(BETA_GRANT.months);
  });
});
