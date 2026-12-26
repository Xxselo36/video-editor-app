"""Nightly Postgres backup (backend/pg_backup.py): the dump restores into
a second database with identical contents (Python restore and plain
psql) — the closed beta's tables (beta_emails, the spend ledger) and
columns (users' identity cache, usage's beta part) included — and the
R2 run happens once per 24 h, in one process, keeping 14 days. Runs in
both suite modes on databases of its own.
"""
from __future__ import annotations

import gzip
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import backend.main as M
from backend import db
from conftest import REPO

pg = pytest.importorskip("backend.pg")
from backend import pg_backup  # noqa: E402


def _fill(database) -> None:
    """Rows in every table, with the awkward bits: tabs, newlines,
    backslashes, unicode, NULLs, NaN in job JSON, timestamps."""
    st = pg.PgJobStore(database)
    for i in range(25):
        job = st.create(f"/in{i}.mp4", {"caption_preset": "clean"},
                        owner_id=f"user_{i % 3}",
                        idempotency_key=f"uploads/k{i}.mp4" if i % 2 else None,
                        filename=f"tab\there\nline\\{i} ☃ 😀.mp4")
        st.update(job.id, subtitles=[{"text": "a\tb\nc\\d \"q\" ü"}] * 3,
                  audio_levels={"peak": float("nan")}, status="done")
    # The media GC queue is backed up too (a restore must not forget
    # superseded renders / previews of live jobs).
    st.gc_add(["jobs/0123456789ab/r1/"], 1_790_000_000.5, store="r2")
    st.gc_add(["jobs/0123456789ab/"], 1_790_000_100.0, store="local")
    st.gc_add(["jobs/0123456789ab/"], 1_790_000_200.0)
    adb = pg.AccountsDB(database)
    with adb.transaction() as tx:
        tx.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                   ("media_secret", "s3cr3t\\n"))
        tx.execute("INSERT INTO users (id, email, created_at, updated_at) "
                   "VALUES (?, ?, ?, ?)", ("user_0", None, db.ts(1.5),
                                           db.ts(1_790_000_000.25)))
        tx.execute("INSERT INTO subscriptions (id, user_id, test_mode, "
                   "raw_json, renews_at) VALUES (?, ?, ?, ?, ?)",
                   ("s1", "user_0", True, '{"a": [1, "x\\ty"]}', None))
        tx.execute("INSERT INTO usage (job_id, user_id, seconds_billed, "
                   "created_at, refunded, note) VALUES (?, ?, ?, ?, ?, ?)",
                   ("j1", "user_0", 61.0, db.ts(1_790_000_000.123456),
                    False, "x\ty"))
        tx.execute("INSERT INTO billing_events (key, created_at) "
                   "VALUES (?, ?)", ("evt", db.ts(1_790_000_000.0)))
        # Phase 2: the identity cache, a usage row with a beta part, the
        # beta list (an activated grant, a removed one with an awkward
        # note).
        tx.execute("INSERT INTO users (id, email, created_at, updated_at, "
                   "email_verified, email_checked_at, last_seen_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)",
                   ("user_1", "Person@Example.com", db.ts(1_790_000_000.5),
                    db.ts(1_790_000_001.0), True, db.ts(1_790_000_002.25),
                    db.ts(1_790_000_003.75)))
        tx.execute("INSERT INTO usage (job_id, user_id, seconds_billed, "
                   "created_at, refunded, beta_seconds, grant_id) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?)",
                   ("j2", "user_1", 120.0, db.ts(1_790_000_004.0), False,
                    90.5, "a" * 32))
        tx.execute("INSERT INTO beta_emails (email_norm, email, grant_id, "
                   "added_at, activated_at, note, added_by, user_id, "
                   "first_seen_at, last_seen_at, updated_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   ("person@example.com", "Person@Example.com", "a" * 32,
                    db.ts(1_789_000_000.0), db.ts(1_789_500_000.5),
                    "meetup", "user_owner", "user_1",
                    db.ts(1_789_500_000.5), db.ts(1_790_000_003.75),
                    db.ts(1_790_000_003.75)))
        tx.execute("INSERT INTO beta_emails (email_norm, email, grant_id, "
                   "added_at, removed_at, note, added_by, updated_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   ("ali@xn--bcher-kva.example", "ali@bücher.example",
                    "b" * 32,
                    db.ts(1_789_000_000.0), db.ts(1_789_100_000.0),
                    "tab\there\nline\\ ☃", "svc:admin",
                    db.ts(1_789_100_000.0)))
    # The spend ledger: an account's, an anonymous one, a cost test's.
    for i, (owner, test) in enumerate((("user_1", False), (None, False),
                                       ("user_1", True))):
        st.record_spend({"id": f"s{i}", "at": 1_790_000_000.125 + i,
                         "owner_id": owner, "job_id": f"job{i}",
                         "stage": ("analyze", "render", "spec_render")[i],
                         "usd_providers": 0.25 * (i + 1),
                         "usd_railway": 0.001, "test": test})


