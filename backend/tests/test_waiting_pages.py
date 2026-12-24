"""How long a page waits for others: GET /me asks Clerk who somebody is, and
Stripe and the mail service about an order or a plan whose event may be lost;
and the editor waits for GET /me. Five seconds for all of it, however many
calls that is; what comes after them the minute loop does. And only a few
pages wait at one time: the server has 40 threads, and people who ordered
nothing need them, too.
"""
from __future__ import annotations

import http.client
import itertools
import json
import threading
import time

import pytest
import uvicorn

from backend import billing, contracts, identity, mailer, main as M, orders
from test_selling_edges import sub_of
from test_selling_flow import MAIL
from test_selling_races import lena, tap  # noqa: F401


@pytest.fixture
def slow(lena, monkeypatch, fake_clerk):  # noqa: F811
    """slow(stripe, mail, clerk): how many seconds an answer takes from now
    on, by a clock that is only put forward. slow.asked: who was asked for
    one, in this order."""
    real, ahead = time.monotonic, [0.0]
    takes = {"stripe": 0.0, "mail": 0.0, "clerk": 0.0}
    monkeypatch.setattr(time, "monotonic", lambda: real() + ahead[0])

    def wait(name, timeout):
        _set.asked.append(name)
        ahead[0] += min(takes[name], timeout)
        if takes[name] > timeout:
            raise TimeoutError("timed out")

    def slowly(name, send):
        def call(req, timeout):
            wait(name, timeout)
            return send(req, timeout)
        return call

    def lookup(user_id):
        wait("clerk", identity.LOOKUP_TIMEOUT_S)
        return fake_clerk.lookup(user_id)
    monkeypatch.setattr(billing, "_send", slowly("stripe", lena.stripe))
    monkeypatch.setattr(mailer, "_send", slowly("mail", lena.mail))
    monkeypatch.setattr(identity, "lookup", lookup)

    def _set(stripe=0.0, mail=0.0, clerk=0.0):
        takes.update(stripe=stripe, mail=mail, clerk=clerk)
        _set.asked.clear()
        orders._reset_for_tests()       # (nobody has just asked)
    _set.asked = []
    return _set


def in_time(page):
    """What the page says, and that it didn't wait for longer than it may."""
    before = time.monotonic()
    got = page()
    waited = time.monotonic() - before
    assert waited < billing._REFRESH_TIMEOUT_S + 0.9, waited
    return got


def ends_well(lena, plan, mails):  # noqa: F811
    """The loop has done what the page had no time for, everything once."""
    lena.loops()
    assert lena.plan() == plan and lena.mails() == mails
    lena.settled()


BOUGHT = ["Bestellt", "Dein CleoCuts-Vertrag"]


@pytest.mark.parametrize("page", ["me", "current"])
def test_an_order_is_paid_and_nobody_told_us(lena, slow, page):  # noqa: F811
    """Stripe takes its time, and then the mail service would as well: the
    contract goes out with the next round."""
    lena.order()
    lena.stripe.pay(email=MAIL)
    lena.stripe.events.clear()
    slow(stripe=4.0, mail=4.0)
    order = in_time(lena.me)["order"] if page == "me" else in_time(
        lena.current)
    assert order["state"] == "paid" and lena.mails() == ["Bestellt"]
    ends_well(lena, "pro", BOUGHT)


def test_all_of_it_in_one_answer_when_there_is_time(lena, slow):  # noqa: F811
    lena.order()
    lena.stripe.pay(email=MAIL)
    lena.stripe.events.clear()
    slow(stripe=1.5, mail=1.5)
    assert in_time(lena.me)["plan"] == "pro" and lena.mails() == BOUGHT


def test_the_mail_service_hangs(lena, slow):  # noqa: F811
    """It took the mail, but not in time: once more later, and it is still
    one mail."""
    lena.order()
    lena.stripe.pay(email=MAIL)
    lena.stripe.events.clear()
    slow(stripe=1.0, mail=30.0)
    assert in_time(lena.me)["order"]["state"] == "paid"
    assert slow.asked == ["stripe", "mail"]
    slow()
    ends_well(lena, "pro", BOUGHT)


@pytest.mark.parametrize("stripe, state", [(2.0, "paid"), (4.0, "open")])
def test_a_change_takes_more_than_one_question(lena, slow,  # noqa: F811
                                               stripe, state):
    """The subscription, its invoice, then the mail: five seconds for each
    would be fifteen."""
    lena.buy()
    lena.stripe.needs_approval = True
    lena.change("studio")
    lena.stripe.approve(sub_of(lena)["id"])
    lena.stripe.events.clear()
    slow(stripe=stripe, mail=1.5)
    me = in_time(lena.me)
    assert (me["plan"], me["order"]["state"], me["order"]["unpaid"]) == (
        "pro", state, False)
    ends_well(lena, "studio", [*BOUGHT, "Bestellt", "Dein Tarifwechsel"])


