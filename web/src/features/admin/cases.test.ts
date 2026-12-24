import { describe, expect, it } from "vitest";
import { liveIn } from "@/lib/__tests__/zone";
import { ApiError } from "@/lib/api";
import { Refusal } from "@/lib/selling/ask";
import { boughtAs, doneOf, isOver, orderOf, parseCents, questionOf, recentOf, refusalOf, viewOf, type CaseView, type Words } from "./cases";
import { isStranger } from "./contracts";
import { SAY } from "./messages";
import { NEEDS, type Case, type Proposal } from "./types";

// (When something came in is told by the owner's own clock.)
liveIn("Europe/Berlin");

const NOW = Date.parse("2026-12-23T08:12:00Z");
const DE: Words = { t: SAY.de, lang: "de", now: NOW };
const EN: Words = { t: SAY.en, lang: "en", now: NOW };

/** Lena's Pro plan, withdrawn after seven days without signing in. */
const SEVEN_DAYS: Proposal = { paid: 2999, price: 2999, back: 2322, kept: 677, days: 7, month_days: 31 };
const kase = (over: Partial<Case> = {}): Case => ({
  id: "d_1",
  kind: "withdraw",
  needs: "signed_out",
  via: "web",
  received_at: "2026-12-22T13:36:00Z",
  user_id: "user_1",
  order_id: "o_1",
  name: "Lena Beispiel",
  email: "lena@example.com",
  buyer: { name: "Lena Beispiel", email: "lena@example.com" },
  contract: "CleoCuts Pro, bestellt am 15. Dezember 2026",
  plan: "pro",
  ends_at: "2027-01-15T09:12:00Z",
  ended_at: null,
  declared: { type: null, reason: null, end: null },
  effect: "check",
  state: "applied",
  refund: null,
  start_by: null,
  amount: null,
  why: null,
  receipt_held: false,
  proposal: SEVEN_DAYS,
  actions: ["withdraw_now", "dismiss"],
  orders: [],
  handled_at: null,
  handled_by: null,
  note: null,
  ...over,
});
/** Something the server noticed itself. */
const own = (over: Partial<Case>): Case =>
  kase({ kind: "case", via: "system", declared: null, effect: null, ends_at: null, proposal: null, actions: ["dismiss"], ...over });
const cancelled = (over: Partial<Case> = {}): Case =>
  kase({ kind: "cancel", effect: "ends", declared: { type: "ordinary", reason: null, end: "soon" }, proposal: null, actions: ["end_now", "dismiss"], ...over });
/** The running month, by our own rules: what ending it today gives back. */
const DAYS_LEFT: Proposal = { price: 2999, back: 2225, kept: 774, days: 8, month_days: 31 };
/** What is paid of a month that wasn't when somebody cancelled. */
const unpaid = (back = 0): Proposal => ({ back, kept: 0, paid: back, days: 0 });

const flat = (text: string) => text.replace(/\u00a0/g, " ");
/** The sentences as one reads them, the amounts in their places. */
const read = (view: CaseView) =>
  flat([...view.lines.map(({ text, bold }) => Object.entries(bold ?? {}).reduce((s, [k, v]) => s.replaceAll(`{${k}}`, v), text)), view.deadline?.text].filter(Boolean).join(" "));
const labels = (view: CaseView) => view.buttons.map((b) => flat(b.label));
const see = (c: Case, words = DE, picked?: string) => {
  const view = viewOf(c, words, picked);
  return { title: flat(view.title), text: read(view), buttons: labels(view), does: view.buttons.map((b) => (b.asks ? `${b.does}?` : b.does)) };
};

describe("every kind the server has", () => {
  it("has a title, a sentence and at least one button, in German and English", () => {
    for (const words of [DE, EN])
      for (const needs of NEEDS)
        for (const c of [kase({ needs }), cancelled({ needs, proposal: DAYS_LEFT }), own({ needs, amount: 500, actions: ["retry", "end_now", "dismiss"], proposal: DAYS_LEFT })]) {
          const view = viewOf(c, words);
          const all = [view.title, read(view), ...labels(view), ...view.facts].join(" ");
          expect(view.title.length, needs).toBeGreaterThan(5);
          expect(read(view).length, needs).toBeGreaterThan(20);
          expect(view.buttons.length, needs).toBeGreaterThan(0);
          expect(all, needs).not.toMatch(/[{}]|undefined|NaN|null|Invalid|[a-z]_[a-z]/);
        }
  });

  it("offers only what the server names", () => {
    for (const needs of NEEDS) {
      const none = viewOf(kase({ needs, actions: [], email: null, user_id: null }), DE).buttons;
      expect(none, needs).toEqual([]);
      const dismiss = viewOf(own({ needs, email: null, user_id: null }), DE).buttons;
      expect(dismiss.map((b) => b.does), needs).toEqual(["dismiss"]);
    }
  });

  it("still says something about one this page doesn't know", () => {
    for (const code of ["brand_new", "constructor"]) {
      const got = see(own({ needs: code as Case["needs"] }));
      expect(got).toMatchObject({ title: `Ein neuer Fall: ${code}`, buttons: ["Schon erledigt"] });
    }
  });
});

