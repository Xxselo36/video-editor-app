// Which terms /terms shows: the server's while plans are sold, else the
// beta's. (The whole text of the real server: e2e/contract-legal.spec.ts.)
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Terms } from "@/lib/selling/types";

const TERMS: Terms = {
  version: "2026-12-23",
  sections: [
    {
      key: "plans",
      title: "8. Tarife",
      blocks: [
        ["h2", "8. Tarife"],
        ["h3", "Bestellung"],
        ["li", "Auf der Bestellseite siehst du alle Angaben."],
        ["li", "Eine Mail an hallo@example.com genügt."],
        ["p", "Für die Zahlung gelten die Bedingungen von Link (https://link.com/de/terms)."],
        ["li", "Größe: höchstens 10 GB."],
      ],
    },
    {
      key: "widerruf",
      title: "10. Widerruf",
      blocks: [
        ["h2", "10. Widerruf"],
        ["p", "Verbraucher haben das folgende Widerrufsrecht:"],
        ["h1", "Widerrufsbelehrung"],
        ["h2", "Widerrufsrecht"],
        ["p", "Sie haben das Recht, binnen vierzehn Tagen diesen Vertrag zu widerrufen."],
        ["break"],
        ["h1", "Muster-Widerrufsformular"],
        ["p", "– Datum"],
        ["break"],
        ["p", "Wie wir mit deinen Daten umgehen, steht hier: https://cleocuts.com/data."],
      ],
    },
  ],
};

const fetched = vi.fn<typeof fetch>();
beforeEach(() => {
  vi.resetModules();
  vi.stubGlobal("fetch", fetched.mockReset());
  vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", "1");
  vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", "https://api.example.com");
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const sold = () => fetched.mockImplementation(async () => Response.json(TERMS));
const notSold = () => fetched.mockImplementation(async () => Response.json({ detail: { code: "billing_disabled" } }, { status: 404 }));
const gone = () => fetched.mockRejectedValue(new TypeError("fetch failed"));

async function page(): Promise<string> {
  const { default: TermsPage } = await import("./page");
  return renderToStaticMarkup((await TermsPage()) as ReactNode).replace(/\u00a0/g, " ");
}
const article = (html: string, lang: "de" | "en") => new RegExp(`<article[^>]*lang="${lang}".*?</article>`).exec(html)![0];
/** Its words, a line for each block. */
const words = (html: string) =>
  html
    .replace(/<\/?(a|b)\b[^>]*>/g, "")
    .replace(/<[^>]+>/g, "\n")
    .replace(/\n+/g, "\n")
    .trim();
const BETA = /beta|free of charge|kostenlos/i;

describe("while plans are sold", () => {
  it("the server's German text stands there as it comes, each section with its anchor", async () => {
    sold();
    const de = article(await page(), "de");
    const text = words(de);
    for (const { key, blocks } of TERMS.sections) {
      expect(de).toMatch(new RegExp(`<h2 id="${key}"`));
      for (const [, said] of blocks) if (said) expect(text.split("\n")).toContain(said);
    }
    // A title is there once, the day is the version's.
    expect(text.match(/8\. Tarife/g)).toHaveLength(1);
    expect(text).toContain("Stand: 23. Dezember 2026");
    // Neighbours are one list, and what stands between two lists stays there.
    expect(de.match(/<ul/g)).toHaveLength(2);
    // No draft: it is part of the contracts.
    expect(text).not.toContain("Entwurf");
  });

  it("its addresses are links, without the sentence's full stop, and it comes as a PDF", async () => {
    sold();
    const de = article(await page(), "de");
    expect([...de.matchAll(/<a href="([^"]+)"[^>]*>([^<]+)</g)].map((m) => m[1])).toEqual([
      "mailto:hallo@example.com",
      "https://link.com/de/terms",
      "https://cleocuts.com/data",
    ]);
    expect(de).toContain('href="https://api.example.com/billing/documents/terms.pdf"');
  });

  it("the notice of the right to withdraw and its form stand apart from our own words", async () => {
    sold();
    const boxes = [...article(await page(), "de").matchAll(/<div class="[^"]*border[^"]*">(.*?)<\/div>/g)].map((m) => words(m[1]));
    expect(boxes).toEqual([
      "Widerrufsbelehrung\nWiderrufsrecht\nSie haben das Recht, binnen vierzehn Tagen diesen Vertrag zu widerrufen.",
      "Muster-Widerrufsformular\n– Datum",
    ]);
  });

  it("in English there is the general part, and that the German version applies", async () => {
    sold();
    const html = await page();
    const en = words(article(html, "en"));
    expect(en).toContain("Paid plans are sold in German only. The German version applies.");
    expect(en).toContain("Your content and our right to process it");
    expect(en).toContain("Last updated: 23 December 2026");
    expect(en).not.toMatch(BETA);
    expect(en).not.toMatch(/Draft|30 days' notice|Stripe/);
    // Hidden in a German app; the German text is there in every language.
    expect(html).toMatch(/<article lang="en" data-legal-lang="en"/);
    expect(html).not.toMatch(/data-legal-lang="de"/);
  });

  it("the page is found by what it says then", async () => {
    sold();
    const { generateMetadata } = await import("./page");
    const parent = Promise.resolve({ openGraph: null, twitter: null }) as never;
    expect((await generateMetadata({}, parent)).description).toMatch(/plans, cancellation, the right of withdrawal/);
    vi.resetModules();
    notSold();
    const later = await import("./page");
    expect((await later.generateMetadata({}, parent)).description).toMatch(/\(beta\)/);
  });
});

describe("while nothing is sold", () => {
  it.each(["", "1"])("the beta's terms stay, whatever the build says of plans (%j)", async (plans) => {
    vi.stubEnv("NEXT_PUBLIC_BILLING_ENABLED", plans);
    notSold();
    const html = await page();
    expect(words(article(html, "de"))).toContain("In der geschlossenen Beta zahlst du nichts.");
    expect(words(article(html, "en"))).toContain("You pay nothing in the closed beta.");
    expect(html).not.toMatch(/Sold through Link|Stripe|Widerruf/);
  });

  it("with accounts off the server isn't even asked", async () => {
    vi.stubEnv("NEXT_PUBLIC_AUTH_TEST", "");
    const html = await page();
    expect(words(article(html, "de"))).toContain("Während der offenen Beta ist CleoCuts kostenlos.");
    expect(fetched).not.toHaveBeenCalled();
  });
});

describe("the server is asked", () => {
  it("again when somebody comes after five minutes", async () => {
    sold();
    await page();
    expect(fetched).toHaveBeenCalledWith("https://api.example.com/billing/terms", { next: { revalidate: 300 } });
  });

  it("in vain while the site is built: the beta's, and the next visit asks again", async () => {
    vi.stubEnv("NEXT_PHASE", "phase-production-build");
    gone();
    expect(words(article(await page(), "de"))).toContain("In der geschlossenen Beta zahlst du nichts.");
  });

  it("in vain later: no new page, so the one that was there stays (Next's revalidation)", async () => {
    gone();
    await expect(page()).rejects.toThrow("fetch failed");
    fetched.mockImplementation(async () => new Response("", { status: 503 }));
    vi.resetModules();
    await expect(page()).rejects.toThrow("terms: 503");
  });
});
