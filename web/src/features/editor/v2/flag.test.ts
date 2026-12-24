import { afterEach, describe, expect, it, vi } from "vitest";

const KEY = "cleocuts.editor.version.v1";

/** readChoice() for a build with NEXT_PUBLIC_EDITOR_V2=mode, at ?search, in a
 *  tab that chose `stored` before. */
async function choice(mode: string | undefined, search: string, stored: string | null = null) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_EDITOR_V2", mode);
  const tab = new Map<string, string>(stored ? [[KEY, stored]] : []);
  vi.stubGlobal("window", { location: { search } });
  vi.stubGlobal("sessionStorage", {
    getItem: (k: string) => tab.get(k) ?? null,
    setItem: (k: string, v: string) => void tab.set(k, v),
  });
  const { readChoice } = await import("./flag");
  return { on: readChoice(), stored: tab.get(KEY) ?? null };
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("editor v2 flag", () => {
  it('"off": v1, and ?editor=v2 does nothing', async () => {
    expect(await choice("off", "?editor=v2")).toEqual({ on: false, stored: null });
  });

  it('unset (the default): like "1", v2 unless this tab chose v1', async () => {
    expect((await choice(undefined, "")).on).toBe(true);
    expect((await choice("", "")).on).toBe(true);
    expect(await choice(undefined, "?editor=v1")).toEqual({ on: false, stored: "v1" });
    expect((await choice(undefined, "", "v1")).on).toBe(false);
    expect(await choice(undefined, "?editor=v2", "v1")).toEqual({ on: true, stored: "v2" });
  });

  it('"1": v2 unless this tab chose v1', async () => {
    expect((await choice("1", "")).on).toBe(true);
    expect(await choice("1", "?editor=v1")).toEqual({ on: false, stored: "v1" });
    expect((await choice("1", "", "v1")).on).toBe(false);
  });

  it('any other value counts as "off"', async () => {
    expect(await choice("0", "?editor=v2")).toEqual({ on: false, stored: null });
  });

  it('"optin": v1 unless this tab opted in with ?editor=v2', async () => {
    expect((await choice("optin", "")).on).toBe(false);
    expect(await choice("optin", "?editor=v2")).toEqual({ on: true, stored: "v2" });
    expect((await choice("optin", "", "v2")).on).toBe(true);
    expect(await choice("optin", "?editor=v1", "v2")).toEqual({ on: false, stored: "v1" });
  });

  it("the browser keeps nothing of it: another tab, or the next visit, has the build's own", async () => {
    const kept = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => void kept.set(k, v),
    });
    expect((await choice(undefined, "?editor=v1")).on).toBe(false);
    expect(kept.size).toBe(0);
    kept.set(KEY, "v1"); // (as builds before kept it)
    expect((await choice(undefined, "")).on).toBe(true);
  });
});
