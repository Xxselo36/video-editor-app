"""Entitlement, minutes quota (charge / true-up / refund), checkout,
portal, /billing/config and GET /me."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import backend.main as M
from backend import accounts, billing, contract_texts, contracts, pipeline
from backend.jobs import DEFAULT_PLAN, store
from conftest import add_sub, analysis_result


def _ts(s: str) -> float:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


def _upload(client, headers, settings="{}"):
    return client.post("/jobs", headers=headers,
                       data={"settings": settings, "filename": "v.mp4"},
                       files={"file": ("v.mp4", b"x" * 100, "video/mp4")})


@pytest.fixture
def probe(monkeypatch):
    """Probed length of the next uploads (seconds)."""
    box = {"seconds": 60.0}
    monkeypatch.setattr(M, "_probe_duration", lambda path: box["seconds"])
    return box


def _uploads_dir_files():
    d = Path(M._WORK_ROOT) / "uploads"
    return [p for p in d.iterdir()] if d.exists() else []


# ── entitlement ──────────────────────────────────────────────────────

NOW = time.time()


@pytest.mark.parametrize("status,ends_at,grants", [
    ("active", None, True),
    ("on_trial", None, True),
    ("past_due", None, True),
    ("cancelled", NOW + 86400, True),
    ("cancelled", NOW - 60, False),
    ("cancelled", None, False),
    ("paused", None, False),
    ("unpaid", None, False),
    ("expired", None, False),
])
def test_entitlement_by_status(status, ends_at, grants):
    add_sub(status=status, ends_at=ends_at)
    ent = accounts.entitlement("user_a", now=NOW)
    assert (ent is not None) == grants
    if grants:
        assert ent.plan == "pro" and ent.source == "subscription"


def test_best_plan_wins_and_test_mode_filters(monkeypatch):
    add_sub("s1", plan="starter")
    add_sub("s2", plan="studio", status="expired")
    add_sub("s3", plan="pro")
    add_sub("s4", plan="studio", test_mode=1)
    assert accounts.entitlement("user_a").plan == "pro"
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")  # sandbox
    assert accounts.entitlement("user_a").plan == "studio"
    assert accounts.entitlement("user_b") is None


def test_comp_users(monkeypatch):
    monkeypatch.setenv("CLEO_COMP_USERS", "user_x, Friend@Example.com")
    assert accounts.entitlement("user_x").plan == "studio"
    # An address entry matches the verified primary address only (the
    # Clerk lookup cached on the users row, backend/identity.py) — with
    # the access gate comp grants processing. An unverified stored one
    # (a token claim, an old row) doesn't.
    accounts.ensure_user("user_w", "friend@example.com")
    assert accounts.entitlement("user_w") is None
    accounts.set_identity("user_y", "friend@example.com", True)
    ent = accounts.entitlement("user_y")
    assert ent.plan == "studio" and ent.source == "comp"
    assert accounts.entitlement("user_z") is None


# ── periods ──────────────────────────────────────────────────────────


def test_add_months_clamps():
    assert accounts.add_months(_ts("2026-01-31T12:00:00"), 1) == _ts("2026-02-28T12:00:00")
    assert accounts.add_months(_ts("2026-01-31T12:00:00"), 2) == _ts("2026-03-31T12:00:00")
    assert accounts.add_months(_ts("2026-11-15T00:00:00"), 3) == _ts("2027-02-15T00:00:00")


def test_period_fallback_advances_whole_months():
    now = _ts("2026-09-28T10:00:00")
    ent = accounts.Entitlement("pro", "subscription",
                               {"created_at": _ts("2026-01-31T09:00:00")})
    start, end = accounts.period_for(ent, now)
    assert start == _ts("2026-08-31T09:00:00")
    assert end == _ts("2026-09-30T09:00:00")


def test_invoice_period_does_not_reset_on_its_own():
    # past_due: renewal not paid → the old period (and its usage) stays.
    now = _ts("2026-09-28T10:00:00")
    ent = accounts.Entitlement("pro", "subscription", {
        "period_start": _ts("2026-08-10T00:00:00"),
        "created_at": _ts("2026-01-10T00:00:00")})
    assert accounts.period_for(ent, now)[0] == _ts("2026-08-10T00:00:00")


def test_used_counts_period_and_skips_refunds():
    add_sub(period_start=time.time() - 3600)
    accounts.charge("old", "user_a", 999, enforce=False,
                    now=time.time() - 7200)  # before the period
    accounts.charge("j1", "user_a", 100, enforce=True)
    accounts.charge("j2", "user_a", 50, enforce=True)
    accounts.refund("j2", "test")
    ent = accounts.entitlement("user_a")
    start = accounts.period_for(ent)[0]
    assert accounts.used_seconds("user_a", start) == 100
    assert accounts.refund("j2", "again") is False  # idempotent


def test_parallel_charges_never_overspend(monkeypatch):
    monkeypatch.setitem(accounts.PLAN_MINUTES, "starter", 10)  # 600 s
    add_sub(plan="starter", period_start=time.time() - 60)
    ok, refused = [], []

    def one(i):
        try:
            accounts.charge(f"p{i}", "user_a", 100, enforce=True)
            ok.append(i)
        except accounts.QuotaExceeded:
            refused.append(i)
    threads = [threading.Thread(target=one, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ok) == 6 and len(refused) == 4


# ── POST /jobs quota ─────────────────────────────────────────────────


def test_enforced_upload_needs_subscription(client, enforce, bearer, probe):
    r = _upload(client, bearer())
    assert r.status_code == 402
    assert r.json() == {"detail": {"code": "subscription_required"},
                        "code": "subscription_required", "params": {}}
    assert _uploads_dir_files() == []  # upload thrown away
    assert store.list_all() == []


def test_enforced_upload_charges_and_refuses_over_quota(
        client, enforce, bearer, probe, clean_state, monkeypatch):
    monkeypatch.setenv("CLEO_MAX_MINUTES", "120")  # above the 30 min cap
    start = float(int(time.time()) - 60)
    add_sub(plan="starter", period_start=start)  # 5400 s
    probe["seconds"] = 5000.2
    r = _upload(client, bearer())
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    assert clean_state == [job_id]  # analysis started
    assert store.get(job_id).plan == "starter"
    assert store.get(job_id).owner_id == "user_a"
    usage = accounts.get_usage(job_id)
    assert usage["seconds_billed"] == 5001  # per started second

    probe["seconds"] = 600
    r = _upload(client, bearer())
    assert r.status_code == 402
    # resets_at: when the plan's next period brings new minutes.
    assert r.json()["detail"] == {
        "code": "quota_exceeded", "remaining_seconds": 399,
        "needed_seconds": 600,
        "resets_at": accounts.iso(accounts.add_months(start, 1))}
    assert len(store.list_all()) == 1
    probe["seconds"] = 399
    assert _upload(client, bearer()).status_code == 200


def test_unreadable_video(client, enforce, bearer, monkeypatch):
    add_sub()
    monkeypatch.setattr(M, "_probe_duration", lambda p: None)
    r = _upload(client, bearer())
    assert r.status_code == 400 and r.json()["detail"] == "unreadable_video"
    assert store.list_all() == []


def test_not_enforced_records_but_never_blocks(client, billing_on, bearer,
                                               probe, monkeypatch):
    r = _upload(client, bearer())  # no subscription at all
    assert r.status_code == 200
    job_id = r.json()["job_id"]
    assert store.get(job_id).plan == DEFAULT_PLAN
    assert accounts.get_usage(job_id)["seconds_billed"] == 60
    monkeypatch.setattr(M, "_probe_duration", lambda p: None)
    assert _upload(client, bearer()).status_code == 200


def test_service_user_is_not_charged(client, enforce, bearer, probe,
                                     monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    r = _upload(client, {"X-Admin-Token": "s3cret"},
                settings='{"_cost_test": true}')
    assert r.status_code == 200
    assert accounts.get_usage(r.json()["job_id"]) is None


def test_presign_paywall_comes_before_no_r2(client, enforce, bearer, no_r2):
    """Without R2 the frontend falls back to the legacy upload (whole
    file) on 503 — the 402 must come first."""
    r = client.post("/uploads/presign", headers=bearer(), json={})
    assert r.status_code == 402
    assert r.json()["detail"]["code"] == "subscription_required"
    add_sub(plan="starter", period_start=time.time() - 60)
    r = client.post("/uploads/presign", headers=bearer(), json={"duration": 60})
    assert r.status_code == 503


def test_enforced_upload_caps_the_analysis(client, enforce, bearer, probe,
                                           billing_on, monkeypatch):
    """The charge trusts the container's duration header: analysis must
    not process more than was charged (+ tolerance)."""
    add_sub(plan="starter", period_start=time.time() - 60)
    probe["seconds"] = 3.5  # a header claiming 3.5 s (the minimum is 3, UX5)
    r = _upload(client, bearer())
    assert r.status_code == 200
    job = store.get(r.json()["job_id"])
    # Charged a minute, the least there is — analysed is what it claims.
    assert accounts.get_usage(job.id)["seconds_billed"] == 60
    assert job.settings["_max_seconds"] == 4 + accounts.TRUE_UP_TOLERANCE_S
    # Clients can't set it themselves.
    r = _upload(client, bearer(), settings='{"_max_seconds": 99999}')
    assert store.get(r.json()["job_id"]).settings["_max_seconds"] == 4 + accounts.TRUE_UP_TOLERANCE_S
    # Not enforced: nobody is blocked, but the analysis still stops at
    # the length it was admitted (and its disk reserved) for — with
    # CLEO_MAX_MINUTES off too (the client's value is dropped).
    monkeypatch.delenv("CLEO_BILLING_ENFORCE")
    r = _upload(client, bearer(), settings='{"_max_seconds": 3}')
    assert store.get(r.json()["job_id"]).settings["_max_seconds"] == 4 + accounts.TRUE_UP_TOLERANCE_S
    monkeypatch.setenv("CLEO_MAX_MINUTES", "0")    # cap off
    r = _upload(client, bearer(), settings='{"_max_seconds": 3}')
    assert r.status_code == 200, r.text
    assert store.get(r.json()["job_id"]).settings["_max_seconds"] == 4 + accounts.TRUE_UP_TOLERANCE_S


def test_normalize_respects_the_cap(tmp_path):
    """Real ffmpeg: the cap cuts the normalized file (everything after
    normalization — transcription, cleanup — works on that file)."""
    import shutil
    import subprocess
    from backend import pipeline
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")
    src = tmp_path / "src.mp4"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=64x64:rate=10:duration=8", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=8", "-c:a", "aac",
                    "-shortest", str(src)], check=True)
    out = tmp_path / "normalized.mp4"
    pipeline._normalize_orientation(str(src), str(out), max_seconds=3.0)
    assert M._probe_duration(str(out)) == pytest.approx(3.0, abs=0.3)


def test_failed_analysis_is_trued_up(auth_on, monkeypatch):
    """A content failure comes after the transcription was paid for:
    charge what the normalized file really holds — no refund while enough
    speech was found (NO_SPEECH_REFUND_S; below it: test_no_speech.py)."""
    job = _analyzed_job(seconds=1)

    def no_speech(input_path, output_dir, settings, progress_cb):
        Path(output_dir, "normalized.mp4").write_bytes(b"x")
        raise pipeline.NoSpeechError(speech_seconds=25.0)
    monkeypatch.setattr(M, "analyze_only", no_speech)
    monkeypatch.setattr(M, "_probe_duration", lambda p: 250.0)
    M._run_analyze_inner(job.id)
    got = store.get(job.id)
    assert (got.status, got.error_code, got.refunded) == (
        "error", "no_speech", None)
    usage = accounts.get_usage(job.id)
    assert usage["seconds_billed"] == 250 and usage["refunded"] == 0


def test_presign_soft_check(client, enforce, bearer, monkeypatch):
    import backend.storage as storage
    monkeypatch.setattr(storage, "r2_available", lambda: True)
    monkeypatch.setattr(storage, "presign_upload",
                        lambda filename, content_type, prefix, size=None: {
                            "storage_key": prefix + "k.mp4"})
    r = client.post("/uploads/presign", headers=bearer(), json={})
    assert r.status_code == 402
    assert r.json()["detail"]["code"] == "subscription_required"
    add_sub(plan="starter", period_start=time.time() - 60)
    r = client.post("/uploads/presign", headers=bearer(),
                    json={"duration": 6000})
    assert r.json()["detail"]["code"] == "quota_exceeded"
    r = client.post("/uploads/presign", headers=bearer(),
                    json={"duration": 60, "size": 1000})
    assert r.status_code == 200


# ── true-up / refund ─────────────────────────────────────────────────


def _analyzed_job(owner="user_a", seconds=100):
    src = Path(M._WORK_ROOT) / "uploads"
    src.mkdir(parents=True, exist_ok=True)
    f = src / f"in-{time.time_ns()}.mp4"
    f.write_bytes(b"x")
    job = store.create(str(f), {}, owner_id=owner)
    accounts.charge(job.id, owner, seconds, enforce=False)
    return job


@pytest.mark.parametrize("actual,billed", [(200.4, 201), (103, 100)])
def test_true_up(auth_on, monkeypatch, actual, billed):
    job = _analyzed_job(seconds=100)
    monkeypatch.setattr(M, "analyze_only",
                        lambda **kw: analysis_result(kw["output_dir"], actual))
    M._run_analyze_inner(job.id)
    assert store.get(job.id).status == "awaiting_review"
    usage = accounts.get_usage(job.id)
    assert usage["seconds_billed"] == billed
    assert usage["seconds_actual"] == actual


@pytest.mark.parametrize("exc,refunded", [
    (OSError(28, "No space left on device"), True),
    (RuntimeError("ffmpeg orientation-normalize failed (hdr=False):\n..."), True),
    (FileNotFoundError("ffprobe"), True),
    # Content failures: charged — except (almost) no speech at all.
    (RuntimeError("No speech detected in the video."), True),
    (pipeline.NoSpeechError(), True),
    (pipeline.NoSpeechError(speech_seconds=12.0), False),
    (ValueError("Video has no audio track"), True),
    (ValueError("nothing to apply"), False),
])
def test_refund_only_for_infrastructure_failures(auth_on, monkeypatch, exc,
                                                 refunded):
    job = _analyzed_job()

    def boom(**kw):
        raise exc
    monkeypatch.setattr(M, "analyze_only", boom)
    M._run_analyze_inner(job.id)
    assert store.get(job.id).status == "error"
    assert bool(accounts.get_usage(job.id)["refunded"]) == refunded


def test_container_restart_refund(auth_on):
    job = _analyzed_job()
    store.update(job.id, status="processing")
    store.mark_stuck_as_error()
    M._refund_interrupted()
    assert accounts.get_usage(job.id)["refunded"] == 1


def test_deleting_a_job_keeps_the_usage(client, billing_on, bearer, probe):
    job_id = _upload(client, bearer()).json()["job_id"]
    store.update(job_id, status="done")
    assert client.delete(f"/jobs/{job_id}", headers=bearer()).status_code == 200
    assert store.get(job_id) is None
    assert accounts.get_usage(job_id)["seconds_billed"] == 60


# ── Stripe status mapping, test mode, configuration ─────────────────

T0 = 1788256800.0       # 2026-09-01 10:00 UTC
PEND = 1790848800.0     # 2026-10-01 10:00 UTC


def _stripe_sub(status, **fields):
    sub = {"id": "sub_1", "object": "subscription", "status": status,
           "livemode": True, "customer": "cus_1", "created": T0,
           "cancel_at": None, "cancel_at_period_end": False,
           "canceled_at": None, "ended_at": None, "trial_end": None,
           "metadata": {},
           "items": {"data": [{"price": {"id": "price_pro_1"},
                               "current_period_end": PEND}]}}
    sub.update(fields)
    return sub


@pytest.mark.parametrize("status,fields,ours,renews,ends", [
    ("active", {}, "active", PEND, None),
    ("trialing", {"trial_end": PEND - 99}, "on_trial", PEND - 99, None),
    ("active", {"cancel_at_period_end": True}, "cancelled", PEND, PEND),
    # flexible billing mode: a period-end cancel shows as cancel_at
    ("active", {"cancel_at": PEND}, "cancelled", PEND, PEND),
    ("active", {"cancel_at": PEND + 5 * 86400}, "cancelled", PEND,
     PEND + 5 * 86400),
    ("trialing", {"trial_end": PEND, "cancel_at_period_end": True},
     "cancelled", PEND, PEND),
    ("past_due", {}, "past_due", PEND, None),
    ("unpaid", {}, "unpaid", PEND, None),
    ("paused", {}, "paused", PEND, None),
    ("canceled", {"ended_at": PEND - 7, "canceled_at": PEND - 9},
     "expired", PEND, PEND - 7),
    ("canceled", {"canceled_at": PEND - 9}, "expired", PEND, PEND - 9),
    # first payment pending: no access, but no second checkout either
    ("incomplete", {}, "unpaid", PEND, None),
    ("incomplete_expired", {"ended_at": T0 + 82800}, "expired", PEND,
     T0 + 82800),
])
def test_stripe_status_mapping(status, fields, ours, renews, ends):
    row = billing._sub_row(_stripe_sub(status, **fields), "user_a",
                           fetched_at=123.0)
    assert (row["status"], row["renews_at"], row["ends_at"]) == (
        ours, renews, ends)
    assert row["ls_updated_at"] == 123.0 and row["created_at"] == T0
    assert row["portal_url"] is None and row["update_payment_url"] is None


def test_sub_row_fields(monkeypatch):
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro_1")
    sub = _stripe_sub("active", livemode=False,
                      customer={"id": "cus_9", "object": "customer"})
    # fetched_at is required: the caller stamps when its read started.
    with pytest.raises(TypeError):
        billing._sub_row(sub, "user_a")
    row = billing._sub_row(sub, "user_a", T0 + 7)
    assert row["variant_id"] == "price_pro_1" and row["plan"] == "pro"
    assert row["test_mode"] == 1 and row["customer_id"] == "cus_9"
    assert row["ls_updated_at"] == T0 + 7
    # Older API versions: the period end on the subscription itself.
    del sub["items"]["data"][0]["current_period_end"]
    sub["current_period_end"] = PEND + 1
    assert billing._sub_row(sub, "user_a", T0)["renews_at"] == PEND + 1


@pytest.mark.parametrize("status,granting,blocks", [
    ("active", True, True), ("trialing", True, True),
    ("past_due", True, True), ("unpaid", False, True),
    ("paused", False, True), ("incomplete", False, True),
    ("canceled", False, False), ("incomplete_expired", False, False)])
def test_mapped_statuses_grant_and_block(monkeypatch, status, granting,
                                         blocks):
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro_1")
    accounts.upsert_subscription(billing._sub_row(
        _stripe_sub(status, ended_at=T0), "user_a", time.time()))
    assert (accounts.entitlement("user_a", now=T0 + 3600) is not None) \
        == granting
    assert (accounts.open_subscription("user_a", now=T0 + 3600)
            is not None) == blocks


@pytest.mark.parametrize("key,test_mode", [
    ("sk_test_dummy", True), ("rk_test_dummy", True),
    ("sk_live_dummy", False), ("rk_live_dummy", False), ("", False)])
def test_test_mode_comes_from_the_key(monkeypatch, key, test_mode):
    monkeypatch.setenv("STRIPE_SECRET_KEY", key)
    assert accounts.test_mode() is test_mode


def test_status_reasons(client, billing_on, monkeypatch):
    assert billing.status() == (True, None)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "pk_live_dummy")
    assert billing.status() == (
        False, "invalid STRIPE_SECRET_KEY (sk_… or rk_…)")
    monkeypatch.delenv("STRIPE_SECRET_KEY")
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET")
    assert billing.status() == (
        False, "missing STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "rk_live_dummy")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_x")
    for plan in ("STARTER", "PRO", "STUDIO"):
        monkeypatch.delenv(f"STRIPE_PRICE_{plan}")
    assert billing.status() == (False, "missing STRIPE_PRICE_<PLAN>")
    cfg = client.get("/billing/config").json()
    assert cfg["enabled"] is False
    assert cfg["reason"] == "missing STRIPE_PRICE_<PLAN>"


def test_log_status_never_prints_keys(billing_on, monkeypatch, capsys):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_secretvalue")
    billing.log_status()
    monkeypatch.setenv("STRIPE_SECRET_KEY", "pk_test_secretvalue")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "oops_secretvalue")
    billing.log_status()
    out = capsys.readouterr().out
    assert "TEST MODE" in out and "WARNING: STRIPE_WEBHOOK_SECRET" in out
    assert "secretvalue" not in out


# ── Stripe HTTP ──────────────────────────────────────────────────────


def test_form_encoding():
    assert billing._form_encode({
        "mode": "subscription", "managed_payments": {"enabled": True},
        "line_items": [{"price": "price_1", "quantity": 1}],
        "metadata": {"a b": "x&y=z"}, "skip": None, "off": False,
    }) == ("mode=subscription&managed_payments%5Benabled%5D=true"
           "&line_items%5B0%5D%5Bprice%5D=price_1"
           "&line_items%5B0%5D%5Bquantity%5D=1"
           "&metadata%5Ba+b%5D=x%26y%3Dz&off=false")


def test_request_headers_and_idempotency(billing_on):
    api = billing_on
    billing._stripe_request("POST", "/v1/checkout/sessions", {"mode": "x"})
    billing._stripe_request("POST", "/v1/checkout/sessions", {"mode": "x"})
    billing._stripe_request("GET", "/v1/subscriptions", {"limit": 3})
    p1, p2, g = api.calls
    assert p1.headers["authorization"] == "Bearer sk_live_dummy"
    assert p1.headers["stripe-version"] == billing.STRIPE_API_VERSION \
        == "2026-11-18.endive"
    assert p1.headers["content-type"] == "application/x-www-form-urlencoded"
    assert p1.headers["idempotency-key"] != p2.headers["idempotency-key"]
    assert len(p1.headers["idempotency-key"]) == 36  # uuid4
    assert "idempotency-key" not in g.headers
    assert g.headers["stripe-version"] == "2026-11-18.endive"
    assert g.params == {"limit": "3"}


@pytest.mark.parametrize("url", [
    "https://api.stripe.com.evil.example/v1/x", "http://api.stripe.com/v1/x",
    "https://evil.example/v1/x", "https://api.stripe.com/v2/x",
    "https://user@api.stripe.com/v1/x"])
def test_request_refuses_other_urls(billing_on, url):
    with pytest.raises(billing.BillingProviderError) as e:
        billing._stripe_request("GET", url)
    assert e.value.status == 0
    assert billing_on.calls == []


def test_provider_errors_keep_status_and_hide_secrets(billing_on,
                                                     monkeypatch):
    def refuse(req, timeout):
        import io
        import urllib.error
        body = ('{"error": {"type": "invalid_request_error", "code": '
                '"email_invalid", "message": "Invalid email: '
                "'jane.o'neil@example.com' (key sk_live_abc123)\"}}")
        raise urllib.error.HTTPError(req.full_url, 400, "bad", {},
                                     io.BytesIO(body.encode()))
    monkeypatch.setattr(billing, "_send", refuse)
    with pytest.raises(billing.BillingProviderError) as e:
        billing._stripe_request("GET", "/v1/prices/price_1")
    assert e.value.status == 400
    assert "invalid_request_error/email_invalid" in str(e.value)
    assert "jane" not in str(e.value) and "neil" not in str(e.value)
    assert "sk_live_abc123" not in str(e.value)
    billing_on.offline = True
    monkeypatch.setattr(billing, "_send", billing_on)
    with pytest.raises(billing.BillingProviderError) as e:
        billing._stripe_request("GET", "/v1/prices/price_1")
    assert e.value.status == 0


# ── checkout / portal ────────────────────────────────────────────────

# Parameters Managed Payments refuses (Stripe decides them itself).
_MP_FORBIDDEN = ("automatic_tax", "tax_id_collection", "payment_method_types",
                 "payment_method_configuration", "customer_update",
                 "shipping_address_collection", "shipping_options",
                 "invoice_creation", "subscription_data[default_tax_rates]",
                 "adaptive_pricing", "subscription_data[invoice_settings]",
                 "subscription_data[application_fee_percent]")


def test_checkout(client, shop, click, bearer, monkeypatch):
    monkeypatch.setenv("CLEO_APP_URL", "https://app.example/")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    monkeypatch.setenv("CLEO_BILLING_TESTERS", "user_a")
    r = click(plan="starter")
    assert r.status_code == 200, r.text
    assert r.json()["url"] == shop.stripe.checkout_url
    [call] = shop.stripe.posts("/v1/checkout/sessions")
    sig = billing.checkout_signature("user_a")
    order = contracts.order_get(r.json()["order"]["id"])
    assert call.params == {
        "mode": "subscription",
        "managed_payments[enabled]": "true",
        "line_items[0][price]": "price_starter_1",
        "line_items[0][quantity]": "1",
        "client_reference_id": "user_a",
        "metadata[user_id]": "user_a",
        "metadata[sig]": sig,
        "metadata[order]": order["id"],
        "subscription_data[metadata][user_id]": "user_a",
        "subscription_data[metadata][sig]": sig,
        "subscription_data[metadata][order]": order["id"],
        "locale": "de",
        "expires_at": str(int(order["ordered_at"] + 86400)),
        "consent_collection[terms_of_service]": "required",
        "custom_text[terms_of_service_acceptance][message]":
            contract_texts.stripe_terms_box("starter", 1199),
        "success_url": "https://app.example/app/account?billing=success",
        "cancel_url": "https://app.example/pricing/order?plan=starter",
        "customer_email": "lena@example.com",
    }
    assert not [k for k in call.params
                if k.startswith(_MP_FORBIDDEN)]
    # Stripe's own tick box can be left out, should it look wrong.
    monkeypatch.setenv("CLEO_CHECKOUT_TERMS_BOX", "0")
    assert click(plan="starter").status_code == 200
    params = shop.stripe.last("/v1/checkout/sessions").params
    assert not [k for k in params if k.startswith(("consent", "custom_"))]
    # The way to pay from before there were orders sells nothing any more.
    r = client.post("/billing/checkout", headers=bearer(),
                    json={"plan": "starter"})
    assert (r.status_code, r.json()["code"]) == (409, "order_required")
    assert len(shop.stripe.posts("/v1/checkout/sessions")) == 2


def test_checkout_reuses_the_stripe_customer(client, shop, click):
    """A returning customer checks out as the same Stripe customer
    (customer and customer_email exclude each other)."""
    add_sub("sub_old", status="expired", customer_id="cus_old")
    add_sub("sub_sandbox", status="expired", customer_id="cus_sandbox",
            test_mode=1, created_at=time.time())
    accounts.ensure_user("user_a", "a@example.com")
    r = click()
    assert r.status_code == 200
    params = shop.stripe.last("/v1/checkout/sessions").params
    assert params["customer"] == "cus_old"  # not the sandbox one
    assert "customer_email" not in params
    # No customer: the address. No address either: no order, because its
    # contract couldn't be confirmed.
    assert click("user_new", email="new@example.com").status_code == 200
    params = shop.stripe.last("/v1/checkout/sessions").params
    assert "customer" not in params
    assert params["customer_email"] == "new@example.com"
    n = len(shop.stripe.calls)
    r = click("user_nobody", email=None)
    assert (r.status_code, r.json()["code"]) == (409, "email_missing")
    assert len(shop.stripe.calls) == n
    assert contracts.orders_of("user_nobody") == []


def test_checkout_survives_a_deleted_stripe_customer(client, shop, click,
                                                     capsys):
    """The stored customer was deleted (Dashboard clean-up, a customer
    data-deletion request): Stripe says resource_missing, so the checkout
    is made again once, as a new customer with the e-mail."""
    add_sub("sub_old", status="expired", customer_id="cus_gone")
    accounts.ensure_user("user_a", "a@example.com")
    shop.stripe.deleted_customers.add("cus_gone")
    r = click()
    assert r.status_code == 200, r.text
    assert r.json()["url"] == shop.stripe.checkout_url
    posts = shop.stripe.posts("/v1/checkout/sessions")
    assert len(posts) == 2
    assert posts[0].params["customer"] == "cus_gone"
    assert "customer" not in posts[1].params
    assert posts[1].params["customer_email"] == "a@example.com"
    assert posts[0].headers["idempotency-key"] != \
        posts[1].headers["idempotency-key"]
    out = capsys.readouterr().out
    assert "no longer exists" in out and "cus_gone" not in out
    # Any other refusal is not retried.
    shop.stripe.deleted_customers.clear()
    shop.stripe.down = True
    n = len(shop.stripe.calls)
    r = click("user_b")
    assert r.status_code == 502
    assert len(shop.stripe.calls) == n + 1


def test_only_a_missing_customer_triggers_the_fallback():
    err = billing.BillingProviderError
    assert billing._customer_missing(err(
        400, "invalid_request_error/resource_missing: No such customer: "
             "'cus_1' (param customer)"))
    assert billing._customer_missing(err(
        404, "invalid_request_error/resource_missing: No such customer: "
             "'cus_1'"))
    # A missing price is resource_missing too, but not the customer's.
    assert not billing._customer_missing(err(
        400, "invalid_request_error/resource_missing: No such price: "
             "'price_1' (param line_items[0][price])"))
    assert not billing._customer_missing(err(
        500, "api_error/-: No such customer (param customer)"))


def test_checkout_prefers_clerk_email(client, shop, click, monkeypatch):
    monkeypatch.setattr(billing, "clerk_email", lambda uid: "real@example.com")
    r = click(email=None)
    assert r.status_code == 200
    params = shop.stripe.last("/v1/checkout/sessions").params
    assert params["customer_email"] == "real@example.com"
    assert accounts.get_user("user_a")["email"] == "real@example.com"
    # What a browser sends along is never taken for the address.
    assert shop.mail.last().to == "real@example.com"


def test_checkout_refused_when_subscribed(client, shop, click):
    add_sub("sub_1", plan="starter")
    r = click()
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "already_subscribed",
        "portal_url": "https://billing.stripe.com/p/session/cus_1"}
    assert "/v1/checkout/sessions" not in shop.stripe.paths()
    # Portal session refused: still 409, the web then calls /billing/portal.
    shop.stripe.portal_down = True
    r = click()
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "already_subscribed",
                                  "portal_url": None}
    assert "/v1/checkout/sessions" not in shop.stripe.paths()


def test_checkout_refused_when_subscribed_meanwhile(client, shop, click,
                                                    bearer):
    """The page was loaded before, the click comes after: refused as the
    page is."""
    page = client.get("/billing/order?plan=pro", headers=bearer()).json()
    add_sub("sub_1", plan="starter")
    r = client.post("/billing/orders", headers=bearer(), json={
        "plan": "pro", "version": page["version"], "token": "t" * 20,
        "ticks": {t["key"]: True for t in page["ticks"]}})
    assert (r.status_code, r.json()["code"]) == (409, "already_subscribed")
    assert "/v1/checkout/sessions" not in shop.stripe.paths()


def test_test_mode_checkout_is_for_testers_only(client, shop, click,
                                               fake_clerk, monkeypatch):
    """With a sandbox key, the public must not get a plan for the public
    test card number."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    assert client.get("/billing/config").json()["test_mode"] is True
    fake_clerk.set("user_stranger", "stranger@example.com")
    r = click("user_stranger", email=None)
    assert r.status_code == 403
    assert r.json()["detail"] == {"code": "test_mode_testers_only"}
    assert "/v1/checkout/sessions" not in shop.stripe.paths()
    monkeypatch.setenv("CLEO_BILLING_TESTERS", "owner@example.com")
    # An address entry matches the verified primary address only, read
    # from Clerk at the checkout (backend/identity.py) — not an
    # unverified one.
    fake_clerk.set("user_unverified", "owner@example.com", verified=False)
    assert click("user_unverified", email=None).status_code == 403
    fake_clerk.set("user_owner", "owner@example.com")
    assert click("user_owner", email=None).status_code == 200
    monkeypatch.setenv("CLEO_COMP_USERS", "user_friend")
    fake_clerk.set("user_friend", "friend@example.com")
    assert click("user_friend", email=None).status_code == 200
    # Live key: everyone.
    monkeypatch.setenv("STRIPE_SECRET_KEY", "rk_live_dummy")
    assert click("user_stranger", email=None).status_code == 200


