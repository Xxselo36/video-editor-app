"""Cancelling and withdrawing (backend/declarations.py): every row of
design 8.2 and 8.3; a declaration survives everything that can go wrong
after it; nobody learns who is a customer."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from backend import (accounts, billing, contracts, declarations, orders,
                     plan_change)
from backend.auth import User
from fakes import deliver, open_order, pdf_text


def at(day, hour=10, month=12, year=2026):
    return datetime(year, month, day, hour, 12,
                    tzinfo=timezone.utc).timestamp()


BUY = at(15, 9)                 # 15 December 2026, 10:12 in Germany
JAN_15 = at(15, 9, 1, 2027)     # the paid month's end
LENA = "user.a@example.com"     # the address of user_a's order


@pytest.fixture
def world(shop, clock, monkeypatch):
    """The other parts' steps, recorded: `shut` (orders whose payment page
    is closed) and `undone` (booked changes taken back)."""
    shop.shut, shop.undone, shop.synced = [], [], []

    def shut(order):
        order_id = order if isinstance(order, str) else order["id"]
        assert contracts.order_get(order_id)["state"] == "closed"
        shop.shut.append(order_id)
        return True

    def undo(order_id):
        shop.undone.append(order_id)
        return contracts.order_move(order_id, "booked", "closed",
                                    end_reason="withdrawn") is not None
    monkeypatch.setattr(orders, "shut", shut)
    monkeypatch.setattr(plan_change, "shut", shut)
    monkeypatch.setattr(plan_change, "undo_booked", undo)
    monkeypatch.setattr(orders, "sync", lambda o: shop.synced.append(o))
    clock.set(BUY)
    shop.clock = clock
    return shop


def declare(kind, user="user_a", *, run=True, **fields):
    """One tap on the last button: (answer, row)."""
    body = {"name": "Lena Beispiel", "email": LENA, "lang": "de",
            "token": contracts.new_id("t"), **fields}
    form = declarations.read_form(kind, body, signed_in=user is not None)
    got = declarations.declare(kind, form, User(id=user) if user else None,
                               via="account" if user else "web")
    if run:
        declarations.apply(got["id"])
    return got, contracts.declaration_get(got["id"])


def cancel(user="user_a", **fields):
    return declare("cancel", user, **fields)


def withdraw(user="user_a", **fields):
    return declare("withdraw", user, **fields)


def order_of(contract):
    return contracts.order_get(contract["order_id"])


def fresh(contract):
    return contracts.contract_get(contract["subscription_id"])


def sub_of(shop, contract):
    return shop.stripe.subs[contract["subscription_id"]]


def came_back(shop):
    return sum(r["amount"] for r in shop.stripe.refunds.values()
               if r["status"] not in ("failed", "canceled"))


def open_needs():
    return [c["needs"] for c in contracts.cases()]


def granted(user="user_a"):
    ent = accounts.entitlement(user)
    return ent.plan if ent else None


def loop(shop, **ahead):
    if ahead:
        shop.clock.forward(**ahead)
    return declarations.run_due(shop.clock.now, time.monotonic() + 30)


def change(contract, kind, plan, **fields):
    """A later order of the same contract."""
    old = order_of(contract)
    state = fields.pop("state")
    fields.setdefault("from_plan", old["plan"])
    row = open_order("user_a", plan, at=time.time(), kind=kind,
                     subscription_id=contract["subscription_id"], **fields)
    if state != "open":
        row = contracts.order_move(row["id"], "open", state)
    return row


# ── cancelling: every row of design 8.2 ──────────────────────────────


def test_cancel_as_soon_as_possible(world, add_contract):
    contract = add_contract()
    world.clock.forward(days=7)
    got, row = cancel()
    assert got["effect"] == {
        "code": "ends", "ends_at": "2027-01-15T09:12:00Z", "later": False,
        "back": None, "kept": None, "price": None, "days": None,
        "month_days": None, "currency": None, "unsure": None,
        "start_by": None}
    assert got["declared"] == {
        "name": "Lena Beispiel", "email": LENA,
        "contract": "CleoCuts Pro, bestellt am 15. Dezember 2026",
        "type": "ordinary", "reason": None, "end": "soon"}
    assert sub_of(world, contract)["cancel_at_period_end"] is True
    assert (row["state"], row["needs"], row["ends_at"]) == ("applied", None,
                                                            JAN_15)
    assert fresh(contract)["ends_confirmed_at"] and granted() == "pro"
    [mail] = world.mail.sent
    assert (mail.to, mail.subject) == (LENA,
                                       "Deine Kündigung ist eingegangen")
    assert ("am 22. Dezember 2026 um 10:12 Uhr (deutsche Zeit) eingegangen"
            in mail.text)
    assert ("Dein Vertrag endet am 15. Januar 2027, 10:12 Uhr (deutsche "
            "Zeit).") in mail.text
    # The month is over: nothing more is charged.
    world.clock.set(JAN_15 + 60)
    assert world.stripe.renew(contract["subscription_id"]) is None
    assert open_needs() == []


@pytest.mark.parametrize("wish,ends", [
    ("2026-12-31", JAN_15), ("2027-01-15", JAN_15),
    ("2027-01-31", at(15, 9, 2, 2027)), ("2027-02-15", at(15, 9, 2, 2027)),
    ("2027-06-20", at(15, 9, 7, 2027))])
def test_cancel_for_a_day(world, add_contract, wish, ends):
    contract = add_contract()
    got, _ = cancel(end=wish)
    sub = sub_of(world, contract)
    later = ends > JAN_15
    assert got["effect"]["ends_at"] == accounts.iso(ends)
    assert got["effect"]["later"] is later
    assert sub["cancel_at"] == ends
    assert sub["cancel_at_period_end"] is (not later)
    text = world.mail.last().text
    assert ("Danach wird nichts mehr abgebucht" in text) is later
    assert ("Es wird nichts mehr abgebucht" in text) is not later


def test_a_contract_from_the_31st_ends_on_the_31st(world, add_contract):
    world.clock.set(at(31, 9, 1, 2027))
    contract = add_contract()
    cancel(end="2027-03-05")
    assert sub_of(world, contract)["cancel_at"] == at(31, 9, 3, 2027)


def test_cancel_for_good_cause(world, add_contract):
    contract = add_contract()
    got, row = cancel(type="extraordinary", reason="Kein Ton\nmehr.")
    assert got["effect"]["code"] == "ends_latest"
    assert got["declared"]["reason"] == "Kein Ton\nmehr."
    assert sub_of(world, contract)["cancel_at_period_end"] is True
    assert open_needs() == ["extraordinary"]
    text = world.mail.last().text
    assert "Grund: Kein Ton mehr." in text
    assert ("endet spätestens am 15. Januar 2027, 10:12 Uhr (deutsche Zeit). "
            "Wir prüfen") in text


def test_the_earlier_end_stays(world, add_contract):
    contract = add_contract()
    cancel()
    got, _ = cancel(end="2027-05-01")
    assert got["effect"]["ends_at"] == "2027-01-15T09:12:00Z"
    assert sub_of(world, contract)["cancel_at"] == JAN_15
    assert len(world.stripe.posts(contract["subscription_id"])) == 1
    # And an earlier wish moves a later one forward.
    other = add_contract("user_b")
    cancel("user_b", end="2027-05-01", email="user.b@example.com")
    cancel("user_b", email="user.b@example.com")
    assert sub_of(world, other)["cancel_at"] == JAN_15


def test_cancel_before_the_payment(world, add_order):
    order = add_order(at=BUY - 3600)
    got, row = cancel()
    assert world.synced == [order["id"]]        # paid a second ago counts
    assert got["effect"]["code"] == "order_over"
    assert got["effect"]["unsure"] is False
    after = contracts.order_get(order["id"])
    assert (after["state"], after["end_reason"]) == ("closed", "cancelled")
    assert after["next_at"] and world.shut == [order["id"]]
    assert ("Deine Bestellung vom 15. Dezember 2026, 09:12 Uhr (deutsche "
            "Zeit) ist beendet. "
            "Du hast nichts bezahlt und schuldest nichts."
            ) in world.mail.last().text
    assert open_needs() == [] and row["state"] == "applied"


def test_it_was_paid_a_second_ago(world, add_order, monkeypatch):
    """The payment is found before anything is decided: a contract, not an
    order nobody paid."""
    order = add_order(at=BUY)

    def sync(order_id):
        sub = world.stripe.sub("sub_9", user="user_a", created=int(BUY),
                               period_end=int(JAN_15))
        sub["metadata"]["order"] = order_id
        inv = world.stripe._bill(sub, "subscription_create")
        billing.store_subscription(sub, "user_a", BUY)
        accounts._tx(lambda conn: billing._month_tx(
            conn, "sub_9", billing.invoice_facts(inv)))
        contracts.order_move(order_id, "open", "paid", paid_at=BUY,
                             paid_amount=2999, paid_currency="EUR",
                             invoice_id=inv["id"], session_over=True)
    monkeypatch.setattr(orders, "sync", sync)
    got, _ = cancel()
    assert got["effect"]["code"] == "ends"
    assert contracts.order_get(order["id"])["state"] == "paid"
    assert world.stripe.subs["sub_9"]["cancel_at_period_end"] is True


def test_stripe_silent_before_the_payment(world, add_order, monkeypatch):
    add_order(at=BUY)

    def silent(order_id):
        raise billing.BillingProviderError(0, "no answer")
    monkeypatch.setattr(orders, "sync", silent)
    got, _ = cancel()
    assert got["effect"]["code"] == "order_over"
    assert got["effect"]["unsure"] is True      # the page is as careful
    text = world.mail.last().text
    assert "Du hast nichts bezahlt" not in text
    assert "bekommst du alles zurück" in text


@pytest.mark.parametrize("status", ["past_due", "unpaid", "paused"])
def test_cancel_while_a_payment_is_open(world, add_contract, status):
    """The running month isn't paid: over now, and nobody can collect it
    any more."""
    contract = add_contract()
    world.clock.set(JAN_15 + 3 * 86400)
    sub_id = contract["subscription_id"]
    inv = world.stripe.renew(sub_id, paid=False)
    sub_of(world, contract)["status"] = status
    billing.store_subscription(sub_of(world, contract), "user_a", time.time())
    got, row = cancel()
    assert got["effect"]["code"] == "ends"
    assert row["ends_at"] == world.clock.now and row["state"] == "applied"
    assert sub_of(world, contract)["status"] == "canceled"
    assert world.stripe._invoice_by_id(inv["id"])["status"] == "void"
    assert fresh(contract)["ended_at"] and granted() is None
    assert "Dein Vertrag ist beendet. Die letzte Zahlung hat nicht geklappt" \
        in world.mail.last().text


def test_the_open_payment_came_through_in_the_same_moment(world,
                                                          add_contract):
    contract = add_contract()
    world.clock.set(JAN_15 + 3 * 86400)
    inv = world.stripe.renew(contract["subscription_id"], paid=False)
    billing.store_subscription(sub_of(world, contract), "user_a", time.time())
    world.stripe.before("DELETE", lambda: world.stripe._settle_invoice(
        world.stripe._invoice_by_id(inv["id"])))
    cancel()
    assert came_back(world) == 2999
    [refund] = contracts.refunds_of(contract["order_id"])
    assert (refund["reason"], refund["invoice_id"]) == ("after_end",
                                                        inv["id"])


def test_cancel_without_a_contract(world):
    accounts.ensure_user("user_a", LENA)
    got, row = cancel()
    assert got["effect"]["code"] == "none"
    assert got["declared"]["contract"] == "CleoCuts-Abo, monatlich"
    assert open_needs() == ["no_contract"]
    assert ("Unter dieser E-Mail-Adresse finden wir keinen Vertrag. Antworte "
            "uns mit der E-Mail-Adresse, mit der du gekauft hast, oder mit "
            "der Rechnung von Link."
            ) in world.mail.last().text


def test_cancel_a_contract_that_is_over(world, add_contract):
    contract = add_contract()
    cancel()
    world.clock.set(JAN_15 + 60)
    # Stripe's event hasn't come yet: over all the same.
    got, _ = cancel()
    assert got["effect"]["ends_at"] == "2027-01-15T09:12:00Z"
    assert "schon seit dem 15. Januar 2027 beendet" in world.mail.last().text
    assert open_needs() == []
    assert fresh(contract)["ended_at"] is None


def test_a_renewal_we_have_not_heard_of(world, add_contract):
    """The month is over and the event about the new one is lost: it ends
    with the new month, not in the past, or the new month's payment would
    look like one after the end."""
    contract = add_contract()
    world.clock.set(JAN_15 + 7200)
    inv = world.stripe.renew(contract["subscription_id"])
    got, _ = cancel()
    assert got["effect"]["ends_at"] == "2027-02-15T09:12:00Z"
    facts = billing.invoice_facts(inv)
    assert accounts._tx(lambda conn: billing._month_tx(
        conn, contract["subscription_id"], facts)) is None
    assert came_back(world) == 0


def test_cancel_with_changes_waiting(world, add_contract):
    contract = add_contract()
    up = change(contract, "upgrade", "studio", state="open")
    cancel()
    assert contracts.order_get(up["id"])["state"] == "closed"
    assert world.shut == [up["id"]]
    assert "Dein Wechsel zu Studio fällt damit weg." in world.mail.last().text


@pytest.mark.parametrize("wish,falls", [("soon", True),
                                        ("2027-02-01", False)])
def test_cancel_with_a_smaller_plan_booked(world, add_contract, wish, falls):
    contract = add_contract()
    change(contract, "downgrade", "starter", state="booked",
           effective_at=JAN_15)
    cancel(end=wish)
    assert sub_of(world, contract)["cancel_at"] == (
        JAN_15 if falls else at(15, 9, 2, 2027))
    assert ("Wechsel zu Starter fällt" in world.mail.last().text) is falls


def test_cancel_right_after_a_bigger_plan_was_paid(world, add_contract):
    """The new month begins with the mail, but it is paid: it ends with
    that one."""
    contract = add_contract()
    world.clock.forward(days=7)
    start = world.clock.now
    sub = sub_of(world, contract)
    sub["items"]["data"][0].update(current_period_start=int(start),
                                   current_period_end=int(
                                       accounts.add_months(start, 1)))
    change(contract, "upgrade", "studio", state="paid", paid_at=start,
           paid_amount=4677, invoice_id="in_x", effective_at=start)
    got, _ = cancel()
    assert got["effect"]["ends_at"] == "2027-01-22T09:12:00Z"


# ── withdrawing: every row of design 8.3 ─────────────────────────────


@pytest.mark.parametrize("days,ticks,notice,kept,back,sentence", [
    (7, None, True, 677, 2322, "Wir erstatten 23,22 € (29,99 € minus 7 Tage)"),
    (1, None, True, 97, 2902, "Wir erstatten 29,02 € (29,99 € minus 1 Tag)"),
    (0, None, True, 0, 2999, "Wir erstatten 29,99 €, den vollen Preis"),
    (7, {}, True, 0, 2999, "Wir erstatten 29,99 €, den vollen Preis"),
    (7, None, False, 0, 2999, "Wir erstatten 29,99 €, den vollen Preis")])
def test_withdraw_in_time(world, add_contract, days, ticks, notice, kept,
                          back, sentence):
    more = {} if ticks is None else {"ticks": ticks}
    contract = add_contract(notice=notice, unlocked=notice, **more)
    order = order_of(contract)
    world.clock.forward(days=days)
    got, row = withdraw(order=order["id"])
    effect = got["effect"]
    assert (effect["code"], effect["kept"], effect["back"]) == (
        "refund", kept, back)
    # First the end, then the money.
    calls = [(c.method, c.path) for c in world.stripe.calls]
    ended = calls.index(("DELETE", "/v1/subscriptions/"
                                   + contract["subscription_id"]))
    assert ended < calls.index(("POST", "/v1/refunds"))
    assert came_back(world) == back
    assert contracts.refund_get(row["refund_id"])["state"] == "done"
    assert granted() is None and fresh(contract)["end_reason"] == "withdrawn"
    closed = order_of(contract)
    assert (closed["state"], closed["end_reason"]) == ("closed", "withdrawn")
    [mail] = world.mail.sent
    assert mail.subject == "Dein Widerruf ist eingegangen"
    assert sentence in mail.text and "„Ich widerrufe diesen Vertrag.“" in (
        mail.text)
    assert open_needs() == [] and row["state"] == "applied"
    # Stripe tells us about all of it: nothing changes.
    world.stripe.events and None
    assert contracts.last_undone("user_a") == world.clock.now


def test_the_last_day_and_the_day_after(world, add_contract):
    contract = add_contract()
    assert orders.last_day(order_of(contract)).isoformat() == (
        "2026-12-29")
    world.clock.set(at(30, 11))         # past noon: over on Hawaii, too
    got, row = withdraw()
    assert got["effect"]["code"] == "check"
    assert got["effect"]["ends_at"] == "2027-01-15T09:12:00Z"
    assert open_needs() == ["late"] and came_back(world) == 0
    assert sub_of(world, contract)["cancel_at_period_end"] is True
    assert granted() == "pro"
    text = world.mail.last().text
    assert "Diese E-Mail bestätigt nur den Eingang." in text
    assert "endet spätestens am 15. Januar 2027" in text
    # On the last evening in Lisbon it is the 30th here: in time.
    other = add_contract("user_b", at=BUY)
    world.clock.set(at(29, 23))
    got, _ = withdraw("user_b", email="user.b@example.com")
    assert got["effect"]["code"] == "refund"
    assert fresh(other)["ended_at"]


def test_withdraw_before_the_payment(world, add_order):
    order = add_order(at=BUY)
    got, _ = withdraw()
    assert got["effect"]["code"] == "order_over"
    assert contracts.order_get(order["id"])["end_reason"] == "withdrawn"
    assert world.shut == [order["id"]]


def test_withdraw_a_payment_we_only_half_know(world, add_contract):
    """The subscription is there, the order isn't marked paid yet: over,
    and orders.shut gives everything back."""
    contract = add_contract(notice=False, unlocked=False)
    order = order_of(contract)
    contracts.order_note(order["id"], paid_at=None, paid_amount=None,
                         invoice_id=None, session_over=False)
    contracts.order_move(order["id"], "paid", "open")
    got, row = withdraw()
    assert (got["effect"]["code"], got["effect"]["back"]) == ("refund", 2999)
    assert world.shut == [order["id"]] and row["refund_id"] is None
    assert sub_of(world, contract)["status"] == "canceled"


def test_withdraw_a_booked_smaller_plan(world, add_contract):
    contract = add_contract()
    down = change(contract, "downgrade", "starter", state="booked",
                  effective_at=JAN_15)
    world.clock.forward(days=20)        # late, but nothing has begun
    got, _ = withdraw(order=down["id"])
    assert got["effect"]["code"] == "change_undone"
    assert world.undone == [down["id"]] and granted() == "pro"
    assert ("Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro läuft "
            "weiter.") in world.mail.last().text
    assert sub_of(world, contract)["cancel_at"] is None


def test_withdraw_the_contract_with_a_smaller_plan_booked(world,
                                                          add_contract):
    contract = add_contract()
    down = change(contract, "downgrade", "starter", state="booked",
                  effective_at=JAN_15)
    world.clock.forward(days=7)
    got, _ = withdraw(order=contract["order_id"])
    assert got["effect"]["back"] == 2322
    assert contracts.order_get(down["id"])["end_reason"] == "contract_over"
    assert world.undone == []


@pytest.mark.parametrize("kind,plan,state", [
    ("upgrade", "studio", "done"), ("upgrade", "studio", "paid"),
    ("downgrade", "starter", "done")])
def test_withdraw_a_change_that_has_started(world, add_contract, kind, plan,
                                            state):
    """The old plan has to come back: by hand."""
    contract = add_contract()
    world.clock.forward(3600)
    up = change(contract, kind, plan, state=state)
    got, row = withdraw()               # the newest that is in time
    assert row["order_id"] == up["id"]
    assert (got["effect"]["code"], got["effect"]["ends_at"]) == ("check",
                                                                 None)
    assert open_needs() == ["change_withdrawn"]
    assert came_back(world) == 0 and granted() == "pro"
    assert sub_of(world, contract)["cancel_at"] is None


def test_withdraw_a_change_that_waits_for_the_bank(world, add_contract):
    contract = add_contract()
    up = change(contract, "upgrade", "studio", state="open")
    got, _ = withdraw(order=up["id"])
    assert got["effect"]["code"] == "order_over"
    assert world.shut == [up["id"]] and granted() == "pro"
    assert "Dein Tarif Pro läuft weiter." in world.mail.last().text
    assert fresh(contract)["ends_at"] is None


def test_withdraw_the_contract_after_a_change(world, add_contract):
    contract = add_contract()
    change(contract, "upgrade", "studio", state="done")
    got, _ = withdraw(order=contract["order_id"])
    assert (got["effect"]["code"], got["effect"]["ends_at"]) == (
        "check", "2027-01-15T09:12:00Z")
    assert open_needs() == ["after_change"] and came_back(world) == 0


def test_withdraw_nothing(world):
    accounts.ensure_user("user_a", LENA)
    got, _ = withdraw()
    assert got["effect"]["code"] == "none"
    assert open_needs() == ["no_contract"]


# ── fits nobody, and yet it may be somebody's ────────────────────────


@pytest.mark.parametrize("bought, typed, name", [
    ("lena@example.com", "lena+shop@example.com", "L."),
    ("lena+shop@example.com", "Lena@example.com", "L."),
    ("lena+a@example.com", "lena+b@example.com", "L."),
    ("hollow.lobbies@icloud.example", "lena@example.com", "lena  BEISPIEL"),
    ("hollow.lobbies@icloud.example", "lena@example.com", "Beispiel, Lena"),
], ids=["tag typed", "tag bought", "two tags", "the name", "name reversed"])
@pytest.mark.parametrize("say", [cancel, withdraw])
def test_a_contract_that_may_be_meant_is_a_hint(world, add_contract, say,
                                                bought, typed, name):
    """Bought with another address than the one typed now: nothing is
    decided by that, the contract runs on, and the owner is told whose it
    may be. Whoever typed it learns nothing."""
    contract = add_contract(email=bought, email_norm=bought)
    add_contract("user_b", name="Kim Muster")
    got, row = say(None, email=typed, name=name)
    assert got["effect"]["code"] == "in_mail"
    assert (row["needs"], row["effect"], row["user_id"]) == ("similar",
                                                             "none", None)
    assert row["numbers"]["similar"] == [contract["order_id"]]
    assert fresh(contract)["ends_at"] is None and granted() == "pro"
    [mail] = world.mail.sent
    assert "finden wir keinen Vertrag" in mail.text
    assert "Pro" not in mail.text and "hollow" not in mail.text
    # It waits for the owner, not among what fits nobody.
    assert contracts.cases_count()["open"] == 1


def test_signed_in_with_another_account_than_the_contracts(world,
                                                           add_contract):
    contract = add_contract(email="hollow@icloud.example",
                            email_norm="hollow@icloud.example")
    accounts.ensure_user("user_b", "lena@example.com")
    got, row = cancel("user_b", email="lena@example.com")
    assert got["effect"]["code"] == "none"      # to them nothing is new
    assert row["numbers"]["similar"] == [contract["order_id"]]
    assert row["needs"] == "similar"


@pytest.mark.parametrize("typed", [
    {"name": "Lena"}, {"name": "Max Beispiel"}, {"name": "…"},
    {"name": "Max", "email": "lena@example.net"},
    {"name": "Max", "email": "+user.a@example.com"},
    {"name": "Max", "email": "user.a.b@example.com"}])
def test_what_is_only_a_little_alike_is_no_hint(world, add_contract, typed):
    add_contract()
    cancel(None, **{"email": "somebody@example.org", **typed})
    assert open_needs() == ["no_contract"]


def test_a_contract_that_ends_anyway_is_no_hint(world, add_contract):
    """A cancellation has nothing left to do there; a withdrawal has, for as
    long as there is time for it."""
    contract = add_contract()
    cancel()
    cancel(None, email="other@example.org")
    assert open_needs() == ["no_contract"]
    withdraw(None, email="other@example.org")
    assert open_needs() == ["similar", "no_contract"]
    world.clock.forward(days=20)
    withdraw(None, email="another@example.org")
    assert open_needs() == ["similar", "no_contract", "no_contract"]
    assert fresh(contract)["ended_at"] is None


def test_withdraw_somebody_elses_order(world, add_contract):
    add_contract()
    other = add_contract("user_b")
    with pytest.raises(HTTPException) as e:
        withdraw(order=other["order_id"])
    assert e.value.detail == {"code": "invalid_payload", "field": "order"}
    assert fresh(other)["ended_at"] is None


def test_withdraw_again_much_later(world, add_contract):
    """Another tab, eleven minutes on: the same numbers, no second refund,
    and nothing for the owner."""
    add_contract()
    world.clock.forward(days=7)
    first, _ = withdraw()
    world.clock.forward(660)
    again, row = withdraw()
    assert again["effect"]["back"] == first["effect"]["back"] == 2322
    assert "23,22 €" in world.mail.last().text
    assert came_back(world) == 2322 and open_needs() == []
    assert row["state"] == "applied"


def test_withdraw_after_cancelling(world, add_contract):
    contract = add_contract()
    cancel()
    world.clock.forward(days=7)
    got, _ = withdraw()
    assert got["effect"]["back"] == 2322
    assert sub_of(world, contract)["status"] == "canceled"


def test_the_notice_came_weeks_late(world, add_contract):
    """Paid on 15 December, the mail only went out on 10 January, a second
    month was charged: the share counts from the unlocking, the second
    month goes back whole."""
    contract = add_contract(notice=False, unlocked=False)
    order, sub_id = order_of(contract), contract["subscription_id"]
    unlocked = at(10, 9, 1, 2027)

    def _do(conn):
        contracts.notice_tx(conn, order["id"], unlocked, "mail")
        paid = contracts.order_move(order["id"], "paid", "done", conn=conn,
                                    active_at=unlocked)
        contracts.grant_tx(conn, sub_id, paid, at=unlocked)
    accounts._tx(_do)
    world.clock.set(JAN_15 + 60)
    inv = world.stripe.renew(sub_id)
    accounts._tx(lambda conn: billing._month_tx(
        conn, sub_id, billing.invoice_facts(inv)))
    world.clock.set(at(18, 9, 1, 2027))
    got, _ = withdraw()
    assert (got["effect"]["days"], got["effect"]["kept"]) == (8, 774)
    assert came_back(world) == 2999 - 774 + 2999
    assert "bekommst du ganz zurück" in world.mail.last().text


# ── signed out ───────────────────────────────────────────────────────


def test_signed_out_the_answer_is_always_the_same(world, client,
                                                  add_contract, add_order):
    add_contract()
    add_order("user_b")
    answers = []
    for n, email in enumerate((LENA, "user.b@example.com",
                               "nobody@example.com")):
        for path in ("cancel", "withdraw"):
            r = client.post(f"/contract/{path}", json={
                "name": "Lena Beispiel", "email": email, "lang": "de",
                "token": f"token-token-{n}-{path}"},
                headers={"X-Real-IP": f"203.0.113.{n}"})
            assert r.status_code == 200
            body = r.json()
            assert body.pop("receipt").startswith("d_")
            assert body["declared"].pop("email") == email
            answers.append((path, body))
    for path in ("cancel", "withdraw"):
        first, *others = [b for p, b in answers if p == path]
        assert first["effect"] == {
            "code": "in_mail", "ends_at": None, "back": None, "kept": None,
            "price": None, "days": None, "month_days": None,
            "currency": None, "later": None, "unsure": None,
            "start_by": None}
        assert others == [first, first]


def test_signed_out_a_cancellation_works(world, add_contract):
    contract = add_contract()
    _, row = cancel(None)
    assert row["effect"] == "ends" and row["user_id"] == "user_a"
    assert sub_of(world, contract)["cancel_at_period_end"] is True
    [mail] = world.mail.sent
    assert mail.to == LENA and "endet am 15. Januar 2027" in mail.text
    assert "CleoCuts Pro, bestellt am 15. Dezember 2026" in mail.text
    assert open_needs() == []


def test_signed_out_a_withdrawal_takes_no_plan_away(world, add_contract):
    contract = add_contract()
    _, row = withdraw(None)
    assert open_needs() == ["signed_out"] and granted() == "pro"
    assert sub_of(world, contract)["cancel_at_period_end"] is True
    assert came_back(world) == 0
    assert "Wir prüfen deinen Widerruf" in world.mail.last().text


def test_signed_out_before_the_payment(world, add_order):
    order = add_order()
    withdraw(None)
    assert contracts.order_get(order["id"])["state"] == "closed"
    assert world.shut == [order["id"]]


def test_the_address_given_to_stripe_fits_too(world, add_contract,
                                              fake_clerk):
    """Ordered with one address, paid with another: both find it, and the
    account's own hears of it as well."""
    contract = add_contract()
    contracts.contract_note(contract["subscription_id"],
                            buyer_email="lena@pay.example",
                            email_norm="lena@pay.example")
    _, row = cancel(None, email="Lena@Pay.example")
    assert row["subscription_id"] == contract["subscription_id"]
    typed, own = world.mail.sent
    assert (typed.to, own.to) == ("Lena@pay.example", LENA)
    assert "Sie kam mit der E-Mail-Adresse Lena@pay. example." in own.text
    assert "Sie kam mit" not in typed.text
    assert "Warst du das nicht? Dann antworte" in own.text


