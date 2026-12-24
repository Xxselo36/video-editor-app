import { describe, expect, it } from "vitest";
import { liveIn } from "@/lib/__tests__/zone";
import type { Me } from "@/lib/account";
import type { Contract, ContractFile, Order } from "@/lib/selling/types";
import { nameOf, productOf, toCancel, toWithdraw, withdrawNote, withdrawUntil } from "./contracts";

liveIn("Europe/Berlin");

const file = (order_id: string, label: string, ordered_at: string): ContractFile => ({ order_id, label, ordered_at });
const PRO = file("o_pro", "CleoCuts Pro, bestellt am 15. Dezember 2026", "2026-12-15T09:12:00Z");
const STARTER = file("o_starter", "Wechsel zu CleoCuts Starter, bestellt am 22. Dezember 2026", "2026-12-22T10:00:00Z");
const STUDIO = file("o_studio", "Wechsel zu CleoCuts Studio, bestellt am 24. Dezember 2026", "2026-12-24T10:00:00Z");
/** A withdrawal's line has no day of its own. */
const until = ({ order_id, label }: ContractFile, day: string | null) => ({ order_id, label, until: day });

const contract = (over: Partial<Contract>): Contract => ({
  order_id: PRO.order_id,
  plan_order_id: PRO.order_id,
  plan: "pro",
  plan_name: "Pro",
  amount: 2999,
  currency: "EUR",
  status: "active",
  ordered_at: PRO.ordered_at,
  active_at: PRO.ordered_at,
  next_payment_at: "2027-01-15T09:12:00Z",
  ends_at: null,
  name: "Lena Beispiel",
  email: "lena@example.com",
  change: null,
  changed: false,
  withdrawal: null,
  withdraw: [until(PRO, "2026-12-29")],
  documents: [PRO],
  ...over,
});
const booked = {
  order_id: STARTER.order_id,
  plan: "starter",
  plan_name: "Starter",
  amount: 1199,
  starts_at: "2027-01-15T09:12:00Z",
  minutes: 90,
} as const;
const order = (over: Partial<Order>): Order => ({
  id: "o_open",
  kind: "new",
  state: "open",
  plan: "pro",
  plan_name: "Pro",
  amount: 2999,
  due: 2999,
  currency: "EUR",
  ordered_at: "2026-12-15T09:12:00Z",
  pay_until: "2026-12-16T09:12:00Z",
  effective_at: null,
  notice: null,
  mail: null,
  start_by: null,
  back: null,
  unpaid: false,
  texts: null,
  ...over,
});
const me = (over: Partial<Me>): Me => ({ auth_enabled: true, order: null, contract: null, documents: [], ...over });

describe("a contract's name", () => {
  it("is the server's in German, its day in one line", () => {
    expect(nameOf(PRO, "de")).toBe("CleoCuts Pro, bestellt am 15.\u00a0Dezember\u00a02026");
    expect(productOf(STARTER, "de")).toBe("Wechsel zu CleoCuts Starter");
  });

  it("is what the English receipt will say", () => {
    expect(nameOf(PRO, "en")).toBe("CleoCuts Pro, ordered on 15\u00a0December\u00a02026");
    expect(nameOf(STARTER, "en")).toBe("Change to CleoCuts Starter, ordered on 22\u00a0December\u00a02026");
    // Without its day it stays a name.
    expect(nameOf({ label: PRO.label }, "en")).toBe("CleoCuts Pro");
  });
});