describe("a withdrawal", () => {
  it("without signing in: who stands in the contract, what goes back, until when", () => {
    const view = viewOf(kase(), DE);
    expect(view.facts.map(flat)).toEqual(["Lena Beispiel", "lena@example.com", "Pro", expect.stringMatching(/^gestern, /)]);
    expect(see(kase())).toEqual({
      title: "Widerruf ohne Anmeldung",
      text: "Das Formular kann jeder ausfüllen. Im Vertrag steht Lena Beispiel. Passt das, gib das Geld zurück. 23,22 € gehen zurück, 6,77 € bleiben dir für 7 Tage. Frist: 5. Januar.",
      buttons: ["23,22 € zurückgeben", "Nichts zurückgeben"],
      does: ["withdraw_now?", "dismiss?"],
    });
    expect(see(kase(), EN).text).toBe(
      "Anyone can fill in the form. The contract says Lena Beispiel. If that fits, refund the money. €23.22 goes back, you keep €6.77 for 7 days. Deadline: 5 January.",
    );
    // The amounts stand out.
    expect(view.lines[1].bold).toEqual({ back: "23,22\u00a0€", kept: "6,77\u00a0€" });
  });

  it("names the address in the contract as well when it is another one", () => {
    const buyer = { name: "Lena B. Beispiel", email: "l.beispiel@example.net" };
    expect(see(kase({ buyer })).text).toContain("Im Vertrag steht Lena B. Beispiel, l.beispiel@example.net.");
    expect(see(kase({ buyer: { name: "Lena Beispiel", email: "LENA@example.com " } })).text).toContain("Im Vertrag steht Lena Beispiel.");
    expect(see(kase({ buyer: { name: null, email: "lena@example.com" } })).text).toContain("Im Vertrag steht lena@example.com.");
    // Where the sentence doesn't, a fact does.
    expect(viewOf(kase({ needs: "after_change", buyer }), DE).facts).toContain("im Vertrag: Lena B. Beispiel, l.beispiel@example.net");
    expect(viewOf(kase({ needs: "after_change" }), DE).facts.join(" ")).not.toContain("im Vertrag");
  });

  it("warns in the last week of the 14 days, and after them", () => {
    const at = (days: number) => viewOf(kase({ received_at: new Date(NOW - days * 86_400_000).toISOString() }), DE).deadline!;
    expect([at(1).soon, at(6.9).soon, at(7.1).soon, at(20).soon]).toEqual([false, false, true, true]);
    expect(flat(at(9).text)).toBe("Frist: 28. Dezember.");
  });

  it("until when the money has to be back: 14 days after the German day it came in, in every hour of the weeks before the clocks change", () => {
    const by = (at: number) => flat(viewOf(kase({ received_at: new Date(at).toISOString() }), DE).deadline!.text);
    // 14 times 24 hours are another day there: this one came in at 23:30.
    expect(by(Date.parse("2027-03-16T22:30:00Z"))).toBe("Frist: 30. März.");
    const berlin = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Berlin" });
    const words = new Intl.DateTimeFormat("de", { timeZone: "UTC", day: "numeric", month: "long" });
    const wrong: string[] = [];
    for (const from of [Date.UTC(2027, 2, 12, 0, 30), Date.UTC(2027, 9, 15, 0, 30)]) {
      for (let at = from; at < from + 18 * 86_400_000; at += 3_600_000) {
        const [y, m, d] = berlin.format(at).split("-").map(Number);
        const right = `Frist: ${words.format(Date.UTC(y, m - 1, d + 14))}.`;
        if (by(at) !== right) wrong.push(`${new Date(at).toISOString()}: ${by(at)} instead of ${right}`);
      }
    }
    expect(wrong).toEqual([]);
  });

  it("gives everything back when nothing may be kept, and says so of one day", () => {
    const all = { ...SEVEN_DAYS, back: 2999, kept: 0, days: 0 };
    expect(see(kase({ proposal: all })).text).toContain("29,99 € gehen zurück, alles, was bezahlt wurde. Frist:");
    expect(see(kase({ proposal: { ...SEVEN_DAYS, back: 2902, kept: 97, days: 1 } })).text).toContain("für 1 Tag.");
  });

  it("moves no money the server can't name", () => {
    const view = viewOf(kase({ proposal: null }), DE);
    expect(see(kase({ proposal: null }))).toMatchObject({ buttons: ["Nichts zurückgeben"] });
    expect(read(view)).toContain("Der Betrag fehlt gerade.");
    expect(view.recommended).toBe(false);
  });

  it("after the 14 days: nothing has to go back, but may", () => {
    const late = kase({ needs: "late", via: "account" });
    expect(see(late)).toEqual({
      title: "Widerruf nach der Frist",
      text: "Die 14 Tage sind vorbei, du musst nichts zurückgeben. Der Vertrag endet am 15. Januar, 10:12 Uhr. Schreib der Person das kurz.",
      buttons: ["Nichts zurückgeben", "Trotzdem zurückgeben"],
      does: ["dismiss?", "withdraw_now?"],
    });
    // Another month is paid since: it can only be ended today.
    expect(see({ ...late, actions: ["end_now", "dismiss"], proposal: DAYS_LEFT }).does).toEqual(["dismiss?", "end_now?"]);
    // … also when it came without signing in: the server offers no more.
    expect(see(kase({ actions: ["end_now", "dismiss"], proposal: DAYS_LEFT }))).toMatchObject({
      title: "Widerruf ohne Anmeldung",
      text: expect.stringContaining("Die 14 Tage sind vorbei"),
      does: ["dismiss?", "end_now?"],
    });
    // Nothing is left to give back, or the contract is over.
    expect(see({ ...late, proposal: { ...SEVEN_DAYS, back: 0, kept: 2999, days: 31 } }).buttons).toEqual(["Nichts zurückgeben"]);
    for (const over of [{ ended_at: "2026-12-20T09:00:00Z" }, { ends_at: "2026-12-22T09:00:00Z" }, { ends_at: null }]) {
      expect(see({ ...late, ...over, proposal: null })).toMatchObject({ text: expect.stringContaining("Der Vertrag ist schon zu Ende."), buttons: ["Nichts zurückgeben"] });
    }
  });

  it("of the whole contract after a change: the days are of two plans", () => {
    const c = kase({ needs: "after_change", via: "account", plan: "studio", proposal: { paid: 7676, price: 6999, back: 6322, kept: 1354, days: 10, month_days: 31 } });
    expect(see(c)).toMatchObject({
      title: "Ganzer Vertrag widerrufen",
      text: "Die Person hat vorher den Tarif gewechselt. Die Tage in beiden Tarifen sind schon abgezogen. 63,22 € gehen zurück, 13,54 € bleiben dir. Frist: 5. Januar.",
    });
    expect(questionOf(c, "withdraw_now", DE).sum[1].label).toBe("Tage in beiden Tarifen");
  });

  it("of a change to a bigger plan, and of one to a smaller", () => {
    const c = kase({
      needs: "change_withdrawn",
      via: "account",
      plan: "studio",
      actions: ["undo_change", "dismiss"],
      proposal: { paid: 4677, price: 6999, back: 3097, kept: 1580, days: 7, month_days: 31, plan: "pro", credit_days: 24, currency: "EUR" },
    });
    expect(see(c)).toEqual({
      title: "Wechsel zu Studio widerrufen",
      text: "Das darf die Person. Mit einem Tipp gilt wieder Pro. 30,97 € gehen zurück, 15,80 € bleiben dir für 7 Tage. Frist: 5. Januar.",
      buttons: ["Zurück zu Pro", "Schon erledigt"],
      does: ["undo_change?", "dismiss"],
    });
    const down = { ...c, plan: "starter" as const, proposal: { paid: 0, price: 2999, back: 0, kept: 0, days: 0, month_days: null, plan: "pro" as const, credit_days: 0 } };
    expect(see(down).text).toBe("Das darf die Person. Mit einem Tipp gilt wieder Pro, im laufenden Monat ohne Aufpreis. Frist: 5. Januar.");
    expect(see({ ...c, proposal: null })).toMatchObject({ text: expect.stringContaining("den kann CleoCuts nicht zurückdrehen"), buttons: ["Schon erledigt"] });
  });

  it("that fits several contracts: each with its own amount, the button follows the choice", () => {
    const order = (order_id: string, label: string, back: number) => ({
      order_id, label, user_id: "user_1", buyer: null, proposal: { ...SEVEN_DAYS, back, kept: 2999 - back },
    });
    const c = kase({ needs: "several", user_id: null, orders: [order("o_1", "CleoCuts Pro, bestellt am 15. Dezember 2026", 2322), order("o_2", "CleoCuts Starter, bestellt am 22. Dezember 2026", 1199)] });
    expect(viewOf(c, DE).choices.map((x) => [x.id, flat(x.amount)])).toEqual([["o_1", "23,22 € gehen zurück"], ["o_2", "11,99 € gehen zurück"]]);
    expect(see(c, DE, "o_2")).toMatchObject({
      title: "Passt zu mehreren Verträgen",
      text: "Zu dieser E-Mail gehören 2 Verträge, keiner verlängert sich mehr. Welcher ist gemeint? Frist: 5. Januar.",
      buttons: ["11,99 € zurückgeben", "Nichts zurückgeben"],
    });
    const asked = questionOf(c, "withdraw_now", DE, "o_2");
    expect([flat(asked.title), flat(asked.facts.at(-1)!), flat(asked.sum[1].label)]).toEqual(["11,99 € zurückgeben?", "CleoCuts Starter, bestellt am 22. Dezember 2026", "7 Tage genutzt"]);
    // One of them is settled since: no choice, and it is about the other.
    const buyer = { name: "Lena B. Beispiel", email: "lena@example.com" };
    const left = { ...c, orders: [{ ...c.orders[1], buyer }] };
    expect(viewOf(left, DE).choices).toEqual([]);
    expect(see(left)).toMatchObject({ title: "Widerruf ohne Anmeldung", text: expect.stringContaining("Im Vertrag steht Lena B. Beispiel."), buttons: ["11,99 € zurückgeben", "Nichts zurückgeben"] });
    expect(orderOf(left)!.order_id).toBe("o_2");
  });
});

