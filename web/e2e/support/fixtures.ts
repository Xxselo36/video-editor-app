/**
 * Test fixtures for the e2e suites:
 *   stub        the stub backend's test API (seed jobs, read server state,
 *               the closed beta's settings: stub.closedBeta(), plans for
 *               sale: stub.selling())
 *   pageErrors  collects uncaught page errors; a test fails if any occurred
 *               (every scratchpad suite ended with "no page errors")
 *
 * Seeds are per test (POST /_test/seed/{name}), so tests never share a job
 * and run in parallel. The closed beta's settings, and whether plans are
 * sold, are the stub's, not a test's: a test that changes them runs alone and
 * leaves none behind (Stub.config). See backend/tests/stub_server.py for the
 * seeds, their options and the settings.
 */
import { test as base, expect, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import { TEST_USER_KEY, testUserHeader } from "../../src/components/auth/testUser";
import type { Need } from "../../src/features/admin/types";
import type { PlanId } from "../../src/lib/account";
import type { Order } from "../../src/lib/selling/types";
import { ACCOUNTS, API, MODE, WEB } from "./env";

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
  /** The video's frame rate, e.g. 60, and its proxy's own, 30 (the stub's
   *  clips are such a proxy). fps alone: the answers say so, a proxy too
   *  fast for the players, whose preview they have to ask for. */
  fps?: number;
  proxy_fps?: number;
  /** "characters": the export stops at a Hebrew word no caption font can
   *  draw (error_code caption_characters). */
  render?: "ok" | "fail" | "characters";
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
  /** review_speech: the language heard in the video ("th": its doc has no captions). */
  language?: string;
  /** review_speech: notes on the recording (job.audio_warnings). */
  warnings?: ("audio_quiet" | "audio_silent" | "audio_clipping" | "video_incomplete")[];
  /** Review seeds: words of the doc that say something else, by their index. */
  texts?: Record<number, string>;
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
  /** done, done_land, edited: the last export was this many seconds ago. */
  exported_ago_s?: number;
  /** false (done seeds): exported, but its finished video is missing. */
  video?: false;
  /** The storage rule's own sweep runs once after this seed
   *  (CLEO_STORAGE_RULE "on"): what is due of the stub's projects goes. */
  sweep?: true;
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
  /** The storage rule's dates (Unix seconds), only while it holds. */
  edit_until?: number | null;
  keep_until?: number | null;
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

/** What a customer's pages have to show (backend/tests/stub_selling.py
 *  STATES says what each is). */
export type CustomerState =
  | "open"
  | "paid"
  | "active"
  | "ending"
  | "unpaid"
  | "smaller"
  | "asking"
  | "changed"
  | "credited"
  | "withdrawn"
  | "former"
  | "bounced";

/** Plans for sale at the stub: its own words are in stub_server.py's header.
 *  Customers and cases are what was before; `env`, `stripe`, `mail` and
 *  `clerk` hold from then on. */
export type StubSelling = {
  /** true: a live key, and the owner has started the sale; "ready": he
   *  hasn't, "sandbox": a test key, only he and CLEO_BILLING_TESTERS may
   *  order; false: billing off again. */
  on?: boolean | "ready" | "sandbox";
  /** Settings of the sale, null: gone (without CLEO_OPERATOR_PHONE nothing is
   *  sold, without STRIPE_PRICE_PRO that plan isn't). Other
   *  CLEO_OPERATOR_HOURS change an order page that is open. */
  env?: Partial<Record<`CLEO_${string}` | "RESEND_API_KEY" | `STRIPE_PRICE_${string}`, string | number | null>>;
  stripe?: {
    down?: boolean;
    offline?: boolean;
    /** What it tells our webhook gets lost. */
    unheard?: boolean;
    /** A bigger plan waits for the bank's approval. */
    needs_approval?: boolean;
    card_declined?: boolean;
    refund_status?: "succeeded" | "pending" | "failed";
    /** A part of a call ("POST /v1/refunds") → the status it is refused with. */
    refuse?: Record<string, number>;
  };
  /** only_sends: its key has "Sending access". */
  mail?: { down?: boolean; offline?: boolean; refuse?: [status: number, name: string] | null; only_sends?: boolean };
  /** Asked when an account with an id like Clerk's is deleted
   *  (`user_${testAccount("lena")}`), also while nothing is sold. `keeps`: it
   *  says who is there, but not that they are deleted: the deletion waits.
   *  `back`: it has everybody again who was gone. */
  clerk?: { down?: boolean; keeps?: boolean; back?: boolean };
  /** Accounts by their whole id (testAccount(); signedInCustomer() does this
   *  for one), ordered `days` ago (0 to 27). */
  customers?: { id: string; state: CustomerState; plan?: PlanId; days?: number }[];
  /** Rows for the owner's list, one of each kind. */
  cases?: Need[] | "all";
};

/** POST /_test/config. The first two concern uploads by file name (tests
 *  use names of their own); all the others are the closed beta's and the
 *  sale's, hold for the whole stub and are put back after the test
 *  (Stub.config). */
export type StubConfig = {
  analysis_seconds?: number;
  by_filename?: Record<string, Record<string, unknown>>;
  /** First of all: every switch below off, no accounts, approved addresses,
   *  spend, projects or events — the stub as it started. */
  reset?: boolean;
  /** The backend's switches (null: unset), e.g. CLEO_ACCESS_GATE "off" |
   *  "shadow" | "on", CLEO_COST_GUARD, CLEO_OWNER_EMAILS, CLEO_BETA_MINUTES,
   *  CLEO_EXPORTS_PER_VIDEO, CLEO_STORAGE_RULE (all: stub_server.py
   *  _PHASE2_ENV). */
  env?: Partial<Record<`CLEO_${string}`, string | number | null>>;
  clear?: ("beta" | "spend" | "users")[];
  /** Accounts as a sign-in leaves them. */
  users?: { id: string; email?: string; verified?: boolean; seen_ago_s?: number; created_ago_s?: number }[];
  /** Approved addresses with a past the admin API can't give them: signed in
   *  first `activated_ago_s` ago (by `user_id`), minutes used this month. A
   *  plain approval: Stub.approve. */
  beta?: {
    email: string;
    note?: string;
    added_ago_s?: number;
    activated_ago_s?: number;
    user_id?: string;
    used_seconds?: number;
    removed?: boolean;
  }[];
  /** Bookings of the cost ledger (`owner`: an account id, null anonymous). */
  spend?: {
    owner: string | null;
    usd: number;
    ago_s?: number;
    stage?: "analyze" | "render" | "span" | "spec_render";
    test?: boolean;
    railway?: number;
    /** What of `usd` is Modal's (none: nothing). */
    modal?: number;
  }[];
  /** Videos that failed and are deleted since: the event each one leaves
   *  (`ours`: the worker says it was us; `refused`: before the analysis). */
  failures?: {
    owner: string | null;
    code: string;
    kind?: "analysis" | "refused" | "render";
    ours?: boolean;
    ago_s?: number;
    test?: boolean;
  }[];
  selling?: StubSelling;
};

/** What POST /_test/config says of the sale: why nothing can be ordered
 *  (null: it can), each customer's newest order, each case. */
export type SellingNow = {
  on: "live" | "sandbox" | null;
  sale: string | null;
  customers: Record<string, string>;
  cases: Partial<Record<Need, string>>;
};

/** A mail that went out (GET /_test/mails). */
export type StubMail = {
  id: string;
  to: string;
  subject: string;
  text: string;
  html: string;
  attachments: { name: string; size: number; sha256: string }[];
};

/** An account as we and as Stripe have it (GET /_test/customer/{id}), in
 *  cents. */
export type StubBooks = {
  /** What it may use now. */
  plan: PlanId | null;
  orders: (Pick<Order, "id" | "kind" | "state" | "plan"> & { end_reason: string | null })[];
  stripe: { status: string; plan: PlanId; ends_at: string | null; paid: number; back: number }[];
};

/** GET /_test/info. */
export type StubInfo = {
  auth_test: boolean;
  r2: boolean;
  r2_endpoint: string | null;
  /** The closed beta's switches as they are now. */
  phase2: { access_gate: string; cost_guard: string; owner_configured: boolean };
  selling: Pick<SellingNow, "on" | "sale">;
};

/** StubConfig's parts that hold for the whole stub. */
const SHARED = ["reset", "env", "clear", "users", "beta", "spend", "failures", "selling"] as const satisfies readonly (keyof StubConfig)[];

/** The owner of the closed beta (Stub.closedBeta): signedIn(page, OWNER). */
export const OWNER = { id: "owner", email: "e2e-owner@example.com" } as const;
/** Its switches; they stay on when plans are sold. */
const CLOSED_BETA = { CLEO_ACCESS_GATE: "on", CLEO_COST_GUARD: "on", CLEO_OWNER_EMAILS: OWNER.email } as const;

export class Stub {
  /** The test changed what holds for the whole stub. */
  private changed = false;
  /** Its clock less this computer's as the test found it, once the test has
   *  moved it (later()). */
  private clock: number | null = null;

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

  /**
   * Settings of the stub. The closed beta's and the sale's (everything but
   * the uploads') hold for every test on it, so such a test needs the run for
   * itself: the runs with accounts on in the v2 editor have one worker
   * (playwright.config.ts); any other run is refused here, before a test
   * beside this one finds the gate shut. The stub fixture resets them when
   * the test ends (so set them in the test or a beforeEach: after a beforeAll
   * they are gone again).
   */
  async config(values: StubConfig): Promise<{ selling: SellingNow }> {
    if (SHARED.some((k) => values[k] !== undefined)) {
      const { workers } = base.info().config;
      if (!ACCOUNTS || workers !== 1) {
        throw new Error(
          `These settings hold for the whole stub; this run (E2E_MODE=${MODE}, ${workers} workers) has tests ` +
            "that rely on the defaults beside this one. Tag the suite @auth and @editor-v2 and run it with " +
            "E2E_MODE=auth E2E_EDITOR_V2=1, or @selling and E2E_MODE=selling (one worker each).",
        );
      }
      this.changed = true;
    }
    const r = await this.api.post("/_test/config", { data: values });
    expect(r.ok(), `config: ${r.status()} ${await r.text()}`).toBeTruthy();
    return r.json();
  }

  /**
   * The closed beta for this test, as it will run in production: the access
   * gate and the cost guard on, OWNER its owner, and nobody and nothing else
   * on the stub (call it before seeding). `env` changes a switch or adds one:
   * closedBeta({ CLEO_ACCESS_GATE: "shadow" }), closedBeta({ CLEO_BETA_MINUTES: 4 }).
   */
  async closedBeta(env: StubConfig["env"] = {}): Promise<void> {
    await this.config({ reset: true, env: { ...CLOSED_BETA, ...env } });
  }

  /**
   * Plans for sale in this test, as they will be: billing on with a live key,
   * uploads only with a plan (or the beta's minutes), OWNER the owner, and
   * nobody and nothing else on the stub (call it before seeding). `what` adds
   * customers and cases, or lets something fail: selling({ cases: ["late"] }),
   * selling({ mail: { down: true } }), selling({ env: { CLEO_SALE_PAUSED: 1 }
   * }). Later changes in the same test: config({ selling: … }) without `on`.
   */
  async selling(what: StubSelling = {}): Promise<SellingNow> {
    const { selling } = await this.config({
      reset: true,
      env: CLOSED_BETA,
      selling: { on: true, ...what, env: { CLEO_BILLING_ENFORCE: 1, ...what.env } },
    });
    return selling;
  }

  /** The mails that went to this address, oldest first. */
  async mails(to: string): Promise<StubMail[]> {
    const r = await this.api.get("/_test/mails", { params: { to } });
    expect(r.ok(), `mails: ${r.status()}`).toBeTruthy();
    return r.json();
  }

  /** The server's minute loop runs once, as if this many seconds had gone by:
   *  60 sends the mails that wait, 90 000 ends an order nobody paid. */
  async loop(aheadSeconds = 0): Promise<void> {
    const r = await this.api.post("/_test/loop", { data: { ahead_s: aheadSeconds } });
    expect(r.ok(), `loop: ${r.status()} ${await r.text()}`).toBeTruthy();
  }

  /** From now on, until the test ends, it is this many days later for the
   *  server and at Stripe: a paid month that is over by then is charged anew
   *  or was the last one. The pages of `page` live on that day too. */
  async later(days: number, page: Page): Promise<void> {
    this.changed = true;
    this.clock ??= (await this.now()) - Date.now();
    const r = await this.api.post("/_test/later", { data: { days } });
    expect(r.ok(), `later: ${r.status()} ${await r.text()}`).toBeTruthy();
    const { now } = (await r.json()) as { now: string };
    await this.says(Date.parse(now) - Date.now());
    await page.clock.setSystemTime(now);
  }

  /** What time it is at the server (ms), as its answers say. */
  async now(): Promise<number> {
    return Date.parse((await this.api.get("/health")).headers()["date"]);
  }

  /** Until its answers carry the time it lives in: their Date is written once
   *  a second, and the pages go by it (src/lib/serverClock). */
  private async says(ahead: number): Promise<void> {
    await expect.poll(async () => Math.abs((await this.now()) - Date.now() - ahead)).toBeLessThan(60_000);
  }

  /** What an account has ordered, paid and got back (its whole id). */
  async books(id: string): Promise<StubBooks> {
    const r = await this.api.get(`/_test/customer/${id}`);
    expect(r.ok(), `books: ${r.status()}`).toBeTruthy();
    return r.json();
  }

  /** The owner's admin API as the owner's own sign-in gets it (closedBeta()
   *  or selling() first): GET, or POST with a body. */
  async admin<T = unknown>(path: `/admin/${string}`, body?: unknown): Promise<T> {
    const headers = { "X-Test-User": testUserHeader({ id: testAccount(OWNER.id), email: OWNER.email }) };
    const r = await (body === undefined ? this.api.get(path, { headers }) : this.api.post(path, { headers, data: body }));
    expect(r.ok(), `${path}: ${r.status()} ${await r.text()}`).toBeTruthy();
    return r.json();
  }

  /** Approve addresses as the dashboard does (POST /admin/beta). Each one's
   *  months start when an account with it signs in for the first time. */
  async approve(...emails: string[]): Promise<void> {
    const { invalid } = await this.admin<{ invalid: { index: number }[] }>("/admin/beta", { emails });
    expect(invalid, "addresses the server didn't take").toEqual([]);
  }

  /** After the test (the stub fixture): what it changed for the whole stub
   *  is as the stub started. */
  async putBack(): Promise<void> {
    if (this.changed) await this.config({ reset: true });
    if (this.clock !== null) await this.says(this.clock);
    this.changed = false;
    this.clock = null;
  }

  /** A stub clip to upload: grid.mp4, speech.mp4, speech_land.mp4, long.webm,
   *  portrait.webm / landscape.webm (VP8: the browser can read their frame),
   *  and ones POST /jobs refuses (audio.m4a, silent.mp4, short.mp4, and
   *  silent.webm, which the page can't refuse itself). */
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
      | "silent.webm"
      | "short.mp4",
  ): Promise<Buffer> {
    const r = await this.api.get(`/_test/media/${name}`, { timeout: 240_000 });
    expect(r.ok(), `media ${name}`).toBeTruthy();
    return r.body();
  }

  async info(): Promise<StubInfo> {
    return (await this.api.get("/_test/info")).json();
  }
}

