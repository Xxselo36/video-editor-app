// A multipart upload waits out a lost connection (the owner's iPhone,
// 2026-10: Safari in the background cuts or freezes the part requests).
// While the page lives the upload never stops for a transient failure:
// it pauses ("waiting for connection") and continues — at once on
// online / visible / pageshow / focus — from the next missing part with
// the File in memory, without a new init.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** "moved": the whole part goes out, then the connection drops; "500":
 *  R2 answers 500 after the whole body; "slow": ok after 1.5 s. */
type Plan = "ok" | "network" | "abort" | "hang" | "moved" | "403" | "500" | "slow";
/** Outcomes per part number, in order (then "ok"). */
const plans = new Map<number, Plan[]>();
const puts: [part: number, plan: Plan, url: string][] = [];
/** Part numbers, as their PUTs got an answer. */
const answers: number[] = [];
/** Parts whose next PUT is answered only once this settles. */
const holdPutOnce = new Map<number, Promise<void>>();
const api: string[] = [];
let completeFails = 0;
/** API calls (by name) whose next request never answers. */
const hangOnce = new Set<string>();
/** … whose next answer's body never ends. */
const hangBodyOnce = new Set<string>();
/** … whose next answer waits for this. */
const holdOnce = new Map<string, Promise<void>>();
let signs = 0;

vi.mock("@/lib/api", async (orig) => {
  const real = await orig<typeof import("@/lib/api")>();
  const json = (b: unknown, status = 200) =>
    new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
  return {
    ...real,
    apiFetch: vi.fn(async (path: string, init?: RequestInit) => {
      const name = path.split("/").pop()!;
      if (name === "telemetry") return json({});
      api.push(name);
      if (hangOnce.delete(name)) return new Promise<Response>(() => {});
      if (hangBodyOnce.delete(name)) return new Response(new ReadableStream({ start() {} }), { status: 200 });
      const hold = holdOnce.get(name);
      holdOnce.delete(name);
      if (hold) await hold;
      if (name === "init") {
        return json({
          ticket: "t1",
          storage_key: "uploads/k1",
          part_size: 10,
          parts_total: 3,
          parts: [1, 2, 3].map((n) => ({ part_number: n, url: `https://r2.test/k1?partNumber=${n}` })),
        });
      }
      if (name === "sign") {
        signs++;
        const body = JSON.parse(String(init?.body)) as { part_numbers: number[] };
        return json({
          parts: body.part_numbers.map((n) => ({ part_number: n, url: `https://r2.test/k1?partNumber=${n}&s=${signs}` })),
        });
      }
      if (name === "complete") {
        if (completeFails > 0) {
          completeFails--;
          throw new TypeError("Load failed");
        }
        return json({ ok: true });
      }
      return json({ detail: "unexpected" }, 500);
    }),
  };
});

class FakeXHR {
  upload: { onprogress?: (e: { loaded: number }) => void; onload?: () => void } = {};
  onload?: () => void;
  onerror?: () => void;
  onabort?: () => void;
  status = 0;
  private url = "";
  private pending = false;
  open(_method: string, url: string) {
    this.url = url;
  }
  abort() {
    if (!this.pending) return;
    this.pending = false;
    this.onabort?.();
  }
  send(body: Blob | ArrayBuffer) {
    // (A part goes as the bytes it was hashed from, or as its slice.)
    const size = body instanceof ArrayBuffer ? body.byteLength : body.size;
    const n = Number(new URL(this.url).searchParams.get("partNumber"));
    const plan = plans.get(n)?.shift() ?? "ok";
    puts.push([n, plan, this.url]);
    this.pending = true;
    const hold = holdPutOnce.get(n);
    holdPutOnce.delete(n);
    const answer = () => setTimeout(() => {
      if (!this.pending || plan === "hang") return;
      this.pending = false;
      answers.push(n);
      if (plan === "ok" || plan === "slow" || plan === "403" || plan === "500") {
        this.upload.onprogress?.({ loaded: size });
        this.status = plan === "403" ? 403 : plan === "500" ? 500 : 200;
        this.onload?.();
      } else if (plan === "moved") {
        this.upload.onprogress?.({ loaded: size });
        this.onerror?.();
      } else if (plan === "network") this.onerror?.();
      else this.onabort?.();
    }, plan === "slow" ? 1500 : 0);
    if (hold) void hold.then(answer);
    else answer();
  }
}

