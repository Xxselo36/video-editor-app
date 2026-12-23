/**
 * End-to-end suites (web/e2e) against the stub backend
 * (backend/tests/stub_server.py): `npm run test:e2e`.
 *
 * Projects: desktop (Chromium 1440×900) and pixel7 (mobile emulation) on
 * every PR, and iphone / iphone-auth / iphone-selling (WebKit as an iPhone
 * 15, the @safari suite only; the second with accounts on, the third with
 * plans for sale); webkit nightly (required for release from UX18).
 * E2E_MODE (e2e/support/env.ts) picks the backend flavour of the run:
 *   anon (default) · auth (@auth suites, test auth) · r2 (@r2 suites, moto)
 *   · selling (@selling suites: accounts on, plans for sale).
 * E2E_MODE=auth with E2E_EDITOR_V2=1 is the app with accounts on: the
 * suites tagged @auth and @editor-v2, one test at a time (`workers` below).
 * E2E_MODE=selling runs one at a time too, and always the v2 editor.
 * @nightly suites (R2 uploads, the visual screens) need E2E_NIGHTLY=1.
 * @alone suites measure time (the frames at joins, long tasks, scrolling):
 * another test beside them makes them fail now and then. CI gives them an
 * entry of their own with one worker (web.yml, editor-v2-alone) and leaves
 * them out of the others; a run here has them all unless told otherwise
 * (--grep @alone --workers=1, --grep-invert @alone).
 *
 * Servers (reused when already running, except on CI):
 *   stub  python ../backend/tests/stub_server.py (STUB_PYTHON, default python3)
 *   web   E2E_WEB=start (default: `next start`, build it first with
 *         NEXT_PUBLIC_BACKEND_URL=http://localhost:8501, and for a run
 *         without E2E_EDITOR_V2=1 NEXT_PUBLIC_EDITOR_V2=optin), build (build, then
 *         start) or dev (`next dev`; the default with accounts on)
 */
import { defineConfig, devices, type PlaywrightTestConfig } from "@playwright/test";
import { ACCOUNTS, API, EDITOR_V2, MODE, NIGHTLY, STUB_PORT, WEB, WEB_PORT } from "./e2e/support/env";

const CI = Boolean(process.env.CI);
const web = process.env.E2E_WEB ?? (ACCOUNTS ? "dev" : "start");
const webEnv: Record<string, string> = {
  NEXT_PUBLIC_BACKEND_URL: API,
  NEXT_TELEMETRY_DISABLED: "1",
  // UT1 interim captions on, with their test hook (captions-interim.spec).
  // E2E_WEB=start serves a build made with the same two (CI: web.yml).
  NEXT_PUBLIC_CAPTIONS_INTERIM: "1",
  NEXT_PUBLIC_TEST_PAGES: "1",
  ...(ACCOUNTS ? { NEXT_PUBLIC_AUTH_TEST: "1" } : {}),
  // What the landing and the legal pages say; whether anything is sold is the
  // stub's answer, set by each test (Stub.selling).
  ...(MODE === "selling" ? { NEXT_PUBLIC_BILLING_ENABLED: "1" } : {}),
  // UX7: the v2 editor shell is the default (E2E_EDITOR_V2=1 runs; CI: the
  // editor-v2-* entries); the other runs cover the v1 editor, so they say so
  // explicitly: "optin" (v1, `?editor=v2` opts a browser in — start.spec,
  // claim.spec).
  NEXT_PUBLIC_EDITOR_V2: EDITOR_V2 ? "1" : "optin",
};
const webCommand = {
  start: `npx next start -p ${WEB_PORT}`,
  build: `npx next build && npx next start -p ${WEB_PORT}`,
  dev: `npx next dev -p ${WEB_PORT}`,
}[web];
if (!webCommand) throw new Error(`E2E_WEB=${web}: use start, build or dev`);

const stubFlags = [
  `--port ${STUB_PORT}`,
  `--web-origin ${WEB}`,
  ACCOUNTS ? "--auth" : "",
  MODE === "r2" ? "--r2" : "",
].join(" ");

