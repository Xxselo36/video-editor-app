/**
 * The picked file itself: gone in the middle of the upload, still in the
 * cloud, without a sound track, a photo with a video's name, one of
 * several dropped at once, or copied only in part. Each used to look like
 * something else (a lost connection, an endless "Preparing video…", a
 * refusal after gigabytes had gone up) or like nothing at all. And one whose
 * picture is larger than what is taken.
 */
import fs from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import type { Page } from "@playwright/test";
import { chooseFile, jobCard, JOBS, openWithStorage, startGo } from "./support/app";
import { API } from "./support/env";
import { expect, test } from "./support/fixtures";
import { openRefine, openVorschau, TOUR_DONE, vorschau } from "./support/vorschau";

// (The parts go to a server of the test: another origin than the policy knows.)
test.use({ bypassCSP: true });

const TAG = { tag: ["@editor-v2", "@safari"] };
const screen = (page: Page) => page.getByTestId("start-screen");
const CORS = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };

/** The upload API and a store for its parts, which are kept as R2 keeps
 *  them. `onPart`: the parts so far, before the next one is answered. */
async function partStore(page: Page, partSize: number, onPart: (stored: number) => Promise<void> | void) {
  const parts = new Map<number, number>();
  const calls: string[] = [];
  const server = http.createServer((q, a) => {
    if (q.method === "OPTIONS") return void a.writeHead(200, CORS).end();
    const n = Number(new URL(q.url!, "http://x").pathname.split("/").pop());
    let length = 0;
    q.on("data", (c: Buffer) => (length += c.length));
    q.on("error", () => {});
    q.on("end", async () => {
      await onPart(parts.size);
      parts.set(n, length);
      a.writeHead(200, CORS).end();
    });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const url = (n: number) => `http://127.0.0.1:${(server.address() as AddressInfo).port}/part/${n}?X-Amz-Expires=21600`;
  let size = 0;
  const total = () => Math.ceil(size / partSize);
  const answer = (name: string, body: () => unknown) =>
    page.route(`${API}/uploads/multipart/${name}`, (r) => {
      if (r.request().method() === "OPTIONS") return r.fulfill({ status: 200, headers: CORS });
      calls.push(name);
      if (name === "init") size = r.request().postDataJSON().size;
      const asked = name === "sign" ? (r.request().postDataJSON().part_numbers as number[]) : [];
      return r.fulfill({ json: name === "sign" ? { parts: asked.map((n) => ({ part_number: n, url: url(n) })) } : body(), headers: CORS });
    });
  await answer("init", () => ({
    ticket: "t.t",
    storage_key: "uploads/x/abc.mp4",
    part_size: partSize,
    parts_total: total(),
    expires_at: Date.now() / 1000 + 86_400,
    parts: Array.from({ length: total() }, (_, i) => ({ part_number: i + 1, url: url(i + 1) })),
  }));
  await answer("sign", () => null);
  await answer("parts", () => ({ completed: false, parts: [...parts].map(([part_number, n]) => ({ part_number, size: n })) }));
  await answer("complete", () => ({ storage_key: "uploads/x/abc.mp4", size }));
  await answer("abort", () => ({}));
  return {
    parts,
    calls,
    total,
    close: () => {
      server.closeAllConnections();
      server.close();
    },
  };
}

test("the file is deleted during the upload: said so, and the same video picked again goes on where it was", TAG, async ({ page, stub }) => {
  test.setTimeout(120_000);
  const bytes = await stub.media("grid.mp4");
  const path = test.info().outputPath("urlaub.mp4");
  fs.writeFileSync(path, bytes);
  // After a few parts the file is gone from the disk, once.
  let there = true;
  const store = await partStore(page, Math.ceil(bytes.length / 24), async (stored) => {
    if (stored >= 2 && there) fs.rmSync(path);
    there &&= stored < 2;
    await new Promise((r) => setTimeout(r, 400));
  });
  try {
    await openWithStorage(page, "/app/new");
    await chooseFile(page, path);
    await expect(screen(page)).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
    await page.getByTestId("start-style-karaoke").click();

    const failed = page.getByTestId("start-upload-failed");
    await expect(failed).toContainText("We can't get at the file any more. Choose the same video again to continue.", { timeout: 45_000 });
    await expect(failed.getByTestId("start-retry")).toHaveCount(0);
    expect(store.parts.size).toBeLessThan(store.total());

    // The card is back in the phone, the drive plugged in again.
    fs.writeFileSync(path, bytes);
    const [chooser] = await Promise.all([page.waitForEvent("filechooser"), failed.getByTestId("start-repick").click()]);
    await expect(screen(page)).toHaveAttribute("data-screen", "pick");
    await chooser.setFiles(path);
    await expect(screen(page)).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
    await expect(page.getByTestId("start-style-karaoke")).toHaveAttribute("aria-checked", "true");
    await expect(page.getByTestId("start-upload-status")).toHaveAttribute("data-state", "uploaded", { timeout: 45_000 });
    // The same upload: nothing was started anew, nothing given up.
    expect(store.calls.filter((c) => c === "init")).toHaveLength(1);
    expect(store.calls).toContain("parts");
    expect(store.calls).not.toContain("abort");
    expect(store.parts.size).toBe(store.total());
  } finally {
    store.close();
  }
});

test("without a sound track, or a photo named like a video: refused before a byte goes up", TAG, async ({ page, stub }) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && (r.url().includes("/uploads/") || r.url() === `${API}/jobs`)) sent.push(r.url());
  });
  await openWithStorage(page, "/app/new");
  const error = page.getByTestId("start-pick-error");
  await chooseFile(page, { name: "zeitraffer.MOV", mimeType: "video/quicktime", buffer: await stub.media("silent.mp4") });
  await expect(error).toHaveText("This video has no sound track, so there's nothing to cut or caption. Nothing was charged.", { timeout: 15_000 });
  await chooseFile(page, { name: "sprachmemo.MOV", mimeType: "video/quicktime", buffer: await stub.media("audio.m4a") });
  await expect(error).toContainText("This is an audio file.", { timeout: 15_000 });
  const heic = Buffer.concat([Buffer.from("00000024", "hex"), Buffer.from("ftypheic"), Buffer.alloc(4000, 1)]);
  await chooseFile(page, { name: "IMG_0011.MOV", mimeType: "video/quicktime", buffer: heic });
  await expect(error).toHaveText("That's not a video. Pick a video file.", { timeout: 15_000 });
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  expect(sent).toEqual([]);
});