def _fingerprint(database) -> dict[str, tuple[int, str]]:
    out = {}
    with database.connection() as conn:
        for table in pg.TABLES + ("schema_migrations",):
            key = pg.PRIMARY_KEYS.get(table, "version")
            out[table] = conn.execute(
                f"SELECT count(*), md5(coalesce(string_agg(t::text, '|' "
                f"ORDER BY t.{key}), '')) FROM {table} t").fetchone()
    return out


@pytest.fixture
def two_dbs(pg_server):
    src_url, dst_url = pg_server.fresh(), pg_server.fresh()
    src = pg.Database(src_url, max_size=4)
    src.apply_schema()
    _fill(src)
    yield src, dst_url
    src.close()


def test_export_restores_identically(two_dbs, tmp_path):
    src, dst_url = two_dbs
    dump = tmp_path / "b.sql.gz"
    counts = pg_backup.export(src, str(dump))
    assert counts == {"meta": 1, "users": 2, "subscriptions": 1,
                      "usage": 2, "billing_events": 1, "jobs": 25,
                      "media_gc": 3, "beta_emails": 2, "spend": 3,
                      # phase 3 (test_schema_v7.py dumps some of theirs)
                      **{t: 0 for t in _V7_TABLES}}
    text = gzip.open(dump, "rt", encoding="utf-8").read()
    assert text.startswith("-- CleoCuts Postgres backup")
    assert "COPY jobs (id, owner_id" in text and text.rstrip().endswith(
        "COMMIT;")
    assert pg_backup.restore(dst_url, str(dump)) == counts
    dst = pg.Database(dst_url, max_size=2)
    try:
        assert _fingerprint(dst) == _fingerprint(src)
        # and the app can use the restored database as is
        job = pg.PgJobStore(dst).list_by_owner("user_1", limit=1)[0]
        assert "\t" in job.filename and "😀" in job.filename
        assert job.audio_levels["peak"] != job.audio_levels["peak"]  # NaN
        assert dst.apply_schema() == []
        gc = {(r["prefix"], r["store"]): r["not_before"]
              for r in pg.PgJobStore(dst).gc_all()}
        assert gc == {("jobs/0123456789ab/r1/", "r2"): 1_790_000_000.5,
                      ("jobs/0123456789ab/", "local"): 1_790_000_100.0,
                      ("jobs/0123456789ab/", None): 1_790_000_200.0}
        # The closed beta's rows, as the app reads them.
        assert pg.PgJobStore(dst).spend_rows(0, include_tests=True) == \
            pg.PgJobStore(src).spend_rows(0, include_tests=True)
        assert [(r["owner_id"], r["test"]) for r in pg.PgJobStore(
            dst).spend_rows(0, include_tests=True)] == [
                ("user_1", False), (None, False), ("user_1", True)]
        read = pg.AccountsDB(dst).read
        [user] = read("SELECT * FROM users WHERE id = 'user_1'")
        assert (user["email_verified"], user["email_checked_at"],
                user["last_seen_at"]) == (True, 1_790_000_002.25,
                                          1_790_000_003.75)
        [usage] = read("SELECT * FROM usage WHERE job_id = 'j2'")
        assert (usage["beta_seconds"], usage["grant_id"]) == (90.5, "a" * 32)
        beta = {r["email_norm"]: r for r in read("SELECT * FROM beta_emails")}
        assert beta["person@example.com"]["activated_at"] == 1_789_500_000.5
        removed = beta["ali@xn--bcher-kva.example"]
        assert removed["note"] == "tab\there\nline\\ ☃"
        assert removed["removed_at"] == 1_789_100_000.0
        with pytest.raises(RuntimeError, match="not empty"):
            pg_backup.restore(dst_url, str(dump))
    finally:
        dst.close()


