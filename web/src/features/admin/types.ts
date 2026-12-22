/**
 * What the owner's routes answer (GET /admin/…, backend/admin_api.py: its
 * docstrings are the reference), as far as the dashboard shows it. Times
 * are ISO strings in UTC, amounts US dollars. A block of the overview that
 * couldn't be read is null and named in `unavailable`.
 */

export type Switch = "off" | "shadow" | "on";

/** The windows' sums: `providers` is everything (Groq, Claude, Modal),
 *  `owner` and `tests` are parts of it, `railway_est` is in no sum. */
export type CostWindow = { providers: number; railway_est: number; owner: number; tests: number };

export type Costs = {
  today: CostWindow;
  last_24h: CostWindow;
  last_7d: CostWindow;
  last_30d: CostWindow;
  /** 30 days per stage, the largest first (analyze, render, span, spec_render). */
  by_stage_30d: { stage: string; providers: number }[];
  /** The last 30 local days, oldest first; `date` is YYYY-MM-DD. */
  daily: { date: string; providers: number }[];
  /** The first booking of all; before it nothing was counted. */
  ledger_since: string | null;
};

export type Guard = {
  /** The cost brake per account (CLEO_COST_GUARD). */
  mode: Switch | null;
  /** The emergency brake for everyone: what its sum says, whatever the mode. */
  breaker: {
    state: "open" | "uploads" | "all" | null;
    /** 24 hours without the owner's and the cost tests' spend. */
    usd_24h: number | null;
    /** null: switched off. */
    level_usd: number | null;
  };
  /** At half a limit or more, those at one included. */
  users_over_half: number | null;
  users_at_limit: number | null;
  shadow_refusals_24h: number | null;
};

/** The overview's blocks: each one can be missing (null) on its own. */
export type Blocks = {
  switches: { auth: "clerk" | "test" | "off"; access_gate: Switch | null; cost_guard: Switch | null; billing: string };
  identity: { source: "clerk" | "test" | "none"; owner_configured: boolean; lookup_failures_1h: number };
  costs: Costs;
  guard: Guard;
  access: { gate: Switch | null; shadow_refusals_24h: number; shadow_by_code_24h: { code: string; count: number }[] };
  jobs: { running: number; queued: number; failed_24h: number; ours_24h: number };
  beta: { active: number; pending: number };
  users: { total: number; with_access: number };
};
export type BlockName = keyof Blocks;

export type Warning = { code: string; level: "danger" | "warn"; count?: number; detail?: string };

export type Overview = { [K in BlockName]: Blocks[K] | null } & {
  as_of: string;
  warnings: Warning[];
  revenue: { enabled: boolean; reason?: string };
  unavailable: string[];
};

export type BetaStatus = "active" | "pending" | "expired" | "removed";
export type BetaEmail = {
  email: string;
  status: BetaStatus;
  added_at: string | null;
  /** The first sign-in with it: its months start then. */
  activated_at: string | null;
  removed_at: string | null;
  /** When its months end (null before the first sign-in). */
  until: string | null;
};
export type BetaList = {
  as_of: string;
  /** Newest added first, removed and expired ones included. */
  emails: BetaEmail[];
  counts: Record<BetaStatus, number>;
};

/** An account in the lists; null where a video has none (anonymous). */
export type Owner = { id: string; email: string | null } | null;

export type RunningJob = {
  id: string;
  owner: Owner;
  kind: "analysis" | "render";
  /** In line, not at work yet. */
  waiting: boolean;
  progress: number;
  queue_position: number | null;
  /** Of the work, or of the wait. */
  age_s: number | null;
  video_minutes: number | null;
  output_minutes: number | null;
  test: boolean;
};
export type RunningJobs = {
  as_of: string;
  /** At most `limit` of them; `total` counts all. */
  jobs: RunningJob[];
  total: number;
  counts: { analysis: number; render: number; waiting: number };
};

export type Fault = "ours" | "file" | "account";
export type FailureGroup = {
  code: string;
  kind: "analysis" | "render";
  fault: Fault;
  count: number;
  last_at: string | null;
  last_owner: Owner;
};
export type Failures = {
  as_of: string;
  counts: { "24h": Record<Fault | "total", number>; "7d": Record<Fault | "total", number> };
  /** The last 24 hours per code and kind, the most frequent first. */
  groups_24h: FailureGroup[];
};

export type AccessSource = "owner" | "plan" | "beta";
export type UserRow = {
  id: string;
  email: string | null;
  email_verified: boolean | null;
  created_at: string | null;
  /** Written at most once an hour. */
  last_seen_at: string | null;
  /** What grants access; empty: nothing does. */
  access: { sources: AccessSource[] };
  /** Of the running period; null without anything that grants minutes. */
  minutes: { unlimited: boolean; used_seconds: number | null; limit_seconds: number | null } | null;
  usd: { today: number; last_24h: number; last_7d: number; last_30d: number };
  /** The cost limits (null: none, as the owner) and how much of them is
   *  used, in percent: the spend of every account of one approved address. */
  budget: {
    day_usd: number | null;
    month_usd: number | null;
    day_pct: number | null;
    month_pct: number | null;
    /** Until when the cost brake holds the account back (at a budget or a
     *  ceiling, so under 100 % too); null: it doesn't. */
    limited_until?: string | number | null;
  };
  jobs: { total: number | null; running: number | null; failed_7d: number | null };
};
export type UserFilter = "all" | "plan" | "beta" | "none";
export type Users = {
  as_of: string;
  /** The most expensive 30 days first, at most the asked number of rows. */
  users: UserRow[];
  /** Accounts the filter matches. */
  total: number;
  counts: Record<UserFilter | "owner", number>;
};

/** POST /admin/beta: how many, and what became of each address by its place
 *  in the request. */
export type ApproveResult = "added" | "reactivated" | "already" | "invalid";