// ── test auth (E2E_MODE=auth, @auth suites) ─────────────────────────

export type TestUser = { id: string; plan: string | null; email: string | null; header: string };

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

/** A placeholder address of this test's account `name` alone (testAccount). */
export const testEmail = (name?: string): string => `${testAccount(name)}@example.com`;

/**
 * Sign `page` in with test auth (NEXT_PUBLIC_AUTH_TEST / CLEO_AUTH_TEST):
 * an account of its own per test, project and attempt (testAccount);
 * `id` names one of several in a test, and gets the same suffix — the id
 * of an account this attempt has signed in already (`user.id`: another
 * device of it) is taken as it is. `plan` overrides the user's
 * entitlement; `email` is its verified address (testEmail(), or OWNER for
 * the owner), without one it has none. Returns the user and the
 * X-Test-User value the app sends from the next URL on. (Stored from
 * /robots.txt: our origin without the app. A page of the app signs in too
 * once its scripts run, and the test's next URL cut its GET /me.)
 */
export async function signedIn(
  page: Page,
  opts: { plan?: "starter" | "pro" | "studio" | "none"; id?: string; email?: string } = {},
): Promise<TestUser> {
  const info = base.info();
  const own = opts.id?.startsWith(`e2e_${info.project.name}_`) && opts.id.endsWith(attemptSuffix(info));
  const user = { id: own ? opts.id! : testAccount(opts.id, info), plan: opts.plan ?? null, email: opts.email ?? null };
  await page.goto("/robots.txt");
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [TEST_USER_KEY, JSON.stringify(user)]);
  return { ...user, header: testUserHeader(user) };
}

