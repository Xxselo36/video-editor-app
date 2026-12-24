"""POST /billing/webhook (Stripe): signature, idempotency, ordering,
refetch, user binding, periods; and the reconcile / refresh sync paths."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.parse

import pytest

from backend import accounts, billing
from conftest import (FIXTURE_SUB, FIXTURES, PRICES, WEBHOOK_SECRET,
                      add_sub, event_payload, stripe_signature)

SUB = FIXTURE_SUB
CREATED = 1788256800          # the fixtures' subscription start (2026-09-01)
PERIOD_END = 1790848800       # its first period end (2026-10-01)


def _raw(payload) -> bytes:
    return payload if isinstance(payload, bytes) else json.dumps(payload).encode()


def _post(client, payload, secret=WEBHOOK_SECRET, signature=None, t=None):
    raw = _raw(payload)
    sig = (signature if signature is not None
           else stripe_signature(raw, secret, t=t))
    return client.post("/billing/webhook", content=raw,
                       headers={"Stripe-Signature": sig,
                                "Content-Type": "application/json"})


def _event(etype, obj, evt_id=None, livemode=True):
    return {"id": evt_id or f"evt_{time.time_ns()}", "object": "event",
            "type": etype, "livemode": livemode, "created": int(time.time()),
            "data": {"object": obj}}


def _sub_event(api, etype="customer.subscription.updated", evt_id=None,
               sid=SUB):
    """An event whose payload is the API's current subscription."""
    return _event(etype, json.loads(json.dumps(api.subs[sid])), evt_id)


# ── signature ────────────────────────────────────────────────────────


def test_webhook_off_without_billing(client, auth_on):
    raw = b"{}"
    r = client.post("/billing/webhook", content=raw,
                    headers={"Stripe-Signature": stripe_signature(raw)})
    assert r.status_code == 404


def test_signature_is_checked_on_raw_bytes(client, billing_on):
    raw = b'{"id": "evt_1", "type": "charge.succeeded",  "data": {}}'
    assert _post(client, raw).status_code == 200
    assert _post(client, raw, secret="whsec_wrong").status_code == 400
    assert _post(client, raw, signature="").status_code == 400
    # Re-serialised body (different whitespace) → different signature.
    reser = json.dumps(json.loads(raw)).encode()
    assert _post(client, reser, signature=stripe_signature(raw)).status_code == 400
    # The old Lemon Squeezy header counts for nothing.
    r = client.post("/billing/webhook", content=raw,
                    headers={"X-Signature": stripe_signature(raw)})
    assert r.status_code == 400
    # Non-ASCII header must be a clean 400, not a TypeError / 500.
    r = client.post("/billing/webhook", content=raw,
                    headers={"Stripe-Signature": "t=1,v1=ä".encode("latin-1")})
    assert r.status_code == 400
    assert billing.verify_signature(raw, "t=1,v1=ä") is False
    assert billing.verify_signature(raw, "ä") is False


def test_signature_timestamp_tolerance(client, billing_on):
    raw = b'{"id": "evt_1", "type": "charge.succeeded", "data": {}}'
    now = int(time.time())
    assert _post(client, raw, t=now - 280).status_code == 200
    # A replay of an old delivery: valid HMAC, too old.
    assert _post(client, raw, t=now - 301 - 5).status_code == 400
    assert _post(client, raw, t=now + 400).status_code == 400
    sig = stripe_signature(raw, t=1_000_000)
    assert billing.verify_signature(raw, sig, now=1_000_000 + 300) is True
    assert billing.verify_signature(raw, sig, now=1_000_000 + 301) is False


def test_signature_header_entries(billing_on):
    """Several v1 entries (any may match), v0 and Stripe's unsigned debug
    entries are ignored, in any order; t and v1 are required."""
    raw = b'{"id": "evt_1"}'
    t = int(time.time())
    good = stripe_signature(raw, t=t).split(",")[1]  # "v1=<hex>"
    v0 = "v0=" + "0" * 64
    assert billing.verify_signature(
        raw, f"t={t},v1={'f' * 64},{good},{v0}")
    assert billing.verify_signature(
        raw, f"secret=whsec_****,{v0}, {good} ,destination=we_1,t={t},"
             "payload=x")
    assert not billing.verify_signature(raw, f"t={t},v1={'f' * 64},{v0}")
    assert not billing.verify_signature(raw, f"t={t},{v0}")          # no v1
    assert not billing.verify_signature(raw, good)                    # no t
    assert not billing.verify_signature(raw, f"t=abc,{good}")
    assert not billing.verify_signature(raw, f"t=,{good}")
    # Signed with another timestamp than the one in the header.
    assert not billing.verify_signature(raw, f"t={t - 1},{good}")


