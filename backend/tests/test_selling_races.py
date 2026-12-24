"""Two of them in the same moment: the tap that arrives twice, the second tab
while the first one's payment comes in, the owner's button while Stripe
still has something to say about last time, a payment and a cancellation.

Every overlap is made to happen once by hand, so that it is there in every
run, and then met by chance with real threads: worth something on Postgres
(CLEO_TEST_DB=postgres), where several transactions run at once. SQLite
writes one after the other.
"""
from __future__ import annotations

import io
import json
import random
import threading
import time
import urllib.error

import pytest

from backend import (accounts, billing, contract_loop, contracts,
                     declarations, orders, refunds)
from backend.auth import User
from fakes import post_event
from test_selling_flow import ADMIN, MAIL, Customer, at


@pytest.fixture
def lena(client, shop, clock, bearer, fake_clerk, monkeypatch):
    clock.set(at(15))
    fake_clerk.set("user_a", MAIL)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    return Customer(client, shop, clock, bearer, "in_order")


@pytest.fixture
def busy(shop, monkeypatch):
    """Stripe under several threads: one object at a time, every answer takes
    a while, and two calls with one key at once are refused with a 409
    (docs.stripe.com/api/idempotent_requests)."""
    api = shop.stripe
    lock, flying = threading.RLock(), set()

    def call(req, timeout):
        key = dict(req.header_items()).get("Idempotency-key")
        with lock:
            if key and key in flying:
                raise urllib.error.HTTPError(
                    req.full_url, 409, "in use", {}, io.BytesIO(json.dumps(
                        {"error": {"type": "idempotency_error",
                                   "message": "in use"}}).encode()))
            flying.add(key)
        try:
            time.sleep(random.uniform(0.001, 0.02))
            with lock:
                return api(req, timeout)
        finally:
            with lock:
                flying.discard(key)
    monkeypatch.setattr(billing, "_send", call)
    api.lock = lock
    return api


