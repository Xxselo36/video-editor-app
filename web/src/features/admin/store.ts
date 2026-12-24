/**
 * What the dashboard shows, each part asked on its own (./resource): one
 * that fails leaves the others alone. The overview's blocks can fail one by
 * one inside a good answer (null, named in `unavailable`): each keeps its
 * last value with the time it is from.
 */
import { getBeta, getFailures, getOverview, getRunning, getUsers, type UsersQuery } from "./api";
import { getCases, isStranger } from "./contracts";
import { ms } from "./format";
import { createResource, type Snapshot } from "./resource";
import type { BetaList, BlockName, Blocks, Case, Cases, Failures, Overview, RunningJobs, Sale, Users } from "./types";

const BLOCKS: readonly BlockName[] = ["switches", "identity", "costs", "guard", "access", "jobs", "beta", "users"];

type Held = { [K in BlockName]?: { value: Blocks[K]; at: number } };
/** The last overview, and each block as last seen. */
export type HeldOverview = { last: Overview; at: number; blocks: Held };

export function holdOverview(next: Overview, before: HeldOverview | null): HeldOverview {
  const at = ms(next.as_of) ?? Date.now();
  const blocks: Held = { ...before?.blocks };
  const hold = <K extends BlockName>(name: K) => {
    const value = next[name];
    if (value) (blocks as Record<K, { value: Blocks[K]; at: number }>)[name] = { value: value as Blocks[K], at };
  };
  BLOCKS.forEach(hold);
  return { last: next, at, blocks };
}

/** What a section shows: its last good data (`at`: when that is from, 0
 *  without any), and whether the newest question about it failed. */
export type Part<T> = { data: T | null; at: number; failed: boolean };

const part = <T>(failed: boolean, data: T | null | undefined, at: number | null | undefined): Part<T> => ({
  data: data ?? null,
  at: at ?? 0,
  failed,
});

export const partOf = <T extends { as_of: string }>(s: Snapshot<T>): Part<T> => part(s.failed, s.data, ms(s.data?.as_of));

/** The overview itself (the warnings). */
export const overviewOf = (s: Snapshot<HeldOverview>): Part<Overview> => part(s.failed, s.data?.last, s.data?.at);

/** One block of it: missing from the newest answer counts as failed. */
export function blockOf<K extends BlockName>(s: Snapshot<HeldOverview>, name: K): Part<Blocks[K]> {
  const held = s.data?.blocks[name] as { value: Blocks[K]; at: number } | undefined;
  return part(s.failed || (s.data !== null && held?.at !== s.data.at), held?.value, held?.at);
}

const newest = <T>(answer: T) => answer;

/** Rows of the users list before "Show all". */
export const USERS_FIRST = 8;

/** A case that is dealt with stays in its place at least this long: what came
 *  of it is there to be read, and the focus is on it. */
const READ_MS = 30_000;

/** `selling`: billing is on, so there are contracts to look after. */
export function createAdminStore(selling = false) {
  const overview = createResource<Overview, HeldOverview, void>({
    fetch: (_, signal) => getOverview(signal),
    settle: holdOverview,
    query: undefined,
  });
  const beta = createResource<BetaList, BetaList, void>({ fetch: (_, signal) => getBeta(signal), settle: newest, query: undefined });
  const running = createResource<RunningJobs, RunningJobs, void>({ fetch: (_, signal) => getRunning(signal), settle: newest, query: undefined });
  const failures = createResource<Failures, Failures, void>({ fetch: (_, signal) => getFailures(signal), settle: newest, query: undefined });
  const users = createResource<Users, Users, UsersQuery>({ fetch: getUsers, settle: newest, query: { filter: "all", limit: USERS_FIRST } });
  const contracts = createResource<Cases, Cases, void>({ fetch: (_, signal) => getCases("open", signal), settle: newest, query: undefined });
  /** The last 90 days: asked when somebody looks (./sections/Contracts). */
  const recent = createResource<Cases, Cases, void>({ fetch: (_, signal) => getCases("recent", signal), settle: newest, query: undefined });
  let readUntil = 0;
  const parts = [overview, beta, running, failures, users, ...(selling ? [contracts] : [])];
  return {
    selling,
    overview,
    beta,
    running,
    failures,
    users,
    contracts,
    recent,
    /** Everything anew: did all of it answer? `byItself`: the minute's
     *  reload, which leaves a case alone that was dealt with just now. */
    refresh: (byItself = false) => {
      const now = byItself && Date.now() < readUntil ? parts.filter((p) => p !== contracts) : parts;
      return Promise.all(now.map((p) => p.load())).then(() => now.every((p) => !p.get().failed));
    },
    /** A case is dealt with. It stays where it is, one less waits; one that
     *  fits nobody is off the list. */
    caseDone: (c: Case) => {
      readUntil = Date.now() + READ_MS;
      const stranger = isStranger(c);
      contracts.patch((d) => ({
        ...d,
        cases: stranger ? d.cases.filter((x) => x.id !== c.id) : d.cases,
        strangers: Math.max(0, d.strangers - (stranger ? 1 : 0)),
        open: Math.max(0, d.open - (stranger ? 0 : 1)),
      }));
      void users.load();
    },
    /** The sale was started, paused or gone on with: how it stands now. */
    saleIs: (sale: Sale) => overview.patch((d) => ({ ...d, last: { ...d.last, sale } })),
    /** The list changed: what counts it, too. */
    betaChanged: () => {
      void beta.load();
      void users.load();
      void overview.load();
    },
    /** An account is gone, with its address on the beta list; or it is
     *  going, then the new list says so. (Not load(): the question about it
     *  still holds the list.) */
    accountGone: (id: string) => {
      users.patch((d) => ({ ...d, users: d.users.filter((u) => u.id !== id) }));
      void users.ask(users.get().query);
      void beta.load();
      void overview.load();
    },
    stop: () => [...parts, recent].forEach((p) => p.stop()),
  };
}
export type AdminStore = ReturnType<typeof createAdminStore>;
