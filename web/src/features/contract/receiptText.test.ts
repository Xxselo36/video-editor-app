import { describe, expect, it } from "vitest";
import { EFFECTS, type Declared, type Effect } from "@/lib/selling/types";
import { receiptRows, whatNext } from "./receiptText";

const effect = (code: Effect, over: Partial<Declared["effect"]> = {}): Declared["effect"] => ({
  code,
  ends_at: null,
  back: null,
  kept: null,
  price: null,
  days: null,
  month_days: null,
  currency: null,
  later: null,
  unsure: null,
  start_by: null,
  ...over,
});
const cancelled = (fx: Declared["effect"], over: Partial<Declared["declared"]> = {}): Declared => ({
  kind: "cancel",
  received_at: "2026-12-22T13:32:00Z",
  receipt: "d_1.x",
  declared: {
    name: "Lena Beispiel",
    email: "lena@example.com",
    contract: "CleoCuts Pro, bestellt am 15. Dezember 2026",
    type: "ordinary",
    reason: null,
    end: "soon",
    ...over,
  },
  effect: fx,
});
const withdrawn = (fx: Declared["effect"], over: Partial<Declared["declared"]> = {}): Declared => ({
  ...cancelled(fx, { type: null, end: null, ...over }),
  kind: "withdraw",
});
const CHANGE = { contract: "Wechsel zu CleoCuts Starter, bestellt am 22. Dezember 2026" };
const PRO = { plan: "Pro" };
const plain = (s: string) => s.replace(/\u00a0/g, " ");
const next = (d: Declared, known = {}, lang: "de" | "en" = "de") => whatNext(d, known, lang).map(plain);
const rows = (d: Declared, lang: "de" | "en" = "de") => receiptRows(d, lang).map((r) => [r.term, plain(r.text)]);

const ENDS = { ends_at: "2027-01-15T09:12:00Z" };