/**
 * Sign `page` in as a customer in `state` (after stub.selling()): this test's
 * own account, or `id` as one of several. The account, its address and its
 * newest order.
 */
export async function signedInCustomer(
  page: Page,
  stub: Stub,
  state: CustomerState,
  { id, ...opts }: { id?: string; plan?: PlanId; days?: number } = {},
): Promise<TestUser & { email: string; order: string }> {
  const account = testAccount(id);
  const { selling } = await stub.config({ selling: { customers: [{ id: account, state, ...opts }] } });
  const email = testEmail(id);
  return { ...(await signedIn(page, { id, email })), email, order: selling.customers[account] };
}

/**
 * WebKit logs a fetch that a page being left still starts ("Fetch API
 * cannot load <url> due to access control checks.") as a console error,
 * and Playwright's WebKit reports that as a page error: Next's
 * prefetches of the links in view when a test navigates away (from
 * /imprint in openWithStorage, timing-dependent), and the first requests
 * of a page left early (accounts on: GET /me, /billing/config). Chromium
 * drops them silently, and the page's own error listeners never see them.
 * A request that really failed (refused by CORS, no connection) reads the
 * same but has a requestfailed event with the reason: it still counts
 * (pageErrors below). The same goes for a chunk a page being left still
 * asks for ("Failed to load chunk <path> from module …", its name before it
 * where nothing caught it): one that is missing has an answer that says so.
 * The URL such an error names, without its scheme (Playwright cuts a line
 * without a stack at its first colon), else null.
 */