def test_an_address_nobody_verified_finds_nothing(world, add_contract):
    contract = add_contract()
    accounts.set_identity("user_a", "victim@example.com", False)
    _, row = cancel(None, email="victim@example.com")
    assert row["effect"] == "none"
    assert fresh(contract)["ends_at"] is None


def test_one_address_with_two_contracts(world, add_contract):
    one, two = add_contract(), add_contract("user_b")
    for c in (one, two):
        contracts.contract_note(c["subscription_id"],
                                email_norm="both@example.com")
    cancel(None, email="both@example.com")
    assert open_needs() == ["several"]
    for c in (one, two):
        assert sub_of(world, c)["cancel_at_period_end"] is True
    assert "gehören mehrere Verträge" in world.mail.sent[0].text
    assert {m.to for m in world.mail.sent} == {
        "both@example.com", LENA, "user.b@example.com"}


def test_signed_in_with_the_other_account(world, add_contract):
    """An account that never ordered, and the address of the one that did:
    treated as signed out, whether or not it fits."""
    contract = add_contract()
    accounts.ensure_user("user_x", "x@example.com")
    got, _ = cancel("user_x")
    assert got["effect"]["code"] == "in_mail"
    assert fresh(contract)["ends_at"] == JAN_15
    got, _ = cancel("user_x", email="nobody@example.com")
    assert got["effect"]["code"] == "in_mail"
    got, _ = cancel("user_x", email="x@example.com")
    assert got["effect"]["code"] == "none"


