"""The owner's switch (backend/sale_switch.py, orders.set_sale): before the
first start a live key sells to the testers only, and nobody else sees that
there are plans; paused, only ordering stops. What the dashboard is told is
still missing."""
from __future__ import annotations

import pytest

from backend import accounts, billing, orders, sale_switch, stripe_store
from backend.auth import User

LENA = "user_a"


@pytest.fixture
def before(shop, monkeypatch, owner_email, fake_clerk):
    """Everything is ready to sell with a live key; nobody has started."""
    accounts.meta_set("sale", "{}")
    sale_switch._reset_for_tests()
    monkeypatch.setenv("CLEO_OWNER_EMAILS", owner_email)
    fake_clerk.set("user_owner", owner_email)
    fake_clerk.set(LENA, "lena@example.com")
    fake_clerk.set("user_b", "user.b@example.com")
    return shop


@pytest.fixture
def overview(client, bearer):
    return lambda: client.get(
        "/admin/overview", headers=bearer("user_owner")).json().get("sale")


@pytest.fixture
def switch(client, bearer):
    def _switch(on, status=200, user="user_owner"):
        r = client.post("/admin/sale", headers=bearer(user),
                        json={"open": on})
        assert r.status_code == status, r.text
        return r.json()
    return _switch


def seen(client, bearer, user):
    """What somebody is told of plans: the public answer, GET /me, the
    order page and the terms."""
    h = bearer(user) if user else {}
    return (client.get("/billing/config").json()["testers_only"],
            client.get("/me", headers=h).json()["billing"]["enabled"]
            if user else None,
            client.get("/billing/order?plan=pro", headers=h).status_code,
            client.get("/billing/terms", headers=h).status_code)


def test_before_the_start_only_the_owner_sees_plans(before, client, bearer,
                                                    click):
    assert seen(client, bearer, "user_owner") == (True, True, 200, 200)
    assert seen(client, bearer, LENA) == (True, False, 403, 404)
    assert seen(client, bearer, None) == (True, None, 401, 404)
    assert click(LENA).json()["code"] == "test_mode_testers_only"
    # The owner can try all of it, with real money.
    assert click("user_owner", email=None).status_code == 200


def test_started_it_is_for_everybody(before, client, bearer, click, switch,
                                     overview):
    assert overview() == {"mode": "live", "state": "ready", "started": False,
                          "missing": [], "hints": [], "since": None}
    got = switch(True)
    assert (got["state"], got["missing"]) == ("open", [])
    assert overview() == got and got["since"]
    assert seen(client, bearer, LENA) == (False, True, 200, 200)
    assert seen(client, bearer, None) == (False, None, 401, 200)
    assert click(LENA).status_code == 200


def test_paused_only_ordering_stops(before, client, bearer, click, switch):
    switch(True)
    assert click(LENA).status_code == 200
    assert switch(False)["state"] == "paused"
    sale = client.get("/billing/config").json()
    assert sale["sale"] == {"open": False, "reason": "paused"}
    assert sale["testers_only"] is False
    r = click("user_b", email="user.b@example.com")
    assert (r.status_code, r.json()["params"]) == (503, {"reason": "paused"})
    # Who has ordered can still pay, read the terms, cancel and withdraw.
    assert client.post("/billing/orders/pay", headers=bearer(LENA)
                       ).status_code == 200
    assert client.get("/billing/terms").status_code == 200
    assert client.post("/contract/withdraw", headers=bearer(LENA), json={
        "name": "Lena Beispiel", "email": "lena@example.com", "lang": "de",
        "token": "t" * 20}).status_code == 200
    assert switch(True)["state"] == "open"
    assert click("user_b", email="user.b@example.com").status_code == 200


def test_paused_before_the_start_is_not_a_start(before, switch, overview):
    assert switch(False)["state"] == "ready"
    assert not sale_switch.started()
    assert overview()["state"] == "ready"


@pytest.mark.parametrize("env,missing", [
    ({"CLEO_OPERATOR_PHONE": None}, ["operator"]),
    ({"RESEND_API_KEY": None}, ["mail"]),
    ({"CLEO_OPERATOR_PHONE": None, "RESEND_API_KEY": None},
     ["operator", "mail"]),
    ({"CLEO_MAX_MINUTES_LIGHT": "40"}, ["rules"]),
    ({"STRIPE_SECRET_KEY": "pk_live_x"}, ["stripe_settings"]),
])
def test_what_is_missing_first(before, overview, switch, monkeypatch, env,
                               missing):
    for name, value in env.items():
        if value is None:
            monkeypatch.delenv(name)
        else:
            monkeypatch.setenv(name, value)
    got = overview()
    assert (got["state"], got["missing"]) == ("missing", missing)
    if billing.enabled():
        assert switch(True, 409)["params"] == {"missing": missing}
    assert not sale_switch.started()


