"""Schema v7 (phase 3): the tables of orders and contracts.

New tables only: nothing that existed has another column, so a container
from before runs beside the new one unharmed and a file or database from
before gains them when it is opened. What a customer ordered, declared and
was sent survives the move from SQLite to Postgres and the nightly dump
letter by letter: it is the proof of the contract. Runs in both suite
modes, on files and databases of its own.
"""
from __future__ import annotations

import gzip
import hashlib
import sqlite3
import time

import pytest

from backend import accounts, contracts, db, jobs
from fakes import FakeStripe, open_order, running_contract

pg = pytest.importorskip("backend.pg")
from backend import pg_backup, pg_cutover  # noqa: E402

pytestmark = pytest.mark.no_task_leader

NEW = tuple(contracts.COLUMNS)
BEFORE = accounts._SCHEMA[:accounts._SCHEMA.index(
    "CREATE TABLE IF NOT EXISTS orders")]


@pytest.fixture
def on(monkeypatch):
    """on(database or SQLite path): backend.accounts, and with it
    contracts, on that one for the rest of the test."""
    opened = []

    def _on(where):
        if isinstance(where, pg.Database):
            monkeypatch.setattr(accounts, "_conn", pg.AccountsDB(where))
            return where
        monkeypatch.setenv("CLEO_JOB_DB", str(where))
        monkeypatch.setattr(db, "active", lambda: "sqlite")
        monkeypatch.setattr(accounts, "_conn", None)
        opened.append(accounts._db())
        return opened[-1]
    yield _on
    for conn in opened:
        conn.close()


# A moment both databases keep exactly (Postgres counts microseconds).
NOW = 1_797_300_000.25
ODD = 'tab\there, "quotes", back\\slash \\N,\nline two: ☃ 😀 {"a": [1]}'


def a_customers_rows(monkeypatch) -> None:
    """One row and more in each of the seven tables, through the functions
    the app uses, with everything that likes to break on the way."""
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro_1")
    api = FakeStripe()
    monkeypatch.setattr("backend.billing._send", api)
    row = running_contract(api, at=1_790_000_000.0, name="Zoë O'Neil-Łuk")
    order = contracts.order_get(row["order_id"])
    open_order("user_b", session_over=False, credit=0, token="t" * 20)
    pdf = contracts.document_put(bytes(range(256)) * 40, "AGB.pdf")

    def _do(conn):
        decl, _ = contracts.declaration_add_tx(conn, {
            "kind": "cancel", "via": "web", "needs": "extraordinary",
            "name": "Zoë", "email": "lena@example.com", "lang": "de",
            "cancel_type": "extraordinary", "reason": ODD,
            "numbers": {"back": 2322, "text": ODD}, "user_id": "user_a",
            "dedupe_key": "k1", "received_at": 1_790_000_000.25})
        refund = contracts.refund_add_tx(conn, {
            "order_id": order["id"], "declaration_id": decl["id"],
            "user_id": "user_a", "reason": "withdrawal", "amount": 2322,
            "currency": "EUR", "invoice_id": order["invoice_id"]})
        contracts.declaration_note(decl["id"], conn=conn,
                                   refund_id=refund["id"])
        contracts.mail_add_tx(conn, {
            "kind": "contract", "dedupe_key": f"contract:{order['id']}",
            "order_id": order["id"], "to_addr": "lena@example.com",
            "subject": "Dein Vertrag", "body_text": ODD, "body_html": None,
            "attachments": [pdf]})
    accounts._tx(_do)
    contracts.credit_add("user_a", 90.5, period="next", reason=ODD,
                         created_by="owner")


def everything() -> dict[str, list[dict]]:
    """All rows of the seven tables as the app reads them."""
    out = {}
    for table in NEW:
        key = contracts._KEYS.get(table, "id")
        out[table] = sorted((contracts._row(r) for r in accounts._read(
            f"SELECT * FROM {table}")), key=lambda r: r[key])
    return out


def shape(database, tables) -> dict[str, list[tuple]]:
    with database.connection() as conn:
        return {t: conn.execute(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_name = %s ORDER BY "
            "ordinal_position", (t,)).fetchall() for t in tables}


# ── the old tables stay as they were ─────────────────────────────────


def test_nothing_that_existed_was_changed():
    """The part of the schema an older container knows, letter by letter as
    in the release before (778a830). A change here needs a second look at
    the two containers that run side by side during a deploy."""
    assert hashlib.sha256(BEFORE.encode()).hexdigest() == (
        "10390efc50afa6f039403e432c87dbbfcfe8e230a12b3a39aa69f9d2f36d52f5")
    for table in NEW:
        assert f"CREATE TABLE IF NOT EXISTS {table} (" in pg._SCHEMA_V7
    assert "ALTER TABLE" not in pg._SCHEMA_V7
    assert "DROP" not in pg._SCHEMA_V7


def test_an_old_sqlite_file_gains_the_tables(tmp_path, on, capsys):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(str(path))
    raw.executescript(BEFORE)
    raw.execute("INSERT INTO users (id, email, created_at, updated_at) "
                "VALUES ('user_a', 'person@example.com', 1.5, 2.5)")
    raw.commit()
    raw.close()
    conn = on(path)
    have = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert set(NEW) <= have
    assert accounts.get_user("user_a")["email"] == "person@example.com"
    # What keeps a second order out is there, too.
    indexes = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index'")}
    assert {"orders_one_pending", "orders_one_booked", "orders_token"
            } <= indexes