describe("a cancellation", () => {
  it("without signing in while the new month isn't paid", () => {
    expect(see(cancelled({ proposal: unpaid() }))).toEqual({
      title: "Kündigung ohne Anmeldung",
      text: "Der neue Monat ist noch nicht bezahlt. Im Vertrag steht Lena Beispiel. Passt das, beende ihn sofort, dann muss niemand mehr zahlen.",
      buttons: ["Sofort beenden", "Erst am 15. Januar"],
      does: ["end_now?", "dismiss"],
    });
    // Charged since: all of it goes back.
    const paid = cancelled({ proposal: unpaid(2999) });
    expect(see(paid).text).toContain("29,99 € gehen ganz zurück.");
    expect(flat(questionOf(paid, "end_now", DE).yes(null))).toBe("Beenden und 29,99 € zurückgeben");
    expect(questionOf(cancelled({ proposal: unpaid() }), "end_now", DE)).toMatchObject({ title: "Vertrag heute beenden?", field: null, sum: [] });
    expect(questionOf(cancelled({ proposal: unpaid() }), "end_now", DE).yes(null)).toBe("Heute beenden");
  });

  it("withdrawn in the same moment: ending it comes first", () => {
    const orders = [{ order_id: "o_1", label: "", user_id: "user_1", buyer: null, proposal: SEVEN_DAYS }];
    const c = kase({ actions: ["withdraw_now", "end_now", "dismiss"], proposal: unpaid(), orders });
    expect(see(c)).toMatchObject({ does: ["end_now?", "withdraw_now?", "dismiss?"], buttons: ["Sofort beenden", "23,22 € zurückgeben", "Nichts zurückgeben"] });
    expect(flat(questionOf(c, "withdraw_now", DE).title)).toBe("23,22 € zurückgeben?");
    expect(see({ ...c, orders: [{ ...orders[0], proposal: { ...SEVEN_DAYS, back: 0 } }] }).does).toEqual(["end_now?", "dismiss?"]);
  });

  it("of several contracts: nothing to do, unless a month isn't paid", () => {
    const c = cancelled({ needs: "several", actions: ["dismiss"] });
    expect(see(c)).toMatchObject({ text: expect.stringContaining("Alle enden von selbst"), buttons: ["Gesehen"] });
    expect(viewOf(c, DE).tone).toBe("plain");
    const open = { ...c, actions: ["end_now", "dismiss"] as Case["actions"], proposal: unpaid() };
    expect(see(open)).toMatchObject({ text: expect.stringContaining("Alles andere endet von selbst."), does: ["end_now?", "dismiss"] });
  });

  it("for good cause: the reason as it was typed, and the days that are left", () => {
    const reason = 'Der Export <b>bricht</b> bei mir jedes Mal ab.';
    const c = cancelled({ needs: "extraordinary", via: "account", effect: "ends_latest", declared: { type: "extraordinary", reason, end: "soon" }, proposal: DAYS_LEFT });
    expect(viewOf(c, DE).quote).toBe(reason);
    expect(see(c)).toMatchObject({
      text: "Der Vertrag endet am 15. Januar, 10:12 Uhr. Hat die Person recht, beende ihn heute und gib die restlichen Tage zurück.",
      buttons: ["Heute beenden", "Erst am 15. Januar"],
    });
    const asked = questionOf(c, "end_now", DE);
    expect(asked).toMatchObject({ title: "Vertrag heute beenden?", text: expect.stringContaining("die Person bekommt eine E-Mail"), field: { kind: "amount", start: "22,25", hint: "Vorschlag: 23 Tage, die noch übrig sind." } });
    expect([2225, 1000, 0, null].map((n) => flat(asked.yes(n)))).toEqual(["Beenden und 22,25 € zurückgeben", "Beenden und 10,00 € zurückgeben", "Heute beenden", "Beenden und … zurückgeben"]);
    expect(questionOf(c, "end_now", EN).field).toMatchObject({ start: "22.25" });
    expect(see({ ...c, proposal: unpaid() }).text).toContain("dann muss für den neuen Monat niemand zahlen");
    expect(see({ ...c, ends_at: "2026-12-20T09:00:00Z", proposal: null })).toMatchObject({ text: expect.stringContaining("Der Vertrag ist schon zu Ende."), buttons: ["Schon erledigt"] });
  });
});

