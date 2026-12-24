/**
 * How the selling pages ask the server: the answer, or a Refusal. A refusal
 * keeps the server's code (backend/errors.py PROTOCOL_CODES) and the fields
 * that go with it; the pages word it themselves, or leave it to lib/errors
 * (describeError), for which it is an ApiError like any other.
 */
import { ApiError, apiError, apiFetch, type ApiInit } from "@/lib/api";
import type { TickKey } from "./types";

export type RefusalParams = {
  /** tick_missing: the first one without its tick. */
  tick?: TickKey;
  /** change_blocked: one of BLOCKED (./types); sale_closed: paused, operator,
   *  mail, rules, terms or price_…. */
  reason?: string;
  /** order_pause: from when on it can be ordered again. */
  until?: string;
  /** invalid_payload: the field, and what it may hold. */
  field?: string;
  min?: string | number;
  max?: string | number;
  choices?: string[];
  /** already_subscribed: the customer portal. */
  portal_url?: string | null;
};

export class Refusal extends ApiError {
  readonly params: RefusalParams;
  constructor(
    e: ApiError,
    /** too_many_requests: seconds until it goes again. */
    readonly retryAfter: number | null = null,
  ) {
    super(e.status, e.detail, e.body);
    this.name = "Refusal";
    this.params = (e.body?.params as RefusalParams | undefined) ?? {};
    // (Not the whole answer, as ApiError puts it: it can hold the address of
    // a portal session, and messages reach the error reports.)
    this.message = `${e.status}: ${this.code}`;
  }
  /** connection_lost: no answer (status 0); server_no_response: one that isn't
   *  the server's own (a proxy's, while it restarts). */
  override get code(): string {
    const code = this.body?.code ?? (this.status ? null : this.detail);
    return typeof code === "string" ? code : "server_no_response";
  }
}

/** Any error of these calls has a code; this asks for one. */
export const refusedWith = (e: unknown, code: string): e is Refusal => e instanceof Refusal && e.code === code;

/** Did it go through? Nobody knows: there was no answer, or none in which the
 *  server decided anything. (For what is left once the codes that say it are
 *  dealt with.) */
export const outcomeUnknown = (e: unknown): boolean => !(e instanceof Refusal) || e.status === 0 || e.status >= 500;

/** What went wrong here, not at the server. */
export const ownRefusal = (code: "connection_lost" | "file_mismatch") => new Refusal(new ApiError(0, code));

/** The whole answer, or a Refusal. */
export async function answer(path: string, init?: ApiInit): Promise<Response> {
  let r: Response;
  try {
    r = await apiFetch(path, init);
  } catch {
    throw ownRefusal("connection_lost");
  }
  if (r.ok) return r;
  const seconds = Number(r.headers.get("Retry-After"));
  throw new Refusal(await apiError(r), seconds > 0 ? seconds : null);
}

export async function ask<T>(path: string, init?: ApiInit): Promise<T> {
  const r = await answer(path, init);
  try {
    return (await r.json()) as T;
  } catch {
    throw ownRefusal("connection_lost"); // it broke off
  }
}

export const post = (body: unknown): ApiInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** A page's one-time token, made anew for every view of it: a double tap or
 *  a request sent again carries the same one and is the same click. (Not
 *  crypto.randomUUID: that needs https, a phone on the dev server has none.) */
export function newToken(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}
