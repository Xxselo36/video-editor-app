"""Whoever has paid has what they paid for, or the money back, by itself and
whatever got lost on the way: Stripe's word about a payment, the contract
mail, the owner's attention. And nobody is told that they haven't paid when
they have.

Every part is real, as in test_selling_flow.py. The money is asked of the
fake Stripe, never of our own rows.
"""
from __future__ import annotations

import json
import threading
import time

import pytest

from backend import (accounts, billing, contracts, gone_accounts, mailer,
                     orders, refunds)
from fakes import PRICES
from test_selling_edges import lena, month_over, needs, stranger, sub_of  # noqa: F401
from test_selling_flow import ADMIN, MAIL, at

FEB_15 = "2027-02-15T09:12:00Z"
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


def test_a_month_nobody_paid_ends_at_once_either_way(lena):  # noqa: F811
    """Whoever deletes their account then isn't told that the plan would run
    on if they cancelled it instead: it wouldn't."""
    from backend import account_deletion
    lena.buy()
    assert account_deletion.running_plan("user_a")["unpaid"] is False
    month_over(lena, paid=False)
    plan = account_deletion.running_plan("user_a")
    assert (plan["unpaid"], plan["ends_at"]) == (True, None)
    lena.say("cancel")
    lena.loops(1)
    assert lena.plan() is None
    assert account_deletion.running_plan("user_a") is None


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


# ── paid, and the contract mail doesn't get out ──────────────────────

NEVER = "Dein Tarif Pro konnte nicht starten, du bekommst dein Geld zurück"
# What the mail service can have against the contract, for good or for days.
STUCK = {"refused": {"refuse": (422, "validation_error")},
         "silent": {"offline": True},
         "used up": {"refuse": (429, "monthly_quota_exceeded")}}


def works(lena, **how):  # noqa: F811
    """The mail service, from now on: as it should, or as `how` says."""
    vars(lena.mail).update({"refuse": None, "offline": False, "down": False,
                            **how})


@pytest.fixture
def contract_refused(lena, monkeypatch):  # noqa: F811
    """The service takes every mail but the ones with a contract (it doesn't
    like their files). contract_refused(False): no more."""
    refuses = [True]

    def send(req, timeout):
        subject = json.loads(req.data)["subject"]
        lena.mail.refuse = STUCK["refused"]["refuse"] if refuses[0] and (
            subject.startswith(("Dein CleoCuts-Vertrag",
                                "Dein Tarifwechsel"))) else None
        return lena.mail(req, timeout)
    monkeypatch.setattr(mailer, "_send", send)

    def _set(on):
        refuses[0] = on
    return _set


def hours(lena, n):  # noqa: F811
    """n hours of the minute loop, with Stripe charging what is due."""
    for _ in range(n):
        lena.clock.forward(3600 - 125)      # (loops goes on by those)
        for sub in list(lena.stripe.subs.values()):
            if sub["status"] != "canceled" and lena.clock.now >= sub[
                    "items"]["data"][0]["current_period_end"]:
                lena.stripe.renew(sub["id"])
        lena.events()
        lena.loops(1)


def order_of(lena):  # noqa: F811
    return contracts.orders_of("user_a")[0]


@pytest.mark.parametrize("trouble", STUCK)
def test_the_plan_starts_once_mails_go_out_again(lena, trouble):  # noqa: F811
    """Three days nobody did anything: neither the customer nor the owner."""
    works(lena, **STUCK[trouble])
    lena.buy()
    hours(lena, 72)
    assert lena.plan() is None and lena.money() == (2999, 0)
    # One row, not one for every try and every mail of this order.
    assert needs(lena) == ["not_unlocked"]
    works(lena)
    hours(lena, 2)
    assert lena.plan() == "pro" and lena.money() == (2999, 0)
    # ("Bestellt" is given up after two days; it says nothing any more.)
    assert lena.mails() == ["Dein CleoCuts-Vertrag"]
    lena.settled()