describe("a declaration that may be about somebody's contract", () => {
  const MIA = { name: "Mia Muster", email: "q7x2@relay.example.com" };
  const of = (order_id: string, buyer = MIA) => ({ order_id, label: "CleoCuts Pro, bestellt am 13. Dezember 2026", user_id: "user_2", buyer, proposal: null });
  const strange = { needs: "similar", effect: "none", name: "Mia Muster", email: "mia@example.com", buyer: null, contract: null, plan: null, ends_at: null, user_id: null, order_id: null } as const;
  const c = cancelled({ ...strange, actions: ["assign", "dismiss"], orders: [of("o_1")] });

  it("says whose, and takes it for that one only after a question", () => {
    expect(see(c)).toEqual({
      title: "Kündigung von einer anderen E-Mail",
      text: "Vielleicht ist der Vertrag von Mia Muster, q7x2@relay.example.com gemeint. Bist du sicher, ordne es zu. Sonst warte: Wir haben schon nach der E-Mail vom Kauf gefragt.",
      buttons: ["Zuordnen", "Schon erledigt"],
      does: ["assign?", "dismiss"],
    });
    const asked = questionOf(c, "assign", DE);
    expect(asked).toMatchObject({ title: "Diesem Vertrag zuordnen?", sum: [], field: null, text: expect.stringContaining("Die Kündigung gilt dann für diesen Vertrag") });
    expect(asked.facts.map(flat)).toEqual(["Mia Muster, q7x2@relay.example.com", "CleoCuts Pro, bestellt am 13. Dezember 2026"]);
    expect(asked.yes(null)).toBe("Zuordnen");
    // It waits for the owner: it isn't put with what fits nobody.
    expect(isStranger(c)).toBe(false);
  });

  it("a withdrawal: no money goes back by it", () => {
    const w = kase({ ...strange, proposal: null, actions: ["assign", "dismiss"], orders: [of("o_1")] });
    expect(see(w)).toMatchObject({ title: "Widerruf von einer anderen E-Mail", does: ["assign?", "dismiss"] });
    expect(questionOf(w, "assign", DE).text).toContain("Geld geht erst zurück, wenn du es danach antippst.");
  });

  it("of several each says who bought it, and the picked one is meant", () => {
    const two = { ...c, orders: [of("o_1"), of("o_2", { name: "Mia Muster", email: "mia@example.net" })] };
    const view = viewOf(two, DE, "o_2");
    expect(view.choices.map((o) => [o.id, flat(o.label), flat(o.amount)])).toEqual([
      ["o_1", "Mia Muster, q7x2@relay.example.com", "CleoCuts Pro, bestellt am 13. Dezember 2026"],
      ["o_2", "Mia Muster, mia@example.net", "CleoCuts Pro, bestellt am 13. Dezember 2026"],
    ]);
    expect(read(view)).toContain("Vielleicht ist einer dieser Verträge gemeint.");
    expect(orderOf(two, "o_2")?.order_id).toBe("o_2");
    expect(questionOf(two, "assign", DE, "o_2").facts[0]).toBe("Mia Muster, mia@example.net");
  });

  it("nothing is left to do once that contract ends anyway", () => {
    expect(see({ ...c, actions: ["dismiss"], orders: [] })).toMatchObject({ text: expect.stringContaining("Du musst nichts tun."), buttons: ["Gesehen"], does: ["dismiss"] });
  });

  it("afterwards it is one line, and what came of it another", () => {
    const done = { ...c, actions: [], orders: [], handled_at: "2026-12-23T08:00:00Z", handled_by: "user_owner" };
    expect(recentOf({ ...done, why: "assigned" }, DE).title).toBe("Kündigung: einem Vertrag zugeordnet");
    expect(recentOf(done, DE).title).toBe("Kündigung: passt zu niemandem");
  });
});

