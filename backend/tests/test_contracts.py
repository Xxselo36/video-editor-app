"""The rows of orders, contracts, declarations, refunds and mails
(backend/contracts.py) and what billing.py does with them: who may move
them, and that a subscription grants nothing before its order was
unlocked. Runs on both databases."""
from __future__ import annotations

import threading
import time

import pytest

from backend import (accounts, billing, contract_loop, contracts, db, pg,
                     refunds)
from conftest import PRICES, add_sub
from fakes import deliver, open_order, post_event

NOW = 1_797_300_000.0        # 2026-12-15, seconds that are whole


def everybody(fn, n: int = 8) -> list:
    """fn(i) in n threads at once; what they returned."""
    out: list = [None] * n
    gate = threading.Barrier(n)

    def run(i):
        gate.wait()
        out[i] = fn(i)
    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


# ── the tables ───────────────────────────────────────────────────────


def test_both_databases_know_the_same_columns():
    for table, columns in contracts.COLUMNS.items():
        assert pg.COLUMNS[table] == columns, table
        assert table in pg.TABLES
        stored = {r["name"] for r in accounts._read(
            f"PRAGMA table_info({table})")} if db.active() == "sqlite" else {
            r["column_name"] for r in accounts._read(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = ?", (table,))}
        assert stored == set(columns), table


def test_a_row_comes_back_as_it_went_in(auth_on):
    """Times to the second, booleans, and the page letter by letter: it is
    the proof of what the customer saw."""
    order = open_order(at=NOW, session_over=False, effective_at=NOW + 5,
                       checkout_session="cs_1", credit=0)
    got = contracts.order_get(order["id"])
    assert got == order
    assert got["ordered_at"] == NOW and got["pay_until"] == NOW + 86400
    assert got["session_over"] is False and got["test_mode"] is False
    assert got["texts"]["box"]["prices"] == ["29,99 € im Monat, inkl. MwSt."]
    assert got["texts"]["button"] == "Zahlungspflichtig bestellen"
    assert set(got["ticks"]) == {"start_now", "exports", "deletion"}
    assert set(got) == set(contracts.COLUMNS["orders"])


def test_unknown_fields_are_a_mistake(auth_on):
    order = open_order()
    with pytest.raises(KeyError):
        contracts.order_note(order["id"], colour="red")
    with pytest.raises(ValueError):
        contracts.order_note(order["id"], state="paid")
    with pytest.raises(ValueError):
        contracts.order_move(order["id"], "open", "won")
    with pytest.raises(ValueError):
        contracts.contract_note("sub_1", plan="studio")


# ── one order at a time ──────────────────────────────────────────────


def test_two_tabs_make_one_order(auth_on):
    """Eight clicks at the same moment, each with its own token: one row
    wins, the others get None and read it."""
    def click(i):
        return contracts.order_add({
            "user_id": "user_a", "kind": "new", "plan": "pro",
            "amount": 2999, "currency": "EUR", "due": 2999,
            "token": f"tab-{i}", "texts": {}, "texts_version": "v",
            "ticks": {}, "ordered_at": NOW, "pay_until": NOW + 86400})
    got = [o for o in everybody(click) if o is not None]
    assert len(got) == 1
    assert [o["id"] for o in contracts.orders_of("user_a")] == [got[0]["id"]]
    assert contracts.order_pending("user_a")["id"] == got[0]["id"]


def test_a_double_tap_finds_its_order(auth_on):
    order = open_order(token="the-same-page")
    contracts.order_move(order["id"], "open", "closed", end_reason="unpaid")
    # The place is free again, the token isn't.
    row = {"user_id": "user_a", "kind": "new", "plan": "pro",
           "amount": 2999, "currency": "EUR", "due": 2999, "texts": {},
           "texts_version": "v", "ticks": {}, "ordered_at": NOW}
    assert contracts.order_add({**row, "token": "the-same-page"}) is None
    assert contracts.order_by_token("user_a", "the-same-page")["id"] == \
        order["id"]
    assert contracts.order_add({**row, "token": "another"}) is not None
    # Somebody else's page may have the same one.
    assert contracts.order_add({**row, "user_id": "user_b",
                                "token": "another"}) is not None


def test_only_one_moves_an_order(auth_on):
    order = open_order()
    moved = [o for o in everybody(lambda i: contracts.order_move(
        order["id"], "open", "paid", paid_at=NOW + i)) if o]
    assert len(moved) == 1
    # Back is no way: the state it is in isn't the one that was named.
    assert contracts.order_move(order["id"], "open", "closed") is None
    assert contracts.order_get(order["id"])["state"] == "paid"


def test_what_the_loop_looks_at(auth_on):
    first = open_order("user_a", next_at=NOW - 100)
    second = open_order("user_b", next_at=NOW - 200)
    open_order("user_c", next_at=NOW + 100)
    change = open_order("user_d", kind="upgrade", next_at=NOW - 50)
    due = contracts.orders_due(NOW, ("new",))
    assert [o["id"] for o in due] == [second["id"], first["id"]]
    assert [o["id"] for o in contracts.orders_due(
        NOW, ("upgrade", "downgrade"))] == [change["id"]]
    # Nobody looks at an order that is settled.
    contracts.order_move(first["id"], "open", "closed", end_reason="unpaid")
    assert [o["id"] for o in contracts.orders_due(NOW, ("new",))] == [
        second["id"]]


def test_a_sandbox_key_sees_its_own_orders(auth_on, monkeypatch):
    live = open_order()
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    assert contracts.order_pending("user_a") is None
    sandbox = open_order()
    assert sandbox["test_mode"] is True
    assert [o["id"] for o in contracts.orders_of("user_a")] == [sandbox["id"]]
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_dummy")
    assert contracts.order_pending("user_a")["id"] == live["id"]


# ── nothing is granted before the notice ─────────────────────────────


def plan_of(user_id: str = "user_a") -> str | None:
    ent = accounts.entitlement(user_id)
    return ent.plan if ent else None


def test_a_paid_subscription_grants_nothing_yet(client, shop):
    """Stripe has the money, whatever event comes first: the account has no
    plan until its order is unlocked."""
    order = open_order(at=time.time())
    sub = shop.stripe.sub("sub_paid", user="user_a",
                          created=int(time.time()))
    sub["metadata"]["order"] = order["id"]
    inv = shop.stripe._bill(sub, "subscription_create")
    for etype, obj in (("invoice.paid", inv),
                       ("customer.subscription.created", sub)):
        assert post_event(client, etype, obj).json()["applied"] is True
        contract = contracts.contract_get("sub_paid")
        assert contract["order_id"] == order["id"]
        assert contract["plan"] is None and plan_of() is None
        assert accounts.get_subscription("sub_paid")["status"] == "active"
    # The month is known already, the subscription noted on the order.
    assert contract["period_start"] == sub["created"]
    assert contracts.order_get(order["id"])["subscription_id"] == "sub_paid"


def test_the_unlocking_grants_the_ordered_plan(shop, add_contract):
    row = add_contract(notice=False)
    assert plan_of() is None
    paid = contracts.order_get(row["order_id"])
    with_notice = accounts._tx(lambda conn: contracts.notice_tx(
        conn, paid["id"], time.time(), "mail"))
    assert with_notice is True and plan_of() is None    # still not started
    accounts._tx(lambda conn: contracts.grant_tx(
        conn, row["subscription_id"], paid, at=time.time()))
    assert plan_of() == "pro"
    ent = accounts.entitlement("user_a")
    assert accounts.period_for(ent) == (row["period_start"],
                                        row["period_end"])


def test_events_and_the_unlocking_at_once(shop, add_contract):
    """Stripe's copy is stored by some workers while others move the order
    and its contract: nobody waits for somebody who waits for them (the
    order of the locks), one unlocks, and the plan is there."""
    row = add_contract(unlocked=False)
    order_id, sub_id = row["order_id"], row["subscription_id"]
    sub = shop.stripe.subs[sub_id]

    def work(i):
        if i % 2:
            return billing.store_subscription(sub, "user_a", time.time())

        def _do(conn):
            contracts.lock_tx(conn, user_id="user_a", sub_id=sub_id)
            got = contracts.order_move(order_id, "paid", "done", conn=conn,
                                       active_at=time.time())
            return got and contracts.grant_tx(conn, sub_id, got,
                                              at=time.time())
        return accounts._tx(_do)
    got = everybody(work, 12)
    assert sum(isinstance(r, dict) for r in got) == 1
    assert plan_of() == "pro"


def test_the_first_notice_counts(auth_on):
    order = open_order()

    def note(at, how):
        return accounts._tx(lambda conn: contracts.notice_tx(
            conn, order["id"], at, how))
    assert note(NOW, "pdf") is True
    assert note(NOW + 60, "mail") is False
    got = contracts.order_get(order["id"])
    assert (got["notice_at"], got["notice_how"]) == (NOW, "pdf")


def test_a_subscription_without_an_order_counts_as_before(shop):
    add_sub("sub_old", plan="starter")
    assert contracts.contract_get("sub_old") is None
    assert plan_of() == "starter"


def test_an_order_we_do_not_have(client, shop):
    """A restored backup, or an order of somebody else named in the
    metadata: the subscription grants nothing, and the owner sees it
    once."""
    other = open_order("user_b")
    for sid, order_id in (("sub_x", "o_gone"), ("sub_y", other["id"])):
        sub = shop.stripe.sub(sid, user="user_a")
        sub["metadata"]["order"] = order_id
        for _ in range(2):
            billing.store_subscription(sub, "user_a", time.time())
        assert contracts.contract_get(sid)["plan"] is None
    assert plan_of() is None
    assert [c["needs"] for c in contracts.cases()] == ["order_lost"] * 2
    assert contracts.order_get(other["id"])["subscription_id"] is None


# ── the paid month ───────────────────────────────────────────────────


def month(sub_id: str) -> tuple:
    c = contracts.contract_get(sub_id)
    return c["period_start"], c["period_end"]


def test_a_renewal_moves_the_month_once(client, shop, add_contract, clock):
    row = add_contract()
    sub_id = row["subscription_id"]
    clock.set(row["period_end"] + 60)
    shop.stripe.renew(sub_id)
    deliver(client, shop.stripe, twice=True)
    assert month(sub_id) == (row["period_end"], accounts.add_months(
        row["period_start"], 2))
    # The event of the first month again, weeks late: nothing moves back.
    first = shop.stripe.invoices[sub_id][-1]
    post_event(client, "invoice.paid", first, "evt_late")
    assert month(sub_id)[0] == row["period_end"]


def test_an_unpaid_renewal_does_not_move_it(client, shop, add_contract,
                                            clock):
    row = add_contract()
    clock.set(row["period_end"] + 60)
    shop.stripe.renew(row["subscription_id"], paid=False)
    deliver(client, shop.stripe)
    assert month(row["subscription_id"]) == (row["period_start"],
                                             row["period_end"])


def test_the_month_moves_although_the_event_is_lost(shop, add_contract,
                                                    clock):
    """The hourly check reads the invoices when a month is over."""
    row = add_contract()
    clock.set(row["period_end"] + 7200)
    shop.stripe.renew(row["subscription_id"])
    billing.reconcile()
    assert month(row["subscription_id"])[0] == row["period_end"]


def test_a_smaller_plan_starts_with_the_month_that_was_paid(
        client, shop, add_contract, clock):
    row = add_contract(plan="pro")
    sub_id = row["subscription_id"]
    booked = open_order(kind="downgrade", plan="starter", from_plan="pro",
                        subscription_id=sub_id, state="booked",
                        effective_at=row["period_end"])
    billing._stripe_request("POST", f"/v1/subscriptions/{sub_id}", {
        "items": [{"id": f"si_{sub_id}", "price": PRICES["starter"]}],
        "proration_behavior": "none"})
    deliver(client, shop.stripe)
    assert plan_of() == "pro"             # what was paid for goes on
    clock.set(row["period_end"] + 60)
    shop.stripe.renew(sub_id)
    deliver(client, shop.stripe)
    assert plan_of() == "starter"
    assert contracts.contract_get(sub_id)["amount"] == 1199
    done = contracts.order_get(booked["id"])
    assert done["state"] == "done" and done["active_at"] == clock.now


def test_a_waiting_credit_counts_in_the_next_month(shop, add_contract):
    row = add_contract()
    contracts.credit_add("user_a", 600, period="next", reason="outage",
                         created_by="owner")
    contracts.credit_add("user_a", 60, period="now", reason="outage",
                         created_by="owner")

    def counted(since):
        return accounts._tx(lambda conn: contracts.credit_seconds_tx(
            conn, "user_a", since))
    assert counted(row["period_start"]) == 60
    accounts._tx(lambda conn: contracts.paid_month_tx(
        conn, row["subscription_id"], reason="subscription_cycle",
        start=row["period_end"], plan="pro"))
    assert counted(row["period_end"]) == 600


# ── the end ──────────────────────────────────────────────────────────


def end(sub_id: str, reason: str, at: float | None = None):
    return accounts._tx(lambda conn: contracts.end_tx(
        conn, sub_id, at=at or time.time(), reason=reason))


def test_an_ended_contract_grants_nothing_whatever_stripe_says(
        client, shop, add_contract):
    row = add_contract()
    assert end(row["subscription_id"], "withdrawn")["plan"] is None
    assert plan_of() is None
    # Stripe still calls it active, and a renewal comes in.
    shop.stripe.renew(row["subscription_id"])
    deliver(client, shop.stripe, only="customer.subscription")
    assert accounts.get_subscription(row["subscription_id"])[
        "status"] == "active"
    assert plan_of() is None
    order = contracts.order_get(row["order_id"])
    assert (order["state"], order["end_reason"]) == ("closed", "withdrawn")
    # The first reason stays.
    assert end(row["subscription_id"], "stripe") is None
    assert contracts.contract_get(row["subscription_id"])[
        "end_reason"] == "withdrawn"


@pytest.mark.parametrize("reason,back", [
    ("cancelled", 2999), ("withdrawn", 2999), ("refunded", 0)])
def test_a_month_paid_after_the_end_goes_back(client, shop, add_contract,
                                              clock, reason, back):
    """The payment was on its way when the contract ended."""
    row = add_contract()
    clock.set(row["period_end"] + 600)
    inv = shop.stripe.renew(row["subscription_id"])
    end(row["subscription_id"], reason)
    deliver(client, shop.stripe, twice=True)
    assert sum(r["amount"] for r in shop.stripe.refunds.values()) == back
    assert all(shop.stripe.payments[r["payment_intent"]] == inv["id"]
               for r in shop.stripe.refunds.values())


def test_a_month_that_was_used_is_kept(client, shop, add_contract, clock):
    """Its event only comes after the contract has ended with it."""
    row = add_contract()
    clock.set(row["period_end"] + 60)
    shop.stripe.renew(row["subscription_id"])
    late, shop.stripe.events = shop.stripe.events, []
    sub = shop.stripe.subs[row["subscription_id"]]
    sub["cancel_at_period_end"] = True
    clock.set(sub["items"]["data"][0]["current_period_end"] + 60)
    shop.stripe.renew(row["subscription_id"])
    deliver(client, shop.stripe)
    assert contracts.contract_get(row["subscription_id"])["ended_at"]
    shop.stripe.events = late
    deliver(client, shop.stripe)
    assert shop.stripe.refunds == {} and contracts.cases() == []


def test_the_list_shows_what_matters_first(shop, clock):
    """Hundreds of declarations that fit nobody hide nothing."""
    def stranger(n):
        accounts._tx(lambda conn: contracts.declaration_add_tx(conn, {
            "kind": "cancel", "via": "web", "needs": "no_contract",
            "dedupe_key": f"s{n}", "received_at": clock.now - 5000 + n}))
    for n in range(210):
        stranger(n)
    contracts.case_add("refund_failed", key="x")
    rows = contracts.cases()
    assert len(rows) == 200 and rows[0]["needs"] == "refund_failed"
    assert contracts.cases(False, since=0)[0]["needs"] == "refund_failed"
    assert contracts.cases_count() == {
        "open": 1, "oldest_at": clock.now, "strangers": 210}
    assert [c["needs"] for c in contracts.cases_unnoticed(False)] == [
        "refund_failed"]


def test_a_declared_end_holds_before_stripe_has_it(shop, add_contract,
                                                   clock):
    row = add_contract()
    accounts._tx(lambda conn: contracts.ending_tx(
        conn, row["subscription_id"], row["period_end"]))
    assert plan_of() == "pro"
    clock.set(row["period_end"] + 1)
    assert plan_of() is None
    # Charged all the same: the month doesn't move, the money goes back.
    moved = accounts._tx(lambda conn: contracts.paid_month_tx(
        conn, row["subscription_id"], reason="subscription_cycle",
        start=row["period_end"], plan="pro"))
    assert moved == "after_end"
    assert month(row["subscription_id"])[0] == row["period_start"]


def test_an_earlier_end_is_not_put_off(shop, add_contract):
    row = add_contract()
    for at, stands in ((NOW + 9e6, NOW + 9e6), (NOW + 5e6, NOW + 5e6),
                       (NOW + 7e6, NOW + 5e6)):
        accounts._tx(lambda conn: contracts.ending_tx(
            conn, row["subscription_id"], at))
        assert contracts.contract_get(row["subscription_id"])[
            "ends_at"] == stands


def test_a_cancellation_taken_back_in_the_portal(shop, add_contract, clock):
    """Stripe says no end any more: ours is cleared, but only by a copy that
    was read after Stripe had it."""
    row = add_contract()
    sid = row["subscription_id"]
    accounts._tx(lambda conn: contracts.ending_tx(conn, sid,
                                                  row["period_end"]))
    # A copy read before our own call reached Stripe: it says nothing yet.
    billing.store_subscription(shop.stripe.subs[sid], "user_a", clock.now)
    assert contracts.contract_get(sid)["ends_at"] == row["period_end"]
    clock.forward(5)
    billing.end_at(sid, None, "cleo-test-1")
    ending = contracts.contract_get(sid)
    assert ending["ends_at"] == row["period_end"]
    assert ending["ends_confirmed_at"] is not None
    clock.forward(3600)
    shop.stripe.subs[sid].update(cancel_at=None, cancel_at_period_end=False)
    billing.store_subscription(shop.stripe.subs[sid], "user_a", clock.now)
    assert contracts.contract_get(sid)["ends_at"] is None


def test_an_end_set_in_the_portal_is_noted(client, shop, add_contract):
    row = add_contract()
    sub = shop.stripe.subs[row["subscription_id"]]
    sub.update(cancel_at_period_end=True, cancel_at=int(row["period_end"]))
    post_event(client, "customer.subscription.updated", sub)
    got = contracts.contract_get(row["subscription_id"])
    assert got["ends_at"] == row["period_end"]
    assert got["ends_confirmed_at"] is not None


def test_a_full_refund_ends_it(client, shop, add_contract):
    """Link's support gave everything back: over, for that reason, with its
    order."""
    row = add_contract()
    order = contracts.order_get(row["order_id"])
    shop.stripe.link_refunds(order["invoice_id"])
    deliver(client, shop.stripe, only="charge.")
    got = contracts.contract_get(row["subscription_id"])
    assert got["plan"] is None and got["end_reason"] == "refunded"
    assert contracts.order_get(order["id"])["end_reason"] == "refunded"
    assert shop.stripe.subs[row["subscription_id"]]["status"] == "canceled"
    assert contracts.last_undone("user_a") == got["ended_at"]


def test_a_change_falls_away_with_its_contract(shop, add_contract):
    row = add_contract()
    booked = open_order(kind="downgrade", plan="starter", state="booked",
                        subscription_id=row["subscription_id"])
    waiting = open_order(kind="upgrade", plan="studio",
                         subscription_id=row["subscription_id"])
    end(row["subscription_id"], "stripe")
    for order in (booked, waiting):
        got = contracts.order_get(order["id"])
        assert (got["state"], got["end_reason"]) == ("closed",
                                                     "contract_over")
    # The founding order was carried out: it stays done.
    assert contracts.order_get(row["order_id"])["state"] == "done"
    assert contracts.last_undone("user_a") is None


@pytest.mark.parametrize("reason", ["stripe", "cancelled", "owner",
                                    "account_deleted"])
def test_paid_but_over_before_it_started(shop, add_contract, reason):
    """Nobody stays between two chairs: the order is closed (they can order
    again), and the money that came in for nothing goes back by itself."""
    row = add_contract(notice=False)
    contracts.case_add("not_unlocked", key=row["order_id"],
                       order_id=row["order_id"])
    end(row["subscription_id"], reason)
    assert contracts.order_pending("user_a") is None
    contract_loop.run_once()
    got = contracts.order_get(row["order_id"])
    assert (got["end_reason"], got["session_over"]) == ("not_started", True)
    assert [r["amount"] for r in shop.stripe.refunds.values()] == [2999]
    sub = shop.stripe.subs[row["subscription_id"]]
    assert sub["status"] == "canceled"
    assert contracts.cases() == []
    contract_loop.run_once()
    assert len(shop.stripe.refunds) == 1


@pytest.mark.parametrize("reason,why", [("stripe", "contract_over"),
                                        ("refunded", "refunded")])
def test_over_before_we_knew_it_was_paid(shop, reason, why):
    """The subscription ended before the event of its checkout came in: the
    order can't start any more, and the loop looks after its money."""
    order = open_order(at=time.time())
    sub = shop.stripe.sub("sub_1", user="user_a", created=int(time.time()))
    sub["metadata"]["order"] = order["id"]
    billing.store_subscription(sub, "user_a", time.time())
    end("sub_1", reason)
    got = contracts.order_get(order["id"])
    assert (got["state"], got["end_reason"], got["paid_at"]) == (
        "closed", why, None)
    assert [o["id"] for o in contracts.orders_due(time.time())] == [
        order["id"]]
    assert contracts.cases() == []


def test_a_change_that_was_paid_but_not_started(shop, add_contract):
    row = add_contract()
    up = open_order(kind="upgrade", plan="studio", state="paid",
                    subscription_id=row["subscription_id"])
    end(row["subscription_id"], "stripe")
    got = contracts.order_get(up["id"])
    assert got["end_reason"] == "not_started" and not got["session_over"]
    # Both are the loop's now: its money goes back, and of the contract that
    # is over no invoice stays open (orders.nothing_to_pay).
    assert {o["id"] for o in contracts.orders_due(time.time())} == {
        up["id"], row["order_id"]}
    assert contracts.cases() == []


def test_grant_refuses_a_contract_that_is_over(shop, add_contract):
    row = add_contract(notice=False)
    order = contracts.order_get(row["order_id"])
    end(row["subscription_id"], "withdrawn")
    assert accounts._tx(lambda conn: contracts.grant_tx(
        conn, row["subscription_id"], order, at=time.time())) is None
    assert plan_of() is None


# ── declarations, refunds, mails ─────────────────────────────────────


def test_a_double_tap_is_one_declaration(auth_on):
    def tap(i):
        return accounts._tx(lambda conn: contracts.declaration_add_tx(conn, {
            "kind": "cancel", "via": "web", "name": f"tap {i}",
            "dedupe_key": "the same one"}))
    got = everybody(tap)
    assert sum(fresh for _, fresh in got) == 1
    assert len({row["id"] for row, _ in got}) == 1


def test_a_case_is_listed_once(auth_on):
    assert contracts.case_add("refund_failed", key="r_1", user_id="user_a",
                              numbers={"back": 2322}, now=NOW)
    assert not contracts.case_add("refund_failed", key="r_1")
    assert contracts.case_add("refund_failed", key="r_2", now=NOW + 1)
    first, second = contracts.cases()
    assert first["numbers"] == {"back": 2322} and first["kind"] == "case"
    contracts.declaration_note(first["id"], handled_at=NOW + 2,
                               handled_by="owner")
    assert [c["id"] for c in contracts.cases()] == [second["id"]]
    # Dealt with is dealt with: the same event doesn't open it again.
    assert not contracts.case_add("refund_failed", key="r_1")
    assert len(contracts.cases(open_only=False)) == 2


def test_a_case_with_something_to_do(auth_on):
    assert contracts.case_add("charged_after_end", key="in_1", now=NOW,
                              todo=True)
    case = contracts.case_get("charged_after_end", "in_1")
    assert (case["state"], case["next_at"]) == ("new", NOW)
    assert [d["id"] for d in contracts.declarations_due(NOW)] == [case["id"]]
    contracts.case_add("mail_failed", key="m_1", now=NOW)
    assert contracts.case_get("mail_failed", "m_1")["state"] == "applied"
    assert len(contracts.declarations_due(NOW)) == 1
    assert contracts.case_get("mail_failed", "m_2") is None


def plan_refund(order, amount=2322, **changes):
    return accounts._tx(lambda conn: refunds.plan_tx(conn, **{
        "order": order, "amount": amount, "reason": "withdrawal",
        "declaration_id": "d_1", **changes}))


def test_a_refund_is_planned_once_and_never_above_the_payment(
        shop, add_contract):
    order = contracts.order_get(add_contract()["order_id"])
    got = everybody(lambda i: plan_refund(order))
    assert len({r["id"] for r in got}) == 1
    assert len(contracts.refunds_of(order["id"])) == 1
    assert (got[0]["amount"], got[0]["currency"], got[0]["state"]) == (
        2322, "EUR", "planned")
    too_much = plan_refund(order, 99999, declaration_id="d_2")
    assert too_much["amount"] == order["paid_amount"] == 2999
    assert plan_refund(order, 0, declaration_id="d_3") is None
    with pytest.raises(ValueError):
        plan_refund(order, reason="because")
    # A renewal of the same contract is another invoice.
    renewal = plan_refund(order, 2999, reason="after_end",
                          invoice_id="in_renewal")
    assert renewal["invoice_id"] == "in_renewal"


def test_a_refund_that_waits_is_not_due(shop, add_contract, monkeypatch):
    order = contracts.order_get(add_contract()["order_id"])
    waits = plan_refund(order, wait=True)
    assert waits["state"] == "waiting"
    assert contracts.refunds_due(time.time() + 1e6) == []
    monkeypatch.setattr(refunds, "run", lambda refund_id: "planned")
    refunds.release(waits["id"])
    assert contracts.refund_get(waits["id"])["state"] == "planned"
    assert [r["id"] for r in contracts.refunds_due(time.time())] == [
        waits["id"]]


def test_one_worker_takes_a_refund(shop, add_contract):
    order = contracts.order_get(add_contract()["order_id"])
    refund = plan_refund(order)
    now = time.time()
    got = [r for r in everybody(lambda i: contracts.refund_claim(
        refund["id"], now)) if r]
    assert len(got) == 1 and got[0]["tries"] == 1
    # Its process died: taken again once the lock is over, not before.
    assert contracts.refund_claim(refund["id"], now + 60) is None
    assert contracts.refund_claim(refund["id"], now + 121)["tries"] == 2


def test_a_document_is_kept_once(auth_on):
    first = contracts.document_put(b"%PDF one", "AGB.pdf")
    assert contracts.document_put(b"%PDF one", "AGB.pdf") == first
    assert contracts.document_put(b"%PDF two", "AGB.pdf") != first
    assert accounts._read("SELECT COUNT(*) AS n FROM documents")[0]["n"] == 2
    assert contracts.document_get(first)["filename"] == "AGB.pdf"


# ── the pause after a withdrawal, the end of the files ───────────────


def test_what_counts_as_undone(shop, add_contract):
    assert contracts.last_undone("user_a") is None
    row = add_contract()
    # Withdrawn before it was paid: no harm done.
    never = open_order("user_b")
    contracts.order_move(never["id"], "open", "closed",
                         end_reason="withdrawn")
    assert contracts.last_undone("user_b") is None
    # A bigger plan that had started, withdrawn: that counts.
    up = open_order(kind="upgrade", plan="studio", state="done",
                    active_at=NOW, subscription_id=row["subscription_id"])
    contracts.order_move(up["id"], "done", "closed", ended_at=NOW + 50,
                         end_reason="withdrawn")
    assert contracts.last_undone("user_a") == NOW + 50


def test_ended_contracts_wait_for_their_files_date(shop, add_contract):
    row = add_contract()
    assert contracts.contracts_ended() == []
    end(row["subscription_id"], "stripe", at=NOW)
    assert [c["subscription_id"] for c in contracts.contracts_ended()] == [
        row["subscription_id"]]
    contracts.contract_note(row["subscription_id"],
                            files_until=NOW + 30 * 86400)
    assert contracts.contracts_ended() == []


# ── what billing.py asks of Stripe ───────────────────────────────────


def test_ending_now_is_safe_to_repeat(shop, add_contract):
    row = add_contract()
    sid = row["subscription_id"]
    shop.stripe.lose(f"/v1/subscriptions/{sid}")
    with pytest.raises(billing.BillingProviderError) as e:
        billing.end_now(sid, "withdrawn")
    assert e.value.outage and plan_of() == "pro"
    billing.end_now(sid, "withdrawn")       # "already canceled": read it
    billing.end_now(sid, "withdrawn")
    assert accounts.get_subscription(sid)["status"] == "expired"
    assert contracts.contract_get(sid)["end_reason"] == "withdrawn"
    assert plan_of() is None


def test_ending_one_stripe_no_longer_knows(shop, add_contract):
    row = add_contract()
    del shop.stripe.subs[row["subscription_id"]]
    billing.end_now(row["subscription_id"], "withdrawn")
    assert plan_of() is None


def test_ending_does_not_believe_a_refusal(shop, add_contract):
    """Stripe says no and the subscription still runs: that is no end."""
    row = add_contract()
    shop.stripe.fail(f"/v1/subscriptions/{row['subscription_id']}", 400)
    with pytest.raises(billing.BillingProviderError):
        billing.end_now(row["subscription_id"], "withdrawn")
    assert plan_of() == "pro"


def test_an_end_in_a_later_month_is_a_months_end(shop, add_contract, clock):
    """cancel_at exactly where a month ends, or Stripe would bill a broken
    one."""
    from datetime import date, datetime, timezone
    from backend import contract_math
    clock.set(datetime(2027, 1, 31, 9, tzinfo=timezone.utc).timestamp())
    row = add_contract()
    sid = row["subscription_id"]
    clock.set(row["period_end"] + 60)
    shop.stripe.renew(sid)
    billing.store_subscription(shop.stripe.subs[sid], "user_a", clock.now)
    anchor = billing.cycle_anchor(sid)
    assert anchor == row["period_start"]
    item = shop.stripe.subs[sid]["items"]["data"][0]
    at = contract_math.month_end(item["current_period_start"],
                                 item["current_period_end"],
                                 date(2027, 5, 1), anchor)
    assert datetime.fromtimestamp(at, timezone.utc).isoformat() == (
        "2027-05-31T09:00:00+00:00")
    billing.end_at(sid, at, "cleo-cancel-d_1-1")
    assert shop.stripe.subs[sid]["cancel_at"] == at
    assert contracts.contract_get(sid)["ends_at"] == at
    assert billing.cycle_anchor("sub_unknown") is None


def test_the_payment_of_an_invoice(shop, add_contract):
    order = contracts.order_get(add_contract()["order_id"])
    pay = billing.invoice_payment(order["invoice_id"])
    assert (pay.amount, pay.currency) == (2999, "EUR")
    assert pay.payment_intent.startswith("pi_")
    assert billing.invoice_payment("in_unknown") is None


@pytest.mark.parametrize("changes,problem", [
    ({}, None), ({"tax_behavior": "exclusive"}, "price_tax"),
    ({"tax_behavior": "unspecified"}, "price_tax"),
    ({"currency": "usd"}, "price_currency"),
    ({"recurring": {"interval": "year"}}, "price_interval"),
    ({"recurring": {"interval": "month", "interval_count": 3}},
     "price_interval")])
def test_a_price_that_may_not_be_sold(shop, changes, problem):
    shop.stripe.sell(**changes)
    assert billing.price_problem("pro") == problem


def test_a_price_we_do_not_know(shop, monkeypatch):
    shop.stripe.prices.clear()
    assert billing.price_problem("pro") == "price_unknown"
    monkeypatch.delenv("STRIPE_PRICE_PRO")
    assert billing.price_problem("pro") == "price_missing"