@pytest.mark.parametrize("trouble", STUCK)
def test_or_everything_goes_back_after_a_week(lena, trouble):  # noqa: F811
    works(lena, **STUCK[trouble])
    lena.buy()
    hours(lena, 7 * 24 - 1)
    assert lena.money() == (2999, 0) and needs(lena) == ["not_unlocked"]
    hours(lena, 3)
    assert lena.money() == (2999, 2999) and lena.plan() is None
    assert sub_of(lena)["status"] == "canceled" and lena.cases() == []
    order = order_of(lena)
    assert (order["state"], order["end_reason"], order["session_over"]) == (
        "closed", "not_started", True)
    # The service works again, and two months pass: nothing starts any more,
    # and nothing is ever charged again.
    works(lena)
    hours(lena, 24 * 62)
    assert lena.money() == (2999, 2999) and lena.plan() is None
    assert "Dein CleoCuts-Vertrag" not in lena.mails()
    assert lena.cases() == []


def test_what_the_account_says_meanwhile(lena):  # noqa: F811
    """Every stage as it is: in a moment; not in a moment, but there is a way
    and a day; over, with the amount that comes back; and nothing for ever."""
    works(lena, offline=True)
    lena.buy()

    def shown():
        me = lena.me()
        o = me["order"]
        assert lena.current() == o
        return o and (o["state"], o["mail"], o["start_by"], o["back"])
    by = accounts.iso(order_of(lena)["paid_at"] + 7 * 86400)
    assert shown() == ("paid", "queued", by, None)
    lena.loops(8)                           # a quarter of an hour
    assert shown() == ("paid", "failed", by, None)
    hours(lena, 72)
    assert shown() == ("paid", "failed", by, None)
    hours(lena, 24 * 4 + 1)
    assert lena.me()["contract"] is None
    assert shown() == ("closed", "failed", None, 2999)
    hours(lena, 24 * 10)
    assert shown() == ("closed", "failed", None, 2999)
    hours(lena, 24 * 5)
    assert shown() is None


def test_a_refusal_shows_at_once(lena):  # noqa: F811
    works(lena, **STUCK["refused"])
    lena.buy()
    assert lena.current()["mail"] == "failed"
    # The owner has it at once, too, and an hour later the row that can
    # give the money back takes its place.
    assert needs(lena) == ["mail_failed"]
    hours(lena, 2)
    assert needs(lena) == ["not_unlocked"]


def test_the_customer_hears_of_it(lena, contract_refused):  # noqa: F811
    lena.buy()
    hours(lena, 7 * 24 + 1)
    assert lena.mails() == ["Bestellt", NEVER]
    mail = lena.mail.last()
    assert "Wir erstatten 29,99 €, alles, was du dafür bezahlt hast" in (
        mail.text)
    assert "Es wird nichts mehr abgebucht" in mail.text
    lena.settled()


def test_she_may_order_again_at_once(lena, contract_refused,  # noqa: F811
                                     monkeypatch):
    """The pause after a withdrawal isn't for somebody who had nothing."""
    monkeypatch.setenv("CLEO_REORDER_PAUSE_DAYS", "30")
    lena.buy()
    hours(lena, 7 * 24 + 1)
    contract_refused(False)
    lena.buy("starter")
    assert lena.plan() == "starter" and lena.current()["back"] is None
    assert lena.money() == (2999 + 1199, 2999)


def test_whatever_the_owner_did_with_the_row(lena):  # noqa: F811
    """"Schon erledigt", because the customer said they would save the file.
    They never did."""
    works(lena, **STUCK["refused"])
    lena.buy()
    hours(lena, 3)
    lena.act("not_unlocked", "dismiss")
    hours(lena, 7 * 24)
    assert lena.money() == (2999, 2999) and lena.cases() == []


def test_the_owner_does_not_have_to_wait(lena, contract_refused):  # noqa: F811
    lena.buy()
    lena.act("mail_failed", "retry")
    assert needs(lena) == ["mail_failed"]           # refused again
    hours(lena, 3)
    lena.act("not_unlocked", "retry")
    assert needs(lena) == ["not_unlocked"]
    lena.act("not_unlocked", "end_now")
    assert lena.money() == (2999, 2999) and lena.plan() is None
    assert lena.me()["order"]["back"] == 2999
    lena.loops(1)
    assert lena.mails() == ["Bestellt", NEVER]
    lena.settled()