def test_comp_user_with_subscription_cannot_buy_twice(client, shop, click,
                                                      monkeypatch):
    monkeypatch.setenv("CLEO_COMP_USERS", "user_a")
    add_sub("sub_1", plan="pro")
    r = click(plan="starter")
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "already_subscribed",
        "portal_url": "https://billing.stripe.com/p/session/cus_1"}
    assert "/v1/checkout/sessions" not in shop.stripe.paths()


@pytest.mark.parametrize("status,blocked", [
    ("paused", True), ("unpaid", True), ("expired", False)])
def test_paused_or_unpaid_subscription_blocks_checkout(client, shop, click,
                                                       status, blocked):
    """Resuming / fixing the card goes through the portal — a second
    checkout would bill twice once the old one comes back. (Stripe's
    incomplete is stored as unpaid.)"""
    add_sub("sub_old", plan="pro", status=status, customer_id="cus_old")
    r = click()
    if blocked:
        assert r.status_code == 409
        assert r.json()["detail"]["portal_url"] == \
            "https://billing.stripe.com/p/session/cus_old"
    else:
        assert r.status_code == 200
        assert shop.stripe.last("/v1/checkout/sessions").params[
            "customer"] == "cus_old"


def test_checkout_errors(client, shop, click, bearer, monkeypatch, capsys):
    for plan in ("gold", "", 3, None):
        r = client.post("/billing/orders", headers=bearer(), json={
            "plan": plan, "token": "t" * 20})
        assert (r.status_code, r.json()["code"]) == (400, "unknown_plan")
    assert click(plan="gold").status_code == 400
    assert client.post("/billing/orders",
                       json={"plan": "pro"}).status_code == 401
    client.get("/billing/config")           # the prices are known
    shop.stripe.down = True
    r = click(email="secret@example.com")
    assert r.status_code == 502 and r.json()["code"] == "checkout_failed"
    assert "secret@example.com" not in capsys.readouterr().out
    # Comp users may still buy.
    shop.stripe.down = False
    monkeypatch.setenv("CLEO_COMP_USERS", "user_a")
    assert click().status_code == 200


