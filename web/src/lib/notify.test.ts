// lib/notify: when a page notification can be shown at all (the jobs
// store keeps a hidden tab polling only then), and what it shows.
import { afterEach, beforeEach, expect, it, vi } from "vitest";

let made: { title: string; body?: string; tag?: string }[] = [];
let throws = false;
class FakeNotification {
  static permission = "granted";
  onclick: (() => void) | null = null;
  constructor(title: string, opts?: { body?: string; tag?: string }) {
    if (throws) throw new TypeError("Illegal constructor");
    made.push({ title, body: opts?.body, tag: opts?.tag });
  }
  close() {}
}

async function load(hidden = true) {
  vi.resetModules();
  vi.stubGlobal("Notification", FakeNotification);
  vi.stubGlobal("document", { visibilityState: hidden ? "hidden" : "visible" });
  vi.stubGlobal("window", { focus() {} });
  return import("./notify");
}

beforeEach(() => {
  made = [];
  throws = false;
  FakeNotification.permission = "granted";
  vi.stubGlobal("navigator", { userAgentData: { mobile: false } });
});
afterEach(() => vi.unstubAllGlobals());

it("allowed on a desktop browser; shows with the project's tag only while hidden", async () => {
  const n = await load();
  expect(n.notificationsGranted()).toBe(true);
  n.notifyIfHidden("CleoCuts — your video is ready", "Mein Vlog", "cleocuts-ready-A");
  expect(made).toEqual([{ title: "CleoCuts — your video is ready", body: "Mein Vlog", tag: "cleocuts-ready-A" }]);
  const visible = await load(false);
  made = [];
  visible.notifyIfHidden("t", "b");
  expect(made).toEqual([]);
});

it("not without the permission, nor without the API (iOS Safari)", async () => {
  FakeNotification.permission = "default";
  expect((await load()).notificationsGranted()).toBe(false);
  vi.stubGlobal("Notification", undefined);
  expect((await import("./notify")).notificationsGranted()).toBe(false);
});

it("not Chromium on a phone: it grants the permission but can't show a page notification", async () => {
  vi.stubGlobal("navigator", { userAgentData: { mobile: true } });
  expect((await load()).notificationsGranted()).toBe(false);
});

it("not after the constructor threw once (another browser without page notifications)", async () => {
  const n = await load();
  throws = true;
  n.notifyIfHidden("t", "b");
  expect(n.notificationsGranted()).toBe(false);
});
