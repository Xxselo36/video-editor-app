"""What becomes of customers when something changes at Stripe after the
sale has started (backend/stripe_setup.py, billing.catch_up): the key is
replaced, or is another account's; the webhook is gone; Managed Payments is
switched off; a right is missing; the database is away. What may never
happen: nobody can cancel, a contract counts as over because the wrong
account doesn't know it, money that went back is never heard of, a sale
that looks open and takes no money, a server that stands still."""
from __future__ import annotations

import inspect
import threading
import time
from types import SimpleNamespace

import pytest

from backend import (accounts, billing, contract_deps, contract_loop,
                     contracts, meta_row, orders, sale_switch, stripe_setup,
                     stripe_store, terms_text)
from fakes import FakeStripe, post_event

KEY, ROLLED, FOREIGN = "sk_live_abc", "sk_live_rolled", "sk_live_foreign"
FORM = {"name": "Lena Beispiel", "email": "lena@example.com", "lang": "de"}


@pytest.fixture
def shop(monkeypatch, auth_on, stripe_api, mail_api, operator_set, clock,
         owner_email, fake_clerk):
    """Live, with nothing but the key set, and the owner has started the
    sale."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setenv("CLEO_API_URL", "https://api.example.com")
    monkeypatch.setenv("CLEO_STORAGE_RULE", "on")
    monkeypatch.setenv("CLEO_UPLOAD_MODE", "multipart")
    monkeypatch.setenv("CLEO_MAX_MINUTES_LIGHT", "60")
    monkeypatch.setattr(terms_text, "DATA_PAGE", "/data")
    fake_clerk.set("user_owner", owner_email)
    fake_clerk.set("user_a", "lena@example.com")
    fake_clerk.set("user_b", "user.b@example.com")
    minutes(clock)
    assert billing.enabled() and stripe_setup.problem() is None
    sale_switch.put(True, clock(), "user_owner")
    assert orders.sale_problem() is None
    return SimpleNamespace(stripe=stripe_api, mail=mail_api)


def fresh_process():
    for part in (stripe_store, stripe_setup, sale_switch):
        part._reset_for_tests()
    billing._price_cache.clear()


def minutes(clock, n=1, seconds=60.0):
    for _ in range(n):
        clock.forward(seconds)
        contract_loop.run_once()


def key(monkeypatch, value):
    monkeypatch.setenv("STRIPE_SECRET_KEY", value)
    fresh_process()


def two_accounts(monkeypatch, first):
    """Each key opens its own account."""
    second = FakeStripe()
    monkeypatch.setattr(billing, "_send", lambda req, timeout: (
        second if req.get_header("Authorization") == f"Bearer {FOREIGN}"
        else first)(req, timeout))
    return second


@pytest.fixture
def lena(shop, client, bearer, click):
    """She has the plan Pro: ordered, paid, and Stripe told us."""
    assert click("user_a", "pro").status_code == 200
    shop.stripe.pay()
    hear(client, shop.stripe)
    [order] = contracts.orders_of("user_a")
    assert order["state"] == "done"
    return SimpleNamespace(order=order, sub=order["subscription_id"],
                           headers=bearer("user_a"))


def hear(client, stripe):
    events, stripe.events = stripe.events, []
    secret = stripe_store.webhook_secret()
    return [post_event(client, *event, secret=secret).status_code
            for event in events]


def declare(client, kind, headers=None):
    body = ({**FORM, "type": "ordinary", "end": "soon"} if kind == "cancel"
            else FORM)
    return client.post(f"/contract/{kind}", headers=headers or {}, json={
        **body, "token": contracts.new_id("tab")})


def open_cases():
    return {c["needs"]: c["numbers"] for c in contracts.cases()}


# ── another key ──────────────────────────────────────────────────────


def test_a_new_key_keeps_the_way_out_open(shop, lena, client, clock,
                                          monkeypatch, bearer):
    """The minute before the set-up has seen it, and as long as it can't
    finish: who has a contract sees it, can cancel and withdraw, signed in
    or not, and gets the papers. Only the sale waits."""
    key(monkeypatch, ROLLED)
    shop.stripe.forbidden = {"/v1/webhook_endpoints"}
    for wait, contract in ((0, "active"), (1, "ending"), (60, "ending")):
        minutes(clock, wait)
        assert billing.status() == (True, None)
        me = client.get("/me", headers=lena.headers).json()
        assert (me["plan"], me["legal_buttons"]) == ("pro", True)
        assert me["contract"]["status"] == contract
        for headers in (None, lena.headers):
            assert declare(client, "cancel", headers).status_code == 200
        assert client.get(
            f"/billing/orders/{lena.order['id']}/contract.pdf",
            headers=lena.headers).status_code == 200
        assert orders.sale_problem() == "stripe"
    assert stripe_setup.problem() == "rights"
    # Same account: what was declared has reached Stripe all the same.
    assert shop.stripe.subs[lena.sub]["cancel_at_period_end"] is True
    shop.stripe.forbidden = set()
    minutes(clock, 6)
    assert orders.sale_problem() is None and open_cases() == {}


def test_without_any_order_billing_waits_for_the_set_up(shop, monkeypatch):
    key(monkeypatch, ROLLED)
    assert billing.status() == (False, "missing STRIPE_WEBHOOK_SECRET")


def test_what_happens_while_the_key_changes_is_made_up_for(
        shop, lena, client, clock, monkeypatch):
    """Link gives the money back in that minute: the old webhook's secret is
    gone, and Stripe tells a deleted webhook nothing more."""
    key(monkeypatch, ROLLED)
    old, = shop.stripe.webhooks.values()
    shop.stripe.link_refunds(lena.order["invoice_id"])
    events, shop.stripe.events = shop.stripe.events, []
    assert {post_event(client, *e, secret=old["secret"]).status_code
            for e in events} == {400}
    minutes(clock)
    assert shop.stripe.subs[lena.sub]["status"] == "canceled"
    assert client.get("/me", headers=lena.headers).json()["plan"] is None


def test_a_key_of_another_account_is_believed_nothing(
        shop, lena, client, clock, monkeypatch, capsys):
    second = two_accounts(monkeypatch, shop.stripe)
    key(monkeypatch, FOREIGN)
    minutes(clock)
    # Nothing is made there, nothing is sold, and the owner hears of it.
    assert not second.products and not second.webhooks
    assert orders.sale_block()["missing"] == ["stripe_other"]
    assert open_cases() == {"stripe_broken": {"why": "other",
                                              "stopped": True}}
    assert any("Fall wartet auf dich" in m.subject for m in shop.mail.sent)
    assert declare(client, "withdraw", lena.headers).json()["effect"][
        "code"] == "refund"
    minutes(clock, 90)
    contract = contracts.contract_get(lena.sub)
    assert contract["ended_at"], "for us it is over at once"
    # Our contract is over now: also then the other account isn't ours.
    assert stripe_setup.problem() == "other"
    [refund] = contracts.refunds_of(lena.order["id"])
    assert refund["state"] == "waiting" and not shop.stripe.refunds
    assert shop.stripe.subs[lena.sub]["status"] == "active"
    # The right key again: all of it happens by itself.
    key(monkeypatch, KEY)
    minutes(clock, 62)
    assert shop.stripe.subs[lena.sub]["status"] == "canceled"
    [refund] = contracts.refunds_of(lena.order["id"])
    assert (refund["state"], refund["sent_amount"]) == ("done", 2999)
    assert "stripe_broken" not in open_cases()
    assert lena.sub not in capsys.readouterr().out


def test_a_sandbox_key_while_customers_have_contracts(
        shop, lena, client, clock, monkeypatch):
    """Nothing is made with it, and what customers declare meanwhile waits
    for the owner."""
    key(monkeypatch, "sk_test_abc")
    minutes(clock)
    sale = orders.sale_block()
    assert (sale["state"], sale["missing"]) == ("missing", ["stripe_other"])
    assert declare(client, "cancel", lena.headers).status_code == 200
    assert {"stripe_broken", "no_contract"} <= set(open_cases())
    key(monkeypatch, KEY)
    assert client.get("/me", headers=lena.headers).json()["plan"] == "pro"


def test_a_key_that_was_deleted_first(shop, lena, client, clock,
                                      monkeypatch):
    """The old key is gone at Stripe before the new one is here: a refund
    in that time waits, instead of counting as refused."""
    shop.stripe.refuse("/v1/", 401)
    # The first call finds it out; from the next minute on nobody asks.
    assert client.get("/billing/portal",
                      headers=lena.headers).status_code == 502
    minutes(clock)
    assert orders.sale_block()["missing"] == ["stripe_key"]
    assert declare(client, "withdraw", lena.headers).status_code == 200
    minutes(clock, 30)
    [refund] = contracts.refunds_of(lena.order["id"])
    assert refund["state"] == "waiting"
    assert set(open_cases()) == {"stripe_broken"}
    shop.stripe.refuse("/v1/", 0)
    key(monkeypatch, ROLLED)
    minutes(clock, 62)                     # by itself, an hour at most
    [refund] = contracts.refunds_of(lena.order["id"])
    assert (refund["state"], open_cases()) == ("done", {})


# ── the webhook ──────────────────────────────────────────────────────


def gone(stripe):
    stripe.webhooks.clear()


def switched_off(stripe):
    for hook in stripe.webhooks.values():
        hook["status"] = "disabled"


def taken_over(stripe):
    """By a copy of the server with the same key and another database."""
    [(old, hook)] = stripe.webhooks.items()
    del stripe.webhooks[old]
    stripe.webhooks["we_copy"] = {**hook, "id": "we_copy",
                                  "secret": "whsec_copy"}


@pytest.mark.parametrize("what", [gone, switched_off, taken_over])
def test_a_dead_webhook_is_put_right_within_the_hour(
        shop, lena, client, clock, what):
    what(shop.stripe)
    shop.stripe.link_refunds(lena.order["invoice_id"])
    shop.stripe.events.clear()               # nobody hears it
    minutes(clock, 61)
    [hook] = shop.stripe.webhooks.values()
    assert hook["status"] == "enabled"
    assert hook["secret"] == stripe_store.webhook_secret()
    # ... and what it missed was asked for.
    assert shop.stripe.subs[lena.sub]["status"] == "canceled"
    assert client.get("/me", headers=lena.headers).json()["plan"] is None


def test_the_hourly_look_asks_little_and_changes_nothing(shop, lena, clock):
    minutes(clock, 2)
    shop.stripe.calls.clear()
    minutes(clock, 60)
    asked = [c.path for c in shop.stripe.calls]
    assert asked.count("/v1/events") == asked.count(
        "/v1/webhook_endpoints") == 1
    assert [c.path for c in shop.stripe.calls if c.method != "GET"] == []


def test_missed_events_page_by_page_and_oldest_first(shop, clock,
                                                     monkeypatch):
    """One that can't be done is asked for again, the others go on."""
    minutes(clock, 2)
    clock.forward(600)
    for n in range(230):
        shop.stripe._note("refund.updated", {"id": f"re_{n}"})
    done, broken = [], {"re_7"}

    def process(event):
        name = event["data"]["object"]["id"]
        if name in broken:
            raise RuntimeError("a bug")
        done.append(name)
        return {"woke": event["type"]}
    monkeypatch.setattr(billing, "process_event", process)
    before = stripe_store.read(fresh=True)["events_until"]
    billing.catch_up(clock())
    assert done == [f"re_{n}" for n in range(230) if n != 7]
    assert stripe_store.read()["events_until"] == before
    broken.clear()
    done.clear()
    billing.catch_up(clock())
    assert "re_7" in done and len(done) == 230
    assert stripe_store.read()["events_until"] == clock()


