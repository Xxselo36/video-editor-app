import { beforeAll, describe, expect, it } from "vitest";
import { loadLang, translate, type Lang, type TFn } from "@/i18n";
import { elsewhere, liveIn } from "@/lib/__tests__/zone";
import type { Me } from "@/lib/account";
import type { Contract, Order } from "@/lib/selling/types";
import { planView } from "./planView";

liveIn("Europe/Berlin");
beforeAll(async () => {
  for (const lang of ["de", "ja"] as const) expect(await loadLang(lang)).toBe(true);
});

const AT = "2026-12-15T09:12:00Z";
const NEXT = "2027-01-15T09:12:00Z";
const contract = (over: Partial<Contract> = {}): Contract => ({
  order_id: "o_pro",
  plan_order_id: "o_pro",
  plan: "pro",
  plan_name: "Pro",
  amount: 2999,
  currency: "EUR",
  status: "active",
  ordered_at: AT,
  active_at: AT,
  next_payment_at: NEXT,
  ends_at: null,
  name: "Lena Beispiel",
  email: "lena@example.com",
  change: null,
  changed: false,
  withdrawal: null,
  withdraw: [],
  documents: [],
  ...over,
});
const order = (over: Partial<Order> = {}) =>
  ({ id: "o_1", kind: "new", state: "open", plan: "pro", plan_name: "Pro", ...over }) as Order;
const me = (over: Partial<Me> = {}): Me => ({
  auth_enabled: true,
  billing: { enabled: true, enforce: true },
  plan: "pro",
  subscription: { status: "active", plan: "pro" },
  minutes: { limit: 240, used: 64, remaining: 176, limit_seconds: 14400, used_seconds: 3840, remaining_seconds: 10560 },
  new_minutes: { at: NEXT, minutes: 240 },
  order: null,
  contract: contract(),
  documents: [],
  ...over,
});
const view = (m: Me, lang: Lang = "de") => {
  const t: TFn = (key, vars) => translate(lang, key, vars);
  const v = planView(m, t, lang, null);
  const plain = (s: string | null) => s && s.replace(/\u00a0/g, " ");
  return v && { ...v, status: v.status.map((l) => ({ ...l, text: plain(l.text) })), minutes: plain(v.minutes) };
};

