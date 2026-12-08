// A chunk of an older build: the error boundaries reload into the new
// version, once per 30 s.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CHUNK_RELOAD_KEY, isChunkLoadError, reloadForNewVersion, reloadsFor } from "./chunkReload";

function chunkError(): Error {
  // As Turbopack's runtime throws it.
  const e = new Error("Failed to load chunk /_next/static/chunks/2wtizf8hgu46w.js from module 33036");
  e.name = "ChunkLoadError";
  return e;
}

describe("isChunkLoadError", () => {
  it("knows Turbopack's, webpack's and the browsers' words", () => {
    expect(isChunkLoadError(chunkError())).toBe(true);
    expect(isChunkLoadError(new Error("Loading chunk 123 failed."))).toBe(true);
    expect(isChunkLoadError(new Error("Loading CSS chunk app/page failed."))).toBe(true);
    expect(isChunkLoadError(new TypeError("Importing a module script failed."))).toBe(true);
    expect(isChunkLoadError(new TypeError("Failed to fetch dynamically imported module: https://x/a.js"))).toBe(true);
    expect(isChunkLoadError(new TypeError("error loading dynamically imported module"))).toBe(true);
  });

  it("not other errors", () => {
    expect(isChunkLoadError(new TypeError("Cannot read properties of undefined (reading 'id')"))).toBe(false);
    expect(isChunkLoadError(new Error("Failed to fetch"))).toBe(false);
    expect(isChunkLoadError(null)).toBe(false);
    expect(isChunkLoadError("ChunkLoadError")).toBe(false);
  });
});

describe("reloadsFor", () => {
  let store: Map<string, string>;
  const reload = vi.fn();
  beforeEach(() => {
    store = new Map();
    vi.stubGlobal("window", { location: { reload } });
    vi.stubGlobal("sessionStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    reload.mockReset();
  });

  it("a chunk error reloads; another error doesn't", () => {
    expect(reloadsFor(chunkError(), 1_000_000)).toBe(true);
    expect(reloadsFor(new Error("boom"), 1_000_000)).toBe(false);
  });

  it("once per 30 s: a chunk that fails again right after the reload shows the error page", () => {
    reloadForNewVersion(1_000_000);
    expect(reload).toHaveBeenCalledTimes(1);
    expect(store.get(CHUNK_RELOAD_KEY)).toBe("1000000");
    expect(reloadsFor(chunkError(), 1_000_000 + 5_000)).toBe(false);
    expect(reloadsFor(chunkError(), 1_000_000 + 29_999)).toBe(false);
    expect(reloadsFor(chunkError(), 1_000_000 + 30_000)).toBe(true);
  });

  it("no sessionStorage (blocked): no reload, no loop", () => {
    vi.stubGlobal("sessionStorage", {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("SecurityError");
      },
    });
    expect(reloadsFor(chunkError(), 1_000_000)).toBe(false);
    reloadForNewVersion(1_000_000);
    expect(reload).not.toHaveBeenCalled();
  });

  it("on the server: never", () => {
    vi.stubGlobal("window", undefined);
    expect(reloadsFor(chunkError(), 1_000_000)).toBe(false);
  });
});
