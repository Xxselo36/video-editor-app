/**
 * Test fixtures for the e2e suites:
 *   stub        the stub backend's test API (seed jobs, read server state)
 *   pageErrors  collects uncaught page errors; a test fails if any occurred
 *               (every scratchpad suite ended with "no page errors")
 *
 * Seeds are per test (POST /_test/seed/{name}), so tests never share a job
 * and run in parallel. See backend/tests/stub_server.py for the seeds and
 * their options.
 */
import { test as base, expect, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import { API, WEB } from "./env";

export type SeedName =
  | "review"
  | "review_speech"
  | "review_land"
  | "review_long"
  | "render_failed"
  | "analyzing"
  | "queued"
  | "rendering"
  | "error"
  | "err_no_speech"
  | "err_unreadable"
  | "done"
  | "done_land"
  | "edited"
  | "projects_all_expired";

export type SeedOptions = {
  filename?: string;
  /** The job's owner (a test user id) — accounts on. */
  owner?: string;
  /** Created this many seconds ago. */
  age_s?: number;
  clip?: "grid" | "speech";
  orientation?: "portrait" | "landscape";
  settings?: Record<string, unknown>;
  caption_preset?: string;
  /** off: has_proxy false + proxy-video 404 (production default today);
   *  on: has_proxy true; probe: has_proxy not reported, proxy plays;
   *  probe-none: not reported, proxy-video 404; real: the backend's own. */
  proxy?: "off" | "on" | "probe" | "probe-none" | "real";
  render?: "ok" | "fail";
  render_seconds?: number;
  /** Seconds every /edit-segments waits before its preview rebuild. */
  slow_rebuild?: number;
  /** false (review seeds): no first preview, as analysed with
   *  CLEO_PROXY_VIDEO=1 — preview_version 0 until one is built. */
  first_preview?: boolean;
  /** review_long: words in the doc (default 10 000). */
  words?: number;
  /** job.format_warning (UX6), e.g. "smartcam_failed". */
  format_warning?: string;
  /** false: a job from before the edit document (404 no_doc). */
  doc?: boolean;
  /** Review seeds: the edit document's version (2: a project made before
   *  doc version 3, whose shipped presets keep their old rules). */
  doc_version?: number;
  /** false: no first-frame poster (an analysis from before UT5). */
  poster?: boolean;
  /** false: a job from before the filmstrip (UX7b; made on request). */
  filmstrip?: boolean;
  /** review_speech (UX10): more analysis cuts [start, end, kind] —
   *  "voice_cmd" a Cleo-cut take, "filler" a repeat whose words get cut. */
  ai_cuts?: [number, number, "voice_cmd" | "filler" | "silence"][];
  /** review_speech (UX10): more transcribed words (nospeech: outside the speech regions). */
  extra_words?: { text: string; start: number; end: number; nospeech?: boolean }[];
  /** "redirect": /peaks answers a 307 to another origin (an R2 redirect
   *  the editor can't follow); default: the clip's peaks.bin. */
  peaks?: "redirect";
  /** UX11: successful exports so far. */
  renders_ok?: number;
  /** [w, h] of the video every render is made from (the export
   *  quality's ceiling); null: a job analysed before it was recorded.
   *  Default: a phone's 1080 x 1920 (1920 x 1080 landscape). */
  video_size?: [number, number] | null;
  /** UX11 (review seeds): a finished speculative render — an export
   *  without changes is instant. */
  spec?: "ready";
  /** Backlog #20: what POST /jobs/{id}/transcribe-span "hears" — text
   *  spread over the span (default: nothing), the first `fail` calls
   *  fail, each call takes `seconds`. */
  span?: { text?: string; fail?: number; seconds?: number };
};

export type Seeded = { id: string; seed: SeedName; filename: string; status: string };

export type SegmentJson = {
  start: number;
  end: number;
  speed?: number;
  volume?: number;
  fadeIn?: number;
  fadeOut?: number;
};

/** GET /_test/job/{id}: the job as the web sees it, plus internals. */
export type StubJob = {
  id: string;
  status: string;
  message: string;
  /** Its stage (backend/errors.py STAGES; null when none). */
  stage?: string | null;
  /** 0–100, the server's: never lower within an attempt. */
  progress?: number;
  error: string | null;
  has_proxy?: boolean;
  edit_segments: SegmentJson[];
  /** The timeline's revision (the /edit-segments revision rule). */
  edit_rev?: number;
  preview_segments: [number, number][];
  preview_version: number;
  outputs: string[];
  filename: string | null;
  preset_id: string | null;
  /** The name the user gave it (UX12). */
  title?: string | null;
  /** Of the source, seconds: known from POST /jobs on (0 while unknown). */
  duration?: number;
  /** When its analysis began (Unix seconds; null before). */
  analysis_started_at?: number | null;
  expires_at?: number;
  source_key: string | null;
  owner_id: string | null;
  size: number | null;
  media_store: string;
  /** The stored upload settings (internal "_" keys left out). */
  settings: Record<string, unknown>;
  /** UX11 */
  renders_ok: number;
  spec_status: string | null;
  /** The latest export request's quality ("720", "1080", "2160"). */
  render_quality?: string | null;
  /** The captions an export burns ("v2" once an export asked for them, UT4). */
  caption_engine?: string | null;
  social_caption: string;
  social_caption_edited: string | null;
  output_keys: Record<string, string>;
};

export type StubWord = {
  id: string;
  text: string;
  start: number;
  end: number;
  hidden?: boolean;
  filler?: boolean;
  breakBefore?: boolean;
  cut?: string;
  nospeech?: boolean;
};
export type StubDoc = {
  doc: { words: StubWord[]; style: { presetId: string }; rev: number; v: number };
  rev: number;
  read_only: boolean;
};

export class Stub {
  constructor(readonly api: APIRequestContext) {}

  async seed(name: SeedName, opts: SeedOptions = {}): Promise<Seeded> {
    const r = await this.api.post(`/_test/seed/${name}`, { data: opts, timeout: 240_000 });
    expect(r.ok(), `seed ${name}: ${r.status()} ${await r.text()}`).toBeTruthy();
    return r.json();
  }

  /** The job's server state, or null when it no longer exists. */
  async job(id: string): Promise<StubJob | null> {
    const r = await this.api.get(`/_test/job/${id}`);
    if (r.status() === 404) return null;
    expect(r.ok(), `job ${id}: ${r.status()}`).toBeTruthy();
    return r.json();
  }

  /** The saved timeline as [start, end] pairs (for readable assertions). */
  async timeline(id: string): Promise<number[][]> {
    const j = await this.job(id);
    return (j?.edit_segments ?? []).map((s) => [s.start, s.end]);
  }

  /** GET /jobs/{id}/doc (UT3): the stored edit document and its rev. */
  async doc(id: string): Promise<StubDoc> {
    const r = await this.api.get(`/jobs/${id}/doc`);
    expect(r.ok(), `doc ${id}: ${r.status()}`).toBeTruthy();
    return r.json();
  }

  async config(values: {
    analysis_seconds?: number;
    by_filename?: Record<string, Record<string, unknown>>;
  }): Promise<void> {
    const r = await this.api.post("/_test/config", { data: values });
    expect(r.ok()).toBeTruthy();
  }

  /** A stub clip to upload: grid.mp4, speech.mp4, speech_land.mp4, long.webm,
   *  portrait.webm / landscape.webm (VP8: the browser can read their frame),
   *  and ones POST /jobs refuses (audio.m4a, silent.mp4, short.mp4). */
  async media(
    name:
      | "grid.mp4"
      | "speech.mp4"
      | "speech_land.mp4"
      | "long.webm"
      | "portrait.webm"
      | "landscape.webm"
      | "audio.m4a"
      | "silent.mp4"
      | "short.mp4",
  ): Promise<Buffer> {
    const r = await this.api.get(`/_test/media/${name}`, { timeout: 240_000 });
    expect(r.ok(), `media ${name}`).toBeTruthy();
    return r.body();
  }

  async info(): Promise<{ auth_test: boolean; r2: boolean; r2_endpoint: string | null }> {
    return (await this.api.get("/_test/info")).json();
  }
}

// ── test auth (E2E_MODE=auth, @auth suites) ─────────────────────────

/** localStorage key of the test-auth "session" (MockAuthProvider). */
export const TEST_USER_KEY = "cleocuts.testUser.v1";

export type TestUser = { id: string; plan: string | null; header: string };

/** What every account of this attempt ends with (testAccount). */
const attemptSuffix = (info: TestInfo) => `_r${info.retry}_x${info.repeatEachIndex}`;

/**
 * A test-auth account of this test alone: `name` (default: the test's
 * own part of its id — its first 16 characters are the file's, shared by
 * every test in it) for this project, and this attempt. The stub's
 * database lasts the whole run, so a retry (CI: retries 1) or a
 * --repeat-each round must not find the projects the attempt before
 * made.
 */
export function testAccount(name?: string, info: TestInfo = base.info()): string {
  const own = name ?? info.testId.replace(/[^A-Za-z0-9]/g, "").slice(-16);
  return `e2e_${info.project.name}_${own}${attemptSuffix(info)}`;
}

/**
 * Sign `page` in with test auth (NEXT_PUBLIC_AUTH_TEST / CLEO_AUTH_TEST):
 * an account of its own per test, project and attempt (testAccount);
 * `id` names one of several in a test, and gets the same suffix — the id
 * of an account this attempt has signed in already (`user.id`: another
 * device of it) is taken as it is. `plan` overrides the user's
 * entitlement. Returns the user and the X-Test-User value the app sends.
 */
export async function signedIn(
  page: Page,
  opts: { plan?: "starter" | "pro" | "studio" | "none"; id?: string } = {},
): Promise<TestUser> {
  const info = base.info();
  const own = opts.id?.startsWith(`e2e_${info.project.name}_`) && opts.id.endsWith(attemptSuffix(info));
  const id = own ? opts.id! : testAccount(opts.id, info);
  const plan = opts.plan ?? null;
  await page.goto("/imprint");
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [TEST_USER_KEY, JSON.stringify({ id, plan })]);
  return { id, plan, header: plan ? `${id};plan=${plan}` : id };
}

/**
 * WebKit logs a fetch that a page being left still runs ("Fetch API
 * cannot load <url> due to access control checks.") as a console error,
 * and Playwright's WebKit reports that as a page error: Next's
 * prefetches of the links in view when a test navigates away (from
 * /imprint in openWithStorage, timing-dependent). Chromium drops them
 * silently, and the page's own error listeners never see them. Our
 * origin's RSC requests only: a real CORS failure still counts.
 */
function prefetchCut(e: Error): boolean {
  const first = (e.stack ?? e.message).split("\n")[0];
  return first.startsWith(`Fetch API cannot load ${WEB}/`) && /[?&]_rsc=/.test(first) && first.endsWith("due to access control checks.");
}

type Fixtures = { stub: Stub; pageErrors: string[] };

export const test = base.extend<Fixtures>({
  stub: async ({ playwright }, use) => {
    const api = await playwright.request.newContext({ baseURL: API });
    await use(new Stub(api));
    await api.dispose();
  },
  pageErrors: [
    async ({ page }, use) => {
      const errors: string[] = [];
      page.on("pageerror", (e) => {
        if (prefetchCut(e)) return;
        errors.push(e.message);
      });
      await use(errors);
      expect(errors, "uncaught errors on the page").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