def test_portal(client, billing_on, bearer, monkeypatch):
    assert client.get("/billing/portal", headers=bearer()).status_code == 404
    add_sub("sub_1", customer_id="cus_7")
    r = client.get("/billing/portal", headers=bearer())
    assert r.json() == {"url": "https://billing.stripe.com/p/session/cus_7"}
    call = billing_on.last("/v1/billing_portal/sessions")
    assert call.method == "POST"
    assert call.params == {"customer": "cus_7",
                           "return_url": "https://cleocuts.com/app/account"}
    monkeypatch.setenv("STRIPE_PORTAL_CONFIGURATION", "bpc_123")
    client.get("/billing/portal", headers=bearer())
    assert billing_on.last("/v1/billing_portal/sessions").params[
        "configuration"] == "bpc_123"
    # Stripe refuses / is down: a 5xx the web shows as "portal failed".
    billing_on.portal_down = True
    r = client.get("/billing/portal", headers=bearer())
    assert r.status_code == 502 and r.json()["code"] == "bad_gateway"


def test_portal_needs_a_stripe_customer(client, billing_on, bearer,
                                        monkeypatch):
    # A row without a Stripe customer (e.g. from Lemon Squeezy) or one
    # of the other mode doesn't count.
    add_sub("sub_ls", customer_id="42")
    add_sub("sub_sandbox", customer_id="cus_sandbox", test_mode=1)
    r = client.get("/billing/portal", headers=bearer())
    assert r.status_code == 404 and r.json()["code"] == "no_subscription"
    assert "/v1/billing_portal/sessions" not in billing_on.paths()
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    assert client.get("/billing/portal", headers=bearer()).json() == {
        "url": "https://billing.stripe.com/p/session/cus_sandbox"}


