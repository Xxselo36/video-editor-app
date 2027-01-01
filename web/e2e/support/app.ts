/**
 * Page helpers shared by the suites. Selectors: data-testid (see the
 * UX1 commit) or roles with accessible names — never CSS classes or
 * glyphs (PLAN_TECH rule 0.9).
 */
import { expect, type Locator, type Page } from "@playwright/test";
import { API } from "./env";

// localStorage keys of the current app (anonymous beta): the projects of
// this device since UX12 (features/jobs/jobsStore) …
export const JOBS = "cleocuts.jobs.v2";
// … and the lists of before (dashboard cards, library), which the store
// migrates once — the suites seed them to stand for an existing customer.
export const ACTIVE_JOBS = "cleocuts.activeJobs.v1";
export const LIBRARY = "cleo-library-v1";

/** An entry of this device's project list (cleocuts.jobs.v2). */
export type StoredJob = {
  jobId: string;
  timestamp: number;
  filename: string;
  name?: string | null;
  /** An upload's record: the settings POST /jobs gets after a reload,
   *  the start screen's choices as wanted (lastUsed), and whether it
   *  waits for "Let's go" (awaitingGo). */
  upload?: {
    pct?: number;
    errorCode?: string | null;
    settings?: Record<string, unknown>;
    lastUsed?: Record<string, unknown>;
    awaitingGo?: boolean;
  };
  /** Picked here: the source's picture as read from its header (the
   *  time its analysis takes). */
  picture?: { width: number; height: number; fps: number };
};

/** A project as the jobs store keeps it. */
export function job(jobId: string, filename: string, ageMs = 60_000, extra: Partial<StoredJob> = {}): StoredJob {
  return { jobId, timestamp: Date.now() - ageMs, filename, ...extra };
}

/** This device's project list. */
export async function storedJobs(page: Page): Promise<StoredJob[]> {
  return (await readStorage<StoredJob[]>(page, JOBS)) ?? [];
}

/** The id POST /jobs gave the upload of `filename` (null: not yet). */
export async function createdJobId(page: Page, filename?: string): Promise<string | null> {
  const all = await storedJobs(page);
  return all.find((j) => !j.jobId.startsWith("upl-") && (!filename || j.filename === filename))?.jobId ?? null;
}
export const LANG_KEY = "cleocuts.lang";

export const LANGS = ["en", "de", "es", "fr", "pt", "it", "tr", "pl", "nl", "ru", "ja", "ko", "id", "hi"] as const;

export type Phase = "uploading" | "analyzing" | "reviewing" | "rendering";

/** A dashboard card as lib/activeJobs stores it. */
export function card(jobId: string, phase: Phase, filename: string, extra: Record<string, unknown> = {}) {
  return {
    jobId,
    phase,
    timestamp: Date.now() - Number(extra.ageMs ?? 60_000),
    filename,
    presetId: null,
    presetLabel: null,
    presetIcon: null,
    captionPreset: "clipper",
    ...extra,
  };
}

/** A finished project as lib/library stores it. */
export function libEntry(jobId: string, filename: string, ageMs = 60_000, extra: Record<string, unknown> = {}) {
  return {
    jobId,
    timestamp: Date.now() - ageMs,
    presetId: null,
    presetIcon: null,
    presetLabel: null,
    filename,
    outputs: ["primary"],
    hookClips: [],
    socialCaption: "",
    socialHashtags: [],
    ...extra,
  };
}

/** The filming tip above New video's card has been read on this device
 *  (features/start/tipDue). */
export const TIP_SEEN = "cleocuts.start.filmTip.v1";

/**
 * Replace localStorage from a light page of the app's origin, then open
 * `path`. The filming tip counts as read, so New video shows its card
 * alone; `{ [TIP_SEEN]: null }` is a device that never picked a video
 * (e2e/upload-hints.spec.ts).
 */
export async function openWithStorage(page: Page, path: string, storage: Record<string, unknown> = {}) {
  await page.goto("/imprint");
  await page.evaluate(
    (kv) => {
      localStorage.clear();
      for (const [k, v] of Object.entries(kv)) {
        if (v !== null) localStorage.setItem(k, typeof v === "string" ? v : JSON.stringify(v));
      }
    },
    { [TIP_SEEN]: "1", ...storage },
  );
  await page.goto(path);
}