describe("what a cancellation is about", () => {
  it("the contract, by the order that brought the plan it has now", () => {
    expect(toCancel(me({ contract: contract({}) }))).toBe(PRO);
    const studio = contract({ plan_name: "Studio", plan_order_id: STUDIO.order_id, documents: [STUDIO, PRO] });
    expect(toCancel(me({ contract: studio }))).toBe(STUDIO);
  });

  it("not a change that was withdrawn, though its contract is still among the files", () => {
    expect(toCancel(me({ contract: contract({ documents: [STUDIO, PRO] }) }))).toBe(PRO);
    // Smaller, then bigger, and the bigger one given back: the smaller one is what runs.
    const c = contract({ plan_name: "Starter", plan_order_id: STARTER.order_id, documents: [STUDIO, STARTER, PRO] });
    expect(toCancel(me({ contract: c }))).toBe(STARTER);
  });

  it("not a change that hasn't begun", () => {
    expect(toCancel(me({ contract: contract({ change: booked, documents: [STARTER, PRO] }) }))).toBe(PRO);
    const paid = order({ id: STUDIO.order_id, kind: "upgrade", state: "paid" });
    expect(toCancel(me({ order: paid, contract: contract({ documents: [STUDIO, PRO] }) }))).toBe(PRO);
  });

  it("a first contract that waits for its mail", () => {
    const paid = order({ id: PRO.order_id, state: "paid" });
    expect(toCancel(me({ order: paid, contract: contract({ active_at: null }) }))).toBe(PRO);
  });

  it("without a contract the order nobody has paid, else the last contract", () => {
    expect(toCancel(me({ order: order({}) }))?.label).toBe("CleoCuts Pro, bestellt am 15.\u00a0Dezember\u00a02026");
    expect(toCancel(me({ documents: [STUDIO, PRO] }))).toBe(PRO);
  });

  it("nothing for somebody who never ordered, or when the server couldn't say", () => {
    expect(toCancel(me({}))).toBeNull();
    expect(toCancel(null)).toBeNull();
    expect(toCancel({ auth_enabled: true })).toBeNull();
  });
});

