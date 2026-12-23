/**
 * Where the e2e run's servers live, shared by playwright.config.ts and
 * the specs. The web build must talk to the stub: it is built with
 * NEXT_PUBLIC_BACKEND_URL=API (the webServer does that for `dev`/`build`;
 * CI builds once up front).
 *
 * E2E_MODE picks the backend flavour for the whole run (one stub per run):
 *   anon  the anonymous beta (accounts off) — every suite without a tag
 *   auth  accounts on with test auth (CLEO_AUTH_TEST / NEXT_PUBLIC_AUTH_TEST):
 *         the suites tagged @auth
 *   r2    media + uploads in R2 (moto): the suites tagged @r2
 *   selling  accounts on and plans for sale (NEXT_PUBLIC_BILLING_ENABLED=1):
 *         the suites tagged @selling, in today's app
 */
export type Mode = "anon" | "auth" | "r2" | "selling";

export const MODE = (process.env.E2E_MODE ?? "anon") as Mode;
/** Accounts are on, with test auth: here and at the stub (--auth). */
export const ACCOUNTS = MODE === "auth" || MODE === "selling";
export const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 3501);
export const STUB_PORT = Number(process.env.E2E_STUB_PORT ?? 8501);
export const WEB = `http://localhost:${WEB_PORT}`;
export const API = `http://localhost:${STUB_PORT}`;
/**
 * E2E_EDITOR_V2=1: the web build is on the v2 editor (UX7: the default,
 * NEXT_PUBLIC_EDITOR_V2 unset or "1") and the run executes the @editor-v2
 * suites only. Without it the run covers the v1 editor: the build must
 * have NEXT_PUBLIC_EDITOR_V2=optin (playwright.config.ts sets it for
 * `dev`/`build`; CI: web.yml), and the @editor-v2 suites are skipped.
 * With E2E_MODE=auth or r2 the run executes the suites tagged with both;
 * E2E_MODE=selling is always this app.
 */
export const EDITOR_V2 = process.env.E2E_EDITOR_V2 === "1" || MODE === "selling";
/** Suites tagged @nightly run only with E2E_NIGHTLY=1. */
export const NIGHTLY = process.env.E2E_NIGHTLY === "1";
