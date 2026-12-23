import { describe, expect, it } from "vitest";
import type { Me } from "@/lib/account";
import type { Contract, Order } from "@/lib/selling/types";
import { cardOf, started, type Visit } from "./cardState";

const TEXTS = { title: "", text: "", pay: "", other: "", note: "" };
const order = (kind: Order["kind"], state: Order["state"], more: Partial<Order> = {}) =>
  ({ id: "o_1", kind, state, plan: "pro", texts: kind === "new" && state === "open" ? TEXTS : null, mail: null, ...more }) as Order;
const me = (contract: Partial<Contract> | null = null, named: Order | null = null) =>
  ({ auth_enabled: true, contract, order: named }) as Me;
const RUNS = me({ plan: "pro", active_at: "2026-12-15T09:12:00Z" });

const visit = (more: Partial<Visit> = {}): Visit => ({ back: false, asked: true, lost: false, long: false, me: me(), ...more });

describe("the card of a new plan", () => {
  it("doesn't ask for money that may be on its way", () => {
    const open = order("new", "open");
    expect(cardOf(null, visit({ back: true, asked: false }))).toBe("checking");
    expect(cardOf(open, visit({ back: true }))).toBe("checking");
    expect(cardOf(open, visit({ back: true, long: true }))).toBe("open");
    expect(cardOf(open, visit())).toBe("open");
    // Stripe's page is still being made.
    expect(cardOf(order("new", "open", { texts: null }), visit())).toBe("checking");
  });

  it("doesn't check for ever what the account knows already", () => {
    // The server doesn't answer how the order stands, and the plan runs.
    expect(cardOf(null, visit({ back: true, asked: false, me: RUNS }))).toBe("checking");
    expect(cardOf(null, visit({ back: true, asked: false, lost: true }))).toBe("checking");
    expect(cardOf(null, visit({ back: true, asked: false, lost: true, me: RUNS }))).toBeNull();
    expect(cardOf(order("new", "done"), visit({ back: true, asked: false, lost: true, me: RUNS }))).toBeNull();
  });

  it("waits for the contract's mail, but not for ever and not when it failed", () => {
    expect(cardOf(order("new", "paid", { mail: "queued" }), visit())).toBe("waiting");
    expect(cardOf(order("new", "paid", { mail: "queued" }), visit({ long: true }))).toBe("file");
    expect(cardOf(order("new", "paid", { mail: "failed" }), visit())).toBe("file");
  });

  it("says that it runs once the account knows it, to whoever was here before", () => {
    const done = order("new", "done");
    expect(cardOf(done, visit())).toBe("waiting");
    expect(cardOf(done, visit({ me: me({ plan: "pro", active_at: null }) }))).toBe("waiting");
    expect(cardOf(done, visit({ me: RUNS }))).toBe("done");
    // Settled before anybody looked.
    expect(cardOf(done, visit({ asked: false, me: RUNS }))).toBeNull();
    expect(cardOf(done, visit({ asked: false, back: true, me: RUNS }))).toBe("checking");
  });

  it("says that nothing is owed when it had ended", () => {
    expect(cardOf(order("new", "closed"), visit({ back: true }))).toBe("late");
    expect(cardOf(order("new", "closed"), visit({ asked: false }))).toBeNull();
  });
});

describe("the card of a change", () => {
  it("lets a bigger plan be approved, and says when nobody did", () => {
    const over = order("upgrade", "closed");
    const running = { plan: "starter", plan_name: "Starter", status: "active", active_at: "2026-12-15T09:12:00Z" } as const;
    expect(cardOf(order("upgrade", "open"), visit({ asked: false }))).toBe("approve");
    expect(cardOf(order("upgrade", "open"), visit({ back: true }))).toBe("approve");
    expect(cardOf(over, visit({ asked: false, me: me(running, over) }))).toBe("over");
    // It invites to try again: not when no change is possible, nor says that a cancelled plan goes on.
    expect(cardOf(over, visit({ asked: false, me: me({ ...running, status: "ending" }, over) }))).toBeNull();
    expect(cardOf(over, visit({ asked: false, me: me(null, over) }))).toBeNull();
    // Withdrawn, not refused by the bank: GET /me doesn't name it.
    expect(cardOf(over, visit())).toBeNull();
    // What was known of the account is older than the answer.
    expect(cardOf(over, visit({ me: me(null, order("upgrade", "open")) }))).toBeNull();
  });

  it("goes on from the payment as a new plan does", () => {
    expect(cardOf(order("upgrade", "paid"), visit())).toBe("waiting");
    expect(cardOf(order("upgrade", "paid"), visit({ long: true }))).toBe("file");
    expect(cardOf(order("upgrade", "done"), visit({ me: RUNS }))).toBe("done");
  });

  it("is none for a smaller plan: the plan's own card says from when on it holds", () => {
    expect(cardOf(order("downgrade", "open"), visit())).toBe("changing");
    for (const state of ["booked", "done", "closed"] as const) expect(cardOf(order("downgrade", state), visit({ me: RUNS }))).toBeNull();
  });
});

it("there is no card without an order", () => {
  expect(cardOf(null, visit({ asked: false }))).toBeNull();
  // Back from paying, and the server knows of nothing.
  expect(cardOf(null, visit({ back: true }))).toBeNull();
});

it("a bigger plan has started when it is the contract's", () => {
  expect(started(order("upgrade", "done", { plan: "studio" }), RUNS)).toBe(false);
  expect(started(order("new", "done"), me())).toBe(false);
});