test("a picture larger than phones and cameras record: refused before a byte goes up", TAG, async ({ page, stub }) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && (r.url().includes("/uploads/") || r.url() === `${API}/jobs`)) sent.push(r.url());
  });
  // What the file's header says of its size: width and height of the video's
  // sample entry; and of its frames a second (30), `times` as many: its clock.
  const take = async (width: number, height: number, times = 1) => {
    const bytes = Buffer.from(await stub.media("grid.mp4"));
    const entry = bytes.indexOf("avc1", bytes.indexOf("stsd"));
    bytes.writeUInt16BE(width, entry + 28);
    bytes.writeUInt16BE(height, entry + 30);
    const clock = bytes.lastIndexOf("mdhd", entry) + 16;
    bytes.writeUInt32BE(bytes.readUInt32BE(clock) * times, clock);
    return { name: "take.mp4", mimeType: "video/mp4", buffer: bytes };
  };
  await openWithStorage(page, "/app/new");
  await chooseFile(page, await take(8192, 8192));
  await expect(page.getByTestId("start-pick-error")).toHaveText(
    "This video's resolution is too high. 8K works up to 30\u00a0fps, 4K up to 120\u00a0fps. Export it smaller, for example in 4K.",
    { timeout: 15_000 },
  );
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  // One frame is small enough, 960 a second are too many: the frame rate.
  await chooseFile(page, await take(1920, 1080, 32));
  await expect(page.getByTestId("start-pick-error")).toHaveText(
    "This video has too many frames per second for its resolution. Export it with at most 240\u00a0fps or in a lower resolution.",
    { timeout: 15_000 },
  );
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  expect(sent).toEqual([]);
  await chooseFile(page, await take(7680, 4320));
  await expect(screen(page)).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
});

test("a file only the server can read has too many frames a second: its answer names the rate that goes", TAG, async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  await page.route(`${API}/jobs`, (r) =>
    r.request().method() === "POST"
      ? r.fulfill({
          status: 413,
          headers: { "access-control-allow-origin": "*" },
          json: { detail: "picture_too_large", max_fps: 30, code: "picture_too_large", params: { max_fps: 30 } },
        })
      : r.fallback(),
  );
  await chooseFile(page, { name: "schnell.webm", mimeType: "video/webm", buffer: await stub.media("portrait.webm") });
  await startGo(page);
  const failed = page.getByTestId("start-upload-failed");
  const text = "This video has too many frames per second for its resolution. Export it with at most 30\u00a0fps or in a lower resolution.";
  await expect(failed).toContainText(text, { timeout: 30_000 });
  // Another video is the way on, the same one gets the same answer.
  await expect(failed.getByTestId("start-another")).toBeVisible();
  await page.goto("/app");
  await expect(jobCard(page, "schnell.webm").getByTestId("job-card-status")).toHaveText(text);
});

/** Until `page.evaluate(() => (window.__cloud = false))` no read of a file
 *  ends, as with one that is still in the cloud. */