describe("what the server noticed itself", () => {
  it("a contract that came back: the plan runs, and sending again goes to the address of now", () => {
    const c = own({ needs: "mail_failed", why: "bounced", actions: ["retry", "dismiss"] });
    expect(see(c)).toEqual({
      title: "Eine E-Mail kam zurück",
      text: "Den Vertrag hat die Person nicht bekommen, ihr Tarif läuft trotzdem. Noch einmal senden geht an die Adresse, die ihr Konto jetzt hat. Kommt er wieder zurück, erreich sie anders.",
      buttons: ["Noch einmal senden", "Schon erledigt"],
      does: ["retry", "dismiss"],
    });
    expect(doneOf(c, { does: "retry" }, { ...c, handled_at: "x" }, 0, DE).text).toContain("nach ein paar Minuten wieder hier");
    expect(see({ ...c, why: "422:validation_error" })).toMatchObject({ title: "Eine E-Mail ging nicht raus", text: expect.stringContaining("Vielleicht stimmt die Adresse nicht.") });
  });

  it("a contract somebody marked as spam did arrive; what comes next won't", () => {
    const c = own({ needs: "mail_failed", why: "complained", actions: ["retry", "dismiss"] });
    expect(see(c)).toEqual({
      title: "Eine E-Mail wurde als Spam gemeldet",
      text: "Den Vertrag hat die Person bekommen, ihr Tarif läuft. Aber weitere E-Mails von uns kommen bei ihr nicht mehr an. Noch einmal senden hebt das auf. Frag sie vorher kurz.",
      buttons: ["Noch einmal senden", "Schon erledigt"],
      does: ["retry", "dismiss"],
    });
  });

  it("money that went back past us", () => {
    const c = own({ needs: "foreign_refund", amount: 1000, proposal: DAYS_LEFT, actions: ["end_now", "dismiss"] });
    expect(see(c)).toMatchObject({ title: "Link hat 10,00 € zurückgegeben", buttons: ["Weiterlaufen lassen", "Vertrag beenden"], does: ["dismiss", "end_now?"] });
    expect(questionOf(c, "end_now", DE).text).toContain("Von hier geht keine E-Mail raus");
    // The contract is over meanwhile.
    expect(see({ ...c, actions: ["dismiss"], proposal: null })).toMatchObject({ text: expect.stringContaining("schon zu Ende"), buttons: ["Gesehen"] });
    expect(see({ ...c, needs: "dispute_lost", amount: 2999 }).title).toBe("Die Bank hat 29,99 € zurückgeholt");
  });

  it("a customer whose sign-in is gone: the plan ends, with the days that are left", () => {
    const c = own({ needs: "sign_in_gone", proposal: DAYS_LEFT, actions: ["end_now", "dismiss"] });
    expect(see(c)).toMatchObject({ title: "Ein Kunde kann sich nicht mehr anmelden", buttons: ["Vertrag beenden", "E-Mail schreiben", "Schon erledigt"], does: ["end_now?", "write", "dismiss"] });
    expect(viewOf(c, DE).recommended).toBe(true);
    // Only seen: then it is said that it goes on.
    expect(doneOf(c, { does: "dismiss" }, c, 0, DE).text).toBe("Der Vertrag läuft weiter.");
    expect(see({ ...c, actions: ["dismiss"], proposal: null })).toMatchObject({ text: expect.stringContaining("schon zu Ende"), buttons: ["Gesehen"] });
  });

  it("a customer whose sign-in is back: nothing ended, and the owner reads why", () => {
    const refused = (status: number, code: string, params = {}) => new Refusal(new ApiError(status, code, { detail: code, code, params }));
    expect(refusalOf(refused(409, "sign_in_back"), DE)).toEqual({ gone: "Das Konto ist bei Clerk wieder da, der Kunde kann sich anmelden. Der Vertrag läuft weiter, du musst nichts tun." });
    expect(refusalOf(refused(409, "sign_in_back"), EN)).toEqual({ gone: "The account is back at Clerk, so the customer can sign in. The contract goes on; you don't have to do anything." });
    // Clerk doesn't say: the case stays, to be tried again.
    expect(refusalOf(refused(502, "clerk_unavailable"), DE)).toEqual({ failed: "Clerk antwortet gerade nicht. Es ist nichts passiert, versuch es später noch einmal." });
    expect(refusalOf(refused(502, "clerk_unavailable"), EN)).toEqual({ failed: "Clerk isn't answering right now. Nothing has happened; try again later." });
    // As before: Stripe, somebody who was faster, a sum, and what only the list can say.
    expect(refusalOf(refused(502, "bad_gateway"), DE)).toEqual({ failed: SAY.de("c.fail.stripe") });
    expect(refusalOf(refused(409, "conflict"), DE)).toEqual({ gone: "Dieser Fall ist schon erledigt." });
    expect(refusalOf(refused(400, "invalid_payload", { field: "amount", min: 0 }), DE)).toEqual({ wrong: SAY.de("c.ask.end.wrong") });
    expect(refusalOf(refused(400, "invalid_payload", { field: "action" }), DE)).toEqual({ gone: SAY.de("c.fail.changed") });
    expect(refusalOf(refused(500, "server_error"), DE)).toBeNull();
    expect(refusalOf(new Error("x"), DE)).toBeNull();
  });

  it("a refund that failed or waits, with its amount", () => {
    const refund = { state: "failed" as const, amount: 1006, currency: "EUR", failure: "insufficient_funds" };
    const c = own({ needs: "refund_failed", amount: 1006, refund, why: "insufficient_funds", actions: ["retry", "dismiss"] });
    expect(see(c)).toMatchObject({ text: "10,06 € sind nicht angekommen. Oft fehlt Guthaben bei Stripe. Schau dort nach, dann versuch es noch einmal.", does: ["retry", "dismiss"] });
    expect(see({ ...c, why: "waiting" }).text).toContain("10,06 € hängen seit zwei Stunden fest.");
  });

  const waits = (over: Partial<Case>) =>
    own({ needs: "not_unlocked", start_by: "2026-12-29T09:12:00Z", actions: ["retry", "end_now", "dismiss"], ...over });

  it("paid without a plan: all of it goes back, asked first, and by itself in the end", () => {
    const c = waits({ proposal: { back: 2999, kept: 0, paid: 2999, days: 0 } });
    expect(see(c)).toMatchObject({ buttons: ["Noch einmal versuchen", "29,99 € zurückgeben", "Schon erledigt"], does: ["retry", "end_now?", "dismiss"] });
    expect(see(c).text).toContain("Klappt es bis 29. Dezember nicht, geht das Geld von selbst zurück.");
    const asked = questionOf(c, "end_now", DE);
    expect(asked).toMatchObject({ field: null, sum: [], text: expect.stringContaining("Der Vertrag endet sofort.") });
    expect([flat(asked.title), flat(asked.yes(null))]).toEqual(["29,99 € zurückgeben?", "29,99 € zurückgeben"]);
    // The server writes to the person.
    expect(asked.text).toContain("die Person bekommt eine E-Mail");
    expect(doneOf(c, { does: "end_now", asks: true }, c, 2999, DE)).toMatchObject({ text: "Der Vertrag ist beendet. Die E-Mail an lena@example.com ist unterwegs.", write: false });
  });

  it("a paid change that doesn't start: only the change goes, the plan stays", () => {
    const c = waits({ plan: "studio", proposal: { back: 4967, kept: 0, paid: 4967, days: 0, plan: "pro" } });
    const asked = questionOf(c, "end_now", DE);
    expect(asked.text).toContain("Nur der Wechsel fällt weg, Pro läuft weiter.");
    expect(asked.text).not.toContain("Vertrag endet");
    expect(doneOf(c, { does: "end_now", asks: true }, c, 4967, DE)).toMatchObject({ text: "Die E-Mail an lena@example.com ist unterwegs.", write: false });
  });

  it("an invoice of an ended contract that Stripe keeps open", () => {
    const c = own({ needs: "invoice_open", actions: ["retry", "dismiss"], ended_at: "2026-12-20T09:00:00Z" });
    expect(see(c)).toMatchObject({ title: "Eine alte Rechnung lässt sich noch bezahlen", buttons: ["Noch einmal versuchen", "Schon erledigt"], does: ["retry", "dismiss"] });
    expect(see(c).text).toContain("Storniere sie dort.");
    expect(doneOf(c, { does: "retry" }, c, 0, DE)).toEqual({ title: "Erledigt", text: null, write: false });
  });

  it("an account the cost brake stopped: an e-mail and minutes, as far as we can", () => {
    const c = own({ needs: "guard_stopped", why: "day" });
    expect(see(c)).toMatchObject({ buttons: ["E-Mail schreiben", "Minuten geben", "Schon erledigt"], text: expect.stringContaining("Kostenbremse") });
    expect(see({ ...c, why: "breaker" }).text).toContain("Notbremse für alle");
    expect(see({ ...c, email: null, user_id: null }).does).toEqual(["dismiss"]);
  });

  it("a price that doesn't fit, by its problem; the plan is in the title only", () => {
    const c = own({ needs: "price_wrong", plan: "studio", why: "price_tax", name: null, email: null, buyer: null });
    expect(see(c)).toMatchObject({ title: "Studio wird gerade nicht verkauft", text: "Der Preis bei Stripe steht nicht auf „Steuer inklusive“. Leg dort einen neuen Preis an." });
    expect(viewOf(c, DE).facts).toHaveLength(1);
    expect(see({ ...c, why: "price_new" }).text).toContain("passt nicht mehr");
  });

  it("a plan changed at Link: whether it holds depends on the payment", () => {
    const c = own({ needs: "outside_change", plan: "studio" });
    expect(see(c).text).toBe("Jetzt gilt Studio. Der Vertrag ist per E-Mail raus, du musst nichts tun.");
    expect(see({ ...c, why: "not_paid" }).text).toContain("Bezahlt ist der Wechsel noch nicht");
    expect(see({ ...c, why: "price_unknown" }).text).toContain("Den neuen Preis kennt CleoCuts nicht");
  });

  it("says that a receipt was held back, once", () => {
    expect(see(kase({ receipt_held: true })).text).toContain("Die Bestätigung ging nicht raus");
    expect(see(own({ needs: "mail_held", receipt_held: true })).text).not.toContain("Die Bestätigung ging nicht raus");
  });
});

