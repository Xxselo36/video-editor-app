"""How much of Modal's monthly limit is used, by our own count.

Everything runs on one account at Modal, which stops all work once its
monthly limit is reached. Each stage books what of its cost is Modal's (its
containers, our speech recognition's GPUs, the data that leaves Modal) in the
spend ledger; the sum since the first of the month (UTC) against
CLEO_MODAL_LIMIT_USD is the owner's: GET /status from half of it on (as long
as the month is not further on than that), the dashboard always. Schema v10 is the ledger's new column.
"""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import backend.main as M
from backend import costs, jobs, pg_backup, provider_keys
from backend.jobs import store
from test_schema_v8 import database  # noqa: F401 (fixture)

ADMIN = {"X-Admin-Token": "s3cret"}


def _utc(*day) -> float:
    return datetime(*day, tzinfo=timezone.utc).timestamp()


NOW = _utc(2026, 12, 10, 12)


def _book(usd: float | None, at: float = NOW, **row) -> None:
    store.record_spend({"at": at, "stage": "render", "usd_modal": usd,
                        **({"usd_providers": usd} if usd else {}), **row})


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    """Nothing else to warn of."""
    monkeypatch.delenv("CLEO_MODAL_LIMIT_USD", raising=False)
    monkeypatch.setattr(pg_backup, "stale", lambda now=None: False)
    monkeypatch.setitem(M._SWEEP, "failed", False)
    monkeypatch.setattr(provider_keys, "states", lambda wait=False: {
        "anthropic": "ok", "groq": "ok"})


# ── what is booked ───────────────────────────────────────────────────


def test_a_stage_books_what_of_it_is_modals():
    job = store.create(None, {}, owner_id="user_a")
    before = time.time()
    with costs.tracking(job.id, "analyze") as bucket:
        costs.record_modal(120.0, 8, 16, analysis=True)
        costs.record_ears(20.0)
        costs.record_modal_egress({"mezz": 2**30})
        costs.record_groq(600.0)
        costs.record_claude("claude-haiku-5-5", SimpleNamespace(
            input_tokens=100_000, output_tokens=5_000))
    modal = sum(bucket[k] for k in ("usd_modal", "usd_ears", "usd_egress"))
    assert min(bucket[k] for k in ("usd_modal", "usd_ears", "usd_egress",
                                   "usd_groq", "usd_claude")) > 0
    assert store.modal_sum(before) == pytest.approx(modal, rel=1e-9)
    assert store.spend_sum(before) > modal      # the others are in this one
    # A stage without Modal says so: nothing of it counts.
    with costs.tracking(job.id, "span"):
        costs.record_groq(600.0)
    assert store.modal_sum(before) == pytest.approx(modal, rel=1e-9)


def test_the_month_counts_everything_since_its_first_day_in_utc():
    """… the cost tests' work, anonymous work, deleted projects and accounts:
    Modal bills all of it."""
    _book(5.0, _utc(2026, 12, 1) - 1)           # November
    _book(1.0, _utc(2026, 12, 1))
    _book(2.0, test=True)
    _book(4.0, owner_id="user_a", job_id="gone")
    store.spend_move("user_a", None)            # (the account is deleted)
    assert costs.modal_month(NOW) == {"usd": 7.0, "limit_usd": 42.5}
    assert costs.modal_month(_utc(2027, 1, 1))["usd"] == 0
    # A booking from before Modal's part was noted counts whole.
    _book(None, usd_providers=0.5)
    assert costs.modal_month(NOW)["usd"] == 7.5


# ── the ledger's new column ──────────────────────────────────────────


