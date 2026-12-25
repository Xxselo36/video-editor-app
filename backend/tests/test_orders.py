"""Ordering a plan (backend/orders.py): the click, the payment, the
unlocking, the end of what nobody paid.

First what would cost money or a lawsuit: paid twice, started without the
contract mail, "not paid" said about something that was paid, money kept
for an order that was over."""
from __future__ import annotations

import hashlib
import threading
import time

import pytest

from backend import (accounts, billing, contract_loop, contract_texts,
                     contracts, identity, mailer, orders, plan_change)
from conftest import add_sub
from fakes import deliver, pdf_text, post_event


@pytest.fixture
def api(shop):
    return shop.stripe


@pytest.fixture
def order(click):
    """order(...): a click that must work; the order's row."""
    def _order(*args, **kwargs):
        r = click(*args, **kwargs)
        assert r.status_code == 200, r.text
        return contracts.order_get(r.json()["order"]["id"])
    return _order


def plan_of(user: str = "user_a") -> str | None:
    ent = accounts.entitlement(user)
    return ent.plan if ent else None


def state(o: dict) -> str:
    return contracts.order_get(o["id"])["state"]


def minute() -> None:
    contract_loop.run_once()


def refunds_of(o: dict) -> list[tuple]:
    return [(r["reason"], r["amount"], r["state"])
            for r in contracts.refunds_of(o["id"])]


def asked_about_payment(api) -> int:
    """Calls about checkout sessions (the loop's other parts have calls of
    their own)."""
    return len([p for p in api.paths() if "/checkout/sessions" in p])


def alive(api) -> list[str]:
    return [s["id"] for s in api.subs.values() if s["status"] == "active"]


# ── a purchase ───────────────────────────────────────────────────────


def test_a_purchase(client, shop, api, click, bearer, clock):
    r = click()
    body = r.json()
    assert body["url"] == api.checkout_url
    assert body["order"]["state"] == "open"
    assert body["order"]["texts"]["title"] == "Bestellt, noch nicht bezahlt"
    o = contracts.order_get(body["order"]["id"])
    [first] = shop.mail.sent
    assert first.to == "lena@example.com" and api.checkout_url in first.text
    assert plan_of() is None
    clock.forward(120)
    api.pay()
    deliver(client, api)
    got = contracts.order_get(o["id"])
    assert got["state"] == "done" and got["notice_how"] == "mail"
    assert got["paid_amount"] == 2999 and got["paid_currency"] == "EUR"
    assert plan_of() == "pro"
    [_, second] = shop.mail.sent
    assert second.to == "lena@example.com"
    assert set(second.attachments) == {"AGB.pdf", "Widerrufsbelehrung.pdf"}
    contract = contracts.contract_of("user_a")
    assert contract["buyer_name"] == "Lena Beispiel"
    assert contract["period_start"] == clock.now
    assert contract["period_end"] == accounts.add_months(clock.now, 1)
    now = client.get("/billing/orders/current", headers=bearer()).json()
    assert now["order"]["state"] == "done"
    assert now["order"]["mail"] == "accepted"


@pytest.mark.parametrize("how", ["reverse", "twice", "lost", "one", "loop"])
def test_paid_once_however_the_events_come(client, shop, api, order, bearer,
                                           clock, how):
    o = order()
    api.pay()
    if how in ("reverse", "twice"):
        deliver(client, api, **{how: True})
    elif how == "one":
        deliver(client, api, only="checkout.session")
    else:
        api.events.clear()
        if how == "lost":       # the page after Stripe asks
            client.get("/billing/orders/current", headers=bearer())
        else:                   # nobody asks: the minute loop does
            clock.forward(121)
            minute()
    assert state(o) == "done" and plan_of() == "pro"
    assert len(shop.mail.sent) == 2
    # Everything once more changes nothing.
    orders.sync(o["id"])
    clock.forward(3600)
    minute()
    assert len(shop.mail.sent) == 2
    assert len(alive(api)) == 1 and refunds_of(o) == []


def test_two_webhooks_and_the_page_at_once(client, shop, api, order, bearer):
    o = order()
    api.pay()
    events, api.events = list(api.events), []
    failed: list[BaseException] = []

    def run(fn) -> None:
        try:
            fn()
        except BaseException as e:
            failed.append(e)
    work = [lambda e=e: post_event(client, *e) for e in events for _ in (1, 2)]
    work += [lambda: orders.sync(o["id"])] * 3
    work += [lambda: orders.unlock(o["id"])] * 2
    threads = [threading.Thread(target=run, args=(fn,)) for fn in work]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert failed == []
    orders.sync(o["id"])
    minute()
    assert state(o) == "done" and plan_of() == "pro"
    assert [m.subject.split(":")[0] for m in shop.mail.sent] == [
        "Bestellt", "Dein CleoCuts-Vertrag"]
    assert contracts.refunds_of(o["id"]) == []


