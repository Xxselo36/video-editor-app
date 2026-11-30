"""The open beta's guards a script could walk around (audit 2026-11-30):
the single presigned PUT carries its size and counts as an upload start,
the limits see the visitor instead of Railway's proxy, every stage books
its spend when it happens (GET /admin/costs spend_last_24h_usd, the daily
cost guard — deleting a job doesn't hide it), and an analysis on Modal
isn't charged upload egress for what it stored itself. (Every export
meeting the abuse caps:
test_ux11_exports.test_every_export_has_the_abuse_caps.)"""
from __future__ import annotations

import importlib.util
import time
import types
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

import backend.main as M
from backend import costs, storage
from backend import uploads as upl
from backend.jobs import store


@pytest.fixture(autouse=True)
def fresh_upload_limit(monkeypatch):
    """Each test its own upload-start counter (it lives in the process)."""
    monkeypatch.setattr(M, "_INIT_RATE", upl.RateLimit(60, 3600.0))
    monkeypatch.delenv("CLEO_UPLOAD_INITS_PER_HOUR", raising=False)
    monkeypatch.setenv("CLEO_DISK_FACTOR", "0")


def _presign(client, size=1234, ip=None, xff=None):
    """A presign from a visitor at `ip` (X-Real-IP, as Railway's edge sets
    it), `xff`: an X-Forwarded-For the visitor sends along."""
    headers = {}
    if ip:
        headers["X-Real-IP"] = ip
    if xff:
        headers["X-Forwarded-For"] = xff
    body = {"filename": "a.mp4"} if size is None else {"filename": "a.mp4",
                                                       "size": size}
    return client.post("/uploads/presign", json=body, headers=headers)


# ── the single presigned PUT ─────────────────────────────────────────


def test_presigned_put_signs_its_size(r2):
    """content-length in the signature: R2 refuses a body of any other
    length (as the multipart parts, storage.mpu_sign)."""
    def signed(url):
        return parse_qs(urlparse(url).query)["X-Amz-SignedHeaders"][0].split(";")
    assert "content-length" in signed(
        storage.presign_upload("a.mp4", size=1234)["upload_url"])
    assert "content-length" not in signed(
        storage.presign_upload("a.mp4")["upload_url"])


def test_presign_wants_the_size_and_signs_it(client, r2, monkeypatch):
    seen = []
    real = storage.presign_upload

    def spy(filename, expires_in=3600, content_type="video/mp4",
            prefix="uploads/", size=None):
        seen.append(size)
        return real(filename, expires_in, content_type, prefix, size)
    monkeypatch.setattr(storage, "presign_upload", spy)
    r = _presign(client, size=None)
    assert (r.status_code, r.json()["code"]) == (400, "size_required")
    assert seen == []
    assert _presign(client, size=1234).status_code == 200
    assert seen == [1234]


def test_presign_counts_as_an_upload_start(client, r2, monkeypatch):
    monkeypatch.setenv("CLEO_UPLOAD_INITS_PER_HOUR", "2")
    assert _presign(client, ip="203.0.113.7").status_code == 200
    assert _presign(client, ip="203.0.113.7").status_code == 200
    r = _presign(client, ip="203.0.113.7")
    assert (r.status_code, r.json()["code"]) == (429, "too_many_uploads")
    assert r.headers["Retry-After"] == "600"
    # another visitor isn't held up by it
    assert _presign(client, ip="198.51.100.9").status_code == 200


def test_a_failed_presign_is_no_upload_start(client, r2, monkeypatch):
    monkeypatch.setenv("CLEO_UPLOAD_INITS_PER_HOUR", "1")
    real = storage.presign_upload

    def broken(*a, **k):
        raise RuntimeError("r2 down")
    monkeypatch.setattr(storage, "presign_upload", broken)
    assert _presign(client, ip="203.0.113.7").status_code == 500
    monkeypatch.setattr(storage, "presign_upload", real)
    assert _presign(client, ip="203.0.113.7").status_code == 200


# ── the visitor behind Railway's edge ────────────────────────────────


def _req(real=None, xff=None, peer="10.0.0.1"):
    headers = {}
    if real is not None:
        headers["x-real-ip"] = real
    if xff is not None:
        headers["x-forwarded-for"] = xff
    return types.SimpleNamespace(headers=headers,
                                 client=types.SimpleNamespace(host=peer))