describe("the plan card", () => {
  it("a plan that runs: price, next payment, new minutes, both ways on", () => {
    expect(view(me())).toEqual({
      name: "Pro",
      status: [{ text: "29,99 € im Monat · nächste Zahlung am 15. Januar" }],
      undo: null,
      minutes: "Neue Minuten am 15. Januar",
      change: true,
      manage: "quiet",
      hint: "Rechnungen und Zahlungsart: unter „Abo verwalten“.",
    });
    expect(view(me(), "en")).toMatchObject({
      status: [{ text: "€29.99 per month · next payment on 15 January" }],
      minutes: "New minutes on 15 January",
    });
    expect(view(me(), "ja")?.status).toEqual([{ text: "月額€29.99 · 次回のお支払いは1月15日" }]);
  });

  it("cancelled: when it ends, to the minute; the minutes hold as long; no other plan", () => {
    const m = me({ contract: contract({ status: "ending", ends_at: NEXT, next_payment_at: null }), new_minutes: null });
    expect(view(m)).toMatchObject({
      status: [{ text: "Endet am 15. Januar, 10:12 Uhr", warn: true }],
      minutes: "Deine Minuten gelten, bis dein Tarif endet.",
      change: false,
      manage: "quiet",
      hint: "Kündigung zurücknehmen, Rechnungen, Zahlungsart: unter „Abo verwalten“.",
    });
  });

  it("cancelled, read elsewhere: whose time it is", () => {
    // Ordered five minutes after midnight, it is over at that minute: in Los
    // Angeles on the afternoon before the day it names.
    const m = me({ contract: contract({ status: "ending", ends_at: "2027-01-31T23:05:00Z", next_payment_at: null }), new_minutes: null });
    const end = (lang: Lang) => view(m, lang)?.status[0].text;
    expect(end("de")).toBe("Endet am 1. Februar, 00:05 Uhr");
    const there = elsewhere("America/Los_Angeles", () => (["de", "en", "ja"] as const).map(end));
    expect(there).toEqual([
      "Endet am 1. Februar, 00:05 Uhr (deutsche Zeit)",
      "Ends on 1 February, 00:05 (German time)",
      "2月1日 00:05（ドイツ時間）に終了",
    ]);
  });

  it("cancelled for a later month: until then it is still charged, and minutes still come", () => {
    const m = me({ contract: contract({ status: "ending", ends_at: "2027-03-15T09:12:00Z" }) });
    expect(view(m)).toMatchObject({
      status: [
        { text: "Endet am 15. März, 10:12 Uhr", warn: true },
        { text: "29,99 € im Monat · nächste Zahlung am 15. Januar" },
      ],
      minutes: "Neue Minuten am 15. Januar",
      change: false,
    });
  });

  it("the month isn't paid: no day for minutes that don't come, and the way to pay is the main button", () => {
    const m = me({ contract: contract({ status: "unpaid", next_payment_at: null }), new_minutes: null });
    expect(view(m)).toMatchObject({
      status: [{ text: expect.stringContaining("Zahlung überfällig"), warn: true }],
      minutes: null,
      change: false,
      manage: "main",
    });
    // A change of plan is still to be paid, too: that is its card's button.
    const order = { id: "o_studio", kind: "upgrade", state: "open" } as Order;
    expect(view({ ...m, order })).toMatchObject({ manage: "quiet" });
  });

  it("a smaller plan is booked: what comes, how many minutes, and the way back", () => {
    const change = { order_id: "o_starter", plan: "starter", plan_name: "Starter", amount: 1199, starts_at: NEXT, minutes: 90 } as const;
    const m = me({ contract: contract({ change }), new_minutes: { at: NEXT, minutes: 90 } });
    expect(view(m)).toMatchObject({
      name: "Pro",
      status: [{ text: "Ab 15. Januar: Starter, 11,99 € im Monat" }],
      undo: "o_starter",
      minutes: "Neue Minuten am 15. Januar: 90",
      change: true,
    });
  });

  it("a smaller plan is booked and the contract cancelled: what never starts isn't announced", () => {
    const change = { order_id: "o_starter", plan: "starter", plan_name: "Starter", amount: 1199, starts_at: null, minutes: 90 } as const;
    const ending = { status: "ending", ends_at: NEXT, next_payment_at: null } as const;
    expect(view(me({ contract: contract({ ...ending, change }), new_minutes: null }))).toMatchObject({
      status: [{ text: "Endet am 15. Januar, 10:12 Uhr", warn: true }],
      undo: null,
    });
    // It ends a month later: until then the smaller one does start.
    const m = me({ contract: contract({ ...ending, ends_at: "2027-02-15T09:12:00Z", change: { ...change, starts_at: NEXT } }) });
    expect(view(m)).toMatchObject({
      status: [{ text: "Endet am 15. Februar, 10:12 Uhr", warn: true }, { text: "Ab 15. Januar: Starter, 11,99 € im Monat" }],
      undo: "o_starter",
    });
  });

  it("a withdrawal is being checked: the end is said, but no cancellation there is to take back", () => {
    const ending = { status: "ending", ends_at: NEXT, next_payment_at: null } as const;
    const withdrawal = { order_id: "o_pro", received_at: AT, ends: true };
    const hint = (m: Me) => view(m)?.hint;
    const m = me({ contract: contract({ ...ending, withdrawal }), new_minutes: null });
    expect(view(m)?.status).toEqual([{ text: "Endet am 15. Januar, 10:12 Uhr", warn: true }]);
    expect(hint(m)).toBe("Rechnungen und Zahlungsart: unter „Abo verwalten“.");
    const cancelled = me({ contract: contract({ ...ending, withdrawal: { ...withdrawal, ends: false } }) });
    expect(hint(cancelled)).toMatch(/^Kündigung zurücknehmen/);
  });

  it("days are German ones, wherever the reader is", () => {
    // 23:30 on the 14th in London is the 15th in Berlin.
    const late = "2027-01-14T23:30:00Z";
    expect(view(me({ contract: contract({ next_payment_at: late }) }), "en")?.status[0].text).toContain("15 January");
  });

  it("while another change is on its way there is none to choose", () => {
    const may = (state: Order["state"]) => view(me({ order: order({ kind: "upgrade", state }) }))?.change;
    expect(may("open")).toBe(false);
    expect(may("paid")).toBe(false);
    // One that lapsed is only told of.
    expect(may("closed")).toBe(true);
  });

  it("no card for an order that isn't paid, or a plan that hasn't started", () => {
    expect(view(me({ plan: null, contract: null, order: order() }))).toBeNull();
    expect(view(me({ contract: contract({ active_at: null }), order: order({ state: "paid" }) }))).toBeNull();
  });

  it("no plan: one to choose, the beta's minutes by their own day", () => {
    const m = me({ plan: null, subscription: null, contract: null, new_minutes: { at: "2027-01-03T10:00:00Z", minutes: 300 } });
    m.minutes = { ...m.minutes!, limit: 300 };
    expect(view(m)).toEqual({
      name: null,
      status: [],
      undo: null,
      minutes: "Neue Minuten am 3. Januar",
      change: false,
      manage: null,
      hint: null,
    });
  });

  it("a plan for free has nothing to pay or to manage", () => {
    expect(view(me({ comp: true, subscription: null, contract: null }))).toMatchObject({
      name: "Pro",
      status: [{ text: "Gratis" }],
      change: false,
      manage: null,
      hint: null,
    });
  });

  it("the server couldn't read its contracts: the plan, no claims about it, and the portal", () => {
    const m = me();
    delete m.contract;
    delete m.new_minutes;
    m.minutes = { ...m.minutes!, period_end: NEXT };
    expect(view(m)).toMatchObject({ name: "Pro", status: [], minutes: "Neue Minuten am 15. Januar", change: false, manage: "quiet" });
  });
});
