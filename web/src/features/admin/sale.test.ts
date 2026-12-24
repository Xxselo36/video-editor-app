import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { SAY } from "./messages";
import { saleShown, saleView } from "./sale";
import { SALE_HINTS, SALE_MISSING, type Overview, type Sale } from "./types";

const sale = (over: Partial<Sale> = {}): Sale => ({ mode: "live", state: "ready", started: false, missing: [], since: null, ...over });
const view = (over: Partial<Sale> = {}, { lang = "de", siteReady = true, sellsToMe = true }: { lang?: "de" | "en"; siteReady?: boolean; sellsToMe?: boolean } = {}) =>
  saleView(sale(over), { t: SAY[lang], lang, siteReady, sellsToMe });

describe("what the sale's card says", () => {
  it("says every thing that can be missing, in both languages, in the server's words", () => {
    const python = readFileSync(new URL("../../../../backend/orders.py", import.meta.url), "utf8");
    const named = /^SALE_MISSING = \(([\s\S]*?)\n\s*\)/m.exec(python)?.[1] ?? "";
    for (const lang of ["de", "en"] as const)
      for (const missing of SALE_MISSING) {
        const { needs, button } = view({ state: "missing", missing: [missing] }, { lang });
        expect(needs, missing).toHaveLength(1);
        // (An unknown key would come back as itself.)
        expect(needs[0], missing).toMatch(/^[A-ZÄÖÜ].{12,}[.:/a-z]$/);
        expect(needs[0], missing).not.toMatch(/sale\.needs|stripe_|price_/);
        expect(button).toBeNull();
      }
    // (Read from the server's file, so one it learns fails here first.)
    expect(named).toContain('"operator"');
  });

  it("says what is worth doing, and lets the sale be", () => {
    for (const lang of ["de", "en"] as const)
      for (const hint of SALE_HINTS) {
        const said = view({ hints: [hint] }, { lang });
        expect(said.hints, hint).toHaveLength(1);
        expect(said.hints[0], hint).not.toMatch(/sale\.hints|mail_read/);
        // Nothing waits for it: neither the start nor the look of the card.
        expect({ ...said, hints: [] }, hint).toEqual(view({}, { lang }));
      }
    expect(view({ hints: ["mail_read"] }).hints[0]).toContain("RESEND_API_KEY");
    // (An older server names none; a newer one may name one we don't know.)
    expect(view().hints).toEqual([]);
    expect(view({ hints: ["a_new_one" as "mail_read"] }).hints).toEqual([]);
  });

  it("asks before the sale starts and before it pauses, not to go on", () => {
    expect(view().title).toBe("Der Verkauf kann starten");
    expect(view().button).toMatchObject({ open: true, label: "Verkauf starten", strong: true, asks: { yes: "Jetzt starten" } });
    const since = "2027-01-05T10:00:00+00:00";
    const open = view({ state: "open", started: true, since });
    expect([open.title, open.text]).toEqual(["Der Verkauf läuft", "Seit 5. Jan. 2027 kann jeder bestellen."]);
    expect(open.button).toMatchObject({ open: false, label: "Pausieren", strong: false, asks: { yes: "Pausieren" } });
    const paused = view({ state: "paused", started: true, since });
    expect(paused.button).toEqual({ open: true, label: "Weiter verkaufen", strong: true });
    expect(paused.text).toContain("Laufende Verträge gehen weiter.");
  });

  it("names a price's trouble once, whatever is wrong with it", () => {
    expect(view({ state: "missing", missing: ["price_tax", "price_currency", "price_missing"] }).needs).toHaveLength(1);
  });

  it("a sale that ran and lacks something stands still: that is loud, and can be paused", () => {
    const still = view({ state: "missing", started: true, missing: ["mail", "stripe_key"] });
    expect([still.title, still.tone, still.needs.length]).toEqual(["Der Verkauf steht still", "danger", 2]);
    expect(still.button?.open).toBe(false);
  });

  it("doesn't start while the site still speaks of a closed beta", () => {
    const early = view({}, { siteReady: false });
    expect(early.needs).toEqual(["Die Website sagt noch „geschlossene Beta“."]);
    expect(early.button).toBeNull();
    // Once it runs, the site's words stop nothing.
    expect(view({ state: "open", started: true }, { siteReady: false }).button?.open).toBe(false);
  });

  it("with a test key there is nothing to start", () => {
    const test = view({ mode: "test", state: "test" });
    expect([test.title, test.button]).toEqual(["Verkauf im Testmodus", null]);
  });

  it("says that only the owner sees the prices when that is so", () => {
    expect(view({ state: "missing", missing: ["mail"] }).text).toBe("Noch siehst nur du die Preise.");
    expect(view({ state: "missing", missing: ["mail"] }, { sellsToMe: false }).text).toBeNull();
  });

  it("is there once the server has a key; until it has said so, for whom plans are sold", () => {
    expect(saleShown(null, true)).toBe(true);
    expect(saleShown(undefined, false)).toBe(false);
    expect(saleShown({ sale: null } as Overview, true)).toBe(false);
    expect(saleShown({ sale: sale() } as Overview, false)).toBe(true);
  });
});
