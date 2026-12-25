/**
 * Account + billing state for the UI: GET /me (plan, media token, and what
 * the account may do and its minutes: read those through lib/access),
 * GET /billing/config (public plans/prices), the server-side project list,
 * and the way to the Stripe customer portal. Ordering, changing and ending
 * a contract: lib/selling, which only the pages that do it load.
 *
 * All of it is inert with auth off: nothing is fetched, the hooks return
 * their "off" values and the app behaves like the anonymous beta.
 * Billing is never switched on from env alone — the backend decides
 * (GET /billing/config), the frontend only follows.
 */
import { useEffect, useSyncExternalStore } from "react";
import {
  AUTH_ENABLED,
  BILLING_COPY,
  INITIAL_AUTH_STATE,
  getAuthState,
  subscribeAuth,
  type AuthState,
} from "@/lib/auth";
import { apiError, apiFetch, detailCode, serverFetch, setMediaAccess } from "@/lib/api";
import { LIBRARY_KEY, type LibraryEntry, type LibraryHookClip } from "@/lib/library";
import { ACTIVE_JOBS_KEY } from "@/lib/activeJobs";
import { JOBS_KEY, mergeStored, storedValue } from "@/lib/scopedStorage";
import type { ConfigSelling, MeSelling } from "@/lib/selling/types";

/** Landing-page copy only ("Open beta · free" → pricing CTA). */
export { BILLING_COPY } from "@/lib/auth";

export function useAuthState(): AuthState {
  return useSyncExternalStore(subscribeAuth, getAuthState, () => INITIAL_AUTH_STATE);
}

// ── Tiny external store helper ───────────────────────────────────────
function createStore<T>(initial: T) {
  let value = initial;
  const subs = new Set<() => void>();
  return {
    get: () => value,
    set: (v: T) => {
      value = v;
      subs.forEach((f) => f());
    },
    subscribe: (cb: () => void) => {
      subs.add(cb);
      return () => {
        subs.delete(cb);
      };
    },
  };
}

// ── GET /me ───────────────────────────────────────────────────────────
export type PlanId = "starter" | "pro" | "studio";
/** ISO string or unix seconds — whatever the backend sends. */
export type ApiTime = string | number | null | undefined;

/** What lets the account start paid work (an upload, an export, a span
 *  transcribed again): the closed beta's access gate, backend/access.py
 *  me_fields. Read it through lib/access (accessOf). */
export type MeAccess = {
  /** CLEO_ACCESS_GATE: only "on" refuses anybody. */
  gate?: "off" | "shadow" | "on";
  /** false only while the gate is on and nothing grants access. */
  can_process?: boolean;
  /** What grants it: the owner alone, or a plan and / or the beta. */
  sources?: ("owner" | "plan" | "beta")[];
  owner?: boolean;
  /** true: the server couldn't read the account's address yet, so "none"
   *  and "not the owner" aren't final (lib/access whoUnknown). */
  identity_unknown?: boolean;
  /** The beta grant of the account's verified address: running, or over
   *  (`active` false). null: it isn't on the list, or not any more. */
  beta?: {
    active: boolean;
    /** The first sign-in: the grant's months count from it. */
    activated_at?: ApiTime;
    /** When the grant ends. */
    until?: ApiTime;
    minutes_per_month?: number;
  } | null;
};

/** What `minutes` is the sum of: the beta grant's month, the plan's period. */
export type MinutesBucket = {
  kind: "beta" | "plan";
  limit_seconds: number;
  used_seconds: number;
  remaining_seconds: number;
  period_start?: ApiTime;
  period_end?: ApiTime;
};

/** GET /me (backend/main.py me). An older backend leaves out the fields
 *  it doesn't know: `access`, `admin` and the newer parts of `minutes`.
 *  Orders and the contract (MeSelling) are there while billing is on, and
 *  missing when the server couldn't read them. */
