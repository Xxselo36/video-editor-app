/**
 * The plans as the one list shows them (components/billing/PlanPicker): in
 * order, and why one can't be picked; and which one is.
 */
import { PLAN_ORDER, type BillingConfig, type BillingPlan, type Me, type PlanId } from "@/lib/account";

export type PlanRow = {
  plan: BillingPlan;
  /** current: the account's own; booked: the smaller one that starts next
   *  month (both would be refused: same_plan); unavailable: it can't be
   *  bought, or Stripe didn't say what it costs. */
  state: "open" | "current" | "booked" | "unavailable";
};

export function planRows(config: Pick<BillingConfig, "plans">, me: Me | null): PlanRow[] {
  // The contract's plan is the one that was paid; without a contract it can
  // be one the owner gave (`comp`).
  const own = me?.contract?.plan ?? me?.plan;
  const change = me?.contract?.change;
  const booked = change?.starts_at ? change.plan : undefined;
  return [...config.plans]
    .sort((a, b) => PLAN_ORDER.indexOf(a.id) - PLAN_ORDER.indexOf(b.id))
    .map((plan) => ({
      plan,
      state:
        plan.id === own
          ? "current"
          : plan.id === booked
            ? "booked"
            : plan.available && typeof plan.price === "number"
              ? "open"
              : "unavailable",
    }));
}

/** The plan in the address of an order page, null: none, or none of ours. */
export const planOf = (param: string | undefined): PlanId | null => PLAN_ORDER.find((p) => p === param) ?? null;

let last: PlanId | null = null;

/** The plan somebody picked or whose order page they opened: "Zurück" finds
 *  it still picked. For as long as the tab lives, nothing is stored. */
export function rememberPick(plan: PlanId): void {
  last = plan;
}

/** What is picked: `wanted`, else the last one, else Pro, else the biggest;
 *  never one that can't be. null: there is nothing to pick. */
export function pickOf(rows: PlanRow[], wanted: PlanId | null): BillingPlan | null {
  const open = rows.filter((r) => r.state === "open").map((r) => r.plan);
  const find = (id: PlanId | null) => open.find((p) => p.id === id);
  return find(wanted) ?? find(last) ?? find("pro") ?? open.at(-1) ?? null;
}
