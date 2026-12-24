"""A customer who does anything at any time, while Stripe and the mail
service come and go: random walks from fixed seeds. After each, everything
works again for a while; then the books have to be right:

- of no payment more went back than was paid;
- whoever has a plan was sent the contract (or saved the PDF) before;
- nobody pays for a plan they don't have: a subscription that runs at
  Stripe belongs to a contract that grants its plan, and what was paid for
  a plan that never started, or after the end, is back;
- of a contract that is over nothing can be paid any more;
- nothing hangs: no order, declaration, refund or mail waits for ever;
- when she deletes her account on the way, all of that holds as well, and
  nobody makes it anew.

CLEO_WALKS=2000 walks more of them, CLEO_WALKS_FROM=2000 others.
"""
from __future__ import annotations

import os
import random
import re
import threading

import pytest

from backend import accounts, contract_loop, contracts
from fakes import post_event
from test_selling_flow import ADMIN, MAIL, Customer, at

WALKS = int(os.environ.get("CLEO_WALKS", "40"))
FROM = int(os.environ.get("CLEO_WALKS_FROM", "0"))
PLANS = ("starter", "pro", "studio")
STRIPE_CALLS = ("POST /v1/subscriptions", "POST /v1/refunds", "/expire",
                "POST /v1/checkout/sessions", "/void", "GET /v1/invoices",
                "DELETE /v1/subscriptions", "GET /v1/subscriptions")