def test_signed_in_with_another_address_typed(world, add_contract):
    add_contract()
    got, _ = cancel(email="other@example.com")
    assert got["effect"]["code"] == "ends"
    assert [m.to for m in world.mail.sent] == ["other@example.com", LENA]


# ── the form ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind,body,field", [
    ("cancel", {"name": " "}, "name"), ("cancel", {"name": None}, "name"),
    ("cancel", {"name": "x" * 101}, "name"),
    ("cancel", {"email": "lena"}, "email"),
    ("cancel", {"email": "a@example.com, b@example.com"}, "email"),
    ("cancel", {"email": "l" * 250 + "@example.com"}, "email"),
    ("cancel", {"type": "maybe"}, "type"),
    ("cancel", {"type": "extraordinary"}, "reason"),
    ("cancel", {"type": "extraordinary", "reason": "x" * 1001}, "reason"),
    ("cancel", {"end": "2026-12-13"}, "end"),
    ("cancel", {"end": "31.12.2026"}, "end"),
    ("cancel", {"end": "2099-01-01"}, "end"),
    ("cancel", {"end": 7}, "end"),
    ("withdraw", {"name": ""}, "name")])
def test_the_field_that_is_wrong(world, client, kind, body, field):
    r = client.post(f"/contract/{kind}", json={
        "name": "Lena", "email": LENA, "lang": "de",
        "token": "token-token-token", **body})
    assert r.status_code == 400
    assert (r.json()["code"], r.json()["params"]["field"]) == (
        "invalid_payload", field)
    assert "lena" not in r.text.lower()
    assert contracts.cases(False) == []


