import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api";
import { ownRefusal, Refusal, type RefusalParams } from "@/lib/selling/ask";
import { BLOCKED } from "@/lib/selling/types";
import { afterClick, insteadOf, type Instead } from "./refusals";

const refusal = (status: number, code: string, params: RefusalParams = {}) =>
  new Refusal(new ApiError(status, code, { detail: code, code, params }));

describe("instead of the order page", () => {
  it.each<[Refusal, Instead]>([
    [refusal(404, "billing_disabled"), { kind: "off" }],
    [refusal(400, "unknown_plan"), { kind: "go", to: "/pricing" }],
    [refusal(409, "no_contract"), { kind: "go", to: "/pricing" }],
    [refusal(409, "same_plan"), { kind: "go", to: "/app/account" }],
    [refusal(409, "already_subscribed", { portal_url: "https://example.com" }), { kind: "haveOne" }],
    [refusal(503, "sale_closed", { reason: "paused" }), { kind: "closed" }],
    [refusal(403, "test_mode_testers_only"), { kind: "closed" }],
    [refusal(409, "order_pause", { until: "2027-01-31T09:00:00Z" }), { kind: "pause", until: "2027-01-31T09:00:00Z" }],
    ...BLOCKED.map((reason): [Refusal, Instead] => [refusal(409, "change_blocked", { reason }), { kind: "blocked", reason }]),
  ])("%s", (e, what) => {
    expect(insteadOf(e)).toEqual(what);
  });

  it("whatever else there is: it couldn't be opened, and can be tried again", () => {
    for (const e of [
      ownRefusal("connection_lost"),
      refusal(502, "change_failed"),
      refusal(401, "auth_required"),
      // A newer server than this page.
      refusal(409, "change_blocked", { reason: "something_new" }),
      refusal(409, "order_pause"),
      new Error("a bug"),
    ]) {
      expect(insteadOf(e)).toEqual({ kind: "failed", error: e });
    }
  });
});

describe("a click that is no order", () => {
  it("looks again when the page isn't the one that can be ordered from", () => {
    for (const code of ["texts_changed", "sale_closed", "already_subscribed", "billing_disabled", "same_plan"]) {
      expect(afterClick(refusal(409, code))).toEqual({ kind: "changed" });
    }
    expect(afterClick(refusal(409, "change_blocked", { reason: "ending" }))).toEqual({ kind: "changed" });
  });

  it("names the tick that is missing", () => {
    expect(afterClick(refusal(400, "tick_missing", { tick: "exports" }))).toEqual({ kind: "tick", tick: "exports" });
  });

  it("is over at the server or can be sent again as it was", () => {
    const anew = (code: string) => {
      const what = afterClick(refusal(409, code));
      return what.kind === "say" && [what.key, what.anew];
    };
    // The server answers the same token with the same failure for ever.
    expect(anew("checkout_failed")).toEqual(["failed", true]);
    expect(anew("change_failed")).toEqual(["changeFailed", true]);
    expect(anew("order_ended")).toEqual(["ended", true]);
    // Nothing came of the token yet, or the first tap is still at it.
    expect(anew("order_busy")).toEqual(["busy", false]);
    expect(anew("email_missing")).toEqual(["emailMissing", false]);
    expect(anew("too_many_requests")).toEqual(["tooMany", false]);
  });

  it("nobody knows what came of it: that is said, and the same click can be sent again", () => {
    for (const e of [
      ownRefusal("connection_lost"),
      new Refusal(new ApiError(502, "Bad gateway")),
      refusal(500, "server_error"),
      refusal(503, "service_unavailable"),
      new Error("a bug"),
    ]) {
      expect(afterClick(e)).toEqual({ kind: "say", key: "unsure", anew: false });
    }
    // The server said no before it looked at the order.
    const signedOut = refusal(401, "auth_required");
    expect(afterClick(signedOut)).toEqual({ kind: "error", error: signedOut });
  });
});