describe("what can be withdrawn", () => {
  const means = (m: Me, lang: "de" | "en" = "de") => toWithdraw(m, lang).map((c) => [c.order, c.means.replace(/\u00a0/g, " ")]);

  it("one contract: nothing to choose, but what follows is said all the same", () => {
    expect(toWithdraw(me({ contract: contract({}) }), "de")).toEqual([
      {
        order: "o_pro",
        name: "CleoCuts Pro, bestellt am 15.\u00a0Dezember\u00a02026",
        means: "Dein Tarif endet sofort. Geld zurück, minus die Tage bis heute.",
      },
    ]);
    // Paid, and its 14 days haven't begun.
    const fresh = contract({ active_at: null, withdraw: [until(PRO, null)] });
    expect(means(me({ contract: fresh }), "en")).toEqual([
      ["o_pro", "Your plan ends at once. You get the full price back."],
    ]);
  });

  it("a change alone: that the plan stays", () => {
    // The contract's own days are over, the change's aren't.
    const c = contract({ change: booked, withdraw: [until(STARTER, "2027-01-05")], documents: [STARTER, PRO] });
    expect(means(me({ contract: c }))).toEqual([["o_starter", "Nur der Wechsel. Dein Tarif Pro läuft weiter."]]);
  });

  it("a booked smaller plan, and the contract", () => {
    const c = contract({
      change: booked,
      withdraw: [until(STARTER, "2027-01-05"), until(PRO, "2026-12-29")],
      documents: [STARTER, PRO],
    });
    expect(means(me({ contract: c }))).toEqual([
      ["o_starter", "Nur der Wechsel. Dein Tarif Pro läuft weiter."],
      ["o_pro", "Dein Tarif endet sofort. Geld zurück, minus die Tage bis heute."],
    ]);
    expect(means(me({ contract: c }), "en")).toEqual([
      ["o_starter", "Only the change. Your Pro plan goes on."],
      ["o_pro", "Your plan ends at once. Money back, minus the days until today."],
    ]);
  });

  it("the booked one also after its 14 days: it can be taken back until it starts", () => {
    const c = contract({ change: booked, withdraw: [until(PRO, "2026-12-29")], documents: [STARTER, PRO] });
    expect(toWithdraw(me({ contract: c }), "de").map((x) => x.order)).toEqual(["o_starter", "o_pro"]);
  });

  it("in a contract that ends no plan goes on, and what never begins isn't kept in the list for that", () => {
    const ending: Partial<Contract> = {
      status: "ending",
      ends_at: "2027-01-15T09:12:00Z",
      next_payment_at: null,
      documents: [STARTER, PRO],
    };
    const c = contract({
      ...ending,
      change: { ...booked, starts_at: null },
      withdraw: [until(STARTER, "2027-01-05"), until(PRO, "2026-12-29")],
    });
    expect(means(me({ contract: c }))[0]).toEqual(["o_starter", "Nur der Wechsel. Dein Tarif Pro endet am 15. Januar, 10:12 Uhr."]);
    expect(means(me({ contract: c }), "en")[0]).toEqual(["o_starter", "Only the change. Your Pro plan ends on 15 January, 10:12."]);
    const later = { ...c, withdraw: [until(PRO, "2026-12-29")] };
    expect(toWithdraw(me({ contract: later }), "de").map((x) => x.order)).toEqual(["o_pro"]);
  });

  it("a bigger plan that waits for the bank: the plan there is goes on", () => {
    const asking = order({ id: "o_ask", kind: "upgrade", plan: "studio", plan_name: "Studio" });
    expect(toWithdraw(me({ order: asking, contract: contract({}) }), "de")).toEqual([
      {
        order: "o_ask",
        name: "Wechsel zu CleoCuts Studio, bestellt am 15.\u00a0Dezember\u00a02026",
        means: "Nur der Wechsel. Dein Tarif Pro läuft weiter.",
      },
      expect.objectContaining({ order: "o_pro" }),
    ]);
  });

  it("a change taken back before it began: the contract ends at once, as if there had been none", () => {
    const c = contract({ documents: [STARTER, PRO] });
    expect(means(me({ contract: c }))).toEqual([["o_pro", "Dein Tarif endet sofort. Geld zurück, minus die Tage bis heute."]]);
    // One that had begun: its days are in both plans, so we look at it.
    expect(means(me({ contract: { ...c, changed: true } }), "en")).toEqual([
      ["o_pro", "The whole contract ends. Money back, minus the days until today."],
    ]);
  });

  it("a bigger plan that runs: the one before comes back, and the whole contract has days in both", () => {
    const c = contract({
      plan_name: "Studio",
      plan_order_id: STUDIO.order_id,
      changed: true,
      withdraw: [until(STUDIO, "2027-01-07"), until(PRO, "2026-12-29")],
      documents: [STUDIO, PRO],
    });
    expect(means(me({ contract: c }))).toEqual([
      ["o_studio", "Nur der Wechsel. Dann gilt wieder Pro."],
      ["o_pro", "Der ganze Vertrag endet. Geld zurück, minus die Tage bis heute."],
    ]);
  });

  it("after more than one change it doesn't guess which plan comes back", () => {
    const c = contract({
      plan_name: "Studio",
      plan_order_id: STUDIO.order_id,
      withdraw: [until(STUDIO, "2027-01-07"), until(PRO, "2026-12-29")],
      documents: [STUDIO, STARTER, PRO],
    });
    expect(means(me({ contract: c }))[0]).toEqual(["o_studio", "Nur der Wechsel. Dann gilt wieder der Tarif davor."]);
  });

  it("without the notice the whole price goes back", () => {
    const c = contract({
      change: booked,
      withdraw: [until(STARTER, "2027-01-05"), until(PRO, null)],
      documents: [STARTER, PRO],
    });
    expect(means(me({ contract: c }))[1]).toEqual(["o_pro", "Dein Tarif endet sofort. Du bekommst den vollen Preis zurück."]);
  });

  it("when all days are over the form names the plan there is, and what it leads to", () => {
    const studio = contract({ plan_name: "Studio", plan_order_id: STUDIO.order_id, withdraw: [], documents: [STUDIO, PRO] });
    const late = "Dein Tarif endet spätestens mit dem bezahlten Monat. Wir prüfen deinen Widerruf und schreiben dir.";
    expect(toWithdraw(me({ contract: studio }), "de")).toEqual([
      { order: "o_studio", name: "Wechsel zu CleoCuts Studio, bestellt am 24.\u00a0Dezember\u00a02026", means: late },
    ]);
    // Not the change that was given back: the customer couldn't declare it for the plan they have.
    expect(means(me({ contract: contract({ withdraw: [], documents: [STUDIO, PRO] }) }))).toEqual([["o_pro", late]]);
  });

  it("one that is withdrawn already and being looked at says so", () => {
    const c = contract({
      status: "ending",
      ends_at: "2027-01-15T09:12:00Z",
      withdraw: [],
      withdrawal: { order_id: PRO.order_id, received_at: "2026-12-30T23:30:00Z", ends: true },
    });
    expect(means(me({ contract: c }))).toEqual([
      ["o_pro", "Widerruf am 31. Dezember eingegangen. Wir prüfen ihn und schreiben dir."],
    ]);
  });

  it("an order nobody has paid, a contract that is over, nothing", () => {
    expect(toWithdraw(me({ order: order({}) }), "de").map((c) => c.order)).toEqual(["o_open"]);
    expect(toWithdraw(me({ documents: [STUDIO, PRO] }), "de").map((c) => c.order)).toEqual(["o_pro"]);
    expect(toWithdraw(me({}), "de")).toEqual([]);
    expect(toWithdraw(null, "de")).toEqual([]);
  });
});

