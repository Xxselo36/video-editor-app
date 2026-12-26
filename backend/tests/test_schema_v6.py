"""Schema v6 (phase 2, WP0a): what the closed beta stores.

SQLite has no schema version: a file from before v6 gains the new
columns (users.email_verified / email_checked_at / last_seen_at,
usage.beta_seconds / grant_id), the usage_grant index and the
beta_emails / spend tables when it is opened — once (the second open
changes nothing), and a column another process added meanwhile is no
error. A new file has the same shape. Postgres records migration 6 once
on top of a v5 database and keeps its rows; code from before v6 only
warns on a v6 database (the rollback path). The backup / cutover
metadata (backend/pg.py TABLES, COLUMNS, …) matches the real tables of
both databases. Runs in both suite modes on files and databases of its
own.
"""
from __future__ import annotations

import sqlite3

import pytest

from backend import accounts, db, jobs

# backend/accounts.py _SCHEMA as production (a4cd279) has it: the
# accounts tables of a file from before v6.
_PRE_V6_ACCOUNTS = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT,
    created_at REAL,
    updated_at REAL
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
    note TEXT
);
CREATE INDEX IF NOT EXISTS usage_user ON usage(user_id, created_at);
CREATE TABLE IF NOT EXISTS billing_events (
    key TEXT PRIMARY KEY,
    created_at REAL
);
"""

NEW_USER_COLUMNS = [("email_verified", "INTEGER"),
                    ("email_checked_at", "REAL"), ("last_seen_at", "REAL")]
NEW_USAGE_COLUMNS = [("beta_seconds", "REAL"), ("grant_id", "TEXT")]
BETA_COLUMNS = ["email_norm", "email", "grant_id", "added_at",
                "activated_at", "removed_at", "note", "added_by", "user_id",
                "first_seen_at", "last_seen_at", "updated_at"]
SPEND_COLUMNS = ["id", "at", "owner_id", "job_id", "stage", "usd_providers",
                 "usd_railway", "test", "usd_modal"]


def _cols(conn, table: str) -> list[tuple[str, str]]:
    return [(r[1], r[2]) for r in conn.execute(f"PRAGMA table_info({table})")]


def _names(conn, table: str) -> list[str]:
    return [name for name, _ in _cols(conn, table)]


def _indexes(conn, table: str) -> dict[str, list[str]]:
    return {r[1]: [c[2] for c in conn.execute(f"PRAGMA index_info({r[1]})")]
            for r in conn.execute(f"PRAGMA index_list({table})")}


@pytest.fixture
def accounts_on(monkeypatch):
    """open(path): backend.accounts on that SQLite file, whatever
    CLEO_TEST_DB says (the suite's connection comes back afterwards)."""
    opened: list[sqlite3.Connection] = []

    def _open(path) -> sqlite3.Connection:
        monkeypatch.setenv("CLEO_JOB_DB", str(path))
        monkeypatch.setattr(accounts, "_conn", None)
        monkeypatch.setattr(db, "active", lambda: "sqlite")
        conn = accounts._db()
        opened.append(conn)
        return conn
    yield _open
    for conn in opened:
        conn.close()


def _old_accounts_file(path) -> None:
    raw = sqlite3.connect(str(path))
    raw.executescript(_PRE_V6_ACCOUNTS)
    raw.execute("INSERT INTO users (id, email, created_at, updated_at) "
                "VALUES ('user_a', 'person@example.com', 1.5, 2.5)")
    raw.execute("INSERT INTO usage (job_id, user_id, seconds_billed, "
                "created_at, refunded) VALUES ('j1', 'user_a', 60, 3.0, 0)")
    raw.commit()
    raw.close()


# ── SQLite: accounts ─────────────────────────────────────────────────

def test_an_old_accounts_file_gains_the_v6_columns_once(tmp_path, accounts_on,
                                                        capsys):
    path = tmp_path / "old.db"
    _old_accounts_file(path)
    conn = accounts_on(path)
    assert capsys.readouterr().out.count("[accounts] SQLite schema: added "
                                         "users.email_verified, "
                                         "users.email_checked_at, "
                                         "users.last_seen_at, "
                                         "usage.beta_seconds, "
                                         "usage.grant_id") == 1
    assert _cols(conn, "users")[-3:] == NEW_USER_COLUMNS
    assert _cols(conn, "usage")[-2:] == NEW_USAGE_COLUMNS
    assert _indexes(conn, "usage")["usage_grant"] == ["grant_id", "created_at"]
    assert _names(conn, "beta_emails") == BETA_COLUMNS
    # The rows are kept; what they lack reads as nothing / 0.
    user = accounts.get_user("user_a")
    assert (user["email"], user["created_at"]) == ("person@example.com", 1.5)
    assert user["email_verified"] is None and user["last_seen_at"] is None
    usage = accounts.get_usage("j1")
    assert usage["beta_seconds"] == 0.0 and usage["grant_id"] is None
    assert accounts.used_seconds("user_a", 0) == 60.0
    # The second open has nothing left to do.
    assert accounts._migrate_sqlite(conn) == []
    again = accounts_on(path)
    assert capsys.readouterr().out == ""
    assert _cols(again, "users")[-3:] == NEW_USER_COLUMNS


def test_a_new_file_has_the_same_shape_as_a_migrated_one(tmp_path,
                                                         accounts_on,
                                                         capsys):
    _old_accounts_file(tmp_path / "old.db")
    migrated = accounts_on(tmp_path / "old.db")
    capsys.readouterr()
    fresh = accounts_on(tmp_path / "new.db")
    # _SCHEMA alone makes the whole shape: a new file has nothing to add.
    assert "[accounts] SQLite schema" not in capsys.readouterr().out
    for table in ("meta", "users", "subscriptions", "usage",
                  "billing_events", "beta_emails"):
        assert _cols(fresh, table) == _cols(migrated, table), table
        assert _indexes(fresh, table) == _indexes(migrated, table), table
    assert accounts._migrate_sqlite(fresh) == []


class _LookedBefore:
    """A connection whose PRAGMA table_info answers from before another
    process added a column (the two looked at the same time)."""

    def __init__(self, conn, stale: dict[str, list]) -> None:
        self.conn = conn
        self.stale = stale

    def execute(self, sql, *args):
        for table, rows in self.stale.items():
            if sql == f"PRAGMA table_info({table})":
                return iter(rows)
        return self.conn.execute(sql, *args)


def test_a_column_another_process_just_added_is_no_error(tmp_path):
    path = tmp_path / "old.db"
    _old_accounts_file(path)
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        seen = {t: conn.execute(f"PRAGMA table_info({t})").fetchall()
                for t in ("users", "usage")}
        # The other process: one column of each table, after we looked.
        conn.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER")
        conn.execute("ALTER TABLE usage ADD COLUMN beta_seconds REAL")
        added = accounts._migrate_sqlite(_LookedBefore(conn, seen))
        assert added == ["users.email_checked_at", "users.last_seen_at",
                         "usage.grant_id"]
        assert _cols(conn, "users")[-3:] == NEW_USER_COLUMNS
        assert _cols(conn, "usage")[-2:] == NEW_USAGE_COLUMNS
        assert "usage_grant" in _indexes(conn, "usage")
    finally:
        conn.close()


def test_other_alter_errors_are_not_swallowed(tmp_path):
    path = tmp_path / "old.db"
    _old_accounts_file(path)
    conn = sqlite3.connect(str(path), isolation_level=None)

    class Locked:
        def execute(self, sql, *args):
            if sql.startswith("ALTER TABLE"):
                raise sqlite3.OperationalError("database is locked")
            return conn.execute(sql, *args)
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            accounts._migrate_sqlite(Locked())
    finally:
        conn.close()


# ── SQLite: the job store's spend ledger ─────────────────────────────

def test_an_old_jobs_file_gains_the_spend_table(tmp_path, monkeypatch):
    path = tmp_path / "jobs.db"
    monkeypatch.setenv("CLEO_JOB_DB", str(path))
    st = jobs.JobStore()
    st.record_event("render_done", "j1", {"wall_s": 1})
    st._conn.execute("DROP TABLE spend")          # as before v6
    st._conn.commit()
    st._conn.close()
    st = jobs.JobStore()
    try:
        assert _names(st._conn, "spend") == SPEND_COLUMNS
        assert _indexes(st._conn, "spend") == {
            "spend_owner_at": ["owner_id", "at"], "spend_at": ["at"],
            "sqlite_autoindex_spend_1": ["id"]}
        assert [e["job_id"] for e in st.events(0)] == ["j1"]
        st.record_spend({"id": "s1", "stage": "render", "at": 5.0})
    finally:
        st._conn.close()
    st = jobs.JobStore()                           # opening again: no-op
    try:
        assert [r["id"] for r in st.spend_rows(0)] == ["s1"]
    finally:
        st._conn.close()


def test_the_cutover_metadata_matches_the_sqlite_tables(tmp_path,
                                                       accounts_on,
                                                       monkeypatch):
    """backend/pg.py COLUMNS is what the cutover copies from a SQLite
    file: every column a new file has, nothing it lacks."""
    pg = pytest.importorskip("backend.pg")
    conn = accounts_on(tmp_path / "new.db")
    st = jobs.JobStore()                  # the same file (CLEO_JOB_DB)
    try:
        for table in pg.TABLES:
            if table == "jobs":           # a JSON blob in SQLite
                continue
            src = conn if table in ("meta", "users", "subscriptions",
                                    "usage", "billing_events",
                                    "beta_emails") else st._conn
            assert set(_names(src, table)) == set(pg.COLUMNS[table]), table
    finally:
        st._conn.close()


# ── Postgres ─────────────────────────────────────────────────────────

def _pg_columns(database, table: str) -> dict[str, str]:
    with database.connection() as conn:
        rows = conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s",
            (table,)).fetchall()
    return {name: kind for name, kind in rows}