@pytest.mark.parametrize("dies", ["DELETE", "/v1/refunds", "/v1/invoices"])
def test_stripe_is_silent_that_day(lena, dies):  # noqa: F811
    """Written down first, then done, again and again until it is."""
    works(lena, **STUCK["refused"])
    lena.buy()
    hours(lena, 7 * 24 - 1)
    for _ in range(3):
        lena.stripe.fail(dies, 500)
    hours(lena, 8)
    assert lena.money() == (2999, 2999)
    assert sub_of(lena)["status"] == "canceled"
    assert len(lena.stripe.refunds) == 1 and lena.cases() == []
    lena.settled()


def test_the_process_dies_between_two_steps(lena, monkeypatch):  # noqa: F811
    works(lena, **STUCK["refused"])
    lena.buy()
    hours(lena, 7 * 24 - 1)

    def dies(*args, **kwargs):
        raise SystemExit
    for module, name in ((billing, "end_now"), (billing, "invoices_of"),
                         (refunds, "release")):
        with monkeypatch.context() as m:
            m.setattr(module, name, dies)
            with pytest.raises(SystemExit):
                hours(lena, 4)
        assert lena.money() == (2999, 0)
    hours(lena, 2)
    assert lena.money() == (2999, 2999) and lena.cases() == []
    lena.settled()


def test_the_file_was_saved_on_the_last_day(lena):  # noqa: F811
    works(lena, **STUCK["refused"])
    order = lena.buy()
    hours(lena, 7 * 24 - 1)
    file = lena.get(f"/billing/orders/{order}/contract.pdf")
    lena.post(f"/billing/orders/{order}/saved",
              {"sha256": file.headers["etag"].strip('"')})
    assert lena.plan() == "pro" and lena.cases() == []
    hours(lena, 48)
    assert lena.plan() == "pro" and lena.money() == (2999, 0)
    assert lena.cases() == []


def test_cancelled_before_it_started(lena, contract_refused):  # noqa: F811
    """She gives up on the second day. The month she paid for never began:
    everything comes back, and the mail doesn't speak of using it."""
    lena.buy()
    hours(lena, 30)
    effect = lena.say("cancel")
    assert (effect["code"], effect["ends_at"]) == ("ends",
                                                   "2027-01-15T09:12:00Z")
    assert effect["start_by"] == "2026-12-22T09:12:00Z"
    text = lena.mail.last().text
    assert "Bis dahin nutzt du alles" not in text
    assert "Startet er bis zum 22. Dezember 2026 nicht" in text
    hours(lena, 6 * 24)
    assert lena.money() == (2999, 2999) and lena.plan() is None
    assert sub_of(lena)["status"] == "canceled" and lena.cases() == []


def test_its_subscription_ended_elsewhere(lena):  # noqa: F811
    """Somebody ended it at Stripe while it waited for its mail."""
    works(lena, **STUCK["silent"])
    lena.buy()
    hours(lena, 5)
    lena.stripe.give_up(sub_of(lena)["id"])
    lena.events()
    hours(lena, 1)
    assert lena.money() == (2999, 2999) and lena.cases() == []
    assert lena.me()["order"]["back"] == 2999


# ── the same for a bigger plan ───────────────────────────────────────


@pytest.fixture
def hangs(lena, contract_refused):  # noqa: F811
    """hangs(days): Pro since the 15th; Studio is paid `days` later, and its
    mail is refused. Her order."""
    def _hangs(days=5):
        contract_refused(False)
        lena.buy()
        lena.clock.forward(days=days)
        contract_refused(True)
        return a_change_that_hangs(lena)
    return _hangs


def a_change_that_hangs(lena):  # noqa: F811
    order = lena.change("studio")["order"]
    assert (order["state"], order["mail"]) == ("paid", "failed")
    assert lena.plan() == "pro" and lena.me()["contract"]["plan"] == "pro"
    return order


