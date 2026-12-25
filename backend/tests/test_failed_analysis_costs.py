"""An analysis that fails gives its minutes back, and what it cost still
counts: every attempt is booked to the account of the upload, however it
ended, and the per-account budget (backend/guard.py) holds for uploads that
fail as for any others - so nothing else has to look at how often somebody's
uploads fail."""
from __future__ import annotations

import pytest

from backend import accounts, costs, guard, modal_analyze, pipeline
from backend import taskq
from backend.jobs import store
from test_wp4_modal_ingest import (  # noqa: F401 (fixtures)
    FunctionTimeoutError, _r2_upload_job, _settle, analysis, fake_modal,
    leader, modal_on, queue_on, ts)

pytestmark = pytest.mark.no_task_leader

ME = "user_a"


def _killed() -> BaseException:
    """What a call says whose container is gone (out of memory, a crash)."""
    return RuntimeError("the container was killed")


def _booked() -> list[dict]:
    return store.spend_rows(0, owner_ids=[ME])


# what the container does (analysis), what Modal's call does, the attempts
ENDS = {
    "a file nothing can read": (
        [pipeline.UnusableMediaError("ffmpeg: no picture")], [], 1),
    "no speech in it": ([pipeline.NoSpeechError(speech_seconds=0.0)], [], 1),
    "ffmpeg fails each time": ([RuntimeError("ffmpeg failed")] * 3, [], 3),
    "the container is killed": ([], [_killed(), _killed(), _killed()], 3),
    "nothing is heard of it": ([], ["hang"] * 3, 3),
    "Modal's time limit": ([], [FunctionTimeoutError("7200 s")], 1),
}


@pytest.mark.parametrize("end", ENDS)
def test_every_attempt_counts_and_the_minutes_come_back(
        leader, analysis, modal_on, r2, auth_on, monkeypatch, end):  # noqa: F811
    monkeypatch.setenv("CLEO_MODAL_LIFE_START_S", "0.3")
    in_container, calls, attempts = ENDS[end]
    analysis["plan"], modal_on.plan = list(in_container), list(calls)
    job, tid = _r2_upload_job(r2, owner=ME, seconds=600)
    _settle(leader)
    assert store.get(job.id).status == "error"
    assert ts().get(tid).attempts == attempts
    booked = _booked()
    assert len(booked) == attempts
    assert all(r["usd_providers"] > 0 and r["stage"] == "analyze"
               for r in booked)
    assert guard.user_spend(ME)["usd_24h"] == pytest.approx(
        sum(r["usd_providers"] for r in booked), abs=0.01)
    assert accounts.get_usage(job.id)["refunded"]


def test_a_refusal_in_the_container_counts_too(
        leader, analysis, modal_on, r2, auth_on, monkeypatch):  # noqa: F811
    """Too long, by the container's own look: nothing charged."""
    monkeypatch.setattr(modal_analyze, "measure_s", lambda p: 99_999.0)
    job, _ = _r2_upload_job(r2, owner=ME, settings={
        "_measure_length": True, "_charge": "enforce"})
    _settle(leader)
    assert store.get(job.id).error_code == "video_too_long"
    assert [r["usd_providers"] > 0 for r in _booked()] == [True]
    assert accounts.get_usage(job.id) is None


def test_uploads_that_fail_meet_the_days_budget(
        client, leader, analysis, modal_on, r2, guard,  # noqa: F811
        monkeypatch):
    """As anybody's that works a lot: 429 usage_limit, and when it goes
    on. No minute is used."""
    guard("on")
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")

    def start(user=ME):
        return client.post("/uploads/presign", headers={"X-Test-User": user},
                           json={"filename": "a.mp4", "size": 1234})

    def costly(output_dir):
        costs.merge({"usd_claude": 12.0})
        raise pipeline.UnusableMediaError("ffmpeg: no picture")
    for _ in range(2):              # of 22.50 USD in 24 hours
        assert start().status_code == 200
        analysis["plan"] = [costly]
        job, tid = _r2_upload_job(r2, owner=ME, seconds=600)
        _settle(leader)
        assert ts().get(tid).error_code == taskq.CONTENT
        assert accounts.get_usage(job.id)["refunded"]
    r = start()
    assert (r.status_code, r.json()["code"]) == (429, "usage_limit")
    assert r.json()["params"]["scope"] == "day"
    assert start("user_b").status_code == 200
