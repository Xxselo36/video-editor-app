"""What tells the operator something is wrong (launch audit 2026-11-30,
#7 #9 #10 #24 #26): GET /status for an external uptime monitor (200
always, never cached, codes only), the provider key checks behind its
anthropic_key / groq_key (backend/provider_keys.py, also in GET
/admin/capacity and ops-inspect), the limits ops-inspect prints as they
hold, the ERROR lines of a missing Anthropic key and of failed backups
and retention sweeps, and no API docs in production."""
from __future__ import annotations

import importlib.util
import io
import logging
import threading
import time
import urllib.error
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.main as M
from backend import accounts, pg_backup, pipeline, provider_keys, taskq
from backend.jobs import store
from conftest import REAL_KEY_PROBE

ADMIN = {"X-Admin-Token": "s3cret"}
REAL_STALE = pg_backup.stale


@pytest.fixture(autouse=True)
def backup_fresh(monkeypatch):
    """The nightly dump is fresh: the suite's Postgres has none (its own
    test is in test_pg_backup)."""
    monkeypatch.setattr(pg_backup, "stale", lambda now=None: False)


@pytest.fixture
def keys_ok(monkeypatch):
    """Both keys set and accepted (checked once, here)."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key")
    monkeypatch.setattr(provider_keys, "probe", lambda provider, key: "ok")
    assert provider_keys.states(wait=True) == {"anthropic": "ok",
                                               "groq": "ok"}


def _status(client):
    """GET /status from fresh checks (in production: once a minute)."""
    M._STATUS.update(at=float("-inf"), alerts=None)
    M._SPEND["at"] = float("-inf")
    r = client.get("/status")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    assert set(body) == {"status", "alerts"}
    assert body["status"] == ("ALERT" if body["alerts"] else "ALL_OK")
    assert set(body["alerts"]) <= set(M.STATUS_CODES)
    return body["alerts"]


# ── GET /status ──────────────────────────────────────────────────────


def test_all_ok(client, keys_ok):
    r = client.get("/status")
    assert (r.status_code, r.json()) == (200, {"status": "ALL_OK",
                                               "alerts": []})
    assert r.headers["cache-control"] == "no-store"
    assert "ALL_OK" in r.text                  # the monitor's keyword


def test_a_missing_key_is_an_alert(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert _status(client) == ["anthropic_key", "groq_key"]
    r = client.get("/status")
    assert r.json() == {"status": "ALERT",
                        "alerts": ["anthropic_key", "groq_key"]}


def test_a_rejected_key_is_an_alert_a_failed_check_is_not(client, keys_ok,
                                                          monkeypatch):
    provider_keys._reset_for_tests()
    monkeypatch.setattr(provider_keys, "probe", lambda provider, key: (
        "rejected" if provider == "anthropic" else "error"))
    provider_keys.states(wait=True)
    assert _status(client) == ["anthropic_key"]


def _spent(usd, test=False):
    store.record_event("spend", "0123456789ab",
                       {"usd": usd, "stage": "render",
                        **({"test": True} if test else {})})


def test_spend_alerts(client, keys_ok, monkeypatch):
    """spend_high from CLEO_SPEND_ALERT_USD_PER_DAY (default 10),
    spend_cap while the daily cap refuses uploads — the cost tests' own
    spend left out of both."""
    monkeypatch.setenv("CLEO_SPEND_ALERT_USD_PER_DAY", "2")
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "5")
    _spent(1.0)
    _spent(100.0, test=True)
    assert _status(client) == []
    _spent(1.5)
    assert _status(client) == ["spend_high"]
    _spent(3.0)
    assert _status(client) == ["spend_high", "spend_cap"]
    monkeypatch.setenv("CLEO_SPEND_ALERT_USD_PER_DAY", "0")       # off
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "0")
    assert _status(client) == []
    monkeypatch.delenv("CLEO_SPEND_ALERT_USD_PER_DAY")
    assert M._spend_alert_usd() == 10
    assert _status(client) == []                  # 5.5 under 10


def _groq_said(left, limit=100, ago=60.0):
    store.record_event("groq_quota", None, {"limit": limit, "left": left},
                       at=time.time() - ago)


def test_groq_low(client, keys_ok):
    """Under 30 % of the requests Groq allows in 24 h are left, by its
    newest answer; what comes back meanwhile (100 a day: one in 14.4 min)
    counts, and an answer from the day before says nothing any more."""
    assert _status(client) == []                  # nothing heard yet
    _groq_said(5, ago=86400 + 60)
    assert _status(client) == []
    _groq_said(0, ago=8 * 3600)                   # 33 are back since
    assert _status(client) == []
    _groq_said(0, ago=7 * 3600)                   # 29 are
    assert _status(client) == ["groq_low"]
    _groq_said(31)
    assert _status(client) == []
    _groq_said(29)
    assert _status(client) == ["groq_low"]
    _groq_said(199_990, limit=200_000)            # the paid level
    assert _status(client) == []


def _analysis(kind, code=None, test=False, ago=60.0, infra=None):
    data = {"test": test}
    if code:
        data["code"] = code
    if infra is not None:
        data["infra"] = infra
    store.record_event(kind, "0123456789ab", data, at=time.time() - ago)


def test_analyses_failing(client, keys_ok):
    """3 or more of ours in 24 h and over 20 % of those that ended — not
    the uploads' own (no_audio, unreadable_video, …), not cost tests."""
    for _ in range(2):
        _analysis("analysis_failed", "transcription_unavailable")
    for code in ("no_audio", "no_video", "no_speech", "unreadable_video",
                 "video_too_short", "video_too_long"):
        _analysis("analysis_failed", code)
    _analysis("analysis_failed", "modal_failed", test=True)
    _analysis("analysis_failed", "modal_failed", ago=86400 + 60)
    assert _status(client) == []                  # 2 of ours
    _analysis("analysis_failed", "processing_interrupted")
    assert _status(client) == ["analyses_failing"]    # 3 of 3
    for _ in range(12):
        _analysis("analysis_done")
    assert _status(client) == []                  # 3 of 15: 20 %
    _analysis("analysis_failed")                  # no code ("unknown")
    assert _status(client) == ["analyses_failing"]    # 4 of 16