def at_once(*work, gap=0.0):
    """All of `work` at once, or `gap` seconds one after the other (below 0:
    the last one first); what they gave, in order. Nobody may hang or
    raise."""
    got = [None] * len(work)
    gate = threading.Barrier(len(work))

    def run(i, fn):
        gate.wait()
        time.sleep(gap * i if gap >= 0 else -gap * (len(work) - 1 - i))
        try:
            got[i] = fn()
        except BaseException as e:      # told by the assert below
            got[i] = e
    threads = [threading.Thread(target=run, args=(i, fn))
               for i, fn in enumerate(work)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not any(t.is_alive() for t in threads), "somebody hangs"
    assert not [g for g in got if isinstance(g, BaseException)], got
    return got


def events_of(api):
    """What Stripe has told since the last time."""
    with api.lock:
        events, api.events = list(api.events), []
    return events


def tap(lena, plan="pro", user="user_a", **sent):
    """The order page, loaded now; the tap on its button comes later."""
    page = lena.client.get(f"/billing/order?plan={plan}",
                           headers=lena._bearer(user)).json()
    body = {"plan": plan, "version": page["version"],
            "ticks": {t["key"]: True for t in page["ticks"]},
            "token": contracts.new_id("tab"), **sent}
    return lambda: lena.client.post("/billing/orders",
                                    headers=lena._bearer(user), json=body)


def said(r):
    return r.status_code, r.json().get("code")


def payable(api):
    return [s["id"] for s in api.sessions.values() if s["status"] == "open"]


# ── the same tap twice ───────────────────────────────────────────────


def meanwhile(monkeypatch, module, name, fn):
    """fn() once, right after the next module.name(…) has given its answer:
    what somebody else does before that answer is used."""
    real, todo = getattr(module, name), [fn]

    def then(*args, **kwargs):
        out = real(*args, **kwargs)
        if todo:
            todo.pop()()
        return out
    monkeypatch.setattr(module, name, then)


def test_the_same_request_twice_is_one_order(lena, monkeypatch):
    """Sent once by our page, twice by a browser or a proxy: the second one
    looked the order up before the first had stored it. It must not end it
    as "an older order"."""
    twice, first = tap(lena), []
    meanwhile(monkeypatch, orders, "mail_address",
              lambda: first.append(twice()))
    again = twice()
    assert (first[0].status_code, again.status_code) == (200, 200)
    assert again.json() == first[0].json()
    assert payable(lena.stripe) == ["cs_live_test"]
    assert len(contracts.orders_of("user_a")) == 1
    lena.stripe.pay(email=MAIL)
    lena.events()
    assert lena.plan() == "pro" and lena.mails() == [
        "Bestellt", "Dein CleoCuts-Vertrag"]


def test_an_old_request_ends_no_newer_order(lena, monkeypatch):
    """The first tab's request arrives a second time when another tab has
    ordered since: that newer order stays."""
    older, newer = tap(lena), []

    def both_tabs():
        assert older().status_code == 200
        newer.append(tap(lena, "studio")())
    meanwhile(monkeypatch, orders, "mail_address", both_tabs)
    assert said(older()) == (409, "order_ended")
    pending = contracts.order_pending("user_a")
    assert pending is not None
    assert pending["id"] == newer[0].json()["order"]["id"]
    assert payable(lena.stripe) == [pending["checkout_session"]]


@pytest.mark.parametrize("gap_ms", [0, 2, 5, 20])
def test_a_tap_that_comes_twice_by_chance(lena, busy, fake_clerk, gap_ms):
    for n in range(6):
        user = f"user_{gap_ms}_{n}"
        fake_clerk.set(user, f"{user}@example.com")
        twice = tap(lena, user=user)
        got = at_once(twice, twice, gap=gap_ms / 1000)
        assert [r.status_code for r in got] == [200, 200], [
            r.text for r in got]
        [order] = contracts.orders_of(user)
        assert {r.json()["url"] for r in got} == {order["pay_url"]}
        assert order["state"] == "open" and order["checkout_session"] in (
            payable(busy))


def test_a_change_that_comes_twice(lena, monkeypatch):
    """The second one finds the change done, or on its way, and must not say
    that it isn't possible."""
    lena.buy()
    lena.clock.set(at(22))
    page = lena.get("/billing/change?plan=studio")
    body = {"plan": "studio", "version": page["version"],
            "ticks": {t["key"]: True for t in page["ticks"]},
            "token": contracts.new_id("tab")}
    seen = []
    meanwhile(monkeypatch, contracts, "order_by_token", lambda: seen.append(
        lena.post("/billing/change", body)))
    again = lena.post("/billing/change", body)
    assert again["order"]["id"] == seen[0]["order"]["id"]
    assert again["order"]["state"] == "done"
    lena.events()
    assert lena.plan() == "studio" and lena.money() == (2999 + 4677, 0)


# ── a second order while the first one's payment comes in ────────────


def test_no_page_to_pay_beside_a_plan_that_just_started(lena, monkeypatch):
    """The second tab was let in while the account had no plan; the first
    tab's payment arrives before its order is stored."""
    lena.order("pro")

    def paid():
        lena.stripe.pay(email=MAIL)
        lena.events()
        assert lena.plan() == "pro"
    second = tap(lena, "studio")
    meanwhile(monkeypatch, orders, "mail_address", paid)
    assert said(second()) == (409, "already_subscribed")
    assert payable(lena.stripe) == []
    [only] = contracts.orders_of("user_a")
    assert only["state"] == "done"
    assert lena.money() == (2999, 0) and lena.plan() == "pro"
    lena.settled()


def test_by_chance_too(lena, busy, fake_clerk):
    """Whatever comes first: never a page to pay beside a running plan."""
    for n in range(8):
        user = f"user_{n}"
        fake_clerk.set(user, f"{user}@example.com")
        assert tap(lena, user=user)().status_code == 200
        first = contracts.order_pending(user)["checkout_session"]
        second = tap(lena, "studio", user=user)
        with busy.lock:
            busy.pay(first, email=f"{user}@example.com")
        events = events_of(busy)

        def arrive():
            for etype, obj in events:
                assert post_event(lena.client, etype, obj).status_code == 200
        r, _ = at_once(second, arrive, gap=random.uniform(0, 0.03))
        assert said(r) == (409, "already_subscribed")
        assert payable(busy) == []
        assert accounts.entitlement(user).plan == "pro"


# ── "again" on a refund, and an old word about it ────────────────────


@pytest.fixture
def failed_refund(lena):
    """A withdrawal whose refund the bank refused: (the refund's row, what
    Stripe tells about the dead one, the owner's row)."""
    def _make():
        lena.buy()
        lena.stripe.refund_status = "failed"
        lena.say("withdraw")
        lena.stripe.refund_status = "succeeded"
        [refund] = contracts.refunds_of(contracts.orders_of("user_a")[0][
            "id"])
        assert refund["state"] == "failed"
        dead = lena.stripe.refunds[refund["stripe_refund"]]
        [case] = lena.cases()
        assert case["needs"] == "refund_failed"
        return refund, dead, case
    return _make


def tell(lena, refund_at_stripe):
    """Stripe's word about a refund (again): its webhook tries for days, and
    billing.catch_up asks for every one once more."""
    r = post_event(lena.client, "refund.failed", refund_at_stripe,
                   contracts.new_id("evt"))
    assert r.status_code == 200, r.text


def again(lena, case, status=200):
    r = lena.client.post("/admin/contracts/act", headers=ADMIN, json={
        "id": case["id"], "action": "retry"})
    assert r.status_code == status, r.text
    return r.json()


def test_an_old_word_makes_no_new_case(lena, failed_refund):
    """It arrives while the owner's new try is on its way. The money goes
    through, and nothing may stay on the list."""
    refund, dead, case = failed_refund()
    lena.stripe.before("POST /v1/refunds", lambda: tell(lena, dead))
    again(lena, case)
    assert contracts.refund_get(refund["id"])["state"] == "done"
    assert lena.money() == (2999, 2999)
    assert lena.cases() == []
    lena.settled()


def test_an_old_word_stops_no_new_try(lena, failed_refund, monkeypatch):
    """It arrives between "again" and the call to Stripe: the money must go
    all the same. (It didn't, and the row was off the list.)"""
    refund, dead, case = failed_refund()
    real = contracts.refund_claim
    said = []

    def claim(*args, **kwargs):
        if not said:
            said.append(1)
            tell(lena, dead)
        return real(*args, **kwargs)
    monkeypatch.setattr(contracts, "refund_claim", claim)
    again(lena, case)
    lena.loops()
    assert contracts.refund_get(refund["id"])["state"] == "done"
    assert lena.money() == (2999, 2999) and lena.cases() == []


def test_an_old_word_that_was_being_read(lena, failed_refund, monkeypatch):
    """The word was read while the row still named the dead refund, and is
    written down after "again"."""
    refund, dead, case = failed_refund()
    real, first = refunds._failed, []

    def late(ours, why, **fields):
        if not first:
            first.append(1)
            # "Again" comes first, and its answer from Stripe never.
            lena.stripe.lose("POST /v1/refunds")
            again(lena, case)
        return real(ours, why, **fields)
    monkeypatch.setattr(refunds, "_failed", late)
    tell(lena, dead)
    lena.loops()
    assert contracts.refund_get(refund["id"])["state"] == "done"
    assert lena.money() == (2999, 2999) and lena.cases() == []


def test_a_refund_that_got_through_by_itself(lena, failed_refund):
    """The bank took it after all: nothing left to do for the owner, however
    often it had failed."""
    refund, dead, case = failed_refund()
    lena.stripe.refund_status = "failed"
    again(lena, case)                       # a second row for the same money
    assert [c["needs"] for c in lena.cases()] == ["refund_failed"]
    lena.stripe.move_refund(contracts.refund_get(refund["id"])[
        "stripe_refund"], "succeeded")
    lena.events()
    assert contracts.refund_get(refund["id"])["state"] == "done"
    assert lena.cases() == []


def test_a_new_failure_is_still_a_case(lena, failed_refund):
    refund, dead, case = failed_refund()
    lena.stripe.refund_status = "failed"
    again(lena, case)
    lena.events()
    lena.loops()
    assert contracts.refund_get(refund["id"])["state"] == "failed"
    [new] = lena.cases()
    assert new["needs"] == "refund_failed" and new["id"] != case["id"]


def test_it_failed_before_we_heard_that_it_was_made(lena):
    """The answer about a new refund gets lost, and a minute later the bank
    has refused it. The next try carries the same key, and Stripe gives its
    first answer again: "succeeded". The money isn't there all the same."""
    lena.buy()
    lena.stripe.lose("POST /v1/refunds")
    lena.post("/contract/withdraw", {"name": "Lena", "email": MAIL})
    lena.stripe.events.clear()              # "refund.created" was lost, too
    [refund] = contracts.refunds_of(contracts.orders_of("user_a")[0]["id"])
    assert (refund["state"], refund["stripe_refund"]) == ("planned", None)
    [sent] = lena.stripe.refunds
    lena.stripe.move_refund(sent, "failed")
    lena.events()
    lena.clock.forward(125)
    refunds.run_due(lena.clock.now, time.monotonic() + 30)
    assert contracts.refund_get(refund["id"])["state"] == "failed"
    [case] = lena.cases()
    again(lena, case)
    assert lena.money() == (2999, 2999) and lena.cases() == []


def test_again_twice_with_the_loop_and_an_old_word(lena, busy, fake_clerk):
    for n in range(10):
        user = f"user_{n}"
        fake_clerk.set(user, f"{user}@example.com")
        assert tap(lena, user=user)().status_code == 200
        busy.pay(contracts.order_pending(user)["checkout_session"],
                 email=f"{user}@example.com")
        orders.sync(contracts.order_pending(user)["id"])
        busy.refund_status = "failed"
        decl = declarations.declare("withdraw", declarations.read_form(
            "withdraw", {"email": f"{user}@example.com"}, signed_in=True),
            User(id=user), via="account")
        declarations.apply(decl["id"])
        busy.refund_status = "succeeded"
        events_of(busy)
        [refund] = contracts.refunds_of(contracts.orders_of(user)[0]["id"])
        dead = busy.refunds[refund["stripe_refund"]]
        [case] = [c for c in contracts.cases() if c["user_id"] == user]

        def press():
            return lena.client.post(
                "/admin/contracts/act", headers=ADMIN,
                json={"id": case["id"], "action": "retry"}).status_code
        got = at_once(press, press, contract_loop.run_once,
                      lambda: tell(lena, dead), lambda: tell(lena, dead))
        assert set(got[:2]) <= {200, 409} and 200 in got[:2]
        lena.loops(2)
        assert contracts.refund_get(refund["id"])["state"] == "done"
        alive = [r for r in busy.refunds.values() if r["metadata"].get(
            "refund") == refund["id"] and r["status"] == "succeeded"]
        assert len(alive) == 1
        assert [c for c in contracts.cases() if c["user_id"] == user] == []


# ── an overdue month is paid while its contract is cancelled ─────────


def customers(lena, busy, fake_clerk, n):
    """n accounts with a running plan, bought right now: [(user, their
    subscription's id)]."""
    out = []
    for i in range(n):
        user = f"user_{i}"
        fake_clerk.set(user, f"{user}@example.com")
        assert tap(lena, user=user)().status_code == 200
        order = contracts.order_pending(user)
        busy.pay(order["checkout_session"], email=f"{user}@example.com")
        orders.sync(order["id"])
        assert accounts.entitlement(user).plan == "pro"
        out.append((user, contracts.contract_of(user)["subscription_id"]))
    events_of(busy)
    return out


def test_the_month_is_kept_or_comes_back(lena, busy, fake_clerk):
    """Whoever is first: either the plan goes on to the end of the month that
    was paid, or the contract is over and that month's money comes back."""
    everybody = customers(lena, busy, fake_clerk, 10)
    lena.clock.set(busy.subs[everybody[0][1]]["items"]["data"][0][
        "current_period_end"] + 600)
    seen = set()
    for user, sub_id in everybody:
        inv = busy.renew(sub_id, paid=False)
        for etype, obj in events_of(busy):
            assert post_event(lena.client, etype, obj).status_code == 200

        def pay():
            with busy.lock:
                if inv["status"] != "open":
                    return "nothing to pay"
                busy.pay_invoice(inv["id"])
                return "paid"

        def cancel():
            r = lena.client.post(
                "/contract/cancel", headers=lena._bearer(user),
                json={"name": "Lena", "email": f"{user}@example.com"})
            assert r.status_code == 200, r.text
        paid, _ = at_once(pay, cancel, gap=random.uniform(-0.02, 0.02))
        for etype, obj in events_of(busy):
            assert post_event(lena.client, etype, obj).status_code == 200
        lena.loops(2)
        runs = accounts.entitlement(user) is not None
        month = [r for r in busy.refunds.values()
                 if r["payment_intent"] == f"pi_{inv['id']}"]
        assert runs == (busy.subs[sub_id]["status"] != "canceled")
        if paid == "paid" and not runs:
            assert [r["amount"] for r in month] == [2999], user
        else:
            assert month == [] and runs == (paid == "paid"), user
        seen.add((paid, runs))
    assert seen