def test_client_ip_is_the_address_the_edge_saw():
    assert M._client_ip(_req("203.0.113.7")) == "203.0.113.7"
    assert M._client_ip(_req(" 203.0.113.7 ")) == "203.0.113.7"
    # X-Forwarded-For is no contract behind Railway's edge: not read
    assert M._client_ip(_req("203.0.113.7", xff="10.9.9.9, 10.1.1.1")) == "203.0.113.7"
    assert M._client_ip(_req(xff="203.0.113.7")) == "10.0.0.1"
    # without X-Real-IP (a local run): the peer
    assert M._client_ip(_req()) == "10.0.0.1"
    assert M._client_ip(_req("")) == "10.0.0.1"
    assert M._client_ip(types.SimpleNamespace(headers={}, client=None)) == ""


def test_upload_limits_count_the_visitor_not_the_proxy(client, r2,
                                                       monkeypatch):
    """Before: the key was the connection's peer — one of Railway's
    proxies, a different one per request, so the limit never bit."""
    monkeypatch.setenv("CLEO_UPLOAD_INITS_PER_HOUR", "1")
    assert _presign(client, ip="203.0.113.7").status_code == 200
    # the same visitor with another X-Forwarded-For: the same count
    r = _presign(client, ip="203.0.113.7", xff="10.9.9.9, 10.1.1.1")
    assert (r.status_code, r.json()["code"]) == (429, "too_many_uploads")
    assert _presign(client, ip="203.0.113.8").status_code == 200


# ── the spend ledger ─────────────────────────────────────────────────