def test_failures_the_worker_calls_ours_count_whatever_their_code(client,
                                                                keys_ok):
    """An ffmpeg that breaks on every upload fails each one as
    unreadable_video — the code of a file that is no video — but the
    worker's own verdict is `infra` (ours): those count, the files that
    really are no video (infra False) don't."""
    for _ in range(3):
        _analysis("analysis_failed", "unreadable_video", infra=False)
    assert _status(client) == []
    for _ in range(3):
        _analysis("analysis_failed", "unreadable_video", infra=True)
    assert _status(client) == ["analyses_failing"]    # 3 of 3 ours


@pytest.mark.parametrize("exc,code,ours", [
    (pipeline.UnusableMediaError("ffmpeg orientation-normalize: no video "
                                 "stream ffmpeg can decode"),
     "unreadable_video", False),
    (pipeline.NoVideoError("ffmpeg orientation-normalize: no video stream, "
                           "only audio"), "no_video", False),
    (pipeline.NoDecoderError("ffmpeg orientation-normalize: this ffmpeg has "
                             "no decoder for the video codec evc"),
     "unreadable_video", True),
], ids=["unusable", "audio_file", "no_decoder"])
def test_the_in_process_path_says_whose_failure_as_the_worker_does(
        client, keys_ok, auth_on, monkeypatch, exc, code, ours):
    """The WP1 path (CLEO_TASK_QUEUE off: the rollback) records what the
    queue's worker records (_never_readable): an upload without a usable
    picture is the file's — refunded all the same, but three of them
    neither alert /status nor count as failed in /admin/metrics; a
    codec this ffmpeg can't decode is ours."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")

    def analyze(**kw):
        raise exc
    monkeypatch.setattr(M, "analyze_only", analyze)
    src = Path(M._WORK_ROOT) / "uploads"
    src.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        f = src / f"in-{time.time_ns()}.mp4"
        f.write_bytes(b"x")
        job = store.create(str(f), {}, owner_id="user_a")
        accounts.charge(job.id, "user_a", 40.0, enforce=False)
        M._run_analyze_inner(job.id)
        assert store.get(job.id).refunded is True
    got = [(e["data"]["code"], e["data"]["infra"], e["data"]["refunded"])
           for e in store.events(0, kinds=["analysis_failed"])]
    assert got == [(code, ours, True)] * 3
    assert _status(client) == (["analyses_failing"] if ours else [])
    m = client.get("/admin/metrics", headers=ADMIN).json()["analysis"]
    assert (m["failed"], m["user_caused"]) == ((3, 0) if ours else (0, 3))


def test_the_monitor_may_ask_with_head(client, keys_ok):
    """An uptime monitor's HTTP(s) check asks with HEAD first (UptimeRobot:
    GET only on its retry), which FastAPI's GET routes answer 405:
    /ready and /status answer it as GET does — and stay one GET each in
    the API schema."""
    assert client.head("/ready").status_code == 200
    r = client.head("/status")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths["/ready"]) == {"get"} and set(paths["/status"]) == {"get"}


@pytest.mark.parametrize("provider", ["groq", "anthropic", "modal"])
def test_an_open_breaker_is_an_alert(client, keys_ok, monkeypatch, provider):
    assert _status(client) == []
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    now = time.time()
    store.tasks.update_breaker(provider, lambda b: taskq.Breaker(
        provider=provider, open_until=now + 600, opens=1, updated_at=now))
    assert _status(client) == ["breaker_open"]
    # half-open (the open time is over, a task probes): no alert
    store.tasks.update_breaker(provider, lambda b: taskq.Breaker(
        provider=provider, open_until=now - 1, opens=1, updated_at=now))
    assert _status(client) == []


def test_a_provider_that_refuses_one_video_is_an_alert(client, keys_ok,
                                                      monkeypatch, clock):
    """One video at night opens no breaker (five failures do), and it
    waits up to two hours: after ten minutes of refusals the owner hears
    of it. A success ends that, and so does nobody asking any more."""
    from backend import leader
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    for wait, alerts in ((0, []), (65, []), (125, []), (245, []),
                         (245, ["breaker_open"])):
        clock.forward(wait)
        leader.note_provider_failure(store.tasks, "modal", reason="limit")
        assert _status(client) == alerts
    assert store.tasks.breaker("modal").opens == 0
    # The owner's view of the queue names who it is ("closed" for the rest).
    shown = M.queue_stats()["breakers"]
    assert {p: (b["state"], b["reason"]) for p, b in shown.items()} == {
        "groq": ("closed", None), "anthropic": ("closed", None),
        "modal": ("refusing", "limit")}
    clock.forward(599)
    assert _status(client) == ["breaker_open"]
    clock.forward(2)
    assert _status(client) == []
    leader.note_provider_failure(store.tasks, "modal")
    assert _status(client) == ["breaker_open"]
    leader.note_provider_success(store.tasks, "modal")
    assert _status(client) == []
    assert M.queue_stats()["breakers"]["modal"]["state"] == "closed"


@pytest.mark.parametrize("provider", ["groq", "anthropic", "modal"])
def test_a_provider_that_answers_nobody_is_an_alert(client, keys_ok,
                                                    monkeypatch, clock,
                                                    provider):
    """After an outage it takes calls again and answers none: no refusal any
    more, no success either, and everybody waits. The owner hears of it once
    somebody has waited ten minutes, not at night with nobody in line
    (before: ALL_OK ten minutes after the last refusal)."""
    from backend import leader
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    now = time.time()
    store.tasks.update_breaker(provider, lambda b: taskq.Breaker(
        provider=provider, open_until=now - 1200, opens=3,
        window_start=now - 3600, updated_at=now - 1500))
    clock.forward(3600)
    assert _status(client) == []
    job = store.create(None, {})
    store.tasks.enqueue(job.id, "ingest", {})
    waits = store.tasks.oldest_queued("ingest")
    clock.set(waits + 590)
    assert _status(client) == []
    clock.set(waits + 610)
    assert _status(client) == ["breaker_open"]
    leader.note_provider_success(store.tasks, provider)
    assert _status(client) == []


def test_no_backup_alert_without_postgres(client, monkeypatch):
    """The SQLite database is the file on the volume: no nightly dump to
    miss (the Postgres case: test_pg_backup)."""
    from backend import db
    if db.active() != "sqlite":
        pytest.skip("the suite runs on Postgres")
    monkeypatch.setattr(pg_backup, "stale", REAL_STALE)
    assert pg_backup.stale() is False
    assert "backup_stale" not in _status(client)


def test_a_stale_backup_is_an_alert(client, keys_ok, monkeypatch):
    """Postgres: no dump in R2 for 36 h (pg_backup.stale, tested with a
    real database in test_pg_backup)."""
    monkeypatch.setattr(M.db, "active", lambda: "postgres")
    monkeypatch.setattr(pg_backup, "stale", lambda now=None: True)
    assert _status(client) == ["backup_stale"]


def test_a_clean_up_that_fails_is_an_alert(client, keys_ok, monkeypatch):
    """Nothing that has expired is deleted then: said until a sweep works
    (the owner's dashboard shows /status's codes)."""
    from backend import admin_api
    ran = []

    def sweep():
        ran.append(1)
        if len(ran) == 1:
            raise RuntimeError("canceling statement due to statement timeout")
    monkeypatch.setattr(M, "sweep_storage", sweep)
    monkeypatch.setattr(M, "purge_expired_jobs", lambda: 0)
    monkeypatch.setattr(pipeline, "sweep_modal_folders", lambda: 0)
    for quiet in ("_sweep_stale_claims", "_exports_maintenance", "_backup_tick",
                  "_settle_lost_jobs", "check_uploads_lifecycle", "_backfill_tick"):
        monkeypatch.setattr(M, quiet, lambda *a, **k: 0)
    monkeypatch.setattr(M.db, "drop_sqlite_copy", lambda *a, **k: None)
    assert _status(client) == []
    M._hourly()
    assert _status(client) == ["cleanup_failing"]
    assert admin_api._WARNING_LEVELS["cleanup_failing"] == "danger"
    M._hourly()
    assert ran == [1, 1] and _status(client) == []


def test_a_check_that_breaks_is_status_error(client, keys_ok, monkeypatch,
                                             capsys):
    def broken(now):
        raise RuntimeError("database gone 0123456789ab")
    monkeypatch.setattr(M, "_analyses_failing", broken)
    assert _status(client) == ["status_error"]
    out = capsys.readouterr().out
    assert "[status] check analyses_failing failed: RuntimeError" in out
    assert "0123456789ab" not in out
    # the spend ledger that can't be read: status_error too
    monkeypatch.undo()
    monkeypatch.setattr(store, "events", lambda *a, **k: (_ for _ in ()).throw(
        RuntimeError("gone")))
    assert "status_error" in _status(client)


def test_status_is_checked_once_a_minute(client, keys_ok, monkeypatch):
    calls = []
    real = M.status_alerts

    def counted(now=None):
        calls.append(1)
        return real(now)
    monkeypatch.setattr(M, "status_alerts", counted)
    M._STATUS.update(at=float("-inf"), alerts=None)
    for _ in range(3):
        assert client.get("/status").json()["status"] == "ALL_OK"
    assert len(calls) == 1
    M._STATUS["at"] -= 61
    client.get("/status")
    assert len(calls) == 2


def test_a_hung_check_answers_status_error(client, monkeypatch):
    """A database that hangs: the answer comes anyway (200, ALERT
    status_error), the next one once the checks are back."""
    gate = threading.Event()

    def hung(now=None):
        assert gate.wait(10)
        return []
    monkeypatch.setattr(M, "status_alerts", hung)
    monkeypatch.setattr(M, "_STATUS_TIMEOUT_S", 0.2)
    M._STATUS.update(at=float("-inf"), alerts=None)
    try:
        r = client.get("/status")
        assert (r.status_code, r.json()) == (200, {
            "status": "ALERT", "alerts": ["status_error"]})
    finally:
        gate.set()
    deadline = time.monotonic() + 5
    while M._STATUS["alerts"] is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert client.get("/status").json() == {"status": "ALL_OK", "alerts": []}


# ── phase 2: the access settings, the cost guard's numbers ───────────


def test_access_config_is_an_alert_never_with_the_defaults(client, keys_ok,
                                                           monkeypatch):
    """access_config: the access settings can't work as set (WP1 says
    why, backend/access.py config_problem); with every switch off it
    never shows. A check that breaks is status_error, as every check."""
    from backend import access
    assert "access_config" in M.STATUS_CODES
    assert access.config_problem() is None
    assert _status(client) == []
    monkeypatch.setattr(access, "config_problem",
                        lambda: "gate_without_identity")
    assert _status(client) == ["access_config"]

    def broken():
        raise RuntimeError("no identity")
    monkeypatch.setattr(access, "config_problem", broken)
    assert _status(client) == ["status_error"]


def test_spend_alerts_follow_the_guard_when_it_is_on(client, keys_ok,
                                                     monkeypatch):
    """CLEO_COST_GUARD=on: spend_high from the guard's 24 h sum (provider
    spend, the owner's included, the cost tests' not) and spend_cap from
    its breaker — no longer the daily cap's ledger sum."""
    from backend import guard
    monkeypatch.setenv("CLEO_SPEND_ALERT_USD_PER_DAY", "50")
    monkeypatch.setenv("CLEO_SPEND_CAP_USD_PER_DAY", "5")
    _spent(80.0)                                   # the old sum: over both
    assert _status(client) == ["spend_high", "spend_cap"]
    box = {"usd": 10.0, "state": "open"}
    monkeypatch.setattr(guard, "mode", lambda: "on")
    monkeypatch.setattr(guard, "status_usd", lambda: box["usd"])
    monkeypatch.setattr(guard, "breaker_state", lambda: box["state"])
    assert _status(client) == []
    box.update(usd=50.0, state="uploads")
    assert _status(client) == ["spend_high", "spend_cap"]
    box.update(usd=None, state="all")             # not known yet
    assert _status(client) == ["spend_cap"]


