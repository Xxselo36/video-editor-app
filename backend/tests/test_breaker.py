"""The global breaker (backend/guard.py; backend plan §5.7, decision D7):
with CLEO_COST_GUARD=on, once the provider spend of the last 24 h —
Groq, Claude, Modal; never Railway's estimate; anonymous jobs' included,
the owner's and the cost tests' left out — reaches
CLEO_BREAKER_USD_PER_DAY (100; 0 or below: off), signed-in callers'
new uploads are refused with 503 beta_full_today, from twice it their
exports and span re-transcriptions too. The owner is never held back,
the service user is; running work and the instant export never are.
The sum is read at most once a minute per process, a failed read keeps
the last one; each change of state is one ERROR line, numbers only.
With the guard on GET /status's spend_high (the owner's spend included)
and spend_cap follow the guard's sums. Also: the admin overview's guard
block (guard.snapshot)."""
from __future__ import annotations

import logging
import time

import pytest

import backend.main as M
from backend import accounts, exports
from backend import guard as G
from backend import storage
from backend.auth import SERVICE_USER, User
from backend.jobs import store
from test_cost_guard import (  # noqa: F401  (fixtures)
    OWNER, _answer, _init, _presign, _render, _review_job, owner, signed_in)
from test_span_transcribe import _span, groq  # noqa: F401  (fixture)
from test_status import _status, backup_fresh, keys_ok  # noqa: F401
from test_ux11_exports import _env, _settled, render  # noqa: F401

DAY = 86400.0
FULL = (503, "beta_full_today", {})


@pytest.fixture
def every_read(monkeypatch):
    """Each check reads the ledger again (in production: once a minute)."""
    monkeypatch.setattr(G, "_BREAKER_TTL_S", 0.0)


def _held(r):
    """What the breaker answers, but for the moment from which on it goes
    again (test_days_elsewhere.py), which is still ahead."""
    status, code, params = _answer(r)
    assert time.time() < accounts.parse_ts(params.pop("resets_at"))
    return status, code, params


def _at_the_level(spent):
    """100 USD of five accounts, none of them over its own budget."""
    for who in ("user_v", "user_w", "user_x", "user_y", "user_z"):
        spent(who, 20.0, ago=3600)


def test_the_breakers_sum(spent, owner, every_read):
    """Provider spend of the last 24 h: Railway's estimate, the owner's
    and the cost tests' bookings and older ones left out; anonymous
    jobs' and the service user's in. Uploads stop at the level, the rest
    at twice it — speculative renders as uploads (allows); the owner's
    are never held back."""
    spent("user_x", 60.0, ago=60, railway=500.0)
    spent(OWNER, 500.0, ago=60)
    spent("user_y", 500.0, ago=60, test=True)
    spent("user_y", 500.0, ago=DAY + 60)
    assert G.breaker_state() == "open"
    spent(None, 39.99, ago=60)
    assert G.breaker_state() == "open"                         # 99.99
    assert G.allows("user_b", "spec_render") is True
    spent(SERVICE_USER.id, 0.01, ago=60)
    assert G.breaker_state() == "uploads"                      # 100
    assert G.allows("user_b", "spec_render") is False
    assert G.allows(SERVICE_USER.id, "spec_render") is False
    assert G.allows(OWNER, "spec_render") is True
    assert isinstance(_refusal("user_b"), G.BreakerOpen)
    assert _refusal("user_b", export=True) is None
    spent("user_z", 99.99, ago=60)
    assert G.breaker_state() == "uploads"                      # 199.99
    spent("user_z", 0.01, ago=60)
    assert G.breaker_state() == "all"                          # 200
    e = _refusal("user_b", export=True)
    assert (e.state, e.usd, e.level_usd) == ("all", pytest.approx(200.0),
                                             200.0)


def _refusal(user_id, export=False):
    try:
        G.check(User(id=user_id), action="render" if export else "upload",
                export=export)
    except (G.UsageLimit, G.BreakerOpen) as e:
        return e
    return None


