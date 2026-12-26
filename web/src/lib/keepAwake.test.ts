// The screen's wake lock: Safari grants it only within a tap (once it did,
// any time), the browser drops it with a hidden page, and an upload has it
// without a gap after its chooser.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { holdAwake, LINGER_MS } from "./keepAwake";

/** A phone's Safari: `tap()` is the moment something may ask for the first time. */
class Phone extends EventTarget {
  visibilityState = "visible";
  tapping = false;
  /** Granted once in a tap: from then on at any time (WebKit). */
  authorized = false;
  asked = 0;
  refused = 0;
  locks: { released: boolean; release: () => Promise<void> }[] = [];

  wakeLock = {
    request: async () => {
      this.asked++;
      if (this.visibilityState !== "visible") throw new Error("InvalidStateError");
      if (!this.tapping && !this.authorized) {
        this.refused++;
        throw new Error("NotAllowedError");
      }
      this.authorized = true;
      const lock = {
        released: false,
        release: async () => {
          lock.released = true;
        },
      };
      this.locks.push(lock);
      return lock;
    },
  };

  get awake() {
    return this.locks.some((l) => !l.released);
  }

  tap(f: () => void = () => {}) {
    this.tapping = true;
    f();
    this.dispatchEvent(new Event("click"));
    this.tapping = false;
  }

  hide() {
    this.visibilityState = "hidden";
    this.locks.forEach((l) => (l.released = true));
    this.dispatchEvent(new Event("visibilitychange"));
  }

  show() {
    this.visibilityState = "visible";
    this.dispatchEvent(new Event("visibilitychange"));
  }
}

let phone: Phone;
const letGo: (() => void)[] = [];
const hold = (ms?: number) => {
  const f = holdAwake(ms);
  letGo.push(f);
  return f;
};
const settle = () => vi.advanceTimersByTimeAsync(0);

beforeEach(() => {
  vi.useFakeTimers();
  phone = new Phone();
  vi.stubGlobal("document", phone);
  vi.stubGlobal("navigator", phone);
});
afterEach(async () => {
  // Nobody holds it into the next test.
  letGo.splice(0).forEach((f) => f());
  await vi.advanceTimersByTimeAsync(LINGER_MS + 1);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("keeping the screen on", () => {
  it("an upload that starts long after the tap has it: held from the chooser's tap on", async () => {
    let chooser = () => {};
    phone.tap(() => (chooser = hold()));
    await settle();
    expect(phone.awake).toBe(true);
    // iOS prepares the video for minutes, then the upload takes over.
    await vi.advanceTimersByTimeAsync(5 * 60_000);
    expect(phone.awake).toBe(true);
    chooser();
    const upload = hold();
    await vi.advanceTimersByTimeAsync(LINGER_MS * 2);
    expect(phone.locks.filter((l) => !l.released)).toHaveLength(1);
    upload();
    await vi.advanceTimersByTimeAsync(LINGER_MS + 1);
    expect(phone.awake).toBe(false);
  });

  it("refused without a tap: the next tap on the page gets it", async () => {
    hold();
    await settle();
    expect(phone.awake).toBe(false);
    expect(phone.refused).toBe(1);
    phone.tap();
    await settle();
    expect(phone.awake).toBe(true);
    // Granted: no tap asks any more.
    phone.tap();
    await settle();
    expect(phone.asked).toBe(2);
  });

  it("dropped with a hidden page, there again when it is back", async () => {
    phone.tap(() => hold());
    await settle();
    phone.hide();
    await settle();
    expect(phone.awake).toBe(false);
    phone.show();
    await settle();
    expect(phone.awake).toBe(true);
  });

  it("nobody holds it: given back, and neither a tap nor a return asks", async () => {
    let one = () => {};
    phone.tap(() => (one = hold()));
    const two = hold();
    await settle();
    one();
    one(); // (twice does nothing)
    await vi.advanceTimersByTimeAsync(LINGER_MS + 1);
    expect(phone.awake).toBe(true);
    two();
    await vi.advanceTimersByTimeAsync(LINGER_MS + 1);
    expect(phone.awake).toBe(false);
    const asked = phone.asked;
    phone.tap();
    phone.hide();
    phone.show();
    await settle();
    expect(phone.asked).toBe(asked);
    expect(phone.awake).toBe(false);
  });

  it("a chooser that never answers doesn't keep the phone awake for good", async () => {
    phone.tap(() => hold(60_000));
    await settle();
    await vi.advanceTimersByTimeAsync(59_000);
    expect(phone.awake).toBe(true);
    await vi.advanceTimersByTimeAsync(1_000 + LINGER_MS + 1);
    expect(phone.awake).toBe(false);
  });

  it("let go while the answer is on its way: nothing stays held", async () => {
    let answer = () => {};
    const request = phone.wakeLock.request;
    phone.wakeLock.request = async () => {
      await new Promise<void>((r) => (answer = r));
      return request();
    };
    phone.authorized = true;
    const release = hold();
    release();
    await vi.advanceTimersByTimeAsync(LINGER_MS + 1);
    answer();
    await settle();
    expect(phone.locks).toHaveLength(1);
    expect(phone.awake).toBe(false);
  });

  it("no such API, or no page at all: nothing breaks", async () => {
    vi.stubGlobal("navigator", {});
    hold()();
    vi.stubGlobal("document", undefined);
    hold()();
    vi.stubGlobal("document", phone);
    await settle();
  });
});
