/**
 * What New video and Choose captions say about an upload before it is over
 * (features/start FilmTip, PickScreen, UploadStatus):
 * - the filming tip, once per device, above the card;
 * - both length limits where a video in 1080p at 30 fps may be longer;
 * - a video over a limit: its own length or size, and what goes instead;
 * - how long the upload still takes, apart from the minutes it uses (those:
 *   e2e/access.spec.ts, accounts on).
 *
 * GET /config has both length limits, 60 and 30 minutes, as the server
 * answers by default; `config` changes one for a page.
 */
import fs from "node:fs";
import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./support/fixtures";
import { API } from "./support/env";
import { chooseFile, horizontalOverflow, LANG_KEY, LANGS, openWithStorage, readStorage, storedJobs, TIP_SEEN } from "./support/app";
import { mov, recording, UHD60 } from "./support/recording";
import { ANDROID_UA, IPHONE_UA } from "./support/vorschau";

const tip = (page: Page) => page.getByTestId("film-tip");
const card = (page: Page) => page.getByTestId("upload-dropzone");
/** "Choose video" as it shows (the card's button lies over all of it). */
const pill = (page: Page) => card(page).locator("[data-variant]");
const refusal = (page: Page) => page.getByTestId("start-pick-error");

/** New video on a device that never picked one here. */
const firstVisit = (page: Page, storage: Record<string, unknown> = {}) => openWithStorage(page, "/app/new", { [TIP_SEEN]: null, ...storage });

/** GET /config with another size limit, or the same length limit for every
 *  video. */
async function config(page: Page, change: { max_upload_bytes?: number; oneLength?: number }) {
  await page.route(`${API}/config`, async (route) => {
    const r = await route.fetch();
    const body = (await r.json()) as { limits: { max_upload_bytes: number; max_seconds: number; light: { max_seconds: number } } };
    if (change.max_upload_bytes) body.limits.max_upload_bytes = change.max_upload_bytes;
    if (change.oneLength) body.limits.max_seconds = body.limits.light.max_seconds = change.oneLength;
    await route.fulfill({ response: r, json: body });
  });
}

/** Everything of an upload that leaves the page. */
function uploads(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.url().startsWith(`${API}/uploads/`) || (r.method() === "POST" && r.url() === `${API}/jobs`)) sent.push(r.url());
  });
  return sent;
}

/** How far `el` ends above a phone's tab bar (≥ 0: in view). */
async function clearOfBar(page: Page, el: Locator) {
  const bar = (await page.getByTestId("tabbar").boundingBox())!;
  const box = (await el.boundingBox())!;
  return bar.y - (box.y + box.height);
}