def test_billing_routes_off(client, auth_on, bearer):
    assert client.post("/billing/checkout", headers=bearer(),
                       json={"plan": "pro"}).status_code == 404
    assert client.get("/billing/portal", headers=bearer()).status_code == 404


# ── config ───────────────────────────────────────────────────────────


def test_price_lookup_cache(client, billing_on):
    """Prices are cached for an hour; a failed lookup only for 5 min."""
    api = billing_on
    pro = lambda: {p["id"]: p for p in
                   client.get("/billing/config").json()["plans"]}["pro"]
    assert pro()["price_formatted"] is None  # 404: no such price
    api.prices["price_pro_1"] = {"unit_amount": 1900, "currency": "eur",
                                 "recurring": {"interval": "month"},
                                 "tax_behavior": "inclusive"}
    assert pro()["price_formatted"] is None  # still the cached failure
    key = "price:price_pro_1"
    ts, value = billing._price_cache[key]
    billing._price_cache[key] = (ts - 301, value)
    assert pro() == {"id": "pro", "name": "Pro", "minutes": 240.0,
                     "retention_days": 30, "price_formatted": "€19.00",
                     "price": 1900, "currency": "EUR",
                     "interval": "month", "available": True}
    n = api.paths().count("/v1/prices/price_pro_1")
    ts, value = billing._price_cache[key]
    billing._price_cache[key] = (ts - 3000, value)  # < 1 h: cached
    pro()
    assert api.paths().count("/v1/prices/price_pro_1") == n
    billing._price_cache[key] = (ts - 3601, value)
    pro()
    assert api.paths().count("/v1/prices/price_pro_1") == n + 1


