"""The spend ledger by account (phase 2, WP0a): costs.tracking books one
`spend` row per paid stage when it ends — the job's owner at the stage's
start, the providers' USD (Groq + Claude + Modal) apart from the Railway
estimate, the cost-test flag — next to the job_events "spend" row it
still writes (GET /admin/costs and the daily spend cap read that one).
A failed booking never fails the stage. The stores' reads (spend_rows,
spend_sum) and the 90-day pruning give the same answers on SQLite and
Postgres. The ledger books whatever the phase-2 switches say: history
exists before the per-account guard is switched on.
"""
from __future__ import annotations

import math
import time
from types import SimpleNamespace

import pytest

from backend import costs, jobs
from backend.jobs import store

DAY = 86400.0


def _spend_events(job_id: str) -> list[dict]:
    return [e["data"] for e in store.events(0, kinds=("spend",))
            if e["job_id"] == job_id]


def _ledger(job_id: str) -> list[dict]:
    return [r for r in store.spend_rows(0, include_tests=True)
            if r["job_id"] == job_id]


# ── costs.tracking books it ──────────────────────────────────────────

def test_each_stage_books_one_row_with_its_owner_and_the_split():
    job = store.create(None, {}, owner_id="user_a", filename="a.mp4")
    before = time.time()
    with costs.tracking(job.id, "analyze"):
        costs.record_groq(600.0)
        costs.record_claude("claude-haiku-4-5", SimpleNamespace(
            input_tokens=1000, output_tokens=100))
    with costs.tracking(job.id, "render"):
        costs.record_modal(60.0)
    analyze, render = _ledger(job.id)
    groq = 600 * costs.RATES["groq_whisper_s"]
    claude = 1000 * costs.RATES["claude-haiku-4-5:in"] \
        + 100 * costs.RATES["claude-haiku-4-5:out"]
    modal = 60 * (8 * costs.RATES["modal_core_s"]
                  + 8 * costs.RATES["modal_gib_s"])
    assert analyze["stage"] == "analyze" and render["stage"] == "render"
    assert analyze["owner_id"] == render["owner_id"] == "user_a"
    assert analyze["usd_providers"] == pytest.approx(groq + claude, abs=1e-9)
    assert render["usd_providers"] == pytest.approx(modal, abs=1e-9)
    assert analyze["test"] is False and render["test"] is False
    assert before <= analyze["at"] <= render["at"] <= time.time() + 1
    assert len(analyze["id"]) == 32 and analyze["id"] != render["id"]
    # Railway (process CPU + RAM estimate) apart, the same as on the job.
    stored = store.get(job.id).costs
    assert analyze["usd_railway"] > 0 and render["usd_railway"] > 0
    assert analyze["usd_railway"] + render["usd_railway"] == pytest.approx(
        stored["usd_railway"], rel=1e-9)
    assert analyze["usd_providers"] + render["usd_providers"] == \
        pytest.approx(stored["usd_total"] - stored["usd_railway"], rel=1e-9)
    # The job_events row is still written, with the same total.
    ev_analyze, ev_render = _spend_events(job.id)
    assert ev_analyze["usd"] == pytest.approx(
        analyze["usd_providers"] + analyze["usd_railway"], abs=1e-6)
    assert ev_render["usd"] == pytest.approx(
        render["usd_providers"] + render["usd_railway"], abs=1e-6)


def test_the_owner_is_the_one_at_the_stage_start():
    """Deleted while the stage ran (its row gone): still booked, to the
    owner it had. An anonymous job books no owner — also when someone
    claims it meanwhile (the paid work started anonymous)."""
    gone = store.create(None, {}, owner_id="user_b")
    with costs.tracking(gone.id, "render"):
        store.delete(gone.id)
        costs.record_modal(30.0)
    [row] = _ledger(gone.id)
    assert store.get(gone.id) is None
    assert row["owner_id"] == "user_b" and row["usd_providers"] > 0
    assert len(_spend_events(gone.id)) == 1

    anon = store.create(None, {})
    with costs.tracking(anon.id, "analyze"):
        assert store.claim(anon.id, "user_c") == "user_c"
        costs.record_groq(60.0)
    [row] = _ledger(anon.id)
    assert row["owner_id"] is None

    # A stage of a job that doesn't exist (any more): no owner either.
    with costs.tracking("0123456789ab", "span"):
        costs.record_groq(10.0)
    [row] = _ledger("0123456789ab")
    assert row["owner_id"] is None and row["stage"] == "span"