test.describe("the filming tip above New video's card", () => {
  test("on a first visit until Got it, then never again @editor-v2", async ({ page, isMobile }) => {
    await config(page, { oneLength: 1800 });
    await firstVisit(page);
    await expect(tip(page).getByRole("heading", { level: 2 })).toHaveText("Film in 1080p at 30\u00a0fps");
    // One length limit: nothing of a longer one.
    await expect(tip(page)).toContainText("Your video uploads much faster. Exports are 1080p at most.");
    await expect(tip(page)).not.toContainText("60");
    // Above the card.
    const [above, below] = [(await tip(page).boundingBox())!, (await card(page).boundingBox())!];
    expect(above.y + above.height).toBeLessThan(below.y);
    // Whose settings: a computer names the iPhone; Android (this project's
    // phone) gets the tip without the iPhone's way.
    const path = page.getByTestId("film-tip-path");
    if (isMobile) await expect(path).toHaveCount(0);
    else await expect(path.getByRole("listitem")).toHaveText(["iPhone: Settings", "Camera", "Record Video", "1080p at 30\u00a0fps"]);
    const ok = page.getByTestId("film-tip-ok");
    // (As laid out: the page's short fade moves what a box measures.)
    expect(await ok.evaluate((el) => (el as HTMLElement).offsetHeight)).toBeGreaterThanOrEqual(44);
    // A look at it changes nothing for the next visit …
    expect(await readStorage(page, TIP_SEEN)).toBeNull();
    // … "Got it" does; by keyboard, the focus goes on to the card.
    await ok.focus();
    await page.keyboard.press("Enter");
    await expect(tip(page)).toHaveCount(0);
    await expect(page.locator("#start-choose")).toBeFocused();
    await page.reload();
    await expect(card(page)).toBeVisible();
    await page.waitForTimeout(500);
    await expect(tip(page)).toHaveCount(0);
  });

  test("the first video puts it away for good, also one that is refused; another file only for now @editor-v2", async ({ page, stub }) => {
    await firstVisit(page);
    await expect(tip(page)).toBeVisible();
    await chooseFile(page, { name: "notiz.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7") });
    await expect(refusal(page)).toBeVisible();
    await expect(tip(page)).toHaveCount(0);
    await page.reload();
    await expect(tip(page)).toBeVisible();
    // 31 minutes: over the limit.
    await chooseFile(page, { name: "lang.webm", mimeType: "video/webm", buffer: await stub.media("long.webm") });
    await expect(refusal(page)).toBeVisible();
    await expect(tip(page)).toHaveCount(0);
    await page.reload();
    await expect(card(page)).toBeVisible();
    await page.waitForTimeout(500);
    await expect(tip(page)).toHaveCount(0);
  });

  test.describe("on an iPhone", () => {
    test.use({ userAgent: IPHONE_UA });

    test("its own way through the settings, and 60 minutes where there are two limits @editor-v2", async ({ page }) => {
      await firstVisit(page, { [LANG_KEY]: "de" });
      await expect(tip(page).getByRole("heading", { level: 2 })).toHaveText("Film am besten in 1080p mit 30\u00a0fps");
      await expect(tip(page)).toContainText(
        "Dann lädt dein Video viel schneller hoch und darf 60 statt 30 Minuten lang sein. Exportiert wird höchstens in 1080p.",
      );
      await expect(page.getByTestId("film-tip-path").getByRole("listitem")).toHaveText([
        "Einstellungen",
        "Kamera",
        "Video aufnehmen",
        "1080p mit 30\u00a0fps",
      ]);
      await expect(page.getByTestId("film-tip-ok")).toHaveText("Verstanden");
    });

    test("never pushes Choose video or the terms under the tab bar @editor-v2", async ({ page, isMobile }) => {
      test.skip(!isMobile, "a phone's tab bar");
      await firstVisit(page, { [LANG_KEY]: "de" });
      await expect(page.getByTestId("start-limits-other")).toBeVisible();
      const terms = card(page).getByTestId("upload-terms");
      // An iPhone 13/14 and 15 in Safari, taller phones, and a 4.7-inch
      // iPhone in Safari (there only the card's foot is under the bar).
      for (const [width, height] of [
        [390, 664],
        [393, 659],
        [390, 844],
        [412, 839],
        [375, 548],
      ]) {
        const at = `${width} × ${height}`;
        await page.setViewportSize({ width, height });
        await expect.poll(() => clearOfBar(page, pill(page)), { message: `Choose video, ${at}` }).toBeGreaterThanOrEqual(0);
        await expect.poll(() => clearOfBar(page, terms), { message: `terms, ${at}` }).toBeGreaterThanOrEqual(0);
        if (height > 600) await expect.poll(() => clearOfBar(page, card(page)), { message: `card, ${at}` }).toBeGreaterThanOrEqual(0);
        expect(await horizontalOverflow(page), at).toBeLessThanOrEqual(1);
      }
      // Also in a face wider than any phone's, where the tip takes a line
      // more (DejaVu Sans, what CI's WebKit draws with).
      await page.addStyleTag({ content: '*, *::before, *::after { font-family: "DejaVu Sans", Verdana, sans-serif !important; }' });
      for (const [width, height] of [
        [390, 664],
        [375, 548],
      ]) {
        const at = `wide face, ${width} × ${height}`;
        await page.setViewportSize({ width, height });
        await expect.poll(() => clearOfBar(page, pill(page)), { message: `Choose video, ${at}` }).toBeGreaterThanOrEqual(0);
        await expect.poll(() => clearOfBar(page, terms), { message: `terms, ${at}` }).toBeGreaterThanOrEqual(0);
      }
    });
  });
});