# ── nothing starts without the contract ──────────────────────────────


@pytest.mark.parametrize("wrong", ["down", "offline", "refuse"])
def test_no_plan_without_the_contract_mail(client, shop, api, order, bearer,
                                           clock, wrong):
    o = order()
    setattr(shop.mail, wrong, (422, "validation_error") if wrong == "refuse"
            else True)
    api.pay()
    deliver(client, api)
    for _ in range(3):
        clock.forward(60)
        minute()
        orders.sync(o["id"])
        assert orders.unlock(o["id"]) is False
    assert state(o) == "paid" and plan_of() is None
    shown = client.get("/billing/orders/current", headers=bearer()).json()
    assert shown["order"]["state"] == "paid"
    assert shown["order"]["mail"] == ("failed" if wrong == "refuse"
                                      else "queued")
    # Nobody can order (and pay) again meanwhile.
    r = client.get("/billing/order?plan=pro", headers=bearer())
    assert r.json()["code"] == "already_subscribed"
    # After an hour it is the owner's to look at.
    assert contracts.case_get("not_unlocked", o["id"]) is None
    clock.forward(3600)
    minute()
    case = contracts.case_get("not_unlocked", o["id"])
    assert case["handled_at"] is None
    if wrong == "refuse":
        return
    # The service is back: the mail goes out, the plan starts, the case is
    # settled.
    setattr(shop.mail, wrong, False)
    clock.forward(3600)
    minute()
    assert state(o) == "done" and plan_of() == "pro"
    assert contracts.case_get("not_unlocked", o["id"])["handled_at"]


def test_the_pdf_instead_of_the_mail(client, shop, api, order, bearer):
    o = order()
    shop.mail.down = True
    api.pay()
    deliver(client, api)
    path = f"/billing/orders/{o['id']}"
    r = client.get(f"{path}/contract.pdf", headers=bearer())
    assert r.status_code == 200
    # Loaded, but nothing says that all of it arrived.
    assert plan_of() is None and state(o) == "paid"
    whole = hashlib.sha256(r.content).hexdigest()
    assert r.headers["etag"] == f'"{whole}"'
    broken = hashlib.sha256(r.content[:-1]).hexdigest()
    for sent in (broken, "", None, 5, [whole]):
        r = client.post(f"{path}/saved", headers=bearer(),
                        json={"sha256": sent})
        assert (r.status_code, r.json()["code"]) == (409, "file_mismatch")
        assert plan_of() is None
    r = client.post(f"{path}/saved", headers=bearer(),
                    json={"sha256": whole.upper()})
    assert r.json()["order"]["state"] == "done"
    assert r.json()["order"]["notice"] == "pdf"
    assert plan_of() == "pro"
    # The mail still goes out; the first notice counts.
    shop.mail.down = False
    mailer.deliver(contracts.mail_for("contract", order_id=o["id"])["id"])
    assert contracts.order_get(o["id"])["notice_how"] == "pdf"


@pytest.mark.parametrize("broken", ["mail", "pdf", "refused"])
def test_a_payment_is_written_down_whatever_breaks(
        client, shop, api, order, clock, monkeypatch, broken, capsys):
    """The mail or the PDF can't be made: the order is paid all the same,
    nothing starts, and the loop makes it later."""
    def boom(*args, **kwargs):
        raise ZeroDivisionError("lena@example.com")
    o = order()
    with monkeypatch.context() as m:
        if broken == "mail":
            m.setattr(orders.mail_texts, "contract", boom)
        elif broken == "pdf":
            m.setattr(orders.contract_pdf, "contract", boom)
            shop.mail.down = True
        else:
            def refused(*args, **kwargs):
                raise mailer.MailRefused("placeholder")
            m.setattr(mailer, "enqueue_tx", refused)
        api.pay()
        deliver(client, api)
        got = contracts.order_get(o["id"])
        assert got["state"] == "paid" and got["paid_amount"] == 2999
        assert plan_of() is None
    shop.mail.down = False
    clock.forward(61)
    minute()
    clock.forward(61)
    minute()
    assert state(o) == "done"
    assert orders.contract_file("user_a", o["id"])["content"]
    assert "lena@example.com" not in capsys.readouterr().out


