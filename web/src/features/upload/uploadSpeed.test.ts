import { describe, expect, it } from "vitest";
import {
  BRIEF_MS,
  HOLD_MS,
  LONGEST_MIN,
  MEASURE_MS,
  measure,
  NEW_METER,
  sayMinutes,
  STALL_MS,
  type Look,
  type Meter,
  type UploadLeft,
} from "./uploadSpeed";

const MB = 1e6;

type Said = { at: number; left: UploadLeft }[];

/** An upload of `total` bytes looked at once a second for `seconds`, as
 *  useUploadLeft does: `speed(s)` is what second `s` sends (bytes). */
function upload(
  seconds: number,
  total: number,
  speed: number | ((s: number) => number),
  { stored = 0, meter = NEW_METER as Meter, from = 0, waiting = (s: number): boolean => s < 0 } = {},
) {
  let sent = stored;
  let m = meter;
  const said: Said = [];
  for (let s = 0; s <= seconds; s++) {
    if (s > 0) sent = Math.min(total, sent + (typeof speed === "number" ? speed : speed(s)));
    m = measure(m, { at: (from + s) * 1000, sent, total, waiting: waiting(s) });
    said.push({ at: s, left: m.left });
  }
  return { said, meter: m, sent };
}

/** The values in the order they were said, each change once. */
const changes = (said: Said) => said.filter((x, i) => i === 0 || x.left !== said[i - 1].left);
const values = (said: Said) => changes(said).map((x) => x.left);
const ups = (said: Said) => values(said).filter((v, i, all) => i > 0 && v !== null && all[i - 1] !== null && v > (all[i - 1] as number));

