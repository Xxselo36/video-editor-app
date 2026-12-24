// Who sees "Verträge hier kündigen" and "Vertrag widerrufen": every row of the
// table (ui-plan 3 with decisions L3), and that the build has no say in it.
import { describe, expect, it } from "vitest";
import type { Me, MeState } from "@/lib/account";
import type { Contract, ContractFile, Order } from "./types";
import { saleOrBuild, waysOut, type WaysOut } from "./waysOut";

const NOW = Date.UTC(2026, 11, 23, 12);
const daysAgo = (n: number) => new Date(NOW - n * 86_400_000).toISOString();

const LIVE = { enabled: true, testers_only: false };
const TRIAL = { enabled: true, testers_only: true };
const OFF = { enabled: false, testers_only: false };
const auth = (over: Partial<{ loaded: boolean; failed: boolean; signedIn: boolean }> = {}) => ({
  loaded: true,
  failed: false,
  signedIn: true,
  ...over,
});
const OUT = auth({ signedIn: false });

const file = (days: number): ContractFile => ({ order_id: "o_1", label: "CleoCuts Pro", ordered_at: daysAgo(days) });
const order = (state: Order["state"]): Order => ({
  id: "o_2", kind: "new", state, plan: "pro", plan_name: "Pro", amount: 2999, due: 2999, currency: "EUR",
  ordered_at: daysAgo(0), pay_until: null, effective_at: null, notice: null, mail: null, start_by: null, back: null, unpaid: false, texts: null,
});
const contract = (withdraw: Contract["withdraw"]): Contract => ({
  order_id: "o_1", plan_order_id: "o_1", plan: "pro", plan_name: "Pro", amount: 2999, currency: "EUR", status: "active",
  ordered_at: daysAgo(7), active_at: daysAgo(7), next_payment_at: null, ends_at: null, name: "Lena Beispiel",
  email: "lena@example.com", change: null, changed: false, withdrawal: null, withdraw, documents: [],
});
/** What GET /me says of somebody who has ordered. */
const ordered = (over: Partial<Me> = {}): MeState => ({
  status: "ready",
  me: { auth_enabled: true, legal_buttons: true, order: null, contract: null, documents: [], ...over },
});
const never: MeState = { status: "ready", me: { auth_enabled: true, legal_buttons: false, order: null, contract: null, documents: [] } };
const unread: MeState = { status: "error", me: null };

const NEITHER: WaysOut = { cancel: false, withdraw: null };
const BOTH: WaysOut = { cancel: true, withdraw: "button" };
const LATER: WaysOut = { cancel: true, withdraw: "link" };

const can = ordered({ contract: contract([{ order_id: "o_1", label: "CleoCuts Pro", until: "2026-12-30" }]) });

describe("while billing is off, or the server hasn't said", () => {
  it("off: nobody sees either", () => {
    for (const who of [OUT, auth()]) for (const me of [can, never, unread]) expect(waysOut(OFF, who, me, NOW)).toEqual(NEITHER);
  });

  it("not said: only who has ordered, by their account", () => {
    for (const me of [can, never, unread]) expect(waysOut(null, OUT, me, NOW)).toEqual(NEITHER);
    for (const me of [never, unread]) expect(waysOut(null, auth(), me, NOW)).toEqual(NEITHER);
    expect(waysOut(null, auth(), can, NOW)).toEqual(BOTH);
    expect(waysOut(null, auth(), ordered({ documents: [file(40)] }), NOW)).toEqual(LATER);
  });

  it("can't be asked: a build that sells holds to what it says, any other says nothing", () => {
    expect(waysOut(saleOrBuild(null, true, true), OUT, { status: "idle", me: null }, NOW)).toEqual(BOTH);
    expect(waysOut(saleOrBuild(null, true, true), auth(), unread, NOW)).toEqual(BOTH);
    expect(waysOut(saleOrBuild(null, true, true), auth(), never, NOW)).toEqual(NEITHER);
    expect(saleOrBuild(null, true, false)).toBeNull();
    // Still on its way; or it has answered.
    expect(saleOrBuild(null, false, true)).toBeNull();
    expect(saleOrBuild(OFF, true, true)).toBe(OFF);
  });
});