// Safari's engine as an iPhone (the iphone project; also a run on pixel7).
test("in Safari on an iPhone: the tip, Choose video and the terms in one view, both limits without a stray dot @editor-v2 @safari", async ({ page, isMobile }) => {
  test.skip(!isMobile, "a phone's tab bar");
  await firstVisit(page, { [LANG_KEY]: "de" });
  await expect(tip(page)).toContainText("darf 60 statt 30 Minuten lang sein");
  await expect(page.getByTestId("start-limits-other")).toBeVisible();
  for (const [width, height] of [
    [393, 659],
    [390, 664],
    [375, 548],
  ]) {
    const at = `${width} × ${height}`;
    await page.setViewportSize({ width, height });
    await expect.poll(() => clearOfBar(page, pill(page)), { message: `Choose video, ${at}` }).toBeGreaterThanOrEqual(0);
    await expect.poll(() => clearOfBar(page, card(page).getByTestId("upload-terms")), { message: `terms, ${at}` }).toBeGreaterThanOrEqual(0);
  }
  // So narrow that the two limits take a line each: the dot between them
  // goes with its space.
  const dot = page.getByTestId("start-limits").locator("> [aria-hidden]");
  expect((await dot.boundingBox())!.width).toBeGreaterThan(8);
  await page.setViewportSize({ width: 320, height: 640 });
  await expect.poll(async () => (await dot.boundingBox())?.width ?? 0).toBe(0);
  expect(await horizontalOverflow(page)).toBeLessThanOrEqual(1);
  await page.getByTestId("film-tip-ok").click();
  await expect(tip(page)).toHaveCount(0);
});

test("phones: a first visit's tip and card take the skeleton's place, nothing taller @editor-v2", async ({ page, isMobile }) => {
  test.skip(!isMobile, "a phone's screen is filled down to the tab bar");
  await page.emulateMedia({ reducedMotion: "reduce" });
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  await page.route("**/_next/static/chunks/*.js", async (route) => {
    await held;
    await route.continue().catch(() => {});
  });
  await page.goto("/app/new", { waitUntil: "commit" });
  const shape = (await page.getByTestId("start-loading").locator("> *:visible").boundingBox())!;
  release();
  await expect(tip(page)).toBeVisible();
  const [first, last] = [(await tip(page).boundingBox())!, (await card(page).boundingBox())!];
  expect(Math.abs(first.y - shape.y)).toBeLessThanOrEqual(1);
  expect(Math.abs(last.y + last.height - (shape.y + shape.height))).toBeLessThanOrEqual(1);
});

test.describe("two length limits", () => {
  test("the caption names both, each on one line in every language @editor-v2", async ({ page, isMobile }) => {
    await openWithStorage(page, "/app/new", { [LANG_KEY]: "de" });
    const both = page.getByTestId("start-limits");
    await expect(both).toHaveText("1080p mit 30\u00a0fps: bis 60\u00a0Min. sonst bis 30\u00a0Min.");
    await expect(page.locator("#start-choose")).toHaveAccessibleDescription(
      /^1080p mit 30\sfps: bis 60\sMin\. sonst bis 30\sMin\. Mit dem Hochladen/,
    );
    test.skip(!isMobile, "a wide card has room for both");
    for (const lang of LANGS) {
      await openWithStorage(page, "/app/new", { [LANG_KEY]: lang });
      if (lang !== "en") await expect(page.locator(`html[data-i18n~="${lang}"]`)).toHaveCount(1);
      await expect(page.getByTestId("start-limits-other")).toBeVisible();
      for (const width of [320, 360, 390]) {
        await page.setViewportSize({ width, height: 740 });
        const at = `${lang}, ${width} px`;
        const lines = await both.evaluate((el) => {
          const frame = el.closest('[data-testid="upload-dropzone"]')!.getBoundingClientRect();
          const parts = [...el.querySelectorAll<HTMLElement>("[id]")].map((p) => p.getBoundingClientRect());
          const dot = el.querySelector<HTMLElement>("[aria-hidden]")!.getBoundingClientRect();
          return {
            rows: parts.map((p) => Math.round(p.height / parseFloat(getComputedStyle(el).fontSize))),
            wraps: parts[1].top > parts[0].bottom - 1,
            dot: dot.width,
            air: Math.min(...parts.flatMap((p) => [p.left - frame.left, frame.right - p.right])),
          };
        });
        // Neither limit breaks inside, both stay clear of the card's sides …
        expect(lines.rows, at).toEqual([1, 1]);
        expect(lines.air, at).toBeGreaterThanOrEqual(width === 320 ? 2 : 6);
        // … and the dot between them is only there on one line.
        if (lines.wraps) expect(lines.dot, at).toBe(0);
        else expect(lines.dot, at).toBeGreaterThan(8);
        expect(await horizontalOverflow(page), at).toBeLessThanOrEqual(1);
      }
    }
  });

  test("a 4K video of 42 minutes is refused with both of them, one in 1080p at 30 fps only after 60 @editor-v2", async ({ page }) => {
    await openWithStorage(page, "/app/new", { [LANG_KEY]: "de" });
    const sent = uploads(page);
    await chooseFile(page, mov("IMG_4182.MOV", recording(42, UHD60)));
    await expect(refusal(page)).toHaveText(
      "Dieses Video ist 42\u00a0Min. lang. Bis 60\u00a0Min. gehen nur in 1080p mit 30\u00a0fps, sonst bis\u00a030. Kürze es oder teil es auf.",
    );
    await expect(refusal(page)).toHaveRole("alert");
    await chooseFile(page, mov("IMG_4183.MOV", recording(72)));
    await expect(refusal(page)).toHaveText("Dieses Video ist 72\u00a0Min. lang. Es gehen bis zu\u00a060. Kürze es oder teil es auf.");
    expect(sent).toEqual([]);
    expect(await storedJobs(page)).toEqual([]);
    // 42 minutes in 1080p at 30 fps are taken.
    await chooseFile(page, mov("IMG_4184.MOV", recording(42)));
    await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  });
});

