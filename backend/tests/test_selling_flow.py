"""The whole way of a customer through the HTTP API with every part real:
order, pay, contract mail, plan; change it, cancel it, withdraw it, delete
the account. Each way is gone with Stripe's events as they should come,
each twice, in the wrong order, and not at all: then the pages and the
minute loop have to find out by themselves.

What is asked at the end is always the same: what the customer paid and
got back to the cent, which plan runs, which mails went out (once each),
and that nothing is left for the owner to do.
"""
from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone

import pytest

from backend import accounts, contract_loop, contracts
from fakes import PRICES, deliver, pdf_text

ADMIN = {"X-Admin-Token": "a" * 40}
MAIL = "lena@example.com"
MODES = ("in_order", "twice", "reversed", "lost")


def at(day: int, hour: int = 9, month: int = 12, year: int = 2026) -> float:
    return datetime(year, month, day, hour, 12,
                    tzinfo=timezone.utc).timestamp()


class Customer:
    """user_a in the browser; the fakes behind her."""

    def __init__(self, client, shop, clock, bearer, mode) -> None:
        self.client, self.clock, self.mode = client, clock, mode
        self.stripe, self.mail = shop.stripe, shop.mail
        self._bearer = bearer

    # ── the browser ──

    def get(self, path, status=200):
        r = self.client.get(path, headers=self._bearer())
        assert r.status_code == status, (path, r.text)
        return r if path.endswith(".pdf") else r.json()

    def post(self, path, body=None, status=200):
        r = self.client.post(path, headers=self._bearer(), json=body or {})
        assert r.status_code == status, (path, r.text)
        return r.json()

    def _click(self, page_path, path, plan, status=200, **sent):
        page = self.get(f"{page_path}?plan={plan}")
        return self.post(path, {
            "plan": plan, "version": page["version"],
            "ticks": {t["key"]: True for t in page["ticks"]},
            "token": contracts.new_id("tab"), **sent}, status)

    def order(self, plan="pro", status=200, **sent):
        return self._click("/billing/order", "/billing/orders", plan, status,
                           **sent)

    def change(self, plan, status=200, **sent):
        got = self._click("/billing/change", "/billing/change", plan, status,
                          **sent)
        self.events()
        return got

    def buy(self, plan="pro"):
        got = self.order(plan)
        assert got["url"].startswith("https://")
        self.stripe.pay(email=MAIL)
        self.events()
        return got["order"]["id"]

    def say(self, kind, **more):
        got = self.post(f"/contract/{kind}", {
            "name": "Lena Beispiel", "email": MAIL, "lang": "de",
            "token": contracts.new_id("t"), **more})
        self.events()
        return got["effect"]

    def current(self):
        return self.get("/billing/orders/current")["order"]

    def me(self):
        return self.get("/me")

    def plan(self):
        """The plan whose minutes she has."""
        return self.me()["plan"]

    # ── Stripe, time, the owner ──

    def events(self):
        if self.mode == "lost":
            self.stripe.events.clear()
            self.loops(1)
        else:
            deliver(self.client, self.stripe, twice=self.mode == "twice",
                    reverse=self.mode == "reversed")

    def loops(self, n=3):
        for _ in range(n):
            self.clock.forward(125)
            contract_loop.run_once()

    def renew(self):
        [sub_id] = [s for s in self.stripe.subs
                    if self.stripe.subs[s]["status"] != "canceled"]
        self.clock.set(self.stripe.subs[sub_id]["items"]["data"][0][
            "current_period_end"] + 60)
        inv = self.stripe.renew(sub_id)
        self.events()
        if self.mode == "lost":
            self.me()               # who opens the app after a month
        return inv

    def cases(self):
        r = self.client.get("/admin/contracts?view=open", headers=ADMIN)
        assert r.status_code == 200, r.text
        return r.json()["cases"]

    def act(self, needs, action, status=200, **body):
        [row] = [c for c in self.cases() if c["needs"] == needs]
        assert action in row["actions"]
        r = self.client.post("/admin/contracts/act", headers=ADMIN, json={
            "id": row["id"], "action": action, **body})
        assert r.status_code == status, r.text
        self.events()
        return row

    # ── the books ──

    def price(self):
        [sub] = [s for s in self.stripe.subs.values()
                 if s["status"] != "canceled"]
        return sub["items"]["data"][0]["price"]["id"]

    def money(self):
        """(paid, came back), in cents."""
        return (sum(i["amount_paid"] for of in self.stripe.invoices.values()
                    for i in of),
                sum(r["amount"] for r in self.stripe.refunds.values()
                    if r["status"] not in ("failed", "canceled")))

    def mails(self):
        return [m.subject.split(":")[0] for m in self.mail.sent]

    def settled(self):
        """Nothing is left to do, for the loop or the owner, however often
        it looks."""
        before = (self.money(), self.mails())
        self.loops()
        assert (self.money(), self.mails()) == before
        assert self.cases() == []
        for order in contracts.orders_of("user_a"):
            if order["state"] == "closed":
                assert order["session_over"], order["kind"]
            for refund in contracts.refunds_of(order["id"]):
                assert refund["state"] in ("done", "covered")
        for decl in contracts.cases(False, since=0):
            assert decl["state"] == "applied"