@pytest.mark.parametrize("digits", [13, 400, 5000])
def test_overlong_signature_timestamp_is_refused(client, billing_on, digits):
    """An unauthenticated header with a huge t is a clean False / 400:
    not an OverflowError (float math, > ~309 digits) or a ValueError
    (int() refuses > 4300 digits) escaping as a 500."""
    raw = b'{"id": "evt_1", "type": "charge.succeeded", "data": {}}'
    header = f"t={'1' * digits},v1={'0' * 64}"
    assert billing.verify_signature(raw, header) is False
    # Even with a valid HMAC over that timestamp.
    t = "1" * digits
    v1 = hmac.new(WEBHOOK_SECRET.encode(), t.encode() + b"." + raw,
                  hashlib.sha256).hexdigest()
    assert billing.verify_signature(raw, f"t={t},v1={v1}") is False
    r = client.post("/billing/webhook", content=raw,
                    headers={"Stripe-Signature": header})
    assert r.status_code == 400


def test_rotated_secret_list(client, billing_on, monkeypatch):
    """While a secret is rolled both are accepted; then only the new."""
    raw = b'{"id": "evt_1", "type": "charge.succeeded", "data": {}}'
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_new, whsec_old")
    assert _post(client, raw, secret="whsec_new").status_code == 200
    assert _post(client, raw, secret="whsec_old").status_code == 200
    assert _post(client, raw, secret=WEBHOOK_SECRET).status_code == 400
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_new")
    assert _post(client, raw, secret="whsec_old").status_code == 400


# ── applying events ──────────────────────────────────────────────────


def test_fixture_without_our_user_is_ignored(client, billing_on):
    """A subscription without our signed metadata (another product,
    a Payment Link, the dashboard) is not ours."""
    billing_on.sub(SUB)
    r = _post(client, (FIXTURES / "customer.subscription.created.json")
              .read_bytes())
    assert r.status_code == 200
    assert r.json()["ignored"] == "no user_id"
    assert accounts.get_subscription(SUB) is None


def test_created_stores_the_api_truth(client, billing_on):
    api = billing_on
    api.sub(SUB, status="active", user="user_a")
    r = _post(client, event_payload("customer.subscription.created.json"))
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "applied": True, "subscription": SUB,
                        "status": "active"}
    sub = accounts.get_subscription(SUB)
    # The API said active; the (older) payload said incomplete.
    assert sub["status"] == "active"
    assert sub["user_id"] == "user_a" and sub["plan"] == "pro"
    assert sub["variant_id"] == PRICES["pro"]
    assert sub["customer_id"] == "cus_1"
    assert sub["test_mode"] == 0
    assert sub["renews_at"] == 4070908800 and sub["ends_at"] is None
    assert sub["created_at"] == CREATED
    assert sub["portal_url"] is None and sub["update_payment_url"] is None
    raw = sub["raw_json"]
    assert (json.loads(raw) if isinstance(raw, str) else raw)["id"] == SUB
    assert ("GET", f"/v1/subscriptions/{SUB}") in [
        (c.method, c.path) for c in api.calls]
    assert accounts.get_user("user_a") is not None


def test_stale_payload_never_wins(client, billing_on):
    """Stripe doesn't deliver in order: a late `created` (payload
    incomplete) after the deletion still stores what the API says."""
    api = billing_on
    api.sub(SUB, status="canceled", user="user_a", ended_at=PERIOD_END)
    assert _post(client, event_payload("customer.subscription.deleted.json")
                 ).json()["status"] == "expired"
    r = _post(client, event_payload("customer.subscription.created.json"))
    assert r.status_code == 200 and r.json()["applied"] is True
    sub = accounts.get_subscription(SUB)
    assert sub["status"] == "expired" and sub["ends_at"] == PERIOD_END


def test_an_older_read_never_overwrites_a_newer_one(billing_on):
    """Two deliveries racing: the one that read the subscription first
    but writes last is skipped (ls_updated_at = when it was read)."""
    api = billing_on
    api.sub(SUB, status="active", user="user_a")
    newer = billing._sub_row(api.subs[SUB], "user_a", fetched_at=2000.0)
    older = billing._sub_row({**api.subs[SUB], "status": "past_due"},
                             "user_a", fetched_at=1000.0)
    assert accounts.upsert_subscription(newer) is True
    assert accounts.upsert_subscription(older) is False
    assert accounts.get_subscription(SUB)["status"] == "active"