def test_postgres_adds_v7_beside_an_older_container(pg_server, monkeypatch):
    # (v10 adds a column to an older table: test_modal_month.py.)
    monkeypatch.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:9])
    database = pg.Database(pg_server.fresh(), max_size=4)
    try:
        with monkeypatch.context() as old:
            old.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:6])
            assert database.apply_schema() == [1, 2, 3, 4, 5, 6]
        known = [t for t in pg.TABLES if t not in NEW]
        before = shape(database, known)
        # (v8, an index, comes with it: test_schema_v8.py.)
        assert database.apply_schema() == [7, 8, 9]
        assert shape(database, known) == before
        assert set(shape(database, NEW)) == set(NEW)
        assert database.apply_schema() == []
        # The older container goes on, and restarts on the newer schema.
        with monkeypatch.context() as old:
            old.setattr(pg, "MIGRATIONS", pg.MIGRATIONS[:6])
            assert database.apply_schema() == []
            assert pg.PgJobStore(database).create(
                "/in.mp4", {}, owner_id="user_a").owner_id == "user_a"
    finally:
        database.close()


def test_v7_comes_back_where_it_is_recorded_but_missing(pg_server, capsys):
    """A dump of an older release restored over a newer database."""
    database = pg.Database(pg_server.fresh(), max_size=4)
    try:
        database.apply_schema()
        with database.connection() as conn:
            conn.execute("DROP TABLE orders, mails")
        capsys.readouterr()
        assert database.apply_schema() == [7]
        assert "schema v7 is recorded, but its tables" in \
            capsys.readouterr().out
        assert shape(database, ("orders",))["orders"]
        assert database.apply_schema() == []
    finally:
        database.close()


# ── a customer's rows on the move ────────────────────────────────────


def test_the_move_to_postgres_keeps_every_letter(pg_server, tmp_path, on,
                                                 monkeypatch, clock):
    clock.set(NOW)
    path = tmp_path / "cleo_jobs.db"
    on(path)
    jobs.JobStore()._conn.close()
    a_customers_rows(monkeypatch)
    want = everything()
    assert all(want[t] for t in NEW)
    database = pg.Database(pg_server.fresh(), max_size=4)
    try:
        database.apply_schema()
        result = pg_cutover.migrate_if_needed(database, str(path))
        assert result.status == "migrated"
        assert {t: result.counts[t] for t in NEW} == {
            t: len(want[t]) for t in NEW}
        on(database)
        assert everything() == want
        # And they can be moved on there.
        [order] = [o for o in want["orders"] if o["state"] == "open"]
        assert contracts.order_move(order["id"], "open", "closed",
                                    end_reason="unpaid")
        assert contracts.contract_of("user_a")["plan"] == "pro"
        assert accounts.entitlement("user_a").plan == "pro"
    finally:
        database.close()


def test_the_nightly_dump_keeps_every_letter(pg_server, tmp_path, on,
                                             monkeypatch, clock):
    clock.set(NOW)
    source = pg.Database(pg_server.fresh(), max_size=4)
    target_url = pg_server.fresh()
    try:
        source.apply_schema()
        on(source)
        a_customers_rows(monkeypatch)
        want = everything()
        dump = tmp_path / "dump.sql.gz"
        counts = pg_backup.export(source, str(dump))
        assert {t: counts[t] for t in NEW} == {t: len(want[t]) for t in NEW}
        with gzip.open(dump, "rt", encoding="utf-8") as f:
            assert "COPY orders (id, user_id, test_mode" in f.read()
        assert pg_backup.restore(target_url, str(dump)) == counts
        target = pg.Database(target_url, max_size=4)
        try:
            on(target)
            assert everything() == want
        finally:
            target.close()
    finally:
        source.close()


# ── both databases judge the same ────────────────────────────────────


def test_the_two_databases_refuse_the_same_rows(pg_server, tmp_path, on,
                                                monkeypatch):
    """The unique indexes are what keeps two orders out: they must hold on
    both."""
    def tries() -> list:
        out = []
        base = {"user_id": "user_a", "kind": "new", "plan": "pro",
                "amount": 2999, "currency": "EUR", "due": 2999, "texts": {},
                "texts_version": "v", "ticks": {}, "ordered_at": time.time()}
        for token, state, user in (
                ("a", "open", "user_a"), ("b", "open", "user_a"),
                ("a", "closed", "user_a"), ("c", "paid", "user_a"),
                ("d", "booked", "user_a"), ("e", "booked", "user_a"),
                ("f", "closed", "user_a"), ("a", "open", "user_b")):
            row = contracts.order_add({**base, "user_id": user,
                                       "token": token, "state": state})
            out.append(row is not None)
        return out
    want = [True, False, False, False, True, False, True, True]
    on(tmp_path / "one.db")
    assert tries() == want
    database = pg.Database(pg_server.fresh(), max_size=4)
    try:
        database.apply_schema()
        on(database)
        assert tries() == want
    finally:
        database.close()