describe("while plans are sold", () => {
  const seen = (who: ReturnType<typeof auth>, me: MeState) => waysOut(LIVE, who, me, NOW);

  it("not signed in: both, also when the sign-in can't load", () => {
    expect(seen(OUT, { status: "idle", me: null })).toEqual(BOTH);
    expect(seen(auth({ signedIn: false, loaded: false, failed: true }), { status: "idle", me: null })).toEqual(BOTH);
  });

  it("nobody knows yet who it is: nothing appears and goes again", () => {
    expect(seen(auth({ signedIn: false, loaded: false }), { status: "idle", me: null })).toEqual(NEITHER);
    expect(seen(auth(), { status: "idle", me: null })).toEqual(NEITHER);
    expect(seen(auth(), { status: "loading", me: null })).toEqual(NEITHER);
  });

  it("signed in, never clicked the order button: neither", () => {
    expect(seen(auth(), never)).toEqual(NEITHER);
  });

  it("from the first click on: both, before a payment and when none ever came", () => {
    expect(seen(auth(), ordered({ order: order("open") }))).toEqual(BOTH);
    expect(seen(auth(), ordered({ order: order("open"), documents: [file(200)] }))).toEqual(BOTH);
    expect(seen(auth(), ordered())).toEqual(BOTH);
  });

  it("a customer who can still withdraw: both, the button", () => {
    expect(seen(auth(), can)).toEqual(BOTH);
    // The days haven't begun: the contract mail isn't out.
    const waits = contract([{ order_id: "o_1", label: "CleoCuts Pro", until: null }]);
    expect(seen(auth(), ordered({ order: order("paid"), contract: waits }))).toEqual(BOTH);
    expect(seen(auth(), ordered({ order: order("open"), contract: contract([]) }))).toEqual(BOTH);
  });

  it("a customer or a former one, later: withdrawing is a plain link", () => {
    expect(seen(auth(), ordered({ contract: contract([]), documents: [file(40)] }))).toEqual(LATER);
    expect(seen(auth(), ordered({ documents: [file(40)] }))).toEqual(LATER);
  });

  it("a change that lapsed is no order: nothing of it can be withdrawn", () => {
    const lapsed = { ...order("closed"), kind: "upgrade" as const };
    expect(seen(auth(), ordered({ order: lapsed, contract: contract([]), documents: [file(40)] }))).toEqual(LATER);
    expect(seen(auth(), { ...can, me: { ...can.me!, order: lapsed } })).toEqual(BOTH);
  });

  it("a contract that ended early keeps the button for as long as it might be withdrawn", () => {
    expect(seen(auth(), ordered({ documents: [file(3)] }))).toEqual(BOTH);
    expect(seen(auth(), ordered({ documents: [file(20)] }))).toEqual(BOTH);
    expect(seen(auth(), ordered({ documents: [file(22)] }))).toEqual(LATER);
  });

  it("GET /me can't be read, or says nothing about orders: both", () => {
    expect(seen(auth(), unread)).toEqual(BOTH);
    // Also while it is asked again: what is there doesn't come and go.
    expect(seen(auth(), { status: "loading", me: null, again: true })).toEqual(BOTH);
    expect(seen(auth(), { status: "ready", me: { auth_enabled: true } })).toEqual(BOTH);
    // An older answer still counts.
    expect(seen(auth(), { ...never, status: "error" })).toEqual(NEITHER);
  });
});

describe("while only testers can order", () => {
  const seen = (who: ReturnType<typeof auth>, me: MeState) => waysOut(TRIAL, who, me, NOW);

  it("only who has ordered, signed in", () => {
    expect(seen(auth(), can)).toEqual(BOTH);
    expect(seen(auth(), ordered({ order: order("open") }))).toEqual(BOTH);
    for (const me of [never, unread, { status: "ready", me: { auth_enabled: true } }] as MeState[]) {
      expect(seen(auth(), me)).toEqual(NEITHER);
    }
    expect(seen(OUT, { status: "idle", me: null })).toEqual(NEITHER);
    expect(seen(auth({ signedIn: false, loaded: false, failed: true }), { status: "idle", me: null })).toEqual(NEITHER);
  });
});