# ── the provider keys (backend/provider_keys.py) ─────────────────────


class _Answer(io.BytesIO):
    def __init__(self, status):
        super().__init__(b"{}")
        self.status = status


def _urlopen(monkeypatch, outcome):
    """urllib's urlopen for provider_keys: `outcome` an HTTP status, or
    an exception to raise. Returns the requests it got."""
    seen = []

    def urlopen(req, timeout=None):
        seen.append(req)
        if isinstance(outcome, BaseException):
            raise outcome
        if outcome >= 400:
            raise urllib.error.HTTPError(req.full_url, outcome, "no", {},
                                         io.BytesIO(b""))
        return _Answer(outcome)
    monkeypatch.setattr(provider_keys.urllib.request, "urlopen", urlopen)
    return seen


@pytest.mark.parametrize("outcome,state", [
    (200, "ok"), (401, "rejected"), (403, "rejected"), (429, "error"),
    (500, "error"), (urllib.error.URLError("dns"), "error"),
    (TimeoutError(), "error")])
def test_the_key_check_costs_nothing(monkeypatch, outcome, state):
    """Listing the provider's models (the sign-in service: its key set):
    free, and a 401/403 says the key is refused."""
    seen = _urlopen(monkeypatch, outcome)
    assert REAL_KEY_PROBE("anthropic", "sk-ant-k") == state
    assert REAL_KEY_PROBE("groq", "gsk_k") == state
    assert REAL_KEY_PROBE("clerk", "sk_k") == state
    a, g, c = seen
    assert a.full_url == "https://api.anthropic.com/v1/models?limit=1"
    assert a.get_method() == "GET" and a.get_header("X-api-key") == "sk-ant-k"
    assert a.get_header("Anthropic-version") == "2023-06-01"
    assert g.full_url == "https://api.groq.com/openai/v1/models"
    assert g.get_header("Authorization") == "Bearer gsk_k"
    assert c.full_url == "https://api.clerk.com/v1/jwks"
    assert c.get_method() == "GET"
    assert c.get_header("Authorization") == "Bearer sk_k"
    # (Clerk and Groq refuse Python's default name whatever the key.)
    assert all(r.get_header("User-agent") == "cleocuts-status" for r in seen)