def test_late_older_event_stores_the_newer_api_state(client, billing_on):
    """The API state changes between two deliveries, and the second one
    is an OLDER event (event.created a day earlier). The rows are ordered
    by when the API was read, never by event.created (Stripe says not to
    rely on it): the late event still stores what the API says now."""
    api = billing_on
    api.sub(SUB, status="active", user="user_a")
    newer = _sub_event(api, evt_id="evt_newer")
    newer["created"] = int(time.time())
    r = _post(client, newer)
    assert r.json()["applied"] is True
    assert accounts.get_subscription(SUB)["status"] == "active"
    api.sub(SUB, status="canceled", user="user_a", ended_at=PERIOD_END)
    older = _sub_event(api, "customer.subscription.created",
                       evt_id="evt_older")
    older["created"] = int(time.time()) - 86400
    r = _post(client, older)
    assert r.status_code == 200 and r.json()["applied"] is True
    sub = accounts.get_subscription(SUB)
    assert sub["status"] == "expired" and sub["ends_at"] == PERIOD_END
    assert accounts.entitlement("user_a") is None
    # Stamped with the time of the read, not the event's.
    assert abs(sub["ls_updated_at"] - time.time()) < 60


class _Clock:
    """billing's time.time(): the real time, but strictly increasing
    (+1 ms at least per call), so the order of the stamps always shows
    which call came first."""

    monotonic = staticmethod(time.monotonic)

    def __init__(self):
        self.t = 0.0

    def time(self):
        self.t = max(time.time(), self.t + 0.001)
        return self.t


def _slow_first_read(monkeypatch, api, sid, during):
    """The first GET of subscription `sid` answers with the state at its
    start, after `during()` ran (another delivery / sync that saw the
    newer state) — two overlapping reads, the older one answering last."""
    state = {"first": True}

    def send(req, timeout):
        path = urllib.parse.urlsplit(req.full_url).path
        if (state["first"] and req.get_method() == "GET"
                and path in (f"/v1/subscriptions/{sid}", "/v1/subscriptions")):
            state["first"] = False
            old = api(req, timeout)  # the answer as of the start
            during()
            return old
        return api(req, timeout)
    monkeypatch.setattr(billing, "_send", send)


@pytest.mark.parametrize("path", ["webhook", "reconcile", "refresh"])
def test_a_slow_stale_read_never_overwrites_a_newer_one(
        client, billing_on, monkeypatch, path):
    """Read A starts before the cancellation and answers after read B,
    which saw it and was stored: A is stamped with when it STARTED, so
    B (started later) wins — on every sync path."""
    api = billing_on
    clock = _Clock()
    monkeypatch.setattr(billing, "time", clock)
    api.sub(SUB, status="active", user="user_a")
    assert _post(client, _sub_event(api, evt_id="evt_0")).json()["applied"]
    with accounts._lock:
        accounts._db().execute("UPDATE subscriptions SET updated_at = ?",
                               (accounts.ts(time.time() - 7200),))

    def newer_delivery():
        api.sub(SUB, status="canceled", user="user_a", ended_at=PERIOD_END)
        assert _post(client, _sub_event(api, evt_id="evt_b")
                     ).json()["applied"] is True
        assert accounts.get_subscription(SUB)["status"] == "expired"

    _slow_first_read(monkeypatch, api, SUB, newer_delivery)
    if path == "webhook":
        r = _post(client, _event("customer.subscription.updated",
                                 {"id": SUB}, "evt_a"))
        assert r.status_code == 200
    elif path == "reconcile":
        billing.reconcile()
    else:
        billing.refresh_user("user_a", now=time.time() + 4000)
    sub = accounts.get_subscription(SUB)
    assert sub["status"] == "expired" and sub["ends_at"] == PERIOD_END
    assert accounts.entitlement("user_a") is None


def test_refetch_failure_is_500_then_retry_applies(client, billing_on):
    """No fallback to the payload: Stripe retries until the API answers."""
    api = billing_on
    api.sub(SUB, status="active", user="user_a")
    payload = event_payload("customer.subscription.created.json")
    api.down = True
    assert _post(client, payload).status_code == 500
    assert accounts.get_subscription(SUB) is None
    api.down, api.offline = False, True
    assert _post(client, payload).status_code == 500
    assert not accounts.event_seen(payload["id"])
    api.offline = False
    r = _post(client, payload)
    assert r.status_code == 200 and r.json()["applied"] is True
    assert accounts.get_subscription(SUB)["status"] == "active"


def test_duplicate_event_ids_are_applied_once(client, billing_on):
    api = billing_on
    api.sub(SUB, user="user_a")
    payload = event_payload("customer.subscription.created.json")
    assert _post(client, payload).json()["applied"] is True
    calls = len(api.calls)
    r = _post(client, payload)
    assert r.status_code == 200 and r.json()["duplicate"] is True
    assert len(api.calls) == calls  # no second refetch
    # The same change in another event (Stripe may make two) is applied
    # again — harmless, it stores the API's answer.
    payload["id"] = "evt_other"
    assert _post(client, payload).json()["applied"] is True