// One set of page listeners for the whole file (the uploader adds its
// own once).
const listeners = new Map<string, Set<() => void>>();
const target = {
  addEventListener: (ev: string, f: () => void) => {
    if (!listeners.has(ev)) listeners.set(ev, new Set());
    listeners.get(ev)!.add(f);
  },
  removeEventListener: (ev: string, f: () => void) => void listeners.get(ev)?.delete(f),
};
const fire = (ev: string) => listeners.get(ev)?.forEach((f) => f());
const nav = { userAgent: "Mozilla/5.0 (iPhone)", onLine: true };

beforeEach(async () => {
  plans.clear();
  puts.length = 0;
  answers.length = 0;
  holdPutOnce.clear();
  api.length = 0;
  completeFails = 0;
  hangOnce.clear();
  hangBodyOnce.clear();
  holdOnce.clear();
  signs = 0;
  nav.onLine = true;
  vi.stubGlobal("XMLHttpRequest", FakeXHR);
  vi.stubGlobal("window", target);
  vi.stubGlobal("document", { ...target, visibilityState: "visible" });
  vi.stubGlobal("navigator", nav);
  (await import("@/lib/uploadResume"))._useMemoryStoreForTests();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const file = () => new File([new Uint8Array(30).fill(7)], "clip.mp4", { type: "video/mp4" });
const tries = (n: number) => puts.filter(([p]) => p === n).length;

async function start(signal?: AbortSignal) {
  const { uploadResumable } = await import("@/lib/chunkedUpload");
  const paused: boolean[] = [];
  const p = uploadResumable({ file: file(), signal, onPaused: (on) => paused.push(on) });
  // (Never an unhandled rejection while a test waits for something else.)
  p.catch(() => {});
  return { p, paused };
}

describe("a part fails with a network error", () => {
  it("pauses, then continues on `online` / visible from the next part, without a new init", async () => {
    plans.set(2, ["network", "network"]);
    // Part 2's first answer comes once parts 1 and 3 are in. A part that
    // gets through wakes the other part's retry and ends "waiting" (the
    // backoff tests below): left to the order in which the two workers'
    // digests finish, those wakes moved part 2 on between two checks
    // here (its tries went from 1 to 3). Now only the page events do.
    let release!: () => void;
    holdPutOnce.set(2, new Promise<void>((r) => (release = r)));
    const { p, paused } = await start();
    await vi.waitFor(() => expect(answers).toEqual([1, 3]));
    release();
    await vi.waitFor(() => expect(answers).toEqual([1, 3, 2]));
    // The first retry waits its backoff (1 s) — or less: the connection is back.
    fire("online");
    await vi.waitFor(() => expect(tries(2)).toBe(2), { timeout: 500 });
    // Two in a row: "waiting for connection", until the page is back.
    await vi.waitFor(() => expect(paused).toEqual([true]));
    expect(tries(2)).toBe(2);
    // Back from the background (visibilityState is "visible"): at once,
    // not after the 3 s backoff.
    fire("visibilitychange");
    await vi.waitFor(() => expect(tries(2)).toBe(3), { timeout: 1500 });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    expect(paused).toEqual([true, false]);
    expect(api.filter((c) => c === "init")).toHaveLength(1);
    expect(api.filter((c) => c === "complete")).toHaveLength(1);
    // Part 1 was in already: never sent again; part 2 three times.
    expect(tries(1)).toBe(1);
    expect(tries(2)).toBe(3);
    expect(tries(3)).toBe(1);
  });

  it("offline: paused at once, and still never a failure", async () => {
    nav.onLine = false;
    // (Both workers' parts: nothing gets through.)
    plans.set(1, ["network", "network", "network", "network", "network", "network"]);
    plans.set(2, ["network"]);
    const { p, paused } = await start();
    await vi.waitFor(() => expect(paused).toEqual([true]));
    // More failures than the old 4 attempts: it keeps waiting.
    await vi.waitFor(() => {
      fire("focus");
      expect(tries(1)).toBe(7);
    });
    nav.onLine = true;
    fire("online");
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    // (Waiting goes whenever bytes get through, and comes back with the
    // next failure while offline.)
    expect(paused[0]).toBe(true);
    expect(paused.at(-1)).toBe(false);
    expect(api.filter((c) => c === "init")).toHaveLength(1);
  });

  it("an abort the browser did itself (iOS in the background) is retried, not a cancel", async () => {
    plans.set(1, ["abort"]);
    const { p } = await start();
    await vi.waitFor(() => {
      fire("pageshow");
      expect(tries(1)).toBe(2);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
  });

  it("a part left hanging in the background goes again as soon as the page is back", async () => {
    plans.set(1, ["hang"]);
    const { p } = await start();
    await vi.waitFor(() => expect(tries(1)).toBe(1));
    // Minutes later (the stall watchdog's timer was frozen meanwhile).
    const now = Date.now();
    vi.spyOn(Date, "now").mockImplementation(() => now + 120_000);
    await vi.waitFor(() => {
      fire("visibilitychange");
      expect(tries(1)).toBe(2);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    expect(api.filter((c) => c === "init")).toHaveLength(1);
  });

  it("the complete call waits out a network error too", async () => {
    completeFails = 2;
    const { p, paused } = await start();
    await vi.waitFor(() => {
      fire("online");
      expect(api.filter((c) => c === "complete").length).toBe(3);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    expect(paused).toEqual([true, false]);
    expect(api.filter((c) => c === "init")).toHaveLength(1);
  });

  it("Cancel while it waits stops it", async () => {
    nav.onLine = false;
    plans.set(1, Array<Plan>(50).fill("network"));
    plans.set(2, Array<Plan>(50).fill("network"));
    const ctl = new AbortController();
    const { p, paused } = await start(ctl.signal);
    await vi.waitFor(() => expect(paused).toEqual([true]));
    ctl.abort();
    await expect(p).rejects.toMatchObject({ name: "AbortError" });
    expect(api).not.toContain("complete");
  });
});

const realNow = Date.now.bind(Date);
/** Date.now `ms` ahead of the real clock (timers stay real). */
function later(ms: number) {
  vi.spyOn(Date, "now").mockImplementation(() => realNow() + ms);
}

describe("the file itself is gone (deleted, its drive pulled out)", () => {
  /** A File that can be read until `take()`. Chromium then reads 0 bytes, or refuses. */
  function vanishing(then: "empty" | "refused") {
    const f = file();
    const slice = f.slice.bind(f);
    let gone = false;
    const read = () => (then === "empty" ? Promise.resolve(new ArrayBuffer(0)) : Promise.reject(new DOMException("could not be read", "NotReadableError")));
    Object.defineProperty(f, "slice", {
      value: (a?: number, b?: number) => {
        const part = slice(a, b);
        if (gone) Object.defineProperty(part, "arrayBuffer", { value: read });
        return part;
      },
    });
    return { f, take: () => void (gone = true) };
  }

  it.each(["empty", "refused"] as const)("%s: no endless \"waiting for connection\", and the parts stored wait for the file picked again", async (then) => {
    const { f, take } = vanishing(then);
    // Part 1 gets through, then the file goes: every request that sends it fails.
    for (const n of [2, 3]) plans.set(n, Array<Plan>(20).fill("network"));
    const { fingerprint } = await import("@/lib/uploadResume");
    const fp = (await fingerprint(f))!;
    let release!: () => void;
    holdPutOnce.set(2, new Promise<void>((r) => (release = r)));
    const { uploadResumable } = await import("@/lib/chunkedUpload");
    const p = uploadResumable({ file: f });
    p.catch(() => {});
    await vi.waitFor(() => expect(answers).toContain(1));
    take();
    release();
    await expect(p).rejects.toMatchObject({ code: "file_gone" });
    expect(api).not.toContain("abort");
    const { getRecord } = await import("@/lib/uploadResume");
    expect((await getRecord(fp))!.done).toEqual([1]);
  }, 20_000);

  it.each(["empty", "refused"] as const)("%s before a part is read: said then, not after its request failed or hung", async (then) => {
    const { f, take } = vanishing(then);
    // Parts 1 and 2 are read and on their way when the file goes.
    let release!: () => void;
    const held = new Promise<void>((r) => (release = r));
    holdPutOnce.set(1, held);
    holdPutOnce.set(2, held);
    const { uploadResumable } = await import("@/lib/chunkedUpload");
    const p = uploadResumable({ file: f });
    p.catch(() => {});
    await vi.waitFor(() => expect(puts).toHaveLength(2));
    take();
    release();
    await expect(p).rejects.toMatchObject({ code: "file_gone" });
    expect(tries(3)).toBe(0);
  }, 20_000);

  it("a request that hangs for want of the file (WebKit): one is enough", async () => {
    const { f, take } = vanishing("refused");
    plans.set(3, ["hang"]);
    const { uploadResumable } = await import("@/lib/chunkedUpload");
    const p = uploadResumable({ file: f });
    p.catch(() => {});
    await vi.waitFor(() => expect(tries(3)).toBe(1));
    take();
    later(120_000);
    fire("pageshow");
    await expect(p).rejects.toMatchObject({ code: "file_gone" });
    expect(tries(3)).toBe(1);
  }, 20_000);

  it("a connection that is really gone is still waited out", async () => {
    plans.set(2, ["network", "network", "network"]);
    const { p } = await start();
    await vi.waitFor(() => expect(tries(2)).toBeGreaterThanOrEqual(2), { timeout: 5_000 });
    const waker = setInterval(() => fire("online"), 200);
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    clearInterval(waker);
  }, 20_000);
});

describe("presigned part URLs across a long pause (6 h)", () => {
  it("knows each URL's end: X-Amz-Expires, else 6 h, minus a margin", async () => {
    const { signedUrl } = await import("@/lib/chunkedUpload");
    expect(signedUrl("https://r2/k?partNumber=1&X-Amz-Expires=3600", 0)).toEqual({
      url: "https://r2/k?partNumber=1&X-Amz-Expires=3600",
      at: 0,
      until: 3600_000 - 600_000,
    });
    expect(signedUrl("https://r2/k?partNumber=1", 0).until).toBe(6 * 3600_000 - 600_000);
    // A short TTL is never "stale at once".
    expect(signedUrl("https://r2/k?X-Amz-Expires=60", 0).until).toBe(30_000);
  });

  it("an expired URL that fails as a network error (no CORS headers) is signed again, not retried forever", async () => {
    plans.set(1, ["hang"]);
    const { p } = await start();
    await vi.waitFor(() => expect(tries(1)).toBe(1));
    // Overnight: the URL from init ran out; R2's 403 reads as status 0.
    later(7 * 3600_000);
    await vi.waitFor(() => {
      fire("visibilitychange");
      expect(tries(1)).toBe(2);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    expect(api).toContain("sign");
    const urls = puts.filter(([n]) => n === 1).map(([, , u]) => u);
    expect(urls[0]).not.toContain("&s=");
    expect(urls[1]).toContain("&s=");
    expect(api.filter((c) => c === "init")).toHaveLength(1);
  });

  it("stale URLs are signed again before use, in one batch", async () => {
    // (Both workers' parts: no success wakes the other one early.)
    plans.set(1, ["network"]);
    plans.set(2, ["network"]);
    const { p } = await start();
    await vi.waitFor(() => expect(tries(1)).toBe(1));
    later(7 * 3600_000);
    fire("online");
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    // Parts 1 (and any still waiting) went with new URLs, one /sign.
    expect(signs).toBe(1);
    expect(puts.filter(([n]) => n === 1).at(-1)![2]).toContain("&s=1");
  });

  it("a 403 after every long pause is signed again (no one-time limit); a 403 on a fresh URL is an answer", async () => {
    plans.set(1, ["hang", "hang"]);
    const { p } = await start();
    await vi.waitFor(() => expect(tries(1)).toBe(1));
    later(7 * 3600_000);
    await vi.waitFor(() => {
      fire("visibilitychange");
      expect(tries(1)).toBe(2);
    });
    // Locked again for the night with the re-signed URL hanging.
    later(14 * 3600_000);
    await vi.waitFor(() => {
      fire("visibilitychange");
      expect(tries(1)).toBe(3);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    expect(signs).toBe(2);

    // A new upload (the finished one's record goes).
    (await import("@/lib/uploadResume"))._useMemoryStoreForTests();
    plans.set(1, ["403", "403"]);
    const second = await start();
    // Fresh URL from init, 403: re-signed only when old — here it isn't.
    await expect(second.p).rejects.toThrow();
  });
});

describe("a hung API call", () => {
  it("is cut when the page comes back and tried again", async () => {
    hangOnce.add("complete");
    const { p } = await start();
    await vi.waitFor(() => expect(api.filter((c) => c === "complete")).toHaveLength(1));
    later(60_000);
    await vi.waitFor(() => {
      fire("focus");
      expect(api.filter((c) => c === "complete")).toHaveLength(2);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
  });

  it("init is not cut on wake (it isn't idempotent): only its own deadline ends it", async () => {
    hangOnce.add("init");
    const ctl = new AbortController();
    const { p } = await start(ctl.signal);
    await vi.waitFor(() => expect(api).toEqual(["init"]));
    later(60_000);
    fire("focus");
    await new Promise((r) => setTimeout(r, 30));
    expect(api).toEqual(["init"]);
    ctl.abort();
    await expect(p).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("backoff and waiting", () => {
  it("R2 answering 500 after the whole body backs off like any failure, and shows waiting", async () => {
    // (An R2 incident: every part, both workers.)
    plans.set(1, ["500", "500", "500"]);
    plans.set(2, ["500", "500", "500"]);
    const { p, paused } = await start();
    // The second 500 in a row (after 1 s): "waiting", the next try after 3 s.
    await vi.waitFor(() => expect(paused).toContain(true), { timeout: 2500 });
    expect(tries(1)).toBe(2);
    await new Promise((r) => setTimeout(r, 1000));
    expect(tries(1)).toBe(2);
    await vi.waitFor(() => {
      fire("online");
      expect(tries(1)).toBe(4);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
  });

  it("a part that gets through wakes the other part's retry at once", async () => {
    plans.set(1, ["network", "network"]);
    plans.set(2, ["slow"]);
    const t0 = Date.now();
    const { p } = await start();
    // Part 1's second failure (1 s) → a 3 s backoff; part 2 is in at 1.5 s.
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    expect(Date.now() - t0).toBeLessThan(3500);
    expect(tries(1)).toBe(3);
  });
});

describe("API answers", () => {
  it("a body that never ends is cut on wake and asked again", async () => {
    hangBodyOnce.add("complete");
    const { p } = await start();
    await vi.waitFor(() => expect(api.filter((c) => c === "complete")).toHaveLength(1));
    later(60_000);
    await vi.waitFor(() => {
      fire("visibilitychange");
      expect(api.filter((c) => c === "complete")).toHaveLength(2);
    });
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
  });

  it("URLs count from when their request went out: init's answer after a long suspension is stale at once", async () => {
    let release!: () => void;
    holdOnce.set("init", new Promise<void>((r) => (release = r)));
    const { p } = await start();
    await vi.waitFor(() => expect(api).toEqual(["init"]));
    // The answer is processed 7 h after the request (iOS suspended the page).
    later(7 * 3600_000);
    release();
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
    // No PUT with init's (expired) URLs: signed again first.
    expect(puts.every(([, , u]) => u.includes("&s="))).toBe(true);
    expect(signs).toBe(1);
  });

  it("no answer twice on a URL signed a while ago: the next try gets a new one", async () => {
    plans.set(1, ["network", "network"]);
    plans.set(2, ["network", "network"]);
    const { p } = await start();
    await vi.waitFor(() => expect(tries(1)).toBe(1));
    later(10 * 60_000); // older than 5 min, not expired
    await vi.waitFor(() => {
      fire("online");
      expect(tries(1)).toBe(3);
    });
    const urls = puts.filter(([n]) => n === 1).map(([, , u]) => u);
    expect(urls[1]).not.toContain("&s=");
    expect(urls[2]).toContain("&s=");
    await expect(p).resolves.toMatchObject({ storage_key: "uploads/k1" });
  });
});

describe("the bytes behind the percent (the time left is worked out from them)", () => {
  const upload = async () => {
    const { uploadResumable } = await import("@/lib/chunkedUpload");
    const seen: { pct: number; sent: number; total: number }[] = [];
    const p = uploadResumable({ file: file(), onProgress: (pct, bytes) => seen.push({ pct, ...bytes }) });
    p.catch(() => {});
    return { p, seen };
  };

  it("from none to all of them, each percent its own bytes'", async () => {
    const { p, seen } = await upload();
    await p;
    expect(seen[0]).toEqual({ pct: 0, sent: 0, total: 30 });
    expect(seen.at(-1)).toEqual({ pct: 100, sent: 30, total: 30 });
    for (const { pct, sent, total } of seen) expect(pct).toBe(Math.floor((sent / total) * 100));
  });

  it("a part's bytes come off again when it fails, and never add up to more than the file", async () => {
    // Part 2 goes out whole before its connection drops, three times.
    plans.set(2, ["moved", "moved", "moved"]);
    const { p, seen } = await upload();
    await vi.waitFor(() => {
      fire("online");
      expect(tries(2)).toBe(4);
    });
    await p;
    expect(Math.max(...seen.map((r) => r.sent))).toBe(30);
    expect(seen.at(-1)).toEqual({ pct: 100, sent: 30, total: 30 });
  });
});
