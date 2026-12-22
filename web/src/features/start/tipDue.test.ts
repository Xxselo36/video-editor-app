// The filming tip above New video's card (./tipDue): once per device, and
// whose way to the camera's settings it shows.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { _resetTip, endTip, FILM_TIP_KEY, tipDue, tipPath } from "./tipDue";

let store: Map<string, string>;
beforeEach(() => {
  store = new Map();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
  });
  _resetTip();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("tipDue", () => {
  it("until “Got it” or the first video, then never again on this device", () => {
    expect(tipDue()).toBe(true);
    // Nothing is written by looking.
    expect(store.size).toBe(0);
    endTip(true);
    expect(tipDue()).toBe(false);
    expect([...store.keys()]).toEqual([FILM_TIP_KEY]);
    // The next visit.
    _resetTip();
    expect(tipDue()).toBe(false);
  });

  it("a file that isn't a video puts it away for this page only", () => {
    endTip(false);
    expect(tipDue()).toBe(false);
    expect(store.size).toBe(0);
    _resetTip();
    expect(tipDue()).toBe(true);
  });

  it("where storage is blocked: never, rather than with every visit", () => {
    const blocked = () => {
      throw new DOMException("denied", "SecurityError");
    };
    vi.stubGlobal("localStorage", { getItem: blocked, setItem: blocked });
    expect(tipDue()).toBe(false);
    expect(() => endTip(true)).not.toThrow();
    // Written to but full: over in this page all the same.
    _resetTip();
    vi.stubGlobal("localStorage", { getItem: () => null, setItem: blocked });
    expect(tipDue()).toBe(true);
    endTip(true);
    expect(tipDue()).toBe(false);
  });
});

describe("tipPath", () => {
  const path = (userAgent: string) => tipPath({ userAgent });
  const SAFARI = "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0";

  it("an iPhone gets its own way", () => {
    expect(path(`Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) ${SAFARI} Mobile/15E148 Safari/604.1`)).toBe("this");
    // Chrome on it, too.
    expect(path("Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/140.0.0.0 Mobile/15E148 Safari/604.1")).toBe("this");
  });

  it("a computer and an iPad say whose it is", () => {
    expect(path(`Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) ${SAFARI} Safari/605.1.15`)).toBe("iphone");
    expect(path("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")).toBe("iphone");
    expect(path(`Mozilla/5.0 (iPad; CPU OS 18_6 like Mac OS X) ${SAFARI} Mobile/15E148 Safari/604.1`)).toBe("iphone");
  });

  it("Android has another way with every maker: none", () => {
    expect(path("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36")).toBe("none");
    expect(path("Mozilla/5.0 (Linux; Android 13; SM-X200) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")).toBe("none");
    expect(tipPath(undefined)).toBe("none");
  });
});
