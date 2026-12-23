"""Whoever has paid has what they paid for, or the money back, by itself and
whatever got lost on the way: Stripe's word about a payment, the contract
mail, the owner's attention. And nobody is told that they haven't paid when
they have.

Every part is real, as in test_selling_flow.py. The money is asked of the
fake Stripe, never of our own rows.
"""
from __future__ import annotations

import pytest

from backend import accounts, contracts, declarations
from test_selling_edges import lena, month_over, needs, stranger, sub_of  # noqa: F401
from test_selling_flow import ADMIN, MAIL

FEB_15 = "2027-02-15T09:12:00Z"
MAR_15 = "2027-03-15T09:12:00Z"
FAILED = "nicht geklappt"           # "Die letzte Zahlung hat nicht geklappt"


# ── an overdue month, paid a moment ago ──────────────────────────────


def overdue(lena, *, paid=True):  # noqa: F811
    """The renewal of 15 January failed. `paid`: the customer has just made
    up for it on Stripe's page, and we don't know."""
    lena.buy()
    inv = month_over(lena, paid=False)
    assert lena.me()["contract"]["status"] == "unpaid"
    if paid:
        lena.clock.forward(120)
        lena.stripe.pay_invoice(inv["id"])
    return inv


@pytest.fixture(params=["later", "never"])
def told(request, lena):  # noqa: F811
    """When Stripe's word about it reaches us: right after what happens in
    between, or never. told() ends the wait."""
    def _tell():
        if request.param == "never":
            lena.stripe.events.clear()
        lena.events()
    return _tell


def test_paid_and_cancelled_before_we_heard_of_it(lena, told):  # noqa: F811
    overdue(lena)
    told_before = list(lena.stripe.events)
    lena.stripe.events.clear()
    effect = lena.say("cancel")
    lena.stripe.events[:0] = told_before
    told()
    assert (effect["code"], effect["ends_at"]) == ("ends", FEB_15)
    assert FAILED not in lena.mail.last().text
    assert "Bis dahin nutzt du alles" in lena.mail.last().text
    assert lena.plan() == "pro" and lena.money() == (5998, 0)
    assert sub_of(lena)["cancel_at_period_end"] is True
    lena.settled()
    month_over(lena)
    lena.loops()
    assert lena.plan() is None and lena.money() == (5998, 0)
    lena.settled()


def test_paid_and_withdrawn_too_late(lena, told):  # noqa: F811
    """The 14 days are over: we look at it. Until then nothing of what is
    paid may get lost."""
    overdue(lena)
    lena.stripe.events.clear()
    assert lena.say("withdraw")["code"] == "check"
    told()
    assert FAILED not in lena.mail.last().text
    assert lena.plan() == "pro" and lena.money() == (5998, 0)
    assert contracts.contract_of("user_a")["ended_at"] is None
    [row] = lena.cases()
    assert row["needs"] == "late"
    lena.clock.forward(days=3)
    [row] = lena.cases()
    # What the button gives back is counted in the month that is paid.
    assert (row["proposal"]["days"], row["proposal"]["back"]) == (3, 2709)


def test_cancelled_while_stripe_is_silent(lena):  # noqa: F811
    """Nobody can say then whether it is paid: the contract ends at once, and
    the month that was paid all the same goes back whole. The mail must be
    true either way."""
    overdue(lena)
    lena.stripe.events.clear()
    lena.stripe.down = True
    effect = lena.say("cancel")
    lena.stripe.down = False
    assert effect["ends_at"] == accounts.iso(lena.clock.now)
    assert "bekommst du dieses Geld ganz zurück" in lena.mail.last().text
    lena.loops()
    assert sub_of(lena)["status"] == "canceled" and lena.plan() is None
    assert lena.money() == (5998, 2999)
    lena.settled()


def test_an_overdue_month_that_nobody_paid(lena):  # noqa: F811
    """As before: over at once, nothing is owed and nothing can be paid any
    more."""
    inv = overdue(lena, paid=False)
    effect = lena.say("cancel")
    assert effect["ends_at"] == accounts.iso(lena.clock.now)
    assert FAILED in lena.mail.last().text
    assert inv["status"] == "void" and lena.money() == (2999, 0)
    lena.settled()


def test_a_letter_from_before_the_month_that_failed(lena):  # noqa: F811
    """It arrived on 10 January, is entered on the 20th, and the renewal of
    the 15th failed in between: that month is nobody's to pay."""
    lena.buy()
    inv = month_over(lena, 5 * 86400, paid=False)
    r = lena.client.post("/admin/contracts/enter", headers=ADMIN, json={
        "kind": "cancel", "name": "Lena Beispiel", "email": MAIL,
        "received_on": "2027-01-10", "lang": "de"})
    assert r.status_code == 200, r.text
    lena.events()
    assert contracts.contract_get(sub_of(lena)["id"])["ended_at"]
    assert inv["status"] == "void" and lena.money() == (2999, 0)
    assert lena.plan() is None
    lena.settled()