def test_cost_test_jobs_are_flagged():
    test = store.create(None, {"_cost_test": True}, owner_id="user_a")
    with costs.tracking(test.id, "analyze"):
        costs.record_groq(60.0)
    real = store.create(None, {}, owner_id="user_a")
    with costs.tracking(real.id, "spec_render"):
        costs.record_modal(5.0)
    assert _ledger(test.id)[0]["test"] is True
    assert _ledger(real.id)[0]["test"] is False
    assert [r["job_id"] for r in store.spend_rows(0)] == [real.id]
    assert _spend_events(test.id)[0]["test"] is True


def test_a_failed_booking_never_fails_the_stage(monkeypatch, capsys):
    job = store.create(None, {}, owner_id="user_a")

    def down(*args, **kwargs):
        raise RuntimeError("database down")
    with monkeypatch.context() as m:
        m.setattr(store, "record_spend", down)
        with costs.tracking(job.id, "analyze"):
            costs.record_groq(60.0)
    assert store.get(job.id).costs["usd_groq"] > 0       # merged as before
    assert len(_spend_events(job.id)) == 1                # still booked
    out = capsys.readouterr().out
    assert f"[costs] booking the spend of {job.id} in the ledger failed: " \
           "RuntimeError" in out
    assert "user_a" not in out and "database down" not in out
    # The other way round: the ledger row is written without the event.
    with monkeypatch.context() as m:
        m.setattr(store, "record_event", down)
        with costs.tracking(job.id, "render"):
            costs.record_modal(5.0)
    assert [r["stage"] for r in _ledger(job.id)] == ["render"]
    assert len(_spend_events(job.id)) == 1


def test_the_ledger_books_whatever_the_switches_say(monkeypatch):
    """No switch turns it on: production fills it from the first deploy."""
    for name, value in (("CLEO_COST_GUARD", "off"),
                        ("CLEO_ACCESS_GATE", "off")):
        monkeypatch.setenv(name, value)
    job = store.create(None, {}, owner_id="user_a")
    with costs.tracking(job.id, "analyze"):
        costs.record_groq(60.0)
    assert len(_ledger(job.id)) == 1


# ── the stores ───────────────────────────────────────────────────────

def test_record_spend_defaults_and_bad_numbers():
    now = time.time()
    rid = store.record_spend({"stage": "analyze", "owner_id": "user_a"})
    [row] = store.spend_rows(0)
    assert row["id"] == rid and len(rid) == 32
    assert now - 5 <= row["at"] <= time.time() + 1
    assert (row["job_id"], row["usd_providers"], row["usd_railway"],
            row["test"]) == (None, 0.0, 0.0, False)
    store.record_spend({"id": "s-nan", "stage": "render", "at": now,
                        "usd_providers": float("nan"),
                        "usd_railway": float("inf")})
    store.record_spend({"id": "s-neg", "stage": "render", "at": now,
                        "usd_providers": -1.0, "usd_railway": "0.5"})
    rows = {r["id"]: r for r in store.spend_rows(0)}
    assert (rows["s-nan"]["usd_providers"], rows["s-nan"]["usd_railway"]) \
        == (0.0, 0.0)
    assert (rows["s-neg"]["usd_providers"], rows["s-neg"]["usd_railway"]) \
        == (0.0, 0.5)
    with pytest.raises(ValueError):
        store.record_spend({"usd_providers": 1.0})          # no stage


NOW = 1_790_000_000.0