def test_existing_owner_without_metadata(client, billing_on):
    """Once bound, later events find the owner by the row — even when
    the metadata is gone (a customer data-deletion request strips it)
    or names someone else."""
    api = billing_on
    api.sub(SUB, user="user_a")
    _post(client, event_payload("customer.subscription.created.json"))
    api.sub(SUB, status="active", cancel_at_period_end=True,
            cancel_at=PERIOD_END)  # no metadata
    r = _post(client, event_payload("customer.subscription.updated.json"))
    assert r.status_code == 200 and r.json()["applied"] is True
    sub = accounts.get_subscription(SUB)
    assert sub["user_id"] == "user_a" and sub["status"] == "cancelled"
    assert sub["ends_at"] == PERIOD_END
    api.sub(SUB, user="user_b")  # signed for someone else
    _post(client, _sub_event(api))
    assert accounts.get_subscription(SUB)["user_id"] == "user_a"


def test_unsigned_metadata_user_id_is_not_trusted(client, billing_on):
    """Anyone can put a user id into a Payment Link's or the dashboard's
    metadata; only our checkouts carry a valid signature."""
    api = billing_on
    api.sub(SUB, user="user_victim", signed=False)
    assert _post(client, _sub_event(api)).json()["ignored"] == "no user_id"
    api.subs[SUB]["metadata"]["sig"] = billing.checkout_signature("user_x")
    assert _post(client, _sub_event(api)).json()["ignored"] == "no user_id"
    assert accounts.get_subscription(SUB) is None
    api.sub(SUB, user="user_a")
    assert _post(client, _sub_event(api)).json()["applied"] is True
    assert accounts.get_subscription(SUB)["user_id"] == "user_a"


def test_checkout_session_completed_binds_by_signed_metadata(client,
                                                             billing_on):
    api = billing_on
    api.sub(SUB, status="active")  # no metadata on the subscription
    # Unsigned, or the reference names another user: not bound.
    p = event_payload("checkout.session.completed.json", "user_a",
                      signed=False)
    assert _post(client, p).json()["ignored"] == "no user_id"
    p = event_payload("checkout.session.completed.json", "user_a")
    p["data"]["object"]["client_reference_id"] = "user_b"
    assert _post(client, p).json()["ignored"] == "no user_id"
    assert accounts.get_subscription(SUB) is None
    r = _post(client, event_payload("checkout.session.completed.json",
                                    "user_a"))
    assert r.status_code == 200 and r.json()["applied"] is True
    assert accounts.get_subscription(SUB)["user_id"] == "user_a"
    assert accounts.entitlement("user_a").plan == "pro"
    # A session without a subscription (e.g. payment still pending).
    p = event_payload("checkout.session.completed.json", "user_a")
    p["id"], p["data"]["object"]["subscription"] = "evt_nosub", None
    assert _post(client, p).json()["ignored"] == "no subscription id"


def test_unknown_price_is_ignored(client, billing_on):
    billing_on.sub(SUB, price="price_other_product", user="user_a")
    r = _post(client, event_payload("customer.subscription.created.json"))
    assert r.json()["ignored"] == "unknown price"
    assert accounts.get_subscription(SUB) is None


def test_other_mode_events_are_ignored(client, billing_on, monkeypatch):
    """A live deployment ignores sandbox events and the other way round."""
    api = billing_on
    api.sub(SUB, user="user_a", livemode=False)
    p = event_payload("customer.subscription.created.json")
    p["livemode"] = False
    assert _post(client, p).json()["ignored"] == "other mode"
    assert not any(c.path.startswith("/v1/subscriptions/") for c in api.calls)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    p["id"] = "evt_live"
    p["livemode"] = True
    assert _post(client, p).json()["ignored"] == "other mode"
    p["id"] = "evt_sandbox"
    p["livemode"] = False
    assert _post(client, p).json()["applied"] is True
    sub = accounts.get_subscription(SUB)
    assert sub["test_mode"] == 1
    assert accounts.entitlement("user_a").plan == "pro"


def test_processing_error_is_500_and_retry_works(client, billing_on,
                                                 monkeypatch):
    billing_on.sub(SUB, user="user_a")
    payload = event_payload("customer.subscription.created.json")
    real = accounts.upsert_subscription_tx
    boom = {"n": 1}

    def flaky(conn, sub):
        if boom["n"]:
            boom["n"] -= 1
            raise RuntimeError("disk hiccup")
        return real(conn, sub)
    monkeypatch.setattr(accounts, "upsert_subscription_tx", flaky)
    assert _post(client, payload).status_code == 500
    assert accounts.get_subscription(SUB) is None
    # The idempotency key was rolled back with the failed write.
    r = _post(client, payload)
    assert r.status_code == 200 and r.json()["applied"] is True
    assert accounts.get_subscription(SUB)["status"] == "active"


