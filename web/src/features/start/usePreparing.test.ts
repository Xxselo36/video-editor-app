// When "Preparing video…" may show: once the chooser has closed, never while
// it is open. The orders of events are those of an iPhone (Safari 26.4, Dec
// 2026: the owner's recording, measured in the simulator).
import { describe, expect, it } from "vitest";
import { onceChooserCloses } from "./usePreparing";

function page() {
  let now = 50_000;
  const win = new EventTarget();
  const said = { closed: 0 };
  return {
    said,
    open: () => onceChooserCloses(() => said.closed++, win, () => now),
    after: (ms: number, event?: "blur" | "focus") => {
      now += ms;
      if (event) win.dispatchEvent(new Event(event));
    },
  };
}

describe("the chooser has closed", () => {
  it("the page gets the focus back after the chooser took it", () => {
    const p = page();
    p.open();
    p.after(1400, "blur");
    expect(p.said.closed).toBe(0);
    p.after(8000, "focus");
    expect(p.said.closed).toBe(1);
    // Once.
    p.after(100, "blur");
    p.after(5000, "focus");
    expect(p.said.closed).toBe(1);
  });

  it("the tap's own focus, or the one of the menu before, says nothing: the menu has just opened", () => {
    const p = page();
    p.open();
    p.after(40, "focus");
    expect(p.said.closed).toBe(0);
    p.after(1300, "blur");
    expect(p.said.closed).toBe(0);
    // It closes later.
    p.after(3000, "focus");
    expect(p.said.closed).toBe(1);
  });

  it("a tap the closing menu swallows (blur and focus at once, nothing opens): nothing to say", () => {
    const p = page();
    p.open();
    p.after(160, "blur");
    p.after(20, "focus");
    p.after(60_000);
    expect(p.said.closed).toBe(0);
  });

  it("stopped (a file, a cancel): a late focus says nothing", () => {
    const p = page();
    const stop = p.open();
    p.after(1400, "blur");
    p.after(900);
    stop();
    p.after(50, "focus");
    expect(p.said.closed).toBe(0);
  });
});
