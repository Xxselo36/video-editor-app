"""The least an upload is charged (CLEO_MIN_CHARGE_SECONDS, off by
default) and the length one is charged in all (accounts.charged_seconds):
the check before the upload, the charge, its correction by the real
length, the numbers of a refusal and GET /config all say the same.
Placeholder addresses only."""
from __future__ import annotations

import types

import pytest

import backend.main as M
from backend import accounts
from backend import worker as task_worker
from backend.jobs import store
from test_export_limit import (  # noqa: F401  (fixtures)
    _accounts_on, _shadow_events, left, who)

MINUTE = "60"


@pytest.fixture
def probe(monkeypatch):
    """What POST /jobs reads of an upload's length."""
    box = {"seconds": 10.0}
    monkeypatch.setattr(M, "_probe_duration", lambda path: box["seconds"])
    return box


def _upload(client, h):
    return client.post("/jobs", headers=h,
                       data={"settings": "{}", "filename": "v.mp4"},
                       files={"file": ("v.mp4", b"x" * 100, "video/mp4")})


def _billed(job_id: str) -> float:
    return accounts.get_usage(job_id)["seconds_billed"]


def _left(client, h) -> float:
    return client.get("/me", headers=h).json()["minutes"]["remaining_seconds"]


@pytest.mark.parametrize("value,minimum", [
    (None, 0), ("", 0), ("0", 0), ("60", 60), (" 60 ", 60), ("59.2", 60),
    ("-5", 0), ("a minute", 0), ("inf", 0), ("nan", 0)])
def test_the_setting(client, monkeypatch, value, minimum):
    if value is not None:
        monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", value)
    assert accounts.min_charge_seconds() == minimum
    assert client.get("/config").json()["limits"][
        "min_charge_seconds"] == minimum


@pytest.mark.parametrize("seconds,off,on", [
    (0, 0, 60), (0.2, 1, 60), (59.2, 60, 60), (60, 60, 60), (60.1, 61, 61),
    (3600.0, 3600, 3600), (-3, 0, 60)])
def test_the_length_an_upload_is_charged(monkeypatch, seconds, off, on):
    assert accounts.charged_seconds(seconds) == off
    monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", MINUTE)
    assert accounts.charged_seconds(seconds) == on


def test_only_the_default_has_to_change(client, monkeypatch, gate, left,
                                        probe):
    """The owner may decide 60: accounts.MIN_CHARGE_S, and nothing else."""
    monkeypatch.setattr(accounts, "MIN_CHARGE_S", 60)
    gate("on")
    h = left(beta=100)
    assert client.get("/config").json()["limits"]["min_charge_seconds"] == 60
    assert _billed(_upload(client, h).json()["job_id"]) == 60


@pytest.mark.parametrize("minimum,charged", [(None, 10), (MINUTE, 60)])
def test_a_short_upload(client, gate, left, probe, monkeypatch, minimum,
                        charged):
    """10 s: with the minimum on, a minute is gone; a refund gives all of
    it back."""
    if minimum:
        monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", minimum)
    gate("on")
    h = left(beta=100)
    r = _upload(client, h)
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    assert _billed(job_id) == charged and _left(client, h) == 100 - charged
    accounts.refund(job_id, "test")
    assert _left(client, h) == 100
    # One longer than the minimum: its own length, as ever.
    probe["seconds"] = 61.2
    assert _billed(_upload(client, h).json()["job_id"]) == 62


def test_the_check_before_the_upload_is_the_charges(client, r2, gate, left,
                                                    probe, monkeypatch):
    """59 s left are not enough for 10 s of video: said before a byte goes
    up, with the numbers the charge itself refuses with — also when the
    browser doesn't know the length. 60 s are."""
    monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", MINUTE)
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    gate("on")
    h = left(beta=59)

    def ask(path, **body):
        return client.post(path, headers=h, json={
            "filename": "a.mp4", "size": 1234, "content_type": "video/mp4",
            **body})
    refused = [ask("/uploads/multipart/init", duration=10),
               ask("/uploads/multipart/init"),
               ask("/uploads/presign", duration=10), _upload(client, h)]
    for r in refused:
        assert (r.status_code, r.json()["code"]) == (402, "quota_exceeded")
        params = r.json()["params"]
        assert (params["remaining_seconds"], params["needed_seconds"]) == (
            59, 60)
    accounts._tx(lambda conn: conn.execute("DELETE FROM usage"))
    accounts.charge("before", "user_a", 300 * 60 - 60)      # 60 s left
    assert ask("/uploads/multipart/init", duration=10).status_code == 200
    assert _upload(client, h).status_code == 200
    assert _left(client, h) == 0


def test_in_shadow_the_minimum_is_looked_at_too(client, r2, gate, left,
                                                monkeypatch):
    monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", MINUTE)
    gate("shadow")
    h = left(beta=59)
    r = client.post("/uploads/presign", headers=h, json={
        "filename": "a.mp4", "size": 1234, "duration": 10})
    assert r.status_code == 200, r.text
    assert _shadow_events() == [("upload", "quota_exceeded", 402)]


@pytest.mark.parametrize("real,extra", [
    (3.0, 0), (60.0, 0), (65.0, 0), (65.1, 6), (90.0, 30)])
def test_the_real_length_corrects_it(left, monkeypatch, real, extra):
    """The file says 10 s and was charged a minute: what the analysis
    finds is charged only beyond that minute (and the tolerance)."""
    monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", MINUTE)
    left(beta=1000)
    accounts.charge("job", "user_a", 10.0)
    assert accounts.true_up("job", real) == extra
    row = accounts.get_usage("job")
    assert (row["seconds_billed"], row["beta_seconds"],
            row["seconds_actual"]) == (60 + extra, 60 + extra, real)


def test_the_correction_goes_by_the_same_rule(left, monkeypatch):
    """An upload charged before the minimum was switched on: its
    correction charges what an upload costs by then."""
    left(beta=1000)
    accounts.charge("job", "user_a", 10.0)
    monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", MINUTE)
    assert accounts.true_up("job", 10.0) == 50
    assert _billed("job") == 60


@pytest.mark.parametrize("path", ["thread", "worker"])
def test_a_length_only_the_worker_can_measure(left, monkeypatch, path):
    """An upload nobody knew the length of is charged once it is
    measured: by the same rule."""
    monkeypatch.setenv("CLEO_MIN_CHARGE_SECONDS", MINUTE)
    monkeypatch.setattr(M, "_probe_duration", lambda p: 10.0)
    left(beta=1000)
    job = store.create("/in.webm", {"_measure_length": True,
                                    "_charge": "enforce"}, owner_id="user_a")
    if path == "thread":
        M._length_gate(job, "/in.webm", lambda *a: None)
    else:
        ctx = types.SimpleNamespace(fence_ok=lambda: True)
        task_worker._length_gate(ctx, job, "/in.webm", lambda *a: None)
    assert _billed(job.id) == 60
    # The analysis still stops at the measured length.
    assert store.get(job.id).settings["_max_seconds"] == 15