describe("the receipt of a cancellation", () => {
  it("names the end first, then what was declared, by the German clock", () => {
    const d = cancelled(effect("ends", ENDS));
    expect(rows(d)).toEqual([
      ["Vertrag endet", "15. Januar 2027, 10:12 Uhr (deutsche Zeit)"],
      ["Vertrag", "CleoCuts Pro, bestellt am 15. Dezember 2026"],
      ["Art", "Ordentlich, so bald wie möglich"],
      ["Name", "Lena Beispiel"],
      ["Eingegangen", "22. Dezember 2026, 14:32 Uhr (deutsche Zeit), über „Jetzt kündigen“"],
    ]);
    expect(receiptRows(d, "de").filter((r) => r.strong).map((r) => r.id)).toEqual(["ends"]);
    // A day never breaks over two lines.
    expect(receiptRows(d, "de")[1].text).toContain("15.\u00a0Dezember\u00a02026");
  });

  it("says a wished day, a reason, and no name that wasn't given", () => {
    const d = cancelled(effect("ends_latest", ENDS), {
      type: "extraordinary",
      reason: "Ich kann es nicht nutzen.",
      end: "2027-02-01",
      name: null,
    });
    expect(rows(d)).toEqual([
      ["Vertrag", "CleoCuts Pro, bestellt am 15. Dezember 2026"],
      ["Art", "Außerordentlich, aus wichtigem Grund, zum 1. Februar 2027"],
      ["Grund", "Ich kann es nicht nutzen."],
      ["Eingegangen", "22. Dezember 2026, 14:32 Uhr (deutsche Zeit), über „Jetzt kündigen“"],
    ]);
  });

  it("in English says whose time it is", () => {
    const d = cancelled(effect("in_mail"), { contract: "CleoCuts subscription, monthly" });
    expect(rows(d, "en")).toEqual([
      ["Contract", "CleoCuts subscription, monthly"],
      ["Type", "Ordinary, as soon as possible"],
      ["Name", "Lena Beispiel"],
      ["Received", "22 December 2026, 14:32 (German time), by “Cancel now”"],
    ]);
  });

  it("what follows, by the effect", () => {
    expect(next(cancelled(effect("ends", ENDS)))).toEqual([
      "Bis dahin nutzt du alles wie bisher. Es wird nichts mehr abgebucht.",
      "Angefangene Projekte kannst du bis zu ihrem Datum noch fertig machen. Die 3 Exporte pro Video sind schon bezahlt.",
      "Fertige Videos bleiben 90 Tage nach dem letzten Export.",
    ]);
    expect(next(cancelled(effect("ends", { ...ENDS, later: true })))[0]).toBe(
      "Bis dahin nutzt du alles wie bisher und zahlst wie bisher. Danach wird nichts mehr abgebucht.",
    );
    // Paid, but not started: there is nothing to go on with until then.
    const waits = { ...ENDS, start_by: "2026-12-29T09:12:00Z" };
    expect(next(cancelled(effect("ends", waits)))).toEqual([
      "Es wird nichts mehr abgebucht. Dein Tarif läuft noch nicht, weil die E-Mail mit deinem Vertrag noch nicht raus ist. " +
        "Startet er bis zum 29. Dezember 2026 nicht, bekommst du alles zurück, was du bezahlt hast.",
    ]);
    expect(next(cancelled(effect("ends", waits)), {}, "en")[0]).toMatch(/If it doesn't start by 29 December 2026, you get back everything you paid\.$/);
    // The month wasn't paid: it ended the moment the declaration came.
    expect(next(cancelled(effect("ends", { ends_at: "2026-12-22T13:32:00Z" })))).toEqual([
      "Dein Vertrag ist beendet. Es wird nichts mehr abgebucht.",
    ]);
    expect(next(cancelled(effect("ends_latest", ENDS), { type: "extraordinary" }))).toEqual([
      "Es wird nichts mehr abgebucht. Dein Tarif endet spätestens am 15. Januar 2027, 10:12 Uhr (deutsche Zeit).",
      "Wir prüfen deinen Grund und schreiben dir an lena@example.com.",
    ]);
    expect(next(cancelled(effect("in_mail")))).toEqual(["Wann dein Vertrag endet, steht in der E-Mail."]);
    expect(next(cancelled(effect("none")))[0]).toMatch(/^Zu deinem Konto finden wir keinen Vertrag\./);
  });

  it("an order nobody paid: by its day and time, and no more than is sure", () => {
    const over = (unsure: boolean | null) => cancelled(effect("order_over", { unsure }));
    const known = { orderedAt: "2026-12-15T09:12:00Z" };
    expect(next(over(false), known)).toEqual([
      "Deine Bestellung vom 15. Dezember 2026, 10:12 Uhr (deutsche Zeit) ist beendet. Du hast nichts bezahlt und schuldest nichts.",
    ]);
    expect(next(over(true), known)).toEqual([
      "Deine Bestellung vom 15. Dezember 2026, 10:12 Uhr (deutsche Zeit) ist beendet. Du schuldest nichts. Hast du gerade eben noch bezahlt, bekommst du alles zurück.",
    ]);
    expect(next(over(null))).toEqual([
      "Deine Bestellung ist beendet. Du schuldest nichts. Hast du gerade eben noch bezahlt, bekommst du alles zurück.",
    ]);
    expect(next(over(false))).toEqual(["Deine Bestellung ist beendet. Du hast nichts bezahlt und schuldest nichts."]);
  });
});

describe("the receipt of a withdrawal", () => {
  it("repeats the declaration", () => {
    expect(rows(withdrawn(effect("refund")))).toEqual([
      ["Erklärung", "„Ich widerrufe diesen Vertrag.“"],
      ["Vertrag", "CleoCuts Pro, bestellt am 15. Dezember 2026"],
      ["Name", "Lena Beispiel"],
      ["Eingegangen", "22. Dezember 2026, 14:32 Uhr (deutsche Zeit)"],
    ]);
  });

  it("says the sum to the cent, and shows it only when it adds up", () => {
    const refund = (n: Partial<Declared["effect"]>) => next(withdrawn(effect("refund", { currency: "EUR", ...n })));
    const after = "Fertige Videos kannst du weiter herunterladen, neue Exporte gehen nicht mehr.";
    const bank = "Je nach Bank siehst du das Geld in etwa 5 bis 10 Werktagen.";
    expect(refund({ back: 2322, kept: 677, price: 2999, days: 7, month_days: 31 })).toEqual([
      "Dein Tarif ist beendet. Wir erstatten 23,22 € (29,99 € minus 7 Tage).",
      bank,
      after,
    ]);
    expect(refund({ back: 2902, kept: 97, price: 2999, days: 1, month_days: 31 })[0]).toBe(
      "Dein Tarif ist beendet. Wir erstatten 29,02 € (29,99 € minus 1 Tag).",
    );
    expect(refund({ back: 2999, kept: 0, price: 2999, days: 0 })[0]).toBe(
      "Dein Tarif ist beendet. Wir erstatten 29,99 €, den vollen Preis.",
    );
    // Two plans' payments go back: price and days are only the last one's.
    expect(refund({ back: 6500, kept: 1176, price: 6999, days: 9 })[0]).toBe(
      "Dein Tarif ist beendet. Wir erstatten 65,00 €.",
    );
    expect(refund({ back: 0, kept: 2999, price: 2999, days: 31 })).toEqual(["Dein Tarif ist beendet.", after]);
  });

  it("only the change, or something to look at", () => {
    expect(next(withdrawn(effect("change_undone"), CHANGE), PRO)).toEqual([
      "Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro läuft weiter.",
    ]);
    expect(next(withdrawn(effect("change_undone"), CHANGE))).toEqual([
      "Dein Wechsel zu Starter ist widerrufen. Dein Tarif läuft weiter.",
    ]);
    // In a contract that ends the plan doesn't go on.
    expect(next(withdrawn(effect("change_undone", ENDS), CHANGE), PRO)).toEqual([
      "Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro endet am 15. Januar 2027, 10:12 Uhr (deutsche Zeit).",
    ]);
    expect(next(withdrawn(effect("change_undone", ENDS), CHANGE))).toEqual([
      "Dein Wechsel zu Starter ist widerrufen. Dein Tarif endet am 15. Januar 2027, 10:12 Uhr (deutsche Zeit).",
    ]);
    const check = "Wir prüfen deinen Widerruf und schreiben dir an lena@example.com.";
    expect(next(withdrawn(effect("check"), CHANGE), { plan: "Studio" })).toEqual([`${check} Bis dahin läuft Studio weiter.`]);
    expect(next(withdrawn(effect("check", ENDS)), PRO)).toEqual([
      check,
      "Es wird nichts mehr abgebucht. Dein Tarif endet spätestens am 15. Januar 2027, 10:12 Uhr (deutsche Zeit).",
    ]);
    // Signed out nothing else is said, whatever there is.
    expect(next(withdrawn(effect("in_mail"), { contract: "CleoCuts-Abo, monatlich" }), PRO)).toEqual([check]);
  });

  it("reads the change's plan in English, too", () => {
    const d = withdrawn(effect("change_undone"), { contract: "Change to CleoCuts Starter, ordered on 22 December 2026" });
    expect(next(d, PRO, "en")).toEqual(["You have withdrawn from your change to Starter. Your Pro plan goes on."]);
  });
});

describe("every effect the server names", () => {
  it("has its sentences on both forms, in both languages, with nothing left open", () => {
    for (const code of EFFECTS) {
      for (const d of [cancelled(effect(code, ENDS)), withdrawn(effect(code, ENDS))]) {
        for (const lang of ["de", "en"] as const) {
          const said = whatNext(d, {}, lang);
          expect(said.length, `${d.kind} ${code} ${lang}`).toBeGreaterThan(0);
          expect(said.join(" "), `${d.kind} ${code} ${lang}`).not.toMatch(/[{}]|undefined|null|NaN/);
        }
      }
    }
  });

  it("one this page doesn't know yet leaves the rest of the receipt alone", () => {
    expect(whatNext(cancelled(effect("a_new_one" as Effect)), {}, "de")).toEqual([]);
  });
});