def test_the_plan_and_an_order_in_one_look(lena, slow):  # noqa: F811
    """What runs is read again as well when it is an hour old: from the same
    five seconds."""
    lena.buy()
    lena.stripe.needs_approval = True
    lena.change("studio")
    lena.stripe.approve(sub_of(lena)["id"])
    lena.stripe.events.clear()
    lena.clock.forward(3700)
    slow(stripe=1.5, mail=1.5)
    in_time(lena.me)
    assert len(slow.asked) > 1
    ends_well(lena, "studio", [*BOUGHT, "Bestellt", "Dein Tarifwechsel"])


@pytest.mark.parametrize("clerk, asked", [
    (4.5, ["clerk"]), (2.5, ["clerk", "stripe"])])
def test_clerk_takes_its_part_of_the_time(lena, slow, gate,  # noqa: F811
                                          clerk, asked):
    """Whose address nobody has read for hours is asked about first. Is there
    no time left for Stripe then, that says nothing about Stripe: the next
    page asks it."""
    gate("on")
    lena.buy()
    lena.clock.forward(7 * 3600)
    slow(stripe=2.0, clerk=clerk)
    in_time(lena.me)
    assert slow.asked == asked
    assert not billing.silent(lena.clock.now)
    slow()
    lena.me()
    assert slow.asked == ([] if "stripe" in asked else ["stripe"])


# ── a crowd ──────────────────────────────────────────────────────────


@pytest.fixture
def server(lena):  # noqa: F811
    """The app on a real server: all requests share its threads, as they do
    in production. (A TestClient has threads of its own for every one.)"""
    srv = uvicorn.Server(uvicorn.Config(M.app, host="127.0.0.1", port=0,
                                        log_level="error", lifespan="off"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        assert thread.is_alive()
        time.sleep(0.02)
    yield srv.servers[0].sockets[0].getsockname()[1]
    srv.should_exit = True
    thread.join(20)


def test_a_crowd_comes_back_from_paying(lena, server, fake_clerk,  # noqa: F811
                                        monkeypatch):
    """More people than the server has threads, on the page after Stripe or
    in the app, and Stripe doesn't answer. A few wait for it, everybody else
    hears at once what we know, and whoever has ordered nothing notices
    nothing."""
    crowd = [f"user_{n}" for n in range(45)]
    for user in crowd:
        fake_clerk.set(user, f"{user}@example.com")
        assert tap(lena, user=user)().status_code == 200
    fake_clerk.set("user_x", "x@example.com")
    orders._reset_for_tests()
    answers, real = threading.Event(), billing._send
    asking = []

    def send(req, timeout):
        asking.append(1)
        assert answers.wait(60)
        return real(req, timeout)
    monkeypatch.setattr(billing, "_send", send)
    said = {}

    def ask(user, path="/me", timeout=90.0):
        page = http.client.HTTPConnection("127.0.0.1", server,
                                          timeout=timeout)
        page.request("GET", path, headers=lena._bearer(user))
        said[user] = json.loads(page.getresponse().read())
        page.close()
    threads = [threading.Thread(target=ask, args=(user, path))
               for user, path in zip(crowd, itertools.cycle(
                   ("/me", "/billing/orders/current")))]
    try:
        for t in threads:
            t.start()
        end = time.monotonic() + 20         # until everybody is there
        while (len(asking) + len(said) < len(crowd)
               and time.monotonic() < end):
            time.sleep(0.05)
        ask("user_x", timeout=10.0)
        assert said.pop("user_x")["order"] is None
        assert (len(asking), len(said)) == (
            billing.LOOKS_AT_ONCE, len(crowd) - billing.LOOKS_AT_ONCE)
        # They are told no more than that: not that nobody has paid.
        assert {(got["order"]["state"], got["order"]["unpaid"])
                for got in said.values()} == {("open", False)}
    finally:
        answers.set()
        for t in threads:
            t.join(60)
    assert len(said) == len(crowd)
    # Stripe is there again: whoever asks now is looked after.
    monkeypatch.setattr(billing, "_send", real)
    left = next(u for u in crowd if said[u]["order"]["unpaid"] is False)
    ask(left)
    assert said[left]["order"]["unpaid"] is True
