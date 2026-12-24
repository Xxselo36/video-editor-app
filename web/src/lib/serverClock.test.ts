// The server's clock as the page knows it: from the Date of its own fresh
// answers, never from what a cache kept.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { noteAnswer, serverNow, subscribeServerClock, _resetServerClock } from "./serverClock";

const NOON = Date.parse("2026-12-23T12:00:00Z");
const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;
const FRESH: RequestInit = { cache: "no-store" };

/** This device's clock, `off` ms ahead of the right one, at `at` (the right time). */
let off = 0;
const deviceAt = (at: number) => vi.setSystemTime(at + off);
/** An answer the server wrote at `at` (the second it names is up to one old). */
const said = (at: number, headers: Record<string, string> = {}) =>
  new Response("{}", { headers: { Date: new Date(Math.floor(at / 1000) * 1000).toUTCString(), ...headers } });
/** Asked at `sent`, answered at `answered`, here at `got` (all by the right clock). */
function asked(sent: number, init: RequestInit = FRESH, { answered = sent + 40, got = sent + 80, headers = {} as Record<string, string> } = {}) {
  deviceAt(sent);
  const sentAt = Date.now();
  deviceAt(got);
  noteAnswer(said(answered, headers), init, sentAt);
}
/** How far off the page's idea of the server's time is at `at`. */
const wrongBy = (at: number) => {
  deviceAt(at);
  return serverNow() - at;
};

beforeEach(() => {
  vi.stubGlobal("window", {});
  vi.useFakeTimers({ toFake: ["Date"] });
  off = 0;
});
afterEach(() => {
  _resetServerClock();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a clock that is right", () => {
  it("is left alone, whatever part of the second an answer falls in and however long it takes", () => {
    const told = vi.fn();
    subscribeServerClock(told);
    for (let i = 0; i < 40; i++) asked(NOON + i * 2_137);
    asked(NOON + 2 * MIN, FRESH, { answered: NOON + 2 * MIN + 9_000, got: NOON + 2 * MIN + 20_000 });
    expect(wrongBy(NOON + 3 * MIN)).toBe(0);
    expect(told).not.toHaveBeenCalled();
  });
});

describe("a clock that is wrong", () => {
  it.each([
    ["3 minutes ahead", 3 * MIN],
    ["a day ahead", DAY],
    ["a day behind", -DAY],
    ["20 seconds behind", -20_000],
    ["a year behind", -365 * DAY],
  ])("%s: from the first answer on the server's, to two seconds", (_, wrong) => {
    off = wrong;
    expect(wrongBy(NOON)).toBe(wrong); // nobody said anything yet
    asked(NOON);
    expect(Math.abs(wrongBy(NOON + 100))).toBeLessThanOrEqual(2_100);
    // … and it only gets closer with the next ones.
    let last = Math.abs(wrongBy(NOON + 100));
    for (let i = 1; i <= 30; i++) {
      asked(NOON + i * 2_137);
      const next = Math.abs(wrongBy(NOON + i * 2_137 + 100));
      expect(next).toBeLessThanOrEqual(last);
      last = next;
    }
    expect(last).toBeLessThan(1_100);
  });

  it("put right while the page is open: the page goes along", () => {
    off = DAY;
    asked(NOON);
    off = 0;
    asked(NOON + MIN);
    expect(Math.abs(wrongBy(NOON + MIN + 100))).toBeLessThanOrEqual(2_100);
  });

  it("set back while an answer was on its way: that answer says nothing", () => {
    off = DAY;
    deviceAt(NOON);
    const sentAt = Date.now();
    off = 0;
    deviceAt(NOON + 100);
    noteAnswer(said(NOON + 50), FRESH, sentAt);
    expect(wrongBy(NOON + 100)).toBe(0);
  });
});

describe("an answer that may come from a cache", () => {
  // A tab the phone had thrown out comes back the next morning: the browser
  // may show it yesterday's answers.
  it("yesterday's moves nothing: neither a clock that is right nor what a fresh one said", () => {
    asked(NOON, {}, { answered: NOON - DAY });
    asked(NOON, { cache: "default", method: "GET" }, { answered: NOON - DAY });
    asked(NOON, { cache: "force-cache" }, { answered: NOON - DAY });
    expect(wrongBy(NOON)).toBe(0);
    off = 3 * MIN;
    asked(NOON);
    const known = wrongBy(NOON + 100);
    asked(NOON + 200, {}, { answered: NOON - DAY });
    expect(wrongBy(NOON + 300)).toBe(known);
  });

  it("the server can't be earlier than it said: a clock that is behind goes by it all the same", () => {
    off = -DAY;
    asked(NOON, {}, { answered: NOON - 30_000 }); // GET /config, half a minute old
    expect(Math.abs(wrongBy(NOON + 100))).toBeLessThanOrEqual(31_100);
  });

  it("a POST, and an answer no browser keeps, are fresh however they were asked", () => {
    off = DAY;
    asked(NOON, { method: "POST" });
    expect(Math.abs(wrongBy(NOON + 100))).toBeLessThanOrEqual(2_100);
    _resetServerClock();
    asked(NOON, {}, { headers: { "Cache-Control": "no-store" } });
    expect(Math.abs(wrongBy(NOON + 100))).toBeLessThanOrEqual(2_100);
  });
});

describe("what says nothing", () => {
  it("an answer without its time (a server that doesn't show it), or with one nobody can read", () => {
    off = DAY;
    deviceAt(NOON);
    noteAnswer(new Response("{}"), FRESH, Date.now());
    noteAnswer(new Response("{}", { headers: { Date: "gestern" } }), FRESH, Date.now());
    expect(wrongBy(NOON)).toBe(DAY);
  });

  it("the storage we were sent on to: another house's clock", () => {
    deviceAt(NOON);
    const r = said(NOON - HOUR);
    Object.defineProperty(r, "redirected", { value: true });
    noteAnswer(r, FRESH, Date.now());
    expect(wrongBy(NOON)).toBe(0);
  });

  it("on our own server nothing is kept (one page's answer isn't another visitor's)", () => {
    vi.stubGlobal("window", undefined);
    off = DAY;
    asked(NOON);
    expect(wrongBy(NOON)).toBe(DAY);
  });
});

it("whoever listens is told once a change, and no more after leaving", () => {
  off = DAY;
  const told = vi.fn();
  const leave = subscribeServerClock(told);
  asked(NOON);
  expect(told).toHaveBeenCalledTimes(1);
  leave();
  off = 0;
  asked(NOON + MIN);
  expect(told).toHaveBeenCalledTimes(1);
});
