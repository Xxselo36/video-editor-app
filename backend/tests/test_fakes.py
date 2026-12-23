"""The fake Stripe behaves as the real one is documented (fakes.py):
everything the tests of orders, changes and refunds prove rests on it.
Each test names the page it follows (docs.stripe.com)."""
from __future__ import annotations

import pytest

from backend import accounts, billing, contract_math
from conftest import PRICES
from fakes import nested

CHECKOUT = {"mode": "subscription", "managed_payments": {"enabled": True},
            "line_items": [{"price": PRICES["pro"], "quantity": 1}],
            "metadata": {"order": "o_1"},
            "subscription_data": {"metadata": {"order": "o_1"}}}


def call(method, path, params=None, key=None):
    return billing._stripe_request(method, path, params, key=key)


def refused(status, method, path, params=None, key=None) -> str:
    with pytest.raises(billing.BillingProviderError) as e:
        call(method, path, params, key)
    assert e.value.status == status, e.value
    return e.value.detail


# ── api/idempotent_requests ──────────────────────────────────────────


def test_a_key_gives_the_first_answer_again(shop):
    first = call("POST", "/v1/checkout/sessions", CHECKOUT, "k1")
    assert call("POST", "/v1/checkout/sessions", CHECKOUT, "k1") == first
    assert call("POST", "/v1/checkout/sessions", CHECKOUT, "k2")[
        "id"] != first["id"]
    assert len(shop.stripe.sessions) == 2
    assert "idempotency" in refused(400, "POST", "/v1/checkout/sessions",
                                    {**CHECKOUT, "locale": "de"}, "k1")


def test_a_500_is_kept_with_its_key_a_wrong_parameter_is_not(shop):
    shop.stripe.fail("/checkout/sessions", 500)
    for _ in range(2):
        refused(500, "POST", "/v1/checkout/sessions", CHECKOUT, "k1")
    assert call("POST", "/v1/checkout/sessions", CHECKOUT, "k2")["id"]
    refused(400, "POST", "/v1/checkout/sessions",
            {**CHECKOUT, "expires_at": 5}, "k3")
    assert call("POST", "/v1/checkout/sessions", CHECKOUT, "k3")["id"]


def test_a_lost_answer_is_there_when_asked_again(shop):
    shop.stripe.lose("/checkout/sessions")
    assert "timed out" in refused(0, "POST", "/v1/checkout/sessions",
                                  CHECKOUT, "k1")
    [made] = shop.stripe.sessions
    assert call("POST", "/v1/checkout/sessions", CHECKOUT, "k1")[
        "id"] == made


# ── api/checkout/sessions ────────────────────────────────────────────


def test_a_session_from_open_to_paid(shop, clock):
    made = call("POST", "/v1/checkout/sessions", CHECKOUT)
    assert (made["status"], made["payment_status"]) == ("open", "unpaid")
    assert made["expires_at"] == int(clock.now) + 86400      # the default
    assert not any(k.startswith("_") for k in made)
    shop.stripe.pay(made["id"], name="Zoë")
    got = billing.session_get(made["id"])
    assert (got["status"], got["payment_status"]) == ("complete", "paid")
    assert got["customer_details"]["name"] == "Zoë"
    sub, inv = got["subscription"], got["invoice"]
    assert sub["metadata"] == {"order": "o_1"}
    assert (inv["billing_reason"], inv["amount_paid"]) == (
        "subscription_create", 2999)
    assert "open" in refused(400, "POST", "/v1/checkout/sessions/"
                                          f"{made['id']}/expire", {})


def test_a_session_that_is_over_cannot_be_paid(shop, clock):
    for end in ("expire", "time"):
        made = call("POST", "/v1/checkout/sessions", {
            **CHECKOUT, "expires_at": int(clock.now) + 3600})
        if end == "expire":
            assert billing.session_expire(made["id"], f"k-{end}")[
                "status"] == "expired"
        else:
            clock.forward(3600)
        with pytest.raises(AssertionError, match="nobody can pay"):
            shop.stripe.pay(made["id"])
        assert billing.session_get(made["id"])["status"] == "expired"


@pytest.mark.parametrize("wrong", [
    {"expires_at": 1_000}, {"automatic_tax": {"enabled": True}},
    {"custom_text": {"submit": {"message": "x"}}},
    {"adaptive_pricing": {"enabled": False}},
    {"customer": "cus_1", "customer_email": "lena@example.com"},
    {"custom_text": {"terms_of_service_acceptance": {"message": "x" * 1201}}},
])
def test_what_a_session_refuses(shop, wrong):
    refused(400, "POST", "/v1/checkout/sessions", {**CHECKOUT, **wrong})


