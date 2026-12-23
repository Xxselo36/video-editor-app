"""Changing the plan (backend/plan_change.py; design 7): what may never go
wrong first: a charge the page didn't name, two charges, a new plan
without its mail, a change nobody wants any more that is charged after
all."""
from __future__ import annotations

import datetime as dt
import threading
import time
import urllib.error

import pytest
from fastapi import HTTPException

from backend import (accounts, billing, contract_loop, contract_texts,
                     contracts, mailer, orders, plan_change, refunds)
from backend.auth import User
from fakes import PRICES, deliver

LENA = User("user_a")
DAY = 86400.0
# 10 January 2027, 12:00 UTC: 31 days to the next month's 10th.
START = dt.datetime(2027, 1, 10, 12, tzinfo=dt.timezone.utc).timestamp()


@pytest.fixture
def lena(shop, clock, add_contract, fake_clerk):
    """A Pro customer since START; `.at(days)` moves on."""
    clock.set(START)
    fake_clerk.set("user_a", "lena@example.com")

    class Lena:
        stripe, mail = shop.stripe, shop.mail

        def __init__(self):
            self.new("pro")

        def new(self, plan):
            self.sub = add_contract("user_a", plan)["subscription_id"]

        @property
        def contract(self):
            return contracts.contract_get(self.sub)

        @property
        def order(self):
            return contracts.orders_of("user_a")[0]

        @property
        def price(self):
            item = self.stripe.subs[self.sub]["items"]["data"][0]
            return item["price"]["id"]

        def charged(self):
            """What this customer has paid so far, in cents."""
            return sum(i["amount_paid"] for i in self.stripe.invoices[self.sub]
                       if i["status"] == "paid")

        def at(self, days):
            clock.set(START + days * DAY)

        def upload(self, minutes, name=None):
            accounts.charge(name or f"job{time.time()}-{minutes}", "user_a",
                            minutes * 60, enforce=True)
            clock.forward(1)      # Stripe's months begin on whole seconds

        def left(self):
            ent = accounts.entitlement("user_a")
            return accounts.minutes_summary("user_a", ent)["remaining"]

        def changes(self):
            """The calls that changed the price at Stripe."""
            return [c for c in self.stripe.posts(self.sub)
                    if "items[0][price]" in c.params]
    return Lena()


def plan():
    ent = accounts.entitlement("user_a")
    return ent and ent.plan


def click(to, token=None, **over):
    page = plan_change.page(LENA, to)
    return plan_change.place(LENA, {
        "plan": to, "version": page["version"],
        "ticks": {t["key"]: True for t in page["ticks"]},
        "token": token or contracts.new_id("token"), **over})


def refused(fn, *args, **kwargs):
    with pytest.raises(HTTPException) as e:
        fn(*args, **kwargs)
    d = e.value.detail
    d = d if isinstance(d, dict) else {"code": d}
    return (e.value.status_code, d["code"], d.get("reason") or d.get("tick")
            or d.get("field"))


def loop(clock, seconds=60):
    clock.forward(seconds)
    return plan_change.run_due(clock.now, time.monotonic() + 30)


# ── a bigger plan ────────────────────────────────────────────────────


def test_lena(lena):
    """The example of all documents: Pro, day 7 of 31, 64 minutes used,
    to Studio: 46.77 today, 620 minutes left."""
    lena.at(7)
    lena.upload(64)
    page = plan_change.page(LENA, "studio")
    assert page["box"]["prices"] == [
        "Heute 46,77 € (69,99 € minus 23,22 € für 24 nicht genutzte Tage "
        "Pro)", "Danach 69,99 € im Monat, inkl. MwSt."]
    assert any("Du startest mit 620 Minuten." in line
               for line in page["box"]["lines"])
    got = click("studio")
    assert got["url"] is None and got["order"]["state"] == "done"
    assert lena.charged() == 2999 + 4677
    assert plan() == "studio" and lena.left() == 620
    order, contract = lena.order, lena.contract
    assert (order["due"], order["paid_amount"], order["credit"],
            order["credit_days"], order["month_days"],
            order["carry_minutes"]) == (4677, 4677, 2322, 24, 31, 10)
    assert order["from_plan"] == "pro"
    # The page to the letter, and which terms and notice were in force.
    legal = order["texts"].pop("legal")
    assert order["texts"] == page and contracts.document_get(legal)
    assert set(order["ticks"]) == {"start_now", "exports", "deletion"}
    assert order["effective_at"] == contract["period_start"] == time.time()
    assert contract["period_end"] == accounts.add_months(time.time(), 1)
    assert contract["amount"] == 6999
    assert [m.subject for m in lena.mail.sent] == [
        "Dein Tarifwechsel: Studio, 69,99 € im Monat"]
    assert contracts.document_get(order["pdf_sha256"])
    # The same subscription, changed once.
    assert lena.stripe.posts("/checkout/sessions") == []
    [call] = lena.changes()
    assert call.params["payment_behavior"] == "pending_if_incomplete"
    assert call.params["billing_cycle_anchor[type]"] == "now"
    assert call.params["proration_date"] == str(int(START + 7 * DAY))


def test_its_events_change_nothing_more(lena, client):
    lena.at(7)
    click("studio")
    before = (lena.order, lena.contract, lena.left())
    deliver(client, lena.stripe, reverse=True, twice=True)
    assert (lena.order, lena.contract, lena.left()) == before
    assert len(lena.mail.sent) == 1 and lena.charged() == 2999 + 4677