def test_an_event_is_applied_once_whoever_brings_it(shop, lena, client,
                                                    clock):
    shop.stripe.link_refunds(lena.order["invoice_id"])
    assert set(hear(client, shop.stripe)) == {200}
    cancelled = [c for c in shop.stripe.calls if c.method == "DELETE"]
    minutes(clock, 121)
    assert [c for c in shop.stripe.calls if c.method == "DELETE"] == cancelled


def test_a_foreign_call_is_said_once_an_hour(shop, client, capsys,
                                             monkeypatch, clock):
    monkeypatch.setattr(billing, "_unsigned_said", 0.0)
    for _ in range(3):
        assert post_event(client, "invoice.paid", {"id": "in_1"},
                          secret="whsec_wrong").status_code == 400
    assert capsys.readouterr().out.count("without our signature") == 1


# ── what was switched off ────────────────────────────────────────────


@pytest.mark.parametrize("what,off,why", [
    ("managed", False, "managed"), ("terms_url", None, "terms")])
def test_a_page_nobody_gets_stops_the_sale(shop, client, click, clock,
                                           what, off, why):
    """One order finds it out; then the sale stands still, the owner knows
    why, and once it is switched on again it goes on by itself."""
    was = getattr(shop.stripe, what)
    setattr(shop.stripe, what, off)
    minutes(clock, 61)
    r = click("user_a", "pro")
    assert (r.status_code, r.json()["code"]) == (502, "checkout_failed")
    minutes(clock)
    r = click("user_a", "pro")
    assert (r.status_code, r.json()["code"]) == (503, "sale_closed")
    sale = orders.sale_block()
    assert (sale["state"], sale["started"], sale["missing"]) == (
        "missing", True, [f"stripe_{why}"])
    minutes(clock, 30)
    assert open_cases() == {"stripe_broken": {"why": why, "stopped": True}}
    assert len([m for m in shop.mail.sent if "Fall" in m.subject]) == 1
    setattr(shop.stripe, what, was)
    minutes(clock, 6)
    assert orders.sale_block()["state"] == "open" and open_cases() == {}
    assert click("user_a", "pro").status_code == 200


