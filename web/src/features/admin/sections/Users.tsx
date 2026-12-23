"use client";
/**
 * Users: every account, the most expensive first, with its access, minutes,
 * and costs against its limit; one without access is approved with a tap,
 * and who somebody is can be looked up (./UserSearch).
 * While billing is on, three dots open what else can be done for an account
 * (./AccountActions), in the row itself.
 * Rows on phones and narrow windows, a table on wide ones: one of them is in
 * the page, not both. Addresses are never cut off (there is nowhere else to
 * read them) and stand in the page as text only.
 */
import { memo, useCallback, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { TriangleAlert } from "lucide-react";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import r from "@/features/settings/settings.module.css";
import { plural } from "@/lib/i18n/plural";
import s from "../admin.module.css";
import { approve as approveEmails, USERS_MAX } from "../api";
import { boughtAs } from "../cases";
import f from "../contracts.module.css";
import type { DashLang } from "../entry";
import { lastSeen, minutes as inMinutes, moment, ms, percent, upcoming, usd, usdRound } from "../format";
import type { AdminKey, Say } from "../messages";
import { Facts, Load, Section, ShowAll, TINT_BUTTON, useDashboard, useSnapshot, useStrings } from "../parts";
import { SkeletonRows } from "../Skeleton";
import { partOf, USERS_FIRST } from "../store";
import type { BetaList, UserFilter, UserRow, Users as List } from "../types";
import { AccountActions, Dots, type Opened } from "./AccountActions";
import { useApprovedText } from "./BetaList";
import { UserSearch } from "./UserSearch";

function mediaQuery(media: string) {
  let list: MediaQueryList | null = null;
  const query = () => (list ??= window.matchMedia(media));
  return {
    subscribe(changed: () => void) {
      query().addEventListener("change", changed);
      return () => query().removeEventListener("change", changed);
    },
    matches: () => query().matches,
  };
}
const WIDE = mediaQuery("(min-width: 1280px)");
/** With the dots in it, a narrower table leaves the addresses no room. */
const WIDE_WITH_DOTS = mediaQuery("(min-width: 1440px)");
function useWide(): boolean {
  const { store } = useDashboard();
  const { subscribe, matches } = store.selling ? WIDE_WITH_DOTS : WIDE;
  return useSyncExternalStore(subscribe, matches, () => false);
}

/** Until when the cost brake holds the account back, or null. */
function heldUntil({ budget }: UserRow, now: number): number | null {
  const until = ms(budget.limited_until);
  return until !== null && until > now ? until : null;
}

/** How near an account is to a cost limit: the nearer of its two. Held back
 *  it is at one, whatever the percentages say (a ceiling isn't in them). */
function limitOf(user: UserRow, now: number): { tone: "warn" | "danger"; pct: number; daily: boolean } | null {
  const [day, month] = [user.budget.day_pct ?? 0, user.budget.month_pct ?? 0];
  const pct = Math.max(day, month);
  const reached = pct >= 100 || heldUntil(user, now) !== null;
  if (pct < 50 && !reached) return null;
  return { tone: reached ? "danger" : "warn", pct, daily: day > month };
}

/** What approving an account needs, and what came of it (a row's props:
 *  plain values, so a reload that changes nothing of a row leaves it be). */
type Approving = {
  /** On the beta list already, not opened since: nothing left to do here. */
  waits: boolean;
  state: "busy" | "failed" | undefined;
  approve: (user: UserRow) => void;
};

type BetaData = BetaList | null;

function useApproving(): (user: UserRow) => Approving {
  const { store, tell } = useDashboard();
  const approvedText = useApprovedText();
  const beta = useSnapshot(store.beta).data;
  // A list: approved just now, so it isn't on this one yet (the next one
  // says how the address stands).
  const [states, setStates] = useState<Record<string, "busy" | "failed" | BetaData>>({});
  const busy = useRef(new Set<string>());
  const pending = useMemo(() => new Set(beta?.emails.filter((e) => e.status === "pending").map((e) => e.email.toLowerCase())), [beta]);
  const approve = useCallback(
    async (user: UserRow) => {
      if (!user.email || busy.current.has(user.id)) return;
      busy.current.add(user.id);
      const set = (state: "busy" | "failed" | BetaData) => setStates((all) => ({ ...all, [user.id]: state }));
      set("busy");
      try {
        const results = await approveEmails([user.email]);
        if (results[0] === "invalid") throw new Error("not taken");
        tell(approvedText(results));
        set(store.beta.get().data);
        store.betaChanged();
        // The button is gone: the focus to the account it was for.
        requestAnimationFrame(() => document.getElementById(`admin-user-${user.id}`)?.focus({ preventScroll: true }));
      } catch {
        set("failed");
      } finally {
        busy.current.delete(user.id);
      }
    },
    [store, tell, approvedText],
  );
  return (user) => {
    const state = states[user.id];
    return {
      waits: (state !== undefined && state === beta) || (user.email !== null && pending.has(user.email.toLowerCase())),
      state: state === "busy" || state === "failed" ? state : undefined,
      approve,
    };
  };
}

function UserName({ user }: { user: UserRow }) {
  const { t } = useStrings();
  const { myId } = useDashboard();
  if (user.id === myId) return t("you");
  if (!user.email) return t("noEmail");
  // Too long for its column it goes on after the "@", not with its last letter.
  const domain = user.email.lastIndexOf("@") + 1;
  return (
    <>
      {user.email.slice(0, domain)}
      <wbr />
      {user.email.slice(domain)}
    </>
  );
}

function Badges({ user, waits }: { user: UserRow; waits: boolean }) {
  const { t } = useStrings();
  const { sources } = user.access;
  if (sources.length)
    return sources.map((source) => (
      <span key={source} className={s.badge} data-kind={source}>
        {t(`users.${source}`)}
      </span>
    ));
  return (
    <span className={s.badge} data-kind={waits ? "approved" : "none"}>
      {t(waits ? "users.approved" : "users.none")}
    </span>
  );
}

/** What an account without access still needs: the owner's tap, or its own
 *  person (to open the app, to confirm the address). */
function noAccessNote(user: UserRow, waits: boolean, t: Say): string | null {
  if (user.access.sources.length) return null;
  if (user.email && user.email_verified === false) return t("users.unverified");
  return waits ? t("users.nextOpen") : null;
}

function ApproveButton({ user, waits, state, approve }: { user: UserRow } & Approving) {
  const { t } = useStrings();
  if (user.access.sources.length || !user.email || waits) return null;
  const busy = state === "busy";
  const id = `admin-approve-${user.id}`;
  return (
    <button
      type="button"
      id={id}
      className={TINT_BUTTON}
      // (Which account: the name in its row, by reference.)
      aria-labelledby={`${id} admin-name-${user.id}`}
      aria-disabled={busy || undefined}
      onClick={() => approve(user)}
      data-testid="admin-approve"
    >
      {busy ? t("wait") : t("users.approve")}
    </button>
  );
}

/** The sign beside an amount near its limit, and what it stands for. */
function LimitMark({ user, now }: { user: UserRow; now: number }) {
  const { t } = useStrings();
  const limit = limitOf(user, now);
  if (!limit) return null;
  return (
    <span className={s.mark} data-tone={limit.tone} data-testid="admin-limit-mark">
      <Icon icon={TriangleAlert} size={15} />
      <span className="sr-only">{t(limit.tone === "danger" ? "users.full" : "users.half")}</span>
    </span>
  );
}

/** What the mark means here: reached, and until when; or the daily limit,
 *  when that is the nearer one. */
function limitNote(user: UserRow, now: number, t: Say, lang: DashLang): ReactNode {
  const until = heldUntil(user, now);
  if (until !== null) return <span className={s.held}>{t("users.heldUntil", { time: upcoming(until, now, t, lang) })}</span>;
  const limit = limitOf(user, now);
  if (limit?.tone === "danger") return <span className={s.held}>{t("users.full")}</span>;
  if (limit?.daily) return t("users.dayLimit", { pct: percent(limit.pct, lang) });
  return null;
}

/** Of its videos only those still stored (they are deleted after a while). */
const videos = (user: UserRow, t: Say, lang: DashLang) =>
  user.jobs.total === null
    ? null
    : t(plural<AdminKey>(lang, user.jobs.total, { one: "users.videos.one", other: "users.videos.other" }), { count: user.jobs.total });

type RowProps = {
  user: UserRow;
  now: number;
  /** What is open at this row. */
  opened: Opened | null;
  /** null: nothing to open here (billing is off, or it is the owner's own). */
  onOpen: ((id: string, opened: Opened | null) => void) | null;
} & Approving;

const Row = memo(function Row({ user, now, opened, onOpen, ...approving }: RowProps) {
  const { t, lang } = useStrings();
  const { minutes: m, budget } = user;
  const access = user.access.sources.length > 0;
  const created = ms(user.created_at);
  const seen = ms(user.last_seen_at);
  const note = limitNote(user, now, t, lang);
  const row = (
    <>
      <span className={r.label}>
        <span id={`admin-name-${user.id}`} className={r.name}>
          <UserName user={user} />
        </span>
        <span className={s.userFacts}>
          <Badges user={user} waits={approving.waits} />
          <Facts
            items={[
              boughtAs(user, t),
              noAccessNote(user, approving.waits, t),
              m && !m.unlimited && m.limit_seconds !== null
                ? t("users.minutes", { used: inMinutes(m.used_seconds ?? 0, lang), limit: inMinutes(m.limit_seconds, lang) })
                : null,
              access ? videos(user, t, lang) : null,
              access
                ? seen !== null && t("users.active", { time: lastSeen(seen, now, t, lang) })
                : created !== null && t("users.since", { date: moment(created, now, t, lang) }),
            ]}
          />
        </span>
        {approving.state === "failed" && (
          <span role="alert" className={s.rowError}>
            {t("actionFailed")}
          </span>
        )}
      </span>
      {access || user.usd.last_30d > 0 ? (
        <span className={s.userSide}>
          <span className={s.amount}>
            <LimitMark user={user} now={now} />
            {usd(user.usd.last_30d, lang)}
          </span>
          <span className={s.amountNote}>
            {budget.month_usd !== null ? t("users.of", { limit: usdRound(budget.month_usd, lang) }) : access ? t("users.noLimit") : t("costs.days30")}
          </span>
          {/* (What the cost warnings ask about; the table has its columns.) */}
          {user.usd.last_24h >= 0.005 && <span className={s.amountNote}>{t("users.last24h", { amount: usd(user.usd.last_24h, lang) })}</span>}
          {note && <span className={s.amountNote}>{note}</span>}
          <ApproveButton user={user} {...approving} />
        </span>
      ) : (
        <ApproveButton user={user} {...approving} />
      )}
    </>
  );
  const li = { id: `admin-user-${user.id}`, tabIndex: -1, "data-testid": "admin-user" };
  if (!onOpen) {
    return (
      <li {...li} className={r.row}>
        {row}
      </li>
    );
  }
  return (
    <li {...li}>
      <div className={cx(r.row, f.userRow)}>
        {row}
        <Dots user={user} open={opened !== null} onToggle={() => onOpen(user.id, opened ? null : "menu")} />
      </div>
      {opened && <AccountActions user={user} open={opened} onOpen={(next) => onOpen(user.id, next)} />}
    </li>
  );
});

const COLUMNS = 9;

const TableRow = memo(function TableRow({ user, now, opened, onOpen, ...approving }: RowProps) {
  const { t, lang } = useStrings();
  const { minutes: m, budget } = user;
  const limited = m && !m.unlimited && m.limit_seconds;
  const used = m?.used_seconds ?? 0;
  const bought = boughtAs(user, t);
  const note = noAccessNote(user, approving.waits, t);
  const nearLimit = limitNote(user, now, t, lang);
  const pct = limited ? Math.min(100, (used / limited) * 100) : 0;
  const approve = <ApproveButton user={user} {...approving} />;
  const row = (
    <tr id={`admin-user-${user.id}`} tabIndex={-1} data-testid="admin-user">
      <th scope="row">
        <span id={`admin-name-${user.id}`}>
          <UserName user={user} />
        </span>
        {bought && <small>{bought}</small>}
        {note && <small>{note}</small>}
        {approving.state === "failed" && (
          <span role="alert" className={s.rowError}>
            {t("actionFailed")}
          </span>
        )}
      </th>
      <td>
        <Badges user={user} waits={approving.waits} />
      </td>
      <td>
        {limited ? (
          <span className={s.minutes}>
            {`${inMinutes(used, lang)} / ${inMinutes(limited, lang)}`}
            <span className={s.meter} data-tone={pct >= 100 ? "danger" : pct >= 90 ? "warn" : undefined} aria-hidden="true">
              <i style={{ width: `${pct}%` }} />
            </span>
          </span>
        ) : m?.unlimited ? (
          t("users.noLimit")
        ) : (
          "–"
        )}
      </td>
      <td data-number="">{usd(user.usd.today, lang)}</td>
      <td data-number="">{usd(user.usd.last_7d, lang)}</td>
      <td data-number="">
        <span className={cx(s.amount, s.inTable)}>
          <LimitMark user={user} now={now} />
          <span>
            {usd(user.usd.last_30d, lang)}
            {budget.month_usd !== null && <span className={s.limit}> / {usdRound(budget.month_usd, lang)}</span>}
          </span>
        </span>
        {nearLimit && <small>{nearLimit}</small>}
      </td>
      <td data-number="">{user.jobs.total ?? "–"}</td>
      <td>{lastSeen(ms(user.last_seen_at), now, t, lang)}</td>
      <td data-number="">
        {onOpen ? (
          <span className={f.dotsCell}>
            {approve}
            <Dots user={user} open={opened !== null} onToggle={() => onOpen(user.id, opened ? null : "menu")} />
          </span>
        ) : (
          approve
        )}
      </td>
    </tr>
  );
  if (!onOpen || !opened) return row;
  return (
    <>
      {row}
      <tr className={f.openRow}>
        <td colSpan={COLUMNS}>
          <AccountActions user={user} open={opened} onOpen={(next) => onOpen(user.id, next)} />
        </td>
      </tr>
    </>
  );
});

function Table({ children }: { children: ReactNode }) {
  const { t } = useStrings();
  const columns: [AdminKey, boolean][] = [
    ["users.col.account", false],
    ["users.col.access", false],
    ["users.col.minutes", false],
    ["costs.today", true],
    ["costs.days7", true],
    ["costs.days30", true],
    ["users.col.videos", true],
    ["users.col.seen", false],
  ];
  return (
    <table className={s.table}>
      <caption className="sr-only">{t("users.title")}</caption>
      <thead>
        <tr>
          {columns.map(([key, number]) => (
            <th key={key} scope="col" data-number={number ? "" : undefined}>
              {t(key)}
            </th>
          ))}
          <th scope="col">
            <span className="sr-only">{t("users.col.action")}</span>
          </th>
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}

function Rows({ list, now, other }: { list: List; now: number; other: boolean }) {
  const { t } = useStrings();
  const { store, myId } = useDashboard();
  const approvingOf = useApproving();
  const wide = useWide();
  const { filter, limit, q = "" } = useSnapshot(store.users).query;
  // At one row at a time; another filter or search closes it.
  const [opened, setOpened] = useState<{ id: string; what: Opened; filter: UserFilter; q: string } | null>(null);
  if (opened && (opened.filter !== filter || opened.q !== q)) setOpened(null);
  const onOpen = useCallback((id: string, what: Opened | null) => setOpened(what && { id, what, filter, q }), [filter, q]);
  const own = (user: UserRow) => user.id === myId || user.access.sources.includes("owner");
  const all = limit > USERS_FIRST;
  if (!list.users.length) {
    return <p className={cx(r.card, s.quiet)}>{t(q && !list.counts.all ? "users.notFound" : filter === "all" ? "users.nobody" : "users.nobodyHere")}</p>;
  }
  const RowOf = wide ? TableRow : Row;
  const rows = list.users.map((user) => (
    <RowOf
      key={user.id}
      user={user}
      now={now}
      opened={opened?.id === user.id ? opened.what : null}
      onOpen={store.selling && !own(user) ? onOpen : null}
      {...approvingOf(user)}
    />
  ));
  return (
    <div className={cx(r.card, s.users)} aria-busy={other || undefined} data-testid="admin-users-list">
      {store.selling && (
        <span id="admin-more-word" hidden>
          {t("users.more")}
        </span>
      )}
      {wide ? (
        <Table>{rows}</Table>
      ) : (
        <ul className={s.list} role="list">
          {rows}
        </ul>
      )}
      {list.total > USERS_FIRST && (
        <ShowAll open={all} count={list.total} onToggle={() => void store.users.ask({ filter, limit: all ? USERS_FIRST : USERS_MAX, q })} />
      )}
      {all && list.total > list.users.length && !other && <p className={s.note}>{t("users.most", { count: list.users.length })}</p>}
    </div>
  );
}

export function Users() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const snapshot = useSnapshot(store.users);
  const part = partOf(snapshot);
  const counts = part.data?.counts;
  const { filter, q } = snapshot.query;
  const wide = useWide();
  // A plan has its filter once somebody has one, also while a search finds
  // nobody who does.
  const [plans, setPlans] = useState(false);
  if (!plans && (counts?.plan ?? 0) > 0) setPlans(true);
  const filters = (["all", "plan", "beta", "none"] as const).filter((f) => f !== "plan" || plans || filter === "plan");
  const choose = (next: UserFilter) => {
    if (next !== filter) void store.users.ask({ filter: next, limit: USERS_FIRST, q });
  };
  const howMany = counts && t(plural<AdminKey>(lang, counts.all, { one: "users.meta.one", other: "users.meta.other" }), { count: counts.all });
  return (
    <Section
      id="users"
      title={t("users.title")}
      // What the amounts below stand for: the table's columns say it themselves.
      meta={howMany && `${howMany}, ${t(wide ? "users.meta.table" : "users.meta.list")}`}
      className={s.wide}
    >
      <div className={s.find}>
        <UserSearch />
        <p role="status" className="sr-only">
          {q && !snapshot.other && howMany}
        </p>
        <div className={s.filters} role="group" aria-label={t("users.filter")}>
          {filters.map((f) => (
            <button key={f} type="button" className={s.filter} aria-pressed={f === filter} onClick={() => choose(f)} data-testid={`admin-filter-${f}`}>
              {t(`users.${f}`)}
              {counts && <span className={s.count}>{counts[f]}</span>}
            </button>
          ))}
        </div>
      </div>
      <Load part={part} retry={store.users.load} skeleton={<SkeletonRows count={4} />}>
        {(list, now) => <Rows list={list} now={now} other={snapshot.other} />}
      </Load>
    </Section>
  );
}
