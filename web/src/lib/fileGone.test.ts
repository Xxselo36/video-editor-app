// A picked file that can't be read any more (fileGone): when it counts as gone.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { describeError, toCoded } from "@/lib/errors";
import { translate } from "@/i18n";
import { fileGoneError, fileIsGone, LOOK_AGAIN_MS, READ_WITHIN_MS } from "./fileGone";

type Read = "ok" | "empty" | "NotReadableError" | "NotFoundError" | "never";
/** A file whose reads end like `reads`, one after the other (the last one goes on). */
function file(...reads: Read[]) {
  const asked: number[] = [];
  const blob = {
    slice: (a: number) => ({
      arrayBuffer: () => {
        asked.push(a);
        const how = reads.length > 1 ? reads.shift()! : reads[0];
        if (how === "never") return new Promise(() => {});
        if (how === "ok" || how === "empty") return Promise.resolve(new ArrayBuffer(how === "ok" ? 1 : 0));
        return Promise.reject(new DOMException("The requested file could not be read", how));
      },
    }),
  } as unknown as Blob;
  return { blob, asked };
}

let online = true;
beforeEach(() => {
  online = true;
  vi.useFakeTimers();
  vi.stubGlobal("navigator", {
    get onLine() {
      return online;
    },
  });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("fileIsGone", () => {
  it.each(["empty", "NotReadableError", "NotFoundError"] as const)("%s, twice: gone (Chromium's deleted and changed file, WebKit's)", async (how) => {
    const f = file(how);
    const gone = fileIsGone(f.blob, 32);
    await vi.advanceTimersByTimeAsync(LOOK_AGAIN_MS - 1);
    expect(f.asked).toEqual([32]); // the second look comes a moment later
    await vi.advanceTimersByTimeAsync(1);
    expect(await gone).toBe(true);
    expect(f.asked).toEqual([32, 32]);
  });

  it("read at once: nothing to wait for", async () => {
    const f = file("ok");
    expect(await fileIsGone(f.blob)).toBe(false);
    expect(f.asked).toHaveLength(1);
  });

  it("there again a moment later (a drive that woke up)", async () => {
    const gone = fileIsGone(file("NotReadableError", "ok").blob);
    await vi.advanceTimersByTimeAsync(LOOK_AGAIN_MS);
    expect(await gone).toBe(false);
  });

  it("no answer at all: not known to be gone", async () => {
    const gone = fileIsGone(file("never").blob);
    await vi.advanceTimersByTimeAsync(READ_WITHIN_MS);
    expect(await gone).toBe(false);
  });

  it("offline nobody is asked, nor believed: WebKit can't read a file then", async () => {
    online = false;
    const f = file("NotReadableError");
    expect(await fileIsGone(f.blob)).toBe(false);
    expect(f.asked).toEqual([]);
    online = true;
    const gone = fileIsGone(f.blob);
    await vi.advanceTimersByTimeAsync(LOOK_AGAIN_MS / 2);
    online = false; // the connection went between the two looks
    await vi.advanceTimersByTimeAsync(LOOK_AGAIN_MS / 2);
    expect(await gone).toBe(false);
  });

  it("a cancel ends the wait", async () => {
    const ctl = new AbortController();
    const gone = fileIsGone(file("empty").blob, 0, ctl.signal);
    await vi.advanceTimersByTimeAsync(10);
    ctl.abort();
    expect(await gone).toBe(false);
  });
});

describe("fileGoneError", () => {
  it("has a code of its own, whose words name the way on", () => {
    expect(toCoded(fileGoneError()).code).toBe("file_gone");
    expect(describeError(fileGoneError(), (k, v) => translate("en", k, v))).toBe(
      "We can't get at the file any more. Choose the same video again to continue.",
    );
  });
});
