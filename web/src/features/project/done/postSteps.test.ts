import { afterEach, describe, expect, it, vi } from "vitest";
import { nextStep } from "./PostSteps";
import { noteTry, wentDownWith } from "./useShareFile";

describe("nextStep: which of the three has the violet button", () => {
  it("save, then copy, then post; no text to copy: straight to posting", () => {
    expect(nextStep({ saved: false, copied: false, hasText: true })).toBe(1);
    expect(nextStep({ saved: false, copied: true, hasText: true })).toBe(1);
    expect(nextStep({ saved: true, copied: false, hasText: true })).toBe(2);
    expect(nextStep({ saved: true, copied: true, hasText: true })).toBe(3);
    expect(nextStep({ saved: true, copied: false, hasText: false })).toBe(3);
  });
});

describe("the note of a share the page went down with", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("stays only when nothing took it back: no outcome, no pagehide", () => {
    const kept = new Map<string, string>();
    const on = new Map<string, () => void>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => void kept.set(k, v),
      removeItem: (k: string) => void kept.delete(k),
    });
    vi.stubGlobal("window", {
      addEventListener: (type: string, f: () => void) => void on.set(type, f),
      removeEventListener: (type: string) => on.delete(type),
    });
    // the sheet closed
    noteTry("job:1:primary")();
    expect(wentDownWith()).toBeNull();
    // left or reloaded meanwhile
    noteTry("job:1:primary");
    on.get("pagehide")!();
    expect(wentDownWith()).toBeNull();
    // the page went down: found again and again, not used up by reading
    noteTry("job:1:primary");
    expect(wentDownWith()).toBe("job:1:primary");
    expect(wentDownWith()).toBe("job:1:primary");
  });
});