export type Me = Partial<MeSelling> & {
  auth_enabled: boolean;
  user?: { id: string; email: string | null; email_verified?: boolean };
  /** `enabled`: for this account (BillingConfig testers_only). */
  billing?: { enabled: boolean; enforce: boolean; test_mode?: boolean; reason?: string };
  /** What the account may use now. */
  plan?: PlanId | null;
  /** Plan granted by CLEO_COMP_USERS, not by a Stripe subscription. */
  comp?: boolean;
  /** As Stripe has it. Its plan can be another than the one that holds (paid
   *  but not started, a booked smaller one): show `contract`. */
  subscription?: {
    status: string;
    plan?: PlanId | null;
    renews_at?: ApiTime;
    ends_at?: ApiTime;
    test_mode?: boolean;
  } | null;
  access?: MeAccess;
  /** The owner: Settings lead to the dashboard (lib/access isOwner). */
  admin?: boolean;
  /** Of the running period, while the account's uploads are counted (with
   *  billing off too); null when they aren't or nothing grants access.
   *  Read them through lib/access (minutesOf): the owner's are counted
   *  without a limit (`unlimited`; limit and remaining are null). */
  minutes?: {
    limit: number | null;
    used: number;
    remaining: number | null;
    /** Exact seconds (the minutes above are rounded to 0.1). */
    limit_seconds?: number | null;
    used_seconds?: number;
    remaining_seconds?: number | null;
    /** The period that renews first. */
    period_start?: ApiTime;
    period_end?: ApiTime;
    unlimited?: boolean;
    buckets?: MinutesBucket[];
  } | null;
  media_token?: string;
};

/** `again`: asked once more after a failure. */
export type MeState = { status: "idle" | "loading" | "ready" | "error"; me: Me | null; again?: boolean };

const meStore = createStore<MeState>({ status: "idle", me: null });
const ME_OFF: MeState = { status: "idle", me: null };
let meInflight: { gen: number; promise: Promise<Me | null> } | null = null;
let meRetry: ReturnType<typeof setTimeout> | null = null;
let meFailures = 0;
let meGeneration = 0;
let meAt = 0;

export function useMe(): MeState {
  return useSyncExternalStore(meStore.subscribe, meStore.get, () => ME_OFF);
}

/** GET /me's last answer outside React (the words of a refusal), or null. */
export function getMe(): Me | null {
  return meStore.get().me;
}

/** How old that answer is: some of it only holds for a moment (whether an
 *  order is paid). */
export const meAgeMs = (): number => Date.now() - meAt;

/** The server asks Clerk again for an address it couldn't read after 60 s
 *  (backend/identity.py LOOKUP_BACKOFF_S). */
const WHO_AGAIN_MS = 65_000;

function askAgainIn(delay: number): void {
  if (meRetry) clearTimeout(meRetry);
  meRetry = setTimeout(() => {
    meRetry = null;
    void refreshMe();
  }, delay);
}

/** (Re)load /me. Retries with backoff while it fails, and while the server
 *  doesn't know yet who it is. */
export function refreshMe(): Promise<Me | null> {
  if (!AUTH_ENABLED || typeof window === "undefined") return Promise.resolve(null);
  // A request started before a sign-out / account switch belongs to the
  // previous user: its answer is dropped, so start a fresh one.
  if (meInflight && meInflight.gen === meGeneration) return meInflight.promise;
  const gen = meGeneration;
  const cur = meStore.get();
  if (!cur.me) meStore.set({ status: "loading", me: null, again: cur.status === "error" });
  const promise = loadMe(gen);
  meInflight = { gen, promise };
  void promise.finally(() => {
    if (meInflight?.promise === promise) meInflight = null;
  });
  return promise;
}

async function loadMe(gen: number): Promise<Me | null> {
  try {
    // (Never a browser's old copy: it says what this account may do now.)
    const r = await apiFetch("/me", { cache: "no-store" });
    let me: Me;
    if (r.status === 404) {
      // Backend without accounts yet (frontend deployed first): media
      // works without a token there.
      me = { auth_enabled: false };
    } else if (!r.ok) {
      throw await apiError(r);
    } else {
      me = (await r.json()) as Me;
    }
    if (gen !== meGeneration) return null; // signed out / switched meanwhile
    meFailures = 0;
    meAt = Date.now();
    meStore.set({ status: "ready", me });
    setMediaAccess(me.media_token ?? null, true);
    if (me.access?.identity_unknown) askAgainIn(WHO_AGAIN_MS);
    return me;
  } catch {
    if (gen !== meGeneration) return null;
    meFailures++;
    meStore.set({ status: "error", me: meStore.get().me });
    askAgainIn(Math.min(60_000, 5_000 * 2 ** Math.min(meFailures - 1, 4)));
    return null;
  }
}

/** Signed out / user changed: forget everything user-specific. */
export function clearMe(): void {
  meGeneration++;
  meFailures = 0;
  if (meRetry) clearTimeout(meRetry);
  meRetry = null;
  meStore.set({ status: "idle", me: null });
  setMediaAccess(null, false);
}

