/**
 * The pick-time check (D9): a video the server would refuse is refused
 * before any byte goes up (an audio file, one without a sound track, over
 * the size or length limit, under the minimum; an account whose uploads
 * need something that grants them, or more minutes than are left), so the
 * reason shows on "New video" and nothing is uploaded or listed. The
 * server's rules; it checks again anyway, and so does uploadJob.
 */
import { accessOf, minutesOf } from "@/lib/access";
import { refreshMe, type Me, type Paywall } from "@/lib/account";
import { getConfig, type Limits } from "@/lib/config";
import type { ErrorParams } from "@/lib/errors";
import { chargedSeconds } from "@/lib/minutes";
import type { VideoPicture } from "@/lib/mp4Header";
import { refusalParams, uploadLimitHit } from "@/lib/uploadLimits";
import type { VideoProbe } from "@/features/start/probe";

/** A code with its params (lib/errors words it), or the plan dialog. */
export type Refusal = { code: string; params: ErrorParams } | { paywall: Paywall };

/** What holds the account's uploads (backend/access.py enforced). */
export type AccountHold = {
  /** Something grants it uploads: a plan, the beta. */
  granted: boolean;
  /** Of the running period; null: not known. */
  leftSeconds: number | null;
  /** When new minutes come. */
  resetsAt?: string | number | null;
  /** Plans are sold: a refusal leads to them (the dialog). Else it is said
   *  on the card: in the closed beta there is nothing to buy. */
  plans: boolean;
};

/** Why this video can't go up, or null. `duration` null: the browser
 *  can't read it (the server probes); `picture`: its size and frame rate
 *  from the header (the length cap of its format; none: the heavy cap);
 *  `tracks`: the header's (none: not known, the server looks); `account`
 *  null: nothing holds its uploads, or it isn't known. */
export function uploadRefusal(i: {
  size: number;
  type: string;
  duration: number | null;
  picture?: VideoPicture | null;
  tracks?: VideoProbe["tracks"];
  limits: Limits;
  account: AccountHold | null;
}): Refusal | null {
  // (The server answers no_video and no_audio once it probed the file:
  // after gigabytes went up.)
  if (i.type.startsWith("audio/") || i.tracks?.video === 0) return { code: "no_video", params: {} };
  if (i.tracks?.sound === 0) return { code: "no_audio", params: {} };
  const limit = uploadLimitHit(i.size, i.duration, i.limits, i.picture);
  if (limit) return { code: limit.code, params: refusalParams(limit.code, limit.params, i, i.limits) };
  const a = i.account;
  if (!a) return null;
  if (!a.granted) return a.plans ? { paywall: { code: "subscription_required" } } : { code: "no_access", params: {} };
  if (a.leftSeconds === null) return null;
  // As backend access._minutes_refusal: what the upload would be charged
  // (whole seconds, at least the minimum: also for a length the browser
  // couldn't read), and no minutes left refuses any video.
  const needed = chargedSeconds(i.duration, i.limits);
  if (a.leftSeconds > 0 && needed <= a.leftSeconds) return null;
  const left = Math.round(a.leftSeconds);
  const resetsAt = a.resetsAt ?? null;
  return a.plans
    ? { paywall: { code: "quota_exceeded", remainingSeconds: left, neededSeconds: needed || null, resetsAt } }
    : { code: "quota_exceeded", params: { remaining_seconds: left, needed_seconds: needed || null, resets_at: resetsAt } };
}

/** What holds `me`'s uploads, as the server does: minutes count once the
 *  access gate is on or billing is enforced (in shadow nobody is refused);
 *  the owner has none to run out of. Without an answer about its access
 *  (an older backend) only enforced billing without a plan is a no.
 *  `billingOn`: the billing config says billing is on. */
function holdOf(me: Me | null, billingOn: boolean): AccountHold | null {
  if (!me) return null;
  const plans = billingOn && me.billing?.enabled === true;
  const enforced = plans && me.billing?.enforce === true;
  if (!enforced && me.access?.gate !== "on") return null;
  const who = accessOf(me);
  if (who === "owner") return null;
  const minutes = minutesOf(me);
  return {
    granted: who === "unknown" ? Boolean(me.plan) || !enforced : who !== "none",
    leftSeconds: minutes?.leftSeconds ?? null,
    resetsAt: minutes?.renewsAt,
    plans,
  };
}

/** How long a no to the account waits for what GET /me says now. */
const ASK_AGAIN_MS = 3_000;

/** uploadRefusal with the deployment's limits (GET /config), the probe's
 *  length and picture and the account's access, plan and minutes (GET
 *  /me). */
export async function precheckUpload(
  file: File,
  probe: VideoProbe | null,
  me: Me | null,
  billingOn: boolean,
): Promise<Refusal | null> {
  const { limits } = await getConfig();
  const check = (account: AccountHold | null) =>
    uploadRefusal({
      size: file.size,
      type: file.type,
      duration: probe?.duration ?? null,
      picture: probe?.picture ?? null,
      tracks: probe?.tracks,
      limits,
      account,
    });
  const ofVideo = check(null);
  if (ofVideo) return ofVideo;
  const no = check(holdOf(me, billingOn));
  if (!no) return null;
  // What this page knows of the account may be old (new minutes came, some
  // were credited back, a plan since): asked again before it is a no.
  const now = await Promise.race([refreshMe(), new Promise<null>((r) => setTimeout(r, ASK_AGAIN_MS, null))]);
  return now ? check(holdOf(now, billingOn)) : no;
}