def test_uploads_stop_at_the_level_exports_at_twice_it(
        client, r2, signed_in, guard, spent, render, groq, every_read,
        monkeypatch):
    """At the level: 503 beta_full_today (Retry-After 3600) at multipart
    init, presign and POST /jobs (the upload kept) for an account with
    no spend of its own, while a project already analysed can still be
    finished — an export, a span re-transcription. At twice the level
    those stop too (the job stays in review, nothing starts); taking a
    finished speculative render still works: it costs nothing."""
    guard("on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    b = signed_in("user_b")
    _at_the_level(spent)
    for r in (_presign(client, b), _init(client, b)):
        assert _held(r) == FULL and r.headers["Retry-After"] == "3600"
    key = "uploads/user_b/" + "ab" * 16 + ".mp4"
    r2.put_object(Bucket=storage.bucket(), Key=key, Body=b"x" * 100)
    r = client.post("/jobs", headers=b,
                    data={"settings": "{}", "storage_key": key})
    assert _held(r) == FULL
    assert r2.list_objects_v2(Bucket=storage.bucket(),
                              Prefix=key)["KeyCount"] == 1
    assert store.list_all() == []
    job = _review_job("user_b")
    assert _span(client, job.id, headers=b).status_code == 200
    assert _render(client, job.id, b).status_code == 200
    assert _settled(job.id, "done")
    spent("user_u", 100.0, ago=60)                             # 200
    other = _review_job("user_b")
    assert _held(_render(client, other.id, b)) == FULL
    assert _held(_span(client, other.id, headers=b)) == FULL
    assert store.get(other.id).status == "awaiting_review"
    assert len(render.calls) == 1 and len(groq.calls) == 1
    monkeypatch.setattr(M, "_promote_spec",
                        lambda *a: True)
    monkeypatch.setattr(exports, "out_short_side", lambda job, quality: None)
    spec = _review_job("user_b", spec={"gen": 1, "status": "done",
                                       "at": time.time()})
    r = _render(client, spec.id, b)
    assert r.status_code == 200 and r.json()["instant"] is True


def test_the_owner_is_never_held_back(client, r2, signed_in, guard, spent,
                                      owner, render, every_read):
    """D8: at twice the level the owner still uploads and exports."""
    guard("on")
    spent("user_x", 250.0, ago=60)
    o = signed_in(OWNER)
    assert G.breaker_state() == "all"
    assert _presign(client, o).status_code == 200
    job = _review_job(OWNER)
    assert _render(client, job.id, o).status_code == 200
    assert _settled(job.id, "done")


def test_the_service_user_meets_the_breaker(client, r2, guard, spent,
                                            every_read, monkeypatch):
    """The admin token's caller has no budget (its own 50 USD pass) but
    the breaker holds it back like anybody."""
    guard("on")
    monkeypatch.setenv("CLEO_AUTH_TEST", "1")
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    admin = {"X-Admin-Token": "s3cret"}
    spent(SERVICE_USER.id, 50.0, ago=60)
    assert _presign(client, admin).status_code == 200
    spent("user_x", 50.0, ago=60)                              # 100
    assert _held(_presign(client, admin)) == FULL


def test_the_breaker_is_off_at_zero(spent, every_read, monkeypatch):
    """CLEO_BREAKER_USD_PER_DAY: 0 or below switches it off; unset — and
    any value that is no finite number — 100."""
    spent("user_x", 10_000.0, ago=60)
    for off in ("0", "-1"):
        monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", off)
        assert G.breaker_state() == "open"
        assert _refusal("user_b", export=True) is None
    for default in (None, "", "lots", "nan", "inf"):
        if default is None:
            monkeypatch.delenv("CLEO_BREAKER_USD_PER_DAY")
        else:
            monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", default)
        assert G.breaker_level_usd() == 100
        assert G.breaker_state() == "all"
    monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", "20000")
    assert G.breaker_state() == "open"


def test_the_sum_is_read_once_a_minute(spent, monkeypatch):
    """One read of the ledger per minute and process: a booking after it
    counts from the next read on."""
    calls: list[int] = []
    real = store.spend_sum

    def counted(*a, **k):
        calls.append(1)
        return real(*a, **k)
    monkeypatch.setattr(store, "spend_sum", counted)
    assert G.breaker_state() == "open"
    spent("user_x", 150.0, ago=60)
    assert G.breaker_state() == "open"                 # the minute's sum
    assert len(calls) == 1
    G._BREAKER["at"] -= 61                             # a minute later
    assert G.breaker_state() == "uploads" and len(calls) == 2


def test_a_failed_read_keeps_the_last_sum(client, keys_ok, guard, spent,
                                          every_read, monkeypatch, capsys):
    """Never a refusal from a read that fails: the last sum stays (none
    yet: nothing held back), one line with the exception's class; GET
    /status says status_error while the guard can't see."""
    guard("on")
    real = store.spend_sum

    def broken(*a, **k):
        raise RuntimeError("database gone")
    monkeypatch.setattr(store, "spend_sum", broken)
    assert G.breaker_state() == "open"
    assert _refusal("user_b") is None
    assert (G._BREAKER["usd"], G._BREAKER["error"]) == (None, True)
    monkeypatch.setattr(store, "spend_sum", real)
    spent("user_x", 150.0, ago=60)
    assert G.breaker_state() == "uploads"
    assert G.status_usd() == pytest.approx(150.0)
    monkeypatch.setattr(store, "spend_sum", broken)
    assert G.breaker_state() == "uploads"              # 150 stays
    assert isinstance(_refusal("user_b"), G.BreakerOpen)
    with pytest.raises(G.LedgerUnreadable):
        G.status_usd()
    assert _status(client) == ["spend_cap", "status_error"]
    lines = [line for line in capsys.readouterr().out.splitlines()
             if line.startswith("[guard] reading")]
    assert lines and all("RuntimeError" in line for line in lines)
    assert not any("database gone" in line for line in lines)


def test_one_error_line_per_change_numbers_only(guard, spent, every_read,
                                                monkeypatch, caplog,
                                                capsys):
    """With the guard on, one ERROR line (Sentry) when the state this
    process sees changes — none while it holds — with numbers and the
    variable's name only. In shadow a plain line: nobody is refused."""
    caplog.set_level(logging.ERROR, logger="backend.guard")
    guard("on")

    def lines():
        return [r.getMessage() for r in caplog.records
                if r.name == "backend.guard"]
    spent("user_x", 50.0, ago=60)
    G.breaker_state()
    assert lines() == []
    spent("user_x", 60.0, ago=60)                      # 110
    for _ in range(3):
        G.breaker_state()
    assert lines() == [
        "[guard] BREAKER: new uploads refused (503 beta_full_today), "
        "exports go on up to twice its level: 110.00 USD of provider spend "
        "in the last 24 h (the owner's and the cost tests' left out), level "
        "100 USD per day (CLEO_BREAKER_USD_PER_DAY)"]
    spent("user_y", 100.0, ago=60)                     # 210
    G.breaker_state()
    assert len(lines()) == 2 and lines()[1].startswith(
        "[guard] BREAKER AT TWICE ITS LEVEL: new uploads and exports refused")
    monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", "500")
    G.breaker_state()
    assert len(lines()) == 3 and lines()[2].startswith(
        "[guard] breaker: nothing held back any more")
    assert not any("user_" in line for line in lines())
    capsys.readouterr()
    guard("shadow")
    monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", "100")
    G.breaker_state()
    assert len(lines()) == 3
    printed = [line for line in capsys.readouterr().out.splitlines()
               if line.startswith("[guard]")]
    assert len(printed) == 1 and printed[0].startswith(
        "[guard] (shadow: nobody is refused) BREAKER AT TWICE ITS LEVEL")


def test_shadow_records_what_the_breaker_would_hold_back(
        client, r2, signed_in, guard, spent, every_read, caplog):
    """Shadow: the upload goes on (the old daily cap decides), one
    guard_shadow event says the breaker would have refused it."""
    caplog.set_level(logging.ERROR, logger="backend.guard")
    guard("shadow")
    b = signed_in("user_b")
    _at_the_level(spent)
    assert _presign(client, b).status_code == 200
    [event] = store.events(0, kinds=("guard_shadow",))
    assert event["data"] == {
        "action": "upload", "export": False, "scope": "breaker",
        "state": "uploads", "usd": 100.0, "limit_usd": 100.0,
        "who": M._who(User(id="user_b")), "test": False}
    assert [r for r in caplog.records if r.name == "backend.guard"] == []


# ── GET /status ──────────────────────────────────────────────────────


def test_status_follows_the_guards_sums_when_on(client, keys_ok, guard,
                                                spent, owner, every_read,
                                                monkeypatch):
    """Guard on: spend_high from the provider spend of the last 24 h with
    the owner's (CLEO_SPEND_ALERT_USD_PER_DAY: 50 with the guard), the
    cost tests' and Railway's estimate left out; spend_cap while the
    breaker holds uploads back (its sum: without the owner's). Off: the
    old sums (job_events' spend rows: none here)."""
    monkeypatch.setenv("CLEO_SPEND_ALERT_USD_PER_DAY", "50")
    guard("on")
    spent(OWNER, 40.0, ago=60)
    spent("user_x", 9.99, ago=60)
    spent("user_y", 1000.0, ago=60, test=True)
    spent("user_y", 0.0, ago=60, railway=1000.0)
    assert _status(client) == []                       # 49.99
    spent("user_x", 0.01, ago=60)
    assert _status(client) == ["spend_high"]           # 50; the breaker's 10
    spent("user_z", 90.0, ago=60)
    assert _status(client) == ["spend_high", "spend_cap"]   # the breaker's 100
    assert G.status_usd() == pytest.approx(140.0)
    guard("off")
    assert _status(client) == []


# ── the admin overview ───────────────────────────────────────────────


def test_the_overview_block(spent, owner, guard, monkeypatch):
    """guard.snapshot: the breaker read now (its sum, what that sum says,
    its level), the accounts at half a budget or more and at a budget
    (the owner and the service user have none), the guard_shadow events
    of the last 24 h and how many callers they name (cost tests' left
    out). A part that can't be read is None; nothing raises."""
    now = time.time()
    guard("on")
    spent("user_a", 11.25, ago=3600)          # half its day budget
    spent("user_b", 22.5, ago=3600)           # at it
    spent("user_c", 30.0, ago=3 * DAY)        # two thirds of its 30 days'
    spent("user_d", 5.0, ago=3600)            # under half
    spent(OWNER, 500.0, ago=3600)
    spent(SERVICE_USER.id, 50.0, ago=3600)
    spent(None, 1.0, ago=3600)
    spent("user_e", 99.0, ago=60, test=True)
    for who in ("abc", "abc", "def"):
        store.record_event("guard_shadow", None,
                           {"action": "upload", "scope": "day", "who": who,
                            "test": False})
    store.record_event("guard_shadow", None, {"who": "zzz", "test": True})
    store.record_event("guard_shadow", None, {"who": "old", "test": False},
                       at=now - DAY - 60)
    assert G.snapshot(now) == {
        "mode": "on",
        "breaker": {"state": "open", "usd_24h": 89.75, "level_usd": 100.0,
                    "enforced": True},
        "users_over_half": 3, "users_at_limit": 1,
        "shadow_refusals_24h": 3, "shadow_accounts_24h": 2}
    spent("user_x", 10.25, ago=60)
    got = G.snapshot()
    assert got["breaker"]["state"] == "uploads"
    assert got["users_over_half"] == 3       # user_x's 10.25: under half
    guard("shadow")
    monkeypatch.setenv("CLEO_BREAKER_USD_PER_DAY", "0")
    got = G.snapshot()
    assert got["mode"] == "shadow" and got["breaker"] == {
        "state": "open", "usd_24h": 100.0, "level_usd": None,
        "enforced": False}

    def broken(*a, **k):
        raise RuntimeError("database gone")
    for name in ("spend_sum", "spend_rows", "events"):
        monkeypatch.setattr(store, name, broken)
    got = G.snapshot()
    assert (got["breaker"]["state"], got["breaker"]["usd_24h"]) == (None, None)
    assert [got[k] for k in ("users_over_half", "users_at_limit",
                             "shadow_refusals_24h",
                             "shadow_accounts_24h")] == [None] * 4
