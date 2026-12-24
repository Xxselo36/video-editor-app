// "Konto löschen": what the server is asked, what its answers mean, and what
// the page knows of a plan before it asks (./deleteAccount).
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Me } from "@/lib/account";
import type { Contract } from "@/lib/selling/types";
import { dayToWithdraw, deleteAccount, losesBeta, runningPlan } from "./deleteAccount";
import codes from "@/lib/errorCodes.json";

const net = vi.hoisted(() => ({ asked: [] as [string, RequestInit][], answer: (() => new Response("{}")) as () => Response | Promise<Response> }));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  apiFetch: async (path: string, init: RequestInit) => {
    net.asked.push([path, init]);
    return net.answer();
  },
}));

const refusal = (status: number, code: string, params: object = {}) => () =>
  new Response(JSON.stringify({ detail: code, code, params }), { status });

beforeEach(() => {
  net.asked = [];
});

describe("asking for it", () => {
  it("says yes, to the plan only when the dialog has named it, and in which language the e-mail is", async () => {
    net.answer = () => new Response('{"done":true}');
    expect(await deleteAccount({ plan: null, lang: "fr" })).toBe("gone");
    expect(await deleteAccount({ plan: { started: true }, lang: "de" })).toBe("gone");
    expect(net.asked.map(([path, init]) => [path, init.method, JSON.parse(String(init.body))])).toEqual([
      ["/me/delete", "POST", { confirm: true, end_plan: false, lang: "en" }],
      ["/me/delete", "POST", { confirm: true, end_plan: true, lang: "de" }],
    ]);
  });

  it("says so when all of the money was promised back, because the plan hadn't started", async () => {
    net.answer = () => new Response('{"done":true}');
    await deleteAccount({ plan: { started: false }, lang: "de" });
    expect(JSON.parse(String(net.asked[0][1].body))).toEqual({ confirm: true, end_plan: true, started: false, lang: "de" });
  });

  it("gone is gone, also when the rest goes by itself or the first answer got lost", async () => {
    net.answer = () => new Response('{"done":false}');
    expect(await deleteAccount({ plan: null, lang: "de" })).toBe("gone");
    net.answer = refusal(401, "account_deleted");
    expect(await deleteAccount({ plan: null, lang: "de" })).toBe("gone");
  });

  it("a plan the page didn't know of comes back with its days", async () => {
    const plan = { plan: "pro", plan_name: "Pro", started: true, ends_at: "2027-01-15T09:12:00Z", cancelled: false, unpaid: false, withdraw: true, withdraw_until: "2026-12-29" };
    net.answer = refusal(409, "plan_running", plan);
    expect(await deleteAccount({ plan: null, lang: "de" })).toEqual(plan);
  });

  it("nothing was deleted, or nobody knows: the page says which", async () => {
    for (const code of ["bad_gateway", "clerk_unavailable"]) {
      net.answer = refusal(502, code);
      expect(await deleteAccount({ plan: null, lang: "de" }), code).toBe("notNow");
    }
    // Not our server's own answer: it may have begun.
    net.answer = () => new Response("<html>502 Bad Gateway</html>", { status: 502 });
    expect(await deleteAccount({ plan: null, lang: "de" })).toBe("noAnswer");
    net.answer = () => Promise.reject(new TypeError("Failed to fetch"));
    expect(await deleteAccount({ plan: null, lang: "de" })).toBe("noAnswer");
    for (const [status, code] of [[401, "auth_required"], [409, "not_deletable"], [500, "internal_error"]] as const) {
      net.answer = refusal(status, code);
      expect(await deleteAccount({ plan: null, lang: "de" }), code).toBe("failed");
    }
  });

  it("knows the server's codes by their names", () => {
    for (const code of ["account_deleted", "plan_running", "bad_gateway", "clerk_unavailable"]) expect(codes.protocol, code).toContain(code);
  });
});