function unanswered(e: Error): string | null {
  const chunk = /^(?:ChunkLoadError: )?Failed to load chunk (\/\S+) from module /.exec(e.message)?.[1];
  if (chunk) return withoutScheme(WEB) + chunk;
  const first = (e.stack || e.message).split("\n")[0];
  return /(\/[^\s/]+\/\S*) due to access control checks\.$/.exec(first)?.[1] ?? null;
}

const withoutScheme = (url: string) => url.replace(/^https?:\//, "");

/** Next's prefetch of a link of ours (an RSC request). */
const isPrefetch = (url: string) => url.startsWith(`${withoutScheme(WEB)}/`) && /[?&]_rsc=/.test(url);

type Fixtures = { stub: Stub; pageErrors: string[] };

export const test = base.extend<Fixtures>({
  stub: async ({ playwright }, use) => {
    const api = await playwright.request.newContext({ baseURL: API });
    const stub = new Stub(api);
    await use(stub);
    await stub.putBack();
    await api.dispose();
  },
  pageErrors: [
    async ({ page }, use) => {
      const errors: string[] = [];
      const urls: string[] = [];
      const failed = new Set<string>();
      page.on("pageerror", (e) => {
        const url = unanswered(e);
        if (url === null) errors.push(e.message);
        else if (!isPrefetch(url)) urls.push(url);
      });
      page.on("requestfailed", (r) => {
        if (!r.failure()?.errorText.includes("cancelled")) failed.add(withoutScheme(r.url()));
      });
      page.on("response", (r) => {
        if (r.status() >= 400 && r.url().includes("/_next/static/")) failed.add(withoutScheme(r.url()));
      });
      await use(errors);
      // (Judged now: the reason comes after the error.)
      errors.push(...urls.filter((url) => failed.has(url)).map((url) => `${url}: the request failed`));
      expect(errors, "uncaught errors on the page").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
