// The one-shot marks between the editor and the Vorschau (nav.ts): the
// refine mark (the editor's back) and the hand-off after the editor's
// export (the Vorschau's prefetch, announcement and focus). vitest runs
// in node: sessionStorage is a stub here.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearJustExported, clearRefine, isJustExported, isRefine, JUST_EXPORTED_KEY, markJustExported, markRefine } from "./nav";

function memoryStorage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() {
      return m.size;
    },
    clear: () => m.clear(),
    getItem: (k) => m.get(k) ?? null,
    key: (i) => [...m.keys()][i] ?? null,
    removeItem: (k) => void m.delete(k),
    setItem: (k, v) => void m.set(k, String(v)),
  };
}

beforeEach(() => {
  vi.stubGlobal("sessionStorage", memoryStorage());
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the editor's hand-off after an export", () => {
  it("is there as often as the screen is drawn, until it is shown", () => {
    markJustExported("a");
    expect(sessionStorage.getItem(JUST_EXPORTED_KEY)).toBe("a");
    expect(isJustExported("a")).toBe(true);
    expect(isJustExported("a")).toBe(true); // (the first draft was dropped)
    clearJustExported();
    expect(isJustExported("a")).toBe(false);
  });

  it("another job's Vorschau doesn't get it, and clears it", () => {
    markJustExported("a");
    expect(isJustExported("b")).toBe(false);
    clearJustExported();
    expect(isJustExported("a")).toBe(false);
  });

  it("nothing marked: false", () => {
    expect(isJustExported("a")).toBe(false);
  });

  it("blocked storage: nothing marked, nothing thrown", () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.stubGlobal("sessionStorage", { getItem: blocked, setItem: blocked, removeItem: blocked });
    expect(() => markJustExported("a")).not.toThrow();
    expect(isJustExported("a")).toBe(false);
    expect(clearJustExported).not.toThrow();
  });

  it("is its own mark: the refine mark neither is it nor clears it", () => {
    markRefine("a");
    expect(isJustExported("a")).toBe(false);
    markJustExported("a");
    expect(isRefine("a")).toBe(true);
    clearRefine();
    expect([isRefine("a"), isJustExported("a")]).toEqual([false, true]);
  });
});