def test_a_change_starts_once_mails_go_out_again(  # noqa: F811
        lena, hangs, contract_refused):
    order = hangs()
    hours(lena, 72)
    assert lena.plan() == "pro" and needs(lena) == ["not_unlocked"]
    contract_refused(False)
    hours(lena, 2)
    assert lena.plan() == "studio"
    assert lena.money() == (2999 + order["due"], 0)
    lena.settled()


@pytest.mark.parametrize("days", [5, 28])
def test_a_change_that_never_starts_is_undone(lena, hangs, days):  # noqa: F811
    """All of its price comes back, Pro goes on to the day it was paid for
    and costs what it did (28: that day falls into the week)."""
    order = hangs(days)
    hours(lena, 7 * 24 - 1)
    assert lena.money() == (2999 + order["due"], 0)
    hours(lena, 3)
    me = lena.me()
    assert lena.money()[1] == order["due"]
    assert (me["contract"]["plan"], me["plan"]) == ("pro", "pro")
    assert (me["order"]["state"], me["order"]["back"]) == ("closed",
                                                           order["due"])
    assert lena.price() == PRICES["pro"] and lena.cases() == []
    if days == 5:
        assert me["contract"]["next_payment_at"] == "2027-01-15T09:12:00Z"
        assert sub_of(lena)["trial_end"] == at(15, month=1, year=2027)
    [mail] = [m for m in lena.mail.sent if "konnte nicht starten" in
              m.subject]
    assert "Dein Tarif Pro läuft weiter wie bisher" in mail.text
    # The next month is charged at the old price, once.
    hours(lena, 24 * 30)
    paid, back = lena.money()
    assert paid - back == 2999 * 2 and lena.plan() == "pro"
    lena.settled()


def test_the_owner_undoes_only_the_change(lena, hangs):  # noqa: F811
    """"Give it back" on a change that hangs: the plan she had must not go
    with it."""
    order = hangs()
    hours(lena, 3)
    row = lena.act("not_unlocked", "end_now")
    assert row["proposal"]["back"] == order["due"]
    assert lena.money() == (2999 + order["due"], order["due"])
    assert lena.plan() == "pro" and lena.price() == PRICES["pro"]
    lena.loops(1)
    lena.settled()


def test_a_change_hangs_over_the_end_of_the_month(lena, hangs):  # noqa: F811
    """Ordered two days before her month was over. Pro isn't charged on that
    day any more, and Studio's minutes don't come yet: her account names no
    day it can't know, and later none that has gone by."""
    order = hangs(29)
    for days in (0, 3):
        hours(lena, 24 * days)
        me = lena.me()
        assert (me["plan"], me["contract"]["status"]) == ("pro", "active")
        assert me["contract"]["next_payment_at"] is None
        assert me["new_minutes"] is None
        ent = accounts.entitlement("user_a")
        assert bool(accounts.renews_at(ent)) == (days == 0)
    hours(lena, 24 * 4 + 3)
    # A week: Studio is paid back, and Pro goes on with a new month.
    me = lena.me()
    assert lena.money() == (2 * 2999 + order["due"], order["due"])
    assert (me["plan"], me["order"]["back"]) == ("pro", order["due"])
    assert me["contract"]["next_payment_at"] == me["new_minutes"]["at"]
    assert accounts.parse_ts(me["new_minutes"]["at"]) > lena.clock.now
    lena.settled()


def test_a_change_hangs_and_the_contract_ends(lena, hangs):  # noqa: F811
    """Whatever ends it: nobody pays for a change they never had."""
    order = hangs()
    hours(lena, 3)
    lena.stripe.give_up(sub_of(lena)["id"])
    lena.events()
    hours(lena, 1)
    assert lena.money() == (2999 + order["due"], order["due"])
    assert lena.plan() is None and lena.cases() == []


def test_a_smaller_plan_whose_mail_hangs(lena):  # noqa: F811
    """Nothing was paid and nothing waits for it but the 14 days: they begin
    whenever the mail gets out, also after the smaller plan has begun."""
    lena.buy()
    works(lena, **STUCK["refused"])
    lena.change("starter")
    hours(lena, 24 * 32)
    assert lena.plan() == "starter" and lena.money() == (2999 + 1199, 0)
    assert needs(lena) == ["mail_failed"]
    works(lena)
    hours(lena, 2)
    assert "Dein Tarifwechsel" in lena.mails()[-1]
    assert lena.cases() == []
    order = order_of(lena)
    assert order["notice_at"] and order["state"] == "done"


