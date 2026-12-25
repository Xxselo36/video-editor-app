/**
 * Everything that talks to the FastAPI backend goes through here.
 *
 * Auth off: plain fetch() against backendUrl() — requests are exactly
 * what they were before accounts existed.
 * Auth on: API calls carry `Authorization: Bearer <Clerk JWT>`; URLs the
 * browser loads by itself (<video>, <img>, download links) can't send
 * headers, so they carry the per-user media token from GET /me (?t=), the
 * finished video and a project's files to take away the project's own
 * token (fileUrl).
 */
import { useState, useSyncExternalStore } from "react";
import { AUTH_ENABLED, authHeader, cachedAuthToken, getAuthToken } from "@/lib/auth";
import { noteAnswer } from "@/lib/serverClock";

// Backend host: explicit env wins, else the page's hostname on port
// 8000 — so a phone on the LAN (192.168.x.y:3000) hits 192.168.x.y:8000,
// not its own localhost. Called lazily so it runs in the browser.
export function backendUrl(): string {
  if (process.env.NEXT_PUBLIC_BACKEND_URL) {
    return process.env.NEXT_PUBLIC_BACKEND_URL;
  }
  if (typeof window === "undefined") return "";
  return `${window.location.protocol}//${window.location.hostname}:8000`;
}

/** Fired (debounced) when the backend answers 401 — the Clerk shell
 *  opens sign-in. Never treat a 401 as "job gone". */
export const AUTH_REQUIRED_EVENT = "cleocuts:auth-required";
let lastAuthEvent = 0;

export function notifyAuthRequired(): void {
  if (!AUTH_ENABLED || typeof window === "undefined") return;
  // The dashboard polls every 2 s per job: without the debounce an
  // expired session would re-open sign-in over and over.
  const now = Date.now();
  if (now - lastAuthEvent < 10_000) return;
  lastAuthEvent = now;
  window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
}

/** Fired when the backend says that this account was deleted: here, in
 *  another tab, on another device (its token outlives it by a minute).
 *  AppGate takes the person to the page that says so. */
export const ACCOUNT_DELETED_EVENT = "cleocuts:account-deleted";

/** A 401: why? */
async function unauthorized(r: Response): Promise<void> {
  if ((await apiError(r)).code === "account_deleted") window.dispatchEvent(new CustomEvent(ACCOUNT_DELETED_EVENT));
  else notifyAuthRequired();
}

export type ApiInit = RequestInit & {
  /** The page is going away: don't await anything before fetch(). */
  unloading?: boolean;
};

/** fetch() from our server; its answer also says what time it is there
 *  (lib/serverClock). By itself for what is public: no token, so no CORS
 *  preflight. */
export async function serverFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const sentAt = Date.now();
  const r = await fetch(`${backendUrl()}${path}`, init);
  noteAnswer(r, init, sentAt);
  return r;
}

async function send(path: string, { unloading, ...rest }: ApiInit): Promise<Response> {
  if (!AUTH_ENABLED) return serverFetch(path, rest);
  // Unload saves use the cached token: an await here would let the page
  // die before the request is even sent.
  const token = unloading || rest.keepalive ? cachedAuthToken() : await getAuthToken();
  const headers = new Headers(rest.headers);
  if (token) headers.set(...authHeader(token));
  const r = await serverFetch(path, { ...rest, headers });
  if (r.status === 401) void unauthorized(r.clone());
  return r;
}

/** How long a request waits for its turn at most, in all. */
export const TURN_MAX_MS = 60_000;

/** What is the same a little later. */
const CAN_WAIT = ["GET", "DELETE"];

/**
 * A request to our server. One that came too soon (429: more was asked than
 * goes at a time; Retry-After says when it goes again) and only reads or
 * deletes waits for its turn and is sent again, so whoever loads or polls
 * something, or deletes many projects, needn't know of it. What is saved or
 * started is its sender's to send again: there may be something newer by
 * then.
 */