def test_it_stands_still_afterwards(before, overview, switch, monkeypatch):
    switch(True)
    monkeypatch.delenv("RESEND_API_KEY")
    got = overview()
    assert (got["state"], got["started"], got["missing"]) == (
        "missing", True, ["mail"])


def test_a_price_that_is_wrong(before, overview):
    before.stripe.prices["price_pro_1"]["tax_behavior"] = "exclusive"
    billing._price_cache.clear()
    assert (overview()["state"], overview()["missing"]) == (
        "missing", ["price_tax"])


def test_the_server_is_at_it_at_stripe(before, overview, monkeypatch):
    for name in ("STARTER", "PRO", "STUDIO"):
        monkeypatch.delenv(f"STRIPE_PRICE_{name}")
    monkeypatch.setenv("CLEO_API_URL", "https://api.example.com")
    assert overview()["missing"] == ["stripe_setting_up"]
    stripe_store.write(problem="managed", tried=0)
    assert overview()["missing"] == ["stripe_managed"]


def test_without_a_key_there_is_nothing_to_say(client, bearer, auth_on,
                                               fake_clerk, owner_email,
                                               monkeypatch, overview,
                                               switch):
    monkeypatch.setenv("CLEO_OWNER_EMAILS", owner_email)
    fake_clerk.set("user_owner", owner_email)
    assert overview() is None
    assert switch(True, 404)["code"] == "billing_disabled"


def test_a_sandbox_has_nothing_to_start(before, client, bearer, overview,
                                        switch, monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_1")
    billing._price_cache.clear()
    assert overview()["mode"] == "test" and overview()["state"] == "test"
    assert switch(True, 409)["code"] == "conflict"
    # Started or not, with a live key or before: testers only.
    sale_switch.put(True, 1.0, "user_owner")
    assert billing.testers_only()
    assert seen(client, bearer, LENA)[1:] == (False, 403, 404)
    assert seen(client, bearer, "user_owner")[1:] == (True, 200, 200)


def test_every_word_is_known():
    """What the pieces can say (their docstrings) and SALE_MISSING agree."""
    import inspect
    import re

    from backend import stripe_setup

    said = set(re.findall(r'yield "(\w+)"', inspect.getsource(
        orders._problems))) - {"paused", "stripe"}
    said |= {"stripe_" + w for w in re.findall(
        r'(?:return|step =|else) "(\w+)"', "".join(map(inspect.getsource, (
            stripe_setup._why, stripe_setup.install_due))))}
    said |= {"stripe_setting_up", "stripe_key", "stripe_settings"}
    said |= set(re.findall(r'return "(price_\w+)"', inspect.getsource(
        billing.price_problem)))
    assert said == set(orders.SALE_MISSING)


@pytest.mark.parametrize("user,status", [(LENA, 404), (None, 401)])
def test_nobody_else_may(before, client, bearer, user, status):
    r = client.post("/admin/sale", json={"open": True},
                    headers=bearer(user) if user else {})
    assert r.status_code == status
    assert not sale_switch.started()


@pytest.mark.parametrize("body", [{}, {"open": "yes"}, {"open": 1}])
def test_only_yes_or_no(before, client, bearer, body):
    r = client.post("/admin/sale", json=body, headers=bearer("user_owner"))
    assert (r.status_code, r.json()["params"]) == (400, {"field": "open"})


def test_the_settings_can_pause_it_too(before, switch, monkeypatch,
                                       overview):
    switch(True)
    monkeypatch.setenv("CLEO_SALE_PAUSED", "1")
    assert overview()["state"] == "paused"
    assert orders.sale_problem() == "paused"


def test_the_database_is_out_for_a_moment(before, switch, monkeypatch):
    """What was known holds: nobody's plans go away for a hiccup."""
    switch(True)
    monkeypatch.setattr(sale_switch._row, "_last",
                        (float("-inf"), *sale_switch._row._last[1:]))

    def gone(key):
        raise OSError("no connection")
    monkeypatch.setattr(accounts, "meta_get", gone)
    assert sale_switch.started()
    assert billing.enabled_for(User(LENA).id)