def test_unhandled_events_are_acknowledged(client, billing_on):
    r = _post(client, {"id": "evt_1", "type": "charge.succeeded",
                       "data": {"object": {}}})
    assert r.status_code == 200 and r.json()["ignored"] == "event charge.succeeded"
    r = _post(client, {"id": "evt_2", "type": "invoice.paid", "livemode": True,
                       "data": {"object": {"id": "in_1", "parent": None}}})
    assert r.json()["ignored"] == "no subscription id"  # a one-off invoice
    assert _post(client, b"[1, 2]").status_code == 400
    assert _post(client, b"not json").status_code == 400


# ── statuses ─────────────────────────────────────────────────────────


def test_deleted_expires(client, billing_on):
    api = billing_on
    api.sub(SUB, user="user_a")
    _post(client, event_payload("customer.subscription.created.json"))
    assert accounts.entitlement("user_a").plan == "pro"
    api.sub(SUB, status="canceled", user="user_a", ended_at=PERIOD_END,
            canceled_at=PERIOD_END - 100)
    _post(client, event_payload("customer.subscription.deleted.json"))
    sub = accounts.get_subscription(SUB)
    assert sub["status"] == "expired" and sub["ends_at"] == PERIOD_END
    assert accounts.entitlement("user_a") is None


def test_payment_failed_moves_to_past_due(client, billing_on):
    api = billing_on
    api.sub(SUB, status="past_due", user="user_a")
    r = _post(client, event_payload("invoice.payment_failed.json"))
    assert r.status_code == 200 and r.json()["status"] == "past_due"
    sub = accounts.get_subscription(SUB)
    assert sub["period_start"] is None  # an unpaid renewal starts nothing
    assert accounts.entitlement("user_a").plan == "pro"  # grace, like LS


def test_invoice_and_checkout_events_refetch_a_stored_subscription(
        client, billing_on):
    """Not only subscription events and first contact: an invoice or
    checkout event for a subscription we already store re-reads it too
    (its customer.subscription.updated may be lost)."""
    api = billing_on
    api.sub(SUB, status="active", user="user_a")
    _post(client, event_payload("customer.subscription.created.json"))
    assert accounts.get_subscription(SUB)["status"] == "active"
    get = ("GET", f"/v1/subscriptions/{SUB}")

    api.sub(SUB, status="past_due", user="user_a")
    n = len(api.calls)
    r = _post(client, event_payload("invoice.payment_failed.json"))
    assert r.json()["status"] == "past_due"
    assert accounts.get_subscription(SUB)["status"] == "past_due"
    assert get in [(c.method, c.path) for c in api.calls[n:]]

    api.sub(SUB, status="unpaid", user="user_a")
    _post(client, _sub_event(api, evt_id="evt_unpaid"))
    assert accounts.get_subscription(SUB)["status"] == "unpaid"
    assert accounts.entitlement("user_a") is None
    api.sub(SUB, status="active", user="user_a")
    n = len(api.calls)
    r = _post(client, event_payload("invoice.paid.json"))
    assert r.json()["applied"] is True
    assert accounts.get_subscription(SUB)["status"] == "active"
    assert accounts.entitlement("user_a").plan == "pro"
    assert get in [(c.method, c.path) for c in api.calls[n:]]

    api.sub(SUB, status="paused", user="user_a")
    n = len(api.calls)
    p = event_payload("checkout.session.completed.json", "user_a")
    p["id"] = "evt_checkout_again"
    r = _post(client, p)
    assert r.json()["applied"] is True and r.json()["status"] == "paused"
    assert accounts.get_subscription(SUB)["status"] == "paused"
    assert get in [(c.method, c.path) for c in api.calls[n:]]


# ── refunds and disputes ─────────────────────────────────────────────

PI = "pi_QcleoFixture0001"   # the charge fixtures' PaymentIntent


def _subscribed(client, api, user="user_a"):
    """user_a on Pro, its first invoice paid by the fixtures' charge."""
    api.sub(SUB, status="active", user=user)
    api.invoice(SUB, "subscription_create", period_start=CREATED,
                payment_intent=PI)
    assert _post(client, event_payload("customer.subscription.created.json")
                 ).json()["applied"] is True
    assert accounts.entitlement(user).plan == "pro"


@pytest.mark.parametrize("name,revoked", [
    ("charge.refunded.json", "refunded"),
    ("charge.dispute.closed.json", "dispute_lost")])
