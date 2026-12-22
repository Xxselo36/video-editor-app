import { describe, expect, it } from "vitest";
import codes from "@/lib/errorCodes.json";
import { failureName, sortFailures } from "./failures";
import { de, en } from "./messages";
import type { FailureGroup } from "./types";

const group = (code: string, fault: FailureGroup["fault"], count = 1): FailureGroup => ({
  code,
  kind: "analysis",
  fault,
  count,
  last_at: null,
  last_owner: null,
});

describe("why a video failed", () => {
  it("has words for every reason of our own error codes that a video fails for", () => {
    // The codes a request is refused with before there is a video, or that
    // say nothing failed (backend/errors.py): never in the list.
    const elsewhere = new Set([
      "already_rendering", "auth_required", "beta_full_today", "doc_not_ready", "export_limit", "not_in_review", "render_limit", "stale_rev", "too_many_active_jobs", "too_many_renders",
    ]);
    // What failed is all these say.
    const plain = new Set(["processing_failed", "render_failed"]);
    for (const code of codes.errors.filter((c) => !elsewhere.has(c))) {
      const { key, code: shown } = failureName({ code, kind: "analysis" });
      expect(shown, code).toBeNull();
      expect(key === "f.analysis", code).toBe(plain.has(code));
      expect(en[key] && de[key], code).toBeTruthy();
    }
  });

  it("knows Modal's and the queue's reasons too", () => {
    for (const code of ["provider:groq", "provider:anthropic_spend", "provider_hold", "modal_failed", "analyze_timeout", "analyze_stalled", "attempts_exhausted", "interrupted"])
      expect(failureName({ code, kind: "analysis" }).code, code).toBeNull();
  });

  it("names one it doesn't know by what failed, with its code", () => {
    expect(failureName({ code: "brand_new", kind: "render" })).toEqual({ key: "f.export", code: "brand_new" });
    expect(failureName({ code: "constructor", kind: "analysis" })).toEqual({ key: "f.analysis", code: "constructor" });
    expect(failureName({ code: "unknown", kind: "render" })).toEqual({ key: "f.export", code: null });
  });
});

describe("the order of the reasons", () => {
  it("is ours first, then the file's, then the account's, each as the server sorts them", () => {
    const sorted = sortFailures([
      group("no_speech", "file", 9),
      group("quota_exceeded", "account", 5),
      group("render_timeout", "ours", 3),
      group("no_audio", "file", 2),
      group("modal_failed", "ours", 1),
    ]);
    expect(sorted.map((g) => g.code)).toEqual(["render_timeout", "modal_failed", "no_speech", "no_audio", "quota_exceeded"]);
  });
});
