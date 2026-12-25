/**
 * The account is deleted (./DeleteAccount, or the server said so to a page
 * that was still open): this browser forgets what it keeps about it, signs
 * out, and goes to the page that says so (/deleted). That page comes whatever
 * else fails.
 */
import { DELETED_PATH } from "@/lib/accountGone";
import { deletedPage, markGone, readGone } from "@/lib/accountGoneMark";
import { ACTIVE_JOBS_KEY } from "@/lib/activeJobs";
import { ACCOUNT_DELETED_EVENT } from "@/lib/api";
import { getAuthState, signOutTo } from "@/lib/auth";
import { LIBRARY_KEY } from "@/lib/library";
import { JOBS_KEY } from "@/lib/scopedStorage";
import { unload } from "@/lib/unload";
import { forgetUploadsOf } from "@/lib/uploadResume";
import { forgetJobs, knownJobIds } from "@/features/jobs/jobsStore";
import { isUploadId } from "@/features/jobs/projects";
import { PENDING_KEY, PREFS_KEY } from "@/features/start/captionDefault";
import { controllers, retries } from "@/features/upload/uploadState";

let leaving: Promise<void> | null = null;
let withPlan = false;

/** The dialog is about to have the account deleted: does a plan end with it?
 *  Said before the server is asked, for its answer needn't be the first to
 *  tell: from the deletion's first step on, anything else this page asks for
 *  is refused as "account deleted". */
export function planEndsToo(ends: boolean): void {
  withPlan = ends;
}

/** Once, however many tell of it; one that is late (the answer to the dialog
 *  can take longer than all of this) finds it said, and nothing to do. */
export function leaveAccount(): Promise<void> {
  if (window.location.pathname === DELETED_PATH) return leaving ?? Promise.resolve();
  markGone({ id: getAuthState().userId, plan: withPlan });
  if (!leaving) {
    leaving = leave().finally(() => {
      leaving = null;
      withPlan = false;
    });
    // So that the app here doesn't take it for a session that has ended
    // (AppGate), also where the mark found no room.
    window.dispatchEvent(new CustomEvent(ACCOUNT_DELETED_EVENT));
  }
  return leaving;
}

async function leave(): Promise<void> {
  // (Signed out already: another tab was faster.)
  await within(3_000, forgetAccount(getAuthState().userId ?? readGone()?.id ?? null));
  const to = deletedPage(withPlan);
  // Clerk goes there itself. The session it would end may be gone already,
  // with the account: when it can't, we go.
  await within(5_000, signOutTo(to));
  if (window.location.pathname !== DELETED_PATH) window.location.replace(to);
}

/** Until `p` is settled either way, but no longer than this. */
const within = (ms: number, p: Promise<unknown>): Promise<void> =>
  new Promise((resolve) => {
    setTimeout(resolve, ms);
    p.then(() => resolve(), () => resolve());
  });

/**
 * What this browser keeps about the account: uploads (one that runs would
 * have the browser ask whether to leave the page), its lists of projects,
 * what the editor kept of them, the last choices, the records of interrupted
 * uploads. What belongs to the browser stays: the language, which hints were
 * seen. Every step on its own: storage can be blocked.
 */
export async function forgetAccount(userId: string | null): Promise<void> {
  const ids = knownJobIds();
  await stopUploads();
  // First what the page itself holds: it would write its lists again.
  forgetJobs(ids);
  forgetStored({ local: () => localStorage, session: () => sessionStorage }, userId, ids);
  if (userId) await forgetUploadsOf(userId);
}

async function stopUploads(): Promise<void> {
  unload.asks = false;
  const running = new Set([...controllers.keys(), ...retries.keys()]);
  if (!running.size) return;
  const { cancelUpload } = await import("@/features/upload/uploadControls");
  await Promise.allSettled(
    [...running].map(async (id) => {
      // (Not one whose project is just being made: here that one, too.)
      if (!(await cancelUpload(id))) controllers.get(id)?.abort();
    }),
  );
}

type Stored = Pick<Storage, "length" | "key" | "getItem" | "setItem" | "removeItem">;

const keysOf = (store: Stored): string[] => Array.from({ length: store.length }, (_, i) => store.key(i) ?? "");

/** What the editor keeps of a project (features/editor/session/deviceCopy). */
const COPY = /^cleocuts\.editor\.(?:unsaved\.v1|unsavedDoc\.v1|title)\.(.+)$/;

/** The part of forgetAccount in localStorage and sessionStorage. */
export function forgetStored(stores: { local: () => Stored; session: () => Stored }, userId: string | null, ids: readonly string[]): void {
  const guard = (fn: () => void) => {
    try {
      fn();
    } catch {
      /* blocked: nothing is kept there */
    }
  };
  // This tab was the account's.
  guard(() => {
    const session = stores.session();
    for (const key of keysOf(session)) if (key.startsWith("cleocuts.")) session.removeItem(key);
  });
  guard(() => {
    const local = stores.local();
    const mine = new Set(ids.filter((id) => !isUploadId(id)));
    // Another account has lists here, too: then only what is known to be this
    // one's goes, else every project's.
    const lists = [JOBS_KEY, LIBRARY_KEY, ACTIVE_JOBS_KEY].map((key) => `${key}:`);
    const shared = keysOf(local).some((key) => lists.some((list) => key.startsWith(list) && key !== `${list}${userId}`));
    const goes = (id: string) => !shared || mine.has(id);
    for (const key of keysOf(local)) {
      const copyOf = COPY.exec(key)?.[1];
      if (copyOf ? goes(copyOf) : userId !== null && key.endsWith(`:${userId}`)) local.removeItem(key);
    }
    local.removeItem(PREFS_KEY);
    const waiting = JSON.parse(local.getItem(PENDING_KEY) ?? "null") as Record<string, unknown> | null;
    const rest = Object.entries(waiting ?? {}).filter(([id]) => !goes(id));
    if (rest.length) local.setItem(PENDING_KEY, JSON.stringify(Object.fromEntries(rest)));
    else local.removeItem(PENDING_KEY);
  });
}