def test_full_refund_or_lost_dispute_ends_access(client, billing_on, name,
                                                 revoked):
    """The money went back (a "cooling off period" refund through Link
    support, or a chargeback Stripe accepted / lost): the subscription is
    cancelled in Stripe at once and the stored row stops granting —
    once, however often the event comes."""
    api = billing_on
    _subscribed(client, api)
    payload = event_payload(name)
    r = _post(client, payload)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "applied": True, "subscription": SUB,
                        "status": "expired", "revoked": revoked}
    assert ("DELETE", f"/v1/subscriptions/{SUB}") in [
        (c.method, c.path) for c in api.calls]
    lookup = api.last("/v1/invoice_payments")
    assert lookup.params == {"payment[type]": "payment_intent",
                             "payment[payment_intent]": PI, "limit": "10"}
    sub = accounts.get_subscription(SUB)
    assert sub["status"] == "expired" and sub["ends_at"] is not None
    assert api.subs[SUB]["status"] == "canceled"
    assert accounts.entitlement("user_a") is None
    # Idempotent: the same event again changes and calls nothing.
    n = len(api.calls)
    r = _post(client, payload)
    assert r.json()["duplicate"] is True
    assert len(api.calls) == n
    # Another event about the same money (Stripe sends refund updates):
    # the subscription is already canceled — stored, no second cancel.
    payload["id"] = "evt_again"
    r = _post(client, payload)
    assert r.json()["applied"] is True and r.json()["status"] == "expired"
    assert [c.method for c in api.calls].count("DELETE") == 1


@pytest.mark.parametrize("name,why", [
    ("charge.refunded.partial.json", "partial refund"),
    ("charge.dispute.closed.won.json", "dispute won")])
def test_partial_refund_or_won_dispute_keeps_access(client, billing_on,
                                                    name, why):
    api = billing_on
    _subscribed(client, api)
    n = len(api.calls)
    r = _post(client, event_payload(name))
    assert r.status_code == 200 and r.json()["ignored"] == why
    assert len(api.calls) == n  # no lookup, no cancel
    assert accounts.get_subscription(SUB)["status"] == "active"
    assert accounts.entitlement("user_a").plan == "pro"


def test_refund_by_amount_and_opened_dispute(client, billing_on):
    """`amount_refunded` >= `amount` counts as full even without the
    `refunded` flag; an opened dispute is only logged."""
    api = billing_on
    _subscribed(client, api)
    opened = event_payload("charge.dispute.closed.json")
    opened["id"], opened["type"] = "evt_dp_open", "charge.dispute.created"
    opened["data"]["object"]["status"] = "needs_response"
    assert _post(client, opened).json()["ignored"] == \
        "dispute opened (logged)"
    assert accounts.entitlement("user_a").plan == "pro"
    p = event_payload("charge.refunded.json")
    p["data"]["object"]["refunded"] = False
    assert _post(client, p).json()["revoked"] == "refunded"
    assert accounts.entitlement("user_a") is None


def test_refund_of_other_payments_keeps_the_subscription(client,
                                                         billing_on):
    """A refunded proration payment (plan switch), a payment that isn't
    an invoice's, or a subscription that isn't ours: nothing is
    cancelled."""
    api = billing_on
    _subscribed(client, api)
    api.invoice(SUB, "subscription_update", period_start=PERIOD_END,
                payment_intent="pi_proration")
    p = event_payload("charge.refunded.json")
    p["id"], p["data"]["object"]["payment_intent"] = "evt_r1", "pi_proration"
    assert _post(client, p).json()["ignored"] == "no subscription payment"
    p["id"], p["data"]["object"]["payment_intent"] = "evt_r2", "pi_oneoff"
    assert _post(client, p).json()["ignored"] == "no subscription payment"
    p["id"], p["data"]["object"]["payment_intent"] = "evt_r3", None
    assert _post(client, p).json()["ignored"] == "no subscription payment"
    # Another product of the account (no signed user id, not stored).
    api.sub("sub_other", status="active", price="price_other")
    api.invoice("sub_other", "subscription_create", period_start=CREATED,
                payment_intent="pi_other")
    p["id"], p["data"]["object"]["payment_intent"] = "evt_r4", "pi_other"
    assert _post(client, p).json()["ignored"] == "no user_id"
    assert "DELETE" not in [c.method for c in api.calls]
    assert api.subs["sub_other"]["status"] == "active"
    assert accounts.entitlement("user_a").plan == "pro"


def test_failed_cancel_is_500_and_the_retry_revokes(client, billing_on,
                                                    monkeypatch):
    """Stripe down during the cancel: 500, nothing recorded; Stripe's
    retry cancels and stores it."""
    api = billing_on
    _subscribed(client, api)
    real = api.__call__

    def no_delete(req, timeout):
        if req.get_method() == "DELETE":
            raise api._error(req, 503, "api_error", "down")
        return real(req, timeout)
    monkeypatch.setattr(billing, "_send", no_delete)
    payload = event_payload("charge.refunded.json")
    assert _post(client, payload).status_code == 500
    assert not accounts.event_seen(payload["id"])
    assert accounts.entitlement("user_a").plan == "pro"
    monkeypatch.setattr(billing, "_send", api)
    r = _post(client, payload)
    assert r.status_code == 200 and r.json()["revoked"] == "refunded"
    assert accounts.entitlement("user_a") is None


# ── periods ──────────────────────────────────────────────────────────