def test_today_is_a_day_to_end_wherever_it_is_today(world):
    world.clock.set(at(15, 23))         # 16 December, 00:12 in Germany
    form = {"name": "L", "email": LENA}
    for today in ("2026-12-16", "2026-12-15"):      # the 15th in Lisbon
        assert declarations.read_form("cancel", {**form, "end": today})
    with pytest.raises(HTTPException):
        declarations.read_form("cancel", {**form, "end": "2026-12-14"})


def test_a_mistake_of_our_page_keeps_nobody(world, client):
    r = client.post("/contract/cancel", json={
        "name": "Lena", "email": LENA, "lang": "xx", "token": 7})
    assert r.status_code == 200 and r.json()["declared"]["type"] == "ordinary"


def test_signed_in_without_a_name(world, client, bearer, add_contract):
    """Stripe told us none: the page asks for none."""
    add_contract(name=None)
    world.clock.set(int(time.monotonic()) and BUY)
    form = {"email": LENA, "lang": "de"}
    assert client.post("/contract/cancel", json=form).status_code == 400
    got = declarations.read_form("cancel", form, signed_in=True)
    assert got["name"] == ""
    _, row = cancel(name=None)
    assert row["name"] is None
    assert "Name:" not in world.mail.last().text


# ── double taps ──────────────────────────────────────────────────────