def test_an_older_sqlite_file_gains_the_column(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE spend (id TEXT PRIMARY KEY, at REAL NOT NULL, "
                "owner_id TEXT, job_id TEXT, stage TEXT NOT NULL, "
                "usd_providers REAL NOT NULL DEFAULT 0, usd_railway REAL NOT "
                "NULL DEFAULT 0, test INTEGER NOT NULL DEFAULT 0)")
    old.execute("INSERT INTO spend (id, at, stage, usd_providers) "
                "VALUES ('a', 5.0, 'render', 0.25)")
    old.commit()
    old.close()
    monkeypatch.setenv("CLEO_JOB_DB", str(path))
    for total in (1.25, 2.25):                  # (opened twice)
        st = jobs.JobStore()
        try:
            st.record_spend({"at": 6.0, "stage": "render",
                             "usd_providers": 3.0, "usd_modal": 1.0})
            assert st.modal_sum(0) == total
        finally:
            st._conn.close()


def test_v10_comes_beside_an_older_container(database, monkeypatch):  # noqa: F811
    from backend import pg
    st = pg.PgJobStore(database)
    with monkeypatch.context() as old:
        old.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:9])
        database.apply_schema()
    assert database.apply_schema() == [10]
    st.record_spend({"stage": "render", "usd_providers": 3.0,
                     "usd_modal": 1.0})
    with database.connection() as conn:         # the older one goes on
        conn.execute("INSERT INTO spend (id, at, stage, usd_providers) "
                     "VALUES ('old', now(), 'render', 0.25)")
    assert st.modal_sum(0) == 1.25
    with database.connection() as conn:         # restored without it
        conn.execute("ALTER TABLE spend DROP COLUMN usd_modal")
    assert database.apply_schema() == [10]


# ── the owner is told ────────────────────────────────────────────────


def test_status_warns_from_half_of_the_limit_and_louder_from_80_percent(
        monkeypatch):
    now = lambda: M.status_alerts(NOW)          # noqa: E731
    _book(21.0)
    assert now() == []
    _book(0.25)                                 # 21.25 of 42.50
    assert now() == ["modal_half"]
    _book(12.74)
    assert now() == ["modal_half"]
    _book(0.02)                                 # 34.01: 80 %
    assert now() == ["modal_high"]
    _book(50.0)
    assert now() == ["modal_high"]
    assert M.status_alerts(_utc(2027, 1, 1)) == []      # a new month
    monkeypatch.setenv("CLEO_MODAL_LIMIT_USD", "150")   # raised at Modal
    assert now() == ["modal_half"]
    monkeypatch.setenv("CLEO_MODAL_LIMIT_USD", "500")
    assert now() == []
    monkeypatch.setenv("CLEO_MODAL_LIMIT_USD", "0")     # no watch
    assert now() == []
    for junk in ("forty", "nan", " "):
        monkeypatch.setenv("CLEO_MODAL_LIMIT_USD", junk)
        assert costs.modal_limit_usd() == 42.5


def test_half_of_the_limit_is_no_news_late_in_the_month():
    """An alarm that stands until the month ends would hide the next one."""
    _book(25.5, _utc(2026, 12, 1))              # 60 %
    assert M.status_alerts(_utc(2026, 12, 19, 14)) == ["modal_half"]
    assert M.status_alerts(_utc(2026, 12, 19, 15)) == []    # 18.6 of 31 days
    _book(8.6, _utc(2026, 12, 20))              # 80 %: always
    assert M.status_alerts(_utc(2026, 12, 31, 23)) == ["modal_high"]


def test_a_ledger_that_cannot_be_read_is_said(monkeypatch, capsys):
    def down(since):
        raise RuntimeError("database down")
    monkeypatch.setattr(store, "modal_sum", down)
    assert M.status_alerts(NOW) == ["status_error"]
    assert "check modal_half failed: RuntimeError" in capsys.readouterr().out


def test_the_dashboard_has_the_estimate_and_the_limit(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    monkeypatch.setattr(costs.time, "time", lambda: NOW)

    def overview():
        M._STATUS.update(at=float("-inf"), alerts=None)
        return client.get("/admin/overview", headers=ADMIN).json()
    _book(30.0)
    body = overview()
    assert body["costs"]["modal_month"] == {"usd": 30.0, "limit_usd": 42.5}
    assert {"code": "modal_half", "level": "warn"} in body["warnings"]
    _book(10.0)
    assert {"code": "modal_high", "level": "danger"} in overview()["warnings"]
    monkeypatch.setenv("CLEO_MODAL_LIMIT_USD", "0")
    body = overview()
    assert body["costs"]["modal_month"] is None
    assert not [w for w in body["warnings"] if w["code"].startswith("modal")]