def test_invoice_paid_sets_period_from_the_subscription_line(client,
                                                             billing_on):
    api = billing_on
    api.sub(SUB, user="user_a")
    p = event_payload("invoice.paid.json")
    # The invoice was created 2 s after the period it pays for began; its
    # own period_start/_end are the previous period (Stripe's quirk).
    assert p["data"]["object"]["created"] == CREATED + 2
    r = _post(client, p)
    assert r.status_code == 200 and r.json()["applied"] is True
    assert accounts.get_subscription(SUB)["period_start"] == CREATED


def test_period_only_from_create_and_cycle_invoices_forward_only(
        client, billing_on):
    api = billing_on
    api.sub(SUB, user="user_a")
    _post(client, event_payload("invoice.paid.json"))
    # Renewal: the period moves on; a proration line on the same invoice
    # doesn't count. Its period starts AFTER the subscription line's, so
    # the latest-start rule alone would pick it: only the proration skip
    # (on parent.subscription_item_details.proration) keeps PERIOD_END.
    cycle = api.invoice(SUB, "subscription_cycle", period_start=PERIOD_END,
                        proration_start=PERIOD_END + 3600,
                        proration_end=PERIOD_END + 7200)
    _post(client, _event("invoice.paid", cycle))
    assert accounts.get_subscription(SUB)["period_start"] == PERIOD_END
    # A late, older invoice never moves the period back.
    old = api.invoice(SUB, "subscription_create", period_start=CREATED)
    _post(client, _event("invoice.paid", old))
    assert accounts.get_subscription(SUB)["period_start"] == PERIOD_END
    # Proration invoices (plan switch) don't start a period …
    upd = api.invoice(SUB, "subscription_update",
                      period_start=PERIOD_END + 86400)
    assert _post(client, _event("invoice.paid", upd)).json()["applied"]
    assert accounts.get_subscription(SUB)["period_start"] == PERIOD_END
    # … and neither do the subscription's current_period_start nor a
    # failed renewal.
    nxt = api.invoice(SUB, "subscription_cycle", status="open",
                      period_start=PERIOD_END + 30 * 86400)
    _post(client, _event("invoice.payment_failed", nxt))
    assert accounts.get_subscription(SUB)["period_start"] == PERIOD_END
    # Without a line period: the invoice's created time.
    bare = api.invoice(SUB, "subscription_cycle",
                       created=PERIOD_END + 31 * 86400)
    _post(client, _event("invoice.paid", bare))
    assert accounts.get_subscription(SUB)["period_start"] == \
        PERIOD_END + 31 * 86400


def test_invoice_before_the_subscription_event(client, billing_on):
    """invoice.paid can come first: the refetched subscription carries
    the signed metadata, so the row is made from it. With Stripe down:
    500, and Stripe's retry applies it."""
    api = billing_on
    api.sub(SUB, user="user_a")
    api.down = True
    p = event_payload("invoice.paid.json")
    assert _post(client, p).status_code == 500
    api.down = False
    r = _post(client, p)
    assert r.status_code == 200
    sub = accounts.get_subscription(SUB)
    assert sub["status"] == "active" and sub["period_start"] == CREATED


def test_refresh_period_uses_the_newest_period_invoice(billing_on):
    api = billing_on
    add_sub(SUB)
    api.invoice(SUB, "subscription_create", period_start=CREATED)
    # The proration line starts later than the subscription line: only
    # the proration skip keeps it out.
    api.invoice(SUB, "subscription_cycle", period_start=PERIOD_END,
                proration_start=PERIOD_END + 3600,
                proration_end=PERIOD_END + 7200)
    api.invoice(SUB, "subscription_update", period_start=PERIOD_END + 999)
    billing.refresh_period(SUB)
    assert accounts.get_subscription(SUB)["period_start"] == PERIOD_END
    call = api.last("/v1/invoices")
    assert call.params == {"subscription": SUB, "status": "paid",
                           "limit": "10"}


# ── unmapped / retired prices ────────────────────────────────────────


def test_known_subscription_on_unmapped_price_stops_granting(
        client, billing_on):
    """Portal switch to a price we don't map (or a re-pointed
    STRIPE_PRICE_*): cancel/expire must still apply."""
    api = billing_on
    api.sub(SUB, user="user_a")
    _post(client, event_payload("customer.subscription.created.json"))
    assert accounts.entitlement("user_a").plan == "pro"
    api.sub(SUB, status="canceled", price="price_999", user="user_a",
            ended_at=PERIOD_END)
    r = _post(client, event_payload("customer.subscription.deleted.json"))
    assert r.status_code == 200 and r.json()["applied"] is True
    sub = accounts.get_subscription(SUB)
    assert sub["status"] == "expired" and sub["plan"] is None
    assert sub["variant_id"] == "price_999"
    assert accounts.entitlement("user_a") is None