def test_config(client, billing_on, monkeypatch):
    monkeypatch.delenv("STRIPE_PRICE_STUDIO")
    billing_on.prices["price_starter_1"] = {
        "unit_amount": 900, "currency": "usd",
        "recurring": {"interval": "month"}}
    billing_on.prices["price_pro_1"] = {"unit_amount": None,
                                        "currency": "eur"}  # not per unit
    cfg = client.get("/billing/config").json()
    assert cfg["enabled"] is True and cfg["enforce"] is False
    assert cfg["test_mode"] is False and "reason" not in cfg
    plans = {p["id"]: p for p in cfg["plans"]}
    assert plans["starter"]["price_formatted"] == "$9.00"
    assert plans["starter"]["currency"] == "USD"
    assert plans["starter"]["interval"] == "month"
    assert plans["starter"]["minutes"] == 90
    assert plans["starter"]["retention_days"] == 14
    assert plans["pro"]["price_formatted"] is None  # lookup failed
    assert plans["pro"]["available"] is True
    assert plans["studio"]["available"] is False
    assert set(plans["studio"]) == set(plans["starter"])
    n = len(billing_on.calls)
    client.get("/billing/config")
    assert len(billing_on.calls) == n  # cached


@pytest.mark.sqlite_only
def test_billing_refuses_tmp_db(client, billing_on, monkeypatch):
    import backend.jobs as jobs
    monkeypatch.delenv("CLEO_JOB_DB")
    monkeypatch.setattr(jobs, "_db_path", lambda: "/tmp/cleo_jobs.db")
    cfg = client.get("/billing/config").json()
    assert cfg["enabled"] is False and cfg["reason"] == "db_not_persistent"