def test_a_customer_without_a_name(client, shop, api, order):
    o = order()
    api.pay(name=None, email="LENA@Example.com")
    deliver(client, api)
    assert state(o) == "done"
    contract = contracts.contract_of("user_a")
    assert contract["buyer_name"] is None
    assert contract["email_norm"] == "lena@example.com"


# ── an order that is over ────────────────────────────────────────────


def test_unpaid_ends_after_24_hours_not_before(shop, api, order, click, clock,
                                               client, bearer):
    o = order()
    clock.forward(86400 - 61)
    minute()
    assert state(o) == "open"
    clock.forward(62)
    minute()
    got = contracts.order_get(o["id"])
    assert got["state"] == "closed" and got["end_reason"] == "unpaid"
    assert got["session_over"] and got["next_at"] is None
    with pytest.raises(AssertionError, match="nobody can pay"):
        api.pay()
    n = asked_about_payment(api)
    clock.forward(3600)
    minute()
    assert asked_about_payment(api) == n        # nothing left to ask
    assert client.post("/billing/orders/pay", headers=bearer()).json()[
        "code"] == "no_order"
    assert click().status_code == 200           # and may order again


def test_paid_in_the_last_second(shop, api, order, clock):
    """Paid at 23:59, the event is lost: the loop asks before it closes."""
    o = order()
    clock.forward(86400 - 1)
    api.pay()
    api.events.clear()
    clock.forward(2)
    minute()
    assert state(o) == "done" and plan_of() == "pro"
    assert refunds_of(o) == []


def test_paid_while_it_is_being_closed(shop, api, order, clock):
    o = order()
    clock.forward(600)
    api.before("/expire", api.pay)
    assert orders.close(o["id"], "unpaid") == "paid"
    assert state(o) == "done" and plan_of() == "pro"
    assert contracts.order_get(o["id"])["end_reason"] is None


@pytest.mark.parametrize("wrong", ["down", "offline"])
def test_not_said_while_stripe_is_silent(shop, api, order, clock, wrong):
    o = order()
    clock.forward(86400 + 60)
    setattr(api, wrong, True)
    assert orders.close(o["id"], "unpaid") == "retry"
    minute()
    assert state(o) == "open"
    setattr(api, wrong, False)
    clock.forward(3600)
    minute()
    assert contracts.order_get(o["id"])["end_reason"] == "unpaid"


def test_a_500_does_not_stick(shop, api, order):
    """Stripe keeps the answer to a key for a day, a 500 too: the next try
    must have a key of its own."""
    o = order()
    api.fail("/expire", 500)
    assert orders.close(o["id"], "unpaid") == "retry"
    assert orders.close(o["id"], "unpaid") == "closed"


def test_an_answer_lost_while_closing(shop, api, order):
    o = order()
    api.lose("/expire")
    assert orders.close(o["id"], "replaced") == "retry"
    # The event about it comes in first: it knows why.
    api.events = [e for e in api.events if e[0].endswith("expired")]
    orders.sync(o["id"])
    got = contracts.order_get(o["id"])
    assert (got["state"], got["end_reason"]) == ("closed", "replaced")
    assert orders.close(o["id"], "replaced") == "closed"


def test_money_still_on_its_way_decides_nothing(shop, api, order, clock):
    """complete, but payment_status "unpaid": neither paid nor over."""
    o = order()
    s = api.pay()
    s["payment_status"] = "unpaid"
    api.events.clear()
    orders.sync(o["id"])
    assert state(o) == "open" and plan_of() is None
    clock.forward(86400 + 60)
    minute()
    assert state(o) == "open"
    s["payment_status"] = "paid"
    clock.forward(3700)
    minute()
    assert state(o) == "done"


def close_it(o: dict, reason: str) -> None:
    """What a declaration does in its transaction (backend/declarations.py):
    closed at once, Stripe is told afterwards."""
    contracts.order_move(o["id"], "open", "closed", end_reason=reason,
                         next_at=time.time())


def test_cancelled_before_the_payment(shop, api, order):
    o = order()
    close_it(o, "cancelled")
    assert orders.shut(o["id"]) is True
    with pytest.raises(AssertionError, match="nobody can pay"):
        api.pay()
    got = contracts.order_get(o["id"])
    assert got["session_over"] and got["end_reason"] == "cancelled"


