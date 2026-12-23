/**
 * What the signed-in account may do, read from GET /me (the closed beta,
 * backend/access.py me_fields): who it is to the upload card, the account
 * card and Settings (accessOf), whether the closed beta turns it away
 * (isClosedOut), whether it is the owner (isOwner: the dashboard), the
 * minutes it has left (minutesOf) and how often it can export each of its
 * videos (exportsPerVideo).
 *
 * Nobody is locked out by mistake: only the server's own
 * `access.can_process === false` reads "none", and not while it couldn't
 * read the account's address yet (whoUnknown). No answer yet, a failed
 * one, an older backend and accounts off all read "unknown", and the app
 * goes on as before; the server refuses what it has to before a byte
 * goes up.
 */
import { toMs, type ApiTime, type Me } from "@/lib/account";
import type { AppConfig } from "@/lib/config";

export type Access =
  /** The owner: everything, and no minutes to run out of. */
  | "owner"
  /** A plan (paid, or given), with or without the beta's minutes on top. */
  | "plan"
  /** The closed beta's grant alone. */
  | "beta"
  /** The server says nothing lets this account process videos. */
  | "none"
  /** Not known, or nobody is refused yet (the gate off or in shadow). */
  | "unknown";

export function accessOf(me: Me | null | undefined): Access {
  const access = me?.access;
  if (!access) return "unknown";
  if (access.can_process === false) return whoUnknown(me) ? "unknown" : "none";
  if (access.owner) return "owner";
  if (access.sources?.includes("plan")) return "plan";
  if (access.sources?.includes("beta")) return "beta";
  return "unknown";
}

/** The server doesn't know yet who this is (Clerk didn't answer it): an
 *  approved address or the owner's, as far as it can tell. It is asked
 *  again by itself (lib/account). */
export function whoUnknown(me: Me | null | undefined): boolean {
  return me?.access?.identity_unknown === true;
}

/** The closed beta's own no (the server's 403 no_access): no access, and
 *  no plan to get it with. With billing on the server asks for a plan
 *  instead (402 subscription_required), and so does the app. */
export function isClosedOut(me: Me | null | undefined): boolean {
  return accessOf(me) === "none" && !me?.billing?.enabled;
}

/** The owner, whom the server's /admin routes answer. */
export function isOwner(me: Me | null | undefined): boolean {
  return me?.admin === true;
}

/** How often this account can export each of its videos; null: no limit
 *  holds for it (the owner, uploads that aren't counted, the limit
 *  switched off) or the server hasn't said. The server's own rule
 *  (backend/access.py exports_limited), for what knows no more of a video
 *  than its row; what is left of an open one is GET /jobs/{id}'s
 *  exports_left. */
export function exportsPerVideo(me: Me | null | undefined, config: Pick<AppConfig, "exports_per_video">): number | null {
  const access = me?.access;
  if (!access || access.owner || whoUnknown(me)) return null;
  const counted = (access.gate ?? "off") !== "off" || me?.billing?.enabled === true;
  return counted ? (config.exports_per_video ?? null) : null;
}

export type MinutesLeft = {
  /** Minutes left, in all and used this period (0.1 steps). */
  left: number;
  total: number;
  used: number;
  /** The same as `left`, exact: what a video's length is compared with. */
  leftSeconds: number;
  /** When new minutes come. null: none do (the beta's last month ends
   *  with the grant; a contract was cancelled, or its month isn't paid), or
   *  it isn't known. */
  renewsAt: ApiTime;
  /** How many come then: a booked smaller plan's. Only while billing is on
   *  and some do. */
  renewsTo?: number;
};

/** The minutes of an account that has a number of them; null for the
 *  owner, an account whose uploads aren't counted, and while /me isn't
 *  known. */
export function minutesOf(me: Me | null | undefined): MinutesLeft | null {
  const m = me?.minutes;
  if (!m || m.unlimited || typeof m.limit !== "number" || typeof m.remaining !== "number") return null;
  // The server names the day itself while billing is on.
  const next = me.new_minutes;
  return {
    left: Math.max(0, m.remaining),
    total: m.limit,
    used: m.used,
    leftSeconds: Math.max(0, m.remaining_seconds ?? Math.round(m.remaining * 60)),
    ...(next === undefined
      ? { renewsAt: lastBetaMonth(me) ? null : (m.period_end ?? null) }
      : { renewsAt: next?.at ?? null, ...(next && { renewsTo: next.minutes }) }),
  };
}

/** The beta alone, in its last month: `period_end` is the grant's end. */
function lastBetaMonth(me: Me): boolean {
  if (accessOf(me) !== "beta") return false;
  const end = toMs(me.minutes?.period_end);
  const until = toMs(me.access?.beta?.until);
  return end !== null && until !== null && end >= until;
}
