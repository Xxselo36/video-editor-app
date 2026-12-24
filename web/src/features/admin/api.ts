/**
 * The owner's routes (backend/admin_api.py), asked as the signed-in owner.
 * E-mail addresses go in JSON bodies only, never in a URL, and no error
 * thrown here carries more than a status. Everyone else gets 404 from all of
 * them: then /me is asked again, and the page is gone with the owner's flag
 * (./AdminPage).
 */
import { apiFetch, type ApiInit } from "@/lib/api";
import { refreshMe } from "@/lib/account";
import { ms } from "./format";
import type { ApproveResult, BetaList, Failures, Overview, RunningJobs, UserFilter, Users } from "./types";

type Answer = Record<string, unknown>;

async function ask(path: string, init?: ApiInit): Promise<Answer> {
  const r = await apiFetch(path, init);
  if (r.status === 404) void refreshMe();
  if (!r.ok) throw new Error(`admin: ${r.status}`);
  const body: unknown = await r.json();
  if (!body || typeof body !== "object") throw new Error("admin: no object");
  return body as Answer;
}

/** The answer has the lists the dashboard reads; else it counts as none. */
function has<T>(body: Answer, ...lists: (keyof T & string)[]): T {
  if (!lists.every((name) => Array.isArray(body[name]))) throw new Error("admin: unknown answer");
  return body as T;
}
/** … and says when it was made. */
function dated<T extends { as_of: string }>(body: Answer, ...lists: (keyof T & string)[]): T {
  if (ms(body.as_of as string) === null) throw new Error("admin: no time");
  return has<T>(body, ...lists);
}

const post = (body: unknown): ApiInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Where the reader is: "today" starts at their midnight, by the zone's name
 *  also on a day the clocks change. Minutes east of UTC for a server that
 *  doesn't know the name. */
const here = () =>
  new URLSearchParams({
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone ?? "",
    tz_offset_min: String(-new Date().getTimezoneOffset() || 0),
  });

export const getOverview = async (signal: AbortSignal) =>
  dated<Overview>(await ask(`/admin/overview?${here()}`, { signal }), "warnings", "unavailable");

export const getBeta = async (signal: AbortSignal) => dated<BetaList>(await ask("/admin/beta", { signal }), "emails");

export const getRunning = async (signal: AbortSignal) => dated<RunningJobs>(await ask("/admin/jobs?view=running", { signal }), "jobs");

export const getFailures = async (signal: AbortSignal) =>
  // (The single failures aren't shown: the groups count all of them.)
  dated<Failures>(await ask("/admin/jobs?view=failed&limit=1", { signal }), "groups_24h");

/** `q`: what the owner looks for, as he typed it. */
export type UsersQuery = { filter: UserFilter; limit: number; q?: string };
/** The most rows one answer holds (backend USERS_MAX_LIMIT). */
export const USERS_MAX = 500;

export const getUsers = async ({ filter, limit, q }: UsersQuery, signal: AbortSignal) => {
  const which = `access=${filter}&limit=${limit}&${here()}`;
  return dated<Users>(await (q ? ask(`/admin/users/search?${which}`, { ...post({ q }), signal }) : ask(`/admin/users?${which}`, { signal })), "users");
};

/** Approve addresses: what became of each, in their order. */
export async function approve(emails: string[]): Promise<ApproveResult[]> {
  const body = has<{ results: { index: number; result: ApproveResult }[] }>(await ask("/admin/beta", post({ emails })), "results");
  const by = new Map(body.results.map((r) => [r.index, r.result]));
  return emails.map((_, i) => by.get(i) ?? "invalid");
}

/** Take an address off the list (its row stays, as "removed"). */
export async function removeFromBeta(email: string): Promise<void> {
  await ask("/admin/beta/remove", post({ emails: [email] }));
}

/** Delete its row for good: somebody asked for it. */
export async function forgetAddress(email: string): Promise<void> {
  await ask("/admin/beta/remove", post({ emails: [email], forget: true }));
}