@pytest.mark.parametrize("who", ["event", "shut", "loop"])
def test_paid_in_the_moment_it_was_cancelled(client, shop, api, order, who,
                                             clock):
    """Cancelled here, paid there: the subscription ends, all of the money
    goes back, no contract mail, nothing starts."""
    o = order()
    close_it(o, "cancelled")
    api.pay()
    if who == "event":
        deliver(client, api, twice=True)
    elif who == "shut":
        api.events.clear()
        assert orders.shut(o["id"]) is True
    else:
        api.events.clear()
        minute()
    got = contracts.order_get(o["id"])
    assert got["state"] == "closed" and got["end_reason"] == "cancelled"
    assert got["session_over"] and got["paid_at"] is None
    assert alive(api) == [] and plan_of() is None
    assert [(r[0], r[1]) for r in refunds_of(o)] == [("late_payment", 2999)]
    assert len(shop.mail.sent) == 1             # only "order received"
    assert contracts.contract_of("user_a") is None
    # Not on the account's page, either: there is no contract to download.
    assert orders.me_fields(
        orders.User(id="user_a"), None)["documents"] == []


@pytest.mark.parametrize("lost", ["DELETE", "nothing"])
def test_money_back_survives_stripe_going_away(client, shop, api, order,
                                               clock, lost):
    """Written down first: whatever fails after that is done again until
    the subscription has ended and the refund is on its way, once."""
    o = order()
    close_it(o, "withdrawn")
    api.pay()
    api.events.clear()
    if lost == "DELETE":
        api.lose("DELETE /v1/subscriptions")
    else:
        api.fail("DELETE /v1/subscriptions", 500)
    assert orders.shut(o["id"]) is False
    [refund] = contracts.refunds_of(o["id"])
    assert refund["state"] == "waiting" and refund["amount"] == 2999
    assert not contracts.order_get(o["id"])["session_over"]
    clock.forward(3600)
    minute()
    assert contracts.order_get(o["id"])["session_over"]
    assert alive(api) == [] and plan_of() is None
    assert len(contracts.refunds_of(o["id"])) == 1
    assert contracts.refunds_of(o["id"])[0]["state"] != "waiting"


def test_shut_leaves_a_paid_order_alone(client, shop, api, order):
    """Withdrawn after the payment: its money is the withdrawal's
    business (a share may be kept)."""
    o = order()
    api.pay()
    deliver(client, api)
    contracts.order_move(o["id"], "done", "closed", end_reason="withdrawn")
    assert orders.shut(o["id"]) is True
    assert refunds_of(o) == [] and len(alive(api)) == 1


def test_paid_although_another_contract_runs(client, shop, api, order):
    """Whatever way it came about: the second one ends, its money goes
    back, the first goes on."""
    o = order()
    api.pay()
    sub = add_sub("sub_other", plan="starter")
    deliver(client, api)
    got = contracts.order_get(o["id"])
    assert (got["state"], got["end_reason"]) == ("closed", "double_order")
    assert [(r[0], r[1]) for r in refunds_of(o)] == [("double_order", 2999)]
    assert alive(api) == [] and plan_of() == "starter" and sub
    assert len(shop.mail.sent) == 1


def test_refunded_before_we_heard_of_it(client, shop, api, order):
    """Link gives the money back at once, all events come at the same time:
    the contract is over before its order was paid."""
    o = order()
    s = api.pay()
    api.link_refunds(s["invoice"])
    deliver(client, api, reverse=True)
    minute()
    assert state(o) == "closed" and plan_of() is None
    assert alive(api) == [] and len(shop.mail.sent) == 1


# ── ordering anew ────────────────────────────────────────────────────


def test_the_older_order_can_not_be_paid(client, shop, api, order, bearer):
    first = order(plan="starter")
    second = order(plan="studio")
    old = contracts.order_get(first["id"])
    assert (old["state"], old["end_reason"]) == ("closed", "replaced")
    with pytest.raises(AssertionError, match="nobody can pay"):
        api.pay(old["checkout_session"])
    deliver(client, api)
    assert contracts.order_get(first["id"])["end_reason"] == "replaced"
    api.pay(contracts.order_get(second["id"])["checkout_session"])
    deliver(client, api)
    assert plan_of() == "studio" and len(alive(api)) == 1


def test_the_older_order_was_just_paid(shop, api, order, click):
    first = order()
    api.pay()
    api.events.clear()                      # and we haven't heard of it
    r = click(plan="studio")
    assert (r.status_code, r.json()["code"]) == (409, "already_subscribed")
    assert state(first) == "done" and plan_of() == "pro"
    assert len(api.posts("/v1/checkout/sessions")) == 1