# ── billing/subscriptions: prorations, pending updates, cancel ───────


def up(sub, plan="studio", **more):
    return {"items": [{"id": sub["items"]["data"][0]["id"],
                       "price": PRICES[plan]}],
            "proration_behavior": "always_invoice",
            "billing_cycle_anchor": {"type": "now"},
            "payment_behavior": "pending_if_incomplete", **more}


@pytest.fixture
def seven_days(shop, add_contract, clock):
    """Pro, and seven days later: (the subscription, our own numbers)."""
    row = add_contract(at=1_797_300_000.0)
    clock.set(1_797_300_000.0 + 7 * 86400 + 5000)
    q = contract_math.change_quote(
        old_price=2999, new_price=6999, now=clock.now,
        period_start=row["period_start"], period_end=row["period_end"])
    return shop.stripe.subs[row["subscription_id"]], q


def test_the_preview_is_the_invoice(shop, seven_days):
    sub, q = seven_days
    params = up(sub, proration_date=q.proration_at)
    preview = call("POST", "/v1/invoices/create_preview", {
        "subscription": sub["id"], "subscription_details": {
            k: v for k, v in params.items() if k != "payment_behavior"}})
    assert preview["total"] == q.due == 4677
    got = call("POST", f"/v1/subscriptions/{sub['id']}", params)
    inv = billing.invoice_facts(billing.fetch_invoice(got["latest_invoice"]))
    assert (inv.reason, inv.amount_paid, inv.plan, inv.amount) == (
        "subscription_update", 4677, "studio", 6999)
    # A new month from now on.
    assert inv.start == got["items"]["data"][0]["current_period_start"]
    assert inv.end == accounts.add_months(inv.start, 1)


def test_the_old_way_to_say_now_is_refused(shop, seven_days):
    """An object since 2026-09-30.endive (changelog/endive/2026-09-30/
    polymorphic-billing-cycle-anchor)."""
    sub, _ = seven_days
    refused(400, "POST", f"/v1/subscriptions/{sub['id']}",
            up(sub, billing_cycle_anchor="now"))


def test_waiting_for_the_bank(shop, seven_days):
    sub, q = seven_days
    shop.stripe.needs_approval = True
    got = call("POST", f"/v1/subscriptions/{sub['id']}",
               up(sub, proration_date=q.proration_at))
    assert got["pending_update"]["expires_at"]
    assert got["items"]["data"][0]["price"]["id"] == PRICES["pro"]
    inv = billing.fetch_invoice(got["latest_invoice"])
    assert inv["status"] == "open" and inv["hosted_invoice_url"]
    assert billing.invoice_payment(inv["id"]) is None
    shop.stripe.approve(sub["id"])
    now = billing.fetch_subscription(sub["id"])
    assert now["pending_update"] is None
    assert now["items"]["data"][0]["price"]["id"] == PRICES["studio"]
    assert billing.invoice_payment(inv["id"]).amount == 4677


def test_not_approved_or_not_wanted(shop, seven_days):
    sub, _ = seven_days
    shop.stripe.needs_approval = True
    for end in ("time", "void"):
        got = call("POST", f"/v1/subscriptions/{sub['id']}", up(sub))
        if end == "time":
            shop.stripe.expire_update(sub["id"])
        else:
            billing.void_invoice(got["latest_invoice"], f"k-{end}")
        now = billing.fetch_subscription(sub["id"])
        assert now["pending_update"] is None and now["status"] == "active"
        assert now["items"]["data"][0]["price"]["id"] == PRICES["pro"]
        assert billing.fetch_invoice(got["latest_invoice"])[
            "status"] == "void"
        refused(400, "POST", f"/v1/invoices/{got['latest_invoice']}/void")


def test_a_smaller_price_is_charged_with_the_next_month(shop, seven_days,
                                                        clock):
    sub, _ = seven_days
    before = len(shop.stripe.invoices[sub["id"]])
    call("POST", f"/v1/subscriptions/{sub['id']}", {
        "items": [{"id": f"si_{sub['id']}", "price": PRICES["starter"]}],
        "proration_behavior": "none"})
    assert len(shop.stripe.invoices[sub["id"]]) == before
    # A bigger plan now takes off what was really paid for the month.
    preview = call("POST", "/v1/invoices/create_preview", {
        "subscription": sub["id"],
        "subscription_details": {k: v for k, v in up(sub).items()
                                 if k != "payment_behavior"}})
    assert 4600 < preview["total"] < 4700
    clock.set(sub["items"]["data"][0]["current_period_end"] + 1)
    assert shop.stripe.renew(sub["id"])["total"] == 1199


