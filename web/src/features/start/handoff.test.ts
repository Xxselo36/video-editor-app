// "Anderes Video wählen" on a refused Projects tile hands the picked file
// to the start screen (./handoff): taken once, not after a long while.
import { describe, expect, it } from "vitest";
import { handOver, takeHandedOver } from "./handoff";

const file = (name: string) => new File([new Uint8Array(8)], name, { type: "video/mp4" });

describe("handoff", () => {
  it("hands a file to the next start screen, once", () => {
    const f = file("next.mp4");
    handOver(f, 1000);
    expect(takeHandedOver(2000)).toBe(f);
    expect(takeHandedOver(2001)).toBeNull();
  });

  it("the latest pick wins", () => {
    handOver(file("a.mp4"), 0);
    const b = file("b.mp4");
    handOver(b, 10);
    expect(takeHandedOver(20)).toBe(b);
  });

  it("a file nobody took within a minute is dropped (a navigation that didn't happen)", () => {
    handOver(file("late.mp4"), 0);
    expect(takeHandedOver(60_001)).toBeNull();
    expect(takeHandedOver(60_002)).toBeNull();
  });
});