def test_no_second_order_while_the_first_may_be_paid(shop, api, order,
                                                     click):
    first = order()
    api.fail("/expire", 500)
    r = click(plan="studio")
    assert (r.status_code, r.json()["code"]) == (502, "checkout_failed")
    assert state(first) == "open"
    assert [o["id"] for o in contracts.orders_of("user_a")] == [first["id"]]


def test_two_tabs_at_once(shop, api, click):
    """Any number of tabs: at most one order can be paid in the end."""
    got = []
    accounts.ensure_user("user_a", "lena@example.com")
    threads = [threading.Thread(target=lambda p=p: got.append(click(plan=p)))
               for p in ("starter", "pro", "studio", "pro")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(got) == 4
    assert {r.status_code for r in got} <= {200, 409, 502}
    pending = contracts.order_pending("user_a")
    payable = [s for s in api.sessions.values() if s["status"] == "open"]
    assert pending is not None and [s["id"] for s in payable] == [
        pending["checkout_session"]]


# ── the same click again ─────────────────────────────────────────────


def test_a_double_tap(shop, api, click, client):
    first = click(token="t" * 20)
    second = click(token="t" * 20)
    assert second.status_code == 200
    assert second.json() == first.json()
    assert len(contracts.orders_of("user_a")) == 1
    assert len(api.posts("/v1/checkout/sessions")) == 1
    assert len(shop.mail.sent) == 1
    # Sent once more after the payment: the same order, nothing to pay.
    api.pay()
    deliver(client, api)
    r = orders.place(orders.User(id="user_a"), {"token": "t" * 20})
    assert r["order"]["state"] == "done" and r["url"] is None
    # Somebody else's token is their own.
    assert click("user_b", token="t" * 20).json()["order"]["id"] != \
        first.json()["order"]["id"]


def test_a_tap_while_the_first_still_works(shop, api, click, monkeypatch):
    seen = []
    api.before("POST /v1/checkout/sessions",
               lambda: seen.append(click(token="t" * 20)))
    monkeypatch.setattr(orders, "_TWIN_WAIT_S", 0.3)
    r = click(token="t" * 20)
    assert r.status_code == 200
    assert (seen[0].status_code, seen[0].json()["code"]) == (409,
                                                             "order_busy")
    assert click(token="t" * 20).json()["url"] == r.json()["url"]


def test_stripes_answer_is_lost(shop, api, click):
    """The same key gives the page that was made, not a second one."""
    api.lose("POST /v1/checkout/sessions")
    r = click()
    assert r.status_code == 200 and len(api.sessions) == 1
    one, two = api.posts("/v1/checkout/sessions")
    assert one.headers["idempotency-key"] == two.headers["idempotency-key"]


def test_no_payment_page_no_order(shop, api, click, client, bearer):
    client.get("/billing/config")
    api.offline = True
    r = click(token="t" * 20)
    assert (r.status_code, r.json()["code"]) == (502, "checkout_failed")
    [o] = contracts.orders_of("user_a")
    assert (o["state"], o["end_reason"]) == ("closed", "failed")
    assert shop.mail.sent == []
    api.offline = False
    r = click(token="t" * 20)               # the same tap once more
    assert (r.status_code, r.json()["code"]) == (502, "checkout_failed")
    assert client.get("/billing/order?plan=pro",
                      headers=bearer()).status_code == 200
    assert click().status_code == 200       # a new page, a new order


def test_the_process_dies_before_stripe_answers(shop, api, add_order, clock,
                                                click):
    """Nobody ever saw a payment page: the loop closes the order."""
    o = add_order("user_a", "pro", next_at=clock.now + 120)
    clock.forward(60)
    minute()
    assert state(o) == "open"
    clock.forward(61)
    minute()
    got = contracts.order_get(o["id"])
    assert (got["state"], got["end_reason"]) == ("closed", "failed")
    assert click().status_code == 200


def test_cancelled_while_stripe_makes_the_page(shop, api, click):
    def cancel():
        [o] = contracts.orders_of("user_a")
        close_it(o, "cancelled")
        assert orders.shut(o["id"]) is True
    api.before("POST /v1/checkout/sessions", cancel)
    r = click()
    assert (r.status_code, r.json()["code"]) == (409, "order_ended")
    [s] = api.sessions.values()
    assert s["status"] == "expired" and shop.mail.sent == []


def test_our_clock_is_ahead_of_stripes(shop, api, click, monkeypatch):
    real = api._work

    def picky(call):
        if (call.path == "/v1/checkout/sessions" and call.method == "POST"
                and "expires_at" in call.params):
            return 400, {"type": "invalid_request_error", "message": "24 h",
                         "param": "expires_at"}
        return real(call)
    monkeypatch.setattr(api, "_work", picky)
    assert click().status_code == 200
    one, two = api.posts("/v1/checkout/sessions")
    assert "expires_at" not in two.params
    assert one.headers["idempotency-key"] != two.headers["idempotency-key"]


def test_the_first_mail_can_not_be_sent(shop, api, click, monkeypatch):
    def refused(*args, **kwargs):
        raise mailer.MailRefused("placeholder")
    monkeypatch.setattr(mailer, "enqueue_tx", refused)
    r = click()
    assert (r.status_code, r.json()["code"]) == (502, "checkout_failed")
    [o] = contracts.orders_of("user_a")
    assert o["end_reason"] == "failed"
    assert [s["status"] for s in api.sessions.values()] == ["expired"]


# ── what the click stores, and what refuses it ───────────────────────


def test_the_order_stores_what_was_shown(client, shop, order, bearer):
    page = client.get("/billing/order?plan=pro", headers=bearer()).json()
    o = order()
    stored = dict(o["texts"])
    legal = contracts.document_get(stored.pop("legal"))
    assert stored == page == contract_texts.order_page("pro", 2999)
    assert o["texts_version"] == page["version"]
    assert o["ticks"] == {t["key"]: t["text"] for t in page["ticks"]}
    assert list(o["ticks"]) == ["start_now", "exports", "deletion"]
    assert (o["amount"], o["due"], o["currency"]) == (2999, 2999, "EUR")
    assert o["pay_until"] - o["ordered_at"] == 86400
    assert o["email"] == o["email_norm"] == "lena@example.com"
    # Notice, form and terms once, however many orders there are.
    assert legal["filename"] == "Vertragstexte.json"
    assert order("user_b")["texts"]["legal"] == o["texts"]["legal"]


def test_a_click_that_does_not_count(client, shop, api, click, bearer,
                                     monkeypatch):
    for sent, status, code, extra in (
            ({"version": "older"}, 409, "texts_changed", {}),
            ({"ticks": {"start_now": True, "exports": True}}, 400,
             "tick_missing", {"tick": "deletion"}),
            ({"ticks": None}, 400, "tick_missing", {"tick": "start_now"}),
            ({"token": "short"}, 400, "invalid_payload", {"field": "token"}),
            ({"plan": "studio"}, 409, "texts_changed", {})):
        r = click(**{k: v for k, v in sent.items() if k != "plan"}) if (
            "plan" not in sent) else client.post(
                "/billing/orders", headers=bearer(), json={
                    "plan": "studio", "token": "t" * 20, "ticks": {},
                    "version": contract_texts.order_page("pro", 2999)[
                        "version"]})
        assert (r.status_code, r.json()["code"]) == (status, code), sent
        assert extra.items() <= r.json()["params"].items(), sent
    monkeypatch.setenv("CLEO_SALE_PAUSED", "1")
    r = click()
    assert (r.status_code, r.json()["code"]) == (503, "sale_closed")
    assert r.json()["params"]["reason"] == "paused"
    assert contracts.orders_of("user_a") == [] and shop.mail.sent == []
    assert api.posts("/v1/checkout/sessions") == []


def test_unfinished_terms_sell_nothing_live(shop, monkeypatch):
    from backend import terms_text
    monkeypatch.setattr(terms_text, "DATA_FORMAT", "[Format]")
    assert orders.sale_problem("pro") == "terms"
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_dummy")
    assert orders.sale_problem("pro") is None


def test_the_pause_after_a_withdrawal(shop, add_contract, click, clock,
                                      monkeypatch):
    c = add_contract("user_a", "studio")
    clock.forward(3600)
    accounts._tx(lambda conn: contracts.end_tx(
        conn, c["subscription_id"], at=clock.now, reason="withdrawn"))
    billing.end_now(c["subscription_id"], "withdrawn")
    with monkeypatch.context() as m:
        m.setenv("CLEO_REORDER_PAUSE_DAYS", "30")
        r = click()
        assert (r.status_code, r.json()["code"]) == (409, "order_pause")
        assert r.json()["params"]["until"] == accounts.iso(
            clock.now + 30 * 86400)
    assert click().status_code == 200       # off unless it is set


@pytest.fixture
def withdraws(client, bearer, monkeypatch):
    """withdraws(user, email): with the button in the account; without a
    `user` with the form, for the owner to look at."""
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "admin-token")

    def _say(user: str | None, email: str) -> dict:
        r = client.post("/contract/withdraw", headers=bearer(user) if user
                        else {}, json={"name": "Lena Beispiel", "lang": "de",
                                       "email": email,
                                       "token": contracts.new_id("tab")})
        assert r.status_code == 200, r.text
        return r.json()["effect"]
    return _say