@pytest.mark.parametrize("how", [
    {"cancel_at_period_end": True}, {"cancel_at": 1_799_978_400}])
def test_a_set_end_ends_it_with_the_month(shop, seven_days, how):
    sub, _ = seven_days
    end = sub["items"]["data"][0]["current_period_end"]
    if "cancel_at" in how:
        how = {"cancel_at": end}
    got = call("POST", f"/v1/subscriptions/{sub['id']}", how)
    assert got["cancel_at"] == end and got["status"] == "active"
    assert shop.stripe.renew(sub["id"]) is None
    assert billing.fetch_subscription(sub["id"])["status"] == "canceled"
    refused(400, "POST", f"/v1/subscriptions/{sub['id']}", how)
    refused(400, "DELETE", f"/v1/subscriptions/{sub['id']}")


def test_months_from_the_31st(shop, add_contract, clock):
    """billing/subscriptions/billing-cycle: the last day of a short month,
    then the 31st again."""
    from datetime import datetime, timezone
    row = add_contract(at=datetime(2027, 1, 31, 9, tzinfo=timezone.utc
                                   ).timestamp())
    ends = []
    for _ in range(3):
        shop.stripe.renew(row["subscription_id"])
        item = shop.stripe.subs[row["subscription_id"]]["items"]["data"][0]
        ends.append(datetime.fromtimestamp(item["current_period_end"],
                                           timezone.utc).strftime("%d.%m."))
    assert ends == ["31.03.", "30.04.", "31.05."]


# ── api/refunds ──────────────────────────────────────────────────────


def test_never_more_back_than_was_paid(shop, add_contract):
    from backend import contracts
    order = contracts.order_get(add_contract()["order_id"])
    pi = billing.invoice_payment(order["invoice_id"]).payment_intent
    one = call("POST", "/v1/refunds", {"payment_intent": pi, "amount": 2000,
                                       "metadata": {"refund": "r_1"}})
    assert (one["status"], one["metadata"]) == ("succeeded",
                                                {"refund": "r_1"})
    refused(400, "POST", "/v1/refunds", {"payment_intent": pi,
                                         "amount": 1000})
    shop.stripe.link_refunds(order["invoice_id"])      # the rest: 999
    assert "charge_already_refunded" in refused(
        400, "POST", "/v1/refunds", {"payment_intent": pi})
    listed = call("GET", "/v1/refunds", {"payment_intent": pi})["data"]
    assert [r["amount"] for r in listed] == [999, 2000]    # newest first
    # One that failed didn't go back.
    shop.stripe.move_refund(one["id"], "failed")
    assert call("POST", "/v1/refunds", {"payment_intent": pi})[
        "amount"] == 2000


# ── api/customer_portal/configurations ───────────────────────────────


def test_the_portals_settings(shop):
    [conf] = call("GET", "/v1/billing_portal/configurations", {
        "is_default": True, "active": True})["data"]
    assert conf["features"]["subscription_update"]["enabled"] is True
    got = call("POST", f"/v1/billing_portal/configurations/{conf['id']}", {
        "features": {"subscription_update": {"enabled": False},
                     "customer_update": {"enabled": True, "allowed_updates": [
                         "email", "tax_id"]}}})
    assert got["features"]["subscription_update"]["enabled"] is False
    assert got["features"]["customer_update"]["allowed_updates"] == [
        "email", "tax_id"]
    assert got["features"]["subscription_cancel"]["mode"] == "at_period_end"
    shop.stripe.forbidden.add("/v1/billing_portal/configurations")
    refused(403, "GET", "/v1/billing_portal/configurations")


def test_somebody_is_faster(shop):
    made = call("POST", "/v1/checkout/sessions", CHECKOUT)
    shop.stripe.before("/expire", shop.stripe.pay)
    refused(400, "POST", f"/v1/checkout/sessions/{made['id']}/expire", {})
    assert billing.session_get(made["id"])["payment_status"] == "paid"


def test_nested_parameters():
    assert nested({"a[b][0][c]": "1", "a[b][1][c]": "2", "d": "3"}) == {
        "a": {"b": {"0": {"c": "1"}, "1": {"c": "2"}}}, "d": "3"}