test.describe("a video over the size limit", () => {
  // 14.2 GB on disk, without their zeros (a sparse file).
  const big = async (path: string, header: Buffer) => {
    fs.writeFileSync(path, header);
    fs.truncateSync(path, 14_200_000_000);
    return path;
  };
  const TOO_BIG = "This video is 14.2\u00a0GB. The limit is 10\u00a0GB. Shorten it or export it smaller.";

  test("its size and the limit; that an hour of 1080p fits only where the video is above it @editor-v2", async ({ page }, info) => {
    await config(page, { max_upload_bytes: 10e9 });
    await openWithStorage(page, "/app/new");
    await expect(page.getByTestId("start-limits-other")).toBeVisible();
    const sent = uploads(page);
    const file = await big(info.outputPath("gross.MOV"), recording(17, UHD60));
    await chooseFile(page, file);
    await expect(refusal(page)).toHaveText(`${TOO_BIG} In 1080p at 30\u00a0fps a whole hour fits.`);
    await chooseFile(page, await big(file, recording(55)));
    await expect(refusal(page)).toHaveText(TOO_BIG);
    expect(sent).toEqual([]);
    fs.rmSync(file);
  });

  test.describe("on an iPhone", () => {
    test.use({ userAgent: IPHONE_UA });
    test("Pick anyway stays: iOS makes a smaller copy @editor-v2", async ({ page }, info) => {
      await config(page, { max_upload_bytes: 10e9 });
      await openWithStorage(page, "/app/new");
      await expect(page.getByTestId("start-limits-other")).toBeVisible();
      const file = await big(info.outputPath("gross.MOV"), recording(17, UHD60));
      await chooseFile(page, file);
      const hint = page.getByTestId("pick-missed");
      await expect(hint).toHaveAttribute("data-reason", "too-big");
      await expect(hint).toContainText("14.2 GB");
      await expect(hint.getByTestId("pick-anyway")).toBeVisible();
      await expect(refusal(page)).toHaveCount(0);
      fs.rmSync(file);
    });
  });
});

/**
 * R2 as the page sees it, its transfer driven by the page's clock: every
 * PUT moves `speed` bytes a second (`set`), 0: nothing gets through, null:
 * no connection. One part holds the whole file.
 */