def paused(r) -> str | None:
    """Until when somebody can't order; None: they just have."""
    if r.status_code == 200:
        return None
    assert (r.status_code, r.json()["code"]) == (409, "order_pause"), r.text
    return r.json()["params"]["until"]


@pytest.mark.parametrize("then", ["another spelling", "made again"])
def test_the_pause_is_the_persons(client, shop, add_contract, click, clock,
                                  monkeypatch, fake_clerk, bearer, withdraws,
                                  then):
    """One mailbox is one person, however its address is written and
    whichever account they order with, also after the first was deleted."""
    monkeypatch.setenv("CLEO_REORDER_PAUSE_DAYS", "30")
    first = "cleo_review+1@gmail.com"
    fake_clerk.set("user_a", first)
    fake_clerk.set("user_b", "Cleo_Review@googlemail.com")
    fake_clerk.set("user_m", "mia@example.com")
    add_contract("user_a", "studio", email=first,
                 email_norm=identity.normalize_email(first))
    assert withdraws("user_a", first)["code"] == "refund"
    until = accounts.iso(clock.now + 30 * 86400)
    clock.forward(days=1)
    if then == "made again":
        assert client.post("/me/delete", headers=bearer("user_a"),
                           json={"confirm": True}).json() == {"done": True}
        fake_clerk.set("user_b", first)
    assert paused(click("user_b", email=None)) == until
    assert paused(click("user_m", email=None)) is None
    clock.forward(days=29)
    assert paused(click("user_b", email=None)) is None


