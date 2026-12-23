// How a selling page hears a no: the server's code with its fields, or that
// there was no answer. The bodies are the server's own (backend/errors.py).
import { afterEach, describe, expect, it, vi } from "vitest";
import { translate, type TFn } from "@/i18n";
import codes from "@/lib/errorCodes.json";
import { describeError } from "@/lib/errors";
import { ask, newToken, ownRefusal, Refusal, refusedWith } from "./ask";

const tEn: TFn = (key, vars) => translate("en", key, vars);

/** The next answer of the server. */
function answers(status: number, body: unknown, headers: Record<string, string> = {}) {
  vi.stubGlobal("fetch", async () => new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers }));
}
/** A refusal as every route sends it. */
const no = (code: string, params: Record<string, unknown> = {}) => ({
  detail: Object.keys(params).length ? { code, ...params } : code,
  code,
  params,
});
const refusal = async (): Promise<Refusal> => {
  const e = await ask("/billing/orders").then(
    () => null,
    (x: unknown) => x,
  );
  expect(e).toBeInstanceOf(Refusal);
  return e as Refusal;
};

afterEach(() => vi.unstubAllGlobals());

describe("a refusal", () => {
  it("keeps its code and the fields that go with it", async () => {
    answers(400, no("tick_missing", { tick: "exports" }));
    expect(await refusal()).toMatchObject({ status: 400, code: "tick_missing", params: { tick: "exports" }, retryAfter: null });
    answers(409, no("change_blocked", { reason: "ending" }));
    expect((await refusal()).params.reason).toBe("ending");
    answers(409, no("order_pause", { until: "2027-01-22T09:12:00Z" }));
    expect((await refusal()).params.until).toBe("2027-01-22T09:12:00Z");
    answers(400, no("invalid_payload", { field: "end", min: "2026-12-23", max: "2031-12-23" }));
    expect((await refusal()).params).toEqual({ field: "end", min: "2026-12-23", max: "2031-12-23" });
    answers(409, no("same_plan"));
    expect(await refusal()).toMatchObject({ code: "same_plan", params: {} });
  });

  it("says when it goes again", async () => {
    answers(429, no("too_many_requests"), { "Retry-After": "3600" });
    expect(await refusal()).toMatchObject({ code: "too_many_requests", retryAfter: 3600 });
  });

  it("has a code without an answer, and for one that isn't the server's", async () => {
    vi.stubGlobal("fetch", async () => {
      throw new TypeError("Failed to fetch");
    });
    expect(await refusal()).toMatchObject({ status: 0, code: "connection_lost" });
    answers(502, "<html>Bad gateway</html>");
    expect(await refusal()).toMatchObject({ status: 502, code: "server_no_response" });
    answers(200, "{\"order\": ");
    expect(await refusal()).toMatchObject({ status: 0, code: "connection_lost" });
  });

  it("names no address of a portal session: messages reach the error reports", async () => {
    const portal_url = "https://billing.stripe.com/p/session/secret";
    answers(409, no("already_subscribed", { portal_url }));
    const e = await refusal();
    expect(e.params.portal_url).toBe(portal_url);
    expect(String(e)).toBe("Refusal: 409: already_subscribed");
  });

  it("is asked for by its code, and worded by lib/errors where the page has no words", async () => {
    const e = ownRefusal("connection_lost");
    expect(refusedWith(e, "connection_lost")).toBe(true);
    expect(refusedWith(e, "texts_changed") || refusedWith(new Error("x"), "connection_lost")).toBe(false);
    expect(describeError(e, tEn)).toBe(tEn("app.errors.connection"));
    answers(503, no("sale_closed", { reason: "paused" }));
    expect(describeError(await refusal(), tEn)).toBe(tEn("app.errors.generic"));
  });
});

describe("the codes the pages have to word", () => {
  it("are codes the server knows", () => {
    // (exported from backend/errors.py; the routes' docstrings say which
    // answer comes where)
    expect(codes.protocol).toEqual(
      expect.arrayContaining([
        "already_subscribed", "change_blocked", "change_failed", "checkout_failed", "email_missing", "file_mismatch",
        "invalid_payload", "no_contract", "no_order", "not_available", "order_busy", "order_ended", "order_pause",
        "sale_closed", "same_plan", "test_mode_testers_only", "texts_changed", "tick_missing", "too_many_requests",
        "unknown_plan",
      ]),
    );
  });
});

describe("newToken", () => {
  it("is one the server takes, another one each time", () => {
    const tokens = Array.from({ length: 50 }, newToken);
    for (const t of tokens) expect(t).toMatch(/^[A-Za-z0-9_-]{16,64}$/);
    expect(new Set(tokens).size).toBe(50);
  });
});