describe("the question before money moves", () => {
  it("counts it out: paid, kept, what goes back", () => {
    const asked = questionOf(kase(), "withdraw_now", DE);
    expect(flat(asked.title)).toBe("23,22 € zurückgeben?");
    expect(asked.facts).toEqual(["Lena Beispiel", "lena@example.com", "Pro"]);
    expect(asked.sum.map((r) => [flat(r.label), flat(r.amount)])).toEqual([["Bezahlt", "29,99 €"], ["7 Tage Pro", "− 6,77 €"], ["Geht zurück", "23,22 €"]]);
    expect(flat(asked.yes(null))).toBe("23,22 € zurückgeben");
    expect(asked.text).toContain("Der Vertrag endet sofort.");
    expect(questionOf(kase({ ended_at: "2026-12-20T09:00:00Z" }), "withdraw_now", DE).text).not.toContain("endet sofort");
    // Nothing is kept: nothing to count. Two payments: whose days is open.
    expect(questionOf(kase({ proposal: { ...SEVEN_DAYS, back: 2999, kept: 0 } }), "withdraw_now", DE).sum).toEqual([]);
    expect(flat(questionOf(kase({ proposal: { ...SEVEN_DAYS, price: 6999 } }), "withdraw_now", DE).sum[1].label)).toBe("7 Tage genutzt");
  });

  it("back to the old plan, first for the days that are paid", () => {
    const quote = { paid: 4677, price: 6999, back: 3097, kept: 1580, days: 7, month_days: 31, plan: "pro" as const, credit_days: 24 };
    const c = kase({ needs: "change_withdrawn", plan: "studio", actions: ["undo_change", "dismiss"], proposal: quote });
    const asked = questionOf(c, "undo_change", DE);
    expect(asked).toMatchObject({ title: "Zurück zu Pro?", text: expect.stringContaining("zuerst für 24 Tage, die schon bezahlt sind") });
    expect(asked.sum.map((r) => [flat(r.label), flat(r.amount)])).toEqual([["Bezahlt für den Wechsel", "46,77 €"], ["7 Tage Studio", "− 15,80 €"], ["Geht zurück", "30,97 €"]]);
    // All of it goes back: the amount stands there still.
    const all = questionOf({ ...c, proposal: { ...quote, back: 4967, kept: 0, days: 0 } }, "undo_change", DE);
    expect(all.sum.map((r) => [flat(r.label), flat(r.amount)])).toEqual([["Geht zurück", "49,67 €"]]);
    const free = questionOf({ ...c, proposal: { ...quote, back: 0, kept: 0, days: 0 } }, "undo_change", DE);
    expect(free.sum).toEqual([]);
    const of = (credit_days: number) => questionOf({ ...c, proposal: { ...quote, credit_days } }, "undo_change", DE).text;
    expect([of(1), of(0)]).toEqual([expect.stringContaining("für 1 Tag, der schon bezahlt ist"), expect.stringContaining("Dann gilt sofort wieder Pro.")]);
  });

  it("asks before nothing goes back, and says when the contract ends", () => {
    const asked = questionOf(kase(), "dismiss", DE);
    expect(asked).toMatchObject({ title: "Nichts zurückgeben?", field: { kind: "note" }, sum: [] });
    expect(flat(asked.text)).toBe("Der Vertrag endet trotzdem am 15. Januar, 10:12 Uhr. Schreib der Person danach kurz, warum.");
    expect(questionOf(kase({ ended_at: "2026-12-20T09:00:00Z" }), "dismiss", DE).text).toContain("ist schon zu Ende");
  });
});

