"""Schema v8: an index, and nothing else.

At every start and every hour the server asks which speculative renders a
restart cut off (main._settle_stale_specs). The index answers that without
looking into a single project (3 s for 8,000 of them without it, 1 ms with).
Runs in both suite modes, on databases of its own.
"""
from __future__ import annotations

import pytest

from backend import jobs

pg = pytest.importorskip("backend.pg")
from backend import pg_backup  # noqa: E402

pytestmark = pytest.mark.no_task_leader


@pytest.fixture
def database(pg_server):
    out = pg.Database(pg_server.fresh(), max_size=4)
    yield out
    out.close()


def indexes(database) -> dict[str, str]:
    with database.connection() as conn:
        return dict(conn.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE tablename = 'jobs'").fetchall())


def plan_of(database, sql: str) -> str:
    with database.connection() as conn:
        # (The tables of a test are so small that Postgres reads them.)
        conn.execute("SET LOCAL enable_seqscan = off")
        return "\n".join(r[0] for r in conn.execute("EXPLAIN " + sql))


def _spec(status: str) -> dict:
    return {"gen": 1, "status": status, "at": 5.0}


def test_v8_comes_beside_an_older_container(database, monkeypatch):
    monkeypatch.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:8])
    with monkeypatch.context() as old:
        old.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:7])
        assert database.apply_schema() == [1, 2, 3, 4, 5, 6, 7]
        st = pg.PgJobStore(database)
        cut_off = st.create(None, {}, spec=_spec("running"))
        st.create(None, {}, spec=_spec("done"))
        before = indexes(database)
    assert st.spec_running_ids() == [cut_off.id]    # right without it, too
    assert database.apply_schema() == [8]
    after = indexes(database)
    assert set(after) - set(before) == {"jobs_spec_running"}
    assert {k: after[k] for k in before} == before
    assert database.apply_schema() == []
    # The older container goes on writing, and restarts on the newer schema.
    with monkeypatch.context() as old:
        old.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:7])
        assert database.apply_schema() == []
        young = st.create(None, {}, spec=_spec("running"))
    assert sorted(st.spec_running_ids()) == sorted([cut_off.id, young.id])
    st.modify(cut_off.id, lambda cur: {"spec": _spec("failed")})
    st.delete(young.id)
    assert st.spec_running_ids() == []


def test_the_question_is_answered_from_the_index(database, monkeypatch):
    database.apply_schema()
    st = pg.PgJobStore(database)
    st.create(None, {}, spec=_spec("running"))
    asked = []
    real = st._ids
    monkeypatch.setattr(st, "_ids", lambda sql, args=(): (
        asked.append(sql), real(sql, args))[1])
    assert len(st.spec_running_ids()) == 1
    plan = plan_of(database, asked[0])
    assert "jobs_spec_running" in plan and "Seq Scan" not in plan, plan


def test_a_dump_brings_the_index_along(database, pg_server, tmp_path):
    database.apply_schema()
    job = pg.PgJobStore(database).create(None, {}, spec=_spec("running"))
    dump, url = tmp_path / "dump.sql.gz", pg_server.fresh()
    pg_backup.export(database, str(dump))
    pg_backup.restore(url, str(dump))
    restored = pg.Database(url, max_size=2)
    try:
        assert restored.apply_schema() == []
        assert "jobs_spec_running" in indexes(restored)
        assert pg.PgJobStore(restored).spec_running_ids() == [job.id]
    finally:
        restored.close()


def test_sqlite_answers_the_same(tmp_path, monkeypatch):
    """Also with a value Python writes and SQLite can't read (NaN): that
    project is looked at instead of missed."""
    monkeypatch.setenv("CLEO_JOB_DB", str(tmp_path / "side.db"))
    st = jobs.JobStore()
    try:
        running = st.create(None, {}, spec=_spec("running"))
        st.create(None, {}, spec=_spec("done"))
        st.create(None, {})
        assert st.spec_running_ids() == [running.id]
        st._conn.execute("INSERT INTO jobs (id, data) VALUES (?, ?)",
                         ("cccccccccccc", "{not json"))
        assert set(st.spec_running_ids()) == {running.id, "cccccccccccc"}
        assert st.get("cccccccccccc") is None
    finally:
        st._conn.close()
