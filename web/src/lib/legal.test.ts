import { describe, expect, it } from "vitest";
import { mailto, NOTICE_MAIL, PROCESSORS, TRANSFER_BASIS } from "./legal";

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
    // dataprivacyframework.gov, queried 2026-11-30: Modal Labs, Groq and
    // Anthropic not listed; the others active.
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