@pytest.mark.parametrize("off,shown", [(1, 4678), (-1, 4676)])
def test_a_half_cent_is_stripes(lena, off, shown):
    lena.at(7)
    lena.stripe.preview_off = off
    page = plan_change.page(LENA, "studio")
    assert contract_texts.eur(shown) in page["box"]["prices"][0]
    assert contract_texts.eur(6999 - shown) in page["box"]["prices"][0]


@pytest.mark.parametrize("off", [2, -2, 5000])
def test_never_a_charge_the_page_did_not_name(lena, off, capsys):
    """Stripe means another amount than we do: nothing is offered, and a
    click on the page from before changes nothing either."""
    lena.at(7)
    page = plan_change.page(LENA, "studio")
    lena.stripe.preview_off = off
    assert refused(plan_change.page, LENA, "studio") == (
        502, "change_failed", None)
    assert refused(plan_change.place, LENA, {
        "plan": "studio", "version": page["version"], "token": "t" * 20,
        "ticks": {t: True for t in contract_texts.TICKS}}) == (
            502, "change_failed", None)
    assert lena.changes() == [] and lena.charged() == 2999
    assert "[contracts] the preview of a change says" in capsys.readouterr().out


@pytest.mark.parametrize("day,due", [
    (0, 6999 - 2999), (0.4, 6999 - 2999), (7, 4677), (30, 6999 - 97),
    (30.9, 6999)])
def test_counted_by_calendar_days(lena, day, due):
    """The first day is 0. In the last hours all 31 days are used."""
    lena.at(day)
    assert click("studio")["order"]["due"] == due
    assert lena.charged() == 2999 + due


def test_day_changes_at_midnight_in_germany(lena, clock):
    """Page before midnight, click after it: other amounts, other page."""
    clock.set(START + 10.9 * 3600)              # 23:54 in Berlin
    page = plan_change.page(LENA, "studio")
    clock.forward(600)
    body = {"plan": "studio", "version": page["version"], "token": "t" * 20,
            "ticks": {t: True for t in contract_texts.TICKS}}
    assert refused(plan_change.place, LENA, body) == (
        409, "texts_changed", None)
    assert click("studio")["order"]["due"] == 6999 - (2999 - 97)


def test_three_plans_in_one_day_are_one_months_minutes(lena, clock):
    """Starter 90, Pro 150 more, Studio 390 more: 630, not 960."""
    contracts_, _ = lena.contract, clock.forward(1)
    accounts._tx(lambda c: contracts.end_tx(
        c, contracts_["subscription_id"], at=clock.now, reason="stripe"))
    lena.stripe.subs[lena.sub]["status"] = "canceled"
    billing.store_subscription(lena.stripe.subs[lena.sub], "user_a",
                               clock.now)
    clock.set(START + 20 * DAY)
    lena.new("starter")
    clock.forward(60)
    lena.upload(90)
    assert lena.left() == 0
    click("pro")
    assert lena.left() == 150
    clock.forward(60)
    lena.upload(150)
    click("studio")
    assert lena.left() == 390
    clock.forward(60)
    lena.upload(390)
    with pytest.raises(accounts.QuotaExceeded):
        lena.upload(1)


def test_minutes_given_back_survive_the_change(lena, clock):
    """30 minutes after an outage: 10 of them pay for what was used beyond
    the paid days, 20 go along."""
    lena.at(7)
    contracts.credit_add("user_a", 1800, period="now", reason="outage",
                         created_by="owner")
    lena.upload(64)
    page = plan_change.page(LENA, "studio")
    assert not any("mehr genutzt" in line for line in page["box"]["lines"])
    click("studio")
    assert lena.left() == 650
    # Only once: the old month's gift isn't in the new month a second time.
    ent = accounts.entitlement("user_a")
    assert accounts.minutes_summary("user_a", ent)["limit"] == 650


# ── the mail comes first ─────────────────────────────────────────────


def test_no_new_plan_without_the_mail(lena, clock):
    lena.at(7)
    lena.upload(64)
    lena.mail.down = True
    got = click("studio")
    assert got["order"]["state"] == "paid" and got["order"]["mail"] == "queued"
    assert plan() == "pro" and lena.left() == 240 - 64
    assert not plan_change.unlock(lena.order["id"])
    # An upload in between counts in the new month by its own date.
    clock.forward(60)
    lena.upload(20)
    loop(clock)
    assert plan() == "pro"
    lena.mail.down = False
    clock.forward(3600)
    contract_loop.run_once(clock.now)
    assert lena.order["state"] == "done" and plan() == "studio"
    assert lena.contract["period_start"] == lena.order["effective_at"]
    assert lena.left() == 600
    assert lena.order["effective_at"] < lena.order["active_at"]


def test_or_the_whole_pdf(lena):
    lena.at(7)
    lena.mail.down = True
    click("studio")
    accounts._tx(lambda c: contracts.notice_tx(
        c, lena.order["id"], time.time(), "pdf"))
    mailer.unlock(lena.order["id"])
    assert plan() == "studio" and lena.order["notice_how"] == "pdf"