def test_config_without_auth(client):
    cfg = client.get("/billing/config").json()
    assert cfg["enabled"] is False and cfg["reason"] == "auth_disabled"
    assert [p["id"] for p in cfg["plans"]] == ["starter", "pro", "studio"]


# ── GET /me ──────────────────────────────────────────────────────────


def test_me_auth_off(client):
    assert client.get("/me").json() == {"auth_enabled": False}


def test_me_auth_only(client, auth_on, bearer):
    me = client.get("/me", headers=bearer()).json()
    assert me["auth_enabled"] is True
    assert me["user"] == {"id": "user_a", "email": None}
    assert me["billing"]["enabled"] is False
    assert me["plan"] is None and me["minutes"] is None
    assert me["subscription"] is None
    assert isinstance(me["media_token"], str)


def test_me_with_subscription(client, billing_on, bearer, probe):
    add_sub("sub_1", plan="pro", period_start=_ts("2026-09-10T00:00:00"),
            renews_at=_ts("2099-10-10T00:00:00"))
    billing_on.sub("sub_1")
    probe["seconds"] = 90
    _upload(client, bearer())
    me = client.get("/me", headers=bearer()).json()
    assert me["plan"] == "pro"
    assert me["subscription"] == {"status": "active", "plan": "pro",
                                  "renews_at": "2099-10-10T00:00:00Z",
                                  "ends_at": None, "test_mode": False}
    m = me["minutes"]
    assert (m["limit"], m["used"], m["remaining"]) == (240.0, 1.5, 238.5)
    assert m["period_start"] == "2026-09-10T00:00:00Z"
    assert m["period_end"] == "2026-10-10T00:00:00Z"
    assert me["billing"] == {"enabled": True, "enforce": False,
                             "test_mode": False}