async function fakeR2(page: Page) {
  await page.addInitScript(() => {
    const net = { speed: 0 as number | null };
    Object.assign(window, { __net: net });
    const Real = window.XMLHttpRequest;
    window.XMLHttpRequest = function () {
      const xhr = new Real();
      const open = xhr.open;
      xhr.open = (...args: unknown[]) => {
        if (!String(args[1]).startsWith("https://r2.test/")) return (open as (...a: unknown[]) => void).apply(xhr, args);
        let timer: ReturnType<typeof setInterval> | undefined;
        let status = 0;
        Object.defineProperty(xhr, "status", { get: () => status });
        xhr.abort = () => {
          clearInterval(timer);
          (xhr.onabort as (() => void) | null)?.();
        };
        xhr.send = (body) => {
          const total = body instanceof ArrayBuffer ? body.byteLength : (body as Blob).size;
          let loaded = 0;
          timer = setInterval(() => {
            if (net.speed === null) {
              clearInterval(timer);
              (xhr.onerror as (() => void) | null)?.();
              return;
            }
            if (net.speed === 0) return;
            loaded = Math.min(total, loaded + net.speed / 4);
            (xhr.upload.onprogress as ((e: object) => void) | null)?.({ lengthComputable: true, loaded, total });
            if (loaded < total) return;
            clearInterval(timer);
            status = 200;
            (xhr.upload.onload as (() => void) | null)?.();
            (xhr.onload as (() => void) | null)?.();
          }, 250);
        };
      };
      return xhr;
    } as unknown as typeof XMLHttpRequest;
  });
  await page.route(`${API}/uploads/multipart/*`, async (route) => {
    const call = route.request().url().split("/").pop();
    const { size } = (route.request().postDataJSON() ?? {}) as { size?: number };
    const url = "https://r2.test/up?partNumber=1";
    if (call === "init") {
      return route.fulfill({
        json: { ticket: "t1", storage_key: "uploads/e2e.mov", part_size: size, parts_total: 1, parts: [{ part_number: 1, url }] },
      });
    }
    if (call === "sign") return route.fulfill({ json: { parts: [{ part_number: 1, url }] } });
    return route.fulfill({ json: { ok: true } });
  });
  return {
    set: (speed: number | null) =>
      page.evaluate((v) => {
        (window as unknown as { __net: { speed: number | null } }).__net.speed = v;
      }, speed),
  };
}