def test_cli_export_and_psql_restore(two_dbs, tmp_path):
    """The documented restore path: the CLI writes the dump, plain psql
    loads it."""
    try:
        import pgserver._commands as cmds
        psql = Path(cmds.POSTGRES_BIN_PATH) / "psql"
    except ImportError:  # an external server (CLEO_TEST_PG_URL)
        psql = Path(shutil.which("psql") or "/nonexistent/psql")
    src, dst_url = two_dbs
    dump = tmp_path / "cli.sql.gz"
    r = subprocess.run([sys.executable, "-m", "backend.pg_backup", "export",
                        str(dump)], cwd=str(REPO), capture_output=True,
                       text=True, timeout=120,
                       env={**os.environ, "PYTHONPATH": str(REPO),
                            "DATABASE_URL": src.url})
    assert r.returncode == 0, r.stderr[-2000:]
    if not psql.exists():
        pytest.skip("no psql binary")
    with gzip.open(dump, "rb") as f:
        r = subprocess.run([str(psql), dst_url, "-v", "ON_ERROR_STOP=1",
                            "-q"], input=f.read(), capture_output=True,
                           timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    dst = pg.Database(dst_url, max_size=1)
    try:
        assert _fingerprint(dst) == _fingerprint(src)
    finally:
        dst.close()


class FakeR2:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.objects: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.fail = False

    def upload(self, path, key):
        if self.fail:
            raise OSError("r2 down")
        dest = self.root / key.replace("/", "_")
        shutil.copy(path, dest)
        self.objects[key] = {"key": key, "size": dest.stat().st_size,
                             "last_modified": None, "file": dest}

    def list(self, prefix):
        return [o for k, o in self.objects.items() if k.startswith(prefix)]

    def delete(self, key):
        self.deleted.append(key)
        self.objects.pop(key, None)


@pytest.fixture
def r2(monkeypatch, tmp_path):
    import backend.storage as storage
    fake = FakeR2(tmp_path)
    monkeypatch.setattr(storage, "r2_available", lambda: True)
    monkeypatch.setattr(storage, "backup_put", fake.upload)
    monkeypatch.setattr(storage, "backup_list", fake.list)
    monkeypatch.setattr(storage, "backup_delete", fake.delete)
    return fake


def test_nightly_run_once_a_day_keeps_14_days(two_dbs, r2, capsys):
    src, dst_url = two_dbs
    day = 86400
    now = 1_790_000_000.0          # 2026-09-21
    for back in (1, 13, 14, 15, 40):
        key = pg_backup.backup_key(now - back * day)
        r2.objects[key] = {"key": key, "size": 1, "last_modified": None}
    r2.objects["backups/pg/notes.txt"] = {"key": "backups/pg/notes.txt"}

    key = pg_backup.maybe_run(src, now=now)
    assert key == "backups/pg/2026-09-21.sql.gz"
    assert sorted(r2.deleted) == [pg_backup.backup_key(now - 40 * day),
                                  pg_backup.backup_key(now - 15 * day)]
    assert "backups/pg/notes.txt" in r2.objects        # not ours: kept
    assert "[backup] backups/pg/2026-09-21.sql.gz" in capsys.readouterr().out
    # The uploaded dump is restorable.
    assert pg_backup.restore(dst_url, str(r2.objects[key]["file"]))["jobs"] \
        == 25

    # Hourly ticks: nothing until 24 h later.
    assert pg_backup.maybe_run(src, now=now + 3600) is None
    assert pg_backup.maybe_run(src, now=now + 23 * 3600) is None
    assert pg_backup.maybe_run(src, now=now + day) == \
        "backups/pg/2026-09-22.sql.gz"


def test_one_runner_and_failure_retry(two_dbs, r2):
    src, _ = two_dbs
    now = 1_790_000_000.0
    # Another process claimed the run a minute ago: skip.
    assert pg_backup._claim(src, now - 60)
    assert pg_backup.maybe_run(src, now=now) is None
    # A claim older than STALE_CLAIM_S is a dead run: take over.
    later = now + pg_backup.STALE_CLAIM_S + 1
    r2.fail = True
    with pytest.raises(OSError, match="r2 down"):
        pg_backup.maybe_run(src, now=later)
    with src.connection() as conn:
        state = pg_backup._state(conn)
    assert state["running_since"] is None and "r2 down" in state["last_error"]
    assert "last_ok" not in state
    r2.fail = False                   # next hourly tick retries
    assert pg_backup.maybe_run(src, now=later + 3600)
    with src.connection() as conn:
        assert pg_backup._state(conn)["last_ok"] == later + 3600


def test_backup_needs_postgres_and_r2(two_dbs, monkeypatch, r2):
    src, _ = two_dbs
    import backend.storage as storage
    monkeypatch.setattr(db, "is_postgres", lambda: False)
    M._backup_tick()                               # SQLite: nothing
    assert r2.objects == {}
    monkeypatch.setattr(db, "is_postgres", lambda: True)
    monkeypatch.setattr(pg, "_database", src)
    monkeypatch.setattr(storage, "r2_available", lambda: False)
    M._backup_tick()                               # no R2: nothing
    assert r2.objects == {}
    monkeypatch.setattr(storage, "r2_available", lambda: True)
    M._backup_tick()
    assert list(r2.objects)[0].startswith("backups/pg/")


def test_status_says_backup_stale_after_36_hours(two_dbs, r2, monkeypatch):
    """GET /status backup_stale (launch audit #26): with Postgres, no dump
    went to R2 for 36 h — none yet, a run that keeps failing, or no R2 at
    all. Read from the runs' own record (one query, no R2 call)."""
    src, _ = two_dbs
    import backend.storage as storage
    monkeypatch.setattr(db, "active", lambda: "postgres")
    monkeypatch.setattr(pg, "_database", src)
    now = 1_790_000_000.0
    assert pg_backup.stale(now) is True                 # never ran
    assert pg_backup.maybe_run(src, now=now)
    assert pg_backup.stale(now + 35 * 3600) is False
    assert pg_backup.stale(now + 37 * 3600) is True     # nightly runs missed
    r2.fail = True
    with pytest.raises(OSError):
        pg_backup.maybe_run(src, now=now + 37 * 3600)
    assert pg_backup.stale(now + 37 * 3600) is True     # failing: still
    r2.fail = False
    assert pg_backup.maybe_run(src, now=now + 38 * 3600)
    assert pg_backup.stale(now + 38 * 3600) is False
    monkeypatch.setattr(storage, "r2_available", lambda: False)
    assert pg_backup.stale(now + 38 * 3600) is True     # no backups at all
    monkeypatch.setattr(db, "active", lambda: "sqlite")
    assert pg_backup.stale(now) is False                # the file itself


def test_a_failed_prune_is_an_error_line(two_dbs, r2, monkeypatch, caplog):
    """Dumps past their retention would stay (the privacy policy names how
    long a deleted project is in them): an ERROR line for Sentry, the
    backup itself still counts."""
    import logging
    src, _ = two_dbs
    caplog.set_level(logging.ERROR, logger="backend.pg_backup")

    def broken(now):
        raise OSError("listing denied")
    monkeypatch.setattr(pg_backup, "prune", broken)
    assert pg_backup.maybe_run(src, now=1_790_000_000.0)
    assert [r.getMessage() for r in caplog.records] == [
        "[backup] pruning old backups failed: listing denied"]


def test_restored_database_is_not_the_media_owner(two_dbs, tmp_path):
    """The orphan sweep's owner binding (meta media_owner_fp) stays out
    of the dump: a restored database has the owner id but not the
    binding, so it can't pass as the database that owns the bucket."""
    src, dst_url = two_dbs
    adb = pg.AccountsDB(src)
    with adb.transaction() as tx:
        tx.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                   ("media_owner_fp", "fp-of-src"))
        tx.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                   ("media_owner_id", "owner-1"))
    dump = tmp_path / "b.sql.gz"
    assert pg_backup.export(src, str(dump))["meta"] == 2
    pg_backup.restore(dst_url, str(dump))
    dst = pg.Database(dst_url, max_size=2)
    try:
        meta = {r["key"]: r["value"] for r in
                pg.AccountsDB(dst).read("SELECT key, value FROM meta")}
        assert meta["media_owner_id"] == "owner-1"
        assert "media_owner_fp" not in meta
        # Another database of the same cluster is another identity.
        ident = "SELECT (SELECT oid FROM pg_database WHERE datname = " \
                "current_database())::text AS o"
        assert pg.AccountsDB(dst).read(ident) != adb.read(ident)
    finally:
        dst.close()


