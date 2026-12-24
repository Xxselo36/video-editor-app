"""Accounts database: users, Stripe subscriptions, minutes usage.

Lives in the same SQLite file as the jobs (backend.jobs._db_path()) but
in its own tables, with its own connection + lock — or, with Postgres
active (backend/db.py), in the same-named Postgres tables (backend/pg.py).
The SQL below is written once for both: `?` placeholders (the Postgres
adapter turns them into %s), INSERT … ON CONFLICT, timestamps passed as
db.ts(...) and read back as Unix floats, booleans as True/False. Writes
run in _tx(fn, lock_key): SQLite BEGIN IMMEDIATE (one writer at a time),
Postgres BEGIN + pg_advisory_xact_lock(hashtext(lock_key)), so a
read-check-write (the quota charge) is atomic across processes too.
Only the API process imports this module (backend/main.py, auth.py,
billing.py, access.py, identity.py inside its functions, and the task
queue worker's length gate there); the desktop app and the Modal image
never load it.

Who may start paid work (entitlement): the owner, a plan (test auth's,
CLEO_COMP_USERS, Stripe) and the closed beta's grants, matched by the
verified address cached on the users row (backend/identity.py). Minutes
are charged in two buckets — the beta grant's month first, then the
plan's period — in one usage row per job (charge, minutes_summary).

Tables (all CREATE TABLE IF NOT EXISTS, so adding them is migration-safe):

    meta(key, value)                     media-token secret etc.
    users(id, email, ...)                id = Clerk user id (JWT `sub`)
    subscriptions(id, user_id, ...)      one row per Stripe subscription
                                         (variant_id holds its price id,
                                         ls_updated_at the time the API
                                         read of it started; the names are
                                         from the Lemon Squeezy days)
    usage(job_id, user_id, seconds_billed, ...)
                                         minutes ledger; outlives job
                                         deletion so deleting a project
                                         doesn't give minutes back
                                         (beta_seconds / grant_id: the
                                         part charged to a beta grant);
                                         what deleted accounts used of a
                                         grant others go on using stands
                                         under stand_in(grant_id)
    billing_events(key, created_at)      webhook idempotency
    beta_emails(email_norm, grant_id, …) the closed beta's allowlist
                                         (see "closed beta" below)
    orders, contracts, declarations, refunds, mails, documents,
    minute_credits                       what was ordered, declared, sent
                                         and granted (backend/contracts.py
                                         reads and writes them; empty while
                                         billing is off)

users also caches the Clerk lookup of the primary address
(email_verified, email_checked_at) and when the account was last seen.
Columns added after a table's first release are in _ADDED_COLUMNS: a
SQLite file from before them gets them when it is opened
(_migrate_sqlite); Postgres gets them from its migrations
(backend/pg.py, v6).

All timestamps are Unix seconds (REAL; timestamptz in Postgres,
converted at the adapter boundary).
"""
from __future__ import annotations

import calendar
import contextvars
import json
import math
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from backend import db, gone_accounts, identity, jobs
from backend.db import ts
from backend.identity import as_typed, normalize_email

# Minutes of video per billing period (one calendar month). Override per
# plan with e.g. CLEO_PLAN_MINUTES_PRO=400. Retention per plan stays in
# backend.jobs.PLAN_RETENTION_DAYS.
PLAN_ORDER = ("starter", "pro", "studio")
PLAN_MINUTES: dict[str, float] = {
    plan: float(os.environ.get(f"CLEO_PLAN_MINUTES_{plan.upper()}", minutes))
    for plan, minutes in (("starter", 90), ("pro", 240), ("studio", 630))
}
# What the server asks for a month when it makes the prices at Stripe
# (backend/stripe_setup.py), VAT included. Everything else reads the price
# from Stripe, so page and charge can't differ. Another number here is a new
# price: who has a plan keeps paying the old one.
PLAN_CENTS = {"starter": 1199, "pro": 2999, "studio": 6999}

# Statuses that keep access (billing._sub_row maps Stripe's onto these
# words, which the web app reads). `cancelled` does too, until ends_at;
# paused / unpaid / expired don't.
_GRANTING = {"active", "on_trial", "past_due"}
# No access, but billing can start again (a paused subscription resumes,
# an unpaid one recovers once the card is fixed, Stripe's `incomplete` —
# first payment still pending — is stored as unpaid): a second checkout
# now would end in two paid subscriptions.
_REACTIVATABLE = {"paused", "unpaid"}

# The analysis may find the video longer than the upload probe said
# (container durations can be wrong or crafted); beyond this many
# seconds the difference is charged afterwards.
TRUE_UP_TOLERANCE_S = 5.0

# The least an upload is charged, in seconds (CLEO_MIN_CHARGE_SECONDS):
# a minute (the owner's rule of Dec 2026: what a video costs us to start,
# its analysis, its exports and the AI calls, doesn't shrink with its
# length). 0: just its length.
MIN_CHARGE_S = 60


def min_charge_seconds() -> int:
    """CLEO_MIN_CHARGE_SECONDS (read per call; whole seconds; not a number
    or below 0 → MIN_CHARGE_S)."""
    raw = os.environ.get("CLEO_MIN_CHARGE_SECONDS", "").strip()
    try:
        return math.ceil(float(raw)) if float(raw) >= 0 else MIN_CHARGE_S
    except (ValueError, OverflowError):
        return MIN_CHARGE_S


def charged_seconds(seconds: float) -> int:
    """What an upload of this length costs, in seconds of minutes: whole
    ones, rounded up, at least min_charge_seconds(). The one place that
    says so: the check before the upload (access.upload_soft_check), the
    charge, its correction by the real length (true_up) and with them
    every refusal's needed_seconds ask it; GET /config tells the web app
    the minimum."""
    return max(math.ceil(max(0.0, seconds)), min_charge_seconds())