# ── the same mistake elsewhere ───────────────────────────────────────


def test_the_account_knows_it_when_somebody_looks(lena):  # noqa: F811
    """The event got lost. Back from Stripe's page the account must not say
    for an hour that the payment is still open."""
    overdue(lena)
    lena.stripe.events.clear()
    me = lena.me()
    assert (me["contract"]["status"], me["plan"]) == ("active", "pro")
    assert me["contract"]["next_payment_at"] == FEB_15
    assert me["minutes"]["remaining"] == 240


def test_looking_every_second_does_not_ask_stripe_every_second(lena):  # noqa: F811
    overdue(lena, paid=False)
    lena.clock.forward(60)
    lena.stripe.calls.clear()
    for _ in range(10):
        assert lena.me()["contract"]["status"] == "unpaid"
    assert len(lena.stripe.calls) <= 2
    lena.clock.forward(60)
    lena.me()
    assert 0 < len(lena.stripe.calls) <= 4


def test_a_change_of_plan_after_paying_an_overdue_month(lena, told):  # noqa: F811
    overdue(lena)
    lena.stripe.events.clear()
    lena.get("/billing/change?plan=studio")
    told()
    order = lena.change("studio")["order"]
    assert order["state"] == "done" and lena.plan() == "studio"
    # The month that was just paid counts towards it.
    assert order["due"] < 6999 - 2900


def test_a_stranger_cancels_a_month_that_is_paid(lena, told):  # noqa: F811
    """Signed out nothing is asked of Stripe before the answer. The month
    that was paid stays the customer's."""
    overdue(lena)
    before = list(lena.stripe.events)
    lena.stripe.events.clear()
    stranger(lena, "cancel")
    lena.stripe.events[:0] = before
    told()
    lena.loops()
    assert lena.plan() == "pro" and lena.money() == (5998, 0)
    assert sub_of(lena)["cancel_at_period_end"] is True


def test_the_owner_sees_the_month_that_was_paid(lena):  # noqa: F811
    """Cancelled signed out while the renewal was open. By the time the
    owner looks it is paid, and its event got lost: the button gives a
    whole month back, and the row has to say so."""
    overdue(lena, paid=False)
    stranger(lena, "cancel")
    [inv] = [i for i in lena.stripe.invoices[sub_of(lena)["id"]]
             if i["status"] == "open"]
    lena.stripe.pay_invoice(inv["id"])
    lena.stripe.events.clear()
    lena.clock.forward(days=1)
    [row] = lena.cases()
    assert (row["needs"], row["proposal"]["back"]) == ("signed_out", 2999)
    lena.act("signed_out", "end_now", amount=row["proposal"]["back"])
    lena.loops()
    assert lena.money() == (5998, 2999) and lena.plan() is None
    lena.settled()


def test_a_late_withdrawal_and_a_month_paid_since(lena):  # noqa: F811
    """Withdrawn too late, then the renewal was paid and its event got lost.
    "Withdraw after all" counts in the first month and would keep the second
    one: the button that ends the month that runs has to stand there."""
    lena.buy()
    lena.clock.forward(days=20)
    assert lena.say("withdraw")["code"] == "check"
    lena.clock.set(sub_of(lena)["items"]["data"][0]["current_period_end"]
                   + 600)
    # (It should have ended then; somebody took that back in the portal.)
    sub_of(lena).update(cancel_at=None, cancel_at_period_end=False)
    lena.stripe.renew(sub_of(lena)["id"])
    lena.stripe.events.clear()
    contracts.contract_note(sub_of(lena)["id"], ends_at=None,
                            ends_confirmed_at=None)
    [old] = contracts.cases()
    r = lena.client.post("/admin/contracts/act", headers=ADMIN, json={
        "id": old["id"], "action": "withdraw_now"})     # a page from before
    assert r.status_code == 400, r.text
    [row] = lena.cases()
    assert row["actions"] == ["end_now", "dismiss"]
    lena.act("late", "end_now", amount=row["proposal"]["back"])
    lena.loops()
    paid, back = lena.money()
    assert paid == 5998 and back >= 2900 and lena.plan() is None


def test_a_change_is_not_undone_past_a_month_that_was_paid(lena):  # noqa: F811
    """A change withdrawn in time waits on the owner's list until the bigger
    plan has renewed, and that event got lost. The button would put the old
    plan back on top of a paid month: that is for the owner to settle."""
    lena.buy("starter")
    lena.clock.forward(days=3)
    order = lena.change("pro")["order"]["id"]
    lena.clock.forward(days=2)
    assert lena.say("withdraw", order=order)["code"] == "check"
    month_over(lena, 1200)
    lena.stripe.events.clear()
    contracts.contract_note(sub_of(lena)["id"],
                            period_start=contracts.order_get(order)[
                                "effective_at"],
                            period_end=lena.clock.now - 1200)
    lena.act("change_withdrawn", "undo_change", 409)
    assert lena.plan() == "pro"
    assert contracts.order_get(order)["state"] == "done"
