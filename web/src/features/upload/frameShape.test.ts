// The shape of this device's frame of a picked video (./uploadState,
// noted by ./grabFrame): the Vorschau of a landscape original Cleo works
// on takes its 16:9 frame from it before the analysis made the filmstrip.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { frameIsWide, moveThumb, noteFrameSize, setThumb, takeThumb } from "./uploadState";

let revoked: string[] = [];
beforeEach(() => {
  revoked = [];
  vi.spyOn(URL, "revokeObjectURL").mockImplementation((u: string) => void revoked.push(u));
});

describe("a local frame's shape", () => {
  it("wider than high, or not; unknown without a size", () => {
    noteFrameSize("blob:land", 320, 180);
    noteFrameSize("blob:tall", 180, 320);
    noteFrameSize("blob:square", 200, 200);
    noteFrameSize("blob:none", 0, 0);
    expect(frameIsWide("blob:land")).toBe(true);
    expect(frameIsWide("blob:tall")).toBe(false);
    expect(frameIsWide("blob:square")).toBe(false);
    expect(frameIsWide("blob:none")).toBeNull();
    expect(frameIsWide("blob:other")).toBeNull();
    expect(frameIsWide(null)).toBeNull();
  });

  it("goes with its upload to the job; let go with the frame", async () => {
    noteFrameSize("blob:a", 1920, 1080);
    setThumb("upl-1", "blob:a");
    moveThumb("upl-1", "job1");
    expect(frameIsWide("blob:a")).toBe(true);
    // Another frame for the job: the old one is revoked, its shape forgotten.
    noteFrameSize("blob:b", 1080, 1920);
    setThumb("job1", "blob:b");
    expect(revoked).toEqual(["blob:a"]);
    expect(frameIsWide("blob:a")).toBeNull();
    expect(frameIsWide("blob:b")).toBe(false);
    // Taken for a retry: not revoked, the shape stays with the URL.
    await expect(takeThumb("job1")).resolves.toBe("blob:b");
    expect(frameIsWide("blob:b")).toBe(false);
  });
});
