"""One key is enough (backend/stripe_setup.py install): the server makes the
prices, the webhook and the portal at Stripe itself, tries whether a payment
page works, and says in one word what only a person can switch on. What may
never go wrong first: two webhooks or prices, a secret in the database, a
sale that can't be paid, another machine taking the webhook away."""
from __future__ import annotations

import json

import pytest

from backend import (accounts, billing, contract_loop, orders, stripe_setup,
                     stripe_store)
from fakes import post_event

KEY = "sk_live_abc"
URL = "https://api.example.com/billing/webhook"


@pytest.fixture
def stripe(monkeypatch, auth_on, stripe_api, clock):
    """A deployment that has nothing but the key."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setenv("CLEO_API_URL", "https://api.example.com")
    return stripe_api


def fresh_process():
    stripe_store._reset_for_tests()
    stripe_setup._reset_for_tests()
    billing._price_cache.clear()


def minute(clock, seconds=60.0):
    clock.forward(seconds)
    return contract_loop.run_once()


def writes(stripe):
    return [c for c in stripe.calls if c.method != "GET"]


# ── from nothing ─────────────────────────────────────────────────────


def test_the_key_alone_switches_billing_on(stripe, clock, client, capsys):
    assert billing.status() == (False, "missing STRIPE_WEBHOOK_SECRET")
    minute(clock)
    assert billing.enabled()
    assert {p["name"]: p["tax_code"] for p in stripe.products.values()} == {
        "CleoCuts Starter": "txcd_10105001", "CleoCuts Pro": "txcd_10105001",
        "CleoCuts Studio": "txcd_10105001"}
    for plan, cents in (("starter", 1199), ("pro", 2999), ("studio", 6999)):
        assert billing.price_problem(plan) is None
        assert billing.price_cents(plan) == cents
        assert billing.plan_for_price(billing.prices()[plan]) == plan
    [hook] = stripe.webhooks.values()
    assert (hook["url"], hook["api_version"]) == (
        URL, billing.STRIPE_API_VERSION)
    assert set(hook["enabled_events"]) == billing.EVENTS
    assert len(billing.EVENTS) == 18
    # What Stripe sends is ours: signed with the secret only that answer had.
    r = post_event(client, "checkout.session.expired", {"id": "cs_1"},
                   secret=hook["secret"])
    assert r.status_code == 200 and r.json()["woke"]
    # Tried once whether a payment page works; it is closed again.
    [page] = stripe.sessions.values()
    assert (page["status"], page["customer_email"], page["metadata"]) == (
        "expired", None, {})
    said = capsys.readouterr().out
    assert "Stripe is set up: 3 plans" in said
    assert KEY not in said and hook["secret"] not in said


def test_the_secret_is_not_in_the_database(stripe, clock):
    minute(clock)
    [hook] = stripe.webhooks.values()
    rows = json.dumps([dict(r) for r in accounts._read(
        "SELECT key, value FROM meta")])
    assert hook["id"] in rows
    assert hook["secret"] not in rows and KEY not in rows
    assert stripe_store.webhook_secret() == hook["secret"]


def test_done_once(stripe, clock):
    minute(clock)
    n = len(writes(stripe))
    fresh_process()
    minute(clock)
    minute(clock, 7200)
    assert len(writes(stripe)) == n
    assert len(stripe.webhooks) == 1 and len(stripe.prices) == 3


def test_a_new_key_finds_the_prices_and_gets_a_webhook_of_its_own(
        stripe, clock, monkeypatch):
    minute(clock)
    before, [old] = dict(stripe.prices), list(stripe.webhooks)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "rk_live_rolled")
    assert not billing.enabled()
    minute(clock)
    assert billing.enabled()
    assert stripe.prices == before and len(stripe.products) == 3
    [new] = stripe.webhooks
    assert new != old
    assert stripe_store.webhook_secret() == stripe.webhooks[new]["secret"]


# ── what the environment names, and where not ────────────────────────


def test_what_is_set_by_hand_wins(stripe, clock, monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_mine")
    minute(clock)
    assert stripe.webhooks == {} and len(stripe.prices) == 3
    assert billing._webhook_secrets() == ["whsec_mine"]
    stripe.sell()
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro_1")
    assert not stripe_setup.wanted()
    assert billing.prices() == {"pro": "price_pro_1"}
    n = len(stripe.products)
    minute(clock)
    assert len(stripe.products) == n


@pytest.mark.parametrize("production", [False, True])
def test_only_the_real_server_does_it(stripe, clock, monkeypatch, production):
    """A machine at home with the same key would take the webhook away."""
    monkeypatch.delenv("CLEO_API_URL")
    if production:
        monkeypatch.setenv("CLEO_ENV", "production")
    minute(clock)
    assert bool(stripe.calls) is production
    if production:
        [hook] = stripe.webhooks.values()
        assert hook["url"] == "https://api.cleocuts.com/billing/webhook"


def test_somebody_elses_webhook_stays(stripe, clock):
    stripe.webhooks["we_theirs"] = {
        "id": "we_theirs", "url": URL, "status": "enabled",
        "enabled_events": ["*"], "metadata": {}, "api_version": None}
    minute(clock)
    assert set(stripe.webhooks) > {"we_theirs"}


# ── what goes wrong ──────────────────────────────────────────────────


@pytest.mark.parametrize("missing,why", [
    ({"managed": False}, "managed"), ({"terms_url": None}, "terms")])
def test_what_only_a_person_can_switch_on(stripe, clock, capsys, missing,
                                          why):
    works = {name: getattr(stripe, name) for name in missing}
    for name, value in missing.items():
        setattr(stripe, name, value)
    minute(clock)
    assert stripe_setup.problem() == why
    assert "stripe" in list(orders._problems())      # nothing is sold
    minute(clock)
    minute(clock)
    assert capsys.readouterr().out.count("Stripe isn't set up yet") == 1
    n = len(writes(stripe))
    for name, value in works.items():
        setattr(stripe, name, value)
    minute(clock, 300)                               # nobody waits an hour
    assert stripe_setup.problem() is None
    assert "stripe" not in list(orders._problems())
    # The rest was there already.
    assert [c.path.split("/")[2] for c in writes(stripe)[n:]
            if "portal" not in c.path] == ["checkout", "checkout"]


@pytest.mark.parametrize("status,why", [(401, "key"), (403, "rights")])
def test_a_key_that_may_not(stripe, clock, status, why):
    stripe.refuse("/v1/products", status)
    minute(clock)
    assert stripe_setup.problem() == why and not billing.enabled()
    n = len(stripe.calls)
    minute(clock)
    assert len(stripe.calls) == n                    # not every minute
    stripe._refuse.clear()
    minute(clock, 300)
    assert billing.enabled() and stripe_setup.problem() is None


def test_stripe_is_out(stripe, clock):
    stripe.down = True
    minute(clock)
    assert stripe_setup.problem() == "setting_up"
    stripe.down = False
    minute(clock)
    assert billing.enabled() and stripe_setup.problem() is None


@pytest.mark.parametrize("call", [
    "POST /v1/products", "POST /v1/prices", "POST /v1/webhook_endpoints",
    "POST /v1/checkout/sessions", "DELETE /v1/webhook_endpoints"])
def test_an_answer_gets_lost(stripe, clock, monkeypatch, call):
    """What was made is found again; a webhook whose secret is lost goes."""
    if call.startswith("DELETE"):
        minute(clock)
        monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_rolled")
    stripe.lose(call)
    minute(clock)
    minute(clock)
    assert billing.enabled() and stripe_setup.problem() is None
    assert len(stripe.products) == 3 and len(stripe.prices) == 3
    [hook] = stripe.webhooks.values()
    assert stripe_store.webhook_secret() == hook["secret"]


@pytest.mark.parametrize("call", [
    "POST /v1/products", "POST /v1/prices", "POST /v1/webhook_endpoints"])
def test_two_processes_at_once(stripe, clock, call):
    """A deploy: the old leader and the new one are both at it."""
    stripe.before(call, contract_loop.run_once)
    minute(clock)
    minute(clock, 300)
    assert billing.enabled() and stripe_setup.problem() is None
    assert len(stripe.products) == 3 and len(stripe.prices) == 3
    [hook] = stripe.webhooks.values()
    assert stripe_store.webhook_secret() == hook["secret"]


def test_a_no_isnt_repeated_for_a_day(stripe, clock):
    """Stripe gives the first answer to a key again, a 500 included."""
    stripe.fail("POST /v1/webhook_endpoints", 402)
    minute(clock)
    assert stripe_setup.problem() == "webhook"
    minute(clock, 300)
    assert stripe_setup.problem() is None and len(stripe.webhooks) == 1


def test_somebody_deletes_the_webhook(stripe, clock, monkeypatch):
    minute(clock)
    stripe.webhooks.clear()
    monkeypatch.setitem(accounts.PLAN_CENTS, "pro", 3499)   # a deploy
    minute(clock)
    [hook] = stripe.webhooks.values()
    assert stripe_store.webhook_secret() == hook["secret"]


def test_a_price_without_the_tax_in_it_is_not_taken(stripe, clock):
    minute(clock)
    wrong = billing.prices()["pro"]
    stripe.prices[wrong]["tax_behavior"] = "exclusive"
    accounts.meta_set(stripe_store._name(), "{}")
    fresh_process()
    minute(clock)
    assert billing.prices()["pro"] != wrong
    assert billing.price_problem("pro") is None


# ── a deploy that wants something else ───────────────────────────────


def test_another_price_in_the_code(stripe, clock, monkeypatch):
    """Who has a plan keeps the old price: it stays known."""
    minute(clock)
    old = billing.prices()["pro"]
    monkeypatch.setitem(accounts.PLAN_CENTS, "pro", 3499)
    assert billing.prices()["pro"] == old            # sold until it is done
    minute(clock)
    new = billing.prices()["pro"]
    assert new != old and billing.price_cents("pro") == 3499
    assert billing.plan_for_price(old) == billing.plan_for_price(new) == "pro"
    assert len(stripe.prices) == 4
    # Taken out of sale in the Dashboard it is still known.
    stripe.prices[old]["active"] = False
    accounts.meta_set(stripe_store._name(), "{}")
    fresh_process()
    minute(clock)
    assert billing.plan_for_price(old) == "pro"


def test_what_fails_later_stops_no_sale(stripe, clock, monkeypatch):
    minute(clock)
    old = billing.prices()["pro"]
    monkeypatch.setitem(accounts.PLAN_CENTS, "pro", 3499)
    stripe.refuse("POST /v1/prices", 403)
    minute(clock)
    assert stripe_setup.problem() is None
    assert "stripe" not in list(orders._problems())
    assert billing.prices()["pro"] == old
    stripe._refuse.clear()
    minute(clock, 300)
    assert billing.price_cents("pro") == 3499


def test_other_events_in_the_code(stripe, clock, monkeypatch):
    minute(clock)
    [hook] = stripe.webhooks.values()
    hook["status"] = "disabled"
    monkeypatch.setattr(billing, "EVENTS", billing.EVENTS | {"invoice.sent"})
    minute(clock)
    [after] = stripe.webhooks.values()
    assert after["id"] == hook["id"] and after["status"] == "enabled"
    assert "invoice.sent" in after["enabled_events"]


def test_another_api_version_needs_a_new_webhook(stripe, clock, monkeypatch):
    minute(clock)
    [old] = stripe.webhooks
    monkeypatch.setattr(billing, "STRIPE_API_VERSION", "2027-01-01.fuji")
    minute(clock)
    [new] = stripe.webhooks
    assert new != old


# ── the portal ───────────────────────────────────────────────────────


def test_the_portal_nobody_has_opened_is_made(stripe, clock):
    stripe.portal_saved = False
    minute(clock)
    [conf] = stripe.configurations.values()
    assert conf["features"]["subscription_update"]["enabled"] is False
    assert conf["features"]["customer_update"]["enabled"] is False
    accounts.ensure_user("user_a", "lena@example.com")
    assert billing.portal_url("user_a", {"customer_id": "cus_1"})
    assert stripe.last("/v1/billing_portal/sessions").params[
        "configuration"] == conf["id"]
    n = len(writes(stripe))
    minute(clock, 3600)
    assert len(writes(stripe)) == n and len(stripe.configurations) == 1
    # Deleted at Stripe: the next look makes another.
    stripe.configurations.clear()
    minute(clock, 3600)
    assert len(stripe.configurations) == 1