const contract = (more: Partial<Contract> = {}) =>
  ({ active_at: "2026-12-15T09:14:00Z", ends_at: null, next_payment_at: "2027-01-15T09:12:00Z", withdraw: [], ...more }) as Contract;

describe("the plan that ends with it, as the account's page knows it", () => {
  it("runs to the end of the paid month if it is cancelled instead, or has been", () => {
    expect(runningPlan(null)).toBeNull();
    expect(runningPlan(undefined)).toBeNull();
    expect(runningPlan(contract())).toEqual({ started: true, ends_at: "2027-01-15T09:12:00Z", cancelled: false, unpaid: false, withdraw: false, withdraw_until: null });
    expect(runningPlan(contract({ ends_at: "2027-02-15T09:12:00Z", next_payment_at: "2027-01-15T09:12:00Z" }))).toMatchObject({
      ends_at: "2027-02-15T09:12:00Z",
      cancelled: true,
    });
    // A payment is open: nobody knows the day.
    expect(runningPlan(contract({ next_payment_at: null }))?.ends_at).toBeNull();
    expect(runningPlan(contract({ next_payment_at: null, status: "unpaid" }))).toMatchObject({ unpaid: true, ends_at: null });
  });

  it("hasn't started while its contract's e-mail isn't out: all of the money goes back then", () => {
    expect(runningPlan(contract({ active_at: null }))).toMatchObject({ started: false });
  });

  it("can be withdrawn until its last day, with a change until that one's", () => {
    const until = (...days: (string | null)[]) => runningPlan(contract({ withdraw: days.map((day, i) => ({ order_id: `o_${i}`, label: "", until: day })) }));
    expect(until("2026-12-29")).toMatchObject({ withdraw: true, withdraw_until: "2026-12-29" });
    expect(until("2027-01-04", "2026-12-29")).toMatchObject({ withdraw_until: "2027-01-04" });
    expect(until(null)).toMatchObject({ withdraw: true, withdraw_until: null });
  });

  it("not until the last day of a change that hasn't begun: that one gives nothing back for the plan", () => {
    const booked = contract({
      change: { order_id: "o_1", plan: "starter", plan_name: "Starter", amount: 1199, starts_at: "2027-01-15T09:12:00Z", minutes: 90 },
      withdraw: [
        { order_id: "o_1", label: "", until: "2027-01-07" },
        { order_id: "o_0", label: "", until: "2027-01-04" },
      ],
    });
    expect(runningPlan(booked)).toMatchObject({ withdraw: true, withdraw_until: "2027-01-04" });
    expect(runningPlan({ ...booked, withdraw: booked.withdraw.slice(0, 1) })).toMatchObject({ withdraw: false, withdraw_until: null });
  });

  it("names that day as long as it is still to come; the morning after there is time until noon, and no day", () => {
    const last = { started: true, ends_at: null, cancelled: false, unpaid: false, withdraw: true, withdraw_until: "2026-12-29" };
    expect(dayToWithdraw(last, "2026-12-29")).toBe("2026-12-29");
    expect(dayToWithdraw(last, "2026-12-30")).toBeNull();
    expect(dayToWithdraw({ ...last, withdraw_until: null }, "2026-12-30")).toBeNull();
  });
});

describe("the closed beta: only we let the address in again", () => {
  const me = (access: Me["access"], billing = false) => ({ auth_enabled: true, access, billing: { enabled: billing, enforce: false } }) as Me;
  it("is said to whom the beta let in, and to nobody else", () => {
    expect(losesBeta(me({ gate: "on", can_process: true, sources: ["beta"] }))).toBe(true);
    // Not approved: they don't get in now, either.
    expect(losesBeta(me({ gate: "on", can_process: false, sources: [] }))).toBe(false);
    // Everybody gets in.
    expect(losesBeta(me({ gate: "off", can_process: true, sources: ["beta"] }))).toBe(false);
    // They can buy a plan.
    expect(losesBeta(me({ gate: "on", can_process: true, sources: ["beta"] }, true))).toBe(false);
  });
});