// ── GET /billing/config (public) ──────────────────────────────────────
export type BillingPlan = {
  id: PlanId;
  name: string;
  minutes: number;
  retention_days: number;
  price_formatted: string | null;
  /** Cents a month (lib/selling/format fmtCents). */
  price?: number | null;
  currency?: string | null;
  interval: string | null;
  available: boolean;
};

/** ConfigSelling is there while billing is on; without `sale.open` nothing
 *  can be ordered. */
export type BillingConfig = Partial<ConfigSelling> & {
  enabled: boolean;
  enforce: boolean;
  /** Stripe's sandbox: nobody pays with real money. */
  test_mode: boolean;
  /** Plans are there for the owner and his testers alone: with a test key,
   *  and until the owner has started the sale. Ask useForSale. */
  testers_only: boolean;
  plans: BillingPlan[];
};

const billingStore = createStore<BillingConfig | null>(null);
const billingFailedStore = createStore(false);
/** How long an answer is good for: a sale can begin while a tab is open. */
const BILLING_FRESH_MS = 10 * 60_000;
let billingAt = 0;
let billingLoading = false;
let billingFailures = 0;
let billingTimer: ReturnType<typeof setTimeout> | undefined;
let billingWatched = false;

/** "Try again" (it goes on by itself as well: askBilling). */
export function loadBillingConfig(): Promise<void> {
  billingFailedStore.set(false);
  return askBilling();
}

/** The owner has just started or paused the sale: the answer is old. */
export function reloadBillingConfig(): Promise<void> {
  billingAt = 0;
  return askBilling();
}

/** Asks unless the answer is still good. After a failure again and again,
 *  while somebody looks; and at once when they look again, or the connection
 *  is back. (It stays "failed" meanwhile: nothing flickers.) */
async function askBilling(): Promise<void> {
  if (!AUTH_ENABLED || billingLoading || Date.now() - billingAt < BILLING_FRESH_MS) return;
  billingLoading = true;
  clearTimeout(billingTimer);
  if (!billingWatched && typeof document !== "undefined") {
    billingWatched = true;
    document.addEventListener("visibilitychange", lookBilling);
    window.addEventListener("online", lookBilling);
  }
  const before = billingStore.get();
  try {
    // No token: public endpoint → no CORS preflight.
    let r = await serverFetch("/billing/config", { cache: "no-store" });
    // (Too much was asked for from this address, by whomever: with a token
    // it goes on for whoever is signed in.)
    if (r.status === 429 && getAuthState().signedIn) r = await apiFetch("/billing/config", { cache: "no-store" });
    if (!r.ok && r.status !== 404) throw r; // (404: older backend)
    const c = r.ok ? ((await r.json()) as Partial<BillingConfig>) : {};
    const now: BillingConfig = {
      ...c,
      enabled: Boolean(c.enabled),
      enforce: Boolean(c.enforce),
      test_mode: Boolean(c.test_mode),
      testers_only: Boolean(c.testers_only ?? c.test_mode),
      plans: Array.isArray(c.plans) ? c.plans : [],
    };
    billingAt = Date.now();
    billingFailures = 0;
    billingFailedStore.set(false);
    if (JSON.stringify(now) === JSON.stringify(before)) return;
    billingStore.set(now);
    // What the account says of it is as old as the answer before.
    if (before && getAuthState().signedIn) void refreshMe();
  } catch {
    // Offline: what is known stays, else it stays null (= "not known").
    billingFailedStore.set(!before);
    billingTimer = setTimeout(lookBilling, Math.min(60_000, 5_000 * 2 ** billingFailures++));
  } finally {
    billingLoading = false;
  }
}

const lookBilling = () => {
  if (globalThis.document?.visibilityState !== "hidden") void askBilling();
};

/** null while unknown (and always with auth off — no billing without accounts).
 *  Whether anything is sold to this visitor: useForSale. */
export function useBillingConfig(): BillingConfig | null {
  const c = useSyncExternalStore(billingStore.subscribe, billingStore.get, () => null);
  useEffect(() => void askBilling(), []);
  return AUTH_ENABLED ? c : null;
}

export function useBillingLoadFailed(): boolean {
  return useSyncExternalStore(billingFailedStore.subscribe, billingFailedStore.get, () => false);
}

/** Are plans for sale to this visitor? null while it isn't known. Before the
 *  owner has started the sale, and with a test key (DEPLOY.md 7.9), to the
 *  testers only: the server tells each account in GET /me, and everybody else
 *  sees what is there without billing. */