def test_what_keeps_nobody_from_paying_stops_nothing(shop, client, click,
                                                     clock):
    """The key may not touch webhooks any more: the owner hears of it, and
    customers go on ordering."""
    shop.stripe.forbidden = {"/v1/webhook_endpoints"}
    minutes(clock, 62)
    assert open_cases() == {"stripe_broken": {"why": "rights",
                                              "stopped": False}}
    assert orders.sale_block()["state"] == "open"
    assert click("user_a", "pro").status_code == 200
    shop.stripe.forbidden = set()
    minutes(clock, 6)
    assert open_cases() == {}


@pytest.mark.parametrize("path", ["/v1/subscriptions", "/v1/refunds",
                                  "/v1/events"])
def test_a_key_that_can_sell_but_not_pay_back(shop, clock, monkeypatch,
                                              path):
    shop.stripe.forbidden = {path}
    key(monkeypatch, "rk_live_few")
    minutes(clock)
    assert orders.sale_block()["missing"] == ["stripe_rights"]
    shop.stripe.forbidden = set()
    minutes(clock, 6)
    assert orders.sale_problem() is None
    assert not shop.stripe.refunds


@pytest.mark.parametrize("call", ["POST /v1/products", "POST /v1/prices",
                                  "POST /v1/webhook_endpoints"])