@pytest.fixture(params=MODES)
def lena(request, client, shop, clock, bearer, fake_clerk, monkeypatch):
    clock.set(at(15))
    fake_clerk.set("user_a", MAIL)
    monkeypatch.setenv("CLEO_ADMIN_TOKEN", "a" * 40)
    return Customer(client, shop, clock, bearer, request.param)


BOUGHT = ["Bestellt", "Dein CleoCuts-Vertrag"]


# ── ordering ─────────────────────────────────────────────────────────


def test_ordered_and_paid(lena):
    assert not lena.me()["legal_buttons"]
    got = lena.order()
    assert got["order"]["state"] == "open"
    me = lena.me()
    assert (me["legal_buttons"], me["order"]["id"], me["contract"]) == (
        True, got["order"]["id"], None)
    assert lena.plan() is None
    lena.stripe.pay(email=MAIL)
    lena.events()
    assert lena.current()["state"] == "done"
    me = lena.me()
    assert me["order"] is None and me["contract"]["status"] == "active"
    assert (me["contract"]["amount"], me["minutes"]["remaining"]) == (
        2999, 240)
    assert lena.money() == (2999, 0) and lena.mails() == BOUGHT
    assert len(lena.stripe.posts("/v1/checkout/sessions")) == 1
    file = lena.get(f"/billing/orders/{got['order']['id']}/contract.pdf")
    assert "Lena Beispiel" in pdf_text(file.content)
    lena.settled()


def test_paid_while_the_mail_service_is_down(lena):
    lena.mail.down = True
    lena.buy()
    assert lena.current()["state"] == "paid"
    assert lena.plan() is None and lena.money() == (2999, 0)
    lena.loops()
    assert lena.plan() is None and lena.mails() == []
    lena.clock.forward(3700)
    lena.loops(1)
    assert [c["needs"] for c in lena.cases()] == ["not_unlocked"]
    lena.mail.down = False
    lena.clock.forward(3700)
    lena.loops(1)
    assert lena.plan() == "pro"
    assert sorted(lena.mails()) == sorted(BOUGHT)
    assert lena.cases() == []           # it settled by itself