const inTheCloud = (page: Page) =>
  page.addInitScript(() => {
    const w = window as unknown as { __cloud: boolean };
    w.__cloud = true;
    const read = Blob.prototype.arrayBuffer;
    Blob.prototype.arrayBuffer = function () {
      return w.__cloud ? new Promise<ArrayBuffer>(() => {}) : read.call(this);
    };
  });
const LOADING = "The file is still loading, from iCloud for example.";

test("a file that is still in the cloud: said on the card, and another video can take its place", TAG, async ({ page, stub }) => {
  await inTheCloud(page);
  const slow = await stub.media("portrait.webm");
  const starts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/uploads/multipart/init")) starts.push(r.postDataJSON().filename);
  });
  // (An upload of it stopped yesterday: whether this one goes on with it
  // is asked of the bytes.)
  const stopped = { jobId: "upl-1", timestamp: Date.now() - 86_400_000, filename: "wolke.webm", fileSize: slow.length, upload: { pct: 30, errorCode: "upload_interrupted" } };
  await openWithStorage(page, "/app/new", { [JOBS]: [stopped] });
  await chooseFile(page, { name: "wolke.webm", mimeType: "video/webm", buffer: slow });
  await expect(page.getByTestId("start-preparing")).toBeVisible();
  await expect(page.getByTestId("start-slow-read")).toHaveText(`${LOADING} You can also choose another video.`, { timeout: 20_000 });

  await page.evaluate(() => ((window as unknown as { __cloud: boolean }).__cloud = false));
  await chooseFile(page, { name: "hier.webm", mimeType: "video/webm", buffer: await stub.media("landscape.webm") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
  await expect(page.getByTestId("start-upload")).toContainText("hier.webm");
  await page.waitForTimeout(1500);
  expect(starts).toEqual(["hier.webm"]);
});

test("a first read that takes long says so under the upload's bar", TAG, async ({ page, stub }) => {
  await inTheCloud(page);
  await openWithStorage(page, "/app/new");
  await chooseFile(page, { name: "wolke.webm", mimeType: "video/webm", buffer: await stub.media("portrait.webm") });
  await expect(screen(page)).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
  await expect(page.getByTestId("start-slow-read")).toHaveText(LOADING, { timeout: 20_000 });
});

test("several files dropped at once: the video of them, and only one", { tag: ["@editor-v2"] }, async ({ page, stub }) => {
  await openWithStorage(page, "/app/new");
  const drop = async (files: { name: string; type: string; bytes: number[] }[]) =>
    page.getByTestId("upload-dropzone").evaluate((el, list) => {
      const dt = new DataTransfer();
      for (const f of list) dt.items.add(new File([new Uint8Array(f.bytes)], f.name, { type: f.type }));
      el.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: dt }));
    }, files);
  const film = [...(await stub.media("portrait.webm"))];
  const photo = { name: "IMG_0011.HEIC", type: "image/heic", bytes: [1, 2, 3] };

  // A Live Photo's pair, the picture first.
  await drop([photo, { name: "IMG_0011.webm", type: "video/webm", bytes: film }]);
  await expect(screen(page)).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
  await expect(page.getByTestId("start-upload")).toContainText("IMG_0011.webm");
  await expect(page.getByTestId("start-one-video")).toHaveCount(0);
  await page.getByTestId("start-cancel").click();

  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await drop([{ name: "eins.webm", type: "video/webm", bytes: film }, { name: "zwei.webm", type: "video/webm", bytes: film }]);
  await expect(screen(page)).toHaveAttribute("data-screen", "style", { timeout: 20_000 });
  await expect(page.getByTestId("start-upload")).toContainText("eins.webm");
  await expect(page.getByTestId("start-one-video")).toHaveText("One video at a time.");
  await page.getByTestId("start-cancel").click();

  // No video among them: what the first one is.
  await expect(screen(page)).toHaveAttribute("data-screen", "pick");
  await drop([photo, { name: "notizen.pdf", type: "application/pdf", bytes: [1] }]);
  await expect(page.getByTestId("start-pick-error")).toHaveText("That's not a video. Pick a video file.");
});

test("a film copied only in part: said on its page and in the editor", TAG, async ({ page, stub }) => {
  const job = await stub.seed("review_speech", { warnings: ["video_incomplete"] });
  const TEXT = "The file is incomplete: the end is missing. Copy the video again and upload it once more.";
  await openVorschau(page, job.id, { storage: TOUR_DONE });
  await expect(vorschau(page).getByTestId("preview-incomplete")).toHaveText(TEXT, { timeout: 15_000 });
  await openRefine(page, job.id);
  await expect(page.getByTestId("ed-audio-warning")).toContainText(TEXT);
});