class Walk(Customer):
    """One walk: `log` says what was done, for whoever has to look at a
    seed that fails."""

    def __init__(self, client, shop, clock, bearer, seed) -> None:
        super().__init__(client, shop, clock, bearer, "in_order")
        self.rng, self.log = random.Random(seed), []
        self.card_works = 0.7       # how often a new month can be charged
        self.gone = False           # her account, by her own hand

    def try_(self, method, path, body=None):
        r = self.client.request(method, path, headers=self._bearer(),
                                json=body)
        # A refusal is fine, an error of ours never.
        assert r.status_code != 500 and r.status_code != 501, (path, r.text)
        self.log.append(f"{method} {path} {r.status_code}")
        return r.json() if r.status_code == 200 and not path.endswith(
            ".pdf") else None

    def click(self, page_path, path):
        plan = self.rng.choice(PLANS)
        page = self.try_("GET", f"{page_path}?plan={plan}")
        if page is None:
            return
        body = {"plan": plan, "version": page["version"],
                "ticks": {t["key"]: True for t in page["ticks"]},
                "token": contracts.new_id("tab")}
        for _ in range(self.rng.choice((1, 1, 2))):
            self.try_("POST", path, body)

    def do_order(self):
        self.click("/billing/order", "/billing/orders")

    def do_change(self):
        self.stripe.needs_approval = self.rng.random() < 0.3
        self.click("/billing/change", "/billing/change")
        self.stripe.needs_approval = False

    def do_pay(self):
        for sid in list(self.stripe.sessions):
            if self.stripe.session(sid)["status"] == "open":
                self.stripe.pay(sid, email=MAIL)
                self.log.append(f"paid {sid}")
                return

    def do_approve(self):
        for sub_id, sub in self.stripe.subs.items():
            if sub["pending_update"]:
                if self.rng.random() < 0.7:
                    self.stripe.approve(sub_id)
                    self.log.append("bank says yes")
                else:
                    self.stripe.expire_update(sub_id)
                    self.log.append("bank says no")
                return

    def open_invoices(self, sub_id=None):
        return [i for of in ([self.stripe.invoices.get(sub_id, [])] if sub_id
                             else self.stripe.invoices.values()) for i in of
                if i["status"] in ("open", "uncollectible")]

    def do_old_link(self):
        """She pays a month whose charge had failed, with the link in
        Stripe's mail: in time, or when the contract is long over."""
        for inv in self.open_invoices():
            sub = self.stripe.subs[
                inv["parent"]["subscription_details"]["subscription"]]
            if not sub["pending_update"]:
                self.stripe.pay_invoice(inv["id"])
                self.log.append(f"paid {inv['id']}, {sub['status']}")
                return

    def say_(self, kind):
        orders = contracts.orders_of("user_a")
        more = ({"order": self.rng.choice(orders)["id"]}
                if kind == "withdraw" and orders and self.rng.random() < 0.5
                else {})
        got = self.try_("POST", f"/contract/{kind}", {
            "name": "Lena", "email": MAIL, "token": contracts.new_id("t"),
            **more})
        self.log.append(f"  → {got and got['effect']['code']}")

    def do_cancel(self):
        self.say_("cancel")

    def do_withdraw(self):
        self.say_("withdraw")

    def do_look(self):
        self.try_("GET", "/me")
        self.try_("GET", "/billing/orders/current")

    def do_owner(self):
        for row in self.cases():
            actions = [a for a in row["actions"] if a != "dismiss"]
            if actions and self.rng.random() < 0.7:
                action = self.rng.choice(actions)
                r = self.client.post("/admin/contracts/act", headers=ADMIN,
                                     json={"id": row["id"],
                                           "action": action})
                assert r.status_code < 500 or r.status_code == 502, r.text
                self.log.append(f"owner {row['needs']} {action} "
                                f"{r.status_code}")

    def do_time(self):
        days = self.rng.choice((0.02, 0.5, 1, 3, 7, 16, 31))
        self.log.append(f"{days} days")
        self.clock.forward(days=days)
        self.months()

    def months(self):
        """What Stripe does by itself when time goes by."""
        for sid in list(self.stripe.sessions):
            self.stripe.session(sid)
        for sub_id, sub in list(self.stripe.subs.items()):
            waits = sub["pending_update"]
            if waits and waits["expires_at"] <= self.clock.now:
                self.stripe.expire_update(sub_id)
            while (sub["status"] in ("active", "trialing", "past_due") and
                   sub["items"]["data"][0]["current_period_end"]
                   <= self.clock.now):
                if sub["status"] == "past_due":     # for a whole month
                    self.stripe.give_up(sub_id)
                    self.log.append("Stripe gives up")
                    break
                works = self.rng.random() < self.card_works
                self.stripe.renew(sub_id, paid=works)
                self.log.append(f"a month is over, the card works: {works}")

    def do_trouble(self):
        what = self.rng.choice(("stripe", "mail", "refused", "void", "lose",
                                "fail", "back", "fine", "fine"))
        self.log.append(f"trouble: {what}")
        if self.mail.sent:          # does her last mail arrive?
            self.mail.became("bounced" if what == "back" else "delivered")
        self.stripe.down = what == "stripe"
        self.mail.down = what == "mail"
        self.mail.refuse = ((422, "validation_error") if what == "refused"
                            else None)
        self.stripe.refuse("/void", 400 if what == "void" else 0)
        if what == "lose":
            self.stripe.lose(self.rng.choice(STRIPE_CALLS))
        if what == "fail":
            self.stripe.fail(self.rng.choice(STRIPE_CALLS), 500)

    def hear(self):
        """The events come, twice, mixed up, or not at all."""
        how = self.rng.choice(("in_order", "twice", "reversed", "lost"))
        if how == "lost" or self.stripe.down:
            self.stripe.events.clear()
            return
        events, self.stripe.events = self.stripe.events, []
        for event in reversed(events) if how == "reversed" else events:
            for _ in range(2 if how == "twice" else 1):
                if post_event(self.client, *event).status_code == 500:
                    # Something was down: Stripe sends it again, later.
                    self.stripe.events.append(event)
                    break

    def begin(self, how):
        """0: with nothing. 1: with a contract, perhaps a change of it. 2:
        paid, and the contract mail is refused. 3: a month the card didn't
        work for."""
        if how == 2:
            self.mail.refuse = (422, "validation_error")
        if how:
            self.buy(self.rng.choice(PLANS))
        if how == 1:
            self.clock.forward(days=self.rng.choice((0, 3, 7)))
            self.do_change()
        if how == 3:
            self.clock.forward(days=31)
            self.stripe.renew(next(iter(self.stripe.subs)), paid=False)
            self.hear()

    def leave(self):
        """She deletes her account, plan and all: nothing has begun while
        Stripe is out, so she tries again."""
        for _ in range(4):
            if self.try_("POST", "/me/delete",
                         {"confirm": True, "end_plan": True}):
                break
            self.stripe.down = False
            self.stripe._fail.clear()
        self.gone = True

    # What goes on without her: Stripe's pages in another tab, the owner.
    _WITHOUT_HER = ("do_pay", "do_approve", "do_old_link", "do_owner",
                    "do_time", "do_trouble")

    def go(self, steps=16):
        ways = [getattr(self, n) for n in (
            self._WITHOUT_HER if self.gone else dir(self))
            if n.startswith("do_")]
        weights = [{"do_pay": 4, "do_time": 3, "do_order": 3,
                    "do_change": 3, "do_old_link": 3}.get(w.__name__, 1)
                   for w in ways]
        for _ in range(steps):
            self.rng.choices(ways, weights)[0]()
            self.hear()
            if self.rng.random() < 0.6:
                self.clock.forward(self.rng.choice((61, 125, 700)))
                self.months()
                contract_loop.run_once()

    def heal(self):
        self.stripe.down = self.mail.down = False
        self.mail.refuse, self.card_works = None, 1.0
        self.stripe.refuse("/void", 0)
        self.stripe._fail.clear()
        self.stripe._lose.clear()
        self.stripe.events.clear()
        for _ in range(12):
            self.clock.forward(3700)
            self.months()
            if not self.gone:       # (her sign-in is, too)
                self.client.get("/me", headers=self._bearer())
            contract_loop.run_once()
            self.stripe.events.clear()
            # What was given up (a mail after two days) is on the owner's
            # list, and one tap is enough.
            for row in self.cases():
                if "retry" in row["actions"]:
                    self.client.post("/admin/contracts/act", headers=ADMIN,
                                     json={"id": row["id"],
                                           "action": "retry"})