/**
 * React has the element. A pick before that reaches nobody, and a quiet
 * network doesn't say it: on a slow machine WebKit still reads the
 * landing's scripts half a second after the last of them came.
 */
export async function hydrated(el: Locator) {
  await expect.poll(() => el.evaluate((node) => Object.keys(node).some((key) => key.startsWith("__reactProps$")))).toBe(true);
}

export async function readStorage<T>(page: Page, key: string): Promise<T | null> {
  return page.evaluate((k) => {
    const v = localStorage.getItem(k);
    return v === null ? null : JSON.parse(v);
  }, key);
}

// ── start screen (/app/new, UX6; PR1: "New video", "Choose captions") ─

export type PickedFile = { name: string; mimeType: string; buffer: Buffer };

/** Choose `file` on "New video": one click and the file chooser. The
 *  upload starts at once and "Choose captions" follows; the job waits
 *  for "Let's go" (startGo). */
export async function chooseFile(page: Page, file: PickedFile | string) {
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser", { timeout: 10_000 }),
    page.getByTestId("upload-dropzone").click(),
  ]);
  await chooser.setFiles(file);
}

/**
 * The open file chooser closes, with no word yet from it (no file, no
 * cancel): the page has the focus back that it had lost to the chooser. Not
 * within a second of its opening: a focus that soon is the tap's own
 * (features/start/usePreparing onceChooserCloses).
 */
export async function chooserCloses(page: Page) {
  await page.evaluate(() => window.dispatchEvent(new Event("blur")));
  await page.waitForTimeout(1100);
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
}

/** An interrupted upload's resume record (lib/uploadResume), as a reload
 *  leaves it: offered on New video after the next load. `source`: the picker
 *  its video came from; `owner`: the account that uploaded it. */
export async function seedResume(page: Page, name: string, { source = "picker", owner }: { source?: "picker" | "any"; owner?: string } = {}) {
  const storage_key = `uploads/${owner ? `${owner}/` : ""}x.mov`;
  await page.evaluate(
    (upload) =>
      new Promise<void>((resolve, reject) => {
        const req = indexedDB.open("cleocuts-uploads", 1);
        req.onupgradeneeded = () => {
          if (!req.result.objectStoreNames.contains("uploads")) req.result.createObjectStore("uploads", { keyPath: "fp" });
        };
        req.onerror = () => reject(req.error);
        req.onsuccess = () => {
          const tx = req.result.transaction("uploads", "readwrite");
          const now = Date.now();
          tx.objectStore("uploads").put({
            v: 2,
            fp: "m1:60000000:ab12",
            size: 60_000_000,
            ticket: "t",
            part_size: 16 * 1024 * 1024,
            parts_total: 4,
            done: [1, 2],
            created_at: now - 600_000,
            updated_at: now - 600_000,
            expires_at: now + 86_400_000,
            ...upload,
          });
          tx.oncomplete = () => resolve();
          tx.onerror = () => reject(tx.error);
        };
      }),
    { name, source, storage_key },
  );
}

/** "Let's go" on "Choose captions": the job starts once the bytes are up
 *  (the screen then goes on to Projects by itself). */
export async function startGo(page: Page) {
  await expect(page.getByTestId("start-screen")).toHaveAttribute("data-screen", "style");
  await page.getByTestId("start-go").click();
}

/** The `settings` of the POST /jobs of `request` (multipart form). */
export function postedSettings(body: string | null): Record<string, unknown> | null {
  const m = /name="settings"\r\n\r\n([^\r]*)\r\n/.exec(body ?? "");
  return m ? (JSON.parse(m[1]) as Record<string, unknown>) : null;
}

/** Every POST /jobs of the page that reaches the server: its settings.
 *  Read through a route (a plain request listener doesn't always get an
 *  XHR's multipart body); a route added later answers before it. */
export async function watchJobPosts(page: Page): Promise<Record<string, unknown>[]> {
  const out: Record<string, unknown>[] = [];
  await page.route(`${API}/jobs`, async (route) => {
    const r = route.request();
    if (r.method() === "POST") {
      const s = postedSettings(r.postDataBuffer()?.toString("utf8") ?? null);
      if (s) out.push(s);
    }
    await route.fallback();
  });
  return out;
}