def test_the_pause_after_an_account_was_deleted_first(
        client, shop, add_contract, click, clock, monkeypatch, fake_clerk,
        bearer, withdraws):
    """Their plan ended with the account, and they withdraw after that. The
    owner looks at it: the pause holds from the day it came in, and once the
    money goes back; not when the owner finds that it was nobody's."""
    monkeypatch.setenv("CLEO_REORDER_PAUSE_DAYS", "30")
    for user in ("user_a", "user_new"):
        fake_clerk.set(user, "lena@example.com")
    add_contract("user_a", "studio", email="lena@example.com",
                 email_norm="lena@example.com")
    assert client.post("/me/delete", headers=bearer("user_a"), json={
        "confirm": True, "end_plan": True}).json() == {"done": True}

    def page() -> str | None:
        return paused(client.get("/billing/order?plan=pro",
                                 headers=bearer("user_new")))

    def decides(action: str) -> None:
        [case] = client.get("/admin/contracts?view=open", headers={
            "X-Admin-Token": "admin-token"}).json()["cases"]
        assert client.post("/admin/contracts/act", headers={
            "X-Admin-Token": "admin-token"}, json={
                "id": case["id"], "action": action}).status_code == 200
    assert page() is None
    clock.forward(days=1)
    withdraws(None, "lena@example.com")
    assert page() == accounts.iso(clock.now + 30 * 86400)
    decides("dismiss")
    assert page() is None
    clock.forward(days=1)
    withdraws(None, "Lena@example.com")
    clock.forward(days=1)
    decides("withdraw_now")
    assert page() == accounts.iso(clock.now + 30 * 86400)


# ── the page after Stripe ────────────────────────────────────────────


def test_pay_again(client, shop, api, order, bearer, clock):
    def pay():
        return client.post("/billing/orders/pay", headers=bearer())
    assert pay().json()["code"] == "no_order"
    o = order()
    assert pay().json() == {"url": o["pay_url"]}
    clock.forward(60)
    assert pay().json() == {"url": o["pay_url"]}
    api.pay()
    api.events.clear()
    orders._reset_for_tests()               # the last look was just now
    assert (pay().status_code, state(o)) == (409, "done")
    assert pay().json()["code"] == "no_order"