def check(walk):
    stripe = walk.stripe
    orders = contracts.orders_of("user_a")
    unused = {o["invoice_id"] for o in orders
              if o["paid_at"] and not o["active_at"]}
    for sub_id, of in stripe.invoices.items():
        ended = contracts.contract_get(sub_id)["ended_at"]
        assert not ended or not walk.open_invoices(sub_id)
        for inv in (i for i in of if i["amount_paid"]):
            paid, back = stripe._paid(stripe._intent_of(inv["id"]))
            assert back <= paid
            late = ended and inv["status_transitions"]["paid_at"] > ended
            if inv["id"] in unused or late:
                assert back == paid, inv["id"]
    live = {s: sub for s, sub in stripe.subs.items()
            if sub["status"] != "canceled"}
    assert len(live) <= 1, "charged twice every month"
    for sub_id, sub in live.items():
        contract = contracts.contract_get(sub_id)
        assert contract["plan"] and contract["ended_at"] is None
        booked = next((o for o in orders if o["state"] == "booked"), None)
        assert (sub["items"]["data"][0]["price"]["id"]
                == (booked or contract)["price_id"])
        assert bool(sub["cancel_at_period_end"] or sub["cancel_at"]) == bool(
            contract["ends_at"])
    ent = accounts.entitlement("user_a")
    if ent and ent.plan:
        contract = contracts.contract_of("user_a")
        assert contract["subscription_id"] in live
        [order] = [o for o in orders if o["state"] == "done"
                   and o["plan"] == contract["plan"]][:1]
        assert order["notice_at"]
        assert order["paid_at"] or order["kind"] == "downgrade"
    for o in orders:
        assert o["state"] != "paid" and o["state"] in (
            "booked", "done", "closed", "open"), o["state"]
        if o["state"] == "open":
            assert o["pay_until"] > walk.clock.now - 3700
        if o["active_at"] and o["kind"] != "downgrade":
            assert o["notice_at"] and o["notice_at"] <= o["active_at"]
        if o["state"] == "closed":
            assert o["session_over"]
        for r in contracts.refunds_of(o["id"]):
            assert r["state"] in ("done", "covered"), r["state"]
    for d in contracts.cases(False, since=0):
        assert d["state"] == "applied", (d["kind"], d["last_error"])
    assert not any(c["needs"] in ("mail_failed", "not_unlocked",
                                  "refund_failed", "stripe_failed")
                   for c in contracts.cases())
    waiting = accounts._read(
        "SELECT kind, state FROM mails WHERE state IN ('queued', 'sending')")
    assert not waiting
    keys = [m.key for m in walk.mail.sent]
    assert len(keys) == len(set(keys))
    # (One that came back and was sent again has a third part in its key.)
    texts = [d for d in walk.mail.sent if d.key.count("-") == 1
             and re.match("Dein CleoCuts-Vertrag", d.subject)]
    assert len(texts) <= len([o for o in orders if o["kind"] == "new"])


