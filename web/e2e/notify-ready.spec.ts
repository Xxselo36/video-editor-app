/**
 * "Your video is ready" (lib/notify, features/jobs/jobsStore): the upload
 * asks for notifications, and when Cleo finishes while the tab isn't in
 * view, the browser shows one, in the visitor's language, with the
 * project's name (as its row shows it). The poll goes on in the hidden
 * tab for that, also on the project page (whose own poll pauses). In
 * view: none (the page shows it). Before 2026-11-30 the v2 app asked for
 * the permission but never notified.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { WEB } from "./support/env";
import { chooseFile, jobCard, openWithStorage, startGo } from "./support/app";

type Shown = { title: string; body?: string };

/** Notifications allowed (a recording stand-in for the browser's), the
 *  visitor's language German, and a switch for "the tab is hidden"
 *  (headless Chromium never hides a page by itself). */
async function prepare(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as { __shown: Shown[]; __hidden: boolean };
    w.__shown = [];
    w.__hidden = false;
    class RecordedNotification {
      static permission = "granted";
      static requestPermission = async () => "granted";
      onclick: (() => void) | null = null;
      constructor(title: string, opts?: { body?: string }) {
        w.__shown.push({ title, body: opts?.body });
      }
      close() {}
    }
    Object.defineProperty(window, "Notification", { value: RecordedNotification, configurable: true, writable: true });
    Object.defineProperty(document, "hidden", { get: () => w.__hidden, configurable: true });
    Object.defineProperty(document, "visibilityState", {
      get: () => (w.__hidden ? "hidden" : "visible"),
      configurable: true,
    });
    try {
      localStorage.setItem("cleocuts.lang", "de");
    } catch {
      /* storage blocked: English */
    }
  });
}

const shown = (page: Page) => page.evaluate(() => (window as unknown as { __shown: Shown[] }).__shown);

async function setHidden(page: Page, hidden: boolean) {
  await page.evaluate((h) => {
    (window as unknown as { __hidden: boolean }).__hidden = h;
    document.dispatchEvent(new Event("visibilitychange"));
  }, hidden);
}

/** Upload `name` (the stub analyses it in `seconds`) and land on Projects. */
async function upload(page: Page, stub: import("./support/fixtures").Stub, name: string, seconds: number) {
  await stub.config({ by_filename: { [name]: { analysis_seconds: seconds } } });
  const media = await stub.media("grid.mp4");
  await openWithStorage(page, "/app/new", { "cleocuts.lang": "de" });
  await chooseFile(page, { name, mimeType: "video/mp4", buffer: media });
  await startGo(page);
  await expect(page).toHaveURL(`${WEB}/app`, { timeout: 60_000 });
  const row = jobCard(page, name.replace(/\.mp4$/, ""));
  await expect(row).toHaveAttribute("data-state", "processing", { timeout: 60_000 });
  return row;
}

test.describe("your video is ready", { tag: "@editor-v2" }, () => {
  // Chromium on a phone (pixel7) can't show page notifications: none, and
  // no hidden-tab polling for them (lib/notify) — the last test.
  test("finished while the tab is hidden: one notification, in German, with the project's name", async ({
    page,
    stub,
    isMobile,
  }) => {
    test.skip(isMobile, "Chromium on a phone: no page notifications");
    await prepare(page);
    const row = await upload(page, stub, "benachrichtigt.mp4", 30);
    await setHidden(page, true);
    await expect.poll(() => shown(page), { timeout: 60_000 }).toHaveLength(1);
    const [n] = await shown(page);
    expect(n.title).toBe("CleoCuts — dein Video ist fertig");
    expect(n.body).toBe("benachrichtigt");
    // Back in view: the row is ready, and nothing more is shown.
    await setHidden(page, false);
    await expect(row).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
    await page.waitForTimeout(3000);
    expect(await shown(page)).toHaveLength(1);
  });

  test("on the project page (its own poll pauses while hidden): told all the same", async ({ page, stub, isMobile }) => {
    test.skip(isMobile, "Chromium on a phone: no page notifications");
    await prepare(page);
    const row = await upload(page, stub, "auf-der-seite.mp4", 60);
    await row.getByTestId("job-card-open").click();
    await expect(page).toHaveURL(/\/app\/p\/[0-9a-f]+$/);
    await expect(page.getByTestId("project")).toHaveAttribute("data-status", "processing", { timeout: 30_000 });
    await setHidden(page, true);
    await expect.poll(() => shown(page), { timeout: 90_000 }).toHaveLength(1);
    const [n] = await shown(page);
    expect(n.title).toBe("CleoCuts — dein Video ist fertig");
    expect(n.body).toBe("auf-der-seite");
    await setHidden(page, false);
    await expect(page.getByTestId("project")).toHaveAttribute("data-status", "awaiting_review", { timeout: 30_000 });
  });

  test("Chromium on a phone: finished while hidden, no notification and no permission prompt", async ({
    page,
    stub,
    isMobile,
  }) => {
    test.skip(!isMobile, "the phone case");
    await prepare(page);
    await page.addInitScript(() => {
      const w = window as unknown as { __asked: number };
      w.__asked = 0;
      (window.Notification as unknown as { permission: string }).permission = "default";
      (window.Notification as unknown as { requestPermission: () => Promise<string> }).requestPermission = async () => {
        w.__asked++;
        return "granted";
      };
    });
    const row = await upload(page, stub, "am-handy.mp4", 15);
    await setHidden(page, true);
    await page.waitForTimeout(25_000);
    await setHidden(page, false);
    await expect(row).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
    expect(await shown(page)).toEqual([]);
    expect(await page.evaluate(() => (window as unknown as { __asked: number }).__asked)).toBe(0);
  });

  test("finished while the tab is in view: no notification", async ({ page, stub }) => {
    await prepare(page);
    const row = await upload(page, stub, "im-blick.mp4", 8);
    await expect(row).toHaveAttribute("data-state", "ready", { timeout: 60_000 });
    await page.waitForTimeout(3000);
    expect(await shown(page)).toEqual([]);
  });
});
