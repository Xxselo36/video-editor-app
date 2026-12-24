import { describe, expect, it } from "vitest";
import type { BillingPlan, Me, PlanId } from "@/lib/account";
import type { Contract } from "@/lib/selling/types";
import { pickOf, planOf, planRows, rememberPick } from "./plans";

const plan = (id: PlanId, more: Partial<BillingPlan> = {}): BillingPlan => ({
  id,
  name: id,
  minutes: 90,
  retention_days: 30,
  price_formatted: null,
  price: 1199,
  currency: "EUR",
  interval: "month",
  available: true,
  ...more,
});
const PLANS = [plan("studio"), plan("starter"), plan("pro")];
const customer = (contract: Partial<Contract>) => ({ auth_enabled: true, contract: { change: null, ...contract } }) as Me;
const states = (me: Me | null, plans = PLANS) => planRows({ plans }, me).map((r) => `${r.plan.id} ${r.state}`);

it("an address names one of the plans, or none", () => {
  expect(["pro", "PRO", "gold", "", undefined].map(planOf)).toEqual(["pro", null, null, null, null]);
});

describe("the list of plans", () => {
  it("goes from the smallest to the biggest", () => {
    expect(states(null)).toEqual(["starter open", "pro open", "studio open"]);
  });

  it("offers neither the plan one has nor the one that is booked", () => {
    expect(states(customer({ plan: "pro" }))).toEqual(["starter open", "pro current", "studio open"]);
    const change = { plan: "starter", starts_at: "2027-01-15T09:12:00Z" } as NonNullable<Contract["change"]>;
    expect(states(customer({ plan: "studio", change }))).toEqual(["starter booked", "pro open", "studio current"]);
    // The contract ends before it would start.
    expect(states(customer({ plan: "studio", change: { ...change, starts_at: null } }))[0]).toBe("starter open");
  });

  it("takes the contract's plan for one's own, not the one Stripe has already", () => {
    const me = { ...customer({ plan: "pro" }), plan: "pro", subscription: { status: "active", plan: "starter" } } as Me;
    expect(states(me)[1]).toBe("pro current");
    // Without a contract: one that was given.
    expect(states({ auth_enabled: true, comp: true, plan: "starter" })[0]).toBe("starter current");
  });

  it("has no way to a plan that can't be bought or whose price nobody knows", () => {
    const plans = [plan("starter", { available: false }), plan("pro", { price: null }), plan("studio")];
    expect(states(null, plans)).toEqual(["starter unavailable", "pro unavailable", "studio open"]);
  });
});

describe("what is picked", () => {
  const rows = (me: Me | null = null, plans = PLANS) => planRows({ plans }, me);

  it("is Pro at first, else the biggest that can be", () => {
    expect(pickOf(rows(), null)?.id).toBe("pro");
    expect(pickOf(rows(customer({ plan: "pro" })), null)?.id).toBe("studio");
    expect(pickOf(rows(customer({ plan: "studio" }), [plan("starter"), plan("studio")]), null)?.id).toBe("starter");
  });

  it("follows the visitor, but never to one that can't be picked", () => {
    expect(pickOf(rows(), "starter")?.id).toBe("starter");
    // (Who they are came later than their pick.)
    expect(pickOf(rows(customer({ plan: "starter" })), "starter")?.id).toBe("pro");
    expect(pickOf(rows(null, [plan("pro", { available: false })]), "pro")).toBeNull();
  });

  it("is still there when they come back from the order page", () => {
    rememberPick("starter");
    expect(pickOf(rows(), null)?.id).toBe("starter");
    expect(pickOf(rows(), "studio")?.id).toBe("studio");
    expect(pickOf(rows(customer({ plan: "starter" })), null)?.id).toBe("pro");
  });
});