def test_a_500_that_stripe_keeps(auth_on, stripe_api, clock, monkeypatch,
                                 call):
    """Stripe repeats its answer to an Idempotency-Key for a day, a 500 as
    well: the next minute asks with another one."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setenv("CLEO_API_URL", "https://api.example.com")
    stripe_api.fail(call, 500)
    minutes(clock, 2)
    assert stripe_setup.problem() is None and billing.enabled()
    assert (len(stripe_api.webhooks), len(stripe_api.prices)) == (1, 3)


# ── who sees what ────────────────────────────────────────────────────


@pytest.mark.parametrize("how", ["off the list", "the sale's row is lost"])
def test_whoever_pays_keeps_the_contract_in_sight(
        shop, lena, client, monkeypatch, how):
    """Before the start only testers see plans; but a contract that is
    charged for can be seen and ended, whoever has it."""
    accounts.meta_set("sale", "{}")
    fresh_process()
    if how == "off the list":
        monkeypatch.setenv("CLEO_BILLING_TESTERS", "somebody@example.com")
    assert billing.testers_only()
    me = client.get("/me", headers=lena.headers).json()
    assert me["billing"]["enabled"] is True
    assert (me["plan"], me["legal_buttons"]) == ("pro", True)
    assert not billing.enabled_for("user_b")


def test_a_copy_of_production_leaves_the_webhook_alone(shop, monkeypatch):
    """Railway copies the settings of an environment, CLEO_ENV too."""
    monkeypatch.setenv("CLEO_ENV", "production")
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    assert stripe_setup.wanted()
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "staging")
    assert not stripe_setup.wanted()


# ── the database is away ─────────────────────────────────────────────


def row_of(monkeypatch, answers):
    """A MetaRow whose reads give these answers, one after the other."""
    def meta_get(name):
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got() if callable(got) else got
    monkeypatch.setattr(meta_row.accounts, "meta_get", meta_get)
    now = [100.0]
    monkeypatch.setattr(meta_row.time, "monotonic", lambda: now[0])
    return meta_row.MetaRow(lambda: "row"), now


def test_a_first_read_that_failed_is_no_knowledge(monkeypatch):
    row, now = row_of(monkeypatch, [OSError(), '{"a": 1}', OSError(),
                                    '{"a": 2}'])
    assert row.read() == {} == row.read()
    now[0] += 3
    assert row.read() == {"a": 1}
    now[0] += 31                           # known: it holds on
    assert row.read() == {"a": 1} == row.read()
    now[0] += 31
    assert row.read() == {"a": 2}


def test_one_waits_and_the_others_go_on(monkeypatch):
    """A silent database holds one thread, not every request; and what was
    read counts from when it came, not from when it was asked for."""
    asked, go = threading.Event(), threading.Event()

    def slow():
        asked.set()
        assert go.wait(10)
        now[0] += 40
        return '{"a": 2}'
    row, now = row_of(monkeypatch, ['{"a": 1}', slow])
    assert row.read() == {"a": 1}
    now[0] += 31
    first = threading.Thread(target=row.read)
    first.start()
    assert asked.wait(10)
    assert row.read() == {"a": 1}          # (another read has no answer)
    go.set()
    first.join(10)
    assert row.read() == {"a": 2}


def test_nothing_waits_for_the_database_on_the_event_loop(
        shop, client, bearer, monkeypatch):
    """Billing's state may take as long as the database: asked for in a
    thread, or one call would hold every other request of the server."""
    assert not inspect.iscoroutinefunction(contract_deps.require_billing)
    where = {}

    def noting(name):
        real = getattr(billing, name)

        def noted(*a, **k):
            where.setdefault(name, set()).add(
                threading.current_thread().name.startswith("AnyIO worker"))
            return real(*a, **k)
        monkeypatch.setattr(billing, name, noted)
    for name in ("enabled", "verify_signature", "testers_only"):
        noting(name)
    post_event(client, "invoice.paid", {"id": "in_1"}, secret="whsec_x")
    declare(client, "cancel")
    for headers in ({}, bearer("user_b")):
        client.get("/billing/terms", headers=headers)
        client.post("/jobs", headers=headers, json={
            "upload_id": "0" * 32, "settings": {}})
    assert where == {"enabled": {True}, "verify_signature": {True},
                     "testers_only": {True}}