def _scenario(st) -> dict:
    """The same bookings and questions on any store."""
    rows = [
        ("s0", NOW - 40 * DAY, "user_a", "analyze", 9.0, 0.5, False),
        ("s1", NOW - 20 * DAY, "user_a", "render", 1.25, 0.25, False),
        ("s2", NOW - 3600, "user_a", "analyze", 0.5, 0.01, False),
        ("s3", NOW - 1800, "user_b", "span", 2.0, 0.0, False),
        ("s4", NOW - 600, None, "analyze", 0.75, 0.02, False),
        ("s5", NOW - 300, "user_a", "render", 4.0, 0.1, True),
        ("s6", NOW - 60, "owner_1", "spec_render", 3.0, 0.05, False),
    ]
    for rid, at, owner, stage, providers, railway, test in rows:
        st.record_spend({"id": rid, "at": at, "owner_id": owner,
                         "job_id": f"job_{rid}", "stage": stage,
                         "usd_providers": providers, "usd_railway": railway,
                         "test": test})

    def ids(found):
        return [r["id"] for r in found]
    return {
        "day": ids(st.spend_rows(NOW - DAY)),
        "a_30d": ids(st.spend_rows(NOW - 30 * DAY, owner_id="user_a")),
        "a_30d_tests": ids(st.spend_rows(NOW - 30 * DAY, owner_id="user_a",
                                         include_tests=True)),
        "ab_30d": ids(st.spend_rows(NOW - 30 * DAY,
                                    owner_ids=["user_b", "user_a", "", None,
                                               "user_x"])),
        "no_owners": ids(st.spend_rows(0, owner_ids=[])),
        "all": st.spend_rows(0, include_tests=True),
        "first": ids(st.spend_rows(0, include_tests=True, limit=1)),
        "day_first_two": ids(st.spend_rows(NOW - DAY, include_tests=True,
                                           limit=2)),
        "sum_day": st.spend_sum(NOW - DAY),
        "sum_day_no_owner": st.spend_sum(NOW - DAY,
                                         exclude_owner_ids={"owner_1"}),
        "sum_day_tests": st.spend_sum(NOW - DAY, include_tests=True),
        "sum_30d": st.spend_sum(NOW - 30 * DAY,
                                exclude_owner_ids=["owner_1", "user_b"]),
        "sum_none": st.spend_sum(NOW + 1),
    }


def _prune(st) -> dict:
    """The 90-day pruning on the same bookings (_scenario's): s0 is the
    only one older than 30 days."""
    return {"pruned": st.prune_events(NOW - 30 * DAY),
            "left": [r["id"] for r in st.spend_rows(0, include_tests=True)],
            "again": st.prune_events(NOW - 30 * DAY)}


def _deleted(st) -> dict:
    """Two accounts were deleted: what user_a's cost goes on counting for
    somebody (accounts.stand_in), user_b's for nobody; and a month later."""
    def booked():
        return {r["id"]: (r["owner_id"], r["job_id"])
                for r in st.spend_rows(0, include_tests=True)}
    moved = (st.spend_move("user_a", "entry:1"), st.spend_move("user_b", None),
             st.spend_move("user_x", "entry:1"), booked())
    return {"moved": moved, "sum": st.spend_sum(0),
            "unnamed": st.spend_unname("entry:", NOW - DAY),
            "later": booked(), "sum_later": st.spend_sum(0)}


def _check(got: dict) -> None:
    assert got["day"] == ["s2", "s3", "s4", "s6"]       # oldest first
    assert got["a_30d"] == ["s1", "s2"]
    assert got["a_30d_tests"] == ["s1", "s2", "s5"]
    assert got["ab_30d"] == ["s1", "s2", "s3"]           # several accounts
    assert got["no_owners"] == []                         # none: nothing
    assert got["first"] == ["s0"]
    assert got["day_first_two"] == ["s2", "s3"]          # limit: oldest
    # Providers only (Railway is an estimate, never a limit); tests out
    # unless asked; the owner's spend out of the breaker's sum, but
    # anonymous spend (no owner) stays in it.
    assert got["sum_day"] == pytest.approx(0.5 + 2.0 + 0.75 + 3.0)
    assert got["sum_day_no_owner"] == pytest.approx(0.5 + 2.0 + 0.75)
    assert got["sum_day_tests"] == pytest.approx(0.5 + 2.0 + 0.75 + 3.0 + 4.0)
    assert got["sum_30d"] == pytest.approx(1.25 + 0.5 + 0.75)
    assert got["sum_none"] == 0.0
    s5 = {r["id"]: r for r in got["all"]}["s5"]
    assert s5 == {"id": "s5", "at": pytest.approx(NOW - 300),
                  "owner_id": "user_a", "job_id": "job_s5",
                  "stage": "render", "usd_providers": 4.0,
                  "usd_railway": 0.1, "test": True}
    assert [type(r["test"]) for r in got["all"]] == [bool] * 7


