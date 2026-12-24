import { describe, expect, it } from "vitest";
import type { Me } from "@/lib/account";
import { ACCOUNT_PATH, ORDER_PATH } from "@/lib/paths";
import type { Order } from "@/lib/selling/types";
import { orderedOf } from "./ordered";

const me = (order: Partial<Order> | null) => ({ auth_enabled: true, order }) as Me;

describe("a plan that is ordered and doesn't run yet", () => {
  it("not paid: leads to the order", () => {
    expect(orderedOf(me({ kind: "new", state: "open" }), "de")).toEqual({
      lang: "de",
      title: "Deine Bestellung ist noch nicht bezahlt",
      text: "Sobald sie bezahlt ist, startet dein Tarif, und du kannst hochladen.",
      go: "Zur Bestellung",
      href: ORDER_PATH,
    });
  });

  it("paid, its contract is on the way: leads to the account, which says how it stands", () => {
    expect(orderedOf(me({ kind: "new", state: "paid" }), "en")).toEqual({
      lang: "en",
      title: "Your plan starts in a moment",
      text: "We have your payment. Try again in a moment.",
      go: "To your account",
      href: ACCOUNT_PATH,
    });
  });

  it("nothing of it for anybody else: no order, one that is over, a change of a plan that runs", () => {
    expect(orderedOf(null, "de")).toBeNull();
    expect(orderedOf({ auth_enabled: true }, "de")).toBeNull();
    for (const order of [null, { kind: "new", state: "closed" }, { kind: "new", state: "done" }, { kind: "upgrade", state: "open" }] as const) {
      expect(orderedOf(me(order), "de")).toBeNull();
    }
  });
});