def test_asking_every_two_seconds_does_not_ask_stripe(client, shop, api,
                                                      order, bearer):
    o = order()
    n = len(api.calls)
    for _ in range(5):
        r = client.get("/billing/orders/current", headers=bearer())
        assert r.json()["order"]["id"] == o["id"]
    assert len(api.calls) == n + 1
    # Stripe down: the order as we know it, no error.
    orders._reset_for_tests()
    api.down = True
    assert client.get("/billing/orders/current",
                      headers=bearer()).json()["order"]["state"] == "open"


def test_a_settled_order_is_shown_for_a_while(client, shop, api, order,
                                              bearer, clock):
    def shown():
        return client.get("/billing/orders/current",
                          headers=bearer()).json()["order"]
    assert shown() is None
    o = order()
    clock.forward(86400 + 60)
    minute()
    assert shown()["state"] == "closed" and shown()["id"] == o["id"]
    clock.forward(3600)
    assert shown() is None


def test_a_change_is_looked_up_by_its_own_part(client, shop, add_order,
                                               bearer, monkeypatch):
    asked = []
    monkeypatch.setattr(plan_change, "settle", lambda i: asked.append(i))
    o = add_order("user_a", "studio", kind="upgrade", from_plan="pro",
                  pay_url="https://invoice.example/x")
    client.get("/billing/orders/current", headers=bearer())
    assert asked == [o["id"]]
    assert client.post("/billing/orders/pay", headers=bearer()).json() == {
        "url": "https://invoice.example/x"}


# ── the contract as a file ───────────────────────────────────────────


def test_the_contract_can_be_loaded_for_good(client, shop, api, order, bearer,
                                             clock):
    o = order()
    path = f"/billing/orders/{o['id']}/contract.pdf"
    assert client.get(path, headers=bearer()).json()["code"] == "no_order"
    api.pay()
    deliver(client, api)
    first = client.get(path, headers=bearer())
    assert first.headers["content-disposition"] == (
        'attachment; filename="CleoCuts-Vertrag.pdf"')
    assert "Lena Beispiel" in pdf_text(first.content)
    for who in ("user_b", "user_c"):        # nobody else's, no hint why
        assert client.get(path, headers=bearer(who)).json()[
            "code"] == "no_order"
        assert client.post(path.replace("contract.pdf", "saved"),
                           headers=bearer(who), json={"sha256": "0" * 64}
                           ).json()["code"] == "no_order"
    # The same file later on, also after the contract has ended.
    clock.forward(days=400)
    billing.end_now(contracts.contract_of("user_a")["subscription_id"])
    again = client.get(path, headers=bearer())
    assert again.content == first.content


def test_a_file_that_is_not_there_is_made(client, shop, add_contract, bearer):
    c = add_contract("user_a", "pro")
    r = client.get(f"/billing/orders/{c['order_id']}/contract.pdf",
                   headers=bearer())
    o = contracts.order_get(c["order_id"])
    assert o["pdf_sha256"] == hashlib.sha256(r.content).hexdigest()
    assert contracts.document_get(o["pdf_sha256"])


# ── the loop ─────────────────────────────────────────────────────────


def test_when_the_loop_asks(shop, api, order, clock):
    """2, 5, 10, 30, 60 minutes after the click, then every hour, and when
    the time is up: at most 30 questions a day about an unpaid order."""
    o = order()
    start, asked = clock.now, []
    while clock.now < start + 86400 + 300:
        n = asked_about_payment(api)
        minute()
        if asked_about_payment(api) > n:
            asked.append(round((clock.now - start) / 60))
        clock.forward(60)
    assert asked[:7] == [2, 5, 10, 30, 60, 120, 180]
    assert len(asked) <= 30 and state(o) == "closed"


def test_one_order_that_fails_holds_up_nobody(shop, api, order, clock,
                                              monkeypatch, capsys):
    a, b = order("user_a"), order("user_b")
    api.pay(contracts.order_get(b["id"])["checkout_session"])
    api.events.clear()
    real = orders.sync

    def picky(order_id):
        if order_id == a["id"]:
            raise ZeroDivisionError("secret")
        return real(order_id)
    monkeypatch.setattr(orders, "sync", picky)
    clock.forward(125)
    minute()
    assert state(b) == "done"
    out = capsys.readouterr().out
    assert "ZeroDivisionError" in out and "secret" not in out
    assert contracts.order_get(a["id"])["next_at"] > clock.now


def test_the_loop_stops_asking_while_stripe_is_out(shop, api, order, clock):
    order("user_a"), order("user_b")
    clock.forward(125)
    api.down = True
    n = len(api.calls)
    minute()
    assert len(api.calls) == n + 1