def test_the_pdf_instead_of_the_mail(lena):
    lena.mail.down = True
    order = lena.buy()
    file = lena.get(f"/billing/orders/{order}/contract.pdf")
    digest = hashlib.sha256(file.content).hexdigest()
    path = f"/billing/orders/{order}/saved"
    half = hashlib.sha256(file.content[:-1]).hexdigest()
    assert lena.post(path, {"sha256": half}, 409)["code"] == "file_mismatch"
    assert lena.plan() is None
    got = lena.post(path, {"sha256": digest})["order"]
    assert (got["state"], got["notice"]) == ("done", "pdf")
    assert lena.plan() == "pro"
    # The mail comes as well once it can, and starts nothing twice.
    lena.mail.down = False
    lena.clock.forward(3700)
    lena.loops(2)
    assert sorted(lena.mails()) == sorted(BOUGHT)
    assert lena.money() == (2999, 0)
    lena.settled()


def test_a_second_order_before_the_first_is_paid(lena):
    lena.order("pro")
    first = list(lena.stripe.sessions)[-1]
    second = lena.order("studio")["order"]["id"]
    assert lena.current()["id"] == second
    with pytest.raises(AssertionError, match="nobody can pay it"):
        lena.stripe.pay(first)
    lena.stripe.pay(email=MAIL)
    lena.events()
    assert lena.plan() == "studio" and lena.money() == (6999, 0)
    assert lena.get("/billing/order?plan=pro", 409)[
        "code"] == "already_subscribed"
    lena.settled()


def test_the_first_is_paid_in_that_moment(lena):
    lena.order("pro")
    first = list(lena.stripe.sessions)[-1]
    lena.stripe.before("/expire", lambda: lena.stripe.pay(first, email=MAIL))
    assert lena.order("studio", 409)["code"] == "already_subscribed"
    lena.events()
    assert lena.plan() == "pro" and lena.money() == (2999, 0)
    lena.settled()


def test_nobody_pays(lena):
    order = lena.order()["order"]["id"]
    lena.clock.forward(days=1, seconds=1)
    lena.loops(1)
    lena.events()
    assert contracts.order_get(order)["end_reason"] == "unpaid"
    assert lena.post("/billing/orders/pay", status=404)["code"] == "no_order"
    assert lena.plan() is None and lena.money() == (0, 0)
    lena.settled()


# ── cancelling and withdrawing ───────────────────────────────────────


def test_cancelled(lena):
    lena.buy()
    lena.clock.forward(days=7)
    effect = lena.say("cancel")
    assert (effect["code"], effect["ends_at"][:10]) == ("ends", "2027-01-15")
    me = lena.me()
    assert me["contract"]["status"] == "ending" and lena.plan() == "pro"
    assert (me["contract"]["next_payment_at"], me["new_minutes"]) == (
        None, None)
    assert lena.renew() is None
    assert lena.plan() is None and lena.money() == (2999, 0)
    me = lena.me()
    assert me["contract"] is None and len(me["documents"]) == 1
    assert lena.mails() == [*BOUGHT, "Deine Kündigung ist eingegangen"]
    lena.settled()


def test_withdrawn_after_seven_days(lena):
    """2999 x 7 / 31 = 677.19: 6.77 stay, 23.22 go back."""
    lena.buy()
    lena.clock.forward(days=7)
    effect = lena.say("withdraw")
    assert (effect["code"], effect["kept"], effect["back"],
            effect["days"]) == ("refund", 677, 2322, 7)
    assert lena.plan() is None
    lena.loops(1)
    assert lena.money() == (2999, 2322)
    assert [s["status"] for s in lena.stripe.subs.values()] == ["canceled"]
    assert lena.mails() == [*BOUGHT, "Dein Widerruf ist eingegangen"]
    # Declared twice, from another page: the same answer, nothing more.
    assert lena.say("withdraw")["back"] == 2322
    assert lena.money() == (2999, 2322)
    lena.settled()
    # No pause unless it is set: she may come back.
    lena.buy("starter")
    assert lena.plan() == "starter" and lena.money() == (2999 + 1199, 2322)