_lock = threading.RLock()
# sqlite3.Connection, or backend.pg.AccountsDB while Postgres is active.
_conn: Any = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT,
    created_at REAL,
    updated_at REAL,
    email_verified INTEGER,
    email_checked_at REAL,
    last_seen_at REAL
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    variant_id TEXT,
    plan TEXT,
    status TEXT,
    test_mode INTEGER DEFAULT 0,
    customer_id TEXT,
    renews_at REAL,
    ends_at REAL,
    period_start REAL,
    portal_url TEXT,
    update_payment_url TEXT,
    raw_json TEXT,
    updated_at REAL,
    created_at REAL,
    ls_updated_at REAL
);
CREATE INDEX IF NOT EXISTS subscriptions_user ON subscriptions(user_id);
CREATE TABLE IF NOT EXISTS usage (
    job_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    seconds_billed REAL NOT NULL DEFAULT 0,
    seconds_actual REAL,
    created_at REAL NOT NULL,
    period_start REAL,
    refunded INTEGER DEFAULT 0,
    note TEXT,
    beta_seconds REAL,
    grant_id TEXT
);
CREATE INDEX IF NOT EXISTS usage_user ON usage(user_id, created_at);
CREATE TABLE IF NOT EXISTS billing_events (
    key TEXT PRIMARY KEY,
    created_at REAL
);
CREATE TABLE IF NOT EXISTS beta_emails (
    email_norm TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    grant_id TEXT NOT NULL UNIQUE,
    added_at REAL NOT NULL,
    activated_at REAL,
    removed_at REAL,
    note TEXT,
    added_by TEXT,
    user_id TEXT,
    first_seen_at REAL,
    last_seen_at REAL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    test_mode INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL,
    state TEXT NOT NULL,
    plan TEXT NOT NULL,
    from_plan TEXT,
    price_id TEXT,
    amount INTEGER NOT NULL,
    currency TEXT NOT NULL,
    due INTEGER NOT NULL,
    credit INTEGER,
    credit_days INTEGER,
    month_days INTEGER,
    carry_minutes INTEGER,
    proration_at REAL,
    email TEXT,
    email_norm TEXT,
    token TEXT,
    texts TEXT NOT NULL,
    texts_version TEXT NOT NULL,
    ticks TEXT NOT NULL,
    ordered_at REAL NOT NULL,
    pay_until REAL,
    checkout_session TEXT,
    pay_url TEXT,
    session_over INTEGER,
    subscription_id TEXT,
    customer_id TEXT,
    invoice_id TEXT,
    paid_at REAL,
    paid_amount INTEGER,
    paid_currency TEXT,
    effective_at REAL,
    notice_at REAL,
    notice_how TEXT,
    pdf_sha256 TEXT,
    active_at REAL,
    ended_at REAL,
    end_reason TEXT,
    tries INTEGER NOT NULL DEFAULT 0,
    next_at REAL,
    updated_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS orders_one_pending
    ON orders(user_id, test_mode) WHERE state IN ('open', 'paid');
CREATE UNIQUE INDEX IF NOT EXISTS orders_one_booked
    ON orders(user_id, test_mode) WHERE state = 'booked';
CREATE UNIQUE INDEX IF NOT EXISTS orders_token ON orders(user_id, token);
CREATE INDEX IF NOT EXISTS orders_user ON orders(user_id, ordered_at);
CREATE INDEX IF NOT EXISTS orders_subscription ON orders(subscription_id);
CREATE INDEX IF NOT EXISTS orders_email ON orders(email_norm);
CREATE INDEX IF NOT EXISTS orders_due ON orders(next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS contracts (
    subscription_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    test_mode INTEGER NOT NULL DEFAULT 0,
    customer_id TEXT,
    plan TEXT,
    price_id TEXT,
    amount INTEGER,
    currency TEXT,
    period_start REAL,
    period_end REAL,
    buyer_name TEXT,
    buyer_email TEXT,
    email_norm TEXT,
    active_at REAL,
    ends_at REAL,
    ends_confirmed_at REAL,
    ended_at REAL,
    end_reason TEXT,
    files_until REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS contracts_user ON contracts(user_id);
CREATE INDEX IF NOT EXISTS contracts_email ON contracts(email_norm);
CREATE TABLE IF NOT EXISTS declarations (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    via TEXT NOT NULL,
    state TEXT NOT NULL,
    effect TEXT,
    needs TEXT,
    received_at REAL NOT NULL,
    user_id TEXT,
    order_id TEXT,
    subscription_id TEXT,
    test_mode INTEGER NOT NULL DEFAULT 0,
    name TEXT,
    email TEXT,
    lang TEXT,
    cancel_type TEXT,
    reason TEXT,
    wish_day TEXT,
    label TEXT,
    numbers TEXT,
    ends_at REAL,
    refund_id TEXT,
    dedupe_key TEXT NOT NULL UNIQUE,
    tries INTEGER NOT NULL DEFAULT 0,
    next_at REAL,
    last_error TEXT,
    applied_at REAL,
    noticed_at REAL,
    handled_at REAL,
    handled_by TEXT,
    note TEXT,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS declarations_user
    ON declarations(user_id, received_at);
CREATE INDEX IF NOT EXISTS declarations_open ON declarations(received_at)
    WHERE needs IS NOT NULL AND handled_at IS NULL;
CREATE INDEX IF NOT EXISTS declarations_due ON declarations(next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS refunds (
    id TEXT PRIMARY KEY,
    order_id TEXT,
    declaration_id TEXT,
    user_id TEXT,
    test_mode INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    invoice_id TEXT,
    payment_intent TEXT,
    amount INTEGER NOT NULL,
    currency TEXT NOT NULL,
    state TEXT NOT NULL,
    sent_amount INTEGER,
    stripe_refund TEXT,
    failure TEXT,
    tries INTEGER NOT NULL DEFAULT 0,
    next_at REAL,
    locked_until REAL,
    created_at REAL NOT NULL,
    settled_at REAL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS refunds_order ON refunds(order_id);
CREATE INDEX IF NOT EXISTS refunds_stripe ON refunds(stripe_refund);
CREATE INDEX IF NOT EXISTS refunds_due ON refunds(next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS mails (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    dedupe_key TEXT NOT NULL UNIQUE,
    order_id TEXT,
    declaration_id TEXT,
    user_id TEXT,
    to_addr TEXT NOT NULL,
    subject TEXT NOT NULL,
    body_text TEXT NOT NULL,
    body_html TEXT,
    attachments TEXT,
    state TEXT NOT NULL,
    tries INTEGER NOT NULL DEFAULT 0,
    next_at REAL,
    locked_until REAL,
    last_error TEXT,
    provider_id TEXT,
    created_at REAL NOT NULL,
    accepted_at REAL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS mails_order ON mails(order_id, kind);
CREATE INDEX IF NOT EXISTS mails_declaration ON mails(declaration_id);
CREATE INDEX IF NOT EXISTS mails_due ON mails(next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS documents (
    sha256 TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    content_b64 TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS minute_credits (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    seconds REAL NOT NULL,
    period TEXT NOT NULL,
    reason TEXT,
    created_by TEXT,
    created_at REAL NOT NULL,
    applied_at REAL
);
CREATE INDEX IF NOT EXISTS minute_credits_user
    ON minute_credits(user_id, applied_at);
"""

# Columns added to tables after their first release (phase 2; Postgres:
# migration v6 in backend/pg.py). _SCHEMA has them for a new file; a
# file from before gets them from _migrate_sqlite — SQLite has no schema
# version, so _db() compares the columns on every first open.
_ADDED_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "users": (("email_verified", "INTEGER"), ("email_checked_at", "REAL"),
              ("last_seen_at", "REAL")),
    "usage": (("beta_seconds", "REAL"), ("grant_id", "TEXT")),
}
# Indexes on added columns: made after the ALTERs (inside _SCHEMA they
# would fail on a file from before the columns).
_AFTER_COLUMNS = (
    "CREATE INDEX IF NOT EXISTS usage_grant ON usage(grant_id, created_at)",
)


class QuotaExceeded(Exception):
    """Too few minutes left: remaining_seconds (all buckets together),
    needed_seconds, and resets_at — when new minutes come (Unix seconds:
    the next grant month or plan period, whichever is first), None when
    none will (the grant's last month, no plan)."""

    def __init__(self, remaining_seconds: float, needed_seconds: float,
                 resets_at: float | None = None):
        super().__init__("quota_exceeded")
        self.remaining_seconds = remaining_seconds
        self.needed_seconds = needed_seconds
        self.resets_at = resets_at


class SubscriptionRequired(Exception):
    """Nothing lets the user start paid work (no owner, no plan, no
    active beta grant). backend/access.py words it: 403 no_access, or the
    paywall's 402 subscription_required with billing on."""


@dataclass(frozen=True)
class BetaGrant:
    """An active beta grant (closed beta, decision D1 as changed by the
    owner): CLEO_BETA_MINUTES minutes in every grant month, for
    CLEO_BETA_MONTHS months from its activation — the first sign-in with
    the approved, verified address. Grant month k runs from
    add_months(activated_at, k) to add_months(activated_at, k + 1); the
    grant ends at `until` = add_months(activated_at, months).

    id: the row's grant_id (usage rows point at it, never at the
    address); keyed by the address, so every account of its mailbox
    reaches the same grant and its used minutes, also those of one that
    was deleted (delete_user)."""
    id: str
    email_norm: str
    activated_at: float
    until: float
    minutes: float

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> BetaGrant | None:
        """The grant of a beta_emails row that was activated (whatever
        its state now); None before its first sign-in."""
        if row.get("activated_at") is None:
            return None
        activated = float(row["activated_at"])
        return cls(id=row["grant_id"], email_norm=row["email_norm"],
                   activated_at=activated,
                   until=add_months(activated, beta_months()),
                   minutes=beta_minutes())

    def month(self, now: float | None = None) -> tuple[float, float]:
        """(start, end) of the grant month `now` is in (the first one
        before the activation, the last one from `until` on)."""
        now = time.time() if now is None else now
        last = max(0, _whole_months(self.activated_at, self.until) - 1)
        k = min(_whole_months(self.activated_at, now), last)
        start = (self.activated_at if k == 0
                 else add_months(self.activated_at, k))
        return start, min(add_months(self.activated_at, k + 1), self.until)

    def renews_at(self, now: float | None = None) -> float | None:
        """When the next grant month starts (new minutes); None in the
        last one (the grant ends instead)."""
        end = self.month(now)[1]
        return end if end < self.until else None


@dataclass
class Entitlement:
    """What lets a user start paid work (accounts.entitlement). The field
    order is kept: Entitlement("pro", "subscription", {...}).

    plan:         the paid / comp / test plan; None for the owner and for
                  a beta grant alone
    source:       "owner" | "test" | "comp" | "subscription" | "beta" (no
                  plan, the grant alone)
    subscription: the Stripe subscription row behind a "subscription"
    beta:         the active beta grant, also on top of a plan
    unlimited:    the owner: minutes recorded, never refused (D8)"""
    plan: str | None
    source: str
    subscription: dict[str, Any] | None = None
    beta: BetaGrant | None = None
    unlimited: bool = False


# ── connection ───────────────────────────────────────────────────────


def db_path() -> str:
    return jobs._db_path()


def db_is_persistent() -> bool:
    """False when the DB silently fell back to /tmp (wiped on every
    redeploy) — billing refuses to run on that. Postgres always is."""
    if db.active() == "postgres":
        return True
    if os.environ.get("CLEO_JOB_DB"):
        return True
    return db_path() != "/tmp/cleo_jobs.db"


def _db() -> Any:
    """Open (once) the accounts connection: SQLite in autocommit mode
    (every write below runs in an explicit BEGIN IMMEDIATE ... COMMIT),
    or the Postgres adapter (backend.pg.AccountsDB: same execute() with
    ? placeholders, rows as dicts) while Postgres is active."""
    global _conn
    if _conn is not None:
        return _conn
    backend = db.active()
    with _lock:
        if _conn is None:
            if backend == "postgres":
                from backend import pg
                _conn = pg.accounts_db()
                return _conn
            path = db_path()
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path, check_same_thread=False,
                                   timeout=30, isolation_level=None)
            conn.row_factory = sqlite3.Row
            jobs.tune_connection(conn)  # WAL + busy_timeout
            try:
                conn.executescript(_SCHEMA)
                added = _migrate_sqlite(conn)
            except BaseException:
                conn.close()
                raise
            if added:
                print(f"[accounts] SQLite schema: added {', '.join(added)}",
                      flush=True)
            _conn = conn
        return _conn


def _migrate_sqlite(conn: Any) -> list[str]:
    """Add the _ADDED_COLUMNS a SQLite file lacks, then the indexes on
    them (_AFTER_COLUMNS). The connection is in autocommit mode: each
    ALTER commits on its own. A column another process added since we
    looked ("duplicate column name") is no error; anything else is
    raised. Returns "table.column" for each column added — nothing on
    every open after the first."""
    added: list[str] = []
    for table, columns in _ADDED_COLUMNS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, decl in columns:
            if name in have:
                continue
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError as e:
                if "duplicate column name" not in str(e).lower():
                    raise
                continue
            added.append(f"{table}.{name}")
    for ddl in _AFTER_COLUMNS:
        conn.execute(ddl)
    return added


def _is_sqlite(conn: Any) -> bool:
    return isinstance(conn, sqlite3.Connection)


def _local_lock(conn: Any):
    """The module lock on SQLite (one connection shared by all threads);
    nothing on Postgres, where every call gets its own pooled connection
    and _tx's advisory lock does the serializing, across processes."""
    return _lock if _is_sqlite(conn) else nullcontext()


def _tx(fn: Callable[[Any], Any], lock_key: str | None = None) -> Any:
    """Run fn(conn) in one write transaction. SQLite: BEGIN IMMEDIATE
    under the module lock (the database-wide write lock; lock_key is
    implied). Postgres: BEGIN, plus pg_advisory_xact_lock on
    hashtext(lock_key) when given — callers with the same key run one
    after the other, in any process."""
    conn = _db()
    if not _is_sqlite(conn):
        with conn.transaction(lock_key) as tx:
            return fn(tx)
    with _lock:
        conn.execute("BEGIN IMMEDIATE")
        try:
            out = fn(conn)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        return out


def _xact_lock(conn: Any, key: str) -> None:
    """Inside a _tx transaction: also serialize on `key` (Postgres advisory
    lock until commit). SQLite's BEGIN IMMEDIATE holds the write lock
    already."""
    lock = getattr(conn, "lock", None)
    if lock is not None:
        lock(key)


def _read(sql: str, args: tuple = ()) -> list[Any]:
    conn = _db()
    if not _is_sqlite(conn):
        return conn.read(sql, args)
    with _lock:
        return conn.execute(sql, args).fetchall()


# ── one read per table for a whole request ───────────────────────────
# The admin dashboard (backend/admin_api.py, reloaded every minute) and
# guard.snapshot look at every account: entitlement, identity, grant,
# minutes. Asked one account at a time that is a few queries each — a
# few thousand round trips per page with a thousand accounts. Inside
# preloaded() the per-account reads below are answered from one read of
# each table instead; outside nothing changes.


@dataclass
class _Preload:
    users: dict[str, dict[str, Any]]           # id → users row
    subs: dict[str, list[dict[str, Any]]]      # user_id → subscriptions_for
    beta: dict[str, dict[str, Any]]            # email_norm → beta_emails row
    members: dict[str, list[str]]              # grant_id → grant_accounts
    contracts: dict[str, dict[str, Any]]       # subscription id → its contract
    last: dict[str, dict[str, Any]]            # user_id → last_contract
    credits: list[dict[str, Any]]              # minutes given back, started
    usage: list[dict[str, Any]]                # not refunded, since usage_since
    usage_since: float
    pg: bool                                   # Postgres: times in microseconds


_PRELOAD: contextvars.ContextVar[_Preload | None] = contextvars.ContextVar(
    "accounts_preload", default=None)

# How far back preloaded() reads the usage ledger: a grant month or plan
# period starts at most a month back (an older start — a past-due
# subscription's — is asked of the database).
USAGE_PRELOAD_DAYS = 70.0

_SUBS_ORDER = ("ORDER BY COALESCE(created_at, ls_updated_at, updated_at) "
               "DESC, id DESC")
_CONTRACTS = ("SELECT subscription_id, plan, period_start, period_end, "
              "ends_at FROM contracts")
# Every contract with the plans of its orders that took effect: the first
# row of an account is its newest contract and the plan that had last.
_LAST_CONTRACT = (
    "SELECT c.user_id, c.ended_at, c.end_reason, c.ends_at, c.created_at, "
    "c.period_start, c.period_end, o.plan FROM contracts c "
    "LEFT JOIN orders o ON o.subscription_id = c.subscription_id AND "
    "o.state = 'done' WHERE c.test_mode = ?{} ORDER BY c.created_at DESC, "
    "c.subscription_id DESC, o.ordered_at DESC, o.id DESC")


@contextmanager
def preloaded(now: float | None = None) -> Iterator[None]:
    """Within the block, get_user, subscriptions_for, beta_get,
    grant_accounts and the minutes used (used_seconds,
    beta_used_seconds, all_used_seconds — for periods that start in the
    last USAGE_PRELOAD_DAYS days) are answered from one read of each
    table made here, not a query each. For reads of many accounts in
    one request — never around a write: what is written inside the
    block is not seen. Per context (thread, task): nothing is shared
    between requests (verified_users is never answered from it: what it
    says is kept for the whole process). Nested: the outer read serves.
    A read that fails leaves the block to the per-account reads (one
    line: the exception's class)."""
    if _PRELOAD.get() is not None:
        yield
        return
    try:
        data = _read_all(time.time() if now is None else float(now))
    except Exception as e:
        print(f"[accounts] the bulk read failed ({type(e).__name__}): "
              "account by account", flush=True)
        data = None
    if data is None:
        yield
        return
    token = _PRELOAD.set(data)
    try:
        yield
    finally:
        _PRELOAD.reset(token)


def _read_all(now: float) -> _Preload:
    """preloaded()'s reads: each table once."""
    since = now - USAGE_PRELOAD_DAYS * 86400.0
    users = {r["id"]: _user_row(r) for r in _read("SELECT * FROM users")}
    subs: dict[str, list[dict[str, Any]]] = {}
    for r in _read(f"SELECT * FROM subscriptions {_SUBS_ORDER}"):
        subs.setdefault(r["user_id"], []).append(dict(r))
    beta = {r["email_norm"]: dict(r)
            for r in _read("SELECT * FROM beta_emails")}
    members: dict[str, set[str]] = {}
    for r in _read("SELECT DISTINCT grant_id, user_id FROM usage "
                   "WHERE grant_id IS NOT NULL"):
        if r["user_id"]:
            members.setdefault(r["grant_id"], set()).add(r["user_id"])
    contracts = {r["subscription_id"]: dict(r) for r in _read(_CONTRACTS)}
    last: dict[str, dict[str, Any]] = {}
    for r in _read(_LAST_CONTRACT.format(""), (test_mode(),)):
        last.setdefault(r["user_id"], dict(r))
    credits = [dict(r) for r in _read(
        "SELECT user_id, seconds, applied_at FROM minute_credits "
        "WHERE applied_at IS NOT NULL")]
    usage = [dict(r) for r in _read(
        "SELECT user_id, grant_id, created_at, seconds_billed, beta_seconds "
        "FROM usage WHERE refunded = ? AND created_at >= ?",
        (False, ts(since)))]
    return _Preload(users=users, subs=subs, beta=beta,
                    members={g: sorted(u) for g, u in members.items()},
                    contracts=contracts, last=last, credits=credits,
                    usage=usage, usage_since=since,
                    pg=not _is_sqlite(_db()))


def _usage_preload(since: float) -> _Preload | None:
    """The preloaded usage when it reaches back to `since`, else None."""
    pre = _PRELOAD.get()
    return pre if pre is not None and since >= pre.usage_since else None


def _at_or_after(pre: _Preload, at: Any, since: float) -> bool:
    """`created_at >= since` as the database compares it: SQLite the
    floats, Postgres whole microseconds (a timestamptz parameter)."""
    if pre.pg:
        return (datetime.fromtimestamp(float(at), tz=timezone.utc)
                >= datetime.fromtimestamp(float(since), tz=timezone.utc))
    return float(at) >= float(since)


# ── meta ─────────────────────────────────────────────────────────────


def meta_get_or_create(key: str, factory: Callable[[], str]) -> str:
    """Value stored under `key`, created with factory() on first use.
    Reads first: only the very first call needs the write lock (media
    tokens are checked on every media request)."""
    value = meta_get(key)
    if value is not None:
        return value

    def _do(conn):
        row = conn.execute("SELECT value FROM meta WHERE key = ?",
                           (key,)).fetchone()
        if row is not None:
            return row["value"]
        value = factory()
        conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                     (key, value))
        return value
    return _tx(_do, lock_key=f"meta:{key}")


def meta_get(key: str) -> str | None:
    rows = _read("SELECT value FROM meta WHERE key = ?", (key,))
    return rows[0]["value"] if rows else None


def meta_set(key: str, value: str) -> None:
    _tx(lambda conn: conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value)))


def sqlite_identity(path: str) -> str:
    """The SQLite file's identity: its real path and inode. A copy (a
    clone, a backup put in place of the file) is a new file."""
    real = os.path.realpath(path)
    try:
        ino = os.stat(real).st_ino
    except OSError:
        ino = 0
    return f"sqlite:{real}:{ino}"


def db_identity() -> str:
    """What this database physically is — unlike anything stored IN it
    (meta), which a clone, dump or restore copies along. SQLite: the
    file (sqlite_identity). Postgres: the cluster's system_identifier
    (new for every initdb — a restore elsewhere, a fresh staging server)
    plus the database's name and OID (new for every CREATE DATABASE — a
    restore into an empty database of the same cluster). Without the
    rights to read pg_control_system() the system_identifier is "?"."""
    conn = _db()
    if _is_sqlite(conn):
        return sqlite_identity(db_path())
    try:
        sysid = str(conn.read("SELECT system_identifier::text AS v "
                              "FROM pg_control_system()")[0]["v"])
    except Exception:
        sysid = "?"
    row = conn.read("SELECT current_database() AS d, (SELECT oid::text FROM "
                    "pg_database WHERE datname = current_database()) AS o")[0]
    return f"pg:{sysid}:{row['d']}:{row['o']}"


# The DB-held keys' meta names. Second generation: the first rows
# ("media_secret", "checkout_secret") are no longer read, so the next
# start generates fresh keys (rotated after Railway's 2026-10-21
# environment-variable incident, which exposed the database's
# credentials). Rotate again by bumping the suffix.
MEDIA_SECRET_KEY = "media_secret_2"
CHECKOUT_SECRET_KEY = "checkout_secret_2"


def media_secret() -> str:
    """Key for media-URL tokens (backend/auth.py). CLEO_MEDIA_SECRET wins;
    otherwise one is generated once and kept in the DB, so tokens stay
    valid across restarts."""
    env = os.environ.get("CLEO_MEDIA_SECRET", "").strip()
    if env:
        return env
    return meta_get_or_create(MEDIA_SECRET_KEY, lambda: secrets.token_hex(32))


def checkout_secret() -> str:
    """Key that signs the user id in our checkout sessions' metadata
    (backend/billing.py). Generated once, kept in the DB."""
    return meta_get_or_create(CHECKOUT_SECRET_KEY,
                              lambda: secrets.token_hex(32))


def note_checkout(user_id: str, now: float | None = None) -> None:
    """Remember when the user last opened one of our checkouts. Billing
    no longer writes or reads it (Stripe subscriptions carry our signed
    metadata, so reconcile needs no e-mail match any more); kept for the
    rows already stored and the store tests."""
    meta_set(f"checkout_at:{user_id}", repr(time.time() if now is None
                                             else float(now)))


def last_checkout_at(user_id: str) -> float | None:
    value = meta_get(f"checkout_at:{user_id}")
    try:
        return float(value) if value else None
    except ValueError:
        return None


# ── users ────────────────────────────────────────────────────────────


# Bumped whenever this process changes a cached identity (set_identity,
# ensure_user with another address): backend/access.py rebuilds what it
# derived from the verified addresses (key_accounts) on its next read.
_identity_stamp = 0


def identity_stamp() -> int:
    """How often this process changed a cached identity so far."""
    return _identity_stamp


def _identity_changed() -> None:
    global _identity_stamp
    with _lock:
        _identity_stamp += 1


class AccountGone(Exception):
    """The account's deletion has begun (backend/gone_accounts.py): its row
    isn't made anew. To a request 401 account_deleted (backend/main.py)."""


def _new_user_tx(conn: Any, user_id: str, now: float, **fields: Any) -> None:
    """The one place an account's row is made. AccountGone when it is being
    deleted or was: a token may outlive the sign-in, and events of Stripe's
    come late. (Its callers hold the account's lock, as gone_accounts.begin
    does.)"""
    if gone_accounts.in_tx(conn, user_id) is not None:
        raise AccountGone
    row = {"id": user_id, **fields, "created_at": ts(now),
           "updated_at": ts(now)}
    conn.execute(f"INSERT INTO users ({', '.join(row)}) VALUES "
                 f"({', '.join('?' for _ in row)})", tuple(row.values()))


def ensure_user(user_id: str, email: str | None = None) -> dict[str, Any]:
    """Create the user row on first sight; fill in / update the email.
    A changed address drops the cached verification (email_verified,
    email_checked_at): it belonged to the old address — the next
    identity.resolve asks Clerk again."""
    now = time.time()
    changed = []

    def _do(conn):
        row = conn.execute("SELECT * FROM users WHERE id = ?",
                           (user_id,)).fetchone()
        if row is None:
            _new_user_tx(conn, user_id, now, email=email)
        elif email and row["email"] != email:
            conn.execute("UPDATE users SET email = ?, email_verified = NULL, "
                         "email_checked_at = NULL, updated_at = ? "
                         "WHERE id = ?", (email, ts(now), user_id))
            changed.append(True)
        return dict(conn.execute("SELECT * FROM users WHERE id = ?",
                                 (user_id,)).fetchone())
    out = _tx(_do, lock_key=f"user:{user_id}")
    if changed:
        _identity_changed()
    return out


def delete_user(user_id: str, now: float | None = None) -> None:
    """An account's own rows go: its minutes, credits, the link from its
    beta address and the account itself (the caller, backend/
    account_deletion.py, says what goes before and what stays). What its
    videos cost stays booked for EVENTS_KEEP_DAYS, on nobody.

    Minutes and costs are an approval's, though, not an account's: a beta
    entry that stays, because another account uses it, too, goes on counting
    them under a stand-in for this one: the minutes of its grant month, as
    one sum, and the costs. drop_left ends that."""
    now = time.time() if now is None else float(now)
    key = identity.cached(user_id).email_norm
    grants = _grants_of(user_id, key, now)
    # First: whoever has to go on from here finds the same grants again.
    jobs.store.spend_move(user_id,
                          stand_in(grants[0].id) if grants else None)

    def _do(conn: Any) -> None:
        _xact_lock(conn, "beta")            # none of the entries goes now
        for grant in _grants_of(user_id, key, now, conn):
            used = conn.execute(
                "SELECT SUM(beta_seconds) AS seconds, MAX(created_at) AS at "
                "FROM usage WHERE user_id = ? AND grant_id = ? AND "
                "refunded = ? AND created_at >= ?",
                (user_id, grant.id, False, ts(grant.month(now)[0]))
            ).fetchone()
            if used["seconds"]:
                conn.execute(
                    "INSERT INTO usage (job_id, user_id, seconds_billed, "
                    "beta_seconds, created_at, grant_id) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (secrets.token_hex(16), stand_in(grant.id),
                     used["seconds"], used["seconds"], ts(used["at"]),
                     grant.id))
        conn.execute("DELETE FROM usage WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM minute_credits WHERE user_id = ?",
                     (user_id,))
        conn.execute("UPDATE beta_emails SET user_id = NULL WHERE "
                     "user_id = ?", (user_id,))
        conn.execute("DELETE FROM meta WHERE key = ?",
                     (f"checkout_at:{user_id}",))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    _tx(_do, lock_key=f"user:{user_id}")
    _identity_changed()


def _grants_of(user_id: str, email_norm: str | None, now: float,
               conn: Any = None) -> list[BetaGrant]:
    """The active grants that count what this account used (access.
    budget_scope): those it has drawn minutes on, the one it used last
    first, and the one of its address. `conn`: read in this transaction."""
    sql = ("SELECT b.* FROM beta_emails b LEFT JOIN (SELECT grant_id, "
           "MAX(created_at) AS at FROM usage WHERE user_id = ? GROUP BY "
           "grant_id) u ON u.grant_id = b.grant_id WHERE u.at IS NOT NULL "
           "OR b.email_norm = ? ORDER BY (u.at IS NULL), u.at DESC")
    args = (user_id, email_norm or "")
    rows = (_read(sql, args) if conn is None
            else conn.execute(sql, args).fetchall())
    return [g for g in (_active(row, now) for row in rows) if g is not None]


# What stands in the ledgers for the accounts that were deleted while an
# entry they used stayed: it names the entry, by its random id, and nobody.
_STAND_IN = "entry:"
# How far back the cost guard looks (backend/guard.py MONTH_S).
_COSTS_COUNT_S = 30 * 86400.0


def stand_in(grant_id: str) -> str:
    return _STAND_IN + grant_id


def is_stand_in(user_id: str) -> bool:
    return user_id.startswith(_STAND_IN)


def stood_in_for(user_id: str, now: float | None = None) -> BetaGrant | None:
    """The active grant that a stand_in() goes on counting for; None for an
    account."""
    if not is_stand_in(user_id):
        return None
    pre = _PRELOAD.get()
    rows = (pre.beta.values() if pre is not None
            else _read("SELECT * FROM beta_emails"))
    return next((_active(row, now) for row in rows
                 if stand_in(row["grant_id"]) == user_id), None)


def drop_left(now: float | None = None) -> int:
    """What deleted accounts have left with an entry (delete_user) goes once
    it counts no more: the minutes with the grant month they were used in or
    when the grant ends, the entry's name on the costs when the cost guard
    doesn't look back that far. How many rows of minutes went."""
    now = time.time() if now is None else float(now)
    jobs.store.spend_unname(_STAND_IN, now - _COSTS_COUNT_S)

    def _do(conn: Any) -> int:
        gone = 0
        for row in conn.execute(
                "SELECT job_id, grant_id, created_at FROM usage WHERE "
                "user_id LIKE ?", (_STAND_IN + "%",)).fetchall():
            grant = _active(conn.execute(
                "SELECT * FROM beta_emails WHERE grant_id = ?",
                (row["grant_id"],)).fetchone(), now)
            if grant is None or row["created_at"] < grant.month(now)[0]:
                conn.execute("DELETE FROM usage WHERE job_id = ?",
                             (row["job_id"],))
                gone += 1
        return gone
    return _tx(_do, lock_key="beta")


def _user_row(row: Any) -> dict[str, Any]:
    """A users row as a dict, email_verified as True / False / None
    (SQLite stores 1 / 0)."""
    d = dict(row)
    if d.get("email_verified") is not None:
        d["email_verified"] = bool(d["email_verified"])
    return d


def is_going(user_id: str, conn: Any = None) -> bool:
    """Is there no such account any more, or its deletion under way?
    `conn`: asked in the caller's transaction; with the account's lock it
    stays so until that is through."""
    if conn is None:
        return (get_user(user_id) is None
                or gone_accounts.get(user_id) is not None)
    return (conn.execute("SELECT 1 FROM users WHERE id = ?",
                         (user_id,)).fetchone() is None
            or gone_accounts.in_tx(conn, user_id) is not None)


def get_user(user_id: str) -> dict[str, Any] | None:
    pre = _PRELOAD.get()
    if pre is not None:
        row = pre.users.get(user_id)
        return dict(row) if row is not None else None
    rows = _read("SELECT * FROM users WHERE id = ?", (user_id,))
    return _user_row(rows[0]) if rows else None


# Seen-at times (users.last_seen_at, beta_emails.first_seen_at /
# last_seen_at) are written at most this often: GET /me comes with every
# app start, a write lock each time would be wasted.
SEEN_EVERY_S = 3600.0


def set_identity(user_id: str, email: str | None, verified: bool,
                 now: float | None = None) -> dict[str, Any]:
    """Cache what the Clerk Backend API said about the user's primary
    address (backend/identity.py): the address (None: there is none),
    whether it is verified, and when that was asked (email_checked_at).
    Overwrites what was cached; creates the row on first sight. A
    lookup that failed doesn't come here — it keeps the cache. Counts as
    a change (identity_stamp) only when the address or its verification
    differs from what was cached."""
    now = time.time() if now is None else float(now)
    changed = []

    def _do(conn):
        row = conn.execute("SELECT email, email_verified FROM users "
                           "WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            _new_user_tx(conn, user_id, now, email=email,
                         email_verified=bool(verified),
                         email_checked_at=ts(now))
            changed.append(True)
        else:
            if (row["email"] != email or row["email_verified"] is None
                    or bool(row["email_verified"]) != bool(verified)):
                changed.append(True)
            conn.execute(
                "UPDATE users SET email = ?, email_verified = ?, "
                "email_checked_at = ?, updated_at = ? WHERE id = ?",
                (email, bool(verified), ts(now), ts(now), user_id))
        return _user_row(conn.execute("SELECT * FROM users WHERE id = ?",
                                      (user_id,)).fetchone())
    out = _tx(_do, lock_key=f"user:{user_id}")
    if changed:
        _identity_changed()
    return out


def touch_last_seen(user_id: str, now: float | None = None) -> bool:
    """users.last_seen_at = now (GET /me), at most every SEEN_EVERY_S;
    the row is created on first sight. True when it wrote."""
    now = time.time() if now is None else float(now)

    def due(last: Any) -> bool:
        return last is None or now - float(last) >= SEEN_EVERY_S

    rows = _read("SELECT last_seen_at FROM users WHERE id = ?", (user_id,))
    if rows and not due(rows[0]["last_seen_at"]):
        return False  # the common case: no write lock taken

    def _do(conn):
        row = conn.execute("SELECT last_seen_at FROM users WHERE id = ?",
                           (user_id,)).fetchone()
        if row is None:
            _new_user_tx(conn, user_id, now, last_seen_at=ts(now))
            return True
        if not due(row["last_seen_at"]):
            return False
        conn.execute("UPDATE users SET last_seen_at = ? WHERE id = ?",
                     (ts(now), user_id))
        return True
    return _tx(_do, lock_key=f"user:{user_id}")


def verified_users() -> list[dict[str, Any]]:
    """{id, email} of the users whose cached primary address is verified
    (backend/access.py: owner_ids, the accounts that are the owner;
    key_accounts, the accounts of one address). Always read from the
    database, also inside preloaded(): both keep the answer for the
    whole process, and a request's bulk read can be older than a sign-in
    that already moved identity_stamp — key_accounts would keep the
    older list under the newer stamp."""
    return [dict(r) for r in _read(
        "SELECT id, email FROM users WHERE email_verified = ?", (True,))]


def list_users(limit: int | None = None,
               offset: int = 0) -> list[dict[str, Any]]:
    """User rows, newest account first (rows without a creation time
    last), then by id; `limit` / `offset` page through them."""
    sql = ("SELECT * FROM users "
           "ORDER BY (created_at IS NULL), created_at DESC, id")
    offset = max(0, int(offset or 0))
    if limit is None:
        return [_user_row(r) for r in _read(sql)][offset:]
    return [_user_row(r) for r in _read(sql + " LIMIT ? OFFSET ?",
                                        (max(0, int(limit)), offset))]


def users_by_email(email: str) -> list[dict[str, Any]]:
    rows = _read("SELECT * FROM users WHERE lower(email) = lower(?)",
                 (email,))
    return [dict(r) for r in rows]


# ── subscriptions ────────────────────────────────────────────────────

_SUB_COLUMNS = (
    "user_id", "variant_id", "plan", "status", "test_mode", "customer_id",
    "renews_at", "ends_at", "portal_url", "update_payment_url", "raw_json",
    "created_at", "ls_updated_at",
)
_SUB_TIMES = {"renews_at", "ends_at", "created_at", "ls_updated_at"}


def _sub_params(sub: dict[str, Any]) -> tuple:
    """sub's _SUB_COLUMNS values as query parameters: times via ts(),
    test_mode as a boolean (SQLite stores 1/0, Postgres a boolean),
    raw_json marked as JSON (Postgres cleans what jsonb refuses, e.g. a
    NUL in the buyer's name, instead of failing the webhook forever)."""
    out = []
    for c in _SUB_COLUMNS:
        value = sub.get(c)
        if c in _SUB_TIMES:
            value = ts(value)
        elif c == "test_mode" and value is not None:
            value = bool(value)
        elif c == "raw_json" and isinstance(value, str):
            value = db.JsonText(value)
        out.append(value)
    return tuple(out)


def upsert_subscription_tx(conn: Any, sub: dict[str, Any]) -> bool:
    """Insert or update one subscription inside the caller's transaction.

    Skips (returns False) when the stored row is newer than `sub`
    (ls_updated_at: for Stripe the time the API read that returned the
    object STARTED, see billing._sub_row), so a slower read of an older
    state can't roll the state back.
    period_start is only ever set by set_period_start_tx.
    """
    now = time.time()
    _xact_lock(conn, f"sub:{sub['id']}")
    row = conn.execute("SELECT user_id, ls_updated_at FROM subscriptions "
                       "WHERE id = ?", (sub["id"],)).fetchone()
    if row is not None:
        old = row["ls_updated_at"] or 0
        new = sub.get("ls_updated_at") or 0
        if new and old and new < old:
            return False
        cols = ", ".join(f"{c} = ?" for c in _SUB_COLUMNS)
        conn.execute(
            f"UPDATE subscriptions SET {cols}, updated_at = ? WHERE id = ?",
            _sub_params(sub) + (ts(now), sub["id"]))
        return True
    cols = ", ".join(("id",) + _SUB_COLUMNS + ("updated_at",))
    marks = ", ".join("?" for _ in range(len(_SUB_COLUMNS) + 2))
    conn.execute(
        f"INSERT INTO subscriptions ({cols}) VALUES ({marks})",
        (sub["id"],) + _sub_params(sub) + (ts(now),))
    return True


def set_period_start_tx(conn: Any, sub_id: str,
                        period_start: float) -> None:
    """Move the quota period start forward (never back — an old invoice
    arriving late must not re-open a finished period)."""
    conn.execute(
        "UPDATE subscriptions SET period_start = ? WHERE id = ? AND "
        "(period_start IS NULL OR period_start < ?)",
        (ts(period_start), sub_id, ts(period_start)))


def upsert_subscription(sub: dict[str, Any]) -> bool:
    return _tx(lambda conn: upsert_subscription_tx(conn, sub))


def set_period_start(sub_id: str, period_start: float) -> None:
    _tx(lambda conn: set_period_start_tx(conn, sub_id, period_start))


def get_subscription(sub_id: str) -> dict[str, Any] | None:
    rows = _read("SELECT * FROM subscriptions WHERE id = ?", (sub_id,))
    return dict(rows[0]) if rows else None


def subscriptions_for(user_id: str, conn: Any = None
                      ) -> list[dict[str, Any]]:
    """Newest first by when the provider created them. Not by
    `updated_at` or `ls_updated_at`: those are bumped by every re-sync
    (with Stripe ls_updated_at is the API read time), so the order (and
    the subscription GET /me shows) would flip with each refresh.
    `conn`: read in this transaction."""
    sql = f"SELECT * FROM subscriptions WHERE user_id = ? {_SUBS_ORDER}"
    if conn is not None:
        return [dict(r) for r in conn.execute(sql, (user_id,)).fetchall()]
    pre = _PRELOAD.get()
    if pre is not None:
        return [dict(r) for r in pre.subs.get(user_id, ())]
    return [dict(r) for r in _read(sql, (user_id,))]


def _granted(sub: dict[str, Any], now: float | None = None
             ) -> dict[str, Any] | None:
    """`sub` with the plan and the paid month it grants, or None when it
    grants nothing. One that came from an order (backend/contracts.py)
    grants what its contract says: nothing before the customer has the
    contract mail (or the whole PDF), the old plan until a change takes
    effect, nothing after a withdrawal or past the end that was declared
    to us, whatever Stripe says by then. One without a contract counts by
    its price, as it always did."""
    pre = _PRELOAD.get()
    if pre is not None:
        contract = pre.contracts.get(sub["id"])
    else:
        rows = _read(f"{_CONTRACTS} WHERE subscription_id = ?", (sub["id"],))
        contract = dict(rows[0]) if rows else None
    if contract is None:
        return sub
    now = time.time() if now is None else now
    if not contract["plan"] or (contract["ends_at"] or now + 1) <= now:
        return None
    return {**sub, "plan": contract["plan"],
            "period_start": contract["period_start"],
            "period_end": contract["period_end"],
            "contract_ends_at": contract["ends_at"]}


def last_contract(user_id: str) -> dict[str, Any] | None:
    """The account's newest contract, running or not: {ended_at, end_reason,
    ends_at, created_at, period_start, period_end (its paid month), plan
    (what it had last, None when that is undone or nothing had
    started)}."""
    pre = _PRELOAD.get()
    if pre is not None:
        return pre.last.get(user_id)
    rows = _read(_LAST_CONTRACT.format(" AND c.user_id = ?"),
                 (test_mode(), user_id))
    return dict(rows[0]) if rows else None


def all_subscription_ids() -> set[str]:
    return {r["id"] for r in _read("SELECT id FROM subscriptions")}


def event_seen(key: str) -> bool:
    return bool(_read("SELECT 1 FROM billing_events WHERE key = ?", (key,)))


def apply_event(key: str, fn: Callable[[Any], Any]) -> bool:
    """Record webhook `key` and run fn(conn) in ONE transaction: if fn
    fails nothing is recorded, so Stripe's retry is processed
    again (`key` is the Stripe event id). Returns False when the key was already processed (also when
    another process records it at the same moment: its insert wins, ours
    waits for it and then does nothing)."""
    def _do(conn):
        cur = conn.execute("INSERT INTO billing_events (key, created_at) "
                           "VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                           (key, ts(time.time())))
        if cur.rowcount == 0:
            return False
        fn(conn)
        return True
    return _tx(_do)


# ── entitlement ──────────────────────────────────────────────────────


def test_mode() -> bool:
    """A Stripe sandbox key (STRIPE_SECRET_KEY = sk_test_… / rk_test_…):
    only sandbox subscriptions count, and only the billing testers may
    check out. A live key: only live ones. Stripe keys see one mode
    only, so the key decides — no separate switch that could disagree
    with it."""
    key = os.environ.get("STRIPE_SECRET_KEY", "").strip()
    return key.startswith(("sk_test_", "rk_test_"))


def _listed(env: str, user_id: str,
            ident: identity.Identity | None = None) -> bool:
    """Is the user in the comma list of Clerk user ids / e-mail addresses
    in `env`? An id matches as listed (any case). An address matches only
    the user's verified primary address (identity.cached: what the Clerk
    Backend API said, or test auth's), compared as matching keys
    (identity.normalize_email) — never a session-token claim nor an
    unverified stored address: with the access gate a comp entry grants
    processing. `ident`: the identity when the caller has it already."""
    raw = os.environ.get(env, "")
    entries = [e.strip() for e in raw.split(",") if e.strip()]
    if not entries:
        return False
    if user_id.lower() in {e.lower() for e in entries}:
        return True
    keys = {normalize_email(e) for e in entries if "@" in e} - {None}
    if not keys:
        return False
    ident = identity.cached(user_id) if ident is None else ident
    return ident.verified and ident.email_norm in keys


def is_comp(user_id: str, email: str | None = None, *,
            ident: identity.Identity | None = None) -> bool:
    """CLEO_COMP_USERS: comma list of Clerk user ids or e-mail addresses
    that get Studio without paying (testers, friends, grandfathered beta
    users). An address entry needs the user's verified address (_listed);
    `email` is not used for matching any more (kept for the callers)."""
    return _listed("CLEO_COMP_USERS", user_id, ident)


def is_billing_tester(user_id: str, email: str | None = None) -> bool:
    """May order before everybody may (billing.testers_only): the owner,
    CLEO_BILLING_TESTERS (same format as CLEO_COMP_USERS) and the comp
    users. With a sandbox key everyone else would get a plan for a public
    test card number."""
    return (_listed("CLEO_BILLING_TESTERS", user_id)
            or is_comp(user_id)
            or identity.is_owner_identity(identity.cached(user_id)))


def grants_access(sub: dict[str, Any], now: float | None = None) -> bool:
    now = time.time() if now is None else now
    status = sub.get("status")
    if status in _GRANTING:
        return True
    if status == "cancelled":
        return bool(sub.get("ends_at")) and sub["ends_at"] > now
    return False


# Test auth (backend/auth.py, CLEO_AUTH_TEST): the plan the last
# `X-Test-User: <id>;plan=<plan>` header named, per user id — "none" for
# no plan; a header without a plan removes the override. Only filled
# while test auth is on.
_TEST_PLANS: dict[str, str] = {}


def set_test_plan(user_id: str, plan: str | None) -> None:
    if plan:
        _TEST_PLANS[user_id] = plan
    else:
        _TEST_PLANS.pop(user_id, None)


def entitlement(user_id: str, email: str | None = None,
                now: float | None = None) -> Entitlement | None:
    """What lets the user start paid work now, or None: no owner, no
    plan, no active beta grant.

    The owner first (CLEO_OWNER_EMAILS matches the verified address:
    unlimited, D8). Then the plan: test auth's (`X-Test-User …;plan=`;
    "none" = no plan), CLEO_COMP_USERS (Studio), the best Stripe
    subscription. Then the active beta grant of the verified address
    (accounts.beta_grant), on top of a plan or alone (source "beta").

    Addresses come from the identity cached on the users row only
    (identity.cached), never from the network and never from `email`
    (kept for the callers: a session-token claim or an unverified stored
    address grants nothing). The request paths resolve the identity
    first (backend/access.py); the background paths read what was
    cached."""
    now = time.time() if now is None else now
    ident = identity.cached(user_id)
    if identity.is_owner_identity(ident):
        return Entitlement(plan=None, source="owner", unlimited=True)
    ent = _plan_entitlement(user_id, ident, now)
    grant = beta_grant(ident.email_norm, now)
    if grant is None:
        return ent
    if ent is None:
        return Entitlement(plan=None, source="beta", beta=grant)
    ent.beta = grant
    return ent


def _plan_entitlement(user_id: str, ident: identity.Identity,
                      now: float | None) -> Entitlement | None:
    """The best plan the user has (test auth's, comp, Stripe), or None."""
    test_plan = _TEST_PLANS.get(user_id)
    if test_plan is not None:
        if test_plan in PLAN_ORDER:
            return Entitlement(plan=test_plan, source="test")
        return None
    if is_comp(user_id, ident=ident):
        return Entitlement(plan="studio", source="comp")
    mode = test_mode()
    best: dict[str, Any] | None = None
    for sub in subscriptions_for(user_id):
        if (bool(sub.get("test_mode")) != mode
                or not grants_access(sub, now)):
            continue
        sub = _granted(sub, now)
        if sub is None or sub.get("plan") not in PLAN_ORDER:
            continue
        if best is None or (PLAN_ORDER.index(sub["plan"])
                            > PLAN_ORDER.index(best["plan"])):
            best = sub
    if best is None:
        return None
    return Entitlement(plan=best["plan"], source="subscription",
                       subscription=best)


def open_subscription(user_id: str, now: float | None = None,
                      conn: Any = None) -> dict[str, Any] | None:
    """A subscription in the configured mode that still grants access or
    can resume billing (paused, unpaid) — mapped to a plan or not, comp
    user or not. A new checkout then would mean paying twice; plan
    changes, resuming and card updates go through the portal instead."""
    mode = test_mode()
    subs = [s for s in subscriptions_for(user_id, conn)
            if bool(s.get("test_mode")) == mode]
    for sub in subs:
        if grants_access(sub, now):
            return sub
    for sub in subs:
        if sub.get("status") in _REACTIVATABLE:
            return sub
    return None


def latest_subscription(user_id: str) -> dict[str, Any] | None:
    """Newest subscription in the configured mode, granting or not (so
    the account page can say 'expired' / 'paused')."""
    mode = test_mode()
    for sub in subscriptions_for(user_id):
        if bool(sub.get("test_mode")) == mode:
            return sub
    return None


# ── periods ──────────────────────────────────────────────────────────


def add_months(ts: float, months: int) -> float:
    """ts plus whole calendar months (UTC), day clamped to the month's
    length: Jan 31 + 1 → Feb 28/29."""
    d = datetime.fromtimestamp(ts, tz=timezone.utc)
    m = d.month - 1 + months
    year, month = d.year + m // 12, m % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return d.replace(year=year, month=month, day=day).timestamp()


def _whole_months(start: float, now: float) -> int:
    """How many whole calendar months from `start` fit up to `now`: the
    largest n >= 0 with add_months(start, n) <= now (0 before `start`)."""
    if start > now:
        return 0
    d0 = datetime.fromtimestamp(start, tz=timezone.utc)
    d1 = datetime.fromtimestamp(now, tz=timezone.utc)
    n = (d1.year - d0.year) * 12 + (d1.month - d0.month)
    while n > 0 and add_months(start, n) > now:
        n -= 1
    return max(n, 0)


def _months_advanced(start: float, now: float) -> float:
    """`start` advanced by whole calendar months to the last point <= now
    (computed from `start` each time, so day clamping doesn't drift)."""
    if start > now:
        return start
    return add_months(start, _whole_months(start, now))


def period_for(ent: Entitlement, now: float | None = None
               ) -> tuple[float, float]:
    """(start, end) of the quota period.

    Subscription: start = created_at of the last paid initial/renewal
    invoice (set from webhooks / the API); without one, the subscription
    start advanced by whole months. A past_due user whose renewal hasn't
    been paid keeps the old period (and its remaining minutes) — it is
    NOT reset just because the date passed. One with a contract
    (_granted): its paid month, to the end Stripe names (a month from the
    31st ends on the 31st again). Comp: the calendar month.
    """
    now = time.time() if now is None else now
    sub = ent.subscription or {}
    start = sub.get("period_start")
    if not start:
        created = sub.get("created_at")
        if created:
            start = _months_advanced(created, now)
        else:
            d = datetime.fromtimestamp(now, tz=timezone.utc)
            start = datetime(d.year, d.month, 1, tzinfo=timezone.utc
                             ).timestamp()
    return start, sub.get("period_end") or add_months(start, 1)


def limit_seconds(plan: str) -> float:
    return PLAN_MINUTES.get(plan, 0.0) * 60


# ── usage ledger ─────────────────────────────────────────────────────
# Two buckets in one row per job (decision D5): seconds_billed is the
# whole charge, beta_seconds the part a beta grant paid (grant_id; NULL
# reads 0: rows from before the beta, charges without a grant), the rest
# is the plan's. One row keeps the refund (the `refunded` flag gives
# both parts back), the true-up and the idempotency (job_id) as before.


def _used_tx(conn: Any, user_id: str, period_start: float) -> float:
    """The plan's part of the user's charges since `period_start` (not
    refunded): seconds_billed without the beta part."""
    row = conn.execute(
        "SELECT COALESCE(SUM(seconds_billed - COALESCE(beta_seconds, 0)), 0)"
        " AS s FROM usage "
        "WHERE user_id = ? AND refunded = ? AND created_at >= ?",
        (user_id, False, ts(period_start))).fetchone()
    return float(row["s"] or 0)


def used_seconds(user_id: str, period_start: float) -> float:
    """The plan's part of the user's charges since `period_start`."""
    pre = _usage_preload(period_start)
    if pre is not None:
        return float(sum(
            float(r["seconds_billed"] or 0) - float(r["beta_seconds"] or 0)
            for r in pre.usage if r["user_id"] == user_id
            and _at_or_after(pre, r["created_at"], period_start)))
    conn = _db()
    with _local_lock(conn):
        return _used_tx(conn, user_id, period_start)


def _beta_used_tx(conn: Any, grant_id: str, since: float) -> float:
    row = conn.execute(
        "SELECT COALESCE(SUM(beta_seconds), 0) AS s FROM usage "
        "WHERE grant_id = ? AND refunded = ? AND created_at >= ?",
        (grant_id, False, ts(since))).fetchone()
    return float(row["s"] or 0)


def beta_used_seconds(grant_id: str, since: float) -> float:
    """What beta grant `grant_id` paid since `since` (a grant month's
    start; not refunded) — for every account it was charged for."""
    pre = _usage_preload(since)
    if pre is not None:
        return float(sum(
            float(r["beta_seconds"] or 0) for r in pre.usage
            if r["grant_id"] == grant_id
            and _at_or_after(pre, r["created_at"], since)))
    conn = _db()
    with _local_lock(conn):
        return _beta_used_tx(conn, grant_id, since)


def grant_accounts(grant_id: str | None) -> list[str]:
    """The accounts that drew minutes on beta grant `grant_id`, ever
    (usage rows pointing at it, refunded ones too): the accounts of one
    approved address — its Gmail variants, an account made again — that
    share the grant's minutes and with them its cost budget
    (backend/access.py budget_scope). Sorted ids; [] for no grant."""
    if not grant_id:
        return []
    pre = _PRELOAD.get()
    if pre is not None:
        return list(pre.members.get(grant_id, ()))
    rows = _read("SELECT DISTINCT user_id FROM usage WHERE grant_id = ?",
                 (grant_id,))
    return sorted(r["user_id"] for r in rows if r["user_id"])


def _all_used_tx(conn: Any, user_id: str, since: float) -> float:
    row = conn.execute(
        "SELECT COALESCE(SUM(seconds_billed), 0) AS s FROM usage "
        "WHERE user_id = ? AND refunded = ? AND created_at >= ?",
        (user_id, False, ts(since))).fetchone()
    return float(row["s"] or 0)


def all_used_seconds(user_id: str, since: float) -> float:
    """All of the user's charges since `since` (not refunded), both
    buckets: what the owner (unlimited) used."""
    pre = _usage_preload(since)
    if pre is not None:
        return float(sum(
            float(r["seconds_billed"] or 0) for r in pre.usage
            if r["user_id"] == user_id
            and _at_or_after(pre, r["created_at"], since)))
    conn = _db()
    with _local_lock(conn):
        return _all_used_tx(conn, user_id, since)


def ends_with_month(ends_at: float | None, period_end: float | None) -> bool:
    """Does what ends at `ends_at` (None: nothing ends) end before another
    month begins? (Stripe's ends are exact; an hour is for ours.)"""
    return ends_at is not None and (period_end is None
                                    or ends_at <= period_end + 3600.0)


def renewals(ent: Entitlement, now: float | None = None) -> dict[str, float]:
    """When new minutes come, by where from: "beta" (the next grant month)
    and "plan" (the next paid one). A source that brings none any more is
    missing: the grant in its last month, a plan that was cancelled to the
    end of its month or whose payment is open; and both for the owner. So is
    a day that has gone by without any: a paid change of plan hangs, or
    Stripe doesn't answer, and nobody can say when."""
    out: dict[str, float] = {}
    if ent.unlimited:
        return out
    if ent.beta is not None:
        nxt = ent.beta.renews_at(now)
        if nxt is not None:
            out["beta"] = nxt
    if ent.plan:
        end = period_for(ent, now)[1]
        sub = ent.subscription or {}
        over = sub.get("contract_ends_at") or (
            sub.get("ends_at") if sub.get("status") == "cancelled" else None)
        if (sub.get("status") != "past_due"
                and not ends_with_month(over, end)
                and end > (time.time() if now is None else now) - 86400.0):
            out["plan"] = end
    return out


def renews_at(ent: Entitlement, now: float | None = None) -> float | None:
    """When the user gets new minutes next: the next grant month or plan
    period, whichever comes first. None for the owner (unlimited) and
    when nothing renews (renewals)."""
    return min(renewals(ent, now).values(), default=None)


def _credit_tx(conn: Any, user_id: str, since: float) -> float:
    """Seconds the owner gave the account for the plan's month that began
    at `since` (POST /admin/credits/minutes): they add to its limit."""
    from backend import contracts  # it imports this module
    return contracts.credit_seconds_tx(conn, user_id, since)


def credit_seconds(user_id: str, since: float) -> float:
    """The same, for what is shown."""
    pre = _PRELOAD.get()
    if pre is not None:
        return float(sum(float(r["seconds"]) for r in pre.credits
                         if r["user_id"] == user_id
                         and _at_or_after(pre, r["applied_at"], since)))
    conn = _db()
    with _local_lock(conn):
        return _credit_tx(conn, user_id, since)


def charge(job_id: str, user_id: str, seconds: float, *,
           email: str | None = None, enforce: bool = True,
           now: float | None = None) -> Entitlement | None:
    """Check the minutes left and record an upload of `seconds` for
    job_id (what it costs: charged_seconds) — atomically, so two parallel
    uploads can't both spend the last minutes: the sums and the insert run
    in one transaction under the user's lock and, when a beta grant
    applies, the grant's too (lock order user → grant, everywhere; SQLite:
    the write lock; Postgres: advisory locks 'user:<id>' and 'grant:<id>',
    across processes — two accounts with one address share a grant).

    Two buckets (D5): the beta grant's minutes of its current grant
    month first, then the plan's of its period. With `enforce` a charge
    more than both have left together is refused (QuotaExceeded: what is
    left, what was needed, resets_at); the owner (unlimited) never is.
    enforce=False records the usage (the account page shows it) but
    never refuses: what doesn't fit goes on the plan, or on the grant
    when there is no plan. Raises SubscriptionRequired (nothing grants
    access) only with `enforce`. Returns the entitlement the charge ran
    under (None: nothing grants access, not enforced). `email` is not
    used for access (accounts.entitlement)."""
    now = time.time() if now is None else now
    seconds = float(charged_seconds(seconds))
    with _local_lock(_db()):
        ent = entitlement(user_id, email, now)
        if ent is None and enforce:
            raise SubscriptionRequired()
        limited = ent is not None and not ent.unlimited
        grant = ent.beta if limited else None
        plan = ent.plan if limited else None
        plan_start = period_for(ent, now)[0] if plan else None
        beta_start = grant.month(now)[0] if grant is not None else None

        def _do(conn):
            if grant is not None:
                _xact_lock(conn, f"grant:{grant.id}")
            beta_left = (max(0.0, grant.minutes * 60
                             - _beta_used_tx(conn, grant.id, beta_start))
                         if grant is not None else 0.0)
            plan_left = (max(0.0, limit_seconds(plan)
                             + _credit_tx(conn, user_id, plan_start)
                             - _used_tx(conn, user_id, plan_start))
                         if plan else 0.0)
            if enforce and limited and seconds > beta_left + plan_left:
                raise QuotaExceeded(beta_left + plan_left, seconds,
                                    renews_at(ent, now))
            beta_part = 0.0
            if grant is not None:
                beta_part = seconds if plan is None else min(seconds,
                                                              beta_left)
            # The grant's row also when nothing is known yet (0 s, the
            # length comes later): a true-up then lands on the grant.
            on_grant = grant is not None and (
                beta_part > 0
                or (seconds == 0 and (plan is None or beta_left > 0)))
            conn.execute(
                "INSERT INTO usage (job_id, user_id, seconds_billed, "
                "created_at, period_start, beta_seconds, grant_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (job_id, user_id, seconds, ts(now),
                 ts(plan_start if plan else beta_start), beta_part,
                 grant.id if on_grant else None))
        _tx(_do, lock_key=f"user:{user_id}")
        return ent


def get_usage(job_id: str) -> dict[str, Any] | None:
    """The job's ledger row. beta_seconds — the part charged to a beta
    grant — reads 0 when the row has none (rows from before the beta,
    charges without a grant)."""
    rows = _read("SELECT * FROM usage WHERE job_id = ?", (job_id,))
    if not rows:
        return None
    d = dict(rows[0])
    d["beta_seconds"] = float(d.get("beta_seconds") or 0.0)
    return d


def true_up(job_id: str, actual_seconds: float) -> float:
    """After analysis: record the real length and charge the difference
    if it costs more (charged_seconds) than billed + tolerance. May push
    the user slightly over quota — the job is never failed for it. The
    difference lands in the row's bucket: on the beta grant when the grant
    paid all of the row, else on the plan. Returns the extra seconds
    charged (0 if none / no ledger row)."""
    def _do(conn):
        row = conn.execute("SELECT seconds_billed, refunded, beta_seconds, "
                           "grant_id FROM usage WHERE job_id = ?",
                           (job_id,)).fetchone()
        if row is None:
            return 0.0
        billed = float(row["seconds_billed"] or 0)
        extra, due = 0.0, charged_seconds(actual_seconds)
        if due > billed + TRUE_UP_TOLERANCE_S and not row["refunded"]:
            extra = due - billed
        beta = float(row["beta_seconds"] or 0)
        if extra and row["grant_id"] is not None and beta >= billed:
            conn.execute(
                "UPDATE usage SET seconds_actual = ?, seconds_billed = ?, "
                "beta_seconds = ? WHERE job_id = ?",
                (actual_seconds, billed + extra, beta + extra, job_id))
        else:
            conn.execute(
                "UPDATE usage SET seconds_actual = ?, seconds_billed = ? "
                "WHERE job_id = ?", (actual_seconds, billed + extra, job_id))
        return extra
    return _tx(_do)


def refund(job_id: str, note: str = "") -> bool:
    """Give a job's minutes back (infrastructure failures only) — both
    buckets: the row stops counting. Idempotent; returns True if
    something was refunded."""
    def _do(conn):
        cur = conn.execute(
            "UPDATE usage SET refunded = ?, note = ? "
            "WHERE job_id = ? AND refunded = ?",
            (True, note[:200], job_id, False))
        return cur.rowcount > 0
    return _tx(_do)


def _bucket(kind: str, limit: float, used: float, start: float,
            end: float) -> dict[str, Any]:
    return {"kind": kind, "limit_seconds": limit, "used_seconds": used,
            "remaining_seconds": max(0.0, limit - used),
            "period_start": iso(start), "period_end": iso(end)}


def minutes_summary(user_id: str, ent: Entitlement,
                    now: float | None = None) -> dict[str, Any]:
    """Quota numbers for GET /me. Minutes are shown with one decimal;
    the raw seconds are included for exact comparisons.

    The sums of the buckets — `buckets`: the beta grant's month first
    (kind "beta"; its use counts for every account with the grant's
    address), then the plan's period ("plan") — with the period of the
    one that renews first (the grant's last month renews nothing: then
    the plan's, else that month — it ends with the grant). The owner:
    `unlimited`, the minutes used this UTC calendar month, no limits
    (None)."""
    now = time.time() if now is None else now
    if ent.unlimited:
        d = datetime.fromtimestamp(now, tz=timezone.utc)
        start = datetime(d.year, d.month, 1, tzinfo=timezone.utc).timestamp()
        used = all_used_seconds(user_id, start)
        return {"limit": None, "used": round(used / 60, 1),
                "remaining": None, "limit_seconds": None,
                "used_seconds": used, "remaining_seconds": None,
                "period_start": iso(start),
                "period_end": iso(add_months(start, 1)),
                "unlimited": True, "buckets": []}
    parts: list[tuple[str, float, float, float, float]] = []
    renewing: list[tuple[str, float, float, float, float]] = []
    if ent.beta is not None:
        start, end = ent.beta.month(now)
        parts.append(("beta", ent.beta.minutes * 60,
                      beta_used_seconds(ent.beta.id, start), start, end))
        if ent.beta.renews_at(now) is not None:
            renewing.append(parts[-1])
    if ent.plan:
        start, end = period_for(ent, now)
        parts.append(("plan", limit_seconds(ent.plan)
                      + credit_seconds(user_id, start),
                      used_seconds(user_id, start), start, end))
        renewing.append(parts[-1])
    buckets = [_bucket(*p) for p in parts]
    limit = sum(p[1] for p in parts)
    used = sum(p[2] for p in parts)
    remaining = sum(b["remaining_seconds"] for b in buckets)
    first = min(renewing or parts, key=lambda p: p[4], default=None)
    return {
        "limit": round(limit / 60, 1),
        "used": round(used / 60, 1),
        "remaining": round(remaining / 60, 1),
        "limit_seconds": limit,
        "used_seconds": used,
        "remaining_seconds": remaining,
        "period_start": iso(first[3]) if first else None,
        "period_end": iso(first[4]) if first else None,
        "unlimited": False,
        "buckets": buckets,
    }


# ── closed beta: the allowlist ───────────────────────────────────────
# beta_emails: one row per approved address, keyed by its matching key
# (backend/identity.py normalize_email); usage rows point at the row's
# grant_id, never at the address. A grant runs CLEO_BETA_MONTHS months
# from its activation — the first sign-in with that (verified) address,
# beta_touch — not from the day it was added; until then it is
# "pending" and grants nothing. Removing an address stops it at once;
# adding it again (also after its months ran out) starts a new window
# from the next sign-in, under the same grant id. Who may process and
# how many minutes are left is the access policy's (backend/access.py);
# here only the rows. Writes take the "beta" lock. Nothing here logs:
# the rows hold e-mail addresses.

BETA_NOTE_MAX = 200
_BETA_ADDED_BY_MAX = 200
# What is kept of the address as typed (display only; a valid one is at
# most identity.MAX_EMAIL_LEN characters once normalized).
_BETA_EMAIL_MAX = 320


def beta_minutes() -> float:
    """Minutes per grant month: CLEO_BETA_MINUTES (default 300; not a
    number → 300, below 0 → 0)."""
    raw = os.environ.get("CLEO_BETA_MINUTES", "").strip()
    try:
        value = float(raw) if raw else 300.0
    except ValueError:
        return 300.0
    if not math.isfinite(value):
        return 300.0
    return max(0.0, value)


def beta_months() -> int:
    """Months a grant runs from its activation: CLEO_BETA_MONTHS (default
    12; not a whole number → 12, at least 1)."""
    raw = os.environ.get("CLEO_BETA_MONTHS", "").strip()
    try:
        value = int(raw) if raw else 12
    except ValueError:
        return 12
    return max(1, value)


def beta_until(row: dict[str, Any]) -> float | None:
    """When the row's grant ends: its activation + beta_months() whole
    months (accounts.add_months); None while it isn't activated."""
    activated = row.get("activated_at")
    if activated is None:
        return None
    return add_months(float(activated), beta_months())


def beta_status(row: dict[str, Any], now: float | None = None) -> str:
    """"removed", "pending" (approved, not signed in with it yet),
    "active" or "expired" (its months are over)."""
    now = time.time() if now is None else now
    if row.get("removed_at") is not None:
        return "removed"
    until = beta_until(row)
    if until is None:
        return "pending"
    return "active" if now < until else "expired"


def beta_grant(email_norm: str | None,
               now: float | None = None) -> BetaGrant | None:
    """The active grant of the matching key `email_norm` (a verified
    address's): on the list, not removed, activated by its first sign-in
    and within its months. None otherwise — a pending grant counts
    nothing yet, a removed or expired one nothing any more."""
    return _active(beta_get(email_norm), now)


def _active(row: Any, now: float | None = None) -> BetaGrant | None:
    """The grant of a beta_emails row while it is active, else None."""
    if row is None:
        return None
    now = time.time() if now is None else now
    if beta_status(dict(row), now) != "active":
        return None
    grant = BetaGrant.from_row(dict(row))
    if grant is None or grant.activated_at > now:
        return None
    return grant


def _clip(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()[:limit]
    return text or None


def beta_get(email_norm: str | None) -> dict[str, Any] | None:
    """The row of the matching key `email_norm` (as normalize_email gives
    it), or None."""
    if not email_norm:
        return None
    pre = _PRELOAD.get()
    if pre is not None:
        row = pre.beta.get(email_norm)
        return dict(row) if row is not None else None
    rows = _read("SELECT * FROM beta_emails WHERE email_norm = ?",
                 (email_norm,))
    return dict(rows[0]) if rows else None


def beta_list() -> list[dict[str, Any]]:
    """Every row — removed and expired ones too — the newest added
    first."""
    return [dict(r) for r in _read(
        "SELECT * FROM beta_emails ORDER BY added_at DESC, email_norm")]


def beta_upsert(emails: Any, note: str | None = None,
                added_by: str | None = None,
                now: float | None = None) -> dict[str, list[int]]:
    """Approve addresses. Returns the positions in `emails` per outcome:
    "added" (new row: a new random grant id, added now, not activated),
    "reactivated" (the row was removed or its months were over: added
    now, not activated, same grant id, the new note if one is given),
    "already" (on the list and not over — signed in or not; also a
    second spelling of an address earlier in the same call: nothing
    changes) and "invalid" (not an e-mail address). `note` (at most
    BETA_NOTE_MAX characters) and `added_by` (the owner's account id or
    "svc:admin") apply to the rows written."""
    now = time.time() if now is None else float(now)
    emails = list(emails)
    note = _clip(note, BETA_NOTE_MAX)
    added_by = _clip(added_by, _BETA_ADDED_BY_MAX)
    keys = [normalize_email(raw) for raw in emails]
    out: dict[str, list[int]] = {"added": [], "reactivated": [],
                                 "already": [],
                                 "invalid": [i for i, k in enumerate(keys)
                                             if k is None]}
    if len(out["invalid"]) == len(keys):
        return out

    def _do(conn):
        done = {"added": [], "reactivated": [], "already": []}
        for i, key in enumerate(keys):
            if key is None:
                continue
            shown = as_typed(emails[i])[:_BETA_EMAIL_MAX]
            row = conn.execute("SELECT * FROM beta_emails WHERE "
                               "email_norm = ?", (key,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO beta_emails (email_norm, email, grant_id, "
                    "added_at, note, added_by, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, shown, secrets.token_hex(16), ts(now), note,
                     added_by, ts(now)))
                done["added"].append(i)
            elif beta_status(dict(row), now) in ("removed", "expired"):
                conn.execute(
                    "UPDATE beta_emails SET email = ?, added_at = ?, "
                    "activated_at = NULL, removed_at = NULL, "
                    "note = COALESCE(?, note), "
                    "added_by = COALESCE(?, added_by), updated_at = ? "
                    "WHERE email_norm = ?",
                    (shown, ts(now), note, added_by, ts(now), key))
                done["reactivated"].append(i)
            else:
                done["already"].append(i)
        return done
    out.update(_tx(_do, lock_key="beta"))
    return out


def beta_remove(emails: Any, forget: bool = False,
                now: float | None = None) -> dict[str, list[int]]:
    """Take addresses off the list. Returns the positions in `emails`
    per outcome: "removed" (removed_at = now; an address removed before
    keeps its first removal time), "forgotten" (`forget`: the row is
    deleted, whatever its state — a deletion request; the usage rows of
    its accounts keep the bare grant id, what deleted ones left with it
    goes along) and "not_found" (not on the list, or not an address)."""
    now = time.time() if now is None else float(now)
    emails = list(emails)
    keys = [normalize_email(raw) for raw in emails]
    left: list[str] = []

    def _do(conn):
        out: dict[str, list[int]] = {"removed": [], "forgotten": [],
                                     "not_found": []}
        for i, key in enumerate(keys):
            row = None if key is None else conn.execute(
                "SELECT removed_at, grant_id FROM beta_emails WHERE "
                "email_norm = ?", (key,)).fetchone()
            if row is None:
                out["not_found"].append(i)
            elif forget:
                conn.execute("DELETE FROM beta_emails WHERE email_norm = ?",
                             (key,))
                left.append(stand_in(row["grant_id"]))
                conn.execute("DELETE FROM usage WHERE user_id = ?",
                             (left[-1],))
                out["forgotten"].append(i)
            else:
                if row["removed_at"] is None:
                    conn.execute(
                        "UPDATE beta_emails SET removed_at = ?, "
                        "updated_at = ? WHERE email_norm = ?",
                        (ts(now), ts(now), key))
                out["removed"].append(i)
        return out
    if all(k is None for k in keys):
        return {"removed": [], "forgotten": [],
                "not_found": list(range(len(keys)))}
    out = _tx(_do, lock_key="beta")
    for whom in left:
        jobs.store.spend_move(whom, None)
    return out


def beta_touch(email_norm: str, user_id: str | None,
               now: float | None = None, *,
               activate: bool = True) -> dict[str, Any] | None:
    """A sign-in with the verified address whose matching key is
    `email_norm`, by the account `user_id` (GET /me): the first and last
    time it was seen (the last at most every SEEN_EVERY_S), the account
    and — with `activate` — the grant's activation on its first sign-in
    (its months start now). A removed address is left as it is. Returns
    the row as stored afterwards; None when the address isn't on the
    list."""
    now = time.time() if now is None else float(now)

    def due(row: dict[str, Any]) -> bool:
        if row["removed_at"] is not None:
            return False
        last = row["last_seen_at"]
        return (row["first_seen_at"] is None or last is None
                or now - float(last) >= SEEN_EVERY_S
                or (user_id is not None and row["user_id"] != user_id)
                or (activate and row["activated_at"] is None))

    row = beta_get(email_norm)
    if row is None or not due(row):
        return row  # the common case: no write lock taken

    def _do(conn):
        found = conn.execute("SELECT * FROM beta_emails WHERE "
                             "email_norm = ?", (email_norm,)).fetchone()
        if found is None:
            return None
        if not due(dict(found)):
            return dict(found)
        sets = ["first_seen_at = COALESCE(first_seen_at, ?)",
                "last_seen_at = ?", "user_id = COALESCE(?, user_id)"]
        args: list[Any] = [ts(now), ts(now), user_id]
        if activate:
            sets.append("activated_at = COALESCE(activated_at, ?)")
            args.append(ts(now))
        conn.execute(f"UPDATE beta_emails SET {', '.join(sets)}, "
                     "updated_at = ? WHERE email_norm = ?",
                     (*args, ts(now), email_norm))
        return dict(conn.execute("SELECT * FROM beta_emails WHERE "
                                 "email_norm = ?", (email_norm,)).fetchone())
    return _tx(_do, lock_key="beta")


# ── time helpers ─────────────────────────────────────────────────────


def parse_ts(value: Any) -> float | None:
    """Unix seconds (Stripe) or ISO timestamps ('2025-05-23T13:50:48Z')
    → Unix seconds."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")
                                      ).timestamp()
    except ValueError:
        return None


def iso(ts: float | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def subscription_public(sub: dict[str, Any] | None) -> dict[str, Any] | None:
    """What GET /me shows about a subscription."""
    if not sub:
        return None
    return {
        "status": sub.get("status"),
        "plan": sub.get("plan"),
        "renews_at": iso(sub.get("renews_at")),
        "ends_at": iso(sub.get("ends_at")),
        "test_mode": bool(sub.get("test_mode")),
    }


def _reset_for_tests() -> None:
    """Close the connection so the next call reopens jobs._db_path()
    (with Postgres: drops the adapter; the pool stays open)."""
    global _conn
    with _lock:
        if _conn is not None and _is_sqlite(_conn):
            _conn.close()
        _conn = None


def dump_json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), default=str)