def test_me_shows_lapsed_subscription(client, billing_on, bearer):
    add_sub("sub_1", status="expired")
    billing_on.sub("sub_1", status="canceled", ended_at=time.time() - 60)
    me = client.get("/me", headers=bearer()).json()
    assert me["plan"] is None and me["minutes"] is None
    assert me["subscription"]["status"] == "expired"


def test_me_refreshes_stale_subscription(client, billing_on, bearer):
    # Local: active, renewal date passed, last sync 2 h ago. Stripe:
    # cancelled at a date that has passed too.
    add_sub("sub_1", renews_at=time.time() - 60)
    with accounts._lock:
        accounts._db().execute("UPDATE subscriptions SET updated_at = ?",
                               (accounts.ts(time.time() - 7200),))
    billing_on.sub("sub_1", status="active", cancel_at=946684800,
                   period_end=946684800)  # 2000-01-01
    me = client.get("/me", headers=bearer()).json()
    assert "/v1/subscriptions/sub_1" in billing_on.paths("GET")
    assert me["plan"] is None
    assert me["subscription"]["status"] == "cancelled"


def test_me_refresh_backs_off_while_stripe_is_down(client, billing_on,
                                                  bearer):
    add_sub("sub_1", renews_at=time.time() - 60)
    add_sub("sub_2", plan="starter", renews_at=time.time() - 60)
    with accounts._lock:
        accounts._db().execute("UPDATE subscriptions SET updated_at = ?",
                               (accounts.ts(time.time() - 7200),))
    billing_on.down = True
    for _ in range(3):
        assert client.get("/me", headers=bearer()).status_code == 200
    fetches = [p for p in billing_on.paths()
               if p.startswith("/v1/subscriptions/")]
    # One attempt, and the outage stopped the loop before sub_2.
    assert len(fetches) == 1
    # Tried again once the back-off has passed.
    billing_on.down = False
    billing_on.sub("sub_1")
    billing_on.sub("sub_2", price="price_starter_1")
    billing.refresh_user("user_a", now=time.time() + 301)
    fetches = [p for p in billing_on.paths()
               if p.startswith("/v1/subscriptions/")]
    assert len(fetches) >= 3
    # A network failure (status 0) backs off the same way.
    billing._refresh_tried.clear()
    billing_on.offline = True
    n = len(billing_on.calls)
    for _ in range(2):
        billing.refresh_user("user_a", now=time.time() + 4000)
    assert len(billing_on.calls) == n + 1