def test_withdrawn_before_the_contract_mail(lena):
    """Paid, never started: everything goes back, and the plan doesn't
    start when the mail service comes back."""
    lena.mail.down = True
    lena.buy()
    lena.clock.forward(days=1)
    lena.loops(1)
    assert [c["needs"] for c in lena.cases()] == ["not_unlocked"]
    assert lena.say("withdraw")["back"] == 2999
    lena.mail.down = False
    lena.clock.forward(3700)
    lena.loops()
    assert lena.plan() is None and lena.money() == (2999, 2999)
    assert "Dein CleoCuts-Vertrag" not in lena.mails()
    assert lena.cases() == []


# ── changing the plan ────────────────────────────────────────────────


def test_a_bigger_plan_and_back(lena):
    """Seven days of Pro, then Studio for 46.77; withdrawn seven days
    later: 15.80 stay, 30.97 go back, Pro runs on."""
    lena.buy()
    lena.clock.set(at(22))
    got = lena.change("studio")
    assert (got["order"]["state"], got["order"]["due"], got["url"]) == (
        "done", 4677, None)
    me = lena.me()
    assert (me["contract"]["plan"], me["minutes"]["remaining"]) == (
        "studio", 630)
    assert lena.money() == (2999 + 4677, 0)
    lena.clock.set(at(29))
    assert lena.say("withdraw")["code"] == "check"
    assert lena.plan() == "studio"      # until the owner has looked
    row = lena.act("change_withdrawn", "undo_change")
    assert (row["proposal"]["back"], row["proposal"]["kept"]) == (3097, 1580)
    lena.loops(1)
    assert lena.plan() == "pro" and lena.price() == PRICES["pro"]
    assert lena.money() == (7676, 3097)
    # The receipt, and the answer it promises once the owner has looked.
    assert lena.mails() == [
        *BOUGHT, "Dein Tarifwechsel", "Dein Widerruf ist eingegangen",
        "Zu deinem Widerruf"]
    lena.settled()
    inv = lena.renew()
    assert inv["total"] == 2999 and lena.plan() == "pro"
    assert lena.me()["minutes"]["remaining"] == 240


def test_a_bigger_plan_while_the_mail_service_is_down(lena):
    lena.buy()
    lena.clock.set(at(22))
    lena.mail.down = True
    order = lena.change("studio")["order"]
    assert lena.current()["state"] == "paid" and lena.plan() == "pro"
    file = lena.get(f"/billing/orders/{order['id']}/contract.pdf")
    got = lena.post(f"/billing/orders/{order['id']}/saved", {
        "sha256": hashlib.sha256(file.content).hexdigest()})
    assert got["order"]["state"] == "done" and lena.plan() == "studio"
    lena.mail.down = False
    lena.clock.forward(3700)
    lena.loops(1)
    assert lena.mails() == [*BOUGHT, "Dein Tarifwechsel"]
    lena.settled()


def test_a_bigger_plan_the_bank_asks_about(lena):
    lena.buy()
    lena.clock.set(at(22))
    lena.stripe.needs_approval = True
    got = lena.change("studio")
    assert got["order"]["state"] == "open"
    assert lena.post("/billing/orders/pay")["url"] == got["url"]
    assert lena.plan() == "pro" and lena.money() == (2999, 0)
    [sub_id] = lena.stripe.subs
    lena.stripe.needs_approval = False
    lena.stripe.approve(sub_id)
    lena.events()
    assert lena.current()["state"] == "done" and lena.plan() == "studio"
    assert lena.money() == (2999 + 4677, 0)
    lena.settled()


def test_a_smaller_plan(lena):
    lena.buy()
    lena.clock.set(at(20))
    got = lena.change("starter")
    assert got["order"]["state"] == "booked"
    me = lena.me()
    assert me["contract"]["plan"] == "pro"
    assert (me["contract"]["change"]["plan"], me["new_minutes"][
        "minutes"]) == ("starter", 90)
    assert lena.money() == (2999, 0)
    assert lena.renew()["total"] == 1199
    me = lena.me()
    assert (me["contract"]["plan"], me["contract"]["change"],
            me["minutes"]["remaining"]) == ("starter", None, 90)
    assert lena.mails() == [*BOUGHT, "Dein Tarifwechsel"]
    lena.settled()