def test_postgres_adds_v6_once_on_top_of_v5(pg_server, monkeypatch, capsys):
    pg = pytest.importorskip("backend.pg")
    url = pg_server.fresh()
    with monkeypatch.context() as m:              # the previous release
        m.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:5])
        old = pg.Database(url, max_size=2)
        try:
            assert old.apply_schema() == [1, 2, 3, 4, 5]
            with pg.AccountsDB(old).transaction() as tx:
                tx.execute("INSERT INTO users (id, email, created_at) "
                           "VALUES (?, ?, ?)",
                           ("user_a", "person@example.com", db.ts(1.5)))
                tx.execute("INSERT INTO usage (job_id, user_id, "
                           "seconds_billed, created_at) VALUES (?, ?, ?, ?)",
                           ("j1", "user_a", 60.0, db.ts(3.0)))
        finally:
            old.close()
    database = pg.Database(url, max_size=4)
    try:
        # (What came after it comes with it: test_schema_v7.py, _v8.py.)
        assert database.apply_schema() == [6, 7, 8, 9, 10]
        assert "applied schema migration(s) [6, 7, 8, 9, 10]" in \
            capsys.readouterr().out
        assert database.apply_schema() == []
        assert database.schema_version() == 10 == pg.MIGRATIONS[-1][0]
        with database.connection() as conn:
            assert [r[0] for r in conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version")] \
                == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
            [indexdef] = conn.execute(
                "SELECT indexdef FROM pg_indexes WHERE indexname = "
                "'usage_grant'").fetchone()
        assert "(grant_id, created_at)" in indexdef
        assert "WHERE (grant_id IS NOT NULL)" in indexdef
        users = _pg_columns(database, "users")
        assert (users["email_verified"], users["email_checked_at"],
                users["last_seen_at"]) == ("boolean",
                                           "timestamp with time zone",
                                           "timestamp with time zone")
        usage = _pg_columns(database, "usage")
        assert (usage["beta_seconds"], usage["grant_id"]) == (
            "double precision", "text")
        assert set(_pg_columns(database, "beta_emails")) == set(BETA_COLUMNS)
        assert set(_pg_columns(database, "spend")) == set(SPEND_COLUMNS)
        # The rows of v5 are kept; what they lack reads as nothing / 0.
        with monkeypatch.context() as m:
            m.setattr(accounts, "_conn", pg.AccountsDB(database))
            user = accounts.get_user("user_a")
            assert user["email"] == "person@example.com"
            assert user["email_verified"] is None
            usage_row = accounts.get_usage("j1")
            assert usage_row["beta_seconds"] == 0.0
            assert usage_row["grant_id"] is None
            assert accounts.used_seconds("user_a", 0) == 60.0
        # Code from before v6 on this database (a rollback): it only warns.
        with monkeypatch.context() as m:
            m.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:5])
            assert database.apply_schema() == []
        assert "the database schema (v10) is newer than this code (v5)" in \
            capsys.readouterr().out
    finally:
        database.close()