# The release before phase 2 (schema v5): pg as it has it — no closed
# beta tables (v6) and none of v6's columns.
_V7_TABLES = ("orders", "contracts", "declarations", "refunds", "mails",
              "documents", "minute_credits")
_V6_TABLES = ("beta_emails", "spend", *_V7_TABLES)
_V6_COLUMNS = {"users": ("email_verified", "email_checked_at",
                         "last_seen_at"),
               "usage": ("beta_seconds", "grant_id")}


def _as_the_release_before_phase_2(m) -> None:
    """pg_backup.export, called after this, runs as that release's."""
    m.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:5])
    m.setattr(pg, "TABLES", tuple(t for t in pg.TABLES
                                  if t not in _V6_TABLES))
    m.setattr(pg, "COLUMNS", {
        t: tuple(c for c in cols if c not in _V6_COLUMNS.get(t, ()))
        for t, cols in pg.COLUMNS.items() if t not in _V6_TABLES})


def test_a_dump_records_only_the_schema_versions_it_holds(
        two_dbs, tmp_path, monkeypatch, capsys):
    """Code older than its database (a code rollback, DEPLOY.md 7.8)
    dumps the tables and columns it knows only, so it records only the
    schema versions it knows: restored, the database says what it has,
    and newer code applies its migrations on it again. Here the release
    before phase 2 (v5) backs up a v6 database and phase 2 boots on the
    restored dump: v6 is applied, its tables and columns are there —
    not a database that says v6 without them."""
    src, dst_url = two_dbs
    dump = tmp_path / "older.sql.gz"
    with monkeypatch.context() as m:
        _as_the_release_before_phase_2(m)
        counts = pg_backup.export(src, str(dump))
    assert set(counts).isdisjoint(_V6_TABLES)
    assert "database schema v10 is newer than this code (v5)" in \
        capsys.readouterr().out
    text = gzip.open(dump, "rt", encoding="utf-8").read()
    assert "CREATE TABLE IF NOT EXISTS spend" not in text
    assert "-- schema_version: 5\n" in text
    assert [line.split("VALUES (")[1].split(",")[0]
            for line in text.splitlines()
            if line.startswith("INSERT INTO schema_migrations")] == [
                "1", "2", "3", "4", "5"]
    assert pg_backup.restore(dst_url, str(dump)) == counts
    dst = pg.Database(dst_url, max_size=2)
    try:
        assert dst.schema_version() == 5
        assert dst.apply_schema() == [6, 7, 8, 9, 10]
        st = pg.PgJobStore(dst)
        st.record_spend({"stage": "analyze", "owner_id": "user_1",
                         "usd_providers": 0.5})
        assert st.spend_sum(0) == 0.5
        read = pg.AccountsDB(dst).read
        [user] = read("SELECT * FROM users WHERE id = 'user_1'")
        assert user["email"] == "Person@Example.com"
        assert user["email_verified"] is None       # not in that dump
        assert read("SELECT count(*) AS n FROM beta_emails") == [{"n": 0}]
    finally:
        dst.close()
