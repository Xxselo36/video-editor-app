"""The Clerk lookup of a new account fails (a wrong CLERK_SECRET_KEY,
Clerk down): who it is isn't known, which is not a no. GET /me says so
(access.identity_unknown), and paid work answers "try again shortly"
instead of the closed beta's 403 no_access. Placeholder addresses only."""
from __future__ import annotations

import pytest

from backend import access, identity
from backend.auth import User
from test_capacity import _ops_inspect

BETA, NOBODY = "beta@example.com", "nobody@example.com"


@pytest.fixture
def closed(fake_clerk, auth_on, gate, beta_add, owner_email, monkeypatch):
    """The closed beta on, and Clerk not answering."""
    monkeypatch.setenv("CLEO_OWNER_EMAILS", owner_email)
    fake_clerk.set("user_b", BETA)
    fake_clerk.set("user_n", NOBODY)
    fake_clerk.set("user_o", owner_email)
    beta_add(BETA)
    gate("on")
    fake_clerk.down = True
    return fake_clerk


def _access(client, bearer, uid):
    return client.get("/me", headers=bearer(uid)).json()["access"]


def _presign(client, bearer, uid):
    return client.post("/uploads/presign", headers=bearer(uid),
                       json={"filename": "a.mp4", "size": 1234})


def test_unknown_is_not_a_no(client, closed, bearer, r2):
    for uid in ("user_b", "user_n", "user_o"):
        assert _access(client, bearer, uid)["identity_unknown"] is True
        r = _presign(client, bearer, uid)
        assert (r.status_code, r.json()["code"]) == (503, "server_busy")
        assert int(r.headers["Retry-After"]) >= identity.LOOKUP_BACKOFF_S
    # Clerk answers again, the back-off is over: known, a yes or a no.
    closed.down = False
    identity._reset_for_tests()
    assert _access(client, bearer, "user_b")["can_process"] is True
    assert _presign(client, bearer, "user_b").status_code == 200
    no = _access(client, bearer, "user_n")
    assert no["can_process"] is False and "identity_unknown" not in no
    r = _presign(client, bearer, "user_n")
    assert (r.status_code, r.json()["code"]) == (403, "no_access")
    assert client.get("/me", headers=bearer("user_o")).json()["admin"] is True


def test_the_diagnosis_tells_it_from_a_full_queue(client, closed, bearer, r2,
                                                  monkeypatch):
    """Both are 503 server_busy to the caller. Of seven such refusals "Ops
    inspect" once said "QUEUE: … (CLEO_MAX_QUEUE)" while nothing was in
    work: the sign-in service had not confirmed an address."""
    said = [_presign(client, bearer, uid).json()
            for uid in ("user_b", "user_n")]
    closed.down = False
    identity._reset_for_tests()
    monkeypatch.setenv("CLEO_MAX_QUEUE", "-100")        # full when empty
    r = _presign(client, bearer, "user_b")
    assert r.status_code == 503 and said == [r.json()] * 2
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "s3cret")
    body = client.get("/admin/capacity",
                      headers={"X-Admin-Token": "s3cret"}).json()
    recent = body["refusals"]["recent"]
    assert [(e["code"], e["cause"]) for e in recent] == [
        ("server_busy", "queue"), ("server_busy", "sign_in"),
        ("server_busy", "sign_in")]
    ops = _ops_inspect()
    found = "\n".join(ops.diagnose(body))
    assert "QUEUE: 1 refusal(s) server_busy (CLEO_MAX_QUEUE)" in found
    assert "SIGN-IN: 2 refusal(s) server_busy" in found
    assert "BUSY" not in found
    assert " | server_busy | sign_in | " in "\n".join(ops.report(body))
    # Recorded before the cause was: it says so instead of guessing.
    del recent[0]["cause"], recent[1:]
    found = "\n".join(ops.diagnose(body))
    assert "BUSY: 1 refusal(s) server_busy" in found
    assert "QUEUE" not in found and "SIGN-IN" not in found


def test_a_known_account_stays_known_while_clerk_is_down(
        client, closed, bearer, r2, monkeypatch):
    closed.down = False
    assert _access(client, bearer, "user_n")["can_process"] is False
    closed.down = True
    monkeypatch.setenv("CLEO_IDENTITY_TTL_S", "0")
    assert "identity_unknown" not in _access(client, bearer, "user_n")
    assert _presign(client, bearer, "user_n").status_code == 403


def test_only_where_the_identity_is_wanted(client, closed, bearer, gate,
                                           monkeypatch):
    """The gate off: an owner listed still wants it (the dashboard's way
    in), without one nothing is asked and nothing is said."""
    gate("off")
    got = _access(client, bearer, "user_o")
    assert got["identity_unknown"] is True and got["can_process"] is True
    monkeypatch.delenv("CLEO_OWNER_EMAILS")
    assert "identity_unknown" not in _access(client, bearer, "user_o")


def test_with_billing_on_the_paywall_answers_as_before(closed, monkeypatch):
    monkeypatch.setattr(access.billing, "enabled_for", lambda user_id: True)
    with pytest.raises(access.HTTPException) as e:
        access.check(User(id="user_b"), "render")
    assert e.value.status_code == 402