def test_me_refresh_skips_rows_stripe_cannot_return(client, billing_on,
                                                     bearer, capsys,
                                                     monkeypatch):
    """A key sees one mode only: a sandbox row under a live key (or the
    other way round) and a Lemon Squeezy row (numeric id) are never
    re-read — each would 404 on every /me, forever."""
    past = time.time() - 60
    add_sub("sub_sandbox", renews_at=past, test_mode=1)
    add_sub("4711", renews_at=past)                   # Lemon Squeezy
    add_sub("sub_live", renews_at=past)
    with accounts._lock:
        accounts._db().execute("UPDATE subscriptions SET updated_at = ?",
                               (accounts.ts(time.time() - 7200),))
    billing_on.sub("sub_live")
    assert client.get("/me", headers=bearer()).status_code == 200
    fetches = [p for p in billing_on.paths("GET")
               if p.startswith("/v1/subscriptions/")]
    assert fetches == ["/v1/subscriptions/sub_live"]
    assert "failed" not in capsys.readouterr().out
    # Under a sandbox key it is the other way round.
    billing._refresh_tried.clear()
    billing_on.calls.clear()
    billing_on.sub("sub_sandbox", livemode=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    billing.refresh_user("user_a", now=time.time() + 400)
    fetches = [p for p in billing_on.paths("GET")
               if p.startswith("/v1/subscriptions/")]
    assert fetches == ["/v1/subscriptions/sub_sandbox"]


def test_latest_subscription_is_stable_across_resyncs(client, billing_on,
                                                      bearer):
    """The subscription /me shows is the newest by creation, not by
    sync time (every re-sync bumps the local and the API-read time)."""
    t26, t25 = _ts("2026-03-01T00:00:00"), _ts("2025-06-01T00:00:00")
    add_sub("pro26", plan="pro", status="paused", created_at=t26,
            ls_updated_at=t26)
    add_sub("starter25", plan="starter", status="expired", created_at=t25,
            ls_updated_at=t25, ends_at=t25)
    # Listed oldest last, so the newer one is re-read first.
    billing_on.sub("pro26", status="paused", created=t26)
    billing_on.sub("starter25", status="canceled", price="price_starter_1",
                   created=t25, ended_at=t25)
    for _ in range(3):
        billing.reconcile()
        assert accounts.latest_subscription("user_a")["id"] == "pro26"
    me = client.get("/me", headers=bearer()).json()
    assert me["subscription"]["status"] == "paused"
    assert me["subscription"]["plan"] == "pro"


def test_me_comp(client, billing_on, bearer, monkeypatch):
    monkeypatch.setenv("CLEO_COMP_USERS", "user_a")
    me = client.get("/me", headers=bearer()).json()
    assert me["plan"] == "studio" and me["comp"] is True
    assert me["subscription"] is None
    assert me["minutes"]["limit"] == 630.0


def test_probe_duration(tmp_path):
    """Real ffprobe: a normal MP4, and a streamed WebM whose header has
    no duration (MediaRecorder) — the packet-scan fallback."""
    import shutil
    import subprocess
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")
    mp4 = tmp_path / "a.mp4"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=64x64:rate=10:duration=3", str(mp4)],
                   check=True)
    assert M._probe_duration(str(mp4)) == pytest.approx(3.0, abs=0.2)
    webm = tmp_path / "live.webm"
    # Piped output can't seek back to write the duration → like a
    # MediaRecorder recording.
    with open(webm, "wb") as out:
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                        "testsrc=size=64x64:rate=10:duration=4",
                        "-c:v", "libvpx", "-f", "webm", "-"],
                       stdout=out, check=True)
    fmt = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration", "-of", "csv=p=0", str(webm)],
                         capture_output=True, text=True).stdout.strip()
    assert fmt in ("N/A", "")  # the case the fallback exists for
    assert M._probe_duration(str(webm)) == pytest.approx(3.9, abs=0.3)
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video")
    assert M._probe_duration(str(junk)) is None
