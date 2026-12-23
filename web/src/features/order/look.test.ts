import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import type { Me } from "@/lib/account";
import { ownRefusal, Refusal, type RefusalParams } from "@/lib/selling/ask";
import type { Order, OrderPage } from "@/lib/selling/types";

const server = vi.hoisted(() => ({ currentOrder: vi.fn(), getOrderPage: vi.fn(), getChangePage: vi.fn(), refreshMe: vi.fn() }));
vi.mock("@/lib/selling/orders", () => server);
vi.mock("@/lib/account", async (real) => ({ ...(await real<typeof import("@/lib/account")>()), refreshMe: server.refreshMe }));
const { look } = await import("./look");

const PAGE = { kind: "new", plan: "pro", version: "v1" } as OrderPage;
const refusal = (code: string, params: RefusalParams = {}) => new Refusal(new ApiError(409, code, { code, params }));
const order = (state: Order["state"], more: Partial<Order> = {}) =>
  ({ id: "o_1", kind: "new", plan: "pro", state, texts: state === "open" ? {} : null, ...more }) as Order;
const account = (me: Partial<Me>) => server.refreshMe.mockResolvedValue({ auth_enabled: true, contract: null, order: null, ...me } as Me);

beforeEach(() => {
  vi.resetAllMocks();
  server.currentOrder.mockResolvedValue(null);
  server.getOrderPage.mockResolvedValue(PAGE);
  server.getChangePage.mockResolvedValue(PAGE);
  account({});
});

describe("the order page of a plan", () => {
  it("is the server's", async () => {
    expect(await look("pro", false)).toEqual({ kind: "page", page: PAGE });
    expect(server.getOrderPage).toHaveBeenCalledWith("pro");
  });

  it("is the order that waits for its payment, when it is of this plan", async () => {
    const open = order("open");
    server.currentOrder.mockResolvedValue(open);
    expect(await look("pro", false)).toEqual({ kind: "open", order: open });
    // Another plan takes its place.
    expect(await look("studio", false)).toEqual({ kind: "page", page: PAGE });
    expect(await look(null, false)).toEqual({ kind: "open", order: open });
  });

  it("leads to the account once it is paid", async () => {
    for (const settled of [order("paid"), order("done"), order("open", { texts: null })]) {
      server.currentOrder.mockResolvedValue(settled);
      expect(await look("pro", false)).toEqual({ kind: "go", to: "/app/account" });
    }
    server.currentOrder.mockResolvedValue(order("closed"));
    expect(await look("pro", false)).toEqual({ kind: "page", page: PAGE });
  });

  it("doesn't need to know of an order", async () => {
    server.currentOrder.mockRejectedValue(ownRefusal("connection_lost"));
    expect(await look("pro", false)).toEqual({ kind: "page", page: PAGE });
    expect(await look(null, false)).toMatchObject({ kind: "failed" });
  });

  it("without a plan and without an order there is only the choice", async () => {
    expect(await look(null, false)).toEqual({ kind: "go", to: "/pricing" });
    expect(server.getOrderPage).not.toHaveBeenCalled();
  });

  it("is a change for whoever has a contract, also one bought a moment ago", async () => {
    server.getOrderPage.mockRejectedValue(refusal("already_subscribed"));
    expect(await look("studio", false)).toEqual({ kind: "haveOne" });
    account({ contract: { plan: "pro" } as Me["contract"] });
    expect(await look("studio", false)).toEqual({ kind: "go", to: "/app/account/plan?plan=studio" });
  });
});

describe("the page of a change", () => {
  it("is the server's", async () => {
    expect(await look("studio", true)).toEqual({ kind: "page", page: PAGE });
    expect(server.getChangePage).toHaveBeenCalledWith("studio");
    expect(server.currentOrder).not.toHaveBeenCalled();
  });

  it("says why not with what the account is now", async () => {
    server.getChangePage.mockRejectedValue(refusal("change_blocked", { reason: "ending" }));
    expect(await look("studio", true)).toEqual({ kind: "blocked", reason: "ending" });
    expect(server.refreshMe).toHaveBeenCalledOnce();
  });

  it("leads to the account when it is this change that isn't finished", async () => {
    server.getChangePage.mockRejectedValue(refusal("change_blocked", { reason: "pending" }));
    account({ order: order("open", { kind: "upgrade", plan: "studio" }) });
    expect(await look("studio", true)).toEqual({ kind: "go", to: "/app/account" });
    expect(await look("starter", true)).toEqual({ kind: "blocked", reason: "pending" });
  });
});
