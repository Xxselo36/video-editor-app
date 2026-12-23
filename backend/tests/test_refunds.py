"""Money back (backend/refunds.py): never twice, never more than was paid
and is still with us, and nothing that fails stays unseen."""
from __future__ import annotations

import threading
import time

import pytest

from backend import accounts, billing, contracts, refunds
from fakes import deliver, post_event


@pytest.fixture
def plan(shop, add_contract):
    """plan(amount, …): a customer's paid order and a refund planned for
    it."""
    def _plan(amount=2322, *, wait=False, **contract):
        row = add_contract(**contract)
        order = contracts.order_get(row["order_id"])
        return order, accounts._tx(lambda conn: refunds.plan_tx(
            conn, order=order, amount=amount, reason="withdrawal",
            declaration_id="d_1", wait=wait))
    return _plan


def back(shop, order):
    """Cents that went back of an order's payment, whoever sent them."""
    pi = shop.stripe._intent_of(order["invoice_id"])
    return shop.stripe._paid(pi)[1]


def posts(shop):
    return shop.stripe.posts("/v1/refunds")


def due(clock):
    return refunds.run_due(clock.now, time.monotonic() + 30)


# ── once, and never too much ─────────────────────────────────────────


def test_a_refund_goes_to_the_payment_with_our_id(shop, plan, clock):
    order, refund = plan()
    assert refunds.run(refund["id"]) == "done"
    [call] = posts(shop)
    assert call.params == {
        "payment_intent": f"pi_{order['invoice_id']}", "amount": "2322",
        "reason": "requested_by_customer", "metadata[refund]": refund["id"],
        "metadata[order]": order["id"]}
    got = contracts.refund_get(refund["id"])
    assert (got["sent_amount"], got["settled_at"], got["next_at"]) == (
        2322, clock.now, None)
    assert got["stripe_refund"] in shop.stripe.refunds
    assert got["payment_intent"] == f"pi_{order['invoice_id']}"
    # Again and again: it is done.
    assert refunds.run(refund["id"]) == refunds.release(refund["id"]) == "done"
    assert len(posts(shop)) == 1


def test_eight_workers_send_it_once(shop, plan):
    order, refund = plan(1000)
    gate = threading.Barrier(8)

    def run():
        gate.wait()
        refunds.run(refund["id"])
    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert back(shop, order) == 1000 and len(posts(shop)) == 1


@pytest.mark.parametrize("amount", [1000, 2322])
@pytest.mark.parametrize("trouble", ["lost", "crash", "day"])
def test_a_lost_answer_is_no_second_refund(shop, plan, clock, amount,
                                           trouble):
    """The money went, we never heard. The next try looks first, also when
    the process died or a day passed and Stripe forgot the key. With
    10,00 € of 29,99 € Stripe itself would not notice a second one."""
    order, refund = plan(amount)
    shop.stripe.lose("POST /v1/refunds")
    if trouble == "crash":
        claimed = contracts.refund_claim(refund["id"], clock.now)
        with pytest.raises(billing.BillingProviderError):
            refunds._send(claimed)
        assert refunds.run(refund["id"]) == "sending"
        clock.forward(121)
    else:
        assert refunds.run(refund["id"]) == "planned"
        clock.forward(61 if trouble == "lost" else 90000)
        shop.stripe._answers.clear()
    assert due(clock) == 1
    assert back(shop, order) == amount and len(posts(shop)) == 1
    assert contracts.refund_get(refund["id"])["state"] == "done"


def test_a_call_that_never_arrived_goes_again_with_the_same_key(
        shop, plan, clock, monkeypatch):
    order, refund = plan()
    seen = []

    def line(req, timeout):
        """The connection breaks between the look and the refund, once."""
        if req.get_method() == "POST":
            seen.append(dict(req.header_items())["Idempotency-key"])
            if len(seen) == 1:
                raise OSError("reset")
        return shop.stripe(req, timeout)
    monkeypatch.setattr(billing, "_send", line)
    assert refunds.run(refund["id"]) == "planned"
    clock.forward(61)
    assert due(clock) == 1
    assert len(seen) == 2 and seen[0] == seen[1]
    assert back(shop, order) == 2322


def test_a_500_gets_another_key(shop, plan, clock):
    """Stripe keeps a 500 with its key for a day: with the same key the
    refund would never go."""
    order, refund = plan()
    shop.stripe.fail("POST /v1/refunds", 500)
    assert refunds.run(refund["id"]) == "planned"
    clock.forward(61)
    assert due(clock) == 1
    keys = [c.headers["idempotency-key"] for c in posts(shop)]
    assert len(set(keys)) == 2 and back(shop, order) == 2322