export async function apiFetch(path: string, init: ApiInit = {}): Promise<Response> {
  const end = Date.now() + TURN_MAX_MS;
  for (;;) {
    const r = await send(path, init);
    if (r.status !== 429 || !CAN_WAIT.includes(init.method ?? "GET")) return r;
    const wait = Number(r.headers.get("Retry-After")) * 1000;
    if (!(wait > 0) || Date.now() + wait > end) return r;
    await passed(wait, init.signal);
  }
}

/** `ms` later, or as soon as `signal` aborts. */
function passed(ms: number, signal?: AbortSignal | null): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal?.addEventListener("abort", done);
  });
}

/** Headers for the XHR uploads (they need progress events, so no fetch). */
export async function authHeaders(): Promise<Record<string, string>> {
  const token = await getAuthToken();
  if (!token) return {};
  const [name, value] = authHeader(token);
  return { [name]: value };
}

/** A non-2xx backend answer, with FastAPI's `detail` parsed. */
export class ApiError extends Error {
  status: number;
  detail: unknown;
  /** The whole JSON body: refusals put extra fields next to `detail`
   *  ({"detail":"file_too_large","max_gb":4}). */
  body: Record<string, unknown> | null;
  constructor(status: number, detail: unknown, body: Record<string, unknown> | null = null) {
    super(`${status}: ${typeof detail === "string" ? detail : JSON.stringify(detail)}`);
    this.status = status;
    this.detail = detail;
    this.body = body;
  }
  /** detail.code ({"detail":{"code":…}}) or a plain string detail. */
  get code(): string | null {
    return detailCode(this.detail);
  }
  /** A numeric field of the answer, from the body or from detail. */
  num(field: string): number | null {
    const d = this.detail && typeof this.detail === "object" ? (this.detail as Record<string, unknown>) : {};
    const v = this.body?.[field] ?? d[field];
    return typeof v === "number" && isFinite(v) ? v : null;
  }
}

export function parseDetail(body: string): unknown {
  try {
    const j = JSON.parse(body);
    return j && typeof j === "object" && "detail" in j ? j.detail : j;
  } catch {
    return body;
  }
}

export function detailCode(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "code" in detail) {
    const c = (detail as { code?: unknown }).code;
    return typeof c === "string" ? c : null;
  }
  return null;
}

/** ApiError from a status + raw body (fetch or XHR answers). */
export function apiErrorFromText(status: number, text: string): ApiError {
  let body: Record<string, unknown> | null = null;
  try {
    const j = JSON.parse(text);
    if (j && typeof j === "object" && !Array.isArray(j)) body = j;
  } catch {
    /* not JSON */
  }
  return new ApiError(status, parseDetail(text), body);
}

export async function apiError(r: Response): Promise<ApiError> {
  let text = "";
  try {
    text = await r.text();
  } catch {
    /* body unreadable */
  }
  return apiErrorFromText(r.status, text);
}

// ── Media URLs ────────────────────────────────────────────────────────
// The token is stable for a whole UTC day (backend accepts today's and
// yesterday's), so a <video> keeps working through a long edit session.
let mediaToken: string | null = null;
let mediaReady = !AUTH_ENABLED;
let mediaWaiters: (() => void)[] = [];
const mediaSubs = new Set<() => void>();

/** Called by lib/account after GET /me. */
export function setMediaAccess(token: string | null, ready: boolean): void {
  if (token === mediaToken && ready === mediaReady) return;
  mediaToken = token;
  mediaReady = !AUTH_ENABLED || ready;
  if (mediaReady) {
    const w = mediaWaiters;
    mediaWaiters = [];
    w.forEach((f) => f());
  }
  mediaSubs.forEach((f) => f());
}

function subscribeMedia(cb: () => void): () => void {
  mediaSubs.add(cb);
  return () => {
    mediaSubs.delete(cb);
  };
}

/** True once media URLs can be built (always with auth off). Render no
 *  <img>/<video> before that: a tokenless first try fails for good. */
export function useMediaReady(): boolean {
  return useSyncExternalStore(subscribeMedia, () => mediaReady, () => !AUTH_ENABLED);
}

export function isMediaReady(): boolean {
  return mediaReady;
}