@pytest.mark.parametrize("path", ["reconcile", "refresh"])
def test_unmapped_price_applies_on_every_sync_path(billing_on, path):
    add_sub("s1", plan="pro")
    with accounts._lock:
        accounts._db().execute("UPDATE subscriptions SET updated_at = ?",
                               (accounts.ts(time.time() - 7200),))
    billing_on.sub("s1", status="active", price="price_999",
                   cancel_at_period_end=True, cancel_at=4070908800)
    if path == "reconcile":
        assert billing.reconcile() == 1
    else:
        billing.refresh_user("user_a")
    sub = accounts.get_subscription("s1")
    assert sub["status"] == "cancelled" and sub["plan"] is None
    assert accounts.entitlement("user_a") is None


def test_retired_prices_keep_their_plan(client, shop, billing_on,
                                        monkeypatch, click):
    """After a price change: the new price first (sold), the old one
    still mapped for its subscribers."""
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro_2, price_pro_1")
    billing_on.sub(SUB, price="price_pro_1", user="user_a")
    _post(client, event_payload("customer.subscription.created.json"))
    assert accounts.entitlement("user_a").plan == "pro"
    assert billing.prices()["pro"] == "price_pro_2"
    billing_on.prices["price_pro_2"] = {**billing_on.prices["price_pro_1"],
                                        "unit_amount": 3499}
    r = click("user_b")
    assert r.status_code == 200
    assert r.json()["order"]["amount"] == 3499
    call = billing_on.last("/v1/checkout/sessions")
    assert call.params["line_items[0][price]"] == "price_pro_2"


# ── reconcile ────────────────────────────────────────────────────────


def test_reconcile(billing_on):
    api = billing_on
    api.page_size = 2  # three pages
    # Known subscription whose deletion webhook was lost.
    add_sub("s1", user_id="user_a")
    api.sub("s1", status="canceled", ended_at=CREATED + 99)
    # Unknown subscription of ours (its webhooks were lost): bound by the
    # signed metadata, period from its invoices.
    api.sub("s2", status="active", price=PRICES["starter"], user="user_c")
    api.invoice("s2", "subscription_cycle", period_start=PERIOD_END)
    # Ours by price, but unsigned / signed for someone else: skipped.
    api.sub("s3", status="active", user="user_victim", signed=False)
    api.sub("s4", status="active", user="user_x")
    api.subs["s4"]["metadata"]["user_id"] = "user_victim"
    # Another product of the account (signed, even): skipped.
    api.sub("s5", status="active", price="price_other", user="user_c")
    assert billing.reconcile() == 2
    assert accounts.get_subscription("s1")["status"] == "expired"
    s2 = accounts.get_subscription("s2")
    assert s2["user_id"] == "user_c" and s2["plan"] == "starter"
    assert s2["period_start"] == PERIOD_END
    assert accounts.get_user("user_c") is not None
    for sid in ("s3", "s4", "s5"):
        assert accounts.get_subscription(sid) is None
    lists = [c for c in api.calls if c.path == "/v1/subscriptions"]
    assert [c.params.get("starting_after") for c in lists] == [None, "s2", "s4"]
    assert all(c.params["status"] == "all" and c.params["limit"] == "100"
               for c in lists)


def test_reconcile_binds_lost_subscription_on_retired_price(billing_on,
                                                            monkeypatch):
    """After a price change, a subscriber on the old price whose webhooks
    were lost is still bound by reconcile."""
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro_2, price_pro_1")
    billing_on.sub("s9", status="active", price="price_pro_1", user="user_c")
    assert billing.reconcile() == 1
    s9 = accounts.get_subscription("s9")
    assert s9["user_id"] == "user_c" and s9["plan"] == "pro"


def test_reconcile_stops_at_the_page_cap(billing_on, monkeypatch):
    monkeypatch.setattr(billing, "_RECONCILE_PAGES", 2)
    billing_on.page_size = 1
    for i in range(5):
        billing_on.sub(f"s{i}", user="user_a")
    assert billing.reconcile() == 2
    assert billing_on.paths().count("/v1/subscriptions") == 2


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.glob("*.json")))
def test_all_fixtures_process(client, billing_on, name):
    billing_on.sub(SUB, user="user_a")
    billing_on.invoice(SUB, "subscription_create", period_start=CREATED,
                       payment_intent=PI)
    p = event_payload(name, "user_a") if name.startswith("checkout") \
        else event_payload(name)
    r = _post(client, p)
    assert r.status_code == 200, r.text
    if name.endswith((".partial.json", ".won.json")):  # no change
        assert "ignored" in r.json()
        assert accounts.get_subscription(SUB) is None
        return
    assert r.json()["applied"] is True
    assert accounts.get_subscription(SUB)["user_id"] == "user_a"