def test_link_gave_everything_back_already(shop, plan):
    order, refund = plan()
    shop.stripe.link_refunds(order["invoice_id"])
    assert refunds.run(refund["id"]) == "covered"
    assert posts(shop) == [] and back(shop, order) == 2999
    assert contracts.cases() == []


def test_link_gave_a_part_back_already(shop, plan):
    """It counts towards the 23,22 € that are owed; the share for the days
    used stays kept."""
    order, refund = plan()
    shop.stripe.link_refunds(order["invoice_id"], 1000)
    assert refunds.run(refund["id"]) == "done"
    assert contracts.refund_get(refund["id"])["sent_amount"] == 1322
    assert back(shop, order) == 2322


def test_link_gave_more_back_than_is_owed(shop, plan):
    order, refund = plan()
    shop.stripe.link_refunds(order["invoice_id"], 2400)
    assert refunds.run(refund["id"]) == "covered"
    assert back(shop, order) == 2400


def test_a_whole_month_goes_back_whole(shop, plan):
    """What isn't a share but an amount of its own: the rest of it."""
    order, _ = plan(wait=True)
    whole = accounts._tx(lambda conn: refunds.plan_tx(
        conn, order=order, amount=2999, reason="owner"))
    shop.stripe.link_refunds(order["invoice_id"], 1000)
    assert refunds.run(whole["id"]) == "done"
    assert back(shop, order) == 2999


def test_a_refund_nobody_lets_go_is_listed(shop, plan, clock):
    order, refund = plan(wait=True)
    clock.forward(3600)
    due(clock)
    assert contracts.cases() == []
    clock.forward(3700)
    due(clock)
    due(clock)
    [case] = contracts.cases()
    assert (case["needs"], case["numbers"]["why"]) == ("refund_failed",
                                                       "waiting")
    assert refunds.retry(refund["id"]) == "done"
    assert contracts.cases() == [] and back(shop, order) == 2322


@pytest.mark.parametrize("theirs,state,sent", [
    (2999, "covered", None), (1000, "done", 1322), (100, "done", 2322)])
def test_link_is_faster_by_a_moment(shop, plan, theirs, state, sent):
    """Between our look and our refund: what Stripe refuses is counted anew.
    What it takes went through before anybody could know."""
    order, refund = plan()
    shop.stripe.before("POST /v1/refunds", lambda: shop.stripe.link_refunds(
        order["invoice_id"], theirs))
    assert refunds.run(refund["id"]) == state
    assert contracts.refund_get(refund["id"])["sent_amount"] == sent
    assert back(shop, order) == theirs + (sent or 0)


def test_two_refunds_of_one_payment(shop, plan):
    order, first = plan()
    second = accounts._tx(lambda conn: refunds.plan_tx(
        conn, order=order, amount=2999, reason="owner"))
    assert refunds.run(first["id"]) == refunds.run(second["id"]) == "done"
    assert back(shop, order) == 2999


# ── waiting ──────────────────────────────────────────────────────────


def test_it_waits_for_the_subscription_to_end(shop, plan, clock):
    _, refund = plan(wait=True)
    assert refunds.run(refund["id"]) == "waiting" and due(clock) == 0
    assert posts(shop) == []
    assert refunds.release(refund["id"]) == "done"


def test_an_outage_ends_the_round_and_loses_nothing(shop, plan, clock):
    order, refund = plan()
    for trouble in ("down", "offline"):
        setattr(shop.stripe, trouble, True)
        with pytest.raises(billing.BillingProviderError):
            due(clock)
        assert contracts.refund_get(refund["id"])["state"] == "planned"
        assert due(clock) == 0      # not before next_at
        setattr(shop.stripe, trouble, False)
        clock.forward(61)
    assert due(clock) == 1 and back(shop, order) == 2322


def test_too_little_balance_waits_at_stripe(shop, plan, clock, client):
    order, refund = plan()
    shop.stripe.refund_status = "pending"
    assert refunds.run(refund["id"]) == "pending"
    assert contracts.cases() == []
    clock.forward(refunds._PENDING_S + 1)
    assert due(clock) == 0          # read again, still waiting
    shop.stripe.move_refund(
        contracts.refund_get(refund["id"])["stripe_refund"], "succeeded")
    clock.forward(refunds._PENDING_S + 1)
    assert due(clock) == 1
    assert len(posts(shop)) == 1 and back(shop, order) == 2322


# ── when it doesn't arrive ───────────────────────────────────────────


@pytest.mark.parametrize("status", ["failed", "canceled",
                                    "requires_action"])
