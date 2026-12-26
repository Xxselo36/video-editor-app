"""Postgres: connection pool, schema migrations, the job store and the
accounts adapter.

Imported only while Postgres is the active database (backend/db.py) —
psycopg stays out of the desktop app, the Modal image and SQLite
deployments.

Connection: psycopg_pool.ConnectionPool(min_size=1, max_size=
CLEO_DB_POOL_MAX, default 30), prepare_threshold=None (no prepared
statements, so a transaction pooler such as PgBouncer / Neon's pooled
URL doesn't break the queries), 5 s connect timeout, autocommit off:
every `with database.connection()` block is one transaction (commit on
success, rollback on an exception). statement_timeout 15 s and UTC are
SET once per pooled connection (session level) — behind a transaction
pooler those don't carry over to the server connection a later
transaction lands on, so use the direct URL (Railway's
${{Postgres.DATABASE_URL}} is), or set them on the role (DEPLOY.md 8.1).
After an outage the pool reconnects in cycles of RECONNECT_TIMEOUT_S
(backoff 1, 2, 4, 8 … s inside a cycle, then the next request starts a
new one), so it serves again within seconds of Postgres coming back.

Schema: versioned migrations (MIGRATIONS), applied at boot inside an
advisory lock, recorded in schema_migrations. The jobs table keeps the
whole Job as JSON in `data` — the SQLite blob's shape: the structured
fields (jobs._JSON_FIELDS: settings, outputs, subtitles, …) are nested
JSON strings, so jsonb keeps their text exactly as written (it would
sort object keys — "primary" first in `outputs` is the order of the
download buttons — and hand floats >= 1e16 back as integers) — plus
hot columns kept in sync on every write
(owner_id, status, plan, created_at, updated_at) for the indexed
queries; the upload's storage key is `idempotency_key` (UNIQUE,
replaces SQLite's job_keys table). The accounts tables have the same
columns as in SQLite, with Postgres types.

Values SQLite stores but Postgres refuses are made storable on the way
in (to_json / clean_text, also in the cutover): NUL characters are
dropped, lone UTF-16 surrogates become U+FFFD — in the nested JSON
strings too, so a job reads back the same on both databases; top-level
NaN / ±Infinity and floats jsonb would hand back as integers (≥ 1e16)
are kept as {"$float": "…"}.

Timestamps: the Python code uses Unix floats everywhere. Postgres stores
timestamptz; floats are converted on the way in (db.Epoch parameters,
_dt() for the job hot columns) and timestamptz values come back as
floats (the accounts rows; the job data keeps its floats in the JSON).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

import psycopg
from psycopg.types.string import TextLoader
from psycopg_pool import ConnectionPool

from backend import db, jobs
from backend.jobs import (
    RUNNING_STATUSES, DuplicateKey, Job, _JSON_FIELDS, _STATUS_FIELDS,
    derive_fields, editing_closed, gc_backoff_s, gc_clean_entries, gc_store,
    job_from_dict, job_to_dict, new_job_id, status_defaults, still_exporting,
)

STATEMENT_TIMEOUT_MS = 15_000
CONNECT_TIMEOUT_S = 5
# How long one reconnect cycle of the pool lasts before it gives up
# (psycopg_pool's backoff inside a cycle doubles: 1, 2, 4, 8 … s); the
# next request then starts a fresh cycle from 1 s. psycopg_pool's
# default (300 s) let the gaps grow to 64 / 128 s, so after an outage
# the pool stayed down for up to about as long again once Postgres was
# back.
RECONNECT_TIMEOUT_S = 20.0


# An upload takes about 70 short transactions until it is in line. 40 that come
# in the same second, with 40 exports and 30 people in the editor, waited
# mostly for a connection: with 10 of them they were in line after 14 s, with
# 30 after 8 (measured with 4 ms to Postgres and back). They open when they
# are needed. Postgres allows 100, and during a deploy two servers run.
POOL_MAX = 30


def pool_max() -> int:
    try:
        return max(1, int(os.environ.get("CLEO_DB_POOL_MAX", "").strip()
                          or POOL_MAX))
    except ValueError:
        return POOL_MAX


# ── schema ───────────────────────────────────────────────────────────
# Append new versions; never edit an applied one. Each runs once, in the
# boot transaction that holds the schema advisory lock (and again where a
# restore recorded it without its tables: _REAPPLY_IF_MISSING).

_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta (
    key text COLLATE "C" PRIMARY KEY,
    value text
);
CREATE TABLE IF NOT EXISTS users (
    id text COLLATE "C" PRIMARY KEY,
    email text,
    created_at timestamptz,
    updated_at timestamptz
);
CREATE INDEX IF NOT EXISTS users_email_lower ON users (lower(email));
CREATE TABLE IF NOT EXISTS subscriptions (
    id text COLLATE "C" PRIMARY KEY,
    user_id text NOT NULL,
    variant_id text,
    plan text,
    status text,
    test_mode boolean DEFAULT false,
    customer_id text,
    renews_at timestamptz,
    ends_at timestamptz,
    period_start timestamptz,
    portal_url text,
    update_payment_url text,
    raw_json jsonb,
    updated_at timestamptz,
    created_at timestamptz,
    ls_updated_at timestamptz
);
CREATE INDEX IF NOT EXISTS subscriptions_user ON subscriptions (user_id);
CREATE TABLE IF NOT EXISTS usage (
    job_id text COLLATE "C" PRIMARY KEY,
    user_id text NOT NULL,
    seconds_billed double precision NOT NULL DEFAULT 0,
    seconds_actual double precision,
    created_at timestamptz NOT NULL,
    period_start timestamptz,
    refunded boolean DEFAULT false,
    note text
);
CREATE INDEX IF NOT EXISTS usage_user ON usage (user_id, created_at);
CREATE TABLE IF NOT EXISTS billing_events (
    key text COLLATE "C" PRIMARY KEY,
    created_at timestamptz
);
CREATE TABLE IF NOT EXISTS jobs (
    id text COLLATE "C" PRIMARY KEY,
    owner_id text,
    status text NOT NULL,
    plan text,
    created_at timestamptz,
    updated_at timestamptz,
    idempotency_key text UNIQUE,
    data jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_owner_created
    ON jobs (owner_id, created_at DESC NULLS LAST, id DESC);
CREATE INDEX IF NOT EXISTS jobs_running
    ON jobs (status) WHERE status IN ('pending', 'processing');
CREATE INDEX IF NOT EXISTS jobs_updated ON jobs (updated_at);
"""

