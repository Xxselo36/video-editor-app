import { describe, expect, it } from "vitest";
import { CHUNK_RETRY_SCRIPT } from "./chunkScripts";

type Listener = (e: { target: El }) => void;
type El = {
  tagName: string;
  src: string;
  parentNode: Head | null;
  listeners: Listener[];
  onerror: (() => void) | null;
  onload: (() => void) | null;
  addEventListener: (type: string, fn: Listener) => void;
};
type Head = { children: El[]; removeChild: (el: El) => void; appendChild: (el: El) => void };

const CHUNK = "https://cleocuts.test/_next/static/chunks/2sumrvgio5zfb.js";

/** A page's document, enough of it for the script and a loader like
 *  Turbopack's: scripts in <head>, and the window's capturing "error"
 *  listeners (a resource's error reaches them before its own). */
function browser({ withScript }: { withScript: boolean }) {
  const capture: Listener[] = [];
  const head: Head = {
    children: [],
    removeChild(el) {
      this.children = this.children.filter((c) => c !== el);
      el.parentNode = null;
    },
    appendChild(el) {
      this.children.push(el);
      el.parentNode = this;
      onAppend(el);
    },
  };
  let onAppend: (el: El) => void = () => {};
  const element = (tagName: string, src = ""): El => {
    const el: El = {
      tagName,
      src,
      parentNode: null,
      listeners: [],
      onerror: null,
      onload: null,
      addEventListener(type, fn) {
        if (type === "error") this.listeners.push(fn);
      },
    };
    return el;
  };
  const win = {
    addEventListener(type: string, fn: Listener, useCapture?: boolean) {
      if (type === "error" && useCapture) capture.push(fn);
    },
  };
  if (withScript) new Function("addEventListener", CHUNK_RETRY_SCRIPT)(win.addEventListener);
  return {
    head,
    element,
    /** A tag of the page's HTML. */
    tag(tagName: string, src: string): El {
      const el = element(tagName, src);
      head.appendChild(el);
      return el;
    },
    /** The resource failed: capture on the window, then the element's own
     *  listeners (the path is fixed when the event starts). */
    fail(el: El) {
      const own = [...el.listeners, ...(el.onerror ? [el.onerror] : [])];
      for (const fn of capture) fn({ target: el });
      for (const fn of own) fn({ target: el });
    },
    /** What the network answers for a script the loader adds. */
    onAppend(fn: (el: El) => void) {
      onAppend = fn;
    },
    /** Turbopack's loadChunkCached for a script (next 16.2): a tag of
     *  the page for this chunk gets an error listener, else a script of
     *  its own with onerror. Settles "failed", or stays "pending". */
    load(src: string): { state: () => "pending" | "failed" | "loaded"; loaded: () => void } {
      let state: "pending" | "failed" | "loaded" = "pending";
      const tags = head.children.filter((c) => c.tagName === "SCRIPT" && c.src === src);
      if (tags.length > 0) {
        for (const t of tags) t.addEventListener("error", () => (state = "failed"));
      } else {
        const s = element("SCRIPT", src);
        s.onerror = () => (state = "failed");
        head.appendChild(s);
      }
      return { state: () => state, loaded: () => (state = "loaded") };
    },
  };
}

describe("CHUNK_RETRY_SCRIPT (a chunk that failed before the runtime waited for it)", () => {
  it("is what stops a page from loading for ever: without it, an early 404 is never seen", () => {
    const b = browser({ withScript: false });
    b.fail(b.tag("SCRIPT", CHUNK));
    expect(b.load(CHUNK).state()).toBe("pending");
  });

  it("takes the failed chunk's tag out: the runtime's own script fails again, and it sees that", () => {
    const b = browser({ withScript: true });
    b.onAppend((el) => b.fail(el)); // a broken deploy: 404 again
    const tag = b.tag("SCRIPT", CHUNK);
    b.fail(tag);
    expect(b.head.children).not.toContain(tag);
    expect(b.load(CHUNK).state()).toBe("failed");
  });

  it("lets a chunk that failed only once (a flaky network) load the second time", () => {
    const b = browser({ withScript: true });
    b.fail(b.tag("SCRIPT", CHUNK));
    const added: El[] = [];
    b.onAppend((el) => added.push(el));
    const load = b.load(CHUNK);
    expect(added.map((el) => el.src)).toEqual([CHUNK]);
    load.loaded();
    expect(load.state()).toBe("loaded");
  });

  it("still lets a load that already waits see the failure (no second request)", () => {
    const b = browser({ withScript: true });
    const tag = b.tag("SCRIPT", CHUNK);
    const added: El[] = [];
    b.onAppend((el) => added.push(el));
    const load = b.load(CHUNK);
    b.fail(tag);
    expect(load.state()).toBe("failed");
    expect(added).toEqual([]);
  });

  it("leaves every other failed resource alone", () => {
    const b = browser({ withScript: true });
    const other = b.tag("SCRIPT", "https://cdn.example/analytics.js");
    const img = b.tag("IMG", "https://cleocuts.test/_next/static/chunks/x.png");
    const css = b.tag("LINK", "");
    b.fail(other);
    b.fail(img);
    b.fail(css);
    expect(b.head.children).toEqual([other, img, css]);
  });

  it("never throws into the page", () => {
    expect(() =>
      new Function("addEventListener", CHUNK_RETRY_SCRIPT)(() => {
        throw new Error("blocked");
      }),
    ).not.toThrow();
    const b = browser({ withScript: true });
    const detached = b.element("SCRIPT", CHUNK);
    expect(() => b.fail(detached)).not.toThrow();
  });
});