def test_a_refund_stripe_can_not_send_is_a_case(shop, plan, caplog, status):
    order, refund = plan()
    shop.stripe.refund_status = status
    assert refunds.run(refund["id"]) == "failed"
    [case] = contracts.cases()
    assert (case["needs"], case["order_id"]) == ("refund_failed", order["id"])
    assert case["numbers"]["refund_id"] == refund["id"]
    assert any(refund["id"] in r.message for r in caplog.records)
    assert "user_a" not in caplog.text and "lena" not in caplog.text


def test_a_key_without_the_right_is_a_case_and_can_be_repeated(shop, plan):
    order, refund = plan()
    shop.stripe.forbidden = {"/v1/refunds"}
    assert refunds.run(refund["id"]) == "failed"
    assert contracts.refund_get(refund["id"])["failure"] == "stripe_403"
    shop.stripe.forbidden = set()
    assert refunds.retry(refund["id"]) == "done"
    assert back(shop, order) == 2322


def test_a_failed_one_is_repeated_as_a_new_one(shop, plan):
    order, refund = plan()
    shop.stripe.refund_status = "failed"
    refunds.run(refund["id"])
    assert refunds.retry(refund["id"]) == "failed"
    assert len(contracts.cases()) == 2       # listed again
    shop.stripe.refund_status = "succeeded"
    assert refunds.retry(refund["id"]) == "done"
    assert len(shop.stripe.refunds) == 3 and back(shop, order) == 2322
    # What is done isn't sent again by the button.
    assert refunds.retry(refund["id"]) == "done"
    assert back(shop, order) == 2322


def test_an_invoice_without_a_payment_is_a_case(shop, plan):
    _, refund = plan()
    shop.stripe.payments.clear()
    assert refunds.run(refund["id"]) == "failed"
    assert contracts.cases()[0]["numbers"]["why"] == "no_payment"


# ── events ───────────────────────────────────────────────────────────


def test_it_fails_weeks_later(shop, plan, client):
    """The customer's card is gone: the bank sends the money back."""
    order, refund = plan()
    refunds.run(refund["id"])
    deliver(client, shop.stripe)
    assert contracts.refund_get(refund["id"])["state"] == "done"
    shop.stripe.move_refund(
        contracts.refund_get(refund["id"])["stripe_refund"], "failed")
    deliver(client, shop.stripe, twice=True)
    got = contracts.refund_get(refund["id"])
    assert (got["state"], got["failure"]) == ("failed",
                                              "expired_or_canceled_card")
    assert [c["needs"] for c in contracts.cases()] == ["refund_failed"]


def test_the_event_is_faster_than_the_answer(shop, plan, client):
    """refund.created arrives while our own call still waits."""
    order, refund = plan()
    shop.stripe.lose("POST /v1/refunds")
    assert refunds.run(refund["id"]) == "planned"
    deliver(client, shop.stripe)
    assert contracts.refund_get(refund["id"])["state"] == "done"
    assert len(posts(shop)) == 1


def test_an_event_that_can_not_be_read_comes_again(shop, plan, client):
    _, refund = plan()
    refunds.run(refund["id"])
    sent = shop.stripe.move_refund(
        contracts.refund_get(refund["id"])["stripe_refund"], "failed")
    shop.stripe.down = True
    assert post_event(client, "refund.failed", sent).status_code == 500
    assert contracts.refund_get(refund["id"])["state"] == "done"
    shop.stripe.down = False
    assert post_event(client, "refund.failed", sent).status_code == 200
    assert contracts.refund_get(refund["id"])["state"] == "failed"


def test_a_part_from_link_is_a_case(shop, add_contract, client):
    contract = add_contract()
    order = contracts.order_get(contract["order_id"])
    shop.stripe.link_refunds(order["invoice_id"], 500)
    deliver(client, shop.stripe, twice=True)
    [case] = contracts.cases()
    assert (case["needs"], case["order_id"], case["numbers"]) == (
        "foreign_refund", order["id"],
        {"amount": 500, "currency": "EUR", "paid": 2999})
    assert contracts.contract_get(contract["subscription_id"])["plan"] == "pro"


def test_a_whole_month_from_link_is_none(shop, add_contract, client):
    """That one ends the contract by itself."""
    contract = add_contract()
    order = contracts.order_get(contract["order_id"])
    shop.stripe.link_refunds(order["invoice_id"])
    deliver(client, shop.stripe)
    assert contracts.cases() == []
    assert contracts.contract_get(contract["subscription_id"])[
        "end_reason"] == "refunded"


def test_somebody_elses_payment_is_none_of_ours(shop, client):
    """Another product of the same Stripe account."""
    shop.stripe.sub("sub_other", customer="cus_9")
    inv = shop.stripe._bill(shop.stripe.subs["sub_other"],
                            "subscription_create")
    shop.stripe.events.clear()
    shop.stripe.link_refunds(inv["id"], 100)
    deliver(client, shop.stripe, only="refund.")
    assert contracts.cases() == []