describe("an amount somebody types", () => {
  it("is read with a comma or a dot", () => {
    expect(["22,25", "22.25", " 22,2 €", "22", "22,", "0", "0,00", "69.99\u00a0€"].map(parseCents)).toEqual([2225, 2225, 2220, 2200, 2200, 0, 0, 6999]);
  });

  it("is none when it isn't one", () => {
    expect(["", " ", "€", "zwanzig", "-5", "1.000,00", "22,255", "2 2,2,2", "1e3", "123456"].map(parseCents)).toEqual(Array(10).fill(null));
  });
});

describe("afterwards", () => {
  const after = kase({ actions: [], handled_at: "2026-12-23T08:13:00Z" });
  it("says what goes back, and who hears of it", () => {
    const done = doneOf(kase(), { does: "withdraw_now", asks: true }, after, 2322, DE);
    expect({ ...done, title: flat(done.title) }).toEqual({ title: "23,22 € gehen zurück", text: "Der Vertrag ist beendet. Die E-Mail an lena@example.com ist unterwegs.", write: false });
    expect(doneOf(cancelled(), { does: "end_now", asks: true }, after, 0, DE)).toEqual({ title: "Der Vertrag ist beendet", text: "Die E-Mail an lena@example.com ist unterwegs.", write: false });
  });

  it("reminds the owner to write where nobody else does", () => {
    const c = own({ needs: "foreign_refund", proposal: DAYS_LEFT, actions: ["end_now", "dismiss"] });
    expect(doneOf(c, { does: "end_now", asks: true }, c, 2225, DE)).toMatchObject({ text: "Der Vertrag ist beendet. Schreib der Person jetzt kurz.", write: true });
    expect(doneOf(c, { does: "end_now", asks: true }, c, 0, DE)).toEqual({ title: "Der Vertrag ist beendet", text: "Schreib der Person jetzt kurz.", write: true });
    expect(doneOf(kase(), { does: "dismiss", asks: true }, after, 0, DE)).toEqual({ title: "Erledigt, nichts geht zurück", text: "Schreib der Person jetzt kurz.", write: true });
  });

  it("says how the contract stands when nothing was done", () => {
    const quiet = (c: Case) => doneOf(c, { does: "dismiss" }, { ...c, actions: [] }, 0, DE);
    expect(quiet(own({ needs: "foreign_refund", actions: ["end_now", "dismiss"] }))).toEqual({ title: "Erledigt", text: "Der Vertrag läuft weiter.", write: false });
    expect(flat(quiet(cancelled()).text!)).toBe("Der Vertrag endet am 15. Januar, 10:12 Uhr.");
    expect(quiet(own({ needs: "portal_open" })).text).toBeNull();
  });

  it("names the plan that applies again", () => {
    const c = kase({ needs: "change_withdrawn", plan: "studio", proposal: { ...SEVEN_DAYS, plan: "pro" } });
    const done = doneOf(c, { does: "undo_change", asks: true }, after, 3097, DE);
    expect([done.title, flat(done.text!)]).toEqual(["Es gilt wieder Pro", "30,97 € gehen zurück. Die E-Mail an lena@example.com ist unterwegs."]);
    expect(doneOf(c, { does: "undo_change", asks: true }, after, 0, DE).text).toBe("Die E-Mail an lena@example.com ist unterwegs.");
  });
});