# ── a contract that is over leaves nothing to pay ────────────────────


def payable(lena):  # noqa: F811
    """Invoices whose page still takes money."""
    return [i["id"] for of in lena.stripe.invoices.values() for i in of
            if i["status"] in ("open", "uncollectible")]


def given_up(lena, days=21):  # noqa: F811
    """The renewal of 15 January failed again and again; `days` later Stripe
    ends the subscription. Its invoice stays open. The invoice."""
    inv = overdue(lena, paid=False)
    lena.clock.forward(days=days)
    lena.stripe.give_up(sub_of(lena)["id"])
    return inv


@pytest.mark.parametrize("status", ["open", "uncollectible"])
def test_stripe_gave_up_and_the_old_link_is_dead(lena, status):  # noqa: F811
    inv = given_up(lena)
    inv["status"] = status
    lena.events()
    assert payable(lena) == [inv["id"]]
    lena.loops(1)
    assert payable(lena) == [] and inv["status"] == "void"
    with pytest.raises(AssertionError, match="nobody can pay it: void"):
        lena.stripe.pay_invoice(inv["id"])
    assert lena.money() == (2999, 0)
    lena.settled()


def test_also_the_page_of_a_change_nobody_approved(lena):  # noqa: F811
    lena.buy()
    lena.stripe.needs_approval = True
    assert lena.change("studio")["order"]["state"] == "open"
    assert len(payable(lena)) == 1
    lena.stripe.give_up(sub_of(lena)["id"])
    lena.events()
    lena.loops()
    assert payable(lena) == []
    assert lena.plan() is None and lena.money() == (2999, 0)
    lena.settled()


@pytest.mark.parametrize("days", [21, 45])
def test_the_old_link_was_faster(lena, days):  # noqa: F811
    """Paid after the end and before we had looked, and Stripe's word about
    it got lost: 29,99 € for nothing (45: also for a month that is over by
    then, and in which the plan never got its minutes)."""
    inv = given_up(lena, days)
    lena.clock.forward(60)
    lena.stripe.pay_invoice(inv["id"])
    lena.stripe.events.clear()
    billing.reconcile()                 # (every hour: it is over)
    lena.loops()
    assert lena.money() == (5998, 2999) and lena.plan() is None
    # It went by itself; the owner reads about it.
    assert needs(lena) == ["charged_after_end"]


def test_paid_in_the_moment_it_is_voided(lena):  # noqa: F811
    inv = given_up(lena)
    lena.events()
    lena.stripe.before("/void", lambda: lena.stripe.pay_invoice(inv["id"]))
    lena.stripe.events.clear()
    lena.loops()
    lena.stripe.events.clear()
    assert inv["status"] == "paid" and lena.money() == (5998, 2999)


def test_stripe_will_not_void_it(lena):  # noqa: F811
    """Whether Managed Payments lets us withdraw an invoice its documents
    don't say. Then it is the owner's to do in the Dashboard, and as long as
    somebody could pay it we look every day."""
    lena.stripe.refuse("/void")
    inv = given_up(lena)
    lena.events()
    lena.loops(1)
    [row] = lena.cases()
    assert (row["needs"], row["actions"]) == ("invoice_open",
                                              ["retry", "dismiss"])
    lena.act("invoice_open", "retry")
    hours(lena, 24 * 3)
    assert needs(lena) == ["invoice_open"]              # once
    # Paid all the same, and the event is lost: back within a day.
    lena.stripe.pay_invoice(inv["id"])
    lena.stripe.events.clear()
    hours(lena, 26)
    assert lena.money() == (5998, 2999)
    assert needs(lena) == ["charged_after_end"]


