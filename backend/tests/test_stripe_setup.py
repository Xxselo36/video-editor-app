"""The settings at Stripe the contracts rely on (backend/stripe_setup.py):
nobody changes the plan or the billing address in the portal, and nothing
is sold at a price that isn't the one on the page."""
from __future__ import annotations

import time

import pytest

from backend import (billing, contract_loop, contracts, declarations,
                     stripe_setup)

PORTAL = "/v1/billing_portal/configurations"


def look(clock, seconds=0.0):
    clock.forward(seconds)
    return stripe_setup.run_due(clock.now, time.monotonic() + 30)


def features(shop, conf="bpc_default"):
    return shop.stripe.configurations[conf]["features"]


def writes(shop):
    return [c for c in shop.stripe.calls
            if c.method == "POST" and c.path.startswith(PORTAL)]


def test_the_portal_is_closed_for_changes(shop, clock):
    assert look(clock) == 1
    has = features(shop)
    assert has["subscription_update"]["enabled"] is False
    assert has["customer_update"] == {
        "enabled": True, "allowed_updates": ["email", "phone", "tax_id"]}
    assert has["subscription_cancel"] == {"enabled": True,
                                          "mode": "at_period_end"}
    assert has["payment_method_update"]["enabled"]
    assert has["invoice_history"]["enabled"]
    [call] = writes(shop)
    assert not any("subscription_cancel" in p for p in call.params)


def test_written_once_and_again_when_somebody_changes_it(shop, clock):
    look(clock)
    n = len(shop.stripe.calls)
    assert look(clock, 60) == 0 and len(shop.stripe.calls) == n
    assert look(clock, 3600) == 0 and len(writes(shop)) == 1
    features(shop)["subscription_update"]["enabled"] = True
    features(shop)["subscription_cancel"]["mode"] = "immediately"
    assert look(clock, 3600) == 1
    assert features(shop)["subscription_update"]["enabled"] is False
    assert features(shop)["subscription_cancel"]["mode"] == "at_period_end"


def test_only_the_address_was_allowed(shop, clock):
    look(clock)
    features(shop)["customer_update"] = {"enabled": True,
                                         "allowed_updates": ["address"]}
    look(clock, 3600)
    assert features(shop)["customer_update"]["enabled"] is False


def test_the_configuration_the_settings_name(shop, clock, monkeypatch):
    look(clock)
    shop.stripe.configurations["bpc_own"] = {
        "id": "bpc_own", "active": True, "is_default": False, "features": {
            "subscription_update": {"enabled": True}}}
    monkeypatch.setenv("STRIPE_PORTAL_CONFIGURATION", "bpc_own")
    assert look(clock, 3600) == 1
    assert features(shop, "bpc_own")["subscription_update"][
        "enabled"] is False
    assert features(shop, "bpc_own")["subscription_cancel"]["enabled"]


def test_a_key_without_the_right(shop, clock, capsys):
    shop.stripe.forbidden = {PORTAL}
    assert look(clock) == 1
    assert "customer portal couldn't be set: Stripe 403" in (
        capsys.readouterr().out)
    [case] = contracts.cases()
    assert case["needs"] == "portal_open"
    assert look(clock, 60) == 0         # not every minute
    look(clock, 3600)
    assert len(contracts.cases()) <= 2  # one a day


def test_no_configuration_at_all(shop, clock):
    """Nobody ever saved the portal's settings: one is made."""
    shop.stripe.configurations["bpc_x"] = {
        "id": "bpc_x", "active": True, "is_default": False, "features": {}}
    assert look(clock) == 1
    [made] = [c for c in shop.stripe.configurations if c != "bpc_x"]
    assert features(shop, made)["subscription_update"]["enabled"] is False
    assert contracts.cases() == []


def test_stripe_is_down(shop, clock):
    shop.stripe.down = True
    with pytest.raises(billing.BillingProviderError):
        look(clock)
    shop.stripe.down = False
    assert look(clock, 60) == 1         # not only in an hour


def test_a_price_without_the_tax_in_it(shop, clock, capsys):
    look(clock)
    shop.stripe.prices["price_pro_1"]["tax_behavior"] = "exclusive"
    billing._price_cache.clear()
    assert look(clock, 3600) == 1
    [case] = contracts.cases()
    assert (case["needs"], case["numbers"]) == (
        "price_wrong", {"plan": "pro", "why": "price_tax"})
    # So that the owner sees which one and why.
    [row] = declarations.cases("open")["cases"]
    assert (row["plan"], row["why"], row["actions"]) == (
        "pro", "price_tax", ["dismiss"])
    assert "pro can't be sold: price_tax" in capsys.readouterr().out
    look(clock, 3600)
    assert len(contracts.cases()) == 1


def test_not_while_nothing_is_sold(shop, clock, monkeypatch):
    monkeypatch.setenv("CLEO_SALE_PAUSED", "1")
    shop.stripe.prices["price_pro_1"]["tax_behavior"] = "exclusive"
    look(clock)
    assert contracts.cases() == []


def test_the_loop_runs_it(shop):
    assert contract_loop.run_once() == {"stripe_setup": 1}
