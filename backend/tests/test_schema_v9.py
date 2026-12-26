"""Schema v9: an index, and nothing else.

Every hour the storage rule's sweep asks which projects it has to look at:
those uploaded long enough ago, and those whose promise isn't noted yet.
With the index that is answered without unpacking the young ones (0.3 to
0.5 ms each: past 27,000 of them Postgres stopped the question after 15 s,
and nothing was ever deleted again). Runs in both suite modes, on databases
of its own.
"""
from __future__ import annotations

import time

import pytest

from backend import jobs
from test_schema_v8 import database, indexes, plan_of  # noqa: F401 (fixture)

pg = pytest.importorskip("backend.pg")
from backend import pg_backup  # noqa: E402

pytestmark = pytest.mark.no_task_leader
DAY = 86400.0


def _projects(st) -> tuple[float, set[str]]:
    """Projects of every kind; (the sweep's date, those it looks at)."""
    now = time.time()

    def make(**fields) -> str:
        job = st.create(None, {})
        st.update(job.id, status="awaiting_review")
        st.update(job.id, **fields)
        return job.id
    young = {"created_at": now - DAY, "promised_until": 0.0}
    old = {"created_at": now - 20 * DAY, "promised_until": 0.0}
    make(**young)
    make(**old, status="processing")
    make(created_at=now - DAY, promised_until=None, status="pending")
    wanted = {make(**old), make(**{**old, "status": "done"}),
              make(created_at=0.0, promised_until=0.0),
              make(created_at=now - DAY, promised_until=None),
              make(created_at=now - 20 * DAY, promised_until=None)}
    return now - 14 * DAY, wanted


@pytest.fixture
def rule_off(monkeypatch):
    """(With the rule on, every write notes a promise.)"""
    monkeypatch.setenv("CLEO_STORAGE_RULE", "off")


def test_v9_comes_beside_an_older_container(database, monkeypatch, rule_off):  # noqa: F811
    monkeypatch.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:9])
    with monkeypatch.context() as old:
        old.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:8])
        assert database.apply_schema() == [1, 2, 3, 4, 5, 6, 7, 8]
        st = pg.PgJobStore(database)
        before_, wanted = _projects(st)
        before = indexes(database)
    assert set(st.storage_candidates(before_)) == wanted    # right without it
    assert database.apply_schema() == [9]
    after = indexes(database)
    assert set(after) - set(before) == {"jobs_no_promise"}
    assert {k: after[k] for k in before} == before
    got = st.storage_candidates(before_)
    assert set(got) == wanted and len(got) == len(wanted)   # each one once
    with monkeypatch.context() as old:      # the older one restarts
        old.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:8])
        assert database.apply_schema() == []


def test_no_young_project_is_unpacked_for_it(database, monkeypatch, rule_off):  # noqa: F811
    database.apply_schema()
    st = pg.PgJobStore(database)
    before_, _wanted = _projects(st)
    asked = []
    real = st._ids
    monkeypatch.setattr(st, "_ids", lambda sql, args=(): (
        asked.append((sql, args)), real(sql, args))[1])
    st.storage_candidates(before_)
    (sql, args), = asked
    with database.connection() as conn:
        conn.execute("SET LOCAL enable_seqscan = off")
        plan = "\n".join(r[0] for r in conn.execute("EXPLAIN " + sql, args))
    assert "jobs_no_promise" in plan, plan
    # what is read row by row looks at columns only
    assert not [line for line in plan.splitlines()
                if "Filter" in line and "data" in line], plan


def test_a_dump_brings_the_index_along(database, pg_server, tmp_path):  # noqa: F811
    database.apply_schema()
    pg.PgJobStore(database).create(None, {})
    dump, url = tmp_path / "dump.sql.gz", pg_server.fresh()
    pg_backup.export(database, str(dump))
    pg_backup.restore(url, str(dump))
    restored = pg.Database(url, max_size=2)
    try:
        assert restored.apply_schema() == []
        assert "jobs_no_promise" in indexes(restored)
    finally:
        restored.close()


def test_sqlite_answers_the_same(tmp_path, monkeypatch, rule_off):
    """… without reading a project in Python; one SQLite can't read is
    looked at instead of missed."""
    monkeypatch.setenv("CLEO_JOB_DB", str(tmp_path / "side.db"))
    st = jobs.JobStore()
    try:
        before_, wanted = _projects(st)
        st._conn.execute("INSERT INTO jobs (id, data) VALUES (?, ?)",
                         ("cccccccccccc", "{not json"))
        monkeypatch.setattr(st, "_rows", None)
        assert set(st.storage_candidates(before_)) == wanted | {"cccccccccccc"}
    finally:
        st._conn.close()