def test_key_states_hourly_in_the_background(monkeypatch):
    checks = []

    def check(provider, key):
        checks.append((provider, key))
        return "ok"
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert provider_keys.state("groq", check=check) == "missing"
    monkeypatch.setenv("GROQ_API_KEY", "gsk_one")
    # the first check runs in a thread: GET /status never waits for it
    assert provider_keys.state("groq", check=check) == "unchecked"
    deadline = time.monotonic() + 5
    while provider_keys.state("groq", check=check) != "ok":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert checks == [("groq", "gsk_one")]
    # within the hour: no new check
    assert provider_keys.state("groq", wait=True, check=check) == "ok"
    assert len(checks) == 1
    # a new key (a redeploy with another one): checked at once
    monkeypatch.setenv("GROQ_API_KEY", "gsk_two")
    assert provider_keys.state("groq", wait=True, check=check) == "ok"
    assert checks[-1] == ("groq", "gsk_two")
    # an hour later: again
    monkeypatch.setattr(provider_keys, "CHECK_EVERY_S", 0.0)
    provider_keys.state("groq", wait=True, check=check)
    assert len(checks) == 3


def test_a_rejected_key_is_an_error_line_without_the_key(monkeypatch,
                                                        caplog, capsys):
    caplog.set_level(logging.ERROR, logger="backend.provider_keys")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-very-secret")
    assert provider_keys.state("anthropic", wait=True,
                               check=lambda p, k: "rejected") == "rejected"
    lines = [r.getMessage() for r in caplog.records]
    assert lines == ["[keys] ANTHROPIC_API_KEY REJECTED by anthropic "
                     "(401/403) — set a valid key on Railway"]
    assert "very-secret" not in capsys.readouterr().out
    assert provider_keys.bad("rejected") and provider_keys.bad("missing")
    assert not any(provider_keys.bad(s) for s in ("ok", "error",
                                                  "unchecked"))


