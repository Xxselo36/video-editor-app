import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createResource, reloadWhileVisible, TIMEOUT_MS } from "./resource";

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** A server one answers by hand: `asked` in the order of the questions. */
function server() {
  const asked: { query: string; signal: AbortSignal; answer: (value: string) => void; fail: () => void }[] = [];
  const fetch = (query: string, signal: AbortSignal) =>
    new Promise<string>((resolve, reject) => {
      signal.addEventListener("abort", () => reject(new Error("aborted")));
      asked.push({ query, signal, answer: resolve, fail: () => reject(new Error("admin: 500")) });
    });
  const resource = createResource<string, string, string>({ fetch, settle: (answer) => answer, query: "all" });
  return { asked, resource };
}

describe("one part of the dashboard", () => {
  it("loads, and shows the answer", async () => {
    const { asked, resource } = server();
    const seen: boolean[] = [];
    const stop = resource.subscribe(() => seen.push(resource.get().loading));
    const done = resource.load();
    expect(resource.get()).toEqual({ query: "all", data: null, other: false, loading: true, failed: false });
    asked[0].answer("one");
    await done;
    expect(resource.get()).toEqual({ query: "all", data: "one", other: false, loading: false, failed: false });
    expect(seen).toEqual([true, false]);
    stop();
    void resource.load();
    expect(seen).toHaveLength(2);
  });

  it("keeps the last good answer while a newer one is on its way, and when it fails", async () => {
    const { asked, resource } = server();
    const first = resource.load();
    asked[0].answer("one");
    await first;
    const second = resource.load();
    expect(resource.get()).toMatchObject({ data: "one", loading: true, failed: false });
    asked[1].fail();
    await second;
    expect(resource.get()).toMatchObject({ data: "one", loading: false, failed: true });
    const third = resource.load();
    // Still marked until there is an answer.
    expect(resource.get().failed).toBe(true);
    asked[2].answer("three");
    await third;
    expect(resource.get()).toMatchObject({ data: "three", failed: false });
  });

  it("stands still while somebody answers a question about it", async () => {
    const { asked, resource } = server();
    const first = resource.load();
    asked[0].answer("one");
    await first;
    const late = resource.load();
    const release = resource.hold();
    // What was on its way is dropped, and nothing is asked.
    expect([asked[1].signal.aborted, resource.get().loading]).toEqual([true, false]);
    await late;
    await resource.load();
    expect(asked).toHaveLength(2);
    expect(resource.get()).toMatchObject({ data: "one", failed: false });
    // Two hold it: it goes on when both have let go, each once.
    const other = resource.hold();
    release();
    release();
    await resource.load();
    expect(asked).toHaveLength(2);
    other();
    void resource.load();
    expect(asked).toHaveLength(3);
    // Another question is the owner's own.
    resource.hold();
    void resource.ask("beta");
    expect(asked.at(-1)?.query).toBe("beta");
  });

  it("listens to the newest question only", async () => {
    const { asked, resource } = server();
    const first = resource.load();
    const second = resource.load();
    expect(asked[0].signal.aborted).toBe(true);
    asked[1].answer("two");
    await Promise.all([first, second]);
    expect(resource.get()).toMatchObject({ data: "two", failed: false, loading: false });
  });

  it("shows another filter's rows as such, and never as this one's when it fails", async () => {
    const { asked, resource } = server();
    const first = resource.load();
    asked[0].answer("everybody");
    await first;
    const second = resource.ask("beta");
    expect(resource.get()).toMatchObject({ query: "beta", data: "everybody", other: true, loading: true });
    expect(asked[1].query).toBe("beta");
    asked[1].fail();
    await second;
    expect(resource.get()).toEqual({ query: "beta", data: null, other: false, loading: false, failed: true });
    const third = resource.load();
    asked[2].answer("beta people");
    await third;
    expect(resource.get()).toMatchObject({ query: "beta", data: "beta people", other: false, failed: false });
  });

  it("has failed when no answer comes in time", async () => {
    const { asked, resource } = server();
    const load = resource.load();
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS - 1);
    expect(resource.get().loading).toBe(true);
    await vi.advanceTimersByTimeAsync(1);
    await load;
    expect(asked[0].signal.aborted).toBe(true);
    expect(resource.get()).toMatchObject({ loading: false, failed: true });
  });

  it("changes what is shown at once", async () => {
    const { asked, resource } = server();
    resource.patch((d) => `${d}!`);
    expect(resource.get().data).toBeNull();
    const load = resource.load();
    asked[0].answer("one");
    await load;
    resource.patch((d) => `${d}!`);
    expect(resource.get().data).toBe("one!");
  });

  it("says nothing any more once it is stopped", async () => {
    const { asked, resource } = server();
    const load = resource.load();
    resource.stop();
    asked[0].answer("late");
    await load;
    expect(resource.get().data).toBeNull();
    expect(asked[0].signal.aborted).toBe(true);
  });
});

describe("the reload of every minute", () => {
  /** A page that comes into view and goes. */
  function page(visibilityState: "visible" | "hidden") {
    const doc = Object.assign(new EventTarget(), { visibilityState: visibilityState as string });
    vi.stubGlobal("document", doc);
    return (state: "visible" | "hidden") => {
      doc.visibilityState = state;
      doc.dispatchEvent(new Event("visibilitychange"));
    };
  }

  it("asks now and once a minute", () => {
    page("visible");
    const load = vi.fn();
    const stop = reloadWhileVisible(load);
    expect(load).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(59_999);
    expect(load).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1);
    expect(load).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(180_000);
    expect(load).toHaveBeenCalledTimes(5);
    stop();
    vi.advanceTimersByTime(600_000);
    expect(load).toHaveBeenCalledTimes(5);
  });

  it("asks nothing out of view, and at once when it is back and a minute has gone by", () => {
    const show = page("visible");
    const load = vi.fn();
    const stop = reloadWhileVisible(load);
    vi.advanceTimersByTime(30_000);
    show("hidden");
    vi.advanceTimersByTime(600_000);
    expect(load).toHaveBeenCalledTimes(1);
    show("visible");
    vi.advanceTimersByTime(0);
    expect(load).toHaveBeenCalledTimes(2);
    vi.advanceTimersByTime(60_000);
    expect(load).toHaveBeenCalledTimes(3);
    stop();
  });

  it("goes on with its minute after a short look elsewhere", () => {
    const show = page("visible");
    const load = vi.fn();
    const stop = reloadWhileVisible(load);
    vi.advanceTimersByTime(10_000);
    show("hidden");
    vi.advanceTimersByTime(20_000);
    show("visible");
    vi.advanceTimersByTime(29_999);
    expect(load).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1);
    expect(load).toHaveBeenCalledTimes(2);
    stop();
    show("visible");
    vi.advanceTimersByTime(120_000);
    expect(load).toHaveBeenCalledTimes(2);
  });
});
