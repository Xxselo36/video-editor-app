import { afterEach, describe, expect, it, vi } from "vitest";
import { nextStep } from "./PostSteps";
import { noteBigTry, readBigTry } from "./useShareFile";

describe("nextStep: which of the three has the violet button", () => {
  it("save, then copy, then post; no text to copy: straight to posting", () => {
    expect(nextStep({ saved: false, copied: false, hasText: true })).toBe(1);
    expect(nextStep({ saved: false, copied: true, hasText: true })).toBe(1);
    expect(nextStep({ saved: true, copied: false, hasText: true })).toBe(2);
    expect(nextStep({ saved: true, copied: true, hasText: true })).toBe(3);
    expect(nextStep({ saved: true, copied: false, hasText: false })).toBe(3);
  });
});

describe("a big file in the page's memory", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("is noted while held: only a page that went down with it finds the note", () => {
    const kept = new Map<string, string>();
    const on = new Map<string, () => void>();
    vi.stubGlobal("sessionStorage", {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => void kept.set(k, v),
      removeItem: (k: string) => void kept.delete(k),
    });
    vi.stubGlobal("window", {
      addEventListener: (type: string, f: () => void) => void on.set(type, f),
      removeEventListener: (type: string) => void on.delete(type),
    });
    // left or reloaded: pagehide takes the note back
    noteBigTry("job:1:primary");
    on.get("pagehide")!();
    expect(readBigTry()).toBeNull();
    // ended by iOS: no pagehide; read once
    noteBigTry("job:1:primary");
    expect(readBigTry()).toBe("job:1:primary");
    expect(readBigTry()).toBeNull();
  });
});