def test_paid_and_stuck_is_on_the_list(lena, clock):
    lena.at(7)
    lena.mail.refuse = (422, "validation_error")
    click("studio")
    loop(clock, 4000)
    assert contracts.case_get("not_unlocked", lena.order["id"])
    assert plan() == "pro"
    # They save the PDF after all: started, and off the list by itself.
    accounts._tx(lambda c: contracts.notice_tx(
        c, lena.order["id"], time.time(), "pdf"))
    mailer.unlock(lena.order["id"])
    assert plan() == "studio"
    assert contracts.case_get("not_unlocked", lena.order["id"])["handled_at"]


@pytest.mark.parametrize("target", ["studio", "starter"])
def test_paid_counts_when_its_papers_fail(lena, clock, monkeypatch, target):
    """The mail and the PDF can't be made: that Stripe has carried it out
    is written down all the same, and they are made later."""
    lena.at(7)

    def boom(*a, **k):
        raise RuntimeError("no page")
    with monkeypatch.context() as m:
        m.setattr(orders.mail_texts, "plan_change", boom)
        m.setattr(orders.contract_pdf, "contract", boom)
        click(target)
        loop(clock, 61)
        assert lena.order["state"] == (
            "paid" if target == "studio" else "booked")
        assert lena.order["notice_at"] is None and plan() == "pro"
        assert lena.mail.sent == []
        loop(clock, 4000)
        assert [c["needs"] for c in contracts.cases()] == [
            "not_unlocked" if target == "studio" else "mail_failed"]
    loop(clock, 3700)
    assert lena.order["notice_at"] and lena.order["pdf_sha256"]
    assert len(lena.mail.sent) >= 1
    assert plan() == ("studio" if target == "studio" else "pro")


# ── once ─────────────────────────────────────────────────────────────


def test_a_double_tap_is_one_change(lena):
    lena.at(7)
    first = click("studio", token="t" * 20)
    again = plan_change.place(LENA, {"token": "t" * 20, "plan": "studio"})
    assert again == first and len(lena.changes()) == 1