/** Resolves true once media URLs can be built, false if that didn't
 *  happen within `timeoutMs` — callers must not build URLs then. */
export function whenMediaReady(timeoutMs = 10_000): Promise<boolean> {
  if (mediaReady) return Promise.resolve(true);
  return new Promise((resolve) => {
    mediaWaiters.push(() => resolve(true));
    setTimeout(() => resolve(mediaReady), timeoutMs);
  });
}

// proxy-video: the full normalized source at ≤720p (seconds = source
// seconds), which the editor plays and cuts client-side (lib/editPlayback).
// peaks: the audio envelope the v2 editor snaps text cuts to (UX10).
// filmstrip: the v2 timeline's thumbnail sprite (UX7b).
export type MediaRoute =
  | "preview-video"
  | "proxy-video"
  | "thumbnail"
  | "poster"
  | "peaks"
  | "filmstrip";

/** The finished video as a page plays it (watch), and what one takes away
 *  of a project: that video and its clips, the export's caption files
 *  (UX11). Their addresses: fileUrl. */
export type FileRoute = "watch" | "download" | "captions.srt" | "captions.vtt";

function jobUrl(
  jobId: string,
  route: MediaRoute | FileRoute,
  query: Record<string, string | number>,
  token: string | null,
): string {
  const parts = Object.entries(query).map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`);
  if (AUTH_ENABLED && token) parts.push(`t=${encodeURIComponent(token)}`);
  return `${backendUrl()}/jobs/${jobId}/${route}${parts.length ? `?${parts.join("&")}` : ""}`;
}

export function mediaUrl(
  jobId: string,
  route: MediaRoute,
  query: Record<string, string | number> = {},
): string {
  return jobUrl(jobId, route, query, mediaToken);
}

/** The UTC day of a token ("<account>.<day>.<signature>"). */
const dayOf = (token: string) => Number(token.split(".").at(-2));

/**
 * The address of a finished video or a file to take away. People copy it, or
 * open it in another browser: `own` is the project's own token (download_token
 * in GET /jobs/{id} and the rows, for a player watch_token), which opens this
 * project's files and nothing else. Good on its day and the next, like the
 * media token, which stands in for one that is older (GET /me renews it, also
 * on a page left open for days) or missing (a server from before it).
 */
export function fileUrl(
  jobId: string,
  route: FileRoute,
  own: string | null | undefined,
  query: Record<string, string | number> = {},
): string {
  const over = own && mediaToken && dayOf(own) < dayOf(mediaToken) - 1;
  return jobUrl(jobId, route, query, own && !over ? own : mediaToken);
}

/**
 * A media URL frozen for the lifetime of the element using it (a new
 * src would restart playback), or null until the token is known.
 */
export function useMediaUrl(
  jobId: string,
  route: MediaRoute,
  query: Record<string, string | number> = {},
): string | null {
  return useFrozen(keyOf(jobId, route, query), () => mediaUrl(jobId, route, query));
}

/** fileUrl for a player, frozen likewise (`own` is another one every day). */
export function useFileUrl(
  jobId: string,
  route: FileRoute,
  own: string | null | undefined,
  query: Record<string, string | number> = {},
): string | null {
  return useFrozen(keyOf(jobId, route, query), () => fileUrl(jobId, route, own, query));
}

const keyOf = (jobId: string, route: string, query: Record<string, string | number>) =>
  `${jobId}/${route}?${JSON.stringify(query)}`;

/** `url()` once media URLs can be built, the same until `key` changes. */
function useFrozen(key: string, url: () => string): string | null {
  const ready = useMediaReady();
  const [frozen, setFrozen] = useState<{ key: string; url: string } | null>(() => (ready ? { key, url: url() } : null));
  if (ready && frozen?.key !== key) {
    const next = { key, url: url() };
    setFrozen(next);
    return next.url;
  }
  return frozen?.key === key ? frozen.url : null;
}

/** Public backend assets (caption previews) — never need auth. */
export function publicUrl(path: string): string {
  return `${backendUrl()}${path}`;
}
