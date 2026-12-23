"""Minutes and exports the owner gives back (backend/admin_credits.py)."""
from __future__ import annotations

import pytest

import backend.main as M
from backend import accounts, contracts, exports
from backend.jobs import store
from backend.main import _export_fields, _ExportRules
from fakes import deliver

ADMIN = {"X-Admin-Token": "secret-owner-token"}


@pytest.fixture
def owner(client, shop, monkeypatch):
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", ADMIN["X-Admin-Token"])

    def post(path, **body):
        return client.post(f"/admin/credits/{path}", json=body, headers=ADMIN)
    return post


def summary():
    ent = accounts.entitlement("user_a")
    return accounts.minutes_summary("user_a", ent)


def test_minutes_now(owner, add_contract, clock):
    add_contract("user_a", "starter")
    accounts.charge("j1", "user_a", 85 * 60)
    with pytest.raises(accounts.QuotaExceeded):
        accounts.charge("j2", "user_a", 20 * 60)
    r = owner("minutes", user_id="user_a", minutes=30, period="now",
              reason="Ausfall am 3. Januar")
    assert r.status_code == 200, r.text
    [credit] = r.json()["credits"]
    assert (credit["minutes"], credit["period"], credit["reason"]) == (
        30, "now", "Ausfall am 3. Januar")
    assert (summary()["limit"], summary()["remaining"]) == (120, 35)
    accounts.charge("j2", "user_a", 35 * 60)
    with pytest.raises(accounts.QuotaExceeded):
        accounts.charge("j3", "user_a", 60)


def test_minutes_end_with_their_month(owner, client, shop, add_contract,
                                      clock):
    sub = add_contract("user_a", "starter")["subscription_id"]
    clock.forward(days=3)
    owner("minutes", user_id="user_a", minutes=30, period="now", reason="x")
    owner("minutes", user_id="user_a", minutes=7, period="next", reason="y")
    assert summary()["limit"] == 120
    clock.set(contracts.contract_get(sub)["period_end"] + 60)
    shop.stripe.renew(sub)
    deliver(client, shop.stripe, twice=True)
    assert summary()["limit"] == 97
    clock.set(contracts.contract_get(sub)["period_end"] + 60)
    shop.stripe.renew(sub)
    deliver(client, shop.stripe)
    assert summary()["limit"] == 90


def test_the_same_press_counts_once(owner, add_contract, limited):
    """The answer got lost and the owner pressed again: the same credit.
    Another form, or another number in it, is another one."""
    add_contract("user_a", "starter")
    v1 = job()
    body = {"user_id": "user_a", "minutes": 60, "period": "now",
            "reason": "Ausfall", "token": "a-form-that-is-open"}
    first = owner("minutes", **body).json()
    assert owner("minutes", **body).json() == first
    assert summary()["limit"] == 150
    owner("minutes", **{**body, "minutes": 1})
    owner("minutes", **{**body, "token": "another-form-opened"})
    assert summary()["limit"] == 211
    for token, left in (("a-form-that-is-open", 1),
                        ("a-form-that-is-open", 1),
                        ("another-form-opened", 2)):
        r = owner("export", job_id=v1, token=token)
        assert r.json() == {"exports_left": left}


@pytest.mark.parametrize("path", ["minutes", "export"])
def test_a_token_that_is_none(owner, path):
    r = owner(path, user_id="user_a", minutes=30, period="now", reason="x",
              job_id="j1", token="short")
    assert (r.status_code, r.json()["detail"]["field"]) == (400, "token")


@pytest.mark.parametrize("over,field", [
    ({"minutes": 0}, "minutes"), ({"minutes": -5}, "minutes"),
    ({"minutes": True}, "minutes"), ({"minutes": "30"}, "minutes"),
    ({"minutes": 1001}, "minutes"), ({"minutes": None}, "minutes"),
    ({"period": "later"}, "period"), ({"reason": ""}, "reason"),
    ({"reason": "x" * 201}, "reason"), ({"user_id": 5}, "user_id")])
def test_what_makes_no_sense(owner, add_contract, over, field):
    add_contract("user_a", "starter")
    body = {"user_id": "user_a", "minutes": 30, "period": "now",
            "reason": "x", **over}
    r = owner("minutes", **body)
    assert r.status_code == 400 and r.json()["detail"]["field"] == field
    assert contracts.credits_of("user_a") == []


def test_who_can_get_minutes(owner):
    body = {"minutes": 30, "period": "now", "reason": "x"}
    assert owner("minutes", user_id="nobody", **body).status_code == 404
    accounts.ensure_user("user_b")
    r = owner("minutes", user_id="user_b", **body)
    assert (r.status_code, r.json()["detail"]) == (409, "no_contract")


def test_an_infinite_number(client, owner):
    r = client.post("/admin/credits/minutes", headers=ADMIN, content=b"""
        {"user_id": "a", "minutes": Infinity, "period": "now",
         "reason": "x"}""")
    assert r.status_code == 400


def job(done=3, **fields):
    job_id = store.create("", {}, owner_id="user_a").id
    store.update(job_id, status="done", renders_ok=done, **fields)
    return job_id


@pytest.fixture
def limited(monkeypatch):
    monkeypatch.setattr(M.access, "exports_limited", lambda user: True)
    monkeypatch.setattr(M.access, "enforced", lambda user: True)
    return _ExportRules(None)


def test_one_export_back(owner, limited):
    v1 = job()
    refusal = limited.none_left(store.get(v1))
    assert (refusal.detail, refusal.extra) == ("export_limit", {"limit": 3})
    r = owner("export", job_id=v1)
    assert r.status_code == 200 and r.json() == {"exports_left": 1}
    now = store.get(v1)
    assert limited.none_left(now) is None
    fields = _export_fields(now, None)
    assert (fields["exports_left"], fields["exports_limit"]) == (1, 4)
    store.update(v1, renders_ok=4)
    assert limited.none_left(store.get(v1)).extra == {"limit": 4}
    assert owner("export", job_id=v1).json() == {"exports_left": 1}


def test_a_video_without_one_is_as_before(limited):
    now = store.get(job(done=1))
    assert now.exports_extra == 0
    assert _export_fields(now, None)["exports_limit"] == 3
    assert exports.exports_allowed(now, 3) == 3
    assert "exports_extra" not in now.to_dict(admin=True)


def test_which_videos(owner, monkeypatch):
    assert owner("export", job_id="gone").status_code == 404
    assert owner("export").status_code == 400
    v1 = job(exports_extra=20)
    assert owner("export", job_id=v1).status_code == 409
    store.update(v1, exports_extra=0)
    monkeypatch.setenv("CLEO_EXPORTS_PER_VIDEO", "0")
    assert owner("export", job_id=v1).json() == {"exports_left": None}


def test_nobody_else(client, shop, bearer, add_contract):
    add_contract("user_a", "starter")
    for path in ("minutes", "export"):
        r = client.post(f"/admin/credits/{path}", json={}, headers=bearer())
        assert r.status_code == 404
