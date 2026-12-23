"""From the click to the end, with every part real: ordering, paying,
cancelling and withdrawing through the routes, Stripe's events and the
minute loop."""
from __future__ import annotations

import pytest

from backend import accounts, contract_loop, contracts
from fakes import deliver
from test_declarations import BUY, at, came_back, granted, open_needs


@pytest.fixture
def lena(shop, clock, client, click, bearer, fake_clerk):
    """A signed-in customer: buy(plan), say(kind, …), loops()."""
    clock.set(BUY)
    fake_clerk.set("user_a", "lena@example.com")

    class Lena:
        stripe, mail = shop.stripe, shop.mail

        def order(self, plan="pro"):
            r = click("user_a", plan)
            assert r.status_code == 200, r.text
            return contracts.orders_of("user_a")[0]

        def buy(self, plan="pro"):
            self.order(plan)
            shop.stripe.pay()
            deliver(client, shop.stripe)
            order = contracts.orders_of("user_a")[0]
            assert order["state"] == "done"
            return order

        def say(self, kind, **more):
            r = client.post(f"/contract/{kind}", headers=bearer(), json={
                "name": "Lena", "email": "lena@example.com", "lang": "de",
                "token": contracts.new_id("t"), **more})
            assert r.status_code == 200, r.text
            deliver(client, shop.stripe)
            return r.json()["effect"]

        def loops(self, n=3):
            for _ in range(n):
                clock.forward(61)
                contract_loop.run_once()
    return Lena()


def test_bought_withdrawn_and_bought_again(lena, clock):
    lena.buy()
    assert granted() == "pro"
    clock.forward(days=7)
    assert lena.say("withdraw")["back"] == 2322
    lena.loops()
    assert came_back(lena) == 2322 and granted() is None
    assert open_needs() == []
    lena.buy("studio")
    assert granted() == "studio"
    assert [m.subject.split(":")[0] for m in lena.mail.sent] == [
        "Bestellt", "Dein CleoCuts-Vertrag", "Dein Widerruf ist eingegangen",
        "Bestellt", "Dein CleoCuts-Vertrag"]


def test_withdrawn_before_the_payment(lena):
    order = lena.order()
    assert lena.say("withdraw")["code"] == "order_over"
    lena.loops()
    with pytest.raises(AssertionError, match="nobody can pay it"):
        lena.stripe.pay()
    assert contracts.order_get(order["id"])["session_over"]
    assert open_needs() == [] and came_back(lena) == 0


@pytest.mark.parametrize("kind", ["cancel", "withdraw"])
def test_paid_in_the_moment_it_was_ended(lena, client, kind):
    lena.order()
    lena.stripe.before("/expire", lena.stripe.pay)
    assert lena.say(kind)["code"] == "order_over"
    lena.loops()
    deliver(client, lena.stripe)
    assert came_back(lena) == 2999 and granted() is None


def test_paid_and_told_nobody_then_cancelled(lena):
    """Every event got lost: the payment is found when the customer
    cancels, and the plan starts and ends as it should."""
    lena.order()
    lena.stripe.pay()
    lena.stripe.events.clear()
    effect = lena.say("cancel")
    assert (effect["code"], effect["ends_at"]) == ("ends",
                                                   "2027-01-15T09:12:00Z")
    assert granted() == "pro" and came_back(lena) == 0


def test_cancelled_and_over(lena, client, clock):
    lena.buy()
    lena.say("cancel")
    clock.set(at(15, 10, 1, 2027))
    sub_id = contracts.contract_of("user_a")["subscription_id"]
    assert granted() is None                # to the second
    assert lena.stripe.renew(sub_id) is None
    deliver(client, lena.stripe)
    lena.loops()
    assert contracts.contract_of("user_a") is None
    assert open_needs() == [] and came_back(lena) == 0
    assert accounts.open_subscription("user_a") is None
