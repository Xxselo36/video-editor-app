import { describe, expect, it } from "vitest";
import type { Me } from "@/lib/account";
import { ACCOUNT_PATH, ORDER_PATH, PLAN_PATH } from "@/lib/paths";
import type { Contract, Order } from "./types";
import { blockedBy, canGrow, standingOf, wayToPay } from "./wayToPay";

const me = (what: { order?: Partial<Order>; contract?: Partial<Contract> }) =>
  ({ auth_enabled: true, order: null, contract: null, ...what }) as Me;

describe("the way to a plan", () => {
  it("is the price page for whoever has none", () => {
    for (const nobody of [null, { auth_enabled: true }, me({})]) expect(wayToPay(nobody)).toBe("/pricing");
  });

  it("goes on with an order that waits for its payment or its contract", () => {
    for (const state of ["open", "paid"] as const) {
      expect(wayToPay(me({ order: { kind: "new", state } }))).toBe(ORDER_PATH);
      expect(wayToPay(me({ order: { kind: "upgrade", state }, contract: { plan: "pro" } }))).toBe(ACCOUNT_PATH);
    }
  });

  it("is another plan for whoever has one, also after a change that came to nothing", () => {
    expect(wayToPay(me({ contract: { plan: "pro" } }))).toBe(PLAN_PATH);
    expect(wayToPay(me({ contract: { plan: "pro" }, order: { kind: "upgrade", state: "closed" } }))).toBe(PLAN_PATH);
  });
});

describe("how an order stands", () => {
  const stands = (over: Partial<Order>) => standingOf({ kind: "new", unpaid: false, mail: null, ...over } as Order);

  it("is only unpaid when Stripe has just said so", () => {
    expect(stands({ state: "open", unpaid: true })).toBe("unpaid");
    expect(stands({ state: "open" })).toBe("checking");
    // (A server that doesn't say it yet.)
    expect(stands({ state: "open", unpaid: undefined })).toBe("checking");
  });

  it("starts by itself while the contract's mail is on its way, else with the file", () => {
    for (const mail of [null, "queued", "accepted"] as const) expect(stands({ state: "paid", mail })).toBe("starting");
    expect(stands({ state: "paid", mail: "failed" })).toBe("save");
  });

  it("is nothing to speak of once it is settled", () => {
    for (const state of ["booked", "done", "closed"] as const) expect(stands({ state })).toBeNull();
    expect(standingOf(null)).toBeNull();
    expect(standingOf(undefined)).toBeNull();
  });
});

it("nobody grows out of the biggest plan", () => {
  expect(canGrow(null)).toBe(true);
  expect(canGrow(me({ contract: { plan: "pro" } }))).toBe(true);
  expect(canGrow(me({ contract: { plan: "studio" } }))).toBe(false);
});

describe("why the plan can't be changed", () => {
  const AT = "2026-12-15T09:12:00Z";
  const runs = { status: "active", active_at: AT } as const;
  it.each([
    [null, { contract: runs }],
    [null, {}],
    // One that lapsed isn't in the way, nor a smaller plan that is booked.
    [null, { contract: runs, order: { kind: "upgrade", state: "closed" } }],
    [null, { contract: runs, order: { kind: "downgrade", state: "booked" } }],
    ["pending", { contract: runs, order: { kind: "upgrade", state: "open" } }],
    ["waiting", { contract: runs, order: { kind: "upgrade", state: "paid" } }],
    ["waiting", { contract: { ...runs, active_at: null }, order: { kind: "new", state: "paid" } }],
    ["ending", { contract: { ...runs, status: "ending" } }],
    ["unpaid", { contract: { ...runs, status: "unpaid" } }],
  ] as const)("%s", (reason, what) => {
    expect(blockedBy(me(what))).toBe(reason);
  });
});