def test_many_taps_at_once(lena, monkeypatch):
    lena.at(7)
    page = plan_change.page(LENA, "studio")
    got, start = [], threading.Barrier(6)

    def tap(i):
        start.wait()
        try:
            got.append(plan_change.place(LENA, {
                "plan": "studio", "version": page["version"],
                "ticks": {t: True for t in contract_texts.TICKS},
                # Two tabs, each tapped three times.
                "token": f"{i % 2}" * 20})["order"]["id"])
        except HTTPException as e:
            got.append(e.status_code)
    threads = [threading.Thread(target=tap, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 6
    assert lena.charged() == 2999 + 4677 and len(lena.changes()) == 1
    assert len(lena.mail.sent) == 1 and plan() == "studio"


def test_the_answer_got_lost(lena):
    """Done at Stripe, but we never heard: the same key again, one charge."""
    lena.at(7)
    lena.stripe.lose(f"POST /v1/subscriptions/{lena.sub}")
    assert click("studio")["order"]["state"] == "done"
    assert lena.charged() == 2999 + 4677
    assert len({c.headers["idempotency-key"] for c in lena.changes()}) == 1


def lose_both(lena):
    """Done at Stripe; neither its answer nor the repeated one arrives."""
    call = f"POST /v1/subscriptions/{lena.sub}"

    def gone():
        raise urllib.error.URLError("timed out")
    lena.stripe.lose(call)
    lena.stripe.before(call, lambda: None)
    lena.stripe.before(call, gone)


def test_both_answers_got_lost(lena, clock):
    """The customer is told that it is open, and the loop finds it."""
    lena.at(7)
    lose_both(lena)
    got = click("studio")
    assert got["order"]["state"] == "open" and got["url"] is None
    assert plan() == "pro"
    assert loop(clock) == 1
    assert plan() == "studio" and lena.charged() == 2999 + 4677


def test_stripe_never_got_it(lena, clock):
    """Down at the click: nothing is charged later on, when it is back."""
    lena.at(7)
    page = plan_change.page(LENA, "studio")
    lena.stripe.fail(f"POST /v1/subscriptions/{lena.sub}", 503)
    got = plan_change.place(LENA, {
        "plan": "studio", "version": page["version"], "token": "t" * 20,
        "ticks": {t: True for t in contract_texts.TICKS}})
    assert got["order"]["state"] == "open"
    loop(clock)
    assert lena.order["state"] == "open"
    loop(clock, 200)
    assert (lena.order["state"], lena.order["end_reason"]) == (
        "closed", "failed")
    assert lena.charged() == 2999 and lena.price == PRICES["pro"]
    assert lena.mail.sent == []
    assert click("studio")["order"]["state"] == "done"


def test_stripe_says_no(lena):
    lena.at(7)
    lena.stripe.fail(f"POST /v1/subscriptions/{lena.sub}", 400)
    assert refused(click, "studio") == (502, "change_failed", None)
    assert lena.order["end_reason"] == "failed" and lena.charged() == 2999


# ── the bank wants to be asked ───────────────────────────────────────


@pytest.mark.parametrize("what", ["needs_approval", "card_declined"])
def test_waiting_for_the_bank(lena, client, clock, what):
    lena.at(7)
    setattr(lena.stripe, what, True)
    got = click("studio")
    assert got["url"].startswith("https://invoice.stripe.com/")
    assert got["order"]["state"] == "open" and plan() == "pro"
    [mail] = lena.mail.sent
    assert got["url"] in mail.text and "Bestellt" in mail.subject
    loop(clock)
    loop(clock, 600)
    assert len(lena.mail.sent) == 1 and lena.charged() == 2999
    clock.forward(hours := 3600.0)
    assert hours and lena.order["state"] == "open"
    lena.stripe.approve(lena.sub)
    deliver(client, lena.stripe)
    assert plan() == "studio" and lena.order["state"] == "done"
    assert lena.charged() == 2999 + 4677 and len(lena.mail.sent) == 2
    assert lena.contract["period_start"] == lena.order["effective_at"]


def test_approved_and_no_event_came(lena, clock):
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    lena.stripe.approve(lena.sub)
    loop(clock)
    assert plan() == "studio"


@pytest.mark.parametrize("told", ["event", "loop"])
def test_nobody_approved(lena, client, clock, told):
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    clock.forward(23 * 3600)
    lena.stripe.expire_update(lena.sub)
    if told == "event":
        deliver(client, lena.stripe)
    else:
        loop(clock)
    assert (lena.order["state"], lena.order["end_reason"]) == (
        "closed", "unpaid")
    assert plan() == "pro" and lena.charged() == 2999


def test_a_lapsed_change_is_named_for_some_days(lena, clock):
    """It ends by itself and without a mail: the account says so."""
    def named():
        got = orders.current("user_a")
        assert orders.me_fields(LENA, None)["order"] == got
        return got and (got["plan"], got["state"])
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    assert named() == ("studio", "open")
    loop(clock, 23 * 3600 + 120)
    assert named() == ("studio", "closed")
    clock.forward(3 * DAY - 60)
    assert named() == ("studio", "closed")
    clock.forward(120)
    assert named() is None


def test_a_change_the_customer_ended_is_not_named(lena, clock):
    """Only what went wrong behind their back."""
    from backend import declarations
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    form = declarations.read_form("cancel", {
        "name": "Lena Beispiel", "email": "lena@example.com", "lang": "de",
        "type": "ordinary", "end": "soon", "token": "t" * 20},
        signed_in=True)
    declarations.declare("cancel", form, LENA, via="account")
    assert lena.order["end_reason"] == "cancelled"
    assert orders.me_fields(LENA, None)["order"] is None
    clock.forward(16 * 60)
    assert orders.current("user_a") is None


def test_past_its_time_it_is_made_unpayable(lena, clock):
    """Even if Stripe forgot to: nobody can pay it tomorrow."""
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    loop(clock, 23 * 3600 + 120)
    assert lena.stripe.invoices[lena.sub][0]["status"] == "void"
    assert lena.order["end_reason"] == "unpaid"


def test_paid_in_the_last_second(lena, clock):
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    lena.stripe.before("/void", lambda: lena.stripe.approve(lena.sub))
    loop(clock, 23 * 3600 + 120)
    assert plan() == "studio" and lena.order["state"] == "done"


def closed(lena, reason="withdrawn"):
    """What a declaration does in its own transaction."""
    return contracts.order_move(lena.order["id"], "open", "closed",
                                end_reason=reason, next_at=time.time())


def test_withdrawn_before_it_was_paid(lena):
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    assert plan_change.shut(closed(lena))
    assert lena.stripe.invoices[lena.sub][0]["status"] == "void"
    assert lena.stripe.subs[lena.sub]["pending_update"] is None
    assert plan() == "pro" and refunds_() == []
    assert plan_change.shut(lena.order)         # and again: nothing to do


def refunds_():
    return [(r["reason"], r["amount"], r["state"])
            for r in contracts.refunds_of(contracts.orders_of("user_a")[0][
                "id"])]


def _went_back(lena):
    """Cents that left Stripe."""
    return sum(r["amount"] for r in lena.stripe.refunds.values())


@pytest.mark.parametrize("cancelled", [False, True])
def test_withdrawn_in_the_moment_it_was_paid(lena, client, clock, cancelled):
    """All of it goes back, and the contract is what it was: the old plan,
    the old month, the old renewal and an end if one was declared."""
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    before = lena.contract
    if cancelled:
        billing.end_at(lena.sub, None, "k-end")
        before = lena.contract
    lena.stripe.before("/void", lambda: lena.stripe.approve(lena.sub))
    assert plan_change.shut(closed(lena))
    assert refunds_() == [("late_payment", 4677, "done")]
    assert _went_back(lena) == 4677
    assert refused(plan_change.undo_upgrade, lena.order["id"], clock.now
                   )[:2] == (409, "conflict")
    assert lena.order["session_over"] and lena.order["next_at"] is None
    assert lena.price == PRICES["pro"] and plan() == "pro"
    now = lena.contract
    for k in ("plan", "amount", "period_start", "period_end", "ends_at"):
        assert now[k] == before[k], k
    deliver(client, lena.stripe, reverse=True)
    assert lena.order["state"] == "closed" and plan() == "pro"
    assert contracts.orders_of("user_a")[1]["kind"] == "new"
    clock.set(before["period_end"] + 60)
    renewed = lena.stripe.renew(lena.sub)
    assert (renewed is None) == cancelled
    if renewed:
        assert renewed["total"] == 2999


def test_closed_while_stripe_was_asked(lena, clock):
    """The declaration came between our click and Stripe's answer."""
    lena.at(7)
    lena.stripe.before(f"POST /v1/subscriptions/{lena.sub}",
                       lambda: closed(lena))
    got = click("studio")
    assert got["order"]["state"] == "closed"
    assert refunds_() == [("late_payment", 4677, "done")]
    assert _went_back(lena) == 4677
    assert plan() == "pro" and lena.price == PRICES["pro"]
    assert lena.mail.sent == []


def test_shut_goes_on_when_stripe_is_back(lena, clock):
    lena.at(7)
    lena.stripe.needs_approval = True
    click("studio")
    order = closed(lena)
    lena.stripe.down = True
    with pytest.raises(billing.BillingProviderError):
        plan_change.shut(order)
    lena.stripe.down = False
    assert loop(clock) == 1
    assert lena.stripe.invoices[lena.sub][0]["status"] == "void"


# ── a smaller plan ───────────────────────────────────────────────────


def test_a_smaller_plan_from_the_next_month_on(lena, client, clock):
    lena.at(20)
    lena.upload(100)
    page = plan_change.page(LENA, "starter")
    day = "10. Februar 2027"
    assert page["box"]["prices"] == [
        "Heute 0 €", f"Ab dem {day}: 11,99 € im Monat, inkl. MwSt."]
    got = click("starter")
    assert got["order"]["state"] == "booked" and got["url"] is None
    deliver(client, lena.stripe)
    # Nothing changes before its day: no charge, no minute.
    assert lena.charged() == 2999 and plan() == "pro" and lena.left() == 140
    assert lena.order["effective_at"] == lena.contract["period_end"]
    assert lena.order["due"] == 0
    assert [m.subject for m in lena.mail.sent] == [
        "Dein Tarifwechsel: Starter ab 10. Februar 2027, "
        "11,99 € im Monat"]
    assert plan_change.unlock(lena.order["id"])
    clock.set(lena.contract["period_end"] + 60)
    lena.stripe.renew(lena.sub)
    deliver(client, lena.stripe)
    assert lena.charged() == 2999 + 1199 and plan() == "starter"
    assert lena.order["state"] == "done" and lena.left() == 90
    assert len(lena.mail.sent) == 1


@pytest.mark.parametrize("day,asked", [(5, False), (16, False), (17, True)])
def test_start_now_only_when_it_starts_soon(lena, day, asked):
    lena.at(day)
    ticks = [t["key"] for t in plan_change.page(LENA, "starter")["ticks"]]
    assert ("start_now" in ticks) == asked
    assert {"exports", "deletion"} <= set(ticks)


def test_a_booked_plan_is_withdrawn(lena, client):
    lena.at(20)
    click("starter")
    order = lena.order["id"]
    assert plan_change.undo_booked(order)
    assert lena.price == PRICES["pro"] and lena.charged() == 2999
    assert contracts.order_get(order)["end_reason"] == "withdrawn"
    calls = len(lena.changes())
    assert plan_change.undo_booked(order) and len(lena.changes()) == calls
    deliver(client, lena.stripe)
    assert contracts.order_booked("user_a") is None and plan() == "pro"


def test_undoing_a_booking_while_stripe_is_down(lena):
    lena.at(20)
    click("starter")
    lena.stripe.down = True
    with pytest.raises(billing.BillingProviderError):
        plan_change.undo_booked(lena.order["id"])
    assert lena.order["state"] == "booked"
    lena.stripe.down = False
    lena.stripe.fail(f"POST /v1/subscriptions/{lena.sub}", 400)
    with pytest.raises(billing.BillingProviderError):
        plan_change.undo_booked(lena.order["id"])
    assert plan_change.undo_booked(lena.order["id"])
    assert lena.price == PRICES["pro"]


def test_bigger_with_a_smaller_one_booked(lena, client):
    """The credit is for what was paid (Pro), the booking falls away."""
    lena.at(7)
    click("starter")
    booked = lena.order["id"]
    assert click("studio")["order"]["due"] == 4677
    deliver(client, lena.stripe)
    assert plan() == "studio" and lena.price == PRICES["studio"]
    assert contracts.order_get(booked)["end_reason"] == "replaced"


def test_the_booking_stays_until_the_bigger_one_is_paid(lena, client, clock):
    lena.at(7)
    click("starter")
    booked = lena.order["id"]
    lena.stripe.needs_approval = True
    click("studio")
    assert contracts.order_get(booked)["state"] == "booked"
    clock.forward(23 * 3600)
    lena.stripe.expire_update(lena.sub)
    deliver(client, lena.stripe)
    assert contracts.order_get(booked)["state"] == "booked"
    assert lena.price == PRICES["starter"]


def test_another_smaller_one_takes_its_place(lena, clock):
    lena.at(1)
    click("studio")
    clock.forward(60)
    click("starter")
    first = lena.order["id"]
    clock.forward(60)
    click("pro")
    assert contracts.order_get(first)["end_reason"] == "replaced"
    assert contracts.order_booked("user_a")["plan"] == "pro"
    assert refused(plan_change.page, LENA, "pro") == (409, "same_plan", None)


def test_the_smaller_ones_answer_got_lost(lena, clock):
    lena.at(20)
    lose_both(lena)
    assert click("starter")["order"]["state"] == "open"
    loop(clock)
    assert lena.order["state"] == "booked" and len(lena.mail.sent) == 1


@pytest.mark.parametrize("arrived", [True, False])
def test_withdrawn_before_we_knew_it_was_booked(lena, clock, arrived):
    """Stripe has the smaller price (or never got it): the old one stays."""
    lena.at(20)
    if arrived:
        lose_both(lena)
    else:
        lena.stripe.fail(f"POST /v1/subscriptions/{lena.sub}", 503)
    click("starter")
    assert plan_change.shut(closed(lena)) == arrived
    if not arrived:
        assert loop(clock, 200) == 1
    assert lena.price == PRICES["pro"] and lena.order["session_over"]
    assert lena.stripe.subs[lena.sub]["trial_end"] is None
    assert plan() == "pro" and lena.mail.sent == []


def test_a_booking_ends_with_the_contract(lena):
    lena.at(20)
    click("starter")
    accounts._tx(lambda c: contracts.end_tx(c, lena.sub, at=time.time(),
                                            reason="withdrawn"))
    assert lena.order["state"] == "closed"
    assert plan_change.undo_booked(lena.order["id"])


# ── when it isn't possible ───────────────────────────────────────────


def test_refusals(lena, shop, monkeypatch, clock):
    page = plan_change.page
    assert refused(page, LENA, "gold") == (400, "unknown_plan", None)
    assert refused(page, LENA, None) == (400, "unknown_plan", None)
    assert refused(page, User("user_b"), "studio") == (
        409, "no_contract", None)
    assert refused(page, LENA, "pro") == (409, "same_plan", None)
    monkeypatch.setenv("CLEO_SALE_PAUSED", "1")
    assert refused(page, LENA, "studio") == (503, "sale_closed", "paused")
    monkeypatch.delenv("CLEO_SALE_PAUSED")
    shop.stripe.prices[PRICES["studio"]]["tax_behavior"] = "exclusive"
    billing._price_cache.clear()
    assert refused(page, LENA, "studio") == (503, "sale_closed", "price_tax")
    assert refused(click, "starter", version="old") == (
        409, "texts_changed", None)
    assert refused(click, "starter", ticks={"start_now": True}) == (
        400, "tick_missing", "exports")
    assert refused(click, "starter", token="short") == (
        400, "invalid_payload", "token")
    assert lena.changes() == [] and len(contracts.orders_of("user_a")) == 1


@pytest.mark.parametrize("case,reason", [
    ("cancelled", "ending"), ("cancelled_at_stripe", "ending"),
    ("past_due", "unpaid"), ("month_over", "unpaid"),
    ("renewed_unheard", "unpaid"), ("elsewhere", "pending"),
    ("bank", "pending"), ("mail", "waiting")])
def test_blocked(lena, clock, case, reason):
    lena.at(7)
    sub = lena.stripe.subs[lena.sub]
    if case == "cancelled":
        accounts._tx(lambda c: contracts.ending_tx(
            c, lena.sub, lena.contract["period_end"]))
    elif case == "cancelled_at_stripe":
        sub.update(cancel_at_period_end=True)
    elif case == "past_due":
        sub["status"] = "past_due"
    elif case == "month_over":
        clock.set(lena.contract["period_end"] + 1)
    elif case == "renewed_unheard":
        lena.stripe.renew(lena.sub)
    elif case == "elsewhere":
        lena.stripe._set_price(sub, PRICES["starter"])
    elif case == "bank":
        lena.stripe.needs_approval = True
        click("studio")
    elif case == "mail":
        lena.mail.down = True
        click("studio")
    assert refused(plan_change.page, LENA, "starter") == (
        409, "change_blocked", reason)
    assert reason in plan_change.BLOCKED


def test_cancelled_between_page_and_charge(lena):
    """The end arrives while Stripe is asked for the amount."""
    lena.at(7)
    page = plan_change.page(LENA, "studio")
    end = lena.contract["period_end"]
    lena.stripe.before("create_preview", lambda: accounts._tx(
        lambda c: contracts.ending_tx(c, lena.sub, end)))
    assert refused(plan_change.place, LENA, {
        "plan": "studio", "version": page["version"], "token": "t" * 20,
        "ticks": {t: True for t in contract_texts.TICKS}}) == (
            409, "order_busy", None)
    assert lena.changes() == []


# ── a bigger plan withdrawn ──────────────────────────────────────────


def test_withdrawing_the_change(lena, client, clock):
    """Seven days of Studio: 15.80 stay, 30.97 go back, Pro again, first
    for the 24 days that were credited."""
    lena.at(7)
    lena.upload(64)
    click("studio")
    lena.upload(200)
    lena.at(14)
    quote = plan_change.undo_quote(lena.order["id"], clock.now)
    assert (quote["paid"], quote["kept"], quote["back"], quote["days"],
            quote["month_days"], quote["plan"], quote["credit_days"]) == (
                4677, 1580, 3097, 7, 31, "pro", 24)
    order = lena.order["id"]
    decl, _ = accounts._tx(lambda c: contracts.declaration_add_tx(c, {
        "kind": "withdraw", "via": "account", "dedupe_key": "x"}))
    got = plan_change.undo_upgrade(order, clock.now, decl["id"])
    assert got["back"] == 3097
    refund = contracts.refund_get(got["refund"])
    assert (refund["reason"], refund["amount"], refund["state"],
            refund["declaration_id"]) == (
                "change_withdrawn", 3097, "done", decl["id"])
    assert _went_back(lena) == 3097
    assert contracts.order_get(order)["end_reason"] == "withdrawn"
    assert plan() == "pro" and lena.contract["amount"] == 2999
    assert lena.contract["period_end"] == clock.now + 24 * DAY
    assert lena.left() == 240 - 64          # where her Pro month stopped
    assert lena.price == PRICES["pro"]
    # 7 days used and 24 credited: the renewal stays where it was.
    item = lena.stripe.subs[lena.sub]["items"]["data"][0]
    assert abs(item["current_period_end"] - clock.now - 24 * DAY) <= 1
    deliver(client, lena.stripe, reverse=True)
    assert plan() == "pro" and len(contracts.orders_of("user_a")) == 2
    # Pressed twice: the same answer, one refund.
    before = lena.contract
    assert plan_change.undo_upgrade(order, clock.now, decl["id"]) == got
    assert lena.contract == before
    assert len(contracts.refunds_of(order)) == 1
    # The days are over: Pro is charged, in full, and its minutes start.
    clock.forward(days=24, seconds=60)
    assert lena.stripe.renew(lena.sub)["total"] == 2999
    deliver(client, lena.stripe)
    assert lena.left() == 240 and plan() == "pro"


def test_withdrawing_while_stripe_is_down(lena, clock):
    lena.at(7)
    click("studio")
    lena.at(9)
    lena.stripe.down = True
    order = lena.order["id"]
    plan_change.undo_upgrade(order, clock.now)
    assert plan() == "pro" and lena.price == PRICES["studio"]
    assert refunds_() == [("change_withdrawn", 4677 - 452, "waiting")]
    # Nobody takes the price Stripe still has for a change made elsewhere.
    lena.stripe.down = False
    assert not plan_change._look_outside(lena.sub)
    loop(clock)
    assert lena.price == PRICES["pro"]
    assert (lena.stripe.subs[lena.sub]["trial_end"]
            == lena.contract["period_end"] == START + 33 * DAY)
    assert refunds_() == [("change_withdrawn", 4677 - 452, "done")]
    assert _went_back(lena) == 4677 - 452
    assert len(contracts.orders_of("user_a")) == 2


@pytest.mark.parametrize("ticks,unlocked", [(False, True), (True, False)])
def test_everything_back_without_tick_or_start(lena, clock, ticks, unlocked):
    lena.at(7)
    lena.mail.down = not unlocked
    click("studio")
    if not ticks:
        contracts.order_note(lena.order["id"], ticks={})
    lena.at(12)
    quote = plan_change.undo_quote(lena.order["id"], clock.now)
    assert (quote["kept"], quote["back"]) == (0, 4677)
    old_end = START + 31 * DAY
    plan_change.undo_upgrade(lena.order["id"], clock.now)
    assert plan() == "pro" and lena.price == PRICES["pro"]
    if not unlocked:            # her Pro month never stopped
        assert lena.contract["period_end"] == old_end
        assert lena.stripe.subs[lena.sub]["trial_end"] == old_end


def test_what_the_button_leaves_alone(lena, client, clock):
    lena.at(7)
    click("starter")
    assert plan_change.undo_quote(lena.order["id"], clock.now) is None
    click("studio")
    first = lena.order["id"]
    clock.set(lena.contract["period_end"] + 60)
    lena.stripe.renew(lena.sub)
    deliver(client, lena.stripe)
    assert refused(plan_change.undo_upgrade, first, clock.now)[:2] == (
        409, "conflict")
    assert plan() == "studio" and refunds_() == []
    assert plan_change.undo_quote("o_nothing", clock.now) is None


def test_a_bigger_plan_again_only_after_the_credited_days(lena, clock):
    lena.at(7)
    click("studio")
    plan_change.undo_upgrade(lena.order["id"], clock.now)
    clock.forward(60)
    assert refused(plan_change.page, LENA, "studio") == (
        409, "change_blocked", "credited")
    assert click("starter")["order"]["state"] == "booked"


def test_the_pause_holds_for_a_withdrawn_change(lena, clock, monkeypatch):
    lena.at(7)
    click("studio")
    plan_change.undo_upgrade(lena.order["id"], clock.now)
    monkeypatch.setenv("CLEO_REORDER_PAUSE_DAYS", "30")
    assert refused(plan_change.page, LENA, "starter")[:2] == (
        409, "order_pause")


# ── changed elsewhere ────────────────────────────────────────────────


def elsewhere(lena, price, **params):
    """A change on link.com or in the Dashboard."""
    lena.stripe._change(lena.stripe.subs[lena.sub], {
        "items": {"0": {"id": f"si_{lena.sub}", "price": PRICES[price]}},
        **params})


NEW_MONTH = {"proration_behavior": "always_invoice",
             "billing_cycle_anchor": {"type": "now"}}


@pytest.mark.parametrize("told", ["events", "backwards", "loop"])
def test_bigger_elsewhere(lena, client, clock, told):
    """An order without ticks, its mail, then the plan; one case."""
    lena.at(7)
    lena.upload(64)
    elsewhere(lena, "studio", **NEW_MONTH, proration_date=str(int(clock.now)))
    if told == "loop":
        billing.reconcile(clock.now)
        contract_loop.run_once(clock.now)
    else:
        deliver(client, lena.stripe, reverse=told == "backwards", twice=True)
    assert plan() == "studio" and lena.left() == 620
    order = lena.order
    assert (order["kind"], order["state"], order["ticks"],
            order["paid_amount"]) == ("upgrade", "done", {}, 4677)
    assert contracts.case_get("outside_change", order["id"])
    assert len(lena.mail.sent) == 1 and len(contracts.orders_of("user_a")) == 2
    assert plan_change.undo_quote(order["id"], clock.now)["back"] == 4677


def test_bigger_elsewhere_in_the_old_month(lena, client, clock):
    """Stripe kept the month: 7 days of 240 and 24 days of 630 a month."""
    lena.at(7)
    lena.upload(64)
    end = lena.contract["period_end"]
    sub = lena.stripe.subs[lena.sub]
    lena.stripe._set_price(sub, PRICES["studio"])
    inv = lena.stripe._invoice(sub, "subscription_update", [])
    from fakes import _line
    inv["lines"]["data"] = [
        _line(sub, -2322, int(clock.now), int(end), PRICES["pro"], True),
        _line(sub, 5419, int(clock.now), int(end), PRICES["studio"], True)]
    inv["total"] = 5419 - 2322
    lena.stripe._add_invoice(sub, inv)
    lena.stripe._settle_invoice(inv)
    lena.stripe._note("customer.subscription.updated", sub)
    deliver(client, lena.stripe, twice=True)
    assert plan() == "studio" and lena.contract["period_end"] == end
    assert lena.left() == round(630 - 7 / 31 * 390) - 64
    assert plan_change.undo_quote(lena.order["id"], clock.now) is None


def test_smaller_elsewhere(lena, client, clock):
    lena.at(7)
    elsewhere(lena, "starter", proration_behavior="none")
    deliver(client, lena.stripe, twice=True)
    assert plan() == "pro" and lena.order["state"] == "booked"
    assert lena.order["ticks"] == {} and len(lena.mail.sent) == 1
    clock.set(lena.contract["period_end"] + 60)
    lena.stripe.renew(lena.sub)
    deliver(client, lena.stripe)
    assert plan() == "starter" and lena.order["state"] == "done"


@pytest.mark.parametrize("wrong", [500, 400, 0, 429])
def test_taking_back_a_smaller_plan_survives_stripe(lena, clock, wrong):
    """Stripe keeps an error with the key for a day, a 500 too: the next
    try needs another one, or the smaller plan would start after all."""
    lena.at(7)
    click("starter")
    order = lena.order["id"]
    if wrong:
        lena.stripe.fail("POST /v1/subscriptions", wrong)
    else:
        lena.stripe.lose("POST /v1/subscriptions")
    with pytest.raises(billing.BillingProviderError):
        plan_change.undo_booked(order)
    assert contracts.order_get(order)["state"] == "booked"
    clock.forward(60)
    assert plan_change.undo_booked(order)
    assert contracts.order_get(order)["end_reason"] == "withdrawn"
    assert lena.price == PRICES["pro"]


def test_a_price_nobody_knows(lena, clock):
    """Nothing is granted for it, and it stands on the list once."""
    lena.at(7)
    lena.stripe.prices["price_other"] = {
        **lena.stripe.prices[PRICES["pro"]], "unit_amount": 100}
    lena.stripe._set_price(lena.stripe.subs[lena.sub], "price_other")
    billing.reconcile(clock.now)
    assert loop(clock) == 1
    assert plan() == "pro"
    assert contracts.case_get("outside_change", f"{lena.sub}:price_other")
    calls = len(lena.stripe.calls)
    assert loop(clock) == 0 and len(lena.stripe.calls) == calls
    assert loop(clock, 3600) == 0


# ── the routes, the mode, the log ────────────────────────────────────


def test_the_routes(client, shop, add_contract, bearer, fake_clerk):
    fake_clerk.set("user_a", "lena@example.com")
    add_contract("user_a", "pro")
    page = client.get("/billing/change?plan=studio", headers=bearer())
    assert page.status_code == 200 and page.json()["kind"] == "upgrade"
    assert page.headers["cache-control"] == "no-store"
    r = client.post("/billing/change", headers=bearer(), json={
        "plan": "studio", "version": page.json()["version"],
        "ticks": {t: True for t in contract_texts.TICKS}, "token": "a" * 20})
    assert r.status_code == 200, r.text
    assert r.json()["order"]["state"] == "done" and r.json()["url"] is None
    r = client.get("/billing/change?plan=studio", headers=bearer())
    assert (r.status_code, r.json()["detail"]) == (409, "same_plan")


def test_the_log_names_nobody(lena, clock, capsys):
    lena.at(7)
    lena.stripe.preview_off = 9
    refused(plan_change.page, LENA, "studio")
    lena.stripe.preview_off = 0
    lena.stripe.fail(f"POST /v1/subscriptions/{lena.sub}", 400)
    refused(click, "studio")
    lena.stripe.down = True
    refused(plan_change.page, LENA, "studio")
    out = capsys.readouterr().out
    assert "[contracts]" in out
    lines = [ln for ln in out.splitlines() if ln.startswith("[contracts]")]
    for secret in ("user_a", "lena", lena.sub, "cus_"):
        assert not any(secret in ln for ln in lines), secret


