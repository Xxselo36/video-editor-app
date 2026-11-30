"""The open beta's guards a script could walk around (audit 2026-11-30):
the single presigned PUT carries its size and counts as an upload start,
the limits see the visitor instead of Railway's proxy, a deleted job's
spend stays in GET /admin/costs (the daily cost guard), and an analysis
on Modal isn't charged upload egress. (Every export meeting the abuse
caps: test_ux11_exports.test_every_export_has_the_abuse_caps.)"""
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


# ── a deleted job's spend ────────────────────────────────────────────


def _guard():
    path = (Path(__file__).resolve().parents[2] / ".github" / "scripts"
            / "cost_guard.py")
    spec = importlib.util.spec_from_file_location("cost_guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _costs(client):
    r = client.get("/admin/costs", headers={"X-Admin-Token": "s3cret"})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_deleted_job_keeps_its_costs_in_admin_costs(client, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    job = store.create(None, {}, filename="a.mp4")
    store.update(job.id, costs={"usd_total": 0.042}, duration=120.0,
                 status="awaiting_review")
    free = store.create(None, {}, filename="b.mp4")        # cost nothing
    test = store.create(None, {"_cost_test": True}, filename="c.mp4")
    store.update(test.id, costs={"usd_total": 0.01}, duration=60.0)
    for j in (job, free, test):
        assert client.delete(f"/jobs/{j.id}").status_code < 300
    body = _costs(client)
    deleted = {r["job_id"]: r for r in body["rows"] if r.get("deleted")}
    assert set(deleted) == {job.id, test.id}
    row = deleted[job.id]
    assert (row["usd_all_in"], row["video_minutes"]) == (0.042, 2.0)
    assert row["created_at"] and row["updated_at"]
    assert body["usd_total"] == pytest.approx(0.052)
    # the cost tests' own jobs can be left out, as live ones
    only = client.get("/admin/costs", params={"exclude_tests": True},
                      headers={"X-Admin-Token": "s3cret"}).json()
    assert [r["job_id"] for r in only["rows"] if r.get("deleted")] == [job.id]
    # the daily cost guard counts it (its own times: no GET /jobs needed)
    assert _guard().window_spend(body, None, time.time()) == pytest.approx(0.052)


# ── egress of a Modal analysis ───────────────────────────────────────


def test_a_modal_analysis_is_not_charged_upload_egress(client, r2,
                                                       monkeypatch):
    """The analysis on Modal stores its results in R2 itself: no upload
    from the API (GET /admin/costs used to estimate Railway egress for
    them — about a third of a short video's total)."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    rows = {}
    for name, usage in (("modal", {"modal_analyze_s": 60.0}), ("here", {})):
        job = store.create(None, {}, filename=f"{name}.mp4", media_store="r2")
        store.update(job.id, costs={"usd_total": 0.01, **usage},
                     duration=60.0,
                     media_bytes={f"jobs/{job.id}/mezz.mp4": 500_000_000})
        rows[name] = job.id
    by_id = {r["job_id"]: r for r in _costs(client)["rows"]}
    assert by_id[rows["modal"]]["usd"]["usd_egress_est"] == 0
    assert by_id[rows["here"]]["usd"]["usd_egress_est"] > 0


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
