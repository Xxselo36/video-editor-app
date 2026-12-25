import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RETRY_MS, retryVideo, type VideoRetryEvents } from "./videoRetry";

/** A <video> whose loads the test answers. */
function fakeVideo() {
  const on = new Map<string, Set<() => void>>();
  const emit = (ev: string) => on.get(ev)?.forEach((f) => f());
  const srcs: string[] = [];
  const v = {
    error: null as unknown,
    paused: true,
    currentTime: 0,
    plays: 0,
    set src(url: string) {
      // (the load algorithm: paused, back at 0)
      srcs.push(url);
      v.error = null;
      v.paused = true;
      v.currentTime = 0;
    },
    get src() {
      return srcs.at(-1) ?? "";
    },
    play() {
      v.plays++;
      v.paused = false;
      return Promise.resolve();
    },
    addEventListener: (ev: string, f: () => void) => void (on.get(ev) ?? on.set(ev, new Set()).get(ev)!).add(f),
    removeEventListener: (ev: string, f: () => void) => void on.get(ev)?.delete(f),
  };
  return {
    v,
    srcs,
    fails: (code = 4) => {
      v.error = { code };
      emit("error");
    },
    loads: () => emit("loadedmetadata"),
  };
}

function watch(f: ReturnType<typeof fakeVideo>, over: Partial<VideoRetryEvents> = {}) {
  const log = { failed: [] as [number, number][], back: 0 };
  let n = 0;
  const retry = retryVideo(f.v as unknown as HTMLVideoElement, {
    url: () => `/file?t=${++n}`,
    failed: (k, at) => void log.failed.push([k, at]),
    back: () => void log.back++,
    ...over,
  });
  return { retry, log };
}

describe("retryVideo: a file that didn't load is loaded again by itself", () => {
  let online = true;
  const listeners = new Set<() => void>();
  beforeEach(() => {
    vi.useFakeTimers();
    online = true;
    listeners.clear();
    vi.stubGlobal("navigator", {
      get onLine() {
        return online;
      },
    });
    vi.stubGlobal("window", {
      addEventListener: (_: string, f: () => void) => listeners.add(f),
      removeEventListener: (_: string, f: () => void) => listeners.delete(f),
    });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("soon, then less often, each time at its address of that moment; it goes on where it was, playing if it played", () => {
    const f = fakeVideo();
    const { log } = watch(f);
    f.v.currentTime = 12.5;
    f.v.paused = false;
    f.fails();
    for (const [i, ms] of [...RETRY_MS, RETRY_MS.at(-1)!].entries()) {
      vi.advanceTimersByTime(ms - 1);
      expect(f.srcs).toHaveLength(i);
      vi.advanceTimersByTime(1);
      expect(f.srcs).toHaveLength(i + 1);
      f.fails();
    }
    expect(f.srcs.slice(0, 2)).toEqual(["/file?t=1", "/file?t=2"]);
    // where it was before the first failure, not the 0 of a load
    expect(log.failed.map(([, at]) => at)).toEqual(log.failed.map(() => 12.5));
    vi.advanceTimersByTime(RETRY_MS.at(-1)!);
    f.loads();
    expect(log.back).toBe(1);
    expect(f.v.plays).toBe(1);
    // there: nothing more
    vi.advanceTimersByTime(10 * 60_000);
    expect(f.srcs).toHaveLength(RETRY_MS.length + 2);
  });

  it("offline: no failure of the file's, tried as soon as the connection is back", () => {
    const f = fakeVideo();
    const { log } = watch(f);
    online = false;
    f.fails();
    expect(log.failed).toEqual([[0, 0]]);
    vi.advanceTimersByTime(60_000);
    expect(f.srcs).toEqual([]);
    online = true;
    listeners.forEach((l) => l());
    expect(f.srcs).toHaveLength(1);
    f.fails();
    expect(log.failed.at(-1)).toEqual([1, 0]);
  });

  it("now(play): at once (Play tapped), and it plays then; a try on its way goes on", () => {
    const f = fakeVideo();
    const { retry } = watch(f);
    retry.now(true); // (nothing lost: nothing to do)
    expect(f.srcs).toEqual([]);
    f.fails();
    retry.now(true);
    retry.now(true);
    expect(f.srcs).toHaveLength(1);
    f.loads();
    expect(f.v.plays).toBe(1);
  });

  it("the caller has another file (failed says false): no try of its own, that file goes on where the old one was", () => {
    const f = fakeVideo();
    const { log } = watch(f, { failed: (n) => (n >= 2 ? false : undefined) });
    f.v.paused = false;
    f.fails();
    vi.advanceTimersByTime(RETRY_MS[0]);
    f.fails();
    vi.advanceTimersByTime(60_000);
    expect(f.srcs).toHaveLength(1);
    f.v.src = "/other";
    f.loads();
    expect(log.back).toBe(1);
    expect(f.v.plays).toBe(1);
  });

  it("a file that breaks off again soon after it was there counts on (it can't be played); a while later it starts over", () => {
    const f = fakeVideo();
    const { log } = watch(f);
    f.fails();
    vi.advanceTimersByTime(RETRY_MS[0]);
    f.loads();
    vi.advanceTimersByTime(2_000);
    f.fails();
    vi.advanceTimersByTime(RETRY_MS[1]);
    f.loads();
    vi.advanceTimersByTime(5 * 60_000);
    f.fails();
    expect(log.failed.map(([n]) => n)).toEqual([1, 2, 1]);
  });

  it("the server doesn't answer either (a tunnel, a restart): no failure of the file's, tried on; the decoder's is one at once", async () => {
    const f = fakeVideo();
    let answers = false;
    const { log } = watch(f, {
      answers: () => Promise.resolve(answers),
      failed: (n) => {
        log.failed.push([n, 0]);
        return n >= 2 ? false : undefined;
      },
    });
    const told = () => log.failed.splice(0).map(([n]) => n);
    for (let i = 0; i < 4; i++) {
      f.fails();
      await vi.advanceTimersByTimeAsync(RETRY_MS[i]);
      expect(f.srcs).toHaveLength(i + 1);
    }
    expect(told()).toEqual([0, 0, 0, 0]);
    // it answers now, that there is no such file
    answers = true;
    f.fails();
    await vi.advanceTimersByTimeAsync(RETRY_MS[4]);
    f.fails();
    await vi.advanceTimersByTimeAsync(10 * 60_000);
    expect(told()).toEqual([0, 1, 0, 2]);
    expect(f.srcs).toHaveLength(5);
    answers = false;
    f.fails(3);
    expect(told()).toEqual([1]);
  });

  it("a file that is there again before the server's answer: no failure", async () => {
    const f = fakeVideo();
    let answer: (yes: boolean) => void = () => {};
    const { log } = watch(f, { answers: () => new Promise((r) => (answer = r)) });
    f.fails();
    vi.advanceTimersByTime(RETRY_MS[0]);
    f.loads();
    answer(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(log.failed.map(([n]) => n)).toEqual([0]);
  });

  it("stopped: nothing more", () => {
    const f = fakeVideo();
    const { retry } = watch(f);
    f.fails();
    retry.stop();
    vi.advanceTimersByTime(60_000);
    expect(f.srcs).toEqual([]);
    expect(listeners.size).toBe(0);
  });
});