test.describe("how long the upload still takes", () => {
  const left = (page: Page) => page.getByTestId("start-left");
  const status = (page: Page) => page.getByTestId("start-upload-status");
  /** Where the first style and (while the bytes go up: its hint goes with
   *  them) "Let's go" are: what the strip's lines come and go above. */
  const firstStyle = async (page: Page) => Math.round((await page.getByTestId("start-style-power").boundingBox())!.y);
  const below = async (page: Page) => [await firstStyle(page), Math.round((await page.getByTestId("start-go").boundingBox())!.y)];

  /** 7:15 minutes, 6 MB, picked; its upload at `speed` bytes a second. The
   *  page's clock stands from here on, but for runFor. */
  async function start(page: Page, speed: number, storage: Record<string, unknown> = {}) {
    await page.emulateMedia({ reducedMotion: "reduce" });
    const net = await fakeR2(page);
    await page.clock.install();
    await openWithStorage(page, "/app/new", storage);
    await net.set(speed);
    await chooseFile(page, mov("IMG_4182.MOV", recording(7.25, { media: 6_000_000 })));
    await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
    await expect(page.getByTestId("start-style-power")).toBeVisible();
    // Its first bytes are out (the clock ran by itself so far).
    await expect.poll(async () => page.evaluate(() => document.querySelector('[role="progressbar"]')?.getAttribute("aria-valuenow"))).not.toBe("0");
    // (Too late for that half a second: the clock stands, and it goes again.)
    await expect(async () => page.clock.pauseAt((await page.evaluate(() => Date.now())) + 500)).toPass();
    return net;
  }

  test("said once it is known, minute by minute; nothing below moves when it comes or goes @editor-v2", async ({ page }) => {
    // 1 % a second until the first is out, then as fast as five minutes
    // for the whole.
    const net = await start(page, 60_000, { [LANG_KEY]: "de" });
    await net.set(20_000);
    const before = await below(page);
    await expect(left(page)).toHaveCount(0);
    await page.clock.runFor(12_000);
    await expect(left(page)).toHaveText(/^Fertig hochgeladen in etwa [45]\u00a0Min\.$/);
    expect(await below(page)).toEqual(before);
    // It stands apart from everything else the strip says, and is no
    // announcement (a new one every minute would be read out).
    await expect(left(page)).not.toHaveAttribute("role", /.*/);
    const said: string[] = [];
    for (let i = 0; i < 24; i++) {
      await page.clock.runFor(10_000);
      const text = await left(page).textContent();
      if (said.at(-1) !== text) said.push(text!);
    }
    // Down only, each minute once.
    const minutes = said.map((s) => Number(/\d+/.exec(s)?.[0] ?? 0));
    expect(minutes).toEqual([...new Set(minutes)].sort((a, b) => b - a));
    expect(minutes.length).toBeGreaterThanOrEqual(4);
    // The last seconds.
    for (let i = 0; i < 12 && (await left(page).textContent()) !== "Gleich fertig hochgeladen"; i++) await page.clock.runFor(5000);
    await expect(left(page)).toHaveText("Gleich fertig hochgeladen");
    expect(await below(page)).toEqual(before);
    await net.set(6_000_000);
    await page.clock.runFor(3000);
    await expect(status(page)).toHaveText("Hochgeladen");
    await page.clock.runFor(2000);
    await expect(left(page)).toHaveCount(0);
    expect(await firstStyle(page)).toBe(before[0]);
  });

  test("gone while the connection is, or no byte gets through; measured anew after @editor-v2", async ({ page, isMobile }) => {
    const net = await start(page, 60_000);
    await net.set(20_000);
    await page.clock.runFor(12_000);
    await expect(left(page)).toHaveText(/^Uploaded in about [45]\u00a0min$/);
    const before = await below(page);
    // Stalled: nothing moves, nothing failed yet.
    await net.set(0);
    await page.clock.runFor(8000);
    await expect(left(page)).toHaveCount(0);
    await expect(page.getByTestId("start-paused")).toHaveCount(0);
    expect(await below(page)).toEqual(before);
    // It moves again: not said from the old speed, but once measured.
    await net.set(20_000);
    await page.clock.runFor(3000);
    await expect(left(page)).toHaveCount(0);
    await page.clock.runFor(6000);
    await expect(left(page)).toHaveText(/^Uploaded in about \d\u00a0min$/);
    // No connection: that it waits, and no time.
    await net.set(null);
    await page.clock.runFor(10_000);
    const waits = page.getByTestId("start-paused");
    await expect(waits).toBeVisible();
    await expect(left(page)).toHaveCount(0);
    expect(await below(page)).toEqual(before);
    // Nor does it move anything in another language, or where it has least
    // room (a small phone; the narrowest window with a column beside the
    // styles), and nor does anything else that stands in its place.
    const screen = page.viewportSize()!;
    await page.setViewportSize(isMobile ? { width: 375, height: 667 } : { width: 960, height: 900 });
    const say = (text: string, weight = 400) =>
      waits.evaluate((el, [said, w]) => Object.assign(el, { textContent: said }).style.setProperty("font-weight", `${w}`), [text, weight] as const);
    await say("");
    const empty = await below(page);
    for (const lang of LANGS) {
      const messages = fs.readFileSync(`src/i18n/messages/${lang}/app.ts`, "utf8");
      const message = (key: string) => JSON.parse(`"${new RegExp(`"${key}": "([^"]*)"`).exec(messages)![1]}"`) as string;
      const lines = [
        [message("app.upload.paused"), 400],
        [message("app.start.uploadResumed"), 400],
        [message("app.start.uploadLeftOther").replace("{n}", "25"), 600],
        [message("app.start.uploadLeftSoon"), 600],
      ] as const;
      for (const [said, weight] of lines) {
        await say(said, weight);
        expect(await below(page), `${lang}: ${said}`).toEqual(empty);
      }
    }
    await page.setViewportSize(screen);
    // Back: the part goes again from its start (2 MB of it end the wait,
    // lib/chunkedUpload RESET_BYTES), and the time comes a little later.
    await net.set(500_000);
    await page.evaluate(() => window.dispatchEvent(new Event("online")));
    await page.clock.runFor(5000);
    await expect(page.getByTestId("start-paused")).toHaveCount(0);
    await net.set(20_000);
    await expect(left(page)).toHaveCount(0);
    await page.clock.runFor(12_000);
    await expect(left(page)).toHaveText(/^Uploaded in about [34]\u00a0min$/);
    expect(await below(page)).toEqual(before);
  });
});

test.describe("on Android", () => {
  test.use({ userAgent: ANDROID_UA });
  test("the filming tip leaves the iPhone's way out @editor-v2", async ({ page }) => {
    await firstVisit(page);
    await expect(tip(page)).toContainText("can be 60 minutes long instead of 30");
    await expect(page.getByTestId("film-tip-path")).toHaveCount(0);
    await expect(tip(page)).not.toContainText("iPhone");
  });
});