@pytest.mark.parametrize("seed", range(FROM, FROM + WALKS))
@pytest.mark.parametrize("leaves", [False, True], ids=["stays", "leaves"])
def test_walk(client, shop, clock, bearer, fake_clerk, monkeypatch, capsys,
              seed, leaves):
    clock.set(at(15))
    fake_clerk.set("user_a", MAIL)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    monkeypatch.setenv("CLEO_CONTRACT_NOTICE_TO", "owner@example.com")
    walk = Walk(client, shop, clock, bearer, seed)
    try:
        walk.begin(seed % 4)
        if leaves:
            walk.go(walk.rng.randrange(10))
            walk.leave()
            walk.go(6)
        else:
            walk.go()
        walk.heal()
        check(walk)
        if leaves:
            assert accounts.get_user("user_a") is None
            assert contracts.contract_of("user_a") is None
            assert all(sub["status"] == "canceled"
                       for sub in shop.stripe.subs.values())
            assert not accounts._read("SELECT 1 FROM meta WHERE key LIKE ? "
                                      "AND value NOT LIKE ?",
                                      ("gone:%", '%"done_at"%'))
        # What one part keeps from stopping the others is a mistake of ours
        # all the same, unless it was Stripe's.
        said = capsys.readouterr().out
        ours = [x for x in said.splitlines()
                if re.search(r"(Error|Exception)\b", x)
                and "BillingProviderError" not in x]
        assert not ours, ours[:3]
    except BaseException:
        print("\n".join(walk.log))
        raise


# ── all at once ──────────────────────────────────────────────────────


@pytest.mark.parametrize("last", ["pay", "change", "cancel", "withdraw",
                                  "undo"])
@pytest.mark.parametrize("turn", range(int(os.environ.get("CLEO_TURNS", 2))))
def test_everything_in_the_same_moment(client, shop, clock, bearer,
                                       fake_clerk, monkeypatch, turn, last):
    """Two webhooks of the same events, the minute loop, the account page
    and the customer's own tap, all in one moment: nobody waits for
    another for ever, nothing is done twice."""
    clock.set(at(15))
    fake_clerk.set("user_a", MAIL)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    walk = Walk(client, shop, clock, bearer, turn)
    walk.order()
    walk.stripe.pay(email=MAIL)
    taps = [lambda: walk.get("/billing/orders/current")]
    if last != "pay":
        walk.events()
        clock.set(at(22))
    if last == "undo":
        walk.change("studio")
        clock.set(at(29))
        walk.say("withdraw")
        [row] = [c for c in walk.cases() if c["needs"] == "change_withdrawn"]
        taps = [lambda: client.post(
            "/admin/contracts/act", headers=ADMIN,
            json={"id": row["id"], "action": "undo_change"})] * 2
    elif last == "change":
        page = walk.get("/billing/change?plan=studio")
        body = {"plan": "studio", "version": page["version"],
                "ticks": {t["key"]: True for t in page["ticks"]},
                "token": contracts.new_id("tab")}
        taps = [lambda: walk.try_("POST", "/billing/change", body)] * 2
    elif last in ("cancel", "withdraw"):
        body = {"name": "Lena", "email": MAIL, "token": contracts.new_id("t")}
        taps = [lambda: walk.try_("POST", f"/contract/{last}", body)] * 2
    events, start = list(walk.stripe.events), threading.Barrier(5)
    if last != "pay":               # they come again: Stripe may do that
        sub = next(iter(walk.stripe.subs.values()))
        events = [("customer.subscription.updated", sub)]
    walk.stripe.events.clear()
    went_wrong = []

    def hear():
        for event in events:
            assert post_event(client, *event).status_code == 200
    jobs = [hear, hear, contract_loop.run_once, taps[0], taps[-1]]

    def run(job):
        start.wait(20)
        try:
            job()
        except BaseException as e:
            went_wrong.append(repr(e))
    threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not went_wrong and not any(t.is_alive() for t in threads)
    walk.events()
    walk.loops()
    walk.heal()
    check(walk)
    paid, back = walk.money()
    assert (paid, back, walk.plan()) == {
        "pay": (2999, 0, "pro"), "change": (7676, 0, "studio"),
        "cancel": (2999, 0, "pro"), "withdraw": (2999, 2322, None),
        "undo": (7676, 3097, "pro")}[last]
    assert walk.mails().count("Dein CleoCuts-Vertrag") == 1
