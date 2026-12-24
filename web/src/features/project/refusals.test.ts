// An export or a reopen the server refused: what the page says, whether
// it offers another try, and whether it reads the project again.
import { beforeAll, describe, expect, it } from "vitest";
import { loadLang, translate, type TFn } from "@/i18n";
import { ApiError } from "@/lib/api";
import { exportRefusal, notInReview, refusedAsStale, refusedForGood } from "./refusals";

const tEn: TFn = (key, vars) => translate("en", key, vars);
const tDe: TFn = (key, vars) => translate("de", key, vars);

beforeAll(async () => {
  expect(await loadLang("de")).toBe(true);
});

describe("notInReview: what a 409 of POST /render says", () => {
  const e409 = (body: Record<string, unknown>) => new ApiError(409, body.detail, body);

  it("only the project's own state is \"already exporting\"; every other one is a refusal", () => {
    const status = "job not in review state (status=processing)";
    expect(notInReview(e409({ detail: status, code: "not_in_review", params: {} }))).toBe(true);
    expect(notInReview(e409({ detail: "already_rendering", code: "already_rendering", params: {} }))).toBe(true);
    expect(notInReview(e409({ detail: "export_limit", limit: 3, code: "export_limit", params: { limit: 3 } }))).toBe(false);
    expect(notInReview(e409({ detail: "media_unavailable", code: "media_unavailable", params: {} }))).toBe(false);
    expect(notInReview(new ApiError(410, "media_expired", { detail: "media_expired", code: "media_expired", params: {} }))).toBe(false);
  });
});

describe("why an export or a reopen was refused", () => {
  const refusal = (status: number, code: string, params: Record<string, unknown> = {}) =>
    new ApiError(status, code, { detail: code, code, params });

  it("none left: how many there were", () => {
    const e = refusal(409, "export_limit", { limit: 3 });
    expect(exportRefusal(e, tDe)).toBe("Alle 3 Exporte für dieses Video sind genutzt.");
    expect(exportRefusal(e, tEn)).toBe("All 3 exports for this video are used.");
    expect([refusedForGood(e), refusedAsStale(e)]).toEqual([true, true]);
  });

  it("its time to edit is over: it can't be edited any more, but it is not gone", () => {
    const e = refusal(410, "media_expired");
    expect(exportRefusal(e, tDe)).toBe("Dieses Projekt lässt sich nicht mehr bearbeiten. Lade das Video bitte erneut hoch.");
    expect([refusedForGood(e), refusedAsStale(e)]).toEqual([true, true]);
  });

  it("too long: the longest that goes, from the answer; the numbers here are still right", () => {
    const e = refusal(400, "timeline_too_long", { max_seconds: 4000 });
    expect(exportRefusal(e, tDe)).toBe("Dein Video ist zu lang für den Export. Es gehen bis zu 66\u00a0Min. Kürze es und exportiere noch einmal.");
    expect([refusedForGood(e), refusedAsStale(e)]).toEqual([true, false]);
  });

  it("deleted on another device in the same moment: it is gone, and another try changes nothing", () => {
    const e = refusal(404, "not_found");
    expect(exportRefusal(e, tDe)).toMatch(/^Dieses Projekt existiert auf dem Server nicht mehr/);
    expect([refusedForGood(e), refusedAsStale(e)]).toEqual([true, false]);
  });

  it("busy, a cap or offline: another try may work", () => {
    for (const e of [refusal(503, "server_busy"), refusal(429, "too_many_renders"), new TypeError("Failed to fetch")]) {
      expect([refusedForGood(e), refusedAsStale(e)]).toEqual([false, false]);
    }
  });
});