def test_a_smaller_plan_withdrawn(lena):
    lena.buy()
    lena.clock.set(at(20))
    lena.change("starter")
    assert lena.say("withdraw")["code"] == "change_undone"
    lena.loops(1)
    assert lena.price() == PRICES["pro"] and lena.plan() == "pro"
    assert lena.me()["contract"]["change"] is None
    lena.settled()
    assert lena.renew()["total"] == 2999


def test_a_smaller_plan_then_cancelled(lena):
    lena.buy()
    lena.clock.set(at(20))
    lena.change("starter")
    assert lena.say("cancel")["ends_at"][:10] == "2027-01-15"
    assert lena.renew() is None
    assert lena.plan() is None and lena.money() == (2999, 0)
    lena.settled()


def test_a_contract_withdrawn_after_a_change(lena):
    """Seven days of Pro and three of Studio, both withdrawn."""
    order = lena.buy()
    lena.clock.set(at(22))
    lena.change("studio")
    lena.clock.set(at(25))
    effect = lena.say("withdraw", order=order)
    assert effect["code"] == "check"
    row = lena.act("after_change", "withdraw_now")
    lena.loops(1)
    kept = 677 + 677                    # 2999 x 7 / 31, 6999 x 3 / 31
    assert row["proposal"]["back"] == 7676 - kept
    assert lena.money() == (7676, 7676 - kept) and lena.plan() is None
    lena.settled()


# ── what the account says of it ──────────────────────────────────────


def test_after_a_change_that_never_began_all_of_it_ends_at_once(lena):
    """A smaller plan was booked and taken back: the days belong to one plan,
    so nobody has to look at the withdrawal of the contract."""
    order = lena.buy()
    lena.clock.set(at(18))
    down = lena.change("starter")["order"]["id"]
    assert lena.me()["contract"]["changed"] is False
    assert lena.say("withdraw", order=down)["code"] == "change_undone"
    assert lena.me()["contract"]["changed"] is False
    assert lena.say("withdraw", order=order)["code"] == "refund"
    assert lena.plan() is None and lena.cases() == []


def test_a_withdrawn_change_is_being_checked(lena):
    """The plan goes on, and the account names the withdrawal until the
    owner has answered. What is withdrawn isn't offered again."""
    order = lena.buy()
    lena.clock.set(at(22))
    up = lena.change("studio")["order"]["id"]
    lena.clock.set(at(23))
    lena.say("withdraw", order=up)
    got = lena.me()["contract"]
    assert got["withdrawal"] == {
        "order_id": up, "received_at": accounts.iso(at(23)), "ends": False}
    assert (got["status"], got["plan_order_id"]) == ("active", up)
    assert [w["order_id"] for w in got["withdraw"]] == [order]
    lena.act("change_withdrawn", "undo_change")
    got = lena.me()["contract"]
    assert (got["withdrawal"], got["plan"], got["plan_order_id"]) == (
        None, "pro", order)
    # A cancellation is about the plan she has, not the one she gave back.
    lena.say("cancel")
    [decl] = [d for d in contracts.declarations_of("user_a")
              if d["kind"] == "cancel"]
    assert decl["order_id"] == order