def test_a_missing_anthropic_key_is_an_error_line_at_startup(monkeypatch,
                                                             caplog):
    """Without the key every export comes without post text, hashtags
    and bonus clips — before, without a word in the log."""
    caplog.set_level(logging.ERROR, logger="backend.llm")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    M._log_llm_key()
    assert caplog.records == []
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    M._log_llm_key()
    [rec] = caplog.records
    assert rec.getMessage().startswith("[llm] ANTHROPIC_API_KEY is not set")


# ── GET /admin/capacity and what ops-inspect prints of it ────────────


def _ops_inspect():
    path = (Path(__file__).resolve().parents[2] / ".github" / "scripts"
            / "ops_inspect.py")
    spec = importlib.util.spec_from_file_location("ops_inspect_status", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_capacity_prints_the_limits_in_force_and_the_keys(client,
                                                          monkeypatch):
    """With the task queue and the Modal analysis: the queue's own limits
    (200 waiting, 20 at once — before, the WP1 defaults 20 / 2 printed),
    the per-user cap marked as signed-in only, and the key states."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    monkeypatch.setenv("CLEO_TASK_QUEUE", "1")
    monkeypatch.setenv("CLEO_EXECUTOR_INGEST", "modal")
    for k in ("CLEO_MAX_QUEUE", "CLEO_MAX_RUNNING_INGEST",
              "CLEO_MAX_ACTIVE_PER_USER", "CLEO_MAX_RUNNING_RENDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(provider_keys, "probe", lambda p, k: "rejected")
    provider_keys.states(wait=True)
    body = client.get("/admin/capacity", headers=ADMIN).json()
    limits = body["limits"]
    assert limits["CLEO_MAX_QUEUE"] == 200 == body["work"]["max_queue"]
    assert limits["CLEO_MAX_RUNNING_INGEST"] == 20
    assert limits["CLEO_MAX_RUNNING_RENDER"] == taskq.running_limit("render")
    assert "CLEO_MAX_ANALYZE" not in limits and "CLEO_MAX_RENDER" not in limits
    assert limits["CLEO_MAX_ACTIVE_PER_USER"] == 2
    assert body["limit_scope"] == {"CLEO_MAX_ACTIVE_PER_USER":
                                   "signed_in_only"}
    assert body["keys"] == {"anthropic": "rejected", "groq": "missing"}
    assert "sk-ant-x" not in str(body)
    text = "\n".join(_ops_inspect().report(body))
    assert "  CLEO_MAX_QUEUE = 200" in text
    assert "  CLEO_MAX_RUNNING_INGEST = 20" in text
    assert ("  CLEO_MAX_ACTIVE_PER_USER = 2 (signed-in only: no cap per "
            "anonymous visitor, OPERATIONS.md)") in text
    assert "== provider keys (Railway) ==" in text
    assert "  anthropic: REJECTED by the provider (401/403)" in text
    # The sign-in service's key: with accounts on.
    monkeypatch.setenv("CLERK_ISSUER", "https://clerk.example.com")
    monkeypatch.setenv("CLERK_SECRET_KEY", "sk-clerk-x")
    provider_keys.state("clerk", wait=True)
    body = client.get("/admin/capacity", headers=ADMIN).json()
    assert body["keys"] == {"anthropic": "rejected", "groq": "missing",
                            "clerk": "rejected"}
    assert "sk-clerk-x" not in str(body)
    assert ("  clerk: REJECTED by the provider (401/403)"
            in "\n".join(_ops_inspect().report(body)))
    assert "  groq: MISSING (env var not set)" in text
    # without the queue: the WP1 slots, as before
    monkeypatch.delenv("CLEO_TASK_QUEUE")
    limits = client.get("/admin/capacity", headers=ADMIN).json()["limits"]
    assert "CLEO_MAX_ANALYZE" in limits and "CLEO_MAX_RUNNING_INGEST" not in limits
    assert limits["CLEO_MAX_QUEUE"] == 20


def test_ops_inspect_on_a_backend_from_before_the_keys():
    lines = _ops_inspect().keys(None)
    assert lines == ["== provider keys (Railway) ==",
                     "  not reported (a backend older than this check)"]
    # an unexpected value is never printed as it came
    assert _ops_inspect().keys({"anthropic": "sk-ant-x y"})[1] == \
        "  anthropic: ?"


def test_ops_inspect_prints_the_storage_rule():
    text = _ops_inspect().storage_rule
    assert text(None) == ["== storage rule ==",
                          "  not reported (a backend older than this check)"]
    rule = {"rule": "report", "edit_days": 30, "keep_days": 90}
    assert text({**rule, "last_sweep": None}) == [
        "== storage rule ==",
        "  CLEO_STORAGE_RULE = report: 30 days to edit, finished videos "
        "90 days",
        "  no sweep yet since the backend started, or the rule is off"]
    last = {"rule": "report", "age_s": 312, "failed": 0,
            "never_exported": {"projects": 3, "gb": 5.1},
            "editing_over": {"projects": 2, "gb": 9},
            "video_over": {"projects": 0, "gb": 0.0}}
    lines = text({**rule, "last_sweep": last})
    assert lines[2:] == [
        "  last sweep 312 s ago would delete:",
        "    never exported: 3 project(s), 5.1 GB",
        "    recordings of exported projects: 2 project(s), 9 GB",
        "    finished videos: 0 project(s), 0 GB",
        "    failed: 0"]
    assert text({**rule, "rule": "on",
                 "last_sweep": {**last, "rule": "on"}})[2] == \
        "  last sweep 312 s ago deleted:"


# ── backups and retention sweeps fail as ERROR lines ─────────────────


def test_hourly_failures_are_error_lines(monkeypatch, caplog):
    """Sentry sees ERROR log lines, not prints: a backup or a retention
    sweep that keeps failing must reach it (GET /status: backup_stale
    after 36 h)."""
    caplog.set_level(logging.ERROR, logger="backend.main")

    def boom(what):
        def fail(*a, **k):
            raise RuntimeError(f"{what} down")
        return fail
    monkeypatch.setattr(M, "purge_expired_jobs", boom("retention"))
    monkeypatch.setattr(M, "_backup_tick", boom("r2"))
    monkeypatch.setattr(pipeline, "sweep_modal_folders", boom("modal"))
    monkeypatch.setattr(M, "_orphan_sweep_due", lambda now: True)
    monkeypatch.setattr(M, "sweep_media_orphans", boom("listing"))
    monkeypatch.setattr(store, "prune_events", boom("events"))
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    monkeypatch.setattr(accounts, "drop_left", boom("ledger"))
    for quiet in ("_sweep_stale_claims", "_exports_maintenance",
                  "_sweep_orphaned_jobs", "check_uploads_lifecycle",
                  "_backfill_tick"):
        monkeypatch.setattr(M, quiet, lambda *a, **k: 0)
    monkeypatch.setattr(M.db, "drop_sqlite_copy", lambda *a, **k: None)
    M._hourly()
    assert [r.getMessage() for r in caplog.records] == [
        "[retention] sweep failed: retention down",
        "[backup] Postgres backup FAILED: r2 down — the next hourly tick "
        "tries again",
        "[retention] Modal volume sweep failed: modal down",
        "[media] orphan sweep failed: listing down",
        "[events] pruning failed: events down",
        "[accounts] what deleted accounts left couldn't be cleared: "
        "RuntimeError"]


# ── no API docs in production (#24) ──────────────────────────────────


@pytest.mark.parametrize("env", [{"RAILWAY_ENVIRONMENT_NAME": "production"},
                                 {"CLEO_ENV": "production"}])
def test_no_api_docs_in_production(monkeypatch, env):
    """/docs and /redoc loaded scripts from a CDN and fonts from Google
    into the visitor's browser; nobody uses them in production."""
    for k in ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT", "CLEO_ENV"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    kwargs = M._api_docs()
    assert kwargs == {"docs_url": None, "redoc_url": None,
                      "openapi_url": None}
    app = FastAPI(**kwargs)

    @app.get("/x")
    def x():
        return {}
    c = TestClient(app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404, path
    assert c.get("/x").status_code == 200


def test_api_docs_stay_for_local_runs_and_tests(client, monkeypatch):
    for k in ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT", "CLEO_ENV"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "staging")
    assert M._api_docs()["openapi_url"] == "/openapi.json"
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200