def test_the_owner_voids_it_in_the_dashboard(lena):  # noqa: F811
    lena.stripe.refuse("/void")
    inv = given_up(lena)
    lena.events()
    lena.loops(1)
    assert needs(lena) == ["invoice_open"]
    inv["status"] = "void"
    hours(lena, 26)
    lena.settled()
    # Nobody asks about it any more.
    lena.stripe.calls.clear()
    hours(lena, 72)
    assert not [c for c in lena.stripe.calls if c.path == "/v1/invoices"]


def test_the_owners_button_voids_it(lena):  # noqa: F811
    lena.stripe.refuse("/void")
    inv = given_up(lena)
    lena.events()
    lena.loops(1)
    lena.stripe.refuse("/void", 0)
    lena.act("invoice_open", "retry")
    assert inv["status"] == "void" and lena.cases() == []
    lena.settled()


def test_stripe_is_silent_when_it_ends(lena):  # noqa: F811
    inv = given_up(lena)
    lena.events()
    lena.stripe.down = True
    hours(lena, 5)
    assert inv["status"] == "open" and lena.cases() == []
    lena.stripe.down = False
    hours(lena, 2)
    assert inv["status"] == "void"
    lena.settled()


def test_a_month_that_was_paid_in_time_is_kept(lena):  # noqa: F811
    """The renewal of January was paid in January and its event got lost, as
    did everything until the contract was over: that month was hers to use,
    and nothing of it goes back."""
    lena.buy()
    lena.stripe.renew(sub_of(lena)["id"])
    lena.clock.set(at(16, month=1, year=2027))
    lena.say("cancel")
    lena.stripe.events.clear()
    contracts.contract_note(sub_of(lena)["id"], period_start=at(15),
                            period_end=at(15, month=1, year=2027))
    lena.clock.set(sub_of(lena)["items"]["data"][0]["current_period_end"]
                   + 60)
    lena.stripe.renew(sub_of(lena)["id"])
    lena.events()
    lena.loops()
    assert contracts.contracts_of("user_a")[0]["ended_at"]
    assert lena.money() == (5998, 0)
    lena.settled()


def test_an_ordinary_end_asks_once(lena):  # noqa: F811
    lena.buy()
    lena.say("cancel")
    month_over(lena)
    lena.loops(2)
    lena.stripe.calls.clear()
    hours(lena, 48)
    assert not [c for c in lena.stripe.calls if c.path == "/v1/invoices"]
    lena.settled()


# ── an account that goes (backend/account_deletion.py) ───────────────


def goes(lena):  # noqa: F811
    """She deletes her account, with a yes to its plan. The mail about it."""
    assert lena.post("/me/delete", {"confirm": True, "end_plan": True}) == {
        "done": True}
    lena.stripe.events.clear()          # nobody has to hear of it from Stripe
    lena.loops()
    assert accounts.get_user("user_a") is None and lena.cases() == []
    return lena.mail.last()


def asked(lena, **said):  # noqa: F811
    """What the page has to ask about her plan first."""
    r = lena.client.post("/me/delete", headers=lena._bearer(),
                         json={"confirm": True, **said})
    assert (r.status_code, r.json()["code"]) == (409, "plan_running")
    return r.json()["params"]


def test_an_unpaid_month_leaves_nothing_to_pay(lena):  # noqa: F811
    """The end of the account ends the subscription, not its last invoice."""
    inv = overdue(lena, paid=False)
    goes(lena)
    assert inv["status"] == "void" and lena.money() == (2999, 0)


def test_a_month_paid_a_moment_ago_counts(lena):  # noqa: F811
    """The page names the end of that month, and the month isn't one that
    was charged after the end."""
    overdue(lena)
    assert asked(lena)["ends_at"] == FEB_15
    goes(lena)
    assert lena.money() == (5998, 0)


def test_what_never_started_goes_back(lena, contract_refused):  # noqa: F811
    """All of it, and nobody says otherwise: not the page that asks first,
    nor the mail."""
    lena.buy()
    hours(lena, 3)
    assert asked(lena)["started"] is False
    mail = goes(lena)
    assert mail.subject == "Dein Konto ist gelöscht, dein Tarif ist beendet"
    assert ("Er war noch nicht gestartet: Wir erstatten 29,99 €, "
            "alles") in mail.text
    assert "iderrufen" not in mail.text
    assert lena.money() == (2999, 2999)