export function useForSale(): boolean | null {
  const config = useBillingConfig();
  const { me } = useMe();
  const { loaded, failed, signedIn } = useAuthState();
  if (!config) return null;
  if (!config.enabled || !config.testers_only) return config.enabled;
  if (me) return me.billing?.enabled === true;
  return signedIn || !(loaded || failed) ? null : false;
}

export function useBillingEnabled(): boolean {
  return useForSale() === true;
}

/** The selling pages don't exist for this visitor: nothing is for sale to
 *  them. Also when nobody can tell (the server is down) and the build itself
 *  doesn't sell; where it does, a contract must always be easy to end. */
export function useNothingForSale(): boolean {
  const forSale = useForSale();
  const failed = useBillingLoadFailed();
  const { status } = useMe();
  return forSale === false || (!BILLING_COPY && forSale === null && (failed || status === "error"));
}

// ── The customer portal ───────────────────────────────────────────────
/** The portal URL is signed and expires — always fetch a fresh one. */
export async function openPortal(): Promise<void> {
  const r = await apiFetch("/billing/portal");
  if (!r.ok) throw await apiError(r);
  const { url } = (await r.json()) as { url?: string };
  if (!url) throw new Error("portal: no url");
  window.location.assign(url);
}

// ── Upload blocked by billing (402) ───────────────────────────────────
export type Paywall = { code: "subscription_required" } | ({ code: "quota_exceeded" } & TooFewMinutes);

/** Too few minutes for a video: what is left, what it needs (null: its
 *  length isn't known), and when new ones come (null: none do, or not
 *  known). lib/minutes words it. */
export type TooFewMinutes = {
  remainingSeconds: number | null;
  neededSeconds: number | null;
  resetsAt: ApiTime;
};

/** Can this account buy a plan? The backend says whether billing is on
 *  (GET /me); until it has, the build's copy does. In the closed beta
 *  there is nothing to buy: a refusal then says when new minutes come and
 *  leads to no plans. (Accounts off: no minutes are counted at all.) */
export function plansOffered(me: Me | null): boolean {
  return !AUTH_ENABLED || (me?.billing?.enabled ?? BILLING_COPY);
}

/** The server's quota_exceeded in numbers (a 402's detail, a failed job's
 *  params: remaining_seconds, needed_seconds, resets_at). */
export function tooFewMinutes(p: Record<string, unknown>): TooFewMinutes {
  const num = (v: unknown) => (typeof v === "number" && isFinite(v) ? v : null);
  return {
    remainingSeconds: num(p.remaining_seconds),
    neededSeconds: num(p.needed_seconds),
    resetsAt: typeof p.resets_at === "string" || typeof p.resets_at === "number" ? p.resets_at : null,
  };
}

/** A 402 detail → what to tell the user, or null if it isn't one. */
export function paywallFrom(status: number, detail: unknown): Paywall | null {
  if (status !== 402) return null;
  const code = detailCode(detail);
  if (code === "quota_exceeded") {
    return { code, ...tooFewMinutes((detail ?? {}) as Record<string, unknown>) };
  }
  return { code: "subscription_required" };
}

// ── Server-side project list (GET /jobs) ──────────────────────────────
export type ServerJob = {
  id: string;
  status: string;
  message?: string;
  /** Where a running job is (backend/errors.py STAGES), UX5. */
  stage?: string | null;
  progress?: number;
  filename?: string | null;
  preset_id?: string | null;
  preset_label?: string | null;
  created_at?: number | null;
  updated_at?: number | null;
  expires_at?: number | null;
  /** While the storage rule holds (features/jobs/deadlines). */
  edit_until?: number | null;
  keep_until?: number | null;
  has_output?: boolean;
  outputs?: string[] | Record<string, string> | null;
  hook_clips?: LibraryHookClip[] | null;
  social_caption?: string | null;
  social_hashtags?: string[] | null;
  duration?: number | null;
};

/** The caller's jobs, newest first — or null (auth off, backend without
 *  the list, offline): callers then fall back to localStorage. */
export async function fetchServerJobs(): Promise<ServerJob[] | null> {
  if (!AUTH_ENABLED) return null;
  try {
    const r = await apiFetch("/jobs");
    if (!r.ok) return null;
    const j = (await r.json()) as unknown;
    if (Array.isArray(j)) return j as ServerJob[];
    const jobs = (j as { jobs?: unknown } | null)?.jobs;
    return Array.isArray(jobs) ? (jobs as ServerJob[]) : null;
  } catch {
    return null;
  }
}

