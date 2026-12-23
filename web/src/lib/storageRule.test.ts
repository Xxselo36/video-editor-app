// GET /config's rules that name days (the storage rule): on, off, and not
// known yet, which names none.
import { describe, expect, it } from "vitest";
import { DEFAULT_CONFIG } from "./config";
import { storageRuleOf } from "./storageRule";

describe("storageRuleOf", () => {
  it("the server's two numbers", () => {
    expect(storageRuleOf({ ...DEFAULT_CONFIG, storage: { edit_days: 30, keep_days: 90 } })).toEqual({ edit: 30, keep: 90 });
    expect(storageRuleOf({ ...DEFAULT_CONFIG, storage: { edit_days: 14, keep_days: 14 } })).toEqual({ edit: 14, keep: 14 });
  });

  it("off, or a server from before it", () => {
    expect(storageRuleOf({ ...DEFAULT_CONFIG, storage: null })).toBeNull();
    expect(storageRuleOf(DEFAULT_CONFIG)).toBeNull();
  });
});