def test_it_starts_while_the_page_asks(lena, contract_refused):  # noqa: F811
    """The page has promised all of the money back, and then the mail gets
    out. Her yes was to something else: she is asked again."""
    lena.buy()
    hours(lena, 3)
    contract_refused(False)
    hours(lena, 1)
    assert asked(lena, end_plan=True, started=False)["started"] is True
    assert lena.plan() == "pro"         # nothing has begun
    goes(lena)
    assert lena.money() == (2999, 0)


def test_nothing_starts_once_the_account_goes(  # noqa: F811
        lena, contract_refused, fake_clerk):
    """Stripe falls silent right after it has begun, and meanwhile the
    contract mail could get out: it stays here, and she has all of her money
    back as she was told."""
    lena.buy()
    fake_clerk.says["GET"] = lambda: setattr(lena.stripe, "down", True)
    assert lena.post("/me/delete", {"confirm": True, "end_plan": True,
                                    "started": False}) == {"done": False}
    fake_clerk.says.clear()
    contract_refused(False)
    hours(lena, 2)
    order = order_of(lena)
    assert (order["state"], order["notice_at"]) == ("paid", None)
    # (The mail was refused before she went. That the plan doesn't start is
    # no case for the owner: it won't.)
    assert [c["needs"] for c in lena.cases()] == ["mail_failed"]
    lena.stripe.down = False
    lena.loops(40)
    assert accounts.get_user("user_a") is None and lena.cases() == []
    assert lena.money() == (2999, 2999)
    assert [m for m in lena.mails() if m.startswith("Dein CleoCuts")] == []
    assert "Er war noch nicht gestartet" in lena.mail.last().text


def test_a_refused_deletion_costs_nobody_their_contract(  # noqa: F811
        lena, contract_refused):
    """She pays in the very second in which another tab deletes the account,
    and that is refused, for now there is a plan. The contract mail whose
    turn came in between goes out all the same."""
    lena.buy()
    contract_refused(False)
    lena.clock.forward(3600)
    waits, = contracts.mails_due(time.time(), kinds=("contract",))
    gone_accounts.begin("user_a", time.time(), next_at=time.time() + 60)
    assert mailer.deliver(waits["id"]) == "queued"
    gone_accounts.forget("user_a")
    lena.loops(2)
    assert lena.plan() == "pro" and lena.money() == (2999, 0)


def test_so_does_a_change_that_never_started(lena, hangs):  # noqa: F811
    order = hangs()
    hours(lena, 3)
    assert asked(lena)["started"] is True
    text = goes(lena).text
    assert "Dein Tarif Pro ist damit beendet." in text
    assert "Dein Wechsel zu Studio war noch nicht gestartet: Wir" in text
    assert "kannst du noch bis zum 29. Dezember 2026 widerrufen" in text
    assert lena.money() == (2999 + order["due"], order["due"])


def test_a_contract_that_came_back(lena):  # noqa: F811
    """The owner's row says that the plan runs. It goes with the plan, and
    there is none about a mail that comes back later."""
    lena.buy()
    lena.mail.became("bounced")
    lena.loops(6)
    assert needs(lena) == ["mail_failed"]
    goes(lena)
    assert contracts.mail_for("contract", order_id=order_of(lena)["id"])[
        "state"] == "returned"


def test_a_contract_that_comes_back_afterwards(lena):  # noqa: F811
    lena.buy()
    lena.mail.became("bounced")
    goes(lena)
    lena.loops(6)
    assert contracts.mail_for("contract", order_id=order_of(lena)["id"])[
        "state"] == "returned"
    assert lena.cases() == []


# ── nobody who has paid is told that they haven't ────────────────────


@pytest.fixture
def asks(monkeypatch):
    """Every page may ask Stripe, however soon after the last."""
    monkeypatch.setattr(orders, "_ASK_EVERY_S", 0.0)


def paid_unheard(lena):  # noqa: F811
    """She pays on Stripe's page, and its word about it gets lost."""
    lena.stripe.pay(email=MAIL)
    lena.stripe.events.clear()