// Mode tags: a run executes its own mode's suites only. A v2-editor run
// (E2E_EDITOR_V2=1) executes the @editor-v2 suites only; other runs skip them.
// A v2-editor run in another mode (E2E_MODE=r2 E2E_EDITOR_V2=1: the
// resumable-upload suite) executes the suites tagged with both. Plans are sold
// in that app only, so @selling says it all.
const grep =
  MODE === "selling"
    ? /@selling\b/
    : EDITOR_V2
      ? MODE === "anon"
        ? /@editor-v2\b/
        : new RegExp(`^(?=.*@editor-v2\\b)(?=.*@${MODE}\\b)`)
      : MODE === "anon"
        ? undefined
        : new RegExp(`@${MODE}\\b`);
const grepInvert = [
  ...(MODE === "anon" ? [/@(auth|r2|selling)\b/] : []),
  ...(NIGHTLY ? [] : [/@nightly\b/]),
  ...(EDITOR_V2 ? [] : [/@editor-v2\b/]),
];

// The editor plays video without a user gesture (video.play() in tests).
const chromiumArgs = ["--autoplay-policy=no-user-gesture-required"];

const config: PlaywrightTestConfig = {
  testDir: "./e2e",
  globalSetup: "./e2e/support/global-setup.ts",
  timeout: 120_000,
  expect: { timeout: 10_000 },
  fullyParallel: true,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  // One worker with accounts on in the v2 editor: the closed-beta suites and
  // the selling ones change settings of the whole stub (the access gate, the
  // cost guard, who the owner is, the beta list; billing, Stripe, the mails),
  // so no other test may run meanwhile, in no project. Stub.config
  // (e2e/support/fixtures.ts) refuses them in a run with more, and resets
  // them after each test.
  workers: ACCOUNTS && EDITOR_V2 ? 1 : CI ? 2 : 3,
  reporter: CI ? [["list"], ["html", { open: "never" }], ["github"]] : [["list"]],
  grep,
  grepInvert: grepInvert.length ? grepInvert : undefined,
  use: {
    baseURL: WEB,
    locale: "en-US",
    timezoneId: "Europe/Berlin",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [
    {
      name: "desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
        launchOptions: { args: chromiumArgs },
      },
    },
    {
      name: "pixel7",
      use: { ...devices["Pixel 7"], launchOptions: { args: chromiumArgs } },
    },
    {
      // Nightly only (`--project=webkit`); required for release from UX18.
      name: "webkit",
      use: { ...devices["Desktop Safari"], viewport: { width: 1440, height: 900 } },
    },
    {
      // Safari's engine as an iPhone, on every PR (the safari-iphone
      // entry): the @safari tests (e2e/safari.spec.ts; New video's card
      // in e2e/start.spec.ts). The owner works on an iPhone, and
      // Chromium alone let a WebKit-only bug through (the Vorschau's
      // frame 0 px wide there, 2026-11).
      name: "iphone",
      grep: /@safari\b/,
      use: { ...devices["iPhone 15"] },
    },
    {
      // The same with accounts on (CI: the auth-iphone entry; E2E_MODE=auth
      // E2E_EDITOR_V2=1). A project's grep replaces the run's, so it names
      // all three tags.
      name: "iphone-auth",
      grep: /^(?=.*@auth\b)(?=.*@editor-v2\b)(?=.*@safari\b)/,
      use: { ...devices["iPhone 15"] },
    },
    {
      // … and with plans for sale (E2E_MODE=selling): in CI beside desktop
      // and pixel7 in the one selling entry.
      name: "iphone-selling",
      grep: /^(?=.*@selling\b)(?=.*@safari\b)/,
      use: { ...devices["iPhone 15"] },
    },
  ],
  webServer: [
    {
      command: `${process.env.STUB_PYTHON ?? "python3"} ../backend/tests/stub_server.py ${stubFlags}`,
      url: `${API}/health`,
      reuseExistingServer: !CI,
      timeout: 240_000,
      stdout: "pipe",
      // SIGTERM, not the default SIGKILL: the stub then stops moto and
      // deletes its throwaway database and media.
      gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
    },
    {
      command: webCommand,
      url: `${WEB}/imprint`,
      reuseExistingServer: !CI,
      timeout: 240_000,
      env: webEnv,
    },
  ],
};

export default defineConfig(config);
