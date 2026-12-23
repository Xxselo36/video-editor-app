import { describe, expect, it } from "vitest";
import type { Me } from "@/lib/account";
import { ACCOUNT_PATH, ORDER_PATH, PLAN_PATH } from "@/lib/paths";
import type { Contract, Order } from "./types";
import { canGrow, wayToPay } from "./wayToPay";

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

it("nobody grows out of the biggest plan", () => {
  expect(canGrow(null)).toBe(true);
  expect(canGrow(me({ contract: { plan: "pro" } }))).toBe(true);
  expect(canGrow(me({ contract: { plan: "studio" } }))).toBe(false);
});