export function outputKeys(outputs: ServerJob["outputs"]): string[] {
  if (Array.isArray(outputs)) return outputs;
  if (outputs && typeof outputs === "object") return Object.keys(outputs);
  return ["primary"];
}

export function serverJobToLibraryEntry(j: ServerJob): LibraryEntry {
  return {
    jobId: j.id,
    timestamp: toMs(j.updated_at ?? j.created_at) ?? Date.now(),
    presetId: j.preset_id ?? null,
    presetIcon: null,
    presetLabel: j.preset_label ?? null,
    // Old beta jobs have no stored name; rendered as "Untitled".
    filename: j.filename ?? "",
    outputs: outputKeys(j.outputs),
    hookClips: j.hook_clips ?? [],
    socialCaption: j.social_caption ?? "",
    socialHashtags: j.social_hashtags ?? [],
  };
}

// ── Beta data → the first account that signs in on this device ───────
let adoptedFor: string | null = null;

/**
 * The anonymous beta kept projects in un-namespaced localStorage keys.
 * Merge them into the signed-in user's keys (once) — merged, not only
 * when the user has none yet: after accounts were switched off and on
 * again the plain keys hold the projects made in between — and open
 * each job once so the backend assigns the ownerless beta job to this
 * account, otherwise it wouldn't show up in GET /jobs. The plain keys
 * are removed, so the next account on a shared device doesn't get them.
 */
export function adoptLegacyLocalData(userId: string): void {
  if (!AUTH_ENABLED || adoptedFor === userId || typeof window === "undefined") return;
  adoptedFor = userId;
  const ids = new Set<string>();
  try {
    // (JOBS_KEY: the v2 Projects list, UX12; its ids are claimed by the
    // jobs store, POST /me/claim.)
    for (const base of [JOBS_KEY, LIBRARY_KEY, ACTIVE_JOBS_KEY]) {
      const legacy = localStorage.getItem(base);
      if (legacy === null) continue;
      const mine = `${base}:${userId}`;
      const merged = mergeStored(localStorage.getItem(mine), legacy);
      localStorage.setItem(mine, storedValue(merged));
      localStorage.removeItem(base);
      if (base === JOBS_KEY) continue;
      try {
        const parsed = JSON.parse(legacy) as unknown;
        const list = Array.isArray(parsed) ? parsed : [parsed];
        for (const e of list) {
          const id = (e as { jobId?: unknown } | null)?.jobId;
          if (typeof id === "string" && !id.startsWith("upl-")) ids.add(id);
        }
      } catch {
        /* unreadable entry — nothing to claim */
      }
    }
  } catch {
    return; // storage blocked
  }
  void (async () => {
    for (const id of ids) {
      try {
        await apiFetch(`/jobs/${encodeURIComponent(id)}`);
      } catch {
        /* offline: the card's own poll claims it later */
      }
    }
  })();
}

// ── Formatting ────────────────────────────────────────────────────────
/** ApiTime → epoch ms (unix seconds and ISO strings both accepted). */
export function toMs(v: ApiTime): number | null {
  if (v === null || v === undefined || v === "") return null;
  if (typeof v === "number") return v < 1e12 ? v * 1000 : v;
  const n = Number(v);
  if (!Number.isNaN(n)) return n < 1e12 ? n * 1000 : n;
  const d = Date.parse(v);
  return Number.isNaN(d) ? null : d;
}

export function fmtDate(v: ApiTime, lang: string): string {
  const ms = toMs(v);
  if (ms === null) return "";
  try {
    return new Date(ms).toLocaleDateString(lang, { day: "numeric", month: "short", year: "numeric" });
  } catch {
    return new Date(ms).toLocaleDateString();
  }
}

/** Minutes with at most one decimal, in the UI language. */
export function fmtMinutes(min: number, lang: string): string {
  try {
    return new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }).format(min);
  } catch {
    return String(Math.round(min * 10) / 10);
  }
}

export const PLAN_ORDER: PlanId[] = ["starter", "pro", "studio"];

/** Display name of a plan: backend name when known, else capitalized id. */
export function planName(id: string | null | undefined, config?: BillingConfig | null): string {
  if (!id) return "";
  const p = config?.plans.find((x) => x.id === id);
  return p?.name || id.charAt(0).toUpperCase() + id.slice(1);
}