def test_a_double_tap_is_one_declaration(world, add_contract):
    add_contract()
    world.clock.forward(days=7)
    gate, got = threading.Barrier(8), []

    def tap():
        gate.wait()
        got.append(withdraw(token="token-of-this-page")[0])
    threads = [threading.Thread(target=tap) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({g["id"] for g in got}) == 1 and len(got) == 8
    assert came_back(world) == 2322 and len(world.mail.sent) == 1


@pytest.mark.parametrize("user", ["user_a", None])
def test_the_page_loaded_again_and_sent_again(world, add_contract, user):
    add_contract()
    first, _ = cancel(user)
    world.clock.forward(300)
    assert cancel(user)[0]["id"] == first["id"]
    # Corrected, or after ten minutes: another one.
    assert cancel(user, name="Lena B.")[0]["id"] != first["id"]
    world.clock.forward(301)
    assert cancel(user)[0]["id"] != first["id"]


def test_taken_back_in_the_portal_and_cancelled_again(world, add_contract):
    """Within ten minutes and word for word the same: still a new one, or
    it would be lost."""
    contract = add_contract()
    first, _ = cancel()
    world.clock.forward(60)
    sub = sub_of(world, contract)
    sub.update(cancel_at=None, cancel_at_period_end=False)
    billing.store_subscription(sub, "user_a", world.clock.now)
    assert fresh(contract)["ends_at"] is None
    world.clock.forward(60)
    again, _ = cancel()
    assert again["id"] != first["id"]
    assert sub["cancel_at_period_end"] is True


def test_another_contract_chosen_on_the_same_page(world, add_contract):
    contract = add_contract()
    world.clock.forward(3600)
    down = change(contract, "downgrade", "starter", state="booked",
                  effective_at=JAN_15)
    one, _ = withdraw(order=down["id"], token="token-of-this-page")
    two, _ = withdraw(order=contract["order_id"], token="token-of-this-page")
    assert (one["effect"]["code"], two["effect"]["code"]) == (
        "change_undone", "refund")


def test_no_copy_to_an_address_nobody_verified(world, add_contract):
    add_contract()
    accounts.set_identity("user_a", "wrong@example.com", False)
    cancel(email="other@example.com")
    assert [m.to for m in world.mail.sent] == ["other@example.com", LENA]


def test_the_same_token_of_somebody_else(world, add_contract):
    add_contract()
    one, _ = cancel(token="token-of-this-page")
    two, row = cancel("user_b", token="token-of-this-page",
                      email="user.b@example.com")
    assert one["id"] != two["id"] and row["effect"] == "in_mail" or (
        row["effect"] == "none")


# ── what goes wrong after it ─────────────────────────────────────────


@pytest.mark.parametrize("trouble", ["down", "offline"])
def test_stripe_is_silent(world, add_contract, trouble, caplog):
    contract = add_contract()
    world.clock.forward(days=7)
    setattr(world.stripe, trouble, True)
    got, row = withdraw()
    assert got["effect"]["back"] == 2322        # the answer stands
    assert len(world.mail.sent) == 1            # and the receipt is out
    assert row["state"] == "new" and granted() is None
    assert contracts.refund_get(row["refund_id"])["state"] == "waiting"
    waits = []
    for _ in range(6):
        due = contracts.declaration_get(row["id"])["next_at"]
        waits.append(due - world.clock.now)
        world.clock.set(due)
        with pytest.raises(billing.BillingProviderError):
            loop(world)
    assert waits == [60, 120, 300, 900, 3600, 3600]
    assert open_needs() == ["stripe_failed"]
    assert any(row["id"] in r.message for r in caplog.records)
    assert "lena" not in caplog.text.lower()
    setattr(world.stripe, trouble, False)
    assert loop(world, seconds=3600) == 1
    assert sub_of(world, contract)["status"] == "canceled"
    assert came_back(world) == 2322
    assert open_needs() == []                   # nothing left to look at


def test_the_process_dies_after_the_answer(world, add_contract):
    contract = add_contract()
    got, row = cancel(run=False)
    assert fresh(contract)["ends_at"] == JAN_15 and world.stripe.calls == []
    assert loop(world) == 0                     # the first try is on its way
    assert loop(world, seconds=61) == 1
    assert sub_of(world, contract)["cancel_at_period_end"] is True


def test_it_dies_between_the_end_and_the_money(world, add_contract,
                                               monkeypatch):
    contract = add_contract()
    world.clock.forward(days=7)
    real = declarations.refunds.release

    def die(refund_id):
        raise SystemExit
    monkeypatch.setattr(declarations.refunds, "release", die)
    with pytest.raises(SystemExit):
        withdraw()
    assert sub_of(world, contract)["status"] == "canceled"
    monkeypatch.setattr(declarations.refunds, "release", real)
    assert loop(world, seconds=61) == 1
    assert came_back(world) == 2322
    assert world.stripe.paths("DELETE").count(
        f"/v1/subscriptions/{contract['subscription_id']}") == 1


def test_the_mail_service_is_down(world, add_contract):
    contract = add_contract()
    world.mail.down = True
    _, row = cancel()
    assert row["state"] == "applied"
    assert sub_of(world, contract)["cancel_at_period_end"] is True
    [mail] = [contracts.mail_get(m) for m in row["numbers"]["mails"]]
    assert mail["state"] == "queued"


def test_stripe_is_silent_until_the_month_is_over(world, add_contract):
    """Declared on the last evening, told to Stripe the next day: Stripe has
    charged another month by then. It goes back."""
    contract = add_contract()
    world.clock.set(JAN_15 - 1800)
    world.stripe.down = True
    got, row = cancel()
    assert got["effect"]["ends_at"] == "2027-01-15T09:12:00Z"
    world.stripe.down = False
    world.clock.set(JAN_15 + 7200)
    world.stripe.renew(contract["subscription_id"])
    assert loop(world) == 1
    assert sub_of(world, contract)["status"] == "canceled"
    assert came_back(world) == 2999 and granted() is None


def test_ended_at_stripe_meanwhile(world, add_contract):
    contract = add_contract()
    _, row = cancel(run=False)
    world.stripe._cancel(sub_of(world, contract))
    assert declarations.apply(row["id"]) is True
    assert fresh(contract)["ended_at"]


def test_the_undoing_of_a_booked_plan_is_repeated(world, add_contract,
                                                  monkeypatch):
    contract = add_contract()
    down = change(contract, "downgrade", "starter", state="booked",
                  effective_at=JAN_15)
    real = plan_change.undo_booked
    monkeypatch.setattr(plan_change, "undo_booked", lambda o: False)
    _, row = withdraw(order=down["id"])
    assert (row["state"], row["last_error"]) == ("new", "undo_booked")
    monkeypatch.setattr(plan_change, "undo_booked", real)
    assert loop(world, seconds=61) == 1
    assert contracts.order_get(down["id"])["state"] == "closed"


def test_charged_after_a_declared_end(world, client, add_contract):
    """Before Stripe had the end: the subscription ends, the whole invoice
    goes back, and the owner sees it."""
    contract = add_contract()
    _, row = cancel(run=False)
    sub = sub_of(world, contract)
    world.clock.set(JAN_15 + 60)
    inv = world.stripe.renew(contract["subscription_id"])
    deliver(client, world.stripe, twice=True)
    assert open_needs() == ["charged_after_end"]
    [refund] = contracts.refunds_of(contract["order_id"])
    assert (refund["invoice_id"], refund["amount"], refund["state"]) == (
        inv["id"], 2999, "done")
    assert declarations.apply(row["id"]) is True
    assert came_back(world) == 2999 and sub["status"] == "canceled"


def test_stripes_events_change_nothing_afterwards(world, client,
                                                  add_contract):
    contract = add_contract()
    withdraw()                                  # day 0: everything back
    before = (fresh(contract), order_of(contract))
    deliver(client, world.stripe, twice=True, reverse=True)
    assert came_back(world) == 2999
    after = (fresh(contract), order_of(contract))
    assert [(a["ended_at"], a["end_reason"]) for a in after] == [
        (b["ended_at"], b["end_reason"]) for b in before]
    assert open_needs() == []


# ── receipts ─────────────────────────────────────────────────────────


def test_a_strangers_address_gets_ten_mails_a_day(world, add_contract):
    """The declaration counts every time; only the mail is held back."""
    contract = add_contract()
    for n in range(12):
        cancel(None, name=f"Person {n}")
    assert len(world.mail.to(LENA)) == 10
    assert open_needs() == ["mail_held"]
    assert len([c for c in contracts.cases(False)
                if c["kind"] == "cancel"]) == 12
    assert fresh(contract)["ends_at"] == JAN_15


@pytest.mark.parametrize("lang,name,words", [
    ("de", "CleoCuts-Kuendigung-2026-12-15.pdf",
     ("Kündigung eingegangen", "15. Dezember 2026, 10:12 Uhr",
      "Außerordentlich, aus wichtigem Grund", "31. Dezember 2026",
      "CleoCuts-Abo, monatlich", "Seite 1 von 1")),
    ("en", "CleoCuts-Cancellation-2026-12-15.pdf",
     ("Cancellation received", "15 December 2026, 10:12",
      "Extraordinary, for good cause", "31 December 2026", "Page 1 of 1"))])
def test_the_receipt_to_download(world, client, add_contract, lang, name,
                                 words):
    add_contract()
    got, _ = cancel(None, lang=lang, end="2026-12-31", type="extraordinary",
                    reason="Kein Ton <b>mehr</b>, siehe http://x.example")
    r = client.get("/contract/receipt", params={"t": got["receipt"]})
    assert r.status_code == 200
    assert name in r.headers["content-disposition"]
    text = pdf_text(r.content)
    for word in (*words, "Lena Beispiel", LENA, "<b>mehr</b>"):
        assert word in text, word
    # Nothing of what we know beyond the form.
    assert "Pro" not in text and "Januar" not in text


@pytest.mark.parametrize("token", ["", "x", "d_1.abc", "ü.ü", None])
def test_a_wrong_receipt(world, client, token):
    good, _ = cancel(None)
    decl_id, _, mark = good["receipt"].partition(".")
    for t in (token or "", f"{decl_id}.{'0' * 40}", decl_id,
              f"d_{'0' * 20}.{mark}", good["receipt"] + "0"):
        r = client.get("/contract/receipt", params={"t": t})
        assert (r.status_code, r.json()["code"]) == (404, "not_found")


def test_nothing_personal_in_the_logs(world, client, add_contract, capsys,
                                      caplog):
    contract = add_contract()
    world.stripe.fail("POST /v1/subscriptions", 500)
    cancel(None, type="extraordinary", reason="Geheim")
    withdraw(None, email="nobody@example.com")
    out = (capsys.readouterr().out + caplog.text).lower()
    for secret in ("lena", "nobody", "geheim", "example.com", "user_a",
                   contract["subscription_id"]):
        assert secret not in out