describe("the last days to withdraw", () => {
  it("of the contract and of its longest running change", () => {
    expect(withdrawUntil([until(PRO, "2026-12-29")])).toEqual({ contract: "2026-12-29", change: undefined });
    expect(withdrawUntil([until(STUDIO, "2027-01-07"), until(STARTER, "2027-01-05"), until(PRO, "2026-12-29")])).toEqual({
      contract: "2026-12-29",
      change: "2027-01-07",
    });
    expect(withdrawUntil([until(STARTER, "2027-01-05")])).toEqual({ contract: undefined, change: "2027-01-05" });
  });

  it("null while they haven't begun", () => {
    expect(withdrawUntil([until(PRO, null)])).toEqual({ contract: null, change: undefined });
    expect(withdrawUntil([until(STUDIO, null), until(PRO, "2026-12-29")])).toEqual({ contract: "2026-12-29", change: undefined });
    expect(withdrawUntil([])).toEqual({ contract: undefined, change: undefined });
  });

  describe("under the button in the account", () => {
    const note = (entries: Contract["withdraw"], today: string, lang: "de" | "en" = "de") => withdrawNote(entries, lang, today)?.replace(/\u00a0/g, " ") ?? null;
    const pro = until(PRO, "2026-12-29");
    const studio = until(STUDIO, "2027-01-07");

    it("until when, on every one of those days", () => {
      expect(note([pro], "2026-12-29")).toBe("Noch bis 29. Dezember. Geld zurück, minus die Tage bis heute.");
      expect(note([pro], "2026-12-29", "en")).toBe("Until 29 December. Money back, minus the days until today.");
      expect(note([studio, pro], "2026-12-28")).toBe("Den Vertrag noch bis 29. Dezember, den Wechsel bis 7. Januar.");
      expect(note([until(STARTER, "2027-01-05")], "2027-01-02")).toBe("Nur noch den Wechsel, bis 5. Januar.");
      expect(note([until(PRO, null)], "2026-12-29")).toBe("Du bekommst den vollen Preis zurück.");
    });

    it("the morning after: the button is still there (the day isn't over west of Germany), but no day that is gone is named", () => {
      expect(note([pro], "2026-12-30")).toBeNull();
      expect(note([studio, pro], "2026-12-30")).toBe("Nur noch den Wechsel, bis 7. Januar.");
      expect(note([], "2026-12-30")).toBeNull();
    });
  });
});