def test_reads_on_the_suite_database():
    _check(_scenario(store))


def test_both_stores_give_the_same_answers(pg_server, tmp_path, monkeypatch):
    pg = pytest.importorskip("backend.pg")
    monkeypatch.setenv("CLEO_JOB_DB", str(tmp_path / "jobs.db"))
    lite = jobs.JobStore()
    database = pg.Database(pg_server.fresh(), max_size=2)
    try:
        database.apply_schema()
        on_sqlite = _scenario(lite)
        on_pg = _scenario(pg.PgJobStore(database))
        pruned = (_prune(lite), _prune(pg.PgJobStore(database)))
        deleted = (_deleted(lite), _deleted(pg.PgJobStore(database)))
    finally:
        lite._conn.close()
        database.close()
    _check(on_sqlite)
    _check(on_pg)
    assert pruned[0] == pruned[1] == {
        "pruned": 1, "left": ["s1", "s2", "s3", "s4", "s5", "s6"],
        "again": 0}
    assert deleted[0] == deleted[1]
    count, none, unknown, rows = deleted[0]["moved"]
    assert (count, none, unknown) == (3, 1, 0)
    assert rows == {**{i: ("entry:1", None) for i in ("s1", "s2", "s5")},
                    "s3": (None, None), "s4": (None, "job_s4"),
                    "s6": ("owner_1", "job_s6")}
    assert deleted[0]["unnamed"] == 1
    assert deleted[0]["later"] == {**rows, "s1": (None, None)}
    assert deleted[0]["sum"] == deleted[0]["sum_later"]
    for got in (on_sqlite, on_pg):
        for r in got["all"]:
            r["at"] = round(r["at"], 3)
    assert on_sqlite == on_pg


def test_pruning_takes_the_ledger_with_the_events():
    """main._hourly prunes job_events after EVENTS_KEEP_DAYS (90): the
    spend rows go with them (the guard needs 30 days, the dashboard 30)."""
    now = time.time()
    keep = now - jobs.EVENTS_KEEP_DAYS * DAY
    store.record_event("render_done", "old", {}, at=now - 100 * DAY)
    store.record_event("render_done", "new", {}, at=now - 10)
    store.record_spend({"id": "old", "at": now - 91 * DAY, "stage": "render",
                        "usd_providers": 1.0})
    store.record_spend({"id": "edge", "at": keep + 60, "stage": "render",
                        "usd_providers": 1.0})
    store.record_spend({"id": "new", "at": now - 10, "stage": "render"})
    assert store.prune_events(keep) == 2          # one event + one booking
    assert [e["job_id"] for e in store.events(0)] == ["new"]
    assert [r["id"] for r in store.spend_rows(0)] == ["edge", "new"]
    assert store.prune_events(keep) == 0


def test_spent_fixture_books_rows(spent):
    row = spent("user_a", 2.5, ago=3600, stage="render")
    spent("user_a", 1.0, ago=2 * DAY, test=True)
    spent(None, 0.5)
    assert row["owner_id"] == "user_a" and row["usd_providers"] == 2.5
    assert row["stage"] == "render" and row["test"] is False
    assert math.isclose(row["at"], time.time() - 3600, abs_tol=5)
    assert store.spend_sum(time.time() - DAY) == pytest.approx(3.0)
    assert store.spend_sum(0, include_tests=True) == pytest.approx(4.0)


def test_ledger_rows_are_gone_in_the_next_test_1(spent):
    spent("user_a", 1.0)


def test_ledger_rows_are_gone_in_the_next_test_2():
    assert store.spend_rows(0, include_tests=True) == []