@pytest.mark.parametrize("signed_in", [True, False])
def test_a_late_withdrawal_is_being_checked(lena, signed_in):
    """Nothing is charged any more, but nobody has cancelled."""
    order = lena.buy()
    lena.clock.set(at(31))
    if signed_in:
        assert lena.say("withdraw")["code"] == "check"
    else:
        r = lena.client.post("/contract/withdraw", json={
            "name": "Lena Beispiel", "email": MAIL, "lang": "de",
            "token": contracts.new_id("t")})
        assert r.status_code == 200, r.text
        lena.events()
    got = lena.me()["contract"]
    assert got["status"] == "ending"
    assert got["withdrawal"] == {
        "order_id": order, "received_at": accounts.iso(at(31)), "ends": True}
    assert got["withdraw"] == []
    # She cancels as well: now somebody has.
    lena.say("cancel")
    got = lena.me()["contract"]
    assert (got["status"], got["withdrawal"]["ends"]) == ("ending", False)
    [row] = lena.cases()
    lena.act(row["needs"], "dismiss")
    assert lena.me()["contract"]["withdrawal"] is None


def test_withdrawn_signed_out_after_a_change(lena):
    """It is about all of it, whatever order the plan comes from; and
    signed in she can still declare more than that."""
    order = lena.buy()
    lena.clock.set(at(22))
    lena.change("studio")
    lena.client.post("/contract/withdraw", json={
        "name": "Lena Beispiel", "email": MAIL, "lang": "de",
        "token": contracts.new_id("t")})
    got = lena.me()["contract"]
    assert (got["withdrawal"]["order_id"], got["withdrawal"]["ends"],
            len(got["withdraw"])) == (order, True, 2)


def test_cancelled_then_withdrawn_late(lena):
    lena.buy()
    lena.clock.set(at(20))
    lena.say("cancel")
    lena.clock.set(at(31))
    lena.say("withdraw")
    got = lena.me()["contract"]
    assert (got["status"], got["withdrawal"]["ends"]) == ("ending", False)


def test_the_change_and_then_the_whole_contract_withdrawn(lena):
    """Both wait for the owner: the wider one is what counts."""
    order = lena.buy()
    lena.clock.set(at(22))
    up = lena.change("studio")["order"]["id"]
    lena.say("withdraw", order=up)
    lena.clock.set(at(23))
    lena.say("withdraw", order=order)
    got = lena.me()["contract"]
    assert (got["withdrawal"], got["withdraw"]) == ({
        "order_id": order, "received_at": accounts.iso(at(23)),
        "ends": True}, [])


def test_a_smaller_plan_withdrawn_after_cancelling(lena):
    """The plan doesn't go on, it only isn't changed: the answer and the
    mail say when it ends."""
    lena.buy()
    lena.clock.set(at(18))
    down = lena.change("starter")["order"]["id"]
    lena.say("cancel")
    effect = lena.say("withdraw", order=down)
    assert (effect["code"], effect["ends_at"]) == (
        "change_undone", "2027-01-15T09:12:00Z")
    assert ("Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro endet am "
            "15. Januar 2027, 10:12 Uhr (deutsche Zeit).") in (
                lena.mail.last().text)
    assert "läuft weiter" not in lena.mail.last().text
    lena.loops(1)
    assert lena.renew() is None
    lena.settled()


def test_a_smaller_plan_that_began_undone_after_cancelling(lena):
    """What the owner's button writes knows of the end as well."""
    lena.buy()
    lena.clock.set(at(10, month=1, year=2027))
    lena.change("starter")
    lena.renew()
    lena.say("withdraw")
    lena.say("cancel")
    lena.act("change_withdrawn", "undo_change")
    assert ("Dein Wechsel zu Starter ist widerrufen. Dein Tarif Pro endet am "
            "15. Februar 2027, 10:12 Uhr (deutsche Zeit).") in (
                lena.mail.last().text)
    assert lena.plan() == "pro" and lena.renew() is None


# ── the account goes ─────────────────────────────────────────────────