# WP3: durable queue of job media to delete (backend/main.py _media_gc).
# Part of TABLES (backups and the cutover): a restore must not forget
# what was queued (superseded renders and previews of live jobs are
# found by nothing else).
_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS media_gc (
    prefix text COLLATE "C" PRIMARY KEY,
    not_before timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS media_gc_due ON media_gc (not_before);
"""

# WP3: the store each media_gc entry is in ("local" / "r2"; "" = both,
# rows queued before stores were recorded).
_SCHEMA_V3 = """
ALTER TABLE media_gc ADD COLUMN IF NOT EXISTS store text COLLATE "C"
    NOT NULL DEFAULT '';
ALTER TABLE media_gc DROP CONSTRAINT IF EXISTS media_gc_pkey;
ALTER TABLE media_gc ADD PRIMARY KEY (prefix, store);
"""

# UX3: job lifecycle events for GET /admin/metrics (backend/jobs.py
# _EVENTS_DDL). Deliberately NOT in TABLES: statistics, not state — a
# backup / cutover doesn't carry them (the SQLite side of a cutover may
# not even have the table yet).
_SCHEMA_V4 = """
CREATE TABLE IF NOT EXISTS job_events (
    id bigserial PRIMARY KEY,
    at timestamptz NOT NULL,
    kind text COLLATE "C" NOT NULL,
    job_id text COLLATE "C",
    data jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS job_events_kind_at ON job_events (kind, at);
"""

# WP4: the durable task queue (backend/taskq.py, backend/pg_tasks.py) —
# tasks with leases and a fencing token (attempts), the provider circuit
# breakers, and the queue positions the leader recomputes (UNLOGGED:
# rebuilt every dispatcher tick, never worth a WAL write). Not in TABLES
# (backups, the cutover): after a restore the leader re-enqueues what was
# running. Created whatever CLEO_TASK_QUEUE says (empty while it is off).
# The DO block grants the Modal worker role (WP4 §6.1) its table rights,
# if an operator created it.
_SCHEMA_V5 = """
CREATE TABLE IF NOT EXISTS tasks (
    id bigserial PRIMARY KEY,
    job_id text COLLATE "C" NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('ingest', 'render', 'preview')),
    state text NOT NULL CHECK (state IN ('queued', 'dispatching', 'running',
        'succeeded', 'failed', 'dead', 'cancelled')),
    owner_id text,
    plan text,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    sort_at timestamptz NOT NULL DEFAULT now(),
    run_after timestamptz NOT NULL DEFAULT now(),
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 3,
    provider_waits integer NOT NULL DEFAULT 0,
    first_wait_at timestamptz,
    executor text,
    locked_by text,
    locked_until timestamptz,
    heartbeat_at timestamptz,
    modal_call_id text,
    started_at timestamptz,
    finished_at timestamptz,
    result jsonb,
    error_code text,
    last_error text,
    retryable boolean,
    finalized_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS tasks_one_active ON tasks (job_id, kind)
    WHERE state IN ('queued', 'dispatching', 'running');
CREATE INDEX IF NOT EXISTS tasks_queue ON tasks (kind, sort_at, id)
    WHERE state = 'queued';
CREATE INDEX IF NOT EXISTS tasks_leases ON tasks (locked_until)
    WHERE state IN ('dispatching', 'running');
CREATE INDEX IF NOT EXISTS tasks_unfinalized ON tasks (finished_at)
    WHERE finalized_at IS NULL
      AND state IN ('succeeded', 'failed', 'dead', 'cancelled');
CREATE INDEX IF NOT EXISTS tasks_started ON tasks (kind, started_at)
    WHERE started_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS tasks_job ON tasks (job_id);
CREATE TABLE IF NOT EXISTS provider_state (
    provider text COLLATE "C" PRIMARY KEY,
    open_until timestamptz,
    reason text,
    failures integer NOT NULL DEFAULT 0,
    window_start timestamptz,
    opens integer NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNLOGGED TABLE IF NOT EXISTS queue_positions (
    job_id text COLLATE "C" PRIMARY KEY,
    kind text,
    pos integer,
    hint text,
    updated_at timestamptz
);
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'cleo_worker') THEN
    GRANT SELECT, UPDATE ON jobs, tasks TO cleo_worker;
    GRANT SELECT, INSERT, UPDATE ON provider_state TO cleo_worker;
    GRANT SELECT ON schema_migrations TO cleo_worker;
  END IF;
END $$;
"""

# Phase 2 (closed beta): the beta allowlist (backend/accounts.py beta_*;
# a grant's months run from activated_at, its first sign-in), the
# identity cache and last sign-in on users, the beta part of a usage row
# (beta_seconds / grant_id) and the spend ledger by account
# (backend/jobs.py _SPEND_DDL). Additive only: code from before it runs
# on a v6 database (apply_schema only warns). Part of TABLES. No grant
# to cleo_worker: the API process writes the spend rows. All IF NOT
# EXISTS: it may run again (_REAPPLY_IF_MISSING).
_SCHEMA_V6 = """
CREATE TABLE IF NOT EXISTS beta_emails (
    email_norm text COLLATE "C" PRIMARY KEY,
    email text NOT NULL,
    grant_id text COLLATE "C" NOT NULL UNIQUE,
    added_at timestamptz NOT NULL,
    activated_at timestamptz,
    removed_at timestamptz,
    note text,
    added_by text,
    user_id text COLLATE "C",
    first_seen_at timestamptz,
    last_seen_at timestamptz,
    updated_at timestamptz NOT NULL
);
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified boolean;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_checked_at timestamptz;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen_at timestamptz;
ALTER TABLE usage ADD COLUMN IF NOT EXISTS beta_seconds double precision;
ALTER TABLE usage ADD COLUMN IF NOT EXISTS grant_id text COLLATE "C";
CREATE INDEX IF NOT EXISTS usage_grant ON usage (grant_id, created_at)
    WHERE grant_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS spend (
    id text COLLATE "C" PRIMARY KEY,
    at timestamptz NOT NULL,
    owner_id text COLLATE "C",
    job_id text COLLATE "C",
    stage text NOT NULL,
    usd_providers double precision NOT NULL DEFAULT 0,
    usd_railway double precision NOT NULL DEFAULT 0,
    test boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS spend_owner_at ON spend (owner_id, at);
CREATE INDEX IF NOT EXISTS spend_at ON spend (at);
"""

# Orders, contracts, declarations, refunds and mails (phase 3, behind the
# billing switch: backend/contracts.py; empty while it is off). New tables
# only, so that a container from before runs beside this one unharmed.
# JSON (texts, ticks, numbers, attachments) is text here: what the
# customer saw is kept letter by letter. All IF NOT EXISTS: it may run
# again (_REAPPLY_IF_MISSING).
_SCHEMA_V7 = """
CREATE TABLE IF NOT EXISTS orders (
    id text COLLATE "C" PRIMARY KEY,
    user_id text COLLATE "C" NOT NULL,
    test_mode boolean NOT NULL DEFAULT false,
    kind text NOT NULL,
    state text COLLATE "C" NOT NULL,
    plan text NOT NULL,
    from_plan text,
    price_id text,
    amount integer NOT NULL,
    currency text NOT NULL,
    due integer NOT NULL,
    credit integer,
    credit_days integer,
    month_days integer,
    carry_minutes integer,
    proration_at timestamptz,
    email text,
    email_norm text COLLATE "C",
    token text COLLATE "C",
    texts text NOT NULL,
    texts_version text NOT NULL,
    ticks text NOT NULL,
    ordered_at timestamptz NOT NULL,
    pay_until timestamptz,
    checkout_session text COLLATE "C",
    pay_url text,
    session_over boolean,
    subscription_id text COLLATE "C",
    customer_id text COLLATE "C",
    invoice_id text COLLATE "C",
    paid_at timestamptz,
    paid_amount integer,
    paid_currency text,
    effective_at timestamptz,
    notice_at timestamptz,
    notice_how text,
    pdf_sha256 text,
    active_at timestamptz,
    ended_at timestamptz,
    end_reason text,
    tries integer NOT NULL DEFAULT 0,
    next_at timestamptz,
    updated_at timestamptz NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS orders_one_pending
    ON orders (user_id, test_mode) WHERE state IN ('open', 'paid');
CREATE UNIQUE INDEX IF NOT EXISTS orders_one_booked
    ON orders (user_id, test_mode) WHERE state = 'booked';
CREATE UNIQUE INDEX IF NOT EXISTS orders_token ON orders (user_id, token);
CREATE INDEX IF NOT EXISTS orders_user ON orders (user_id, ordered_at);
CREATE INDEX IF NOT EXISTS orders_subscription ON orders (subscription_id);
CREATE INDEX IF NOT EXISTS orders_email ON orders (email_norm);
CREATE INDEX IF NOT EXISTS orders_due ON orders (next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS contracts (
    subscription_id text COLLATE "C" PRIMARY KEY,
    user_id text COLLATE "C" NOT NULL,
    order_id text COLLATE "C" NOT NULL,
    test_mode boolean NOT NULL DEFAULT false,
    customer_id text COLLATE "C",
    plan text,
    price_id text,
    amount integer,
    currency text,
    period_start timestamptz,
    period_end timestamptz,
    buyer_name text,
    buyer_email text,
    email_norm text COLLATE "C",
    active_at timestamptz,
    ends_at timestamptz,
    ends_confirmed_at timestamptz,
    ended_at timestamptz,
    end_reason text,
    files_until timestamptz,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS contracts_user ON contracts (user_id);
CREATE INDEX IF NOT EXISTS contracts_email ON contracts (email_norm);
CREATE TABLE IF NOT EXISTS declarations (
    id text COLLATE "C" PRIMARY KEY,
    kind text NOT NULL,
    via text NOT NULL,
    state text COLLATE "C" NOT NULL,
    effect text,
    needs text,
    received_at timestamptz NOT NULL,
    user_id text COLLATE "C",
    order_id text COLLATE "C",
    subscription_id text COLLATE "C",
    test_mode boolean NOT NULL DEFAULT false,
    name text,
    email text,
    lang text,
    cancel_type text,
    reason text,
    wish_day text,
    label text,
    numbers text,
    ends_at timestamptz,
    refund_id text COLLATE "C",
    dedupe_key text COLLATE "C" NOT NULL UNIQUE,
    tries integer NOT NULL DEFAULT 0,
    next_at timestamptz,
    last_error text,
    applied_at timestamptz,
    noticed_at timestamptz,
    handled_at timestamptz,
    handled_by text,
    note text,
    updated_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS declarations_user
    ON declarations (user_id, received_at);
CREATE INDEX IF NOT EXISTS declarations_open ON declarations (received_at)
    WHERE needs IS NOT NULL AND handled_at IS NULL;
CREATE INDEX IF NOT EXISTS declarations_due ON declarations (next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS refunds (
    id text COLLATE "C" PRIMARY KEY,
    order_id text COLLATE "C",
    declaration_id text COLLATE "C",
    user_id text COLLATE "C",
    test_mode boolean NOT NULL DEFAULT false,
    reason text NOT NULL,
    invoice_id text COLLATE "C",
    payment_intent text COLLATE "C",
    amount integer NOT NULL,
    currency text NOT NULL,
    state text COLLATE "C" NOT NULL,
    sent_amount integer,
    stripe_refund text COLLATE "C",
    failure text,
    tries integer NOT NULL DEFAULT 0,
    next_at timestamptz,
    locked_until timestamptz,
    created_at timestamptz NOT NULL,
    settled_at timestamptz,
    updated_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS refunds_order ON refunds (order_id);
CREATE INDEX IF NOT EXISTS refunds_stripe ON refunds (stripe_refund);
CREATE INDEX IF NOT EXISTS refunds_due ON refunds (next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS mails (
    id text COLLATE "C" PRIMARY KEY,
    kind text NOT NULL,
    dedupe_key text COLLATE "C" NOT NULL UNIQUE,
    order_id text COLLATE "C",
    declaration_id text COLLATE "C",
    user_id text COLLATE "C",
    to_addr text NOT NULL,
    subject text NOT NULL,
    body_text text NOT NULL,
    body_html text,
    attachments text,
    state text COLLATE "C" NOT NULL,
    tries integer NOT NULL DEFAULT 0,
    next_at timestamptz,
    locked_until timestamptz,
    last_error text,
    provider_id text,
    created_at timestamptz NOT NULL,
    accepted_at timestamptz,
    updated_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS mails_order ON mails (order_id, kind);
CREATE INDEX IF NOT EXISTS mails_declaration ON mails (declaration_id);
CREATE INDEX IF NOT EXISTS mails_due ON mails (next_at)
    WHERE next_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS documents (
    sha256 text COLLATE "C" PRIMARY KEY,
    filename text NOT NULL,
    content_type text NOT NULL,
    content_b64 text NOT NULL,
    created_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS minute_credits (
    id text COLLATE "C" PRIMARY KEY,
    user_id text COLLATE "C" NOT NULL,
    seconds double precision NOT NULL,
    period text NOT NULL,
    reason text,
    created_by text,
    created_at timestamptz NOT NULL,
    applied_at timestamptz
);
CREATE INDEX IF NOT EXISTS minute_credits_user
    ON minute_credits (user_id, applied_at);
"""

# The jobs whose speculative render is noted as running (spec_running_ids:
# at every start and every hour). An index only: hardly ever a row in it,
# and without it Postgres unpacks every project to answer. Building it
# holds up writes to jobs for as long: 7 s for 17,000 projects.
_SPEC_RUNNING = "data->'spec'->>'status' = 'running'"
_SCHEMA_V8 = f"""
CREATE INDEX IF NOT EXISTS jobs_spec_running ON jobs (id)
    WHERE {_SPEC_RUNNING};
"""

# The projects whose promise isn't noted yet (storage_candidates, every
# hour). As v8: an index only, hardly ever a row in it. Building it holds
# up writes to jobs, not reads, for 0.3 ms a project (1.5 s for 5,000) —
# CONCURRENTLY would hold up the start instead, for as long as a nightly
# backup runs beside it.
_NO_PROMISE = "data->>'promised_until' IS NULL"
_SCHEMA_V9 = f"""
CREATE INDEX IF NOT EXISTS jobs_no_promise ON jobs (id)
    WHERE {_NO_PROMISE};
"""

# What of a booking is Modal's (its monthly limit: costs.modal_month).
# NULL on the rows from before, and on those a container from before writes
# beside this one.
_SCHEMA_V10 = """
ALTER TABLE spend ADD COLUMN IF NOT EXISTS usd_modal double precision;
"""

MIGRATIONS: list[tuple[int, str]] = [
    (1, _SCHEMA_V1),
    (2, _SCHEMA_V2),
    (3, _SCHEMA_V3),
    (4, _SCHEMA_V4),
    (5, _SCHEMA_V5),
    (6, _SCHEMA_V6),
    (7, _SCHEMA_V7),
    (8, _SCHEMA_V8),
    (9, _SCHEMA_V9),
    (10, _SCHEMA_V10),
]

_SCHEMA_MIGRATIONS_DDL = (
    "CREATE TABLE IF NOT EXISTS schema_migrations ("
    "version integer PRIMARY KEY, "
    "applied_at timestamptz NOT NULL DEFAULT now())"
)

# Migrations apply_schema runs again where the database records them
# but lacks what they make (their DDL is all IF NOT EXISTS): tables and
# indexes ("name"), columns ("table.column"). A restored dump of older
# code is such a database: pg_backup.export before phase 2 recorded
# every version the database had, but wrote only the DDL it knew — its
# dump of a v6 database restores as v6 without v6's tables and columns.
_REAPPLY_IF_MISSING: dict[int, tuple[str, ...]] = {
    6: ("beta_emails", "spend", "spend_owner_at", "spend_at", "usage_grant",
        "users.email_verified", "users.email_checked_at",
        "users.last_seen_at", "usage.beta_seconds", "usage.grant_id"),
    7: ("orders", "orders_one_pending", "orders_one_booked", "orders_token",
        "contracts", "declarations", "refunds", "mails", "documents",
        "minute_credits"),
    10: ("spend.usd_modal",),
}


def _lacks(conn: psycopg.Connection, names: tuple[str, ...]) -> bool:
    """Is one of `names` (_REAPPLY_IF_MISSING) missing from the
    database?"""
    relations = [n for n in names if "." not in n]
    columns = [n for n in names if "." in n]
    found = conn.execute(
        "SELECT (SELECT count(*) FROM unnest(%s::text[]) AS r(name) "
        "        WHERE to_regclass(r.name) IS NOT NULL), "
        "       (SELECT count(*) FROM information_schema.columns "
        "        WHERE table_schema = current_schema() "
        "          AND table_name || '.' || column_name = ANY(%s))",
        (relations, columns)).fetchone()
    return (int(found[0]), int(found[1])) != (len(relations), len(columns))


# Data tables, in restore order (backend/pg_backup.py, pg_cutover.py).
TABLES = ("meta", "users", "subscriptions", "usage", "billing_events",
          "jobs", "media_gc", "beta_emails", "spend", "orders", "contracts",
          "declarations", "refunds", "mails", "documents", "minute_credits")

# Column lists (and which are timestamps / booleans / JSON), for copies
# in and out. A SQLite file from before a column (the cutover) gives
# NULL for it.
COLUMNS: dict[str, tuple[str, ...]] = {
    "meta": ("key", "value"),
    "users": ("id", "email", "created_at", "updated_at", "email_verified",
              "email_checked_at", "last_seen_at"),
    "subscriptions": (
        "id", "user_id", "variant_id", "plan", "status", "test_mode",
        "customer_id", "renews_at", "ends_at", "period_start", "portal_url",
        "update_payment_url", "raw_json", "updated_at", "created_at",
        "ls_updated_at"),
    "usage": ("job_id", "user_id", "seconds_billed", "seconds_actual",
              "created_at", "period_start", "refunded", "note",
              "beta_seconds", "grant_id"),
    "billing_events": ("key", "created_at"),
    "jobs": ("id", "owner_id", "status", "plan", "created_at", "updated_at",
             "idempotency_key", "data"),
    "media_gc": ("prefix", "store", "not_before", "attempts", "last_error",
                 "created_at"),
    "beta_emails": ("email_norm", "email", "grant_id", "added_at",
                    "activated_at", "removed_at", "note", "added_by",
                    "user_id", "first_seen_at", "last_seen_at", "updated_at"),
    "spend": ("id", "at", "owner_id", "job_id", "stage", "usd_providers",
              "usd_railway", "test", "usd_modal"),
    # backend/contracts.py COLUMNS says the same (test_schema_v7.py).
    "orders": (
        "id", "user_id", "test_mode", "kind", "state", "plan", "from_plan",
        "price_id", "amount", "currency", "due", "credit", "credit_days",
        "month_days", "carry_minutes", "proration_at", "email", "email_norm",
        "token", "texts", "texts_version", "ticks", "ordered_at",
        "pay_until", "checkout_session", "pay_url", "session_over",
        "subscription_id", "customer_id", "invoice_id", "paid_at",
        "paid_amount", "paid_currency", "effective_at", "notice_at",
        "notice_how", "pdf_sha256", "active_at", "ended_at", "end_reason",
        "tries", "next_at", "updated_at"),
    "contracts": (
        "subscription_id", "user_id", "order_id", "test_mode",
        "customer_id", "plan", "price_id", "amount", "currency",
        "period_start", "period_end", "buyer_name", "buyer_email",
        "email_norm", "active_at", "ends_at", "ends_confirmed_at",
        "ended_at", "end_reason", "files_until", "created_at",
        "updated_at"),
    "declarations": (
        "id", "kind", "via", "state", "effect", "needs", "received_at",
        "user_id", "order_id", "subscription_id", "test_mode", "name",
        "email", "lang", "cancel_type", "reason", "wish_day", "label",
        "numbers", "ends_at", "refund_id", "dedupe_key", "tries", "next_at",
        "last_error", "applied_at", "noticed_at", "handled_at",
        "handled_by", "note", "updated_at"),
    "refunds": (
        "id", "order_id", "declaration_id", "user_id", "test_mode",
        "reason", "invoice_id", "payment_intent", "amount", "currency",
        "state", "sent_amount", "stripe_refund", "failure", "tries",
        "next_at", "locked_until", "created_at", "settled_at",
        "updated_at"),
    "mails": (
        "id", "kind", "dedupe_key", "order_id", "declaration_id", "user_id",
        "to_addr", "subject", "body_text", "body_html", "attachments",
        "state", "tries", "next_at", "locked_until", "last_error",
        "provider_id", "created_at", "accepted_at", "updated_at"),
    "documents": ("sha256", "filename", "content_type", "content_b64",
                  "created_at"),
    "minute_credits": ("id", "user_id", "seconds", "period", "reason",
                       "created_by", "created_at", "applied_at"),
}
TIME_COLUMNS = {"created_at", "updated_at", "renews_at", "ends_at",
                "period_start", "ls_updated_at", "not_before",
                "email_checked_at", "last_seen_at", "added_at",
                "activated_at", "removed_at", "first_seen_at", "at",
                "ordered_at", "pay_until", "proration_at", "paid_at",
                "effective_at", "notice_at", "active_at", "ended_at",
                "next_at", "period_end", "ends_confirmed_at", "files_until",
                "received_at", "applied_at", "noticed_at", "handled_at",
                "locked_until", "settled_at", "accepted_at"}
BOOL_COLUMNS = {"test_mode", "refunded", "email_verified", "test",
                "session_over"}
JSON_COLUMNS = {"raw_json", "data"}
PRIMARY_KEYS = {"meta": "key", "users": "id", "subscriptions": "id",
                "usage": "job_id", "billing_events": "key", "jobs": "id",
                "media_gc": "prefix, store", "beta_emails": "email_norm",
                "spend": "id", "orders": "id",
                "contracts": "subscription_id", "declarations": "id",
                "refunds": "id", "mails": "id", "documents": "sha256",
                "minute_credits": "id"}


def _configure(conn: psycopg.Connection) -> None:
    """Every new pooled connection: JSON comes back as text (parsed where
    needed, like the SQLite blobs), statement_timeout, UTC."""
    conn.adapters.register_loader("jsonb", TextLoader)
    conn.adapters.register_loader("json", TextLoader)
    conn.execute(f"SET statement_timeout = {int(STATEMENT_TIMEOUT_MS)}")
    conn.execute("SET TIME ZONE 'UTC'")
    conn.commit()


class Database:
    """One Postgres database: a connection pool plus schema helpers."""

    def __init__(self, url: str, *, max_size: int | None = None,
                 name: str = "cleo") -> None:
        self.url = url
        self.pool = ConnectionPool(
            url,
            min_size=1,
            max_size=max_size or pool_max(),
            kwargs={"autocommit": False, "prepare_threshold": None,
                    "connect_timeout": CONNECT_TIMEOUT_S,
                    "application_name": "cleo-backend"},
            configure=_configure,
            check=ConnectionPool.check_connection,
            open=False,
            name=name,
            timeout=30.0,
            reconnect_timeout=RECONNECT_TIMEOUT_S,
        )
        try:
            self.pool.open(wait=True, timeout=CONNECT_TIMEOUT_S * 2)
        except BaseException:
            self.pool.close()
            raise

    def connection(self, timeout: float | None = None):
        """`with database.connection() as conn:` — one transaction."""
        return self.pool.connection(timeout=timeout)

    def close(self) -> None:
        self.pool.close()

    def apply_schema(self) -> list[int]:
        """Apply the migrations this database lacks, under an advisory
        lock (one process at a time) — also one it records whose tables
        or columns are missing (_REAPPLY_IF_MISSING). Returns the
        versions applied."""
        applied: list[int] = []
        again: list[int] = []
        with self.connection() as conn:
            conn.execute("SET LOCAL statement_timeout = 0")  # big indexes
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                         ("cleo:schema",))
            conn.execute(_SCHEMA_MIGRATIONS_DDL)
            done = {r[0] for r in conn.execute(
                "SELECT version FROM schema_migrations")}
            for version, sql in MIGRATIONS:
                if version in done:
                    if not (version in _REAPPLY_IF_MISSING and _lacks(
                            conn, _REAPPLY_IF_MISSING[version])):
                        continue
                    again.append(version)
                conn.execute(sql)
                if version not in done:
                    conn.execute("INSERT INTO schema_migrations (version) "
                                 "VALUES (%s)", (version,))
                applied.append(version)
            newest = max(done | set(applied), default=0)
        if newest > MIGRATIONS[-1][0]:
            print(f"[db] WARNING: the database schema (v{newest}) is newer "
                  f"than this code (v{MIGRATIONS[-1][0]})", flush=True)
        for version in again:
            print(f"[db] WARNING: schema v{version} is recorded, but its "
                  "tables or columns are missing (a restored dump of older "
                  "code?): applied it again, what they hold starts empty",
                  flush=True)
        if applied:
            print(f"[db] applied schema migration(s) {applied}", flush=True)
        return applied

    def schema_version(self) -> int:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT max(version) FROM schema_migrations").fetchone()
        return int(row[0] or 0)


# The active database of this process (db.startup → open_database).
_database: Database | None = None
_open_lock = threading.Lock()


def open_database(url: str) -> Database:
    """Open (once per process) the active database and apply the schema
    migrations (db.startup)."""
    global _database
    with _open_lock:
        if _database is None:
            database = Database(url)
            try:
                database.apply_schema()
            except BaseException:
                database.close()
                raise
            _database = database
        return _database


def database() -> Database:
    if _database is None:
        raise RuntimeError("Postgres is not open (backend.db.startup)")
    return _database


def close() -> None:
    global _database
    with _open_lock:
        if _database is not None:
            _database.close()
        _database = None


def job_store() -> "PgJobStore":
    return PgJobStore(database())


def accounts_db() -> "AccountsDB":
    return AccountsDB(database())


# ── conversions ──────────────────────────────────────────────────────


def _dt(value: Any) -> datetime | None:
    """Unix time → timestamptz parameter (0 / None / junk → NULL). The
    one conversion used for every hot column and keyset bound, so equal
    floats always give equal timestamps."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not value or not math.isfinite(value):
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


_SURROGATE = re.compile("[\ud800-\udfff]")
# In json.dumps output (ASCII, lowercase escapes): a high surrogate not
# followed by a low one, or a low one without a high one before it.
_LONE_SURROGATE_ESCAPE = re.compile(
    r"\\ud[89ab][0-9a-f]{2}(?!\\ud[c-f][0-9a-f]{2})"
    r"|(?<!\\ud[89ab][0-9a-f]{2})\\ud[c-f][0-9a-f]{2}")
# A float json.dumps writes with a positive exponent (repr: >= 1e16).
_BIG_FLOAT = re.compile(r"[0-9]e\+[0-9]")


def clean_text(value: str) -> str:
    """A string Postgres can store: NUL characters dropped (text and
    jsonb refuse them), lone UTF-16 surrogates (a half emoji from a
    JSON request, surrogateescape'd bytes) replaced by U+FFFD — neither
    can be encoded for the server. Everything else unchanged."""
    if "\x00" in value:
        value = value.replace("\x00", "")
    if _SURROGATE.search(value):
        # Pairs (if any) are joined, lone halves become U+FFFD.
        value = value.encode("utf-16-le", "surrogatepass").decode(
            "utf-16-le", "replace")
    return value


def _pg_safe(obj: Any, floats: bool = True) -> Any:
    """What jsonb can't hold, made storable: NaN/±Infinity and floats of
    1e16 and more (jsonb would give them back as integers) as
    {"$float": "…"} (turned back into floats by _revive; floats=False
    leaves floats alone), strings and keys through clean_text."""
    if isinstance(obj, float):
        if not floats or (math.isfinite(obj) and abs(obj) < 1e16):
            return obj
        return {"$float": repr(obj)}
    if isinstance(obj, str):
        return clean_text(obj)
    if isinstance(obj, dict):
        return {(clean_text(k) if isinstance(k, str) else k):
                _pg_safe(v, floats) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_pg_safe(v, floats) for v in obj]
    return obj


def _needs_cleaning(text: str) -> bool:
    """json.dumps output (ASCII) with a NUL or a lone surrogate in it."""
    return "\\u0000" in text or (
        "\\ud" in text and _LONE_SURROGATE_ESCAPE.search(text) is not None)


def _revive(d: dict[str, Any]) -> Any:
    if len(d) == 1 and isinstance(d.get("$float"), str):
        try:
            return float(d["$float"])
        except ValueError:
            return d
    return d


def to_json(value: Any) -> str:
    """JSON text jsonb accepts and gives back unchanged (see _pg_safe).
    The common case costs one json.dumps; only text with a NUL, a lone
    surrogate or a big float takes the slow path."""
    try:
        text = json.dumps(value, allow_nan=False)
    except ValueError:  # NaN / Infinity somewhere
        return json.dumps(_pg_safe(value), allow_nan=False)
    if _needs_cleaning(text) or ("e+" in text and _BIG_FLOAT.search(text)):
        return json.dumps(_pg_safe(value), allow_nan=False)
    return text


def from_json(text: str) -> Any:
    if '"$float"' in text:
        return json.loads(text, object_hook=_revive)
    return json.loads(text)


def _nested_json(value: Any) -> str:
    """A structured job field as the SQLite blob stores it: json.dumps
    text (key order, float text and NaN kept), inside jsonb a plain
    string. Only NUL / lone surrogates are cleaned (clean_text)."""
    text = json.dumps(value)
    if _needs_cleaning(text):
        text = json.dumps(_pg_safe(value, floats=False))
    return text


# Structured Job fields stored as nested JSON strings: the SQLite blob's
# _JSON_FIELDS plus the ones SQLite keeps inline (its blob is text, so
# their key order survives there too).
_NESTED_FIELDS = frozenset(_JSON_FIELDS) | {
    "preview_segments", "edited_phrases", "costs", "output_keys"}


def dump_job(job: Job) -> str:
    """The jobs.data text: the SQLite blob's shape (structured fields as
    nested JSON strings — jsonb sorts object keys, and e.g. the order of
    `outputs`, "primary" first, is the order of the download buttons),
    made storable by to_json. load_job reads this and the earlier shape
    with the structured fields as real JSON. Keys the job was read with
    but this code doesn't know (job._extras, a later release's fields)
    are written back exactly as they were stored."""
    d = job_to_dict(job)
    for k in _NESTED_FIELDS:
        if isinstance(d.get(k), (dict, list, tuple)):
            d[k] = _nested_json(d[k])
    return to_json(d)


def load_job(text: str, parts: dict[str, str | None] | None = None) -> Job:
    """`parts`: fields that came apart from the others (PgJobStore.get)."""
    d = from_json(text)
    if not isinstance(d, dict):
        raise ValueError("job data is not a JSON object")
    d.update((k, from_json(v)) for k, v in (parts or {}).items() if v)
    for k in _NESTED_FIELDS - _JSON_FIELDS:  # (job_from_dict does those)
        if isinstance(d.get(k), str):
            d[k] = json.loads(d[k])
    return job_from_dict(d)


def _text(value: Any) -> Any:
    return clean_text(value) if isinstance(value, str) else value


def _is_id(value: Any) -> bool:
    """Can `value` be a job id here? Not with a NUL or a lone surrogate
    (from a URL / ?ids=): psycopg can't send those at all (DataError →
    500), and no stored id has one. Such an id is treated as unknown —
    like SQLite does — not cleaned: "a\\x00b" must not find job "ab"."""
    return isinstance(value, str) and clean_text(value) == value


def _hot(job: Job) -> tuple:
    """(owner_id, status, plan, created_at, updated_at) of the jobs row
    (text as dump_job stores it in data)."""
    return (_text(job.owner_id), _text(job.status), _text(job.plan),
            _dt(job.created_at), _dt(job.updated_at))


# ── job store ────────────────────────────────────────────────────────

# SQL tests for "the job has media keys" (Job.has_media_keys, which the
# boot sweep re-checks per row): a non-empty scalar key or a non-empty
# output_keys (stored as a nested JSON string or as an object).
_KEYED_SQL = [
    *(f"coalesce(data->>'{k}', '') <> ''" for k in (
        "source_key", "mezz_key", "proxy_key", "preview_key", "thumb_key",
        "media_store")),
    "coalesce(data->>'output_keys', '') NOT IN ('', '{}')",
]

_UPDATE_SQL = (
    "UPDATE jobs SET data = %s::jsonb, owner_id = %s, status = %s, "
    "plan = %s, created_at = %s, updated_at = %s WHERE id = %s")


class PgJobStore:
    """backend.jobs.JobStore on Postgres — same methods, safe across
    processes: update() reads the row FOR UPDATE and writes it back in
    one transaction (no lost updates), update_if() is a real
    compare-and-set, modify() runs the caller's check under that row
    lock, create() with an idempotency key is race-free (UNIQUE + ON
    CONFLICT)."""

    # list_by_owner(limit=, before=) is one bounded, index-backed query.
    PAGES_BY_INDEX = True

    def __init__(self, database: Database) -> None:
        self._db = database
        self._tasks: Any = None

    def __repr__(self) -> str:
        return f"<PgJobStore {db.redacted(self._db.url)}>"

    @property
    def tasks(self) -> Any:
        """The task store of this database (backend/pg_tasks.py)."""
        if self._tasks is None:
            from backend import pg_tasks
            self._tasks = pg_tasks.PgTaskStore(self)
        return self._tasks

    def _positions(self, conn: psycopg.Connection | None,
                   job_ids: list[str]) -> dict[str, int]:
        """queue_position of queued jobs from queue_positions (the task
        queue's leader keeps it; the job rows don't carry it with the
        queue on). {} while the queue is off."""
        from backend import taskq
        ids = [i for i in job_ids if _is_id(i)]
        if not ids or not taskq.enabled():
            return {}
        sql = ("SELECT job_id, pos FROM queue_positions WHERE job_id = "
               "ANY(%s) AND pos IS NOT NULL")
        if conn is None:
            with self._db.connection() as c:
                rows = c.execute(sql, (ids,)).fetchall()
        else:
            rows = conn.execute(sql, (ids,)).fetchall()
        return {r[0]: int(r[1]) for r in rows}

    def _with_position(self, job: Job | None) -> Job | None:
        if job is not None:
            pos = self._positions(None, [job.id]).get(job.id)
            if pos is not None:
                job.queue_position = pos
        return job

    def _load(self, job_id: str, text: str, stored: int = 0,
              parts: dict[str, str | None] | None = None) -> Job | None:
        """`stored`: the size of its row (pg_column_size)."""
        try:
            job = load_job(text, parts)
        except Exception as e:
            print(f"[jobstore] deserialize failed for {job_id}: {e}",
                  flush=True)
            return None
        job.read_bytes = stored + len(text) + sum(
            len(part or "") for part in (parts or {}).values())
        return job

    def _jobs(self, sql: str, args: tuple = ()) -> list[Job]:
        with self._db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        out: list[Job] = []
        for row in rows:        # id, data and, where it is asked for, its size
            job = self._load(*row)
            if job is not None:
                out.append(job)
        return out

    def create(
        self,
        input_path: str,
        settings: dict[str, Any],
        job_id: str | None = None,
        idempotency_key: str | None = None,
        **extra: Any,
    ) -> Job:
        job_id = job_id or new_job_id()
        now = time.time()
        job = Job(id=job_id, input_path=input_path, settings=settings,
                  updated_at=now, created_at=now, **extra)
        derive_fields(job)
        idempotency_key = _text(idempotency_key) or None
        args = (job_id, *_hot(job), idempotency_key, dump_job(job))
        insert = ("INSERT INTO jobs (id, owner_id, status, plan, created_at, "
                  "updated_at, idempotency_key, data) "
                  "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)")
        with self._db.connection() as conn:
            if not idempotency_key:
                conn.execute(insert, args)
                return job
            for _ in range(3):
                row = conn.execute(
                    insert + " ON CONFLICT (idempotency_key) DO NOTHING "
                    "RETURNING id", args).fetchone()
                if row is not None:
                    return job
                other = conn.execute(
                    "SELECT id FROM jobs WHERE idempotency_key = %s",
                    (idempotency_key,)).fetchone()
                if other is not None:
                    raise DuplicateKey(other[0])
                # The other job was deleted in between: try again.
        raise DuplicateKey(None)

    def find_by_key(self, key: str, without: Iterable[str] = ()
                    ) -> Job | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT id FROM jobs WHERE idempotency_key = %s",
                (_text(key),)).fetchone()
        return self.get(row[0], without) if row is not None else None

    def get(self, job_id: str, without: Iterable[str] = ()) -> Job | None:
        """backend.jobs.JobStore.get: what is left out stays in the
        database. A field that is read in part comes in a column of its own,
        and the row is unpacked once for all of them (the inner SELECT):
        both are what makes it quick."""
        if not _is_id(job_id):
            return None
        named = [name.partition(".")[::2] for name in without]
        parts = {field: part for field, part in named if part}
        columns = "".join(f", nullif(data->'{field}', 'null') - '{part}'"
                          for field, part in parts.items())
        with self._db.connection() as conn:
            row = conn.execute(
                f"SELECT state, stored, data - %s::text[]{columns} FROM (SELECT "
                # (Every write makes a new version of the row: another
                # transaction, in another place.)
                "md5(xmin::text || ctid::text) AS state, pg_column_size(data) "
                "AS stored, data || '{}' AS data FROM jobs WHERE id = %s "
                "OFFSET 0) AS job",
                ([field for field, _ in named], job_id)).fetchone()
        if row is None:
            return None
        state, stored, data, *rest = row
        job = self._load(job_id, data, stored, dict(zip(parts, rest)))
        if job is not None:
            job.row_state = state
        return self._with_position(job)

    def update(self, job_id: str, **fields_to_update: Any) -> None:
        self._write(job_id, None, fields_to_update)

    def update_if(self, job_id: str, expect_status: str | tuple[str, ...],
                  **fields_to_update: Any) -> bool:
        if isinstance(expect_status, str):
            expect_status = (expect_status,)
        return self._write(job_id, tuple(expect_status),
                           fields_to_update) is not None

    def modify(self, job_id: str,
               fn: Callable[[Job], dict[str, Any] | None]
               ) -> dict[str, Any] | None:
        """backend.jobs.JobStore.modify: fn(job) runs while the row is
        locked (FOR UPDATE), so its check and the write are one step for
        every process."""
        return self._write(job_id, None, fn)

    def end_editing(self, job_id: str,
                    fn: Callable[[Job], dict[str, Any] | None],
                    gc: Iterable[str]) -> dict[str, Any] | None:
        """backend.jobs.JobStore.end_editing: one transaction."""
        entries = gc_clean_entries(gc)
        with self._db.connection() as conn:
            written = self._write_on(conn, job_id, None, fn)
            if written is not None:
                self._gc_insert(conn, entries, None)
                conn.execute("DELETE FROM tasks WHERE job_id = %s AND "
                             "finalized_at IS NOT NULL", (job_id,))
        return written

    def _write(self, job_id: str, expect: tuple[str, ...] | None,
               change: dict[str, Any] | Callable[[Job], Any]
               ) -> dict[str, Any] | None:
        if not _is_id(job_id):
            return None
        with self._db.connection() as conn:
            return self._write_on(conn, job_id, expect, change)

    def _write_on(self, conn: psycopg.Connection, job_id: str,
                  expect: tuple[str, ...] | None,
                  change: dict[str, Any] | Callable[[Job], Any]
                  ) -> dict[str, Any] | None:
        """_write inside the caller's transaction `conn` (the task store
        writes a job and its task in one)."""
        if not _is_id(job_id):
            return None
        if expect is None:
            row = conn.execute(
                "SELECT data, pg_column_size(data) FROM jobs WHERE id = %s "
                "FOR UPDATE", (job_id,)).fetchone()
        else:
            row = conn.execute(
                "SELECT data, pg_column_size(data) FROM jobs WHERE id = %s "
                "AND status = ANY(%s) FOR UPDATE",
                (job_id, list(expect))).fetchone()
        if row is None:
            return None
        try:
            job = load_job(row[0])
        except Exception:
            return None
        job.read_bytes = row[1] + len(row[0])
        if expect is not None and job.status not in expect:
            return None
        fields_to_update = change(job) if callable(change) else change
        if fields_to_update is None or editing_closed(job, fields_to_update):
            return None
        before = job.updated_at
        for k, v in fields_to_update.items():
            setattr(job, k, v)
        if "updated_at" not in fields_to_update:
            job.updated_at = time.time()
        derive_fields(job, fields_to_update, before)
        conn.execute(_UPDATE_SQL, (dump_job(job), *_hot(job), job_id))
        return fields_to_update

    def patch_status(self, job_id: str, expect: str | tuple[str, ...],
                     **fields_to_update: Any) -> bool:
        """A progress write: the scalar fields (message, progress, …)
        merged into the row (data || patch) while its status is
        `expect` — no read-modify-write of the whole job, so it can't
        undo another process's write, and never after a terminal
        status. Not for segments / settings: nothing is derived here
        (jobs.derive_fields runs on the full writes)."""
        if not _is_id(job_id):
            return False
        if isinstance(expect, str):
            expect = (expect,)
        now = time.time()
        patch = {**fields_to_update, "updated_at": now}
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE jobs SET data = data || %s::jsonb, updated_at = %s "
                "WHERE id = %s AND status = ANY(%s)",
                (to_json(patch), _dt(now), job_id, list(expect)))
            return cur.rowcount == 1

    def status_many(self, job_ids: list[str]) -> dict[str, dict[str, Any]]:
        ids = list(dict.fromkeys(i for i in job_ids if i and _is_id(i)))
        if not ids:
            return {}
        with self._db.connection() as conn:
            rows = conn.execute(
                # (jsonb_each copies every field: the big ones go before.)
                "SELECT id, (SELECT jsonb_object_agg(key, value) "
                "FROM jsonb_each(data - %s::text[]) WHERE key = ANY(%s)), "
                "pg_column_size(data) FROM jobs WHERE id = ANY(%s)",
                (list(jobs.SUMMARY_DROP), list(_STATUS_FIELDS),
                 ids)).fetchall()
        defaults = status_defaults()
        out: dict[str, dict[str, Any]] = {}
        for job_id, text, stored in rows:
            try:
                d = from_json(text) if text else {}
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            out[job_id] = {k: d.get(k, defaults.get(k)) for k in _STATUS_FIELDS}
            out[job_id].update(id=job_id, read_bytes=stored + len(text or ""))
        for job_id, pos in self._positions(None, list(out)).items():
            out[job_id]["queue_position"] = pos
        return out

    def ping(self) -> None:
        with self._db.connection(timeout=2.0) as conn:
            conn.execute("SELECT 1").fetchone()

    def claim(self, job_id: str, owner_id: str) -> str | None:
        if not _is_id(job_id):
            return None
        with self._db.connection() as conn:
            owner_id = clean_text(owner_id)
            conn.execute(
                "UPDATE jobs SET owner_id = %s, "
                "data = jsonb_set(data, '{owner_id}', to_jsonb(%s::text)) "
                "WHERE id = %s AND owner_id IS NULL",
                (owner_id, owner_id, job_id))
            row = conn.execute("SELECT owner_id FROM jobs WHERE id = %s",
                               (job_id,)).fetchone()
        return row[0] if row is not None else None

    def delete(self, job_id: str, gc: Iterable[str] = (),
               not_before: float | None = None,
               gc_store: str | None = None,
               check: Callable[[Job], bool] | None = None) -> bool:
        """Delete the job row; with `gc`, queue those media prefixes /
        keys (in `gc_store`, the job's) in media_gc in the same
        transaction. `check` as in backend.jobs.JobStore.delete: asked on
        the locked row, so nothing changes the job before it goes."""
        entries = gc_clean_entries(gc)
        with self._db.connection() as conn:
            if check is not None:
                row = conn.execute(
                    "SELECT data FROM jobs WHERE id = %s FOR UPDATE",
                    (job_id,)).fetchone() if _is_id(job_id) else None
                job = self._load(job_id, row[0]) if row is not None else None
                if job is None or not check(job):
                    return False
            if _is_id(job_id):
                # Its tasks go with it (ON DELETE CASCADE): a worker still
                # running one is fenced out on its next heartbeat.
                conn.execute("DELETE FROM jobs WHERE id = %s", (job_id,))
                conn.execute("DELETE FROM queue_positions WHERE job_id = %s",
                             (job_id,))
            self._gc_insert(conn, entries, not_before, gc_store)
        return True

    def row_bytes(self, job_id: str) -> int:
        """backend.jobs.JobStore.row_bytes: as it is stored."""
        if not _is_id(job_id):
            return 0
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT pg_column_size(data) FROM jobs WHERE id = %s",
                (job_id,)).fetchone()
        return int(row[0] or 0) if row is not None else 0

    def exists(self, job_id: str) -> bool:
        """Is there a row for `job_id` — readable or not (the orphan
        sweep: a row get() can't parse still owns its media)."""
        if not _is_id(job_id):
            return False
        with self._db.connection() as conn:
            return conn.execute("SELECT 1 FROM jobs WHERE id = %s",
                                (job_id,)).fetchone() is not None

    # ── media_gc (backend.jobs.JobStore has the same methods) ──

    @staticmethod
    def _gc_insert(conn: psycopg.Connection, entries: list[str],
                   not_before: float | None,
                   store: str | None = None) -> None:
        when = _dt(time.time() if not_before is None else not_before)
        for entry in entries:
            conn.execute(
                "INSERT INTO media_gc (prefix, store, not_before) "
                "VALUES (%s, %s, %s) "
                "ON CONFLICT (prefix, store) DO UPDATE SET not_before = "
                "least(media_gc.not_before, EXCLUDED.not_before)",
                (clean_text(entry), gc_store(store), when))

    def gc_add(self, entries: Iterable[str],
               not_before: float | None = None,
               store: str | None = None) -> None:
        entries = gc_clean_entries(entries)
        if not entries:
            return
        with self._db.connection() as conn:
            self._gc_insert(conn, entries, not_before, store)

    _GC_COLS = "prefix, store, not_before, attempts, last_error, created_at"

    def _gc_rows(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [{"prefix": r[0], "store": r[1] or None,
                 "not_before": r[2].timestamp(),
                 "attempts": r[3], "last_error": r[4],
                 "created_at": r[5].timestamp() if r[5] else None}
                for r in rows]

    def gc_due(self, now: float | None = None,
               limit: int = 200) -> list[dict[str, Any]]:
        return self._gc_rows(
            f"SELECT {self._GC_COLS} "
            "FROM media_gc WHERE not_before <= %s ORDER BY not_before "
            "LIMIT %s", (_dt(time.time() if now is None else now),
                         int(limit)))

    def gc_all(self) -> list[dict[str, Any]]:
        return self._gc_rows(
            f"SELECT {self._GC_COLS} FROM media_gc ORDER BY not_before")

    def gc_done(self, prefix: str, store: str | None = None) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "DELETE FROM media_gc WHERE prefix = %s AND store = %s",
                (clean_text(prefix), gc_store(store)))

    def gc_failed(self, prefix: str, error: str,
                  store: str | None = None,
                  now: float | None = None) -> int:
        """attempts + 1, the error, the next try pushed back
        (jobs.gc_backoff_s); returns the new attempt count."""
        now = time.time() if now is None else now
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT attempts FROM media_gc WHERE prefix = %s AND "
                "store = %s FOR UPDATE",
                (clean_text(prefix), gc_store(store))).fetchone()
            if row is None:
                return 0
            attempts = int(row[0]) + 1
            conn.execute(
                "UPDATE media_gc SET attempts = %s, last_error = %s, "
                "not_before = %s WHERE prefix = %s AND store = %s",
                (attempts, clean_text(error)[:2000],
                 _dt(now + gc_backoff_s(attempts)),
                 clean_text(prefix), gc_store(store)))
        return attempts

    def _truncate_gc_for_tests(self) -> None:
        with self._db.connection() as conn:
            conn.execute("TRUNCATE media_gc")

    # ── job_events (backend.jobs.JobStore has the same methods) ──

    def record_event(self, kind: str, job_id: str | None,
                     data: dict[str, Any] | None = None,
                     at: float | None = None) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO job_events (at, kind, job_id, data) "
                "VALUES (%s, %s, %s, %s::jsonb)",
                (_dt(time.time() if at is None else at), clean_text(kind),
                 clean_text(job_id) if job_id else None,
                 to_json(data or {})))

    def events(self, since: float, kinds: Iterable[str] | None = None,
               limit: int = 200_000, newest: bool = False,
               job_id: str | None = None) -> list[dict[str, Any]]:
        from backend.jobs import event_row
        kinds = list(kinds or ())
        sql = ("SELECT extract(epoch FROM at), kind, job_id, data "
               "FROM job_events WHERE at >= %s")
        args: list[Any] = [_dt(since)
                           or datetime.fromtimestamp(0, tz=timezone.utc)]
        if kinds:
            sql += " AND kind = ANY(%s)"
            args.append(kinds)
        if job_id is not None:
            sql += " AND job_id = %s"
            args.append(clean_text(job_id))
        sql += (" ORDER BY at DESC, id DESC LIMIT %s" if newest
                else " ORDER BY at, id LIMIT %s")
        args.append(int(limit))
        with self._db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [event_row(float(r[0]), r[1], r[2], r[3]) for r in rows]

    def event_counts(self, since: float, kind: str,
                     field: str) -> dict[str, int]:
        from backend.jobs import event_field
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT data->>%s AS v, COUNT(*) FROM job_events "
                "WHERE kind = %s AND at >= %s GROUP BY v",
                (event_field(field), kind,
                 _dt(since) or datetime.fromtimestamp(0, tz=timezone.utc))
            ).fetchall()
        return {str(r[0]): int(r[1]) for r in rows}

    def prune_events(self, before: float) -> int:
        with self._db.connection() as conn:
            n = conn.execute("DELETE FROM job_events WHERE at < %s",
                             (_dt(before),)).rowcount
            n += conn.execute("DELETE FROM spend WHERE at < %s",
                              (_dt(before),)).rowcount
            return n

    def _truncate_events_for_tests(self) -> None:
        with self._db.connection() as conn:
            conn.execute("TRUNCATE job_events")

    # ── spend (backend.jobs.JobStore has the same methods) ──

    def record_spend(self, row: dict[str, Any]) -> str:
        from backend.jobs import spend_values
        (row_id, at, owner_id, job_id, stage, providers, railway,
         test, modal) = spend_values(row)
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO spend (id, at, owner_id, job_id, stage, "
                "usd_providers, usd_railway, test, usd_modal) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (clean_text(row_id),
                 _dt(at) or datetime.fromtimestamp(0, tz=timezone.utc),
                 _text(owner_id), _text(job_id), clean_text(stage),
                 providers, railway, test, modal))
        return row_id

    def spend_rows(self, since: float, owner_id: str | None = None,
                   include_tests: bool = False,
                   limit: int | None = None,
                   owner_ids: Iterable[str] | None = None
                   ) -> list[dict[str, Any]]:
        from backend.jobs import spend_row
        sql = ("SELECT id, extract(epoch FROM at), owner_id, job_id, "
               "stage, usd_providers, usd_railway, test FROM spend "
               "WHERE at >= %s")
        args: list[Any] = [_dt(since)
                           or datetime.fromtimestamp(0, tz=timezone.utc)]
        if owner_id is not None:
            if not _is_id(owner_id):
                return []
            sql += " AND owner_id = %s"
            args.append(owner_id)
        if owner_ids is not None:
            wanted = sorted({o for o in owner_ids if o and _is_id(o)})
            if not wanted:
                return []
            sql += " AND owner_id = ANY(%s)"
            args.append(wanted)
        if not include_tests:
            sql += " AND NOT test"
        sql += " ORDER BY at, id"
        if limit is not None:
            sql += " LIMIT %s"
            args.append(max(0, int(limit)))
        with self._db.connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [spend_row(r[0], float(r[1]), *r[2:]) for r in rows]

    def spend_sum(self, since: float, exclude_owner_ids: Iterable[str] = (),
                  include_tests: bool = False) -> float:
        sql = ("SELECT COALESCE(SUM(usd_providers), 0) FROM spend "
               "WHERE at >= %s")
        args: list[Any] = [_dt(since)
                           or datetime.fromtimestamp(0, tz=timezone.utc)]
        skip = sorted({clean_text(o) for o in exclude_owner_ids if o})
        if skip:
            # (NOT IN / <> ALL alone would drop the anonymous rows too.)
            sql += " AND (owner_id IS NULL OR owner_id <> ALL(%s))"
            args.append(skip)
        if not include_tests:
            sql += " AND NOT test"
        with self._db.connection() as conn:
            row = conn.execute(sql, args).fetchone()
        return float(row[0] or 0.0)

    def modal_sum(self, since: float) -> float:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT SUM(COALESCE(usd_modal, usd_providers)) FROM spend "
                "WHERE at >= %s",
                (_dt(since) or datetime.fromtimestamp(0, tz=timezone.utc),)
            ).fetchone()
        return float(row[0] or 0.0)

    def spend_move(self, owner_id: str, to: str | None) -> int:
        with self._db.connection() as conn:
            return conn.execute(
                "UPDATE spend SET owner_id = %s, job_id = NULL WHERE "
                "owner_id = %s", (_text(to), _text(owner_id))).rowcount

    def spend_unname(self, prefix: str, before: float) -> int:
        with self._db.connection() as conn:
            return conn.execute(
                "UPDATE spend SET owner_id = NULL WHERE owner_id LIKE %s "
                "AND at < %s", (prefix + "%", _dt(before))).rowcount

    def _truncate_spend_for_tests(self) -> None:
        with self._db.connection() as conn:
            conn.execute("TRUNCATE spend")

    # ── through many projects (backend.jobs.JobStore has the same) ──

    def _ids(self, sql: str, args: Iterable[Any] = ()) -> list[str]:
        with self._db.connection() as conn:
            return [r[0] for r in conn.execute(sql, tuple(args)).fetchall()]

    def _by_id(self, ids: Iterable[str]) -> Iterator[Job]:
        """Those jobs whole, each read when its turn comes."""
        for job_id in ids:
            yield from self._jobs("SELECT id, data FROM jobs WHERE id = %s",
                                  (job_id,))

    def each(self, *statuses: str,
             error: str | None = None) -> Iterator[Job]:
        for job in self._by_id(self.job_ids(*statuses, error=error)):
            if ((not statuses or job.status in statuses)
                    and (error is None or job.error == error)):
                yield job

    def job_ids(self, *statuses: str, error: str | None = None) -> list[str]:
        sql = "SELECT id FROM jobs WHERE true"
        args: list[Any] = []
        if statuses:
            sql += " AND status = ANY(%s)"
            args.append(list(statuses))
        if error is not None:
            sql += " AND data->>'error' = %s"
            args.append(error)
        return self._ids(sql, args)

    def scan(self) -> Iterator[Job]:
        """backend.jobs.JobStore.scan, by id, jobs.SCAN_ROWS a query. (A
        row that holds no object can't be read, but doesn't end it.)"""
        last, rows = "", None
        while rows is None or len(rows) == jobs.SCAN_ROWS:
            with self._db.connection() as conn:
                rows = conn.execute(
                    "SELECT id, CASE jsonb_typeof(data) WHEN 'object' THEN "
                    "data - %s::text[] END FROM jobs WHERE id > %s "
                    "ORDER BY id LIMIT %s",
                    (list(jobs.SCAN_DROP), last, jobs.SCAN_ROWS)).fetchall()
            for last, text in rows:
                job = self._load(last, text)
                if job is not None:
                    yield job

    def spec_running_ids(self) -> list[str]:
        return self._ids(f"SELECT id FROM jobs WHERE {_SPEC_RUNNING}")

    def count_by_owner(self, owner_ids: Iterable[str]) -> dict[str, int]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT owner_id, count(*) FROM jobs WHERE owner_id = ANY(%s) "
                "GROUP BY owner_id",
                ([o for o in owner_ids if _is_id(o)],)).fetchall()
        return {r[0]: int(r[1]) for r in rows}

    def list_all(self) -> list[Job]:
        return list(self.each())

    def list_by_owner(self, owner_id: str, limit: int | None = None,
                      before: tuple[float, str] | None = None,
                      summary: bool = False) -> list[Job]:
        """Index (owner_id, created_at desc): newest first, legacy jobs
        without created_at last; `before` = (created_at, id) of the last
        job of the previous page. summary=True leaves the big editor
        fields out (they stay at their defaults) — enough for GET /jobs."""
        data = "data - %s::text[]" if summary else "data"
        sql = (f"SELECT id, {data}, pg_column_size(data) FROM jobs "
               "WHERE owner_id = %s")
        args: list[Any] = [list(jobs.SUMMARY_DROP)] if summary else []
        args.append(owner_id)
        if before is not None:
            bound = _dt(before[0])
            if bound is None:
                sql += " AND created_at IS NULL AND id < %s"
                args.append(before[1])
            else:
                sql += (" AND ((created_at, id) < (%s, %s) "
                        "OR created_at IS NULL)")
                args += [bound, before[1]]
        sql += " ORDER BY created_at DESC NULLS LAST, id DESC"
        if limit is not None:
            sql += " LIMIT %s"
            args.append(int(limit))
        rows = self._jobs(sql, tuple(args))
        running = [j.id for j in rows if j.status in RUNNING_STATUSES]
        if running:
            positions = self._positions(None, running)
            for job in rows:
                if job.id in positions:
                    job.queue_position = positions[job.id]
        return rows

    def list_by_status(self, *statuses: str,
                       error: str | None = None) -> list[Job]:
        return list(self.each(*statuses, error=error))

    def retention_candidates(self, before: float | None) -> Iterator[Job]:
        sql = ("SELECT id FROM jobs WHERE status <> ALL(%s) "
               "AND (updated_at IS NULL")
        args: list[Any] = [list(RUNNING_STATUSES)]
        bound = _dt(before) if before is not None else None
        if bound is not None:
            sql += " OR updated_at < %s"
            args.append(bound)
        return self._by_id(self._ids(sql + ")", args))

    def storage_candidates(self, before: float) -> list[str]:
        # Two questions: the first from the columns, the second from its
        # index. As one, Postgres unpacks every young project for it, at
        # 0.5 ms each, and stops at 15 s (STATEMENT_TIMEOUT_MS).
        idle = "SELECT id FROM jobs WHERE status <> ALL(%s) AND "
        running = list(RUNNING_STATUSES)
        return self._ids(
            f"{idle}(created_at IS NULL OR created_at < %s) "
            f"UNION {idle}{_NO_PROMISE}", (running, _dt(before), running))

    def input_paths(self) -> set[str]:
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT data->>'input_path' FROM jobs "
                "WHERE data->>'input_path' IS NOT NULL").fetchall()
        return {r[0] for r in rows if r[0]}

    def mark_stuck_as_error(
        self,
        message: str = "Processing was interrupted. "
                       "Please upload the video again.",
        exports_idle_s: float = 0.0,
    ) -> int:
        """backend.jobs.JobStore.mark_stuck_as_error with indexed queries
        (running jobs via the partial status index; review jobs by their
        normalized_path only)."""
        marked = 0
        for job in self.each(*RUNNING_STATUSES):
            if still_exporting(job, exports_idle_s):
                continue
            src_ok = job.has_mezz()
            if src_ok and job.segments:
                fields_ = dict(status="awaiting_review", progress=100.0,
                               message="render_failed",
                               error="container_restart",
                               error_code="render_failed",
                               queue_position=None)
            else:
                fields_ = dict(status="error", message=message,
                               error="container_restart",
                               error_code="processing_interrupted",
                               progress=0.0, queue_position=None)
            if self.update_if(job.id, job.status, **fields_):
                marked += 1
        # A job with media keys (a later release's) is intact even
        # without local files.
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT id, data->>'normalized_path' FROM jobs "
                "WHERE status = 'awaiting_review' AND NOT ("
                + " OR ".join(_KEYED_SQL) + ")").fetchall()
        for job_id, normalized in rows:
            if normalized and Path(normalized).exists():
                continue
            job = self.get(job_id)
            if job is None or job.has_media_keys():
                continue
            # Files are gone (old /tmp storage) — can't be edited.
            if self.update_if(job_id, "awaiting_review", status="error",
                              error="files_expired",
                              error_code="media_expired",
                              message="This project's files have expired. "
                                      "Please upload the video again."):
                marked += 1
        return marked

    def _truncate_for_tests(self) -> None:
        with self._db.connection() as conn:
            conn.execute("TRUNCATE jobs, tasks, provider_state, "
                         "queue_positions")


# ── accounts adapter ─────────────────────────────────────────────────


@lru_cache(maxsize=512)
def portable_sql(sql: str) -> str:
    """backend.accounts' SQL for psycopg: `?` → %s, literal % → %%
    (quoted strings left alone)."""
    out: list[str] = []
    quote: str | None = None
    for ch in sql:
        if quote:
            if ch == quote:
                quote = None
            out.append("%%" if ch == "%" else ch)
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "?":
            out.append("%s")
        elif ch == "%":
            out.append("%%")
        else:
            out.append(ch)
    return "".join(out)


def _param(value: Any) -> Any:
    """db.Epoch → timestamptz (0 stays 1970-01-01, it round-trips as 0.0);
    db.JsonText → JSON jsonb accepts (to_json; text that isn't JSON is
    kept as a JSON string, like the cutover does); other text through
    clean_text (NUL / lone surrogates can't be sent to the server at
    all — SQLite stores them); everything else as is."""
    if isinstance(value, db.Epoch):
        if not value:
            return datetime.fromtimestamp(0, tz=timezone.utc)
        return _dt(value)
    if isinstance(value, db.JsonText):
        try:
            return to_json(json.loads(value))
        except (TypeError, ValueError):
            return json.dumps(clean_text(str(value)))
    if isinstance(value, str):
        return clean_text(value)
    return value


def _params(args: Any) -> tuple:
    return tuple(_param(v) for v in (args or ()))


def _epoch_dict_row(cursor: psycopg.Cursor):
    """Rows as dicts (like sqlite3.Row by name), timestamptz as floats."""
    desc = cursor.description
    if desc is None:
        return lambda values: None
    names = [d.name for d in desc]

    def make(values: Any) -> dict[str, Any]:
        return {n: (v.timestamp() if isinstance(v, datetime) else v)
                for n, v in zip(names, values)}
    return make


class _Tx:
    """One accounts transaction (what _tx hands to its fn): execute() with
    ? placeholders, lock() for an extra advisory lock."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def execute(self, sql: str, args: Any = ()) -> psycopg.Cursor:
        cur = self._conn.cursor(row_factory=_epoch_dict_row)
        cur.execute(portable_sql(sql), _params(args))
        return cur

    def lock(self, key: str) -> None:
        self._conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                           (key,))


class _Result:
    """Buffered result of AccountsDB.execute (connection already back in
    the pool)."""

    def __init__(self, rows: list[dict[str, Any]], rowcount: int) -> None:
        self._rows = rows
        self.rowcount = rowcount

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class AccountsDB:
    """backend.accounts' database on Postgres (the SQLite path uses a
    sqlite3 connection with the same execute() interface)."""
    backend = "postgres"

    def __init__(self, database: Database) -> None:
        self._db = database

    @contextmanager
    def transaction(self, lock_key: str | None = None) -> Iterator[_Tx]:
        """BEGIN (+ pg_advisory_xact_lock(hashtext(lock_key))) … COMMIT;
        rolled back if the block raises."""
        with self._db.connection() as conn:
            tx = _Tx(conn)
            if lock_key:
                tx.lock(lock_key)
            yield tx

    def read(self, sql: str, args: Any = ()) -> list[dict[str, Any]]:
        with self._db.connection() as conn:
            return _Tx(conn).execute(sql, args).fetchall()

    def execute(self, sql: str, args: Any = ()) -> _Result:
        """One statement in its own transaction (reads, one-off fixes)."""
        with self._db.connection() as conn:
            cur = _Tx(conn).execute(sql, args)
            rows = cur.fetchall() if cur.description else []
            return _Result(rows, cur.rowcount)

    def truncate_for_tests(self) -> None:
        with self._db.connection() as conn:
            conn.execute("TRUNCATE meta, users, subscriptions, usage, "
                         "billing_events, beta_emails, orders, contracts, "
                         "declarations, refunds, mails, documents, "
                         "minute_credits")