def test_postgres_applies_v6_again_where_it_is_recorded_but_missing(
        pg_server, monkeypatch, capsys, tmp_path):
    """The release before phase 2, rolled back onto a v6 database
    (DEPLOY.md 7.8), dumps every recorded version but only the v1-v5
    tables and columns it knows; restored (8.4), the database says v6
    without having it. The phase 2 code booting on it applies v6 again
    (all IF NOT EXISTS) and says so — the ledger, the nightly backup,
    the events' pruning and the accounts' new columns work — and keeps
    the rows; the next boot finds nothing to do."""
    pg = pytest.importorskip("backend.pg")
    from backend import pg_backup
    url = pg_server.fresh()
    with monkeypatch.context() as m:              # what that restore gives
        m.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:5])
        old = pg.Database(url, max_size=2)
        try:
            assert old.apply_schema() == [1, 2, 3, 4, 5]
            with pg.AccountsDB(old).transaction() as tx:
                tx.execute("INSERT INTO users (id, email, created_at) "
                           "VALUES (?, ?, ?)",
                           ("user_a", "person@example.com", db.ts(1.5)))
                tx.execute("INSERT INTO usage (job_id, user_id, "
                           "seconds_billed, created_at) VALUES (?, ?, ?, ?)",
                           ("j1", "user_a", 60.0, db.ts(3.0)))
                tx.execute("INSERT INTO schema_migrations (version) "
                           "VALUES (6)")
        finally:
            old.close()
    capsys.readouterr()
    database = pg.Database(url, max_size=4)
    try:
        assert database.apply_schema() == [6, 7, 8, 9, 10]
        out = capsys.readouterr().out
        assert "schema v6 is recorded, but its tables or columns are " \
            "missing" in out
        assert set(_pg_columns(database, "beta_emails")) == set(BETA_COLUMNS)
        assert set(_pg_columns(database, "spend")) == set(SPEND_COLUMNS)
        assert {"email_verified", "email_checked_at", "last_seen_at"} <= \
            set(_pg_columns(database, "users"))
        assert {"beta_seconds", "grant_id"} <= set(_pg_columns(database,
                                                               "usage"))
        st = pg.PgJobStore(database)
        st.record_event("probe", None, {"n": 1})
        st.prune_events(st.events(0)[-1]["at"] + 60)
        assert st.events(0, kinds=("probe",)) == []
        st.record_spend({"stage": "analyze", "owner_id": "user_a",
                         "usd_providers": 0.25})
        assert st.spend_sum(0) == 0.25
        counts = pg_backup.export(database, str(tmp_path / "b.sql.gz"))
        assert (counts["users"], counts["usage"], counts["spend"]) == (1, 1, 1)
        with monkeypatch.context() as m:
            m.setattr(accounts, "_conn", pg.AccountsDB(database))
            assert accounts.get_user("user_a")["email_verified"] is None
            assert accounts.used_seconds("user_a", 0) == 60.0
            assert accounts.beta_get("person@example.com") is None
        assert database.apply_schema() == []
        assert "missing" not in capsys.readouterr().out
        assert database.schema_version() == 10
    finally:
        database.close()


def test_the_backup_metadata_matches_the_postgres_tables(pg_server):
    """Backups and the cutover copy pg.TABLES by pg.COLUMNS, converting by
    TIME / BOOL / JSON_COLUMNS: every column of every table, each with
    its kind."""
    pg = pytest.importorskip("backend.pg")
    database = pg.Database(pg_server.fresh(), max_size=2)
    try:
        database.apply_schema()
        for table in pg.TABLES:
            cols = _pg_columns(database, table)
            assert set(cols) == set(pg.COLUMNS[table]), table
            for name, kind in cols.items():
                assert (kind == "timestamp with time zone") == \
                    (name in pg.TIME_COLUMNS), (table, name)
                assert (kind == "boolean") == (name in pg.BOOL_COLUMNS), \
                    (table, name)
                assert (kind == "jsonb") == (name in pg.JSON_COLUMNS), \
                    (table, name)
        assert pg.TABLES[7:9] == ("beta_emails", "spend")
        assert pg.PRIMARY_KEYS["beta_emails"] == "email_norm"
        assert pg.PRIMARY_KEYS["spend"] == "id"
    finally:
        database.close()