def is_open(order, unpaid):
    """An order as the browser gets it: open, and does it say that nobody
    has paid? Only then there is anything to say about it."""
    assert order["state"] == "open" and bool(order["texts"]) is unpaid
    assert order["unpaid"] is unpaid


def test_every_page_finds_out_that_it_is_paid(lena, asks):  # noqa: F811
    """Not at the next full hour, and not only in the account: whatever she
    opens asks GET /me first."""
    lena.order()
    paid_unheard(lena)
    me = lena.me()
    assert (me["plan"], me["order"]) == ("pro", None)
    assert me["minutes"]["remaining"] == 240
    assert lena.mails()[-1] == "Dein CleoCuts-Vertrag"


def test_while_stripe_is_silent_nobody_says_unpaid(lena, asks):  # noqa: F811
    lena.order()
    is_open(lena.current(), True)
    paid_unheard(lena)
    for silence in ("down", "offline"):
        setattr(lena.stripe, silence, True)
        for asked in (lambda: lena.me()["order"], lena.current):
            is_open(asked(), False)
        setattr(lena.stripe, silence, False)
        billing._refresh_tried.clear()          # a minute later
    assert lena.me()["plan"] == "pro"


def test_the_money_is_on_its_way(lena, asks):  # noqa: F811
    """Stripe's page is done, and the bank takes its time."""
    lena.order()
    session = lena.stripe.pay(email=MAIL)
    session["payment_status"] = "unpaid"
    lena.events()
    for asked in (lambda: lena.me()["order"], lena.current):
        is_open(asked(), False)
    session["payment_status"] = "paid"
    assert lena.me()["plan"] == "pro"


def test_approved_and_not_heard_of(lena, asks):  # noqa: F811
    """The same for a bigger plan the bank wanted to be asked about."""
    lena.buy()
    lena.stripe.needs_approval = True
    lena.change("studio")
    assert lena.me()["order"]["unpaid"] is lena.current()["unpaid"] is True
    lena.stripe.approve(sub_of(lena)["id"])
    lena.stripe.events.clear()
    lena.stripe.down = True
    assert lena.me()["order"]["unpaid"] is lena.current()["unpaid"] is False
    lena.stripe.down = False
    billing._refresh_tried.clear()
    assert lena.me()["plan"] == "studio"


def test_a_silent_stripe_keeps_no_page_waiting(lena, asks,  # noqa: F811
                                               monkeypatch):
    """GET /me gates the editor's media token: it waits 5 seconds at the
    most, once a minute."""
    lena.order()
    waited = []

    def send(req, timeout):
        waited.append(timeout)
        raise TimeoutError
    monkeypatch.setattr(billing, "_send", send)
    for _ in range(3):
        is_open(lena.me()["order"], False)
    assert len(waited) == 1
    lena.clock.forward(61)
    lena.me()
    assert len(waited) == 2 and all(4.0 < s <= 5.0 for s in waited), waited


def test_two_pages_at_once_know_the_same(lena):  # noqa: F811
    """The order page and GET /me ask in the same moment: Stripe is asked
    once, and neither says that it doesn't know."""
    lena.order()
    orders._reset_for_tests()
    n, start, got = len(lena.stripe.calls), threading.Barrier(2), {}

    def slow():
        time.sleep(0.3)

    def ask(name, what):
        start.wait(5)
        got[name] = what()
    lena.stripe.before("GET /v1/checkout/sessions/", slow)
    both = [threading.Thread(target=ask, args=a) for a in (
        ("me", lambda: lena.me()["order"]), ("current", lena.current))]
    for t in both:
        t.start()
    for t in both:
        t.join(20)
    is_open(got["me"], True)
    is_open(got["current"], True)
    assert len(lena.stripe.calls) == n + 1


def test_an_old_answer_is_no_answer(lena, asks, monkeypatch):  # noqa: F811
    """Unpaid a quarter of an hour ago says nothing about now."""
    lena.order()
    is_open(lena.current(), True)
    was = time.monotonic
    monkeypatch.setattr(orders.time, "monotonic", lambda: was() + 900)
    lena.stripe.down = True
    is_open(lena.current(), False)