// ── Projects (/app) ─────────────────────────────────────────────────

/** A project's row (an <article>; its name is the file name until renamed). */
export const jobCard = (page: Page, filename: string): Locator =>
  page.getByTestId("job-card").filter({ hasText: filename });


// ── editor ───────────────────────────────────────────────────────────

/**
 * How long to wait for the server to see an edit (expect.poll options).
 * A save queues behind the preview rebuild in flight (POST /edit-segments
 * answers after it), and a rebuild is real ffmpeg work (cut + VP8) — slow
 * on a busy machine. A poll ends as soon as its condition holds.
 */
export const SAVED = { timeout: 60_000 };

export const clips = (page: Page): Locator => page.getByTestId(/^clip-\d+$/);
export const clip = (page: Page, i: number): Locator => page.getByTestId(`clip-${i}`);
export const editorVideo = (page: Page): Locator => page.getByTestId("editor-video");

async function editorReady(page: Page) {
  await expect(page.getByTestId("apply-render")).toBeVisible({ timeout: 45_000 });
  await expect(clips(page).first()).toBeVisible();
}

/** Open the editor by URL (/app/edit/<id>, what a reload does). */
export async function openEditor(page: Page, jobId: string) {
  await page.goto(`/app/edit/${jobId}`);
  await editorReady(page);
}

/** Open the editor from its dashboard card (waits for saves in flight). */
export async function openFromDashboard(page: Page, filename: string) {
  await jobCard(page, filename).click();
  await editorReady(page);
}

export async function selectClip(page: Page, i: number) {
  const c = clip(page, i);
  await c.scrollIntoViewIfNeeded();
  await c.click();
  await expect(page.getByTestId("clip-delete")).toBeVisible();
}

export async function deleteClip(page: Page, i: number) {
  await selectClip(page, i);
  await page.getByTestId("clip-delete").click();
}

/** Set a range input like a drag does (React sees an input event). */
export async function setRange(locator: Locator, value: number) {
  await locator.evaluate((el, v) => {
    const input = el as HTMLInputElement;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, String(v));
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, value);
}

export async function playbackMode(page: Page): Promise<string | null> {
  return editorVideo(page).getAttribute("data-playback");
}

export async function waitForMetadata(page: Page) {
  await expect
    .poll(() => editorVideo(page).evaluate((v) => (v as HTMLVideoElement).readyState), { timeout: 20_000 })
    .toBeGreaterThanOrEqual(1);
}

export const videoTime = (page: Page) =>
  editorVideo(page).evaluate((v) => (v as HTMLVideoElement).currentTime);
export const videoPaused = (page: Page) => editorVideo(page).evaluate((v) => (v as HTMLVideoElement).paused);

/** A user seek (the native controls): set currentTime, wait for `seeked`. */
export async function userSeek(page: Page, t: number) {
  await editorVideo(page).evaluate(async (el, t) => {
    const v = el as HTMLVideoElement;
    const seeked = new Promise((r) => v.addEventListener("seeked", r, { once: true }));
    v.currentTime = t;
    await seeked;
  }, t);
}

export async function play(page: Page) {
  await editorVideo(page).evaluate((v) => (v as HTMLVideoElement).play());
}

export async function pause(page: Page) {
  await editorVideo(page).evaluate((v) => (v as HTMLVideoElement).pause());
}

/** No horizontal page overflow (px beyond the viewport). Against the
 *  layout viewport (clientWidth): a phone's emulation zooms out to page
 *  content that is too wide, and window.innerWidth grows along with it. */
export const horizontalOverflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

/**
 * Text of the caption shown over the editor video: the interim engine
 * overlay's test hook (UT1, NEXT_PUBLIC_CAPTIONS_INTERIM=1 builds) or the
 * plain text overlay. "" when none is shown.
 */
export async function captionText(page: Page): Promise<string> {
  return page.evaluate(() => {
    const hook = (window as unknown as { __captionsInterim?: { page: string | null } }).__captionsInterim;
    if (hook) return hook.page ?? "";
    return document.querySelector('[data-testid="caption-overlay"]')?.textContent ?? "";
  });
}
