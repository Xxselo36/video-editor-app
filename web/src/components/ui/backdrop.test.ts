// The second tap of a double tap that opened a window (e2e/double-tap has
// the windows themselves, on three devices).
import { describe, expect, it } from "vitest";
import { SAME_SPOT_PX, SECOND_TAP_MS, secondTap } from "./backdrop";

const opened = { at: 1000, x: 300, y: 40 };
const click = (ms: number, x = 300, y = 40, detail = 1) => ({ timeStamp: 1000 + ms, clientX: x, clientY: y, detail });

describe("the second tap of the double tap that opened a window", () => {
  it("on its backdrop, wherever it lands, while a double tap lasts", () => {
    for (const ms of [0, 140, 300, SECOND_TAP_MS - 1]) expect(secondTap(click(ms, 8, 700), opened, true)).toBe(true);
    // Tapped before the window was drawn, handed on after it.
    expect(secondTap(click(-60), opened, true)).toBe(true);
    // A moment later it is a click beside the window.
    expect(secondTap(click(SECOND_TAP_MS), opened, true)).toBe(false);
  });

  it("on one of its buttons: only where the opening tap was", () => {
    expect(secondTap(click(140, 300 + SAME_SPOT_PX, 40), opened, false)).toBe(true);
    expect(secondTap(click(140, 300 + SAME_SPOT_PX + 1, 40), opened, false)).toBe(false);
    expect(secondTap(click(SECOND_TAP_MS), opened, false)).toBe(false);
  });

  it("never the click of a key, nor any where no tap opened it", () => {
    expect(secondTap(click(10, 0, 0, 0), { at: 1000, x: 0, y: 0 }, false)).toBe(false);
    expect(secondTap(click(10), { at: 1000, x: NaN, y: NaN }, false)).toBe(false);
  });
});