@pytest.mark.parametrize("changed", [False, True])
def test_the_account_is_deleted(lena, changed):
    order = lena.buy()
    lena.clock.set(at(22))
    if changed:
        lena.change("studio")
    before = lena.money()
    r = lena.client.post("/admin/accounts/delete", headers=ADMIN, json={
        "user_id": "user_a", "confirm": True})
    assert r.status_code == 200 and r.json()["done"], r.text
    lena.events()                       # the end of her subscription
    lena.loops()
    assert accounts.get_user("user_a") is None
    assert [s["status"] for s in lena.stripe.subs.values()] == ["canceled"]
    assert lena.money() == before
    # What proves the contract stays.
    kept = contracts.order_get(order)
    assert kept["ticks"] and contracts.document_get(kept["pdf_sha256"])
    assert contracts.mail_for("contract", order_id=order)


# ── switched off again ───────────────────────────────────────────────


@pytest.mark.parametrize("lena", ["in_order"], indirect=True)
def test_billing_off_leaves_everything_as_it_is(lena, monkeypatch):
    """Work is waiting everywhere (an order, a mail, a refund): with the
    switch off nobody touches it, and nothing answers."""
    lena.buy()
    lena.clock.forward(days=7)
    lena.mail.down = True
    lena.stripe.down = True
    lena.post("/contract/withdraw", {
        "name": "Lena", "email": MAIL, "token": contracts.new_id("t")})
    lena.mail.down = lena.stripe.down = False
    rows = {t: accounts._read(f"SELECT * FROM {t} ORDER BY 1")
            for t in ("orders", "contracts", "declarations", "refunds",
                      "mails", "documents")}
    calls = len(lena.stripe.calls), len(lena.mail.calls)
    monkeypatch.delenv("STRIPE_SECRET_KEY")
    lena.clock.forward(days=1)
    assert not contract_loop.run_once()
    for method, path in (("GET", "/billing/orders/current"),
                         ("GET", "/billing/change?plan=studio"),
                         ("POST", "/contract/cancel"),
                         ("GET", "/admin/contracts"),
                         ("POST", "/admin/contracts/act")):
        r = lena.client.request(method, path, headers={
            **lena._bearer(), **ADMIN})
        assert (r.status_code, r.json()["code"]) == (404, "billing_disabled")
    assert not {"order", "contract", "documents", "new_minutes",
                "legal_buttons"} & set(lena.me())
    assert (len(lena.stripe.calls), len(lena.mail.calls)) == calls
    assert {t: accounts._read(f"SELECT * FROM {t} ORDER BY 1")
            for t in rows} == rows
    # And on again: it goes on where it stopped.
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_dummy")
    lena.loops()
    assert lena.money() == (2999, 2322) and time.time() == lena.clock.now
    lena.settled()


# ── the log ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("lena", ["twice"], indirect=True)
def test_the_log_names_nobody(lena, client, capsys, caplog):
    """The whole way, with everything going wrong on it: no line has a
    name, an address, or an id of the customer's or of Stripe's objects
    that belong to them."""
    lena.buy()
    lena.mail.down = True
    lena.clock.set(at(22))
    lena.change("studio")
    lena.stripe.down = True
    client.post("/contract/cancel", headers=lena._bearer(), json={
        "name": "Lena Beispiel", "email": MAIL, "type": "extraordinary",
        "reason": "a private matter", "token": contracts.new_id("t")})
    lena.loops()
    lena.stripe.down = lena.mail.down = False
    lena.clock.forward(3700)
    lena.loops()
    [sub_id] = lena.stripe.subs
    lena.stripe.link_refunds(lena.stripe.subs[sub_id]["latest_invoice"])
    lena.events()
    client.post("/admin/accounts/delete", headers=ADMIN, json={
        "user_id": "user_a", "confirm": True})
    lena.events()
    said = capsys.readouterr().out + caplog.text
    assert "[orders]" in said and "[contracts]" in said and "[mail]" in said
    for word in ("Lena", "lena", "example.com", "private matter", "user_a",
                 sub_id, *lena.stripe.sessions,
                 *(s["customer"] for s in lena.stripe.subs.values()),
                 *lena.stripe.payments, *lena.stripe.refunds):
        assert word not in said, [x for x in said.splitlines() if word in x]