def _guard():
    path = (Path(__file__).resolve().parents[2] / ".github" / "scripts"
            / "cost_guard.py")
    spec = importlib.util.spec_from_file_location("cost_guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _costs(client, **params):
    r = client.get("/admin/costs", params=params,
                   headers={"X-Admin-Token": "s3cret"})
    assert r.status_code == 200, r.text
    return r.json()


def _booked(job_id):
    return [e["data"] for e in store.events(0, kinds=("spend",))
            if e["job_id"] == job_id]


def test_every_stage_books_what_it_cost(client, monkeypatch):
    """Booked when the stage ends: deleted afterwards, or while the stage
    still ran (its row gone, so its costs had nowhere to go), the job's
    spend stays in spend_last_24h_usd. Before: a deleted job's costs
    vanished from GET /admin/costs, and so from the daily cost guard."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    done = store.create(None, {}, filename="a.mp4")
    with costs.tracking(done.id, "analyze"):
        costs.record_groq(600.0)
    gone = store.create(None, {}, filename="b.mp4")
    with costs.tracking(gone.id, "render"):
        store.delete(gone.id)                 # deleted while it renders
        costs.record_modal(60.0)
    assert store.get(gone.id) is None
    [a] = _booked(done.id)
    [b] = _booked(gone.id)
    assert a["stage"] == "analyze" and b["stage"] == "render"
    assert a["usd"] == pytest.approx(store.get(done.id).costs["usd_total"],
                                     abs=1e-6)
    # the provider's part and Railway's (a fraction of a cent here)
    assert a["usd"] >= round(600 * costs.RATES["groq_whisper_s"], 6)
    assert b["usd"] >= round(60 * 8 * costs.RATES["modal_core_s"], 6)
    assert "test" not in a
    body = _costs(client)
    assert body["spend_last_24h_usd"] == pytest.approx(a["usd"] + b["usd"],
                                                       abs=1e-4)
    # the rows: the live job only (no second count of anything)
    assert [r["job_id"] for r in body["rows"]] == [done.id]
    # deleting it later changes nothing
    assert client.delete(f"/jobs/{done.id}").status_code < 300
    after = _costs(client)
    assert after["spend_last_24h_usd"] == body["spend_last_24h_usd"]
    assert after["rows"] == []


def test_the_ledger_covers_the_last_24_hours(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    now = time.time()
    store.record_event("spend", "old", {"usd": 5.0, "stage": "render"},
                       at=now - 86400 - 60)
    store.record_event("spend", "new", {"usd": 0.25, "stage": "render"},
                       at=now - 3600)
    assert _costs(client)["spend_last_24h_usd"] == pytest.approx(0.25)


def test_the_cost_tests_spend_can_be_left_out(client, monkeypatch):
    """As their rows: exclude_tests leaves the cost tests' own jobs out
    (the guard counts them — real money)."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    test = store.create(None, {"_cost_test": True}, filename="c.mp4")
    with costs.tracking(test.id, "analyze"):
        costs.record_groq(600.0)
    real = store.create(None, {}, filename="d.mp4")
    with costs.tracking(real.id, "analyze"):
        costs.record_groq(60.0)
    [t] = _booked(test.id)
    [r] = _booked(real.id)
    assert t["test"] is True and "test" not in r
    assert _costs(client)["spend_last_24h_usd"] == pytest.approx(
        t["usd"] + r["usd"], abs=1e-4)
    assert _costs(client, exclude_tests=True)["spend_last_24h_usd"] == \
        pytest.approx(r["usd"], abs=1e-4)


def test_the_ledger_says_whether_it_reaches_back_a_day(client, monkeypatch):
    """spend_ledger_complete: its oldest booking is a day old — not on its
    first day, nor after a database cutover or restore (job_events moves
    with neither). active_last_24h_usd: usd_all_in of the jobs created or
    updated in the last 24 h (what the guard checks on such a day)."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    body = _costs(client)
    assert (body["spend_ledger_complete"], body["active_last_24h_usd"]) == (
        False, 0)
    store.record_event("spend", "new", {"usd": 0.25, "stage": "render"})
    assert _costs(client)["spend_ledger_complete"] is False
    store.record_event("spend", "old", {"usd": 0.5, "stage": "render"},
                       at=time.time() - 86400 - 60)
    assert _costs(client)["spend_ledger_complete"] is True
    fresh = store.create(None, {}, filename="a.mp4")
    store.update(fresh.id, costs={"usd_total": 0.04}, duration=60.0)
    old = store.create(None, {}, filename="b.mp4")
    store.update(old.id, costs={"usd_total": 3.0}, duration=60.0)
    long_ago = time.time() - 3 * 86400
    store.modify(old.id, lambda j: {"created_at": long_ago,
                                    "updated_at": long_ago})
    assert store.get(old.id).updated_at == pytest.approx(long_ago)
    body = _costs(client)
    rows = {r["job_id"]: r["usd_all_in"] for r in body["rows"]}
    assert body["active_last_24h_usd"] == pytest.approx(rows[fresh.id],
                                                        abs=1e-4)


def test_the_cost_guard_reads_the_ledger():
    """One request, the booked number — whatever the rows say (the rows'
    usd_all_in add storage over the whole retention and miss deleted
    jobs). While the ledger doesn't reach back a day, the jobs active in
    the window must be under the limit too."""
    guard = _guard()
    now = time.time()
    asked = []

    def api(booked, complete=True, active=0.0, rows=()):
        def fetch(path, token):
            asked.append(path)
            return 200, {"spend_last_24h_usd": booked,
                         "spend_ledger_complete": complete,
                         "active_last_24h_usd": active, "rows": list(rows)}
        return fetch
    big = [{"job_id": "a", "usd_all_in": 50.0}]
    assert guard.check("t", 10.0, now, fetch=api(3.0, rows=big)) is True
    assert guard.check("t", 10.0, now, fetch=api(12.5)) is False
    assert guard.check("t", 10.0, now, fetch=api(0)) is True
    # the ledger's first day: the higher of the two
    assert guard.check("t", 10.0, now,
                       fetch=api(3.0, complete=False, active=12.0)) is False
    assert guard.check("t", 10.0, now,
                       fetch=api(12.0, complete=False, active=3.0)) is False
    assert guard.check("t", 10.0, now,
                       fetch=api(3.0, complete=False, active=4.0)) is True
    assert asked == ["/admin/costs"] * 6


def test_the_cost_guard_on_an_api_from_before_the_ledger():
    """No spend_last_24h_usd (e.g. after a rollback): the rows of the last
    24 h as before — rows without times, GET /jobs 404 (accounts off),
    the all-time total over the limit, GET /jobs/status for the times."""
    guard = _guard()
    now = time.time()
    rows = [{"job_id": "a", "usd_all_in": 6.0},
            {"job_id": "b", "usd_all_in": 7.0}]

    def api(updated):
        asked = []

        def fetch(path, token):
            asked.append(path.split("?")[0])
            if path == "/admin/costs":
                return 200, {"rows": rows}
            if path == "/jobs":
                return 404, None
            return 200, {"jobs": [{"id": k, "updated_at": t}
                                  for k, t in updated.items()]}
        return fetch, asked
    fetch, asked = api({"a": now - 60, "b": now - 3 * 86400})
    assert guard.check("t", 10.0, now, fetch=fetch) is True
    assert asked == ["/admin/costs", "/jobs", "/jobs/status"]
    fetch, _ = api({"a": now - 60, "b": now - 60})
    assert guard.check("t", 10.0, now, fetch=fetch) is False
    # the all-time total under the limit: no more requests
    fetch, asked = api({})
    assert guard.check("t", 20.0, now, fetch=fetch) is True
    assert asked == ["/admin/costs", "/jobs"]


def test_a_cost_test_deleted_mid_stage_stays_a_test():
    job = store.create(None, {"_cost_test": True}, filename="c.mp4")
    with costs.tracking(job.id, "render"):
        store.delete(job.id)
        costs.record_modal(10.0)
    [b] = _booked(job.id)
    assert b["test"] is True


# ── egress of a Modal analysis ───────────────────────────────────────


def test_a_modal_analysis_is_not_charged_upload_egress(client, r2,
                                                       monkeypatch):
    """What the analysis on Modal stored in R2 itself is no upload from
    the API (GET /admin/costs used to estimate Railway egress for it —
    about a third of a short video's total); what the API uploads besides
    still is."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    ids = {}
    for name, modal, extra in (("modal", 500_000_000, 0),
                               ("mixed", 500_000_000, 100_000_000),
                               ("here", 0, 0)):
        job = store.create(None, {}, filename=f"{name}.mp4", media_store="r2")
        stored = {f"jobs/{job.id}/mezz.mp4": 500_000_000}
        if extra:
            stored[f"jobs/{job.id}/preview/v2.mp4"] = extra
        usage = {"modal_stored_bytes": float(modal)} if modal else {}
        store.update(job.id, costs={"usd_total": 0.01, **usage},
                     duration=60.0, media_bytes=stored)
        ids[name] = job.id
    egress = {r["job_id"]: r["usd"]["usd_egress_est"]
              for r in _costs(client)["rows"]}
    assert egress[ids["modal"]] == 0
    assert egress[ids["mixed"]] == pytest.approx(
        costs.egress_usd(100_000_000), abs=1e-5)
    assert egress[ids["here"]] == pytest.approx(
        costs.egress_usd(500_000_000), abs=1e-5)


def test_the_modal_stored_bytes_are_the_analysis_that_stands():
    """costs.LATEST: a retry doesn't count them twice, and an analysis on
    this box afterwards (it uploads from here) sets them to 0."""
    job = store.create(None, {}, filename="a.mp4")
    for _ in range(2):
        with costs.tracking(job.id, "analyze"):
            costs.merge({"modal_stored_bytes": 500.0, "modal_s": 10.0})
    got = store.get(job.id).costs
    assert (got["modal_stored_bytes"], got["modal_s"]) == (500.0, 20.0)
    with costs.tracking(job.id, "analyze"):
        costs.merge({"modal_stored_bytes": 0.0})
    assert store.get(job.id).costs["modal_stored_bytes"] == 0.0


def test_record_modal_marks_the_analysis():
    usage: dict[str, float] = {}
    with costs.collecting(usage):
        costs.record_modal(10.0, 8, 16, analysis=True)
        costs.record_modal(5.0)
    assert usage["modal_s"] == 15.0 and usage["modal_analyze_s"] == 10.0


def test_the_cost_test_presigns_with_the_size(monkeypatch, tmp_path):
    """The cost-test workflow's presigned PUTs (videos over 90 MiB): the
    size goes along (400 size_required without it)."""
    path = (Path(__file__).resolve().parents[2] / ".github" / "scripts"
            / "cost_test.py")
    spec = importlib.util.spec_from_file_location("cost_test_presign", path)
    ct = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ct)
    video = tmp_path / "big.mp4"
    video.write_bytes(b"x" * 16)
    monkeypatch.setattr(ct, "R2_THRESHOLD", 8)
    sent = []

    def http(method, path, body=None, headers=None):
        sent.append((path, body))
        return {"upload_url": "https://r2/x", "storage_key": "uploads/k.mp4"}
    monkeypatch.setattr(ct, "http", http)
    monkeypatch.setattr(ct, "run", lambda *a, **k: types.SimpleNamespace(
        stdout='{"job_id": "abc"}'))
    assert ct.upload(video, "tiktok") == "abc"
    [(p, body)] = sent
    assert p == "/uploads/presign"
    import json
    assert json.loads(body)["size"] == 16
