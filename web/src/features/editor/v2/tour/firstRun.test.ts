// The editor tour's flag (firstRun.ts) and Einstellungen' "Einführung
// wiederholen": the reset makes the next editor open the first one again.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryStorage } from "@/features/jobs/test-storage";
import { TOUR_KEY, isFirstOpen, resetTour } from "./firstRun";

const storage = new MemoryStorage();

beforeEach(() => {
  storage.clear();
  vi.stubGlobal("localStorage", storage);
});
afterEach(() => vi.unstubAllGlobals());

describe("the tour's flag", () => {
  it("no flag: the next open shows the tour; seen: it doesn't", () => {
    expect(isFirstOpen()).toBe(true);
    storage.setItem(TOUR_KEY, String(Date.now()));
    expect(isFirstOpen()).toBe(false);
  });

  it("reset: the flag goes, the next open shows the tour again; other keys stay", () => {
    storage.setItem(TOUR_KEY, "1733000000000");
    storage.setItem("cleocuts.lang", "de");
    expect(resetTour()).toBe(true);
    expect(storage.getItem(TOUR_KEY)).toBeNull();
    expect(isFirstOpen()).toBe(true);
    expect(storage.getItem("cleocuts.lang")).toBe("de");
    // Already reset (or never seen): still true, nothing else changes.
    expect(resetTour()).toBe(true);
  });

  it("storage blocked: no tour at all, and the reset says it can't", () => {
    vi.stubGlobal("localStorage", {
      getItem: () => {
        throw new DOMException("blocked", "SecurityError");
      },
      removeItem: () => {
        throw new DOMException("blocked", "SecurityError");
      },
    });
    expect(isFirstOpen()).toBe(false);
    expect(resetTour()).toBe(false);
  });
});