/** The same numbers every run (mulberry32). */
function random(seed: number) {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

describe("the time an upload still takes", () => {
  it("is said about five seconds after bytes began to move, not before", () => {
    const { said } = upload(12, 400 * MB, MB);
    const first = said.find((x) => x.left !== null)!;
    // (Second 1 is the first that saw bytes move.)
    expect(first).toEqual({ at: 1 + MEASURE_MS / 1000, left: 7 });
  });

  it("runs down minute by minute, and once each, at a steady speed", () => {
    const { said } = upload(600, 600 * MB, MB);
    expect(values(said)).toEqual([null, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]);
    // What it said was true when it was said: never more than a minute off.
    for (const { at, left } of said) {
      if (left !== null) expect(Math.abs(left - (600 - at) / 60), `second ${at}`).toBeLessThanOrEqual(1.1);
    }
  });

  it("changes at most every five seconds", () => {
    const next = random(7);
    const { said } = upload(900, 900 * MB, () => MB * (0.3 + 1.4 * next()));
    const at = changes(said)
      .filter((x) => x.left !== null && x.left > 0)
      .map((x) => x.at);
    expect(at.length).toBeGreaterThan(5);
    at.slice(1).forEach((t, i) => expect(t - at[i]).toBeGreaterThanOrEqual(HOLD_MS / 1000));
  });

  it("never goes up and down while the speed only swings", () => {
    for (let seed = 1; seed <= 40; seed++) {
      const next = random(seed);
      // Every second between 60 and 140 % of the average speed.
      const { said } = upload(1200, 900 * MB, () => MB * (0.6 + 0.8 * next()));
      expect(ups(said), `run ${seed}`).toEqual([]);
    }
  });

  it("hardly ever goes up where the speed swings for longer, as a phone's does", () => {
    let up = 0;
    for (let seed = 1; seed <= 40; seed++) {
      const next = random(seed);
      let now = MB;
      // A new speed every 15 seconds, between 60 and 140 % of the average.
      const { said } = upload(1200, 900 * MB, (s) => (s % 15 === 1 ? (now = MB * (0.6 + 0.8 * next())) : now));
      up += ups(said).length;
    }
    // 40 uploads of a quarter of an hour.
    expect(up).toBeLessThanOrEqual(4);
  });

  it("holds its value where the time left hangs between two", () => {
    // Slowing just so that about five minutes are left all the time.
    let sent = 0;
    const total = 600 * MB;
    const { said } = upload(400, total, (s) => {
      const now = ((total - sent) / 300) * (s % 2 ? 1.1 : 0.9);
      sent += now;
      return now;
    });
    expect(changes(said).filter((x) => x.at > 30).length).toBeLessThanOrEqual(1);
  });

  it("keeps its word through a short dip", () => {
    const { said } = upload(120, 600 * MB, (s) => (s >= 60 && s < 65 ? MB / 4 : MB));
    expect(ups(said)).toEqual([]);
  });

  it("says the new time once another speed lasts", () => {
    // Wi-Fi to a weak phone network after a minute: a fifth of the speed.
    const slower = upload(150, 600 * MB, (s) => (s < 60 ? MB : MB / 5));
    expect(slower.said[59].left).toBe(10);
    // 540 MB at 0.2 MB/s: 45 minutes, less what went out meanwhile.
    expect(slower.said[90].left).toBeGreaterThanOrEqual(40);
    expect(ups(slower.said).length).toBeLessThanOrEqual(2);
    const faster = upload(150, 600 * MB, (s) => (s < 60 ? MB / 5 : MB));
    expect(faster.said[59].left).toBe(50);
    expect(faster.said[90].left).toBeLessThanOrEqual(10);
    expect(ups(faster.said)).toEqual([]);
  });

  it("goes when no byte gets through for a while, and is measured anew after", () => {
    const stalled = upload(80, 600 * MB, (s) => (s > 40 && s <= 60 ? 0 : MB));
    const left = (s: number) => stalled.said[s].left;
    expect(left(40)).not.toBeNull();
    // Still there while it may just be a slow moment …
    expect(left(40 + STALL_MS / 1000 - 1)).not.toBeNull();
    // … gone from then on, and nothing for the first seconds after it.
    for (let s = 40 + STALL_MS / 1000; s < 61 + MEASURE_MS / 1000; s++) expect(left(s), `second ${s}`).toBeNull();
    expect(left(61 + MEASURE_MS / 1000)).toBe(10);
  });

  it("is hidden while the upload waits for the connection", () => {
    const { said } = upload(60, 600 * MB, (s) => (s >= 20 && s < 40 ? 0 : MB), { waiting: (s) => s >= 20 && s < 40 });
    expect(said[19].left).not.toBeNull();
    for (let s = 20; s < 40; s++) expect(said[s].left, `second ${s}`).toBeNull();
    // (Second 40 is the first look, 41 the first that sees bytes move.)
    expect(said[41 + MEASURE_MS / 1000 - 1].left).toBeNull();
    expect(said[41 + MEASURE_MS / 1000].left).toBe(10);
  });

  it("doesn't take what a resumed upload had stored for its speed", () => {
    const { said } = upload(20, 1000 * MB, MB, { stored: 700 * MB });
    // 300 MB at 1 MB/s: five minutes, not a moment.
    expect(values(said)).toEqual([null, 5]);
  });

  it("doesn't take a filled send buffer for the speed", () => {
    // 8 MB are gone at once, then 0.2 MB a second get through.
    const { said } = upload(20, 128 * MB, (s) => (s === 1 ? 8 * MB : MB / 5));
    expect(values(said)).toEqual([null, 10]);
  });

  it("starts over when stored bytes have to go again", () => {
    const first = upload(30, 600 * MB, MB);
    expect(first.meter.left).toBe(10);
    // A part failed: 16 MB back.
    const back = measure(first.meter, { at: 31_000, sent: first.sent - 16 * MB, total: 600 * MB });
    expect(back.left).toBeNull();
    const again = upload(10, 600 * MB, MB, { stored: first.sent - 16 * MB, meter: back, from: 32 });
    expect(values(again.said)).toEqual([null, 10]);
  });

  it("starts over after the page slept", () => {
    const first = upload(30, 600 * MB, MB);
    const woken: Look = { at: 30_000 + 600_000, sent: first.sent + 2 * MB, total: 600 * MB };
    expect(measure(first.meter, woken).left).toBeNull();
    // A clock that went back is no measurement either.
    expect(measure(first.meter, { ...woken, at: 1_000 }).left).toBeNull();
  });

  it("says nothing about an upload that is over in a moment", () => {
    const seconds = 6 + BRIEF_MS / 1000 - 1;
    const { said } = upload(seconds, seconds * MB, MB);
    expect(values(said)).toEqual([null]);
  });

  it("says “any moment now” when all bytes are out", () => {
    const { said } = upload(300, 200 * MB, MB);
    expect(said[200].left).toBe(0);
    expect(said[300].left).toBe(0);
  });

  it("says nothing about a connection that barely moves", () => {
    const total = 10_000 * MB;
    const { said } = upload(60, total, total / ((LONGEST_MIN + 60) * 60));
    expect(values(said)).toEqual([null]);
  });
});

describe("the minutes as they are said", () => {
  it.each([
    [0.01, 0],
    [0.5, 0],
    [0.51, 1],
    [1, 1],
    [1.02, 2],
    [5.4, 6],
    [19.2, 20],
    [20.1, 25],
    [62, 65],
  ])("%s min → %s", (minutes, said) => expect(sayMinutes(minutes)).toBe(said));
});
