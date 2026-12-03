// "App aufs Handy" (lib/installPrompt): the browser's install prompt kept
// from the start, used once, gone when installed — and what the offer then
// is on an Android phone (lib/installOffer: its own tests).
import { afterEach, describe, expect, it, vi } from "vitest";
import { installOffer, type InstallEnv } from "./installOffer";
import { _resetInstallForTests, captureInstallPrompt, getInstallState, promptInstall, subscribeInstall } from "./installPrompt";

afterEach(() => _resetInstallForTests());

/** Chromium's event: prompt() and the user's choice. */
function promptEvent(outcome: "accepted" | "dismissed") {
  const e = new Event("beforeinstallprompt") as Event & {
    prompt: () => Promise<void>;
    userChoice: Promise<{ outcome: string }>;
  };
  e.prompt = vi.fn(async () => {});
  e.userChoice = Promise.resolve({ outcome });
  return e;
}

const ANDROID =
  "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";
/** An Android phone's window, as lib/installOffer reads it. */
const android: InstallEnv = {
  matchMedia: (q) => ({ matches: q === "(pointer: coarse)" }),
  navigator: { userAgent: ANDROID, maxTouchPoints: 5 },
};

describe("the install prompt", () => {
  it("is kept from the event on, prompts once, and the installed app ends the offer", async () => {
    const win = new EventTarget();
    captureInstallPrompt(win);
    const seen: boolean[] = [];
    subscribeInstall(() => seen.push(getInstallState().canPrompt));
    expect(getInstallState()).toEqual({ canPrompt: false, installed: false });

    const e = promptEvent("accepted");
    win.dispatchEvent(e);
    expect(getInstallState()).toEqual({ canPrompt: true, installed: false });
    expect(await promptInstall()).toBe("accepted");
    expect(e.prompt).toHaveBeenCalledTimes(1);
    expect(getInstallState()).toEqual({ canPrompt: false, installed: true });
    // Used: a second tap has nothing to prompt.
    expect(await promptInstall()).toBe("unavailable");
    expect(e.prompt).toHaveBeenCalledTimes(1);
    expect(seen).toContain(true);
  });

  it("dismissed: the event is spent, the offer falls back to the browser menu", async () => {
    const win = new EventTarget();
    captureInstallPrompt(win);
    win.dispatchEvent(promptEvent("dismissed"));
    expect(await promptInstall()).toBe("dismissed");
    expect(getInstallState()).toEqual({ canPrompt: false, installed: false });
    expect(installOffer(android, getInstallState())).toBe("menu");
  });

  it("appinstalled (from the browser's own menu too) ends the offer", () => {
    const win = new EventTarget();
    captureInstallPrompt(win);
    win.dispatchEvent(promptEvent("accepted"));
    win.dispatchEvent(new Event("appinstalled"));
    expect(getInstallState()).toEqual({ canPrompt: false, installed: true });
    expect(installOffer(android, getInstallState())).toBe("installed");
  });

  it("listens once per window, and ignores an event without prompt()", () => {
    const win = new EventTarget();
    const add = vi.spyOn(win, "addEventListener");
    captureInstallPrompt(win);
    captureInstallPrompt(win);
    expect(add).toHaveBeenCalledTimes(2); // beforeinstallprompt + appinstalled, once
    win.dispatchEvent(new Event("beforeinstallprompt"));
    expect(getInstallState().canPrompt).toBe(false);
  });

  it("a prompt() that throws (not within a tap) leaves no offer behind", async () => {
    const win = new EventTarget();
    captureInstallPrompt(win);
    const e = promptEvent("accepted");
    e.prompt = vi.fn(async () => {
      throw new DOMException("not allowed", "NotAllowedError");
    });
    win.dispatchEvent(e);
    expect(await promptInstall()).toBe("unavailable");
    expect(getInstallState()).toEqual({ canPrompt: false, installed: false });
  });
});