describe("what was", () => {
  const line = (over: Partial<Case>) => {
    const got = recentOf(kase({ needs: null, actions: [], proposal: null, ...over }), DE);
    return flat([got.title, ...got.facts].join(" | "));
  };
  const refund = (state: NonNullable<Case["refund"]>["state"]) => ({ state, amount: 2322, currency: "EUR", failure: null });
  it("is one line: what it was, what came of it, who, when, by whom", () => {
    expect(line({ effect: "refund", refund: refund("done") })).toBe("Widerruf: 23,22 € zurück | Lena Beispiel | 22. Dez. | von selbst");
    expect(line({ needs: "signed_out", refund: refund("pending"), handled_by: "user_owner" })).toBe("Widerruf: 23,22 € zurück | Lena Beispiel | 22. Dez. | von dir");
    expect(line({ refund: refund("failed") })).toContain("Widerruf: 23,22 € nicht angekommen");
    expect(line({ kind: "cancel", effect: "ends", handled_by: "system" })).toBe("Kündigung: endet am 15. Januar | Lena Beispiel | 22. Dez. | von selbst");
    expect(line({ kind: "cancel", effect: "ends", ended_at: "2026-12-22T09:00:00Z" })).toContain("Kündigung: beendet am 22. Dezember");
    expect(line({ kind: "cancel", effect: "order_over", ends_at: null })).toContain("Kündigung: war noch nicht bezahlt");
    expect(line({ effect: "change_undone", refund: refund("done") })).toContain("Widerruf: Wechsel zurückgenommen, 23,22 € zurück");
    expect(line({ needs: "no_contract", effect: "none", ends_at: null, name: null })).toContain("Widerruf: passt zu niemandem | lena@example.com");
    expect(line({ kind: "case", needs: "portal_open", name: null, email: null, handled_by: "user_owner" })).toBe("Eine Einstellung bei Stripe fehlt: erledigt | 22. Dez. | von dir");
  });

  it("keeps the owner's note", () => {
    expect(recentOf(kase({ note: "Kulanz" }), DE).note).toBe("Kulanz");
  });
});

describe("an account somebody looked for", () => {
  it("says whose contract it has, where its address doesn't", () => {
    const said = (email: string | null, buyer: { name: string | null; email: string | null } | null | undefined) => boughtAs({ email, buyer }, SAY.de);
    const relay = "q7x2@relay.example.com";
    expect(said(relay, { name: "Lena Beispiel", email: "lena@example.com" })).toBe("im Vertrag: Lena Beispiel, lena@example.com");
    expect(said(relay, { name: "Lena Beispiel", email: relay.toUpperCase() })).toBe("im Vertrag: Lena Beispiel");
    // Ordered and not paid: the name comes with the payment.
    expect(said(relay, { name: null, email: "lena@example.com" })).toBe("bestellt mit lena@example.com");
    expect(said(relay, { name: null, email: relay })).toBeNull();
    // No order, or a list nobody searched.
    expect(said(relay, null)).toBeNull();
    expect(said(relay, undefined)).toBeNull();
  });
});

describe("the list", () => {
  it("knows a contract that is over, and who fits nobody", () => {
    expect([isOver(kase(), NOW), isOver(kase({ ended_at: "2026-12-23T08:12:00Z" }), NOW), isOver(kase({ ends_at: null }), NOW)]).toEqual([false, true, false]);
    const form = kase({ needs: "no_contract", proposal: null });
    expect([isStranger(form), isStranger({ ...form, via: "account" }), isStranger({ ...form, via: "owner" }), isStranger(kase())]).toEqual([true, false, false, false]);
    expect(see({ ...form, via: "owner" })).toMatchObject({ title: "Kein Vertrag zu dieser E-Mail", buttons: ["Schon erledigt"] });
  });
});
