// The one-shot marks between the editor and the Vorschau (nav.ts): the
// refine mark (the editor's back) and the hand-off after the editor's
// export (the Vorschau's prefetch, announcement and focus). vitest runs
// in node: sessionStorage is a stub here.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { JUST_EXPORTED_KEY, markJustExported, markRefine, takeJustExported, takeRefine } from "./nav";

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
  it("is taken once, for the job it was marked for", () => {
    markJustExported("a");
    expect(sessionStorage.getItem(JUST_EXPORTED_KEY)).toBe("a");
    expect(takeJustExported("a")).toBe(true);
    expect(takeJustExported("a")).toBe(false);
  });

  it("another job's Vorschau doesn't get it, and clears it", () => {
    markJustExported("a");
    expect(takeJustExported("b")).toBe(false);
    expect(takeJustExported("a")).toBe(false);
  });

  it("nothing marked: false", () => {
    expect(takeJustExported("a")).toBe(false);
  });

  it("blocked storage: nothing marked, nothing taken, nothing thrown", () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.stubGlobal("sessionStorage", { getItem: blocked, setItem: blocked, removeItem: blocked });
    expect(() => markJustExported("a")).not.toThrow();
    expect(takeJustExported("a")).toBe(false);
  });

  it("is its own mark: the refine mark neither takes nor clears it", () => {
    markRefine("a");
    markJustExported("a");
    expect(takeRefine("a")).toBe(true);
    expect(takeJustExported("a")).toBe(true);
  });
});
